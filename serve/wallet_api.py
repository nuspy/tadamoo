"""What the person keeps for payments and bookings: the vault (cards, personal data, logins, secrets) and the payment systems with their limits.

The list shows what is set, with the last four digits of a card; the owner can show or copy a value when editing, and an edit replaces a field or leaves it.
The three dialogs of a waiver are the ones the dossier records; the declaration is checked here, in the server, not only on the page.
"""
from __future__ import annotations

import base64
import re
import time
from typing import Any, Callable, Dict, List, Optional

from tadamoo import vendored
from tadamoo.browser_shared import WINDOWS, SharedBrowser
from tadamoo.browser import BACKENDS, BrowserError, BrowserPrefs, find_browser, forget_signins, open_signin_window
from tadamoo.browser_consent import CONSENT_POLICIES, PERMISSION_POLICIES
from tadamoo.rule_of_two import LEVELS as RULE_OF_TWO_LEVELS, RuleOfTwoPrefs
from tadamoo.payments_broker import PaymentsBroker
from tadamoo.vault import CARD_KINDS, KINDS, SECOND_FACTORS, Vault, VaultError
from tadamoo.vault_import import parse_logins
from tadamoo import authenticator
from tadamoo.waiver import DIALOG_TEXTS, PaymentSystem, parse_amount, required_phrase
from tadamoo.waiver.cards import CREDENTIAL_KINDS, VAULT_KINDS
from tadamoo.waiver.dossier import DossierUnavailable


def _days(value: Any) -> Optional[float]:
    """The length of a waiver in days; a blank or zero value is none (no end)."""
    if value is None or value == "" or value is False:
        return None
    try:
        days = float(value)
    except (TypeError, ValueError):
        raise WalletError("the length of the waiver must be a number of days, or empty for none") from None
    return days or None


class WalletError(ValueError):
    pass


class WalletApi:
    def __init__(self, vault: Callable[[], Vault], payments: Callable[[], PaymentsBroker], browser: BrowserPrefs, profile: Any = None,
                 rule_of_two: Optional[RuleOfTwoPrefs] = None, allow_rules: Any = None, exec_prefs: Any = None) -> None:
        self._vault, self._payments, self._browser, self._profile = vault, payments, browser, profile
        self._allow = allow_rules                       # the rules allowed for every conversation (serve/allow_rules.py)
        self._exec = exec_prefs                         # how freely the code the model writes runs (tadamoo/exec_level.py)
        self._two = rule_of_two                         # how strict the Rule of Two is for the conversations started from now on
        self._offered: List[Any] = []                   # what a phone scanned and handed over, waiting for the person to confirm on this PC: (time, link); only in memory
        self.clock: Callable[[], float] = time.time

    # -- what the page shows ---------------------------------------------------------------------

    def overview(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"kinds": KINDS, "second_factors": list(SECOND_FACTORS), "card_kinds": list(CARD_KINDS),
                               "credential_kinds": sorted(CREDENTIAL_KINDS), "texts": DIALOG_TEXTS, "entries": [], "systems": [], "ledger": [],
                               "problems": [], "browser": self._browser_view()}
        if self._two is not None:
            out["rule_of_two"] = {"level": self._two.read(), "levels": list(RULE_OF_TWO_LEVELS)}
        if self._exec is not None:
            out["exec_level"] = self._exec_view()
        if self._allow is not None:
            out["allow_rules"] = self._allow.read()
        try:
            out["entries"] = self._vault().entries()
        except VaultError as e:
            out["problems"].append(str(e))
        try:
            broker = self._payments()
            active = {w["system"]: w for w in broker.status()}
            out["systems"] = [{**s, "waiver": active.get(s["id"])} for s in broker.systems()]
            out["ledger"] = broker.recent(30)
        except PermissionError as e:
            out["problems"].append(str(e))
        return out

    def set_browser(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """Whether the agent has a browser in the conversations it starts from now, and whether the browser shows a window."""
        if (not isinstance(req.get("enabled"), bool) or not isinstance(req.get("private", False), bool)
                or not isinstance(req.get("persistent", False), bool)):
            raise WalletError("send enabled, private and persistent as true or false")
        for key, allowed in (("consent", CONSENT_POLICIES), ("permissions", PERMISSION_POLICIES), ("backend", BACKENDS), ("window", WINDOWS)):
            if req.get(key) is not None and req[key] not in allowed:
                raise WalletError(f"{key} is one of: {', '.join(allowed)}")
        self._browser.write(req["enabled"], req.get("window"), req.get("private", False), req.get("persistent", False), req.get("consent"), req.get("permissions"), req.get("backend"))
        return {"browser": self._browser_view()}

    def _browser_view(self) -> Dict[str, Any]:
        """The browser setting, whether Edge or Chrome is found, and whether agent-browser (the default driver) is: where, so the page can say which one the tools will use."""
        path, where = vendored.find("agent-browser", self._browser.path.parent / "tools" / "agent-browser")
        return {"found": bool(find_browser()), **self._browser.read(), "agent_browser": {"found": bool(path), "where": where}}

    def _exec_view(self) -> Dict[str, Any]:
        from tadamoo import elevated, exec_level
        return {"level": self._exec.read(), "levels": list(exec_level.LEVELS),
                "elevated": exec_level.is_elevated() or elevated.available()}   # the supervisor's helper runs admin code elevated too

    def set_exec_level(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """How freely the code the model writes runs, in every conversation: a running one reads the choice again at its next command."""
        from tadamoo import exec_level
        if self._exec is None:
            raise WalletError("the code setting is not available here")
        if req.get("level") not in exec_level.LEVELS:
            raise WalletError(f"level is one of: {', '.join(exec_level.LEVELS)}")
        self._exec.write(req["level"])
        return {"exec_level": self._exec_view()}

    def set_rule_of_two(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """How strict the Rule of Two is in the conversations the person starts from now on."""
        if self._two is None:
            raise WalletError("the Rule of Two setting is not available here")
        if req.get("level") not in RULE_OF_TWO_LEVELS:
            raise WalletError(f"level is one of: {', '.join(RULE_OF_TWO_LEVELS)}")
        return {"rule_of_two": {"level": self._two.write(req["level"]), "levels": list(RULE_OF_TWO_LEVELS)}}

    def set_allow_rules(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """Add or take away a rule that lets a kind of call run without asking, in every conversation started from now on."""
        if self._allow is None:
            raise WalletError("the allowed rules are not available here")
        if req.get("action") not in ("add", "remove"):
            raise WalletError("action is add or remove")
        rules = self._allow.add(req.get("rule")) if req["action"] == "add" else self._allow.remove(req.get("rule"))
        return {"allow_rules": rules}

    def signin_window(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """The browser that keeps sign-ins, in a window, for the person to sign in to an account (Google, a bank, a shop) themselves."""
        url = str(req.get("url") or "https://accounts.google.com").strip()
        if self._browser.read()["window"] != "hidden":
            shared = SharedBrowser(self._browser.path.parent, minimized=False)
            if not (url.startswith(("http://", "https://")) and shared.start(find_browser() or "")):
                raise WalletError("the browser did not open")
            shared.ask("Target.createTarget", {"url": url, "newWindow": True})
            return {"opened": True}
        try:
            open_signin_window(self._profile, url)
        except BrowserError as e:
            raise WalletError(str(e)) from None
        return {"opened": True}

    def forget_signins(self) -> Dict[str, Any]:
        try:
            if self._browser.read()["window"] != "hidden":
                shared = SharedBrowser(self._browser.path.parent)
                shared.end()
                forget_signins(shared.profile)
            else:
                forget_signins(self._profile)
        except BrowserError as e:
            raise WalletError(str(e)) from None
        return {"forgotten": True}

    # -- the vault -------------------------------------------------------------------------------

    def put_entry(self, req: Dict[str, Any]) -> Dict[str, Any]:
        fields = req.get("fields") or {}
        if not isinstance(fields, dict):
            raise WalletError("send the fields as an object")
        hosts = req.get("hosts")
        if isinstance(hosts, str):
            hosts = [h for h in hosts.replace(",", " ").split() if h]
        try:
            return self._vault().put(str(req.get("id", "")), kind=str(req.get("kind", "")), label=str(req.get("label") or ""), fields=fields,
                                     hosts=hosts, second_factor=req.get("second_factor"), card_kind=req.get("card_kind"),
                                     currency=req.get("currency"), guard=req.get("guard") if isinstance(req.get("guard"), bool) else None)
        except VaultError as e:
            raise WalletError(str(e)) from None

    def reveal(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """A value, for the owner to read or copy in their own page (a password manager shows what it keeps)."""
        entry, field = str(req.get("id", "")), str(req.get("field", ""))
        try:
            value = self._vault().reveal(entry, field)
        except VaultError as e:
            raise WalletError(str(e)) from None
        try:
            self._payments().note("user", "vault_revealed", {"entry": entry, "field": field})         # the name, never the value
        except (PermissionError, OSError):
            pass                                                         # reading what is yours is not stopped by a damaged payment ledger
        return {"value": value}

    def backup(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """The vault as a file to keep, under a passphrase the person chooses; it opens on any PC with TaDaMoo."""
        import base64
        import time
        try:
            blob = self._vault().export_backup(str(req.get("passphrase") or ""))
        except VaultError as e:
            raise WalletError(str(e)) from None
        try:
            self._payments().note("user", "vault_backup", {"entries": len(self._vault().entries())})
        except (PermissionError, OSError):
            pass
        return {"file": base64.b64encode(blob).decode("ascii"), "name": time.strftime("tadamoo-vault-%Y%m%d.bvb")}

    def restore(self, req: Dict[str, Any]) -> Dict[str, Any]:
        import base64
        try:
            blob = base64.b64decode(str(req.get("file") or ""), validate=True)
        except ValueError:
            raise WalletError("send the backup file") from None
        try:
            made = self._vault().import_backup(blob, str(req.get("passphrase") or ""))
        except VaultError as e:
            raise WalletError(str(e)) from None
        return {"added": len(made["added"]), "refused": made["refused"][:20]}

    def import_logins(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """The logins of a browser's or a password manager's CSV export, each sent only to its own site."""
        text = req.get("csv")
        if not isinstance(text, str) or not text.strip():
            raise WalletError("send the text of the exported file")
        vault = self._vault()
        try:
            parsed = parse_logins(text, vault.login_facts())
            made = vault.put_many(parsed["entries"])
        except (ValueError, VaultError) as e:
            raise WalletError(str(e)) from None
        return {"added": len(made["added"]), "refused": made["refused"][:20], "skipped": parsed["skipped"]}

    def _migration(self, req: Dict[str, Any]) -> "authenticator.Migration":
        """The accounts in what the person sent: pasted links or secrets (`text`) and pictures of a QR code (`images`, base64). Nothing is kept between the preview and the import."""
        texts = [t for t in re.split(r"\s+", req.get("text") or "") if t] if isinstance(req.get("text"), str) else []
        if req.get("phone"):
            texts += self._offered_links()
        images = req.get("images") or []
        if not isinstance(images, list) or len(images) > 12:
            raise WalletError("send up to 12 pictures")
        try:
            for blob in images:
                texts += authenticator.scan_image(base64.b64decode(str(blob), validate=False))
            return authenticator.read_many(texts)
        except authenticator.AuthenticatorError as e:
            raise WalletError(str(e)) from None

    OFFER_SECONDS = 600
    OFFER_MAX = 24

    def _offered_links(self) -> List[str]:
        self._offered = [(t, s) for t, s in self._offered if self.clock() - t < self.OFFER_SECONDS]
        return [s for _, s in self._offered]

    def authenticator_offer(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """A phone hands over a link it scanned. It is kept in memory for a few minutes; the vault is changed only when the person confirms on this PC."""
        text = req.get("text")
        if not isinstance(text, str) or not text.strip():
            raise WalletError("send the text of the QR code")
        try:
            authenticator.read(text)
        except authenticator.AuthenticatorError as e:
            raise WalletError(str(e)) from None
        links = self._offered_links()
        if text.strip() not in links:
            if len(links) >= self.OFFER_MAX:
                raise WalletError("too many parts are waiting: confirm or wait a few minutes")
            self._offered.append((self.clock(), text.strip()))
        return {"progress": authenticator.progress(self._offered_links())}

    def authenticator_waiting(self) -> Dict[str, Any]:
        """What the phone has handed over so far, for the wallet page (no secrets)."""
        links = self._offered_links()
        return {"count": len(links), "progress": authenticator.progress(links)}

    def authenticator_scan(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """One frame of the PC's camera: the links read in it added to those already read, and how far the export has come."""
        have = [t for t in (req.get("have") or []) if isinstance(t, str)][:24]
        try:
            found = authenticator.scan_image(base64.b64decode(str(req.get("image") or ""), validate=False))
        except authenticator.AuthenticatorError as e:
            raise WalletError(str(e)) from None
        for t in found:
            try:
                authenticator.read(t)
            except authenticator.AuthenticatorError:
                continue
            if t not in have and len(have) < 24:
                have.append(t)
        return {"links": have, "progress": authenticator.progress(have)}

    def authenticator_preview(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """What was read, without the secrets: the person confirms the sites before anything is kept. A login of the vault that could take the secret is offered for each account."""
        mig = self._migration(req)
        logins = [{"id": e["id"], "label": e["label"], "hosts": e["hosts"]} for e in self._vault().entries() if e["kind"] == "login"]
        return {"accounts": authenticator.preview(mig), "logins": logins}

    def authenticator_import(self, req: Dict[str, Any]) -> Dict[str, Any]:
        choices = req.get("choices")
        if not isinstance(choices, list) or not choices:
            raise WalletError("choose at least one account")
        done = authenticator.import_into_vault(self._vault(), self._migration(req), [c for c in choices if isinstance(c, dict)])
        if req.get("phone") and (done["created"] or done["merged"]):
            self._offered = []                                       # what the phone handed over has been used
        return {"created": len(done["created"]), "merged": len(done["merged"]), "refused": done["refused"][:20]}

    def delete_entry(self, entry_id: Any) -> Dict[str, Any]:
        entry_id = str(entry_id or "")
        for s in self._payments().systems():
            if s.get("vault_entry") == entry_id:
                raise WalletError(f"the payment system '{s['id']}' uses this entry: remove the system first")
        return {"deleted": self._vault().delete(entry_id)}

    # -- the payment systems ---------------------------------------------------------------------

    def put_system(self, req: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(req.get("credential_kind") or "")
        entry = str(req.get("vault_entry") or "")
        if kind in VAULT_KINDS:
            try:
                found = self._vault().describe(entry)
            except VaultError:
                raise WalletError(f"there is no vault entry '{entry}'") from None
            if found["kind"] != ("card" if kind == "vault_card" else "login"):
                raise WalletError(f"a {kind.replace('vault_', '')} system needs a {'card' if kind == 'vault_card' else 'login'} entry")
        system = PaymentSystem(system_id=str(req.get("id") or ""), name=str(req.get("name") or ""), kind=str(req.get("kind") or "payment system"),
                               credential_kind=kind, currency=str(req.get("currency") or ""), provider_terms_url=str(req.get("terms_url") or ""),
                               provider_terms_checked_on=str(req.get("terms_checked_on") or ""),
                               revoke_instructions=str(req.get("how_to_revoke") or ""), notes=str(req.get("notes") or ""), vault_entry=entry)
        self._payments().register_system(system)
        return {"system": system.system_id}

    def remove_system(self, system_id: Any) -> Dict[str, Any]:
        return {"removed": self._payments().remove_system(str(system_id or ""))}

    # -- the waiver ------------------------------------------------------------------------------

    def phrase(self, req: Dict[str, Any]) -> Dict[str, Any]:
        """The declaration to type or paste, for this name and amount, so the person can copy it."""
        lang = req.get("lang") if req.get("lang") in ("it", "en") else "it"
        name, amount = str(req.get("name") or "").strip(), str(req.get("amount") or "").strip()
        if not name or not amount:
            raise WalletError("write your name and the amount first")
        parse_amount(amount)
        return {"phrase": required_phrase(name, amount, lang), "lang": lang}

    def grant(self, req: Dict[str, Any]) -> Dict[str, Any]:
        names = req.get("retyped_names") if isinstance(req.get("retyped_names"), dict) else {}
        intervals = req.get("typing_intervals_ms")
        try:
            waiver = self._payments().grant_waiver(
                str(req.get("system_id") or ""), user_name=str(req.get("user_name") or ""), typed_text=str(req.get("typed_text") or ""),
                per_payment=str(req.get("per_payment") or ""), cumulative=str(req.get("cumulative") or ""),
                read_to_end=req.get("read_to_end") is True, release_ack=req.get("release_ack") is True,
                retyped_names={str(k): str(v) for k, v in names.items()}, pasted=req.get("pasted") is True,
                ttl_days=_days(req.get("ttl_days")), lang=req.get("lang") if req.get("lang") in ("it", "en") else "it",
                typing_intervals_ms=[int(x) for x in intervals][:2000] if isinstance(intervals, list) else None,
                sites=[str(x) for x in req["sites"]] if isinstance(req.get("sites"), list) else None)
        except DossierUnavailable as e:
            raise WalletError(str(e)) from None
        except ValueError as e:
            raise WalletError(str(e)) from None
        except KeyError as e:
            raise WalletError(str(e.args[0]) if e.args else "unknown payment system") from None
        return {"waiver": {k: waiver[k] for k in ("waiver_id", "system_id", "granted_at", "expires_at")}}

    def revoke(self, system_id: Any) -> Dict[str, Any]:
        """Ends the waiver of one system, or of every system when none is named: the kill switch."""
        return {"ended": self._payments().revoke(str(system_id) if system_id else None)}

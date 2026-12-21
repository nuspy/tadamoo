"""The commands that start with a slash, carried out for the terminal (`tadamoo`, and a line that starts with the prefix): what the Chat's message box does with them
(serve/web/slash.js), done here from the conversation's record and answered as lines of text, so that the terminal has only to print them.

`run` answers `{"lines": [...], "send": text or None, "action": None, "value": None}`: the lines are printed; `send` is a message for the model (a command that is a
request, or the text that follows `/plan`); `action` is what only the terminal can do (`new_session`, `copy`, `export`, `switch`) with its `value`."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from serve.agent_runs import RunError
from tadamoo import slash_catalog as sc
from tadamoo.rag.choice import parse_command as rag_command

WAIT_S = 180.0


def same_folder(a: Any, b: Any) -> bool:
    """Two paths of one folder, whatever the case, the slash or a closing one."""
    norm = lambda p: str(p or "").replace("\\", "/").rstrip("/").lower()
    return bool(norm(a)) and norm(a) == norm(b)


class CliCommands:
    def __init__(self, sessions: Callable[[], Any], inference: Callable[[], Any], plans: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 skills: Optional[Callable[[], List[Dict[str, Any]]]] = None, personal: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                 model: Optional[Callable[[], str]] = None, wallet: Optional[Callable[[], Dict[str, Any]]] = None,
                 skills_route: Optional[Callable[[str, str, Dict[str, Any]], tuple]] = None) -> None:
        self.sessions, self.inference, self.plans, self.skills, self.personal, self.model, self.wallet = sessions, inference, plans, skills, personal, model, wallet
        self.skills_route = skills_route
        self._waiting: Dict[str, Dict[str, Any]] = {}          # conversation id -> what /install-skill read and waits for a yes
        self._learning: Dict[str, int] = {}                    # conversation id -> the request from which a skill is learned

    # -- the list the terminal draws its menu from --------------------------------------------------------------------------------------------

    def listing(self, lang: str = "it") -> Dict[str, Any]:
        lang = sc.lang_of(lang)
        skills = []
        for s in (self.skills() if self.skills else []):
            name = str(s.get("name") or "")
            if name and sc.find(name.lower()) is None:
                skills.append({"name": name, "alias": [], "args": "", "kind": "skill", "text": str(s.get("description") or "")[:200], "id": str(s.get("id") or name)})
        return {"lang": lang, "commands": sc.commands(lang), "skills": skills}

    # -- one line -----------------------------------------------------------------------------------------------------------------------------

    def run(self, sid: str, line: Any, lang: str = "it") -> Dict[str, Any]:
        lang = sc.lang_of(lang)
        text = str(line or "").strip()
        if not text.startswith("/"):
            raise RunError("A command starts with a slash.", "bad_command")
        word, _, rest = text[1:].partition(" ")
        word, rest = word.lower(), rest.strip()
        name = sc.find(word)
        if name is None:
            skill = next((s for s in (self.skills() if self.skills else []) if str(s.get("name") or "").lower() == word), None)
            if skill is not None:
                return self._out(send=sc.skill_prompt(str(skill.get("id") or skill.get("name")), rest))
            return {**self._out([sc.words(lang, "unknown", word)]), "unknown": True}
        kind = sc.COMMANDS[name][2]
        return getattr(self, "_k_" + kind)(sid, name, rest, lang)

    @staticmethod
    def _out(lines: Optional[List[str]] = None, send: Optional[str] = None, action: Optional[str] = None, value: Any = None) -> Dict[str, Any]:
        return {"lines": lines or [], "send": send, "action": action, "value": value}

    def _say(self, lang: str, it: str, en: str) -> str:
        return it if lang == "it" else en

    # -- the kinds ----------------------------------------------------------------------------------------------------------------------------

    def _k_help(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        lines = []
        for c in sc.commands(lang):
            names = " ".join("/" + n for n in [c["name"], *c["alias"]])
            lines.append(f"{names}{(' ' + c['args']) if c['args'] else ''}  -  {c['text']}")
        skills = self.listing(lang)["skills"]
        if skills:
            lines.append(self._say(lang, "Skill trovate su questo PC:", "Skills found on this PC:"))
            lines += [f"/{s['name']}  -  {s['text']}" for s in skills]
        return self._out(lines)

    def _k_new_session(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        return self._out([self._say(lang, "Nuova conversazione.", "New conversation.")], action="new_session")

    def _k_model(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        try:
            model = self.model() if self.model else ""
        except Exception:
            model = ""
        return self._out([self._say(lang, f"Modello: {model}", f"Model: {model}") if model else self._say(lang, "Nessun modello caricato.", "No model is loaded.")])

    def _k_effort(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        if not rest:
            now = mgr.get(sid).get("effort") or ""
            return self._out([self._say(lang, f"Ragionamento: {now or 'alto (predefinito)'}. Scrivi /effort none|low|medium|high|xhigh|max|auto per cambiarlo.",
                                        f"Thinking: {now or 'high (default)'}. Write /effort none|low|medium|high|xhigh|max|auto to change it.")])
        want = rest.lower()
        if want not in sc.EFFORT_NAMES:
            return self._out([self._say(lang, "Livelli: none, low, medium, high, xhigh, max, auto.", "Levels: none, low, medium, high, xhigh, max, auto.")])
        level = sc.EFFORT_NAMES[want]
        mgr.set_effort(sid, level)
        return self._out([self._say(lang, f"Ragionamento: {level or 'alto (predefinito)'}", f"Thinking: {level or 'high (default)'}")])

    def _k_mode(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        if not rest:
            return self._out([self._say(lang, f"Modalità: {mgr.get(sid).get('mode')}. Scrivi /mode plan|read|ask|auto per cambiarla.", f"Mode: {mgr.get(sid).get('mode')}. Write /mode plan|read|ask|auto to change it.")])
        want = sc.MODE_NAMES.get(rest.lower())
        if want is None:
            return self._out([self._say(lang, "Modalità: plan, read, ask, auto.", "Modes: plan, read, ask, auto.")])
        mgr.set_mode(sid, want)
        return self._out([self._say(lang, f"Modalità: {want}", f"Mode: {want}")])

    def _k_plan(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        self.sessions().set_mode(sid, "plan")
        return self._out([self._say(lang, "Modalità: plan", "Mode: plan")], send=rest or None)

    def _k_settings(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        got = self.inference().get("session", sid)
        lines = [self._say(lang, f"Profilo: {got['profile'].get('name') or 'Machine Default'}", f"Profile: {got['profile'].get('name') or 'Machine Default'}")]
        for f in got.get("fields") or []:
            mark = "" if f.get("from") == "profile" else self._say(lang, "  (modificato qui)", "  (changed here)")
            lines.append(f"  {f['key']}: {'-' if f.get('value') is None else f['value']}{mark}")
        lines.append(self._say(lang, "Funzioni:", "Functions:"))
        for f in got.get("functions") or []:
            mark = "" if f.get("from") == "profile" else self._say(lang, "  (modificato qui)", "  (changed here)")
            lines.append(f"  {f['label'][lang]}: {f['value'] if f.get('value') else '-'}{mark}")
        return self._out(lines)

    def _k_slash(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        before = max([e.get("seq", 0) for e in mgr.events(sid, 0).get("events", [])] or [0])
        cid = mgr.slash(sid, name, rest)["id"]
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            for e in mgr.events(sid, before).get("events", []):
                if e.get("event") == "command" and e.get("id") == cid:
                    if not e.get("ok"):
                        return self._out([sc.words(lang, "error", e.get("error") or "")])
                    return self._out(sc.render(name, e.get("data") or {}, lang))
            time.sleep(0.2)
        return self._out([sc.words(lang, "error", self._say(lang, "nessuna risposta", "no answer"))])

    def _k_ask(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        if name == "research" and not rest:
            return self._out([self._say(lang, "Scrivi la domanda: /research <domanda>", "Write the question: /research <question>")])
        return self._out(send=sc.ASK[name](rest))

    def _k_council(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        if not rest:
            return self._out([self._say(lang, "Scrivi la domanda: /council <domanda>", "Write the question: /council <question>")])
        return self._out(send="/council " + rest)

    def _k_rag(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        asked = rag_command("/rag " + rest if rest else "/rag")
        if asked is None:
            return self._out([self._say(lang, "Uso: /rag [nome | off [nome]]", "Use: /rag [name | off [name]]")])
        return self._out(self.sessions().rag_lines(sid, *asked))

    def _k_rename(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        if not rest:
            return self._out([self._say(lang, "Scrivi il nome: /rename <nome>", "Write the name: /rename <name>")])
        self.sessions().rename(sid, rest)
        return self._out([self._say(lang, f"Rinominata: {rest}", f"Renamed: {rest}")])

    def _k_branch(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        mgr = self.sessions()
        turns = int(mgr.history(sid).get("turns") or 0)
        if turns < 1:
            return self._out([self._say(lang, "Non c'è ancora niente da copiare.", "There is nothing to copy yet.")])
        child = mgr.branch(sid, turns)
        return self._out([self._say(lang, "Ramo creato: la conversazione è questa.", "Branch made: this is the conversation now.")], action="switch", value=child["id"])

    def _k_branches(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """Every conversation under the one it was branched from, with the request it was branched after; the open one is marked."""
        lines: List[str] = []

        def walk(node: Dict[str, Any], depth: int) -> None:
            origin = node.get("branched_from") or {}
            after = self._say(lang, f"dopo la richiesta {origin.get('turn')}", f"after request {origin.get('turn')}") if origin.get("turn") else ""
            asked = f" «{origin['request']}»" if origin.get("request") else ""
            lines.append("  " * depth + f"{node.get('title') or node['id']}  ({node.get('turns') or 0} " + self._say(lang, "turni", "turns") + ")"
                         + (f"  {after}{asked}" if after else "") + ("  *" if node["id"] == sid else ""))
            for child in node.get("children") or []:
                walk(child, depth + 1)

        for root in self.sessions().tree().get("roots") or []:
            walk(root, 0)
        return self._out(lines or [self._say(lang, "Nessuna conversazione.", "No conversation.")])

    def _k_rewind(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """The person's requests, numbered; a number takes the conversation back to the end of that request. What cannot be undone is said first, and `yes` goes on anyway."""
        mgr = self.sessions()
        asked = [" ".join(str(m.get("content") or "").split()) for m in mgr.history(sid).get("messages", []) if m.get("role") == "user"]
        number, _, answer = rest.partition(" ")
        if not number.isdigit():
            if not asked:
                return self._out([self._say(lang, "Non c'è ancora niente a cui tornare.", "There is nothing to go back to yet.")])
            return self._out([f"{i}. {text[:70]}" for i, text in enumerate(asked, 1)]
                             + [self._say(lang, "Scrivi /rewind <numero> per tornare alla fine di una richiesta.", "Write /rewind <number> to go back to the end of a request.")])
        n = int(number)
        if not 1 <= n <= len(asked):
            return self._out([self._say(lang, f"Scegli un numero da 1 a {len(asked)}.", f"Choose a number from 1 to {len(asked)}.")])
        try:
            impact = mgr.back_impact(sid, n)
            if impact.get("needs_yes") and answer.strip().lower() not in ("yes", "si", "sì"):
                lines = [self._say(lang, f"Tornare alla richiesta {n} toglie {impact['removes']['requests']} richieste. Queste azioni restano fatte:",
                                   f"Going back to request {n} takes off {impact['removes']['requests']} requests. These actions stay done:")]
                lines += ["  - " + str((a.get("what") or a.get("tool")) if isinstance(a, dict) else a) for a in (impact.get("not_undone") or [])[:10]]
                return self._out(lines + [self._say(lang, f"Per tornare lo stesso: /rewind {n} yes", f"To go back anyway: /rewind {n} yes")])
            mgr.go_back(sid, n)
        except RunError as exc:
            return self._out([sc.words(lang, "error", str(exc))])
        return self._out([self._say(lang, f"Conversazione tornata alla fine della richiesta {n}. Una copia di com'era resta nella cartella della conversazione; i file cambiati non sono rimessi: vedi /checkpoints.",
                                    f"The conversation went back to the end of request {n}. A copy of how it was stays in the conversation's folder; changed files are not put back: see /checkpoints.")])

    def _k_checkpoints(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """The mode and the list of file checkpoints; a mode word sets the mode, `restore <number>` puts the files back."""
        from serve import checkpoints_api
        word, _, arg = rest.partition(" ")
        word = word.lower()
        rec = self.sessions().get(sid)
        try:
            if word in ("restore", "ripristina"):
                checkpoints_api._idle(rec)
                rows = checkpoints_api.listing(rec)["checkpoints"]
                if not arg.strip().isdigit() or not 1 <= int(arg) <= len(rows):
                    return self._out([self._say(lang, "Scrivi /checkpoints restore <numero> con un numero dell'elenco.", "Write /checkpoints restore <number> with a number from the list.")])
                got = checkpoints_api.restore(rec, rows[int(arg) - 1]["id"])
                lines = [self._say(lang, f"File rimessi com'erano al punto {arg}; lo stato di prima è tenuto come punto {got.get('safety_checkpoint')}.",
                                   f"Files put back as they were at point {arg}; the state before is kept as point {got.get('safety_checkpoint')}.")]
                if got.get("not_undone"):
                    lines.append(self._say(lang, "Restano fatte:", "Stay done:"))
                    lines += ["  - " + str(a.get("what") or a.get("tool")) for a in got["not_undone"][:10]]
                return self._out(lines)
            if word:
                checkpoints_api.set_mode(word)
            got = checkpoints_api.listing(rec)
        except RunError as exc:
            return self._out([sc.words(lang, "error", str(exc))])
        lines = [self._say(lang, f"Punti di ripristino: {got.get('mode')} (on, soft, off, default).", f"Checkpoints: {got.get('mode')} (on, soft, off, default).")]
        for i, c in enumerate(got["checkpoints"], 1):
            when = time.strftime("%d/%m %H:%M", time.localtime(c["time"])) if isinstance(c.get("time"), (int, float)) and c["time"] else str(c.get("time") or "")
            lines.append(f"{i}. {when}  {c.get('description') or ''}  ({c.get('files')} file)")
        if got["checkpoints"]:
            lines.append(self._say(lang, "Scrivi /checkpoints restore <numero> per rimettere i file a uno.", "Write /checkpoints restore <number> to put the files back to one."))
        return self._out(lines)

    def _k_diff(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """What the conversation changed in its copy of the folder; a number or a path shows the lines of one file."""
        mgr = self.sessions()
        status = {"added": self._say(lang, "nuovo", "added"), "modified": self._say(lang, "cambiato", "modified"), "deleted": self._say(lang, "tolto", "deleted")}
        try:
            rows = mgr.copy_changes(sid)["changes"]
            if rest:
                path = rows[int(rest) - 1]["path"] if rest.isdigit() and 1 <= int(rest) <= len(rows) else rest
                text = mgr.copy_diff(sid, path)["diff"]
                return self._out(text.splitlines() or [self._say(lang, "Nessuna differenza.", "No difference.")])
        except RunError as exc:
            if exc.code == "no_copy":
                return self._out([self._say(lang, "Questa conversazione lavora nella cartella stessa, non in una copia: non c'è niente da confrontare.",
                                            "This conversation works in the folder itself, not in a copy: there is nothing to compare.")])
            return self._out([sc.words(lang, "error", str(exc))])
        if not rows:
            return self._out([self._say(lang, "Nessuna modifica.", "No changes.")])
        return self._out([f"{i}. {status.get(r.get('status'), r.get('status'))}  {r['path']}" for i, r in enumerate(rows, 1)]
                         + [self._say(lang, "Scrivi /diff <numero> per vedere le righe di un file.", "Write /diff <number> to see the lines of a file.")])

    def _k_wallet(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """What the wallet holds, as names only: the entries, the payment systems and the permission levels. A value is never printed here."""
        if self.wallet is None:
            return self._out([self._say(lang, "Il portafoglio non è disponibile.", "The wallet is not available.")])
        got = self.wallet()
        lines = [self._say(lang, "Voci:", "Entries:")]
        lines += [f"  {e.get('label') or e.get('id')}  ({e.get('kind')})" for e in got.get("entries") or []] or ["  -"]
        lines.append(self._say(lang, "Sistemi di pagamento:", "Payment systems:"))
        lines += [f"  {s.get('label') or s.get('name') or s.get('id')}" + ("  " + self._say(lang, "(esonero attivo)", "(waiver active)") if s.get("waiver") else "") for s in got.get("systems") or []] or ["  -"]
        if got.get("rule_of_two"):
            lines.append(f"Rule of Two: {got['rule_of_two'].get('level')}")
        browser = got.get("browser") or {}
        if "enabled" in browser:
            lines.append(self._say(lang, "Browser: " + ("acceso" if browser.get("enabled") else "spento"), "Browser: " + ("on" if browser.get("enabled") else "off")))
        lines += [str(p) for p in got.get("problems") or []]
        return self._out(lines)

    def _k_installskill(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """The panel of Settings > Skills as lines: the list, on and off, remove, an address or a built-in name read first (what it brings and weighs) and installed with `yes`."""
        if self.skills_route is None:
            return self._out([self._say(lang, "Le skill non sono disponibili.", "Skills are not available.")])
        route, say = self.skills_route, self._say
        words = rest.split()
        verb = words[0].lower() if words else ""
        yes = lambda w: w.lower() in ("yes", "si", "sì")

        def fail(body: Dict[str, Any]) -> Dict[str, Any]:
            return self._out([sc.words(lang, "error", str((body.get("error") or {}).get("message") or "?"))])
        if not words or verb in ("list", "lista", "ls"):
            code, body = route("GET", "/api/skills", {})
            rows = body.get("skills") or []
            return self._out([f"{r.get('name')}  [{r.get('state')}]" for r in rows] + [say(lang, "Scrivi /install-skill <indirizzo o nome> per installarne una.", "Write /install-skill <address or name> to install one.")]
                             if rows else [say(lang, "Nessuna skill.", "No skill.")])
        if verb in ("on", "off", "enable", "disable") and len(words) > 1:
            on = verb in ("on", "enable")
            code, body = route("POST", "/api/skills/" + ("enable" if on else "disable"), {"name": " ".join(words[1:])})
            return self._out([say(lang, "Accesa." if on else "Spenta.", "Turned on." if on else "Turned off.")]) if code == 200 else fail(body)
        if verb in ("remove", "delete", "togli") and len(words) > 1:
            if not yes(words[-1]) or len(words) < 3:
                return self._out([say(lang, f"Togliere «{' '.join(words[1:])}» non si disfa. Per farlo: /install-skill remove {' '.join(words[1:])} yes",
                                      f"Removing “{' '.join(words[1:])}” cannot be undone. To do it: /install-skill remove {' '.join(words[1:])} yes")])
            code, body = route("POST", "/api/skills/remove", {"name": " ".join(words[1:-1])})
            return self._out([say(lang, "Tolta.", "Removed.")]) if code == 200 else fail(body)
        if verb == "update" and len(words) > 1:
            code, body = route("POST", "/api/skills/update", {"name": " ".join(words[1:])})
            return self._out([say(lang, "Aggiornamento controllato: " + str(body)[:200], "Update checked: " + str(body)[:200])]) if code == 200 else fail(body)
        waiting = self._waiting.get(sid)
        if len(words) == 1 and yes(verb):
            if not waiting:
                return self._out([say(lang, "Non c'è niente da installare: scrivi prima un indirizzo o un nome.", "Nothing waits to be installed: write an address or a name first.")])
            self._waiting.pop(sid, None)
            code, body = route("POST", "/api/skills/install", waiting["request"])
            return self._out([say(lang, "Installazione avviata: /install-skill list dice come va.", "Installing: /install-skill list says how it goes.")]) if code == 200 else fail(body)
        if verb == "discard":
            if waiting and waiting.get("token"):
                route("POST", "/api/skills/discard", {"token": waiting["token"]})
            self._waiting.pop(sid, None)
            return self._out([say(lang, "Lasciata.", "Dropped.")])
        code, body = route("GET", "/api/skills", {})
        built = next((r for r in body.get("skills") or [] if str(r.get("name") or "").lower() == rest.lower()), None)
        if built is not None:
            if built.get("state") != "not_installed":
                return self._out([say(lang, f"{built['name']} è già installata.", f"{built['name']} is installed already.")])
            self._waiting[sid] = {"request": {"names": [built["name"]]}}
            return self._out([f"{built['name']}", say(lang, "Per installarla: /install-skill yes", "To install it: /install-skill yes")])
        code, plan = route("POST", "/api/skills/plan", {"address": rest})
        if code != 200:
            return fail(plan)
        lines, ok = [], []
        for c in plan.get("candidates") or []:
            lines.append(f"{c.get('name')}  ({c.get('kind')})" + (f"  {c.get('description')}" if c.get("description") else ""))
            for w in (c.get("warnings") or []):
                lines.append(f"  ! {w}")
            for b in (c.get("blockers") or []):
                lines.append(say(lang, f"  non si può installare: {b}", f"  cannot be installed: {b}"))
            if c.get("error"):
                lines.append(f"  {c['error']}")
            elif not c.get("blockers"):
                ok.append(c["id"])
        if not ok:
            return self._out(lines or [say(lang, "Non ho trovato skill a quell'indirizzo.", "No skill found at that address.")])
        self._waiting[sid] = {"request": {"token": plan.get("token"), "only": ok}, "token": plan.get("token")}
        return self._out(lines + [say(lang, "Quello che portano è sopra: per installare /install-skill yes, per lasciare /install-skill discard.",
                                       "What they bring is above: to install /install-skill yes, to drop /install-skill discard.")])

    def _k_skilluse(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """A personal skill runs in this conversation; the values are `field=value` words. The terminal goes on to show the run."""
        rows = self.personal() if self.personal else []
        if not rest.strip():
            return self._out([f"{r.get('slug') or r.get('id')}  -  {r.get('name') or ''}  {r.get('description') or ''}".rstrip() for r in rows]
                             or [self._say(lang, "Nessuna skill personale.", "No personal skill.")])
        import shlex
        try:
            words = shlex.split(rest)
        except ValueError:
            words = rest.split()
        from tadamoo.personal_skills.find import find
        values = {w.split("=", 1)[0]: w.split("=", 1)[1] for w in words if "=" in w}
        row, candidates = find(rows, " ".join(w for w in words if "=" not in w))               # the name, a part of it, a near spelling, or what it does
        if row is None:
            if candidates:
                return self._out([self._say(lang, "Quale intendi? Scrivi /skilluse e il nome esatto:", "Which one do you mean? Write /skilluse and the exact name:")]
                                 + [f"{r.get('slug') or r.get('id')}  -  {r.get('name') or ''}  {r.get('description') or ''}".rstrip() for r in candidates])
            return self._out([self._say(lang, f"Nessuna skill personale corrisponde a «{rest.strip()}».", f"No personal skill matches “{rest.strip()}”.")])
        try:
            self.sessions().run_skill(sid, row.get("slug") or row.get("id"), values)
        except RunError as exc:
            return self._out([sc.words(lang, "error", str(exc))])
        return self._out([self._say(lang, f"Skill avviata: {row.get('name') or row.get('slug')}", f"Skill started: {row.get('name') or row.get('slug')}")], action="follow")

    def _k_learnstart(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        asked = [m for m in self.sessions().history(sid).get("messages", []) if m.get("role") == "user"]
        self._learning[sid] = len(asked) + 1
        return self._out([self._say(lang, f"Da ora le richieste (dalla {self._learning[sid]}) servono per una skill personale: /stop-learn-skill quando hai finito.",
                                    f"From now the requests (from number {self._learning[sid]}) are for a personal skill: /stop-learn-skill when you are done.")])

    def _k_learnstop(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        start = self._learning.pop(sid, 0)
        asked = [m for m in self.sessions().history(sid).get("messages", []) if m.get("role") == "user"]
        if not start:
            return self._out([self._say(lang, "Non stai imparando una skill: scrivi prima /start-learn-skill.", "No skill is being learned: write /start-learn-skill first.")])
        if len(asked) < start:
            return self._out([self._say(lang, "Dopo /start-learn-skill non hai fatto richieste.", "You made no request after /start-learn-skill.")])
        return self._out([self._say(lang, f"Chiedo una skill dalle richieste da {start} a {len(asked)}.", f"Asking for a skill from requests {start} to {len(asked)}.")],
                         send=(f"Make a personal skill from my requests number {start} to {len(asked)} of this conversation: what I asked and what you did to answer. "
                               "Use your tool for personal skills; give it a short name, say which values it takes (the parameters) and show me the result before you keep it."))

    def _k_resume(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        """The conversations of this conversation's folder, newest use first (`/resume all`: of every folder); a number moves to one, and the terminal
        shows its history. Only a conversation with something said in it is listed, and the open one."""
        here = str(self.sessions().get(sid).get("workspace") or "")
        everywhere = rest.strip().lower() == "all"
        rows = [r for r in self.sessions().view().get("sessions", [])
                if r.get("state") != "closed" and not r.get("ask_only") and (r["id"] == sid or r.get("turns"))
                and (everywhere or same_folder(r.get("workspace"), here))]
        rows.sort(key=lambda r: r.get("updated") or 0, reverse=True)
        rows = rows[:20]
        if rest.isdigit() and 1 <= int(rest) <= len(rows):
            chosen = rows[int(rest) - 1]
            return self._out([self._say(lang, f"Conversazione: {chosen.get('title') or chosen['id']}", f"Conversation: {chosen.get('title') or chosen['id']}")], action="resume", value=chosen["id"])
        if not rows:
            return self._out([self._say(lang, "Nessun'altra conversazione.", "No other conversation.")])
        lines = []
        for i, r in enumerate(rows, 1):
            when = time.strftime("%d/%m %H:%M", time.localtime(r.get("updated") or 0))
            where = f"  [{r.get('workspace')}]" if everywhere else ""
            lines.append(f"{i}. {r.get('title') or r['id']}  ({when}, {self._say(lang, 'turni', 'turns')} {r.get('turns') or 0}){where}" + ("  *" if r["id"] == sid else ""))
        return self._out(lines + [self._say(lang, "Scrivi /resume <numero> per passare a una, /resume all per quelle di tutte le cartelle.",
                                            "Write /resume <number> to move to one, /resume all for those of every folder.")])

    def _k_stop(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        self.sessions().cancel(sid)
        return self._out([self._say(lang, "Fermata.", "Stopped.")])

    def _k_plans(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        rows = self.plans() if self.plans else []
        return self._out([f"{r.get('plan_id')}  {r.get('title')}  [{r.get('state') or ''}]" for r in rows] or [self._say(lang, "Nessun piano.", "No plan.")])

    def _k_skills(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        rows = self.personal() if self.personal else []
        return self._out([f"{r.get('slug') or r.get('id')}  -  {r.get('name') or ''}  {r.get('description') or ''}".rstrip() for r in rows]
                         or [self._say(lang, "Nessuna skill personale.", "No personal skill.")])

    def _k_copy(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        answers = [m["content"] for m in self.sessions().history(sid).get("messages", []) if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip()]
        n = max(1, int(rest)) if rest.isdigit() else 1
        if n > len(answers):
            return self._out([self._say(lang, "Non c'è una risposta da copiare.", "There is no answer to copy.")])
        return self._out([self._say(lang, "Copiata negli appunti.", "Copied to the clipboard.")], action="copy", value=answers[-n])

    def _k_export(self, sid: str, name: str, rest: str, lang: str) -> Dict[str, Any]:
        parts = []
        for m in self.sessions().history(sid).get("messages", []):
            if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"].strip():
                parts.append(("[" + m["role"] + "]\n") + m["content"].strip())
        if not parts:
            return self._out([self._say(lang, "La conversazione è vuota.", "The conversation is empty.")])
        return self._out(action="export", value="\n\n".join(parts) + "\n")

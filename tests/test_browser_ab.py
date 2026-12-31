"""The browser tools on agent-browser (tadamoo/browser_ab.py) against a stand-in program that prints JSON answers (tests/fake_agent_browser.py): no real browser starts. What is checked: the page is
described as the tools always describe it, each tool sends the command it should, a vault value reaches the program on its standard input only and only to the site that receives it (a
payment provider's frame is a site of its own), the page text hides what was typed, the person's rules (private addresses, permission levels, consent banners, dialogs, downloads, pictures) are the
same ones as with TaDaMoo's own driver, and the program's errors come back as advice. The real program is driven by the same tests as the other driver in tests/test_browser.py."""
import json
import os
import sys
from pathlib import Path

import pytest

from tadamoo import browser_consent as bc
from tadamoo.browser import BrowserError, register_browser_tools
from tadamoo.browser_ab import AbCli, AgentBrowser, parse_snapshot
from tadamoo.secrets_broker import SecretsBroker
from tadamoo.tools.registry import ToolRegistry

FAKE = str(Path(__file__).resolve().parent / "fake_agent_browser.py")
SHOP, PAY = "93.184.216.34", "151.101.1.1"                                  # addresses on the internet (no name to look up)

PAGE = """- heading "Checkout" [level=1, ref=e1]
- textbox "Email" [ref=e2]
- textbox "Password" [ref=e3]
- combobox [expanded=false, ref=e4] hint="name:c": Italy
  - option "Italy" [selected, ref=e9]
  - option "France" [ref=e10]
- checkbox "I agree" [checked=false, ref=e5]
- link "A link" [ref=e6, url=https://%s/other?x=1]
- button "Buy" [ref=e7]
- Iframe "payment" [ref=e8]
  - heading "Pay frame" [level=1, ref=e11]
  - textbox "Card number" [ref=e13]
  - button "Pay now" [ref=e12]
""" % SHOP


def snapshot(value="", url=f"https://{SHOP}/checkout"):
    text = PAGE.replace('- textbox "Card number" [ref=e13]', '- textbox "Card number" [ref=e13]' + (f": {value}" if value else ""))
    return {"snapshot": text, "origin": f"https://{SHOP}/"}


class Rig:
    def __init__(self, tmp_path, responses=None, secrets=None, **kw):
        self.state = tmp_path / "state"
        self.state.mkdir(parents=True)
        self.responses = {"snapshot": snapshot(), "get url": {"url": f"https://{SHOP}/checkout"}, "get title": {"title": "Shop"}, "get text": {"text": "Checkout Italy France I agree"},
                          "dialog status": {"hasDialog": False}, "get attr @e2 type": {"value": "email"}, "get attr @e3 type": {"value": "password"}, "get attr @e13 type": {"value": "text"},
                          "get attr @e8 src": {"value": f"https://{PAY}/frame"}, "tab": {"tabs": [{"tabId": "t1", "active": True}]}, "screenshot": {"write_png": True}, **(responses or {})}
        self.write()
        os.environ["FAKE_AB_STATE"] = str(self.state)
        self.downloads = tmp_path / "downloads"
        self.downloads.mkdir(parents=True)
        self.cli = AbCli([sys.executable, FAKE], "tadamoo-test", tmp_path / "ab" / "config.json", tmp_path / "ab" / "home", executable="C:/edge.exe", downloads=str(self.downloads), timeout=20)
        self.secrets = secrets or SecretsBroker({"CARD": "4242 4242 4242 4242", "OPEN": "open-value"}, {"CARD": [PAY]})
        self.asked, self.answer, self.auto, self.audit = [], False, False, []
        self.browser = AgentBrowser(self.cli, headless=True, mask=self.secrets.mask_secrets, confirm=lambda tool, details: (self.asked.append((tool, details)), self.answer)[1],
                                    audit=lambda k, d: self.audit.append((k, d)), auto=lambda: self.auto, rules=lambda: [], sleep=lambda s: None, **kw)
        self.registry = ToolRegistry(default_timeout=None)
        self.pictures = []

        def keep(data, name):
            self.pictures.append((name, data))
            return {"id": "abc123def456", "name": name, "path": str(tmp_path / name)}

        register_browser_tools(self.registry, self.secrets, browser=self.browser, screenshots=keep)

    def write(self):
        (self.state / "responses.json").write_text(json.dumps(self.responses), encoding="utf-8")

    def set(self, key, value):
        self.responses[key] = value
        self.write()

    def calls(self):
        path = self.state / "calls.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def processes(self):
        return [c for c in self.calls() if "argv" in c]

    def batched(self):
        return [c["batch_command"] for c in self.calls() if "batch_command" in c]

    def sent(self, *words):
        """The processes that ran this command (not a batch)."""
        return [c for c in self.processes() if c["argv"][-len(words):] == list(words) or list(words) == [w for w in c["argv"] if w in words][:len(words)] and words[0] in c["argv"]]

    def call(self, name, **args):
        return self.registry.execute(name, args)


@pytest.fixture
def rig(tmp_path):
    yield Rig(tmp_path)


def test_the_snapshot_text_is_read_into_nodes_with_the_iframes_above_them():
    nodes = parse_snapshot(PAGE)
    by = {n["ref"]: n for n in nodes if n["ref"]}
    assert by["e2"]["role"] == "textbox" and by["e2"]["name"] == "Email"
    assert by["e4"]["value"] == "Italy" and by["e4"]["role"] == "combobox" and by["e9"]["attrs"] == ["selected", "ref=e9"]
    assert by["e6"]["url"].startswith(f"https://{SHOP}/other") and by["e13"]["frames"] == ["e8"] and by["e8"]["frames"] == []


def test_the_page_is_described_as_the_tools_always_describe_it(rig):
    out = rig.call("browser_open", url=f"https://{SHOP}/checkout")
    assert f"URL: https://{SHOP}/checkout" in out and "Title: Shop" in out
    assert '[1] input[email] "Email"' in out and '[2] input[password] "Password"' in out and "[3] select" in out and "choices: Italy; France" in out and "value=Italy" in out
    assert '[4] input[checkbox] "I agree" unchecked' in out and f'[5] link "A link" href={SHOP}/other' in out and '[6] button "Buy"' in out
    assert f'[7] input[text] "Card number" (in {PAY})' in out and f'[8] button "Pay now" (in {PAY})' in out
    assert "Checkout Italy France I agree" in out
    assert rig.processes()[0]["argv"][-1] == f"https://{SHOP}/checkout"                       # open <url>
    assert "--config" in rig.processes()[0]["argv"] and "--executable-path" in rig.processes()[0]["argv"] and "--headed" not in rig.processes()[0]["argv"]
    assert rig.processes()[0]["home"] == str(rig.cli.home)                                    # its sockets and state stay in TaDaMoo's folder


# -- a person's own words go in the arguments; the vault's never do ---------------------------------------------------------

def test_plain_text_is_filled_clicked_selected_and_pressed(rig):
    out = rig.call("browser_open", url=f"https://{SHOP}/checkout")
    rig.call("browser_type", ref=1, text="mario@example.com")
    assert rig.sent("fill", "@e2", "--", "mario@example.com")
    rig.call("browser_type", ref=1, text=" more", clear=False, submit=True)
    assert rig.sent("type", "@e2", "--", " more") and rig.sent("press", "Enter")
    rig.call("browser_click", ref=6)
    assert ["click", "@e7"] in rig.batched()
    rig.call("browser_select", ref=3, value="France")
    assert rig.sent("select", "@e4", "France")
    rig.call("browser_press", key="Tab")
    assert rig.sent("press", "Tab")
    rig.call("browser_back")
    assert rig.sent("back")


def test_a_file_goes_into_the_file_field_without_the_dialog(rig, tmp_path):
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4")
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    rig.call("browser_upload", path=str(cv))                                                  # no number: the page's first file field
    assert ["upload", "input[type=file]", str(cv)] in rig.batched()
    rig.call("browser_upload", path=str(cv), ref=1)
    assert ["upload", "@e2", str(cv)] in rig.batched()
    assert "not found" in rig.call("browser_upload", path="cv.pdf")["error"]                  # a relative or missing path is refused


def test_a_vault_value_goes_to_the_program_on_its_standard_input_and_only_to_the_site_that_gets_it(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    refused = rig.call("browser_type", ref=1, text="{{secret:CARD}}")                          # the e-mail field: the page's site, not the provider's
    assert PAY in refused["error"]
    assert not [c for c in rig.batched() if "4242 4242 4242 4242" in json.dumps(c)]
    rig.set("snapshot", snapshot(value="4242 4242 4242 4242"))                                   # the page now shows what was typed in the card field
    out = rig.call("browser_type", ref=7, text="{{secret:CARD}}")                               # the card field is in the provider's frame
    assert not isinstance(out, dict)
    sent = [c for c in rig.processes() if c["stdin"] and "4242 4242 4242 4242" in c["stdin"]]
    assert len(sent) == 1 and "batch" in sent[0]["argv"] and "--bail" in sent[0]["argv"] and "--omit-command" in sent[0]["argv"]
    assert ["fill", "@e13", "--", "4242 4242 4242 4242"] in rig.batched()
    assert "4242" not in json.dumps([p["argv"] for p in rig.processes()])                        # never in the arguments of any process
    assert "4242" not in out and "(set)" in out                                                   # nor in what the model reads: the field says it is set
    assert "4242" not in json.dumps(rig.audit)


def test_the_program_telling_back_the_command_is_not_trusted_to_keep_a_secret(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    rig.set("fill", {"__error__": {"error": "failed to fill with open-value", "code": "x"}})
    out = rig.call("browser_type", ref=1, text="{{secret:OPEN}}")
    assert "open-value" not in json.dumps(out) and "REDACTED" in json.dumps(out)


def test_a_login_from_the_vault_is_filled_in_on_its_site_only_and_never_shown(tmp_path):
    from tadamoo.vault import Vault
    vault = Vault(tmp_path / "vault")
    vault.put("mine", kind="login", fields={"username": "mario@example.com", "password": "hunter2-hunter2"}, hosts=[SHOP])
    vault.put("other", kind="login", fields={"username": "x@example.com", "password": "other-password-9"}, hosts=["example.org"])
    secrets = SecretsBroker()
    secrets.attach_vault(vault, ask_code=lambda who: "554433")
    rig = Rig(tmp_path / "r", secrets=secrets)
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    out = rig.call("browser_sign_in", entry="mine", submit=True)
    assert not isinstance(out, dict)
    assert ["fill", "@e2", "--", "mario@example.com"] in rig.batched() and ["fill", "@e3", "--", "hunter2-hunter2"] in rig.batched() and ["press", "Enter"] in rig.batched()
    argv = json.dumps([p["argv"] for p in rig.processes()])
    assert "hunter2" not in argv and "mario@example.com" not in argv                              # in no process's arguments
    assert "hunter2" not in out and "mario@example.com" not in out
    assert "may only be sent to" in rig.call("browser_sign_in", entry="other")["error"] or "example.org" in rig.call("browser_sign_in", entry="other")["error"]


def test_a_form_is_filled_in_one_run_of_the_program(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    before = len(rig.processes())
    out = rig.call("browser_fill", fields=[{"ref": 1, "value": "mario@example.com"}, {"ref": 3, "value": "France"}, {"ref": 4, "value": "true"}], then_click=6)
    assert out.startswith("Filled 3 of 3 fields. Then pressed [6].")
    done = [c for c in rig.batched() if c[0] in ("fill", "select", "check", "click")]
    assert done == [["fill", "@e2", "--", "mario@example.com"], ["select", "@e4", "--", "France"], ["check", "@e5"], ["click", "@e7"]]
    assert len([p for p in rig.processes()[before:] if p["stdin"] and '"fill"' in p["stdin"]]) == 1
    rig.set("select", {"__error__": {"error": "option_not_found", "code": "option_not_found"}})
    out = rig.call("browser_fill", fields=[{"ref": 1, "value": "a"}, {"ref": 3, "value": "Nowhere"}, {"ref": 4, "value": "true"}], then_click=6)
    assert "Filled 1 of 3 fields. Stopped at [3]" in out and "Then pressed" not in out          # the button is not pressed on a form filled halfway
    assert "needs `ref`" in rig.call("browser_fill", fields=[{"value": "x"}])["error"]


def test_on_a_second_page_the_numbers_go_on_and_press_the_right_element(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    rig.set("get url", {"url": f"https://{SHOP}/second"})
    out = rig.call("browser_open", url=f"https://{SHOP}/second")
    assert '[14] button "Buy"' in out                                                             # 8 elements on the first page: an old number presses nothing here
    assert "99" in rig.call("browser_click", ref=99)["error"] and "error" in rig.call("browser_click", ref=6)
    rig.call("browser_fill", fields=[{"ref": 9, "value": "a@b.it"}])
    rig.call("browser_click", ref=14)
    assert ["fill", "@e2", "--", "a@b.it"] in rig.batched() and rig.batched().count(["click", "@e7"]) == 1


def test_an_action_tells_what_changed_and_the_numbers_stay(rig):
    whole = rig.call("browser_open", url=f"https://{SHOP}/checkout")
    assert rig.call("browser_click", ref=6).endswith("Nothing changed on the page.")
    grown = snapshot()
    grown["snapshot"] = '- button "Close" [ref=e20]\n' + grown["snapshot"].replace('"I agree" [checked=false', '"I agree" [checked=true')
    rig.set("snapshot", grown)
    out = rig.call("browser_click", ref=6)
    assert 'New:\n[9] button "Close"' in out and 'Changed:\n[4] input[checkbox] "I agree" checked' in out and "Card number" not in out and len(out) < len(whole)
    rig.call("browser_click", ref=6)
    assert rig.batched().count(["click", "@e7"]) == 3                                              # the element read at the start, though it is one place further down


# -- pages, tabs, errors -------------------------------------------------------------------------------------------------------

def test_a_window_the_page_opened_becomes_the_page_the_agent_works_on(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    rig.set("tab", {"tabs": [{"tabId": "t1", "active": True}, {"tabId": "t2", "active": False}]})
    rig.call("browser_click", ref=6)
    assert rig.sent("tab", "t2")


def test_a_tab_is_kept_awake_once_behind_other_windows(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    rig.call("browser_click", ref=6)
    assert len(rig.sent("tab", "keep", "live")) == 1
    rig.set("tab", {"tabs": [{"tabId": "t1", "active": True}, {"tabId": "t2", "active": False}]})
    rig.call("browser_click", ref=6)
    assert len(rig.sent("tab", "keep", "live")) == 2                                                # the window the page opened too


def test_an_element_number_that_is_not_there_is_refused_with_advice(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    assert "read the page again" in rig.call("browser_click", ref=99)["error"] and "99" in rig.call("browser_click", ref=99)["error"]
    rig.set("click", {"__error__": {"error": "Unknown ref: e7", "code": ""}})
    assert "read the page again" in rig.call("browser_click", ref=6)["error"]
    rig.set("click", {"__error__": {"error": "Click blocked: covered by <div#banner>", "code": ""}})
    assert "covered by <div#banner>" in rig.call("browser_click", ref=6)["error"] and "Close or answer" in rig.call("browser_click", ref=6)["error"]


def test_a_command_whose_result_was_lost_is_read_again_only_when_it_only_reads(rig):
    rig.set("open", [{"__error__": {"error": "Failed to read", "code": "outcome_unknown"}}, {"url": f"https://{SHOP}/checkout"}])
    assert "Title: Shop" in rig.call("browser_open", url=f"https://{SHOP}/checkout")
    assert len(rig.sent("open", f"https://{SHOP}/checkout")) == 2
    rig.set("click", {"__error__": {"error": "Failed to read", "code": "outcome_unknown"}})
    out = rig.call("browser_click", ref=6)["error"]
    assert "may or may not have happened" in out and rig.batched().count(["click", "@e7"]) == 1


def test_a_program_that_is_missing_or_does_not_answer_is_said(tmp_path):
    cli = AbCli([str(tmp_path / "nothing")], "s", tmp_path / "c.json", tmp_path / "h")
    registry = ToolRegistry(default_timeout=None)
    register_browser_tools(registry, None, browser=AgentBrowser(cli, headless=True))
    assert "could not be started" in registry.execute("browser_open", {"url": f"https://{SHOP}/"})["error"]
    r = Rig(tmp_path / "x", {"open": {"__error__": {"error": "nope", "code": ""}}})
    assert "nope" in r.call("browser_open", url=f"https://{SHOP}/")["error"]


# -- the person's rules ------------------------------------------------------------------------------------------------------------

def test_an_address_inside_this_pc_or_its_network_is_asked_about_as_with_the_own_driver(rig):
    out = rig.call("browser_open", url="http://127.0.0.1:7232/")
    assert "inside this PC or its network" in out["error"] or "127.0.0.1" in out["error"]
    assert rig.asked[0][0] == "browser_private_page" and not rig.sent("open", "http://127.0.0.1:7232/")
    rig.answer = True
    assert "Title:" in rig.call("browser_open", url="http://127.0.0.1:7232/")
    assert rig.audit[-1][0] == "browser_private_page" or rig.sent("open", "http://127.0.0.1:7232/")
    for bad in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "data:text/html,x"):
        assert "error" in rig.call("browser_open", url=bad)


def test_a_page_that_ends_up_on_a_private_address_is_taken_off_it(rig):
    rig.set("get url", {"url": "http://192.168.1.1/admin"})
    out = rig.call("browser_open", url=f"https://{SHOP}/")
    assert isinstance(out, dict) and "192.168.1.1" in out["error"] and rig.sent("open", "about:blank")


def test_a_picture_after_a_vault_value_was_typed_asks_first_at_any_level_but_auto(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    out = rig.call("browser_screenshot")
    assert "Screenshot of" in out and rig.pictures
    rig.call("browser_type", ref=7, text="{{secret:CARD}}")
    n = len(rig.pictures)
    out = rig.call("browser_screenshot")
    assert "did not allow it" in (out["error"] if isinstance(out, dict) else out)
    assert len(rig.pictures) == n and rig.asked[-1][0] == "browser_screenshot"
    rig.auto = True
    assert "Screenshot of" in rig.call("browser_screenshot") and len(rig.pictures) == n + 1
    rig.call("browser_screenshot", full_page=True)
    assert [c for c in rig.processes() if "screenshot" in c["argv"] and "--full" in c["argv"]]


def test_a_consent_banner_is_dealt_with_by_the_same_fixed_rules(rig):
    banner = {"name": "cookiebanner", "known": True, "news": False, "ticked": False,
              "buttons": [{"i": 0, "label": "Accept all", "attrs": ""}, {"i": 1, "label": "Necessary only", "attrs": ""}]}
    rig.set("eval", [{"result": f"https://{SHOP}"}, {"result": json.dumps({"banners": [banner], "hint": False})}, {"result": [12, 34]}, {"result": json.dumps({"banners": [], "hint": False})}])
    out = rig.call("browser_open", url=f"https://{SHOP}/checkout")                            # the level is not Auto: the necessary cookies only
    assert 'consent banner: clicked "Necessary only"' in out
    assert ["mouse", "move", "12", "34"] in rig.batched() and ["mouse", "down"] in rig.batched()
    assert rig.audit[-1][0] == "browser_consent_click" and rig.audit[-1][1]["policy"] == "necessary"


def test_a_question_dialog_is_answered_by_the_rule_and_an_alert_is_accepted(rig):
    rig.set("dialog status", {"hasDialog": True, "type": "confirm", "message": "Leave the page?"})
    out = rig.call("browser_open", url=f"https://{SHOP}/checkout")
    assert rig.sent("dialog", "dismiss") and 'dialog "Leave the page?": dismissed' in out and rig.asked[-1][0] == "browser_dialog"
    rig.auto = True
    out = rig.call("browser_read")
    assert rig.sent("dialog", "accept") and "accepted" in out
    rig.set("dialog status", {"hasDialog": True, "type": "alert", "message": "Hi"})
    rig.call("browser_read")
    assert len(rig.sent("dialog", "accept")) >= 2


def test_a_download_is_kept_or_removed_by_the_same_rule_after_it_arrives(rig):
    rig.call("browser_open", url=f"https://{SHOP}/checkout")
    (rig.downloads / "invoice.pdf").write_bytes(b"pdf")
    out = rig.call("browser_read")
    assert 'download of "invoice.pdf"' in out and "removed" in out and not (rig.downloads / "invoice.pdf").exists() and rig.asked[-1][0] == "browser_download"
    rig.auto = True
    (rig.downloads / "ok.pdf").write_bytes(b"pdf")
    out = rig.call("browser_read")
    assert "it was kept" in out and (rig.downloads / "ok.pdf").exists()
    assert rig.audit[-1][0] == "browser_download"


def test_the_browser_is_closed_with_the_conversation_unless_it_is_someone_elses(rig, tmp_path):
    rig.browser.close()
    assert rig.sent("close")
    other = Rig(tmp_path / "ext")
    other.cli.cdp_url = other.browser.cdp_url = "http://127.0.0.1:9222"
    other.browser.close()
    assert not other.sent("close")                                                             # a browser somebody else started is never ended from here
    assert "--cdp" in AbCli(["x"], "s", tmp_path / "c.json", None, cdp_url="http://127.0.0.1:9222").argv(["snapshot"])
    assert "--executable-path" not in AbCli(["x"], "s", tmp_path / "c.json", None, executable="e", cdp_url="9222").argv(["snapshot"])
    shown = AbCli(["x"], "s", tmp_path / "c2.json", None, headed=True, profile="P").argv(["snapshot"])
    assert "--headed" in shown and shown[shown.index("--profile") + 1] == "P" and (tmp_path / "c2.json").read_text(encoding="utf-8") == "{}"


def test_a_pages_request_for_a_permission_is_refused_by_a_switch_unless_the_person_chose_grant(tmp_path):
    ask = Rig(tmp_path / "a")
    argv = ask.cli.argv(["snapshot"])
    assert argv[argv.index("--args") + 1] == "--deny-permission-prompts"
    grant = Rig(tmp_path / "g", permissions="grant")
    assert grant.cli.argv(["snapshot"])[grant.cli.argv(["snapshot"]).index("--args") + 1] == "--use-fake-ui-for-media-stream"
    auto = Rig(tmp_path / "u")
    auto.auto = True                                                                           # `follow` at the Auto level is grant
    assert "--use-fake-ui-for-media-stream" in auto.cli.argv(["snapshot"])
    external = Rig(tmp_path / "e")
    external.cli.cdp_url = "http://127.0.0.1:9222"
    assert "--args" not in external.cli.argv(["snapshot"])                                     # a browser somebody else started keeps its own settings


def test_the_option_that_is_asked_for_by_name_is_kept_beside_the_others(tmp_path):
    from tadamoo.browser import BACKENDS, BrowserPrefs
    prefs = BrowserPrefs(tmp_path / "browser.json")
    assert prefs.read()["backend"] == "agent-browser" and BACKENDS == ("agent-browser", "tadamoo")      # agent-browser is the default
    assert prefs.write(True, False, backend="tadamoo")["backend"] == "tadamoo"
    assert prefs.write(True, True)["backend"] == "tadamoo"                                              # a field left out stays
    assert prefs.write(True, True, backend="nonsense")["backend"] == "tadamoo"
    (tmp_path / "browser.json").write_text("not json", encoding="utf-8")
    assert prefs.read()["backend"] == "agent-browser"


def test_the_agent_stack_takes_agent_browser_when_it_is_found_and_the_option_says_so(tmp_path, monkeypatch):
    from tadamoo import vendored
    from tadamoo.headless import config_from_args, parse_args
    from tadamoo.stack import build_agent
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(vendored, "ROOT", tmp_path / "program")
    monkeypatch.setattr("shutil.which", lambda name: None)
    (tmp_path / "work").mkdir()
    base = ["-p", "task", "--workspace", str(tmp_path / "work"), "--no-memory", "--browser", "--browser-cdp-url", "http://127.0.0.1:9"]

    def driver(*extra):
        agent = build_agent(config_from_args(parse_args([*base, *extra])), client=object())
        return type(agent.browser).__name__

    assert driver() == "Browser"                                                            # the program is not there: the own driver
    tools = tmp_path / "data" / "tools" / "agent-browser"
    tools.mkdir(parents=True)
    (tools / vendored.exe_names("agent-browser")[0]).write_bytes(b"x")
    assert driver() == "AgentBrowser" and driver("--browser-backend", "agent-browser") == "AgentBrowser"     # the default
    assert driver("--browser-backend", "tadamoo") == "Browser"


def test_the_home_the_program_is_given_has_the_folder_chrome_needs(tmp_path):
    cli = AbCli(["x"], "s", tmp_path / "c.json", tmp_path / "home")
    assert cli.env()["USERPROFILE"] == str(tmp_path / "home") and (tmp_path / "home" / "AppData" / "Local").is_dir()

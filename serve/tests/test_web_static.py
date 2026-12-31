"""Static checks of the web UI: translations, contrast, markup and the scripts that build it.

They need no browser. Translation keys are read by running i18n.js in node when node is available."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "serve" / "web"
# the scripts the page loads, read from index.html so a new one is checked without being listed here
PAGE_SCRIPTS = tuple(re.findall(r'<script[^>]+src="web/([^"]+)"', (WEB / "index.html").read_text(encoding="utf-8")))
# older scripts that still build some of their markup as HTML strings; every other script is held to the stricter checks
LEGACY_SCRIPTS = ("i18n.js", "app.js", "chat.js", "chatset.js", "download.js", "loader.js", "models.js", "wizard.js")
NEW_SCRIPTS = tuple(n for n in PAGE_SCRIPTS if n not in LEGACY_SCRIPTS)
ESCAPED_MARKUP = ("converter.js", "charts.js")
# keys the scripts build at run time, as prefix + each value
DYNAMIC = {
    "wl.cc.backend.": ["auto", "agent-desktop", "native", "auto.help", "agent-desktop.help", "native.help"],
    "wl.br.backend.": ["agent-browser", "tadamoo", "agent-browser.help", "tadamoo.help", "where.bundled", "where.installed", "where.path"],
    "pl.type.": ["action", "sensor", "decision", "merge"],
    "rd.": ["kind.sqlite", "kind.postgres", "kind.mysql", "kind.other", "mode.native", "mode.app", "step.connect", "step.extension", "step.configure"],
    "im.": ["kind.skill", "kind.plugin", "kind.mcp", "kind.plan", "kind1.skill", "kind1.plugin", "kind1.mcp", "kind1.plan", "imp.btn.skill", "imp.btn.plugin", "imp.btn.mcp", "imp.btn.plan",
            "none.skill", "none.plugin", "none.mcp", "none.plan", "imp.title.skill", "imp.title.plugin", "imp.title.mcp", "imp.title.plan", "imp.help.skill", "imp.help.plugin", "imp.help.mcp", "imp.help.plan",
            "path.skill", "path.plugin", "path.mcp", "path.plan", "ph.skill", "ph.plugin", "ph.mcp", "ph.plan", "part.new", "part.own", "part.reused", "part.blocked", "part.changed", "part.same",
            "mcp.off", "mcp.remote", "b.on", "b.off", "turnon", "turnoff", "turnedon", "turnedoff"],
    "eng.tab.": ["rtx3040", "mac", "amd", "intel", "unified"],
    "eng.desc.": ["rtx3040", "mac", "amd", "intel", "unified"],
    "eng.why.": ["no_gpu", "family", "sm", "hardware"],
    "eng.e.": ["not_available_yet", "unknown_engine"],
    "pl.status.": ["pending", "in_progress", "completed", "failed", "blocked", "skipped"],
    "pl.assignee.": ["agent", "user", "third_party"],
    "pl.assignee.short.": ["agent", "user", "third_party"],
    "pl.chg.": ["added", "updated", "removed"],
    "pl.conn.": ["live", "retry", "off"],
    "pl.t.source.": ["cloud", "offline", "error"],
    "pl.card.": ["titolo", "date", "destinazione", "partecipanti", "logistica_e_prenotazioni", "profilo_e_vincoli_partecipanti"],
    "pl.actor.": ["user", "chat", "planner", "system"],
    "pl.kind.": ["occasional", "constant"],
    "ch.state.": ["dormant", "starting", "idle", "busy", "blocked", "asking", "closed"],
    "ch.tool.": ["running", "ok", "failed"],
    "ch.stop.": ["budget", "loop"],
    "ch.act.": ["shell_command", "write_file", "edit_file", "read_file", "list_directory", "search_web", "browse_url", "run_code", "spawn_subagent", "browser_open", "browser", "computer",
               "plan", "read_attachment", "write_output_file", "find_online_capability"],
    "ch.q.": ["plan_create", "plan_mark", "plan_change", "plan_archive", "permission", "code", "payment", "capability_choice", "mcp_elicitation"],
    "ch.cap.f.": ["downloads", "released", "stars", "verified", "license"],
    "ch.cap.w.": ["stale", "few_downloads", "no_repo", "lookalike", "needs_keys", "install_scripts", "runs_program", "archived", "deprecated", "no_license",
                  "github_unchecked", "remote", "skill_files"],
    "cp.w.": ["downloads", "freshness", "cadence", "stars", "forks", "issues", "license", "publisher", "age", "ratings"],
    "cp.src.": ["registry", "npm", "pypi", "github", "skills"],
    "wl.kind.": ["card", "identity", "login", "secret"],
    "wl.field.": ["holder", "number", "expiry", "cvc", "full_name", "birth_date", "address", "city", "postal_code", "country", "phone", "email", "document_number",
                  "username", "password", "totp_secret", "value"],
    "wl.cardkind.": ["virtual", "real", "test"],
    "wl.sf.": ["none", "manual", "automatic", "none.d", "manual.d", "automatic.d"],
    "wl.credkind.": ["vault_card", "vault_login", "delegated_card", "delegated_token", "mandate"],
    "wl.act.": ["payment_authorized", "payment_confirmed", "payment_refused", "waiver_granted", "waiver_revoked", "system_registered", "system_removed"],
    "wl.w.": ["1", "2", "3"],
    "ch.routed.": ["steer", "queue", "urgent", "parallel"],
    "la.r.": ["not_found", "ambiguous", "too_short", "spans_blocks", "protected", "heading", "table", "limit", "length", "rejected", "invalid"],
    "pv.data.": ["personal", "general"],
    "pt.": ["what", "pros", "cons", "when", "cache"],
    "cp.state.": ["approved", "off"],
    "cp.rq.status.": ["pending", "installed", "rejected", "failed"],
    "ch.fam.": ["text", "data", "document", "image", "audio", "video", "pdf", "other"],
    "cp.kind.": ["skill", "mcp", "builtin"],
    "cd.role.": ["build", "plan", "ask", "debug", "orchestrate", "general", "build.d", "plan.d", "ask.d", "debug.d", "orchestrate.d", "general.d"],
    "cd.kind.": ["test", "lint", "typecheck", "build"],
    "cd.gate.mode.": ["always", "unattended"],
    "wc.": ["added", "modified", "deleted"],
    "cp.e.": ["offline", "gone", "bad_choice", "bad_node"],
    "pv.e.": ["offline", "bad_type", "bad_cap", "gone", "not_allowed", "bad_function"],
    "ch.blocked.": ["refused", "error", "crash", "start_failed", "other"],
    "pl.h.": ["create", "archive", "restore", "update_node", "move", "mark", "rewind", "apply", "fallback", "update_meta", "sensor"],
    "pl.tab.": ["aims", "details", "events", "define", "aims.tip", "details.tip", "events.tip", "define.tip"],
    "ag.mode.": ["plan", "read_only", "default", "auto"],
    "ag.add.e.": ["folder_missing", "folder_relative", "folder_not_found", "folder_readonly"],
    "ch.state.": ["pending", "partial", "kept", "reverted", "superseded"],
    "br.cmp.state.": ["running", "done", "interrupted"],
    "br.side.state.": ["waiting", "running", "done", "needs_you", "ended", "timeout", "failed", "interrupted"],
    "sl.d.": ['help', 'clear', 'model', 'effort', 'mode', 'plan', 'permissions', 'settings', 'status', 'context', 'compact', 'tools', 'hooks', 'mcp', 'memory', 'copy', 'export', 'rename', 'branch', 'branches', 'resume', 'rewind', 'checkpoints', 'stop', 'diff', 'plans', 'wallet', 'init', 'review', 'security-review', 'research', 'install-skill', 'tasks'],
    "tk.state.": ["queued", "running", "waiting", "blocked"],
    "sk.": ["state.on", "state.off", "state.none", "models.ready", "models.missing", "models.unknown", "from.folder", "from.github", "from.web"],
    "sl.r.compact.": ["busy", "short", "moved", "unsupported"],
    "tab.": ["chat", "agent", "plans", "cron", "stats", "loader", "hardware", "logs", "security", "wallet", "settings"],
    "sec.tag.": ["alibaba_cn_domain", "proxy_env", "system_proxy", "local_proxy_listener", "doh_or_tor", "no_agent_call", "disk_outside_expected", "archive_or_staging", "persistence"],
    "sec.tagx.": ["alibaba_cn_domain", "proxy_env", "system_proxy", "local_proxy_listener", "doh_or_tor", "no_agent_call", "disk_outside_expected", "archive_or_staging", "persistence"],
    "sec.role.": ["server", "engine", "tool", "other"],
    "cj.status.": ["done", "parked", "failed", "cancelled", "timeout", "yielded"],
}
NODE = shutil.which("node")


def strings():
    script = ("const vm=require('vm'),fs=require('fs');"
              "const ctx={document:{documentElement:{dataset:{}}},location:{search:''},URLSearchParams,localStorage:{getItem(){return null},setItem(){}}};"
              "vm.createContext(ctx);"
              f"vm.runInContext(fs.readFileSync({json.dumps(str(WEB / 'i18n.js'))},'utf8')+';this.S=STRINGS;',ctx);"
              "console.log(JSON.stringify(ctx.S))")
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    if out.returncode:
        raise RuntimeError(out.stderr)
    return json.loads(out.stdout)


def luminance(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def css_vars():
    found = {}
    for name in ("app.css", "plans.css"):
        for block in re.finditer(r":root\s*\{([^}]*)\}", (WEB / name).read_text(encoding="utf-8")):
            for var, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block.group(1)):
                found[var] = value.strip()
    for _ in range(3):                                  # resolve var(--x) references
        for k, v in list(found.items()):
            m = re.fullmatch(r"var\((--[\w-]+)\)", v)
            if m and m.group(1) in found:
                found[k] = found[m.group(1)]
    return found


@unittest.skipUnless(NODE, "node is needed to read the translations")
class TranslationsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = strings()

    def used_keys(self):
        keys = set()
        for name in NEW_SCRIPTS:
            text = (WEB / name).read_text(encoding="utf-8")
            keys |= {k for k in re.findall(r'\bT\(\s*"([\w.]+)"', text) if not k.endswith(".")}      # "pl.type." + x is dynamic
        for prefix, values in DYNAMIC.items():
            keys |= {prefix + v for v in values}
        keys |= set(re.findall(r'data-t="([\w.]+)"', (WEB / "index.html").read_text(encoding="utf-8")))
        return keys

    def test_every_key_the_new_ui_uses_exists_in_both_languages(self):
        used = self.used_keys()
        for lang in ("en", "it"):
            missing = sorted(k for k in used if k not in self.s[lang])
            self.assertEqual(missing, [], f"missing in {lang}")

    def test_the_two_languages_have_the_same_placeholders(self):
        for key, en in self.s["en"].items():
            if key in self.s["it"]:
                self.assertEqual(sorted(re.findall(r"\{\d+\}", en)), sorted(re.findall(r"\{\d+\}", self.s["it"][key])), key)

    def test_the_new_keys_are_translated_not_copied_where_it_matters(self):
        for key in ("pl.triage.go", "pl.approve", "pl.reject", "pl.set.cloud", "pl.none"):
            self.assertNotEqual(self.s["en"][key], self.s["it"][key], key)


class MarkupTest(unittest.TestCase):
    html = (WEB / "index.html").read_text(encoding="utf-8")

    @unittest.skipUnless(NODE, "node is needed to check the scripts")
    def test_every_script_of_the_page_parses(self):
        for src in re.findall(r'<script[^>]+src="web/([^"]+)"', self.html):
            out = subprocess.run([NODE, "--check", str(WEB / src)], capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, f"{src}: {out.stderr}")

    def test_every_script_and_stylesheet_exists(self):
        for src in re.findall(r'<script[^>]+src="web/([^"]+)"', self.html) + re.findall(r'<link[^>]+href="web/([^"]+\.css)"', self.html):
            self.assertTrue((WEB / src).is_file(), src)

    def test_every_script_of_the_folder_is_loaded_by_the_page(self):
        orphans = sorted(p.name for p in WEB.glob("*.js") if p.name not in PAGE_SCRIPTS)
        self.assertEqual(orphans, [], "scripts that no page loads")
        for name in ("risk.js", "wallet.js", "changes.js"):
            self.assertIn(name, NEW_SCRIPTS)                                # found from the page, checked as new code

    def test_no_dead_scripts_remain(self):
        for name in ("canvas.js", "dag_viewer.js", "artifacts.js"):
            self.assertFalse((WEB / name).exists(), name)

    def test_the_plans_view_is_wired_like_the_others(self):
        self.assertIn('id="tab-plans"', self.html)
        self.assertIn('id="view-plans"', self.html)
        self.assertIn('id="plans-root"', self.html)
        views = re.search(r"const VIEWS = \[([^\]]*)\]", (WEB / "app.js").read_text(encoding="utf-8")).group(1)
        for tab in re.findall(r'data-view="(\w+)"', self.html):
            self.assertIn(f'"{tab}"', views, tab)
            if tab != "agent":                                                    # the Agentic coding tab shows the conversation page, in a folder
                self.assertIn(f'id="view-{tab}"', self.html, tab)
        self.assertNotIn('id="view-agent"', self.html)

    def test_navigation_order_and_the_palette_and_the_notice_exist(self):
        tabs = re.findall(r'<button class="tab" role="tab" id="tab-(\w+)" data-view=', self.html)
        self.assertEqual(tabs, ["chat", "agent", "actions", "plans", "cron", "stats", "loader", "connectors", "rag", "voice", "contacts", "phone", "channels", "canary", "tasks", "settings"])     # Hardware and LOGS sit under Monitor, Wallet under Settings
        for needle in ('id="palette"', 'id="pal-input"', 'id="pal-list"', 'id="pal-open"', 'id="nomodel"', 'id="viewsub"',
                       'id="st-ui-scale"', 'id="st-planner-body"', 'aria-keyshortcuts="Control+K"'):
            self.assertIn(needle, self.html, needle)
        css = (WEB / "shell.css").read_text(encoding="utf-8")
        self.assertIn("calc(100vh / var(--z, 1))", css)                    # the zoomed body still fills the window exactly
        self.assertIn("prefers-reduced-motion", css)

    def test_the_no_model_notice_is_not_shown_when_the_primary_model_is_a_remote_one(self):
        shell = (WEB / "shell.js").read_text(encoding="utf-8")
        body = shell.split("async function checkModel()", 1)[1].split("document.addEventListener", 1)[0]
        self.assertIn('fetch("api/llm"', body)
        self.assertIn("s.primary && s.primary.id", body)
        self.assertIn("!st.loaded && !remote", body)

    def test_plan_text_is_never_inserted_as_markup(self):
        for name in NEW_SCRIPTS:
            text = (WEB / name).read_text(encoding="utf-8")
            # these two build markup from templates in which every server string passes through esc() (test_converter_page checks it)
            banned_here = ("document.write", "eval(") if name in ESCAPED_MARKUP else ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(")
            for banned in banned_here:
                self.assertNotIn(banned, text, f"{name}: {banned}")

    def test_the_scripts_send_the_api_key_and_use_relative_urls(self):
        for name in NEW_SCRIPTS:
            text = (WEB / name).read_text(encoding="utf-8")
            if "fetch(" in text:
                self.assertIn("authHeaders()", text, name)
            self.assertNotRegex(text, r'fetch\(\s*["`]/', name)          # an absolute path breaks behind a path prefix

    def test_diff_lines_do_not_borrow_the_downloads_list_class(self):
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"(?m)^\.dl \{")                             # the downloads list owns .dl
        self.assertNotRegex((WEB / "changes.js").read_text(encoding="utf-8"), r'className = "dl[ "-]')

    def test_the_folder_window_translates_its_own_static_texts(self):
        text = (WEB / "projects.js").read_text(encoding="utf-8")
        self.assertIn("applyT(dlg)", text)

    def test_undoing_asks_twice_and_posts_to_the_review_route(self):
        text = (WEB / "changes.js").read_text(encoding="utf-8")
        self.assertIn('"api/changes/review"', text)
        self.assertIn("ch.confirm", text)
        self.assertEqual(text.count("undoButton("), 3)                      # its definition, the block's and the whole edit's
        self.assertNotIn("confirm(", text.replace("T(\"ch.confirm\")", ""))   # no browser dialog

    def test_polling_stops_when_the_view_is_hidden(self):
        for name in ("changes.js",):
            text = (WEB / name).read_text(encoding="utf-8")
            self.assertIn('document.body.dataset.view === "agent"', text, name)
            self.assertIn("document.hidden", text, name)

    def test_touch_targets_and_reduced_motion_are_covered(self):
        css = (WEB / "plans.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertRegex(css, r"font-size: 16px")                          # no zoom on focus in iOS
        self.assertNotRegex(css, r"overflow-x:\s*(auto|scroll)")

    def test_the_graph_has_a_keyboard_and_screen_reader_alternative(self):
        js = (WEB / "plans.js").read_text(encoding="utf-8")
        for needle in ('tabindex: "0"', 'role: "button"', '"aria-label"', "pl-list", "aria-live", "keydown", "viewBox"):
            self.assertIn(needle, js, needle)
        self.assertIn('narrow() ? "list" : "graph"', js)


class ReasoningBoxTest(unittest.TestCase):
    """The chat's reasoning box: a setting of this client, 20 lines tall, closed by itself only when the reader left it."""

    def test_the_setting_is_in_the_panel_and_the_chat_asks_it(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="cs-show_reasoning"', html)
        self.assertIn("shows", (WEB / "chatset.js").read_text(encoding="utf-8"))
        self.assertIn('chatSettings.shows("reasoning")', (WEB / "chat.js").read_text(encoding="utf-8"))

    def test_the_box_shows_twenty_lines_and_scrolls_for_the_rest(self):
        css = (WEB / "app.css").read_text(encoding="utf-8")
        rule = re.search(r"\.think-b \{([^}]*)\}", css).group(1)
        self.assertIn("max-height: calc(20 * 1.55em", rule)
        self.assertIn("14px/1.55", rule)                                 # the 20 lines are counted in this line height
        self.assertIn("overflow-y: auto", rule)

    def test_reading_by_hand_stops_the_automatic_closing(self):
        js = (WEB / "chat.js").read_text(encoding="utf-8")
        for event in ("wheel", "touchmove", "pointerdown", "click"):
            self.assertIn(event, js[js.index("function watchThink"):js.index("function paintThink")])
        self.assertIn("if (!det.dataset.touched) det.open = false", js)


class SearchOnlineTest(unittest.TestCase):
    """Settings > Capabilities > Search online, and the Chat's question about the candidates found."""
    caps = (WEB / "capabilities.js").read_text(encoding="utf-8")
    chat = (WEB / "agentchat.js").read_text(encoding="utf-8")

    def test_the_automatic_install_is_labelled_and_asked_twice_and_the_score_is_not_called_safety(self):
        self.assertIn("riskConfirm([T(\"cp.on.risk\")])", self.caps)
        self.assertIn("riskLabel(T(\"cp.on.risk\"))", self.caps)
        self.assertIn("api/capabilities/online", self.caps)
        self.assertIn("api/capabilities/remove", self.caps)

    def test_removing_needs_a_second_press(self):
        self.assertIn("cp.on.remove2", self.caps)
        self.assertIn("armed", self.caps)

    def test_every_warning_and_fact_the_search_can_give_has_a_text_in_both_languages(self):
        import sys
        sys.path.insert(0, str(ROOT))
        from tadamoo.discovery.scoring import TEXT
        if not NODE:
            self.skipTest("node is needed to read the translations")
        strings_ = strings()
        facts = {"downloads", "released", "stars", "verified", "license"}
        for code in TEXT:
            key = ("ch.cap.f." if code in facts else "ch.cap.w.") + code
            for lang in ("en", "it"):
                self.assertIn(key, strings_[lang], f"{lang}: {key}")

    def test_the_candidates_are_put_in_the_chat_as_text_and_the_options_are_the_three_kinds(self):
        for needle in ('b.kind === "capability_choice"', '"other:"', "capLabel", "capCandidates", 'mk("li", "acap")'):
            self.assertIn(needle, self.chat, needle)
        for banned in ("innerHTML", "insertAdjacentHTML"):
            self.assertNotIn(banned, self.chat)

    def test_a_limit_of_tadamoo_is_put_in_the_chat_with_its_two_answers_named(self):
        from tadamoo import selflimits
        q = selflimits.question({"kind": "missing", "what": "Add a contact", "tool": "phonebook_add", "alternative": "write the file", "times": 1})
        self.assertIn(f'b.kind === "{q["kind"]}"', self.chat)
        for o in q["options"]:                                                 # each answer has its own words, not yes and no
            self.assertIn(f'"ch.limit.{o["value"]}"', self.chat)
        for fact in ("f.limit", "f.what", "f.tool", "f.alternative"):
            self.assertIn(fact, self.chat, fact)
        for name in ("limit", "what", "tool", "alternative"):
            self.assertIn(name, q["facts"])

    def test_a_call_that_would_go_to_another_provider_is_asked_in_the_chat_and_the_chat_says_who_answers(self):
        from tadamoo.llm import client as llm_client
        self.assertIn(f'b.kind === "{llm_client.ASK_KIND}"', self.chat)        # the question in the language of the page, from its facts
        for fact in ("f.from", "f.why_code", "f.why"):
            self.assertIn(fact, self.chat, fact)
        self.assertIn(f'startsWith("{llm_client.USE}")', self.chat)             # one button for each model that could take over, named by the page
        i18n = (WEB / "i18n.js").read_text(encoding="utf-8")
        for answer in ("use", llm_client.LATER, llm_client.STOP, llm_client.MANUAL):      # and "not now", "no" and "by hand", each in both languages
            self.assertEqual(i18n.count(f'"ch.handover.{answer}":'), 2, answer)
        self.assertIn('"ch.handover.stop": "No, non cambiarlo: non fare questo task"', i18n)
        self.assertIn('case "route":', self.chat)                              # the session's word on who answered: a note in the conversation
        for needle in ("e.back", "e.label", "e.chosen", "e.why", '"ch.route.other"', '"ch.route.back"'):
            self.assertIn(needle, self.chat, needle)
        actions = (WEB / "actions.js").read_text(encoding="utf-8")
        self.assertIn("window.TadamooHandover", actions)                       # the Required actions tab draws the same sentence

    def test_a_question_opens_no_window_and_its_answers_are_small_buttons_in_the_conversation(self):
        actions = (WEB / "actions.js").read_text(encoding="utf-8")
        for gone in ("showModal", "createElement(\"dialog\")", "ac-dlg", "ac.new.title", "ac.later"):      # the window that announced a new entry is gone
            self.assertNotIn(gone, actions, gone)
        self.assertNotIn("ac-dlg", (WEB / "actions.css").read_text(encoding="utf-8"))
        i18n = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("ac.new.title", "ac.later", "ac.open.list"):
            self.assertNotIn(f'"{key}":', i18n, key)
        self.assertIn('call("POST", "api/actions/notified", { ids: fresh.map(a => a.id), channel: CHANNEL });', actions)      # a new entry is marked as seen; the number on the tab says it
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.aask-b \.btn \{ min-height: 24px;[^}]*font-size: 12px")                    # small buttons with a mouse
        self.assertRegex(css, r"@media \(pointer: coarse\) \{ \.aask-b \.btn \{ min-height: 44px")           # a full target under a finger

    def test_the_new_controls_are_big_enough_to_touch(self):
        css = (WEB / "app.css").read_text(encoding="utf-8")
        for selector in (".cp-check", ".cp-num", ".aask-b input"):
            self.assertRegex(css, re.escape(selector) + r"[^}]*min-height: 44px", selector)


class ConversationChatTest(unittest.TestCase):
    """The Chat on conversations: a mode selector, its own message area, buttons for the questions, nothing from the agent as markup."""

    def test_the_page_has_the_mode_the_list_and_the_message_area(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for needle in ('id="chatmode"', 'id="convs"', 'id="amsgs"', 'src="web/agentchat.js"'):
            self.assertIn(needle, html)
        self.assertLess(html.index("web/chat.js"), html.index("web/agentchat.js"))          # it uses what chat.js shares

    def test_the_questions_have_buttons_that_answer_or_send_and_the_stop_works(self):
        js = (WEB / "agentchat.js").read_text(encoding="utf-8")
        for needle in ("`/${sid}/answer`", "`/${sid}/cancel`", "answerCard", "ch.answered"):
            self.assertIn(needle, js)
        self.assertIn("agent()", (WEB / "chat.js").read_text(encoding="utf-8"))               # the composer is handed over in this mode

    def test_what_the_agent_wrote_enters_the_page_as_text(self):
        js = (WEB / "agentchat.js").read_text(encoding="utf-8")
        for banned in ("innerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(banned, js)


class QueuedRequestTest(unittest.TestCase):
    """A message routed behind the task in hand: it can be made urgent, or taken out of the queue only after a confirm dialog (there is no undo)."""

    def test_dropping_a_queued_request_asks_first_and_only_then_calls_drop(self):
        js = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn("function confirmDrop(turn) {", js)
        self.assertIn('const go = btn(T("ch.drop.go"), "rg-warn", () => { dlg.close(); tell("drop", turn); });', js)
        self.assertIn("confirmDrop(it.route)", js)
        self.assertNotIn('() => tell("drop", it.route)', js)              # the old one-click button is gone

    def test_both_languages_have_the_confirm_texts(self):
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("ch.drop.confirm.title", "ch.drop.confirm.help", "ch.drop.go"):
            self.assertEqual(text.count(f'"{key}":'), 2, key)


class ContactsPageTest(unittest.TestCase):
    """The Contacts tab: groups and contacts, the permission types list (CRUD and reorder) and its categories."""

    def test_the_tab_and_its_section_exist(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        for needle in ('id="tab-contacts"', 'data-view="contacts"', 'id="view-contacts"', 'id="ct-root"', 'src="web/contacts.js"', 'href="web/contacts.css"'):
            self.assertIn(needle, html)

    def test_the_page_builds_markup_with_the_dom_not_strings(self):
        js = (WEB / "contacts.js").read_text(encoding="utf-8")
        for banned in ("innerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(banned, js)

    def test_removing_a_type_or_a_group_warns_what_it_clears_or_loosens(self):
        js = (WEB / "contacts.js").read_text(encoding="utf-8")
        self.assertIn("ct.type.remove.confirm", js)
        self.assertIn("ct.group.remove.confirm", js)

    def test_no_hover_only_control_and_touch_targets_are_44px(self):
        css = (WEB / "contacts.css").read_text(encoding="utf-8")
        self.assertNotIn("hover", css)
        self.assertIn("min-height: 44px", css)

    def test_reduced_motion_is_respected(self):
        css = (WEB / "contacts.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion", css)


class CutReplyTest(unittest.TestCase):
    """A reply the model ended in the middle of a word is flagged, and the reader can ask again without it."""

    def test_the_chat_flags_it_and_offers_to_ask_again(self):
        js = (WEB / "chat.js").read_text(encoding="utf-8")
        self.assertIn("finish_reason", js)
        self.assertIn("m.cut = looksCut(m)", js)
        self.assertIn('class="btn ghost retry"', js)
        self.assertIn("if (m.cut) return;", js)                        # a cut reply is not sent back with the conversation
        self.assertIn("messages.splice(i - 1, 2)", js)                 # the question and the cut reply go, then it is sent again

    def test_both_languages_have_the_texts(self):
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        self.assertEqual(text.count('"chat.cut"'), 2)
        self.assertEqual(text.count('"chat.retry"'), 2)


class BranchesTest(unittest.TestCase):
    """The tree of branches, the comparison and the preview of the files the agent made."""
    js = (WEB / "branches.js").read_text(encoding="utf-8")
    css = (WEB / "branches.css").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_dialog_is_linked_and_reachable_from_the_chat(self):
        self.assertIn('href="web/branches.css"', self.html)
        self.assertLess(self.html.index("web/agentchat.js"), self.html.index("web/branches.js"))
        for needle in ('id="branches-open"', 'id="branches"', 'role="tree"', 'id="br-tree"', 'aria-haspopup="dialog"'):
            self.assertIn(needle, self.html, needle)
        self.assertLess(self.html.index('class="sh chathead"'), self.html.index('id="branches-open"'))   # in the chat's own header
        self.assertLess(self.html.index('id="branches-open"'), self.html.index('class="acopy"'))
        self.assertIn("tadamoo:open-session", (WEB / "agentchat.js").read_text(encoding="utf-8"))
        chat = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn("back-impact", chat)                                  # going back lists what stays done before it takes anything off
        self.assertIn("accept_irreversible: true", chat)

    def test_the_tree_is_a_keyboard_and_screen_reader_list(self):
        for needle in ('"treeitem"', '"group"', "aria-level", "aria-expanded", "aria-selected", "aria-label", "ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft",
                       "Home", "End", '"Enter"', "tabIndex = -1", "tabIndex = 0"):
            self.assertIn(needle, self.js, needle)
        self.assertNotIn("hover", self.js)                                  # every action works with a click and with the keyboard

    def test_a_preview_never_runs_what_it_shows(self):
        self.assertIn('frame.setAttribute("sandbox", "")', self.js)         # an empty sandbox: no scripts, no forms, no popups, no origin
        self.assertNotIn("allow-", self.js)
        self.assertIn("default-src 'none'", self.js)
        self.assertIn("img-src data:", self.js)
        self.assertNotRegex(self.js, r"createElement\(\s*[\"']script")

    def test_the_colours_are_the_apps_and_reach_4_5_to_1_and_motion_is_reduced(self):
        v = css_vars()
        used = set(re.findall(r"(?<![\w-])color:\s*var\((--[\w-]+)\)", self.css))
        self.assertTrue(used <= {"--fg", "--fg-2", "--fg-3", "--pl-fail", "--pl-add", "--pl-del"}, used)
        for name in used:
            for surface in ("--panel", "--surface"):
                self.assertGreaterEqual(contrast(v[name], v[surface]), 4.5, f"{name} on {surface}")
        self.assertNotRegex(re.sub(r"rgba?\([^)]*\)", "", self.css), r"(?<![\w-])color:\s*#")         # no colour of its own on text
        self.assertIn("prefers-reduced-motion: reduce", self.css)
        self.assertIn("min-height: 44px", self.css)


class ContrastTest(unittest.TestCase):
    def test_text_colours_reach_4_5_to_1_on_their_surfaces(self):
        v = css_vars()
        surfaces = [v["--surface"], v["--panel"], v["--raised"]]
        texts = ["--fg", "--fg-2", "--pl-done", "--pl-run", "--pl-fail", "--pl-block", "--pl-add", "--pl-upd", "--pl-del"]
        for t in texts:
            for s in surfaces[:2]:
                self.assertGreaterEqual(contrast(v[t], s), 4.5, f"{t} {v[t]} on {s}")
        self.assertGreaterEqual(contrast(v["--fg"], v["--raised"]), 4.5)
        self.assertGreaterEqual(contrast(v["--fg-3"], v["--surface"]), 4.5, "skipped steps and diffs")

    def test_graph_outlines_are_visible_against_the_canvas(self):
        v = css_vars()
        for c in ("--pl-done", "--pl-run", "--pl-fail", "--pl-block", "--pl-skip", "--pl-add", "--pl-upd", "--pl-del", "--fg-2"):
            self.assertGreaterEqual(contrast(v[c], v["--panel"]), 3.0, c)                  # non-text: 3:1


class WalletViewTest(unittest.TestCase):
    """The wallet page is rebuilt on a timer: that must not re-read the page to a screen reader, nor take a field away from the person typing."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "wallet.js").read_text(encoding="utf-8")

    def test_the_page_container_is_not_a_live_region_but_a_small_status_is(self):
        root = re.search(r'<div[^>]*id="wl-root"[^>]*>', self.html).group(0)
        self.assertNotIn("aria-live", root)
        self.assertRegex(self.html, r'<p[^>]*id="wl-live"[^>]*aria-live="polite"')
        self.assertNotIn('"role", "status"', self.js)                       # the rebuilt note is not a second announcer

    def test_the_timer_does_not_rebuild_a_field_in_use(self):
        self.assertIn("async function load(quiet)", self.js)
        self.assertIn("inField()", self.js)
        self.assertIn("load(true)", self.js[self.js.index("setInterval"):])
        self.assertIn("sig === shown", self.js)                             # an unchanged page is not rebuilt at all

    def test_the_pill_shows_the_limits_and_opens_a_panel_from_the_keyboard(self):
        self.assertIn('aria-expanded="false"', self.html)
        self.assertIn('id="wl-pop"', self.html)
        self.assertIn("pill.textContent = `${T(\"wl.pill\")}", self.js)
        self.assertIn('"Escape"', self.js)
        self.assertNotIn("pill.title", self.js)                             # nothing is only in a tooltip

    def test_buttons_are_compact_and_their_size_is_set_in_one_place(self):
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn("--btn-h: 30px; --btn-fs: 13px;", css)                    # 30 px tall, type 2 px smaller than before (15)
        self.assertRegex(css, r"\.btn \{ min-height: var\(--btn-h\);[^}]*font: 500 var\(--btn-fs\)")
        for name, selector in (("shell.css", ".nomodel .btn"), ("wallet.css", ".wl-actions .btn, .wl-sec .sh .btn"), ("branches.css", ".brd .btn")):
            rule = re.search(re.escape(selector) + r" \{([^}]*)\}", (WEB / name).read_text(encoding="utf-8")).group(1)
            self.assertIn("var(--btn-h)", rule, selector)

    def test_small_targets_of_the_bar_and_the_wallet_are_40_px_tall(self):
        for name, selector in (("wallet.css", ".wl-pill"), ("shell.css", ".pal-open")):
            css = (WEB / name).read_text(encoding="utf-8")
            rule = re.search(re.escape(selector) + r" \{([^}]*)\}", css).group(1)
            self.assertIn("min-height: 40px", rule, selector)


class TopBarTest(unittest.TestCase):
    css = (WEB / "app.css").read_text(encoding="utf-8")

    def test_the_tabs_wrap_to_a_second_row_instead_of_breaking_words(self):
        tabs = re.search(r"(?m)^\.tabs \{([^}]*)\}", self.css).group(1)
        self.assertIn("flex-wrap: wrap", tabs)
        self.assertIn("white-space: nowrap", re.search(r"(?m)^\.tab \{([^}]*)\}", self.css).group(1))
        bar = re.search(r"(?m)^\.bar \{([^}]*)\}", self.css).group(1)
        self.assertIn("min-height: 76px", bar)                               # a second row of tabs makes the bar taller, it does not overflow it
        self.assertNotIn("five", self.css.lower().split("max-width: 640px")[1][:600])


class ChangesViewTest(unittest.TestCase):
    def test_a_redraw_keeps_the_scroll_of_the_panel_and_of_the_open_diffs(self):
        js = (WEB / "changes.js").read_text(encoding="utf-8")
        self.assertIn("scrollTop", js)
        self.assertIn("function scroller", js)

    def test_the_text_of_the_changes_is_at_least_12_px(self):
        css = (WEB / "plans.css").read_text(encoding="utf-8")
        for line in css.splitlines():
            if re.match(r"\s*\.(chg|tk|dfl)", line):
                for size in re.findall(r"font(?:-size)?:\s*(?:\d{3} )?(\d+(?:\.\d+)?)px", line):
                    self.assertGreaterEqual(float(size), 12, line)

    def test_no_text_of_the_changes_panel_is_written_in_the_script(self):
        for name in ("changes.js",):
            js = (WEB / name).read_text(encoding="utf-8")
            self.assertNotRegex(js, r'textContent = "[^"]*[A-Za-z]{3}', name)


if __name__ == "__main__":
    unittest.main()


class RewindConfirmationTest(unittest.TestCase):
    """Going back over a step whose actions cannot be undone asks the server what would stay done and waits for an explicit yes."""
    js = (WEB / "plans.js").read_text(encoding="utf-8")

    def test_the_page_asks_for_the_impact_first_and_sends_the_acceptance_only_from_the_button(self):
        body = self.js[self.js.index("async function rewind(id)"):self.js.index("function rewindBox")]
        self.assertIn('"plan:rewind_impact"', body)
        self.assertLess(body.index('"plan:rewind_impact"'), body.index('type: "plan:rewind"'))
        self.assertEqual(self.js.count("accept_irreversible: true"), 1)                 # only the confirmed path sends it
        self.assertIn("async function rewindAnyway", self.js[self.js.index("accept_irreversible: true") - 300:self.js.index("accept_irreversible: true")])

    def test_the_confirmation_is_made_of_buttons_with_text_in_both_languages(self):
        self.assertIn('type: "button", id: "pl-rw-go"', self.js)
        self.assertIn('id: "pl-rw-no"', self.js)
        self.assertIn(".focus()", self.js[self.js.index("pl-rw-no\")"):][:200])         # the keyboard lands on the safe button
        css = (WEB / "plans.css").read_text(encoding="utf-8")
        for selector in (".pl-ptitle", ".chg-row summary"):
            self.assertIn("min-height: 40px", re.search(re.escape(selector) + r" \{([^}]*)\}", css).group(1), selector)
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("pl.rewind.stays", "pl.rewind.anyway", "pl.rewind.cancel"):
            self.assertEqual(text.count(f'"{key}"'), 2, key)


class CanvasMoveTest(unittest.TestCase):
    """A step can be moved with the pointer, with arrow keys and with buttons; the place is saved in the step and nothing moves by itself."""
    js = (WEB / "plans.js").read_text(encoding="utf-8")
    css = (WEB / "plans.css").read_text(encoding="utf-8")

    def test_pointer_keyboard_and_buttons_all_save_the_position_through_the_node_update(self):
        for needle in ('"pointerdown"', '"pointermove"', '"pointerup"', "ArrowLeft", "ArrowDown", "ARROWS[e.key]", "moveBy("):
            self.assertIn(needle, self.js, needle)
        save = self.js[self.js.index("async function savePosition"):self.js.index("/* by one step")]
        self.assertIn('type: "plan:update_node"', save)
        self.assertIn("position:", save)

    def test_a_click_is_not_a_move_and_the_keyboard_keeps_its_focus(self):
        self.assertIn("Math.hypot(dx, dy) < 5", self.js)
        self.assertIn("S.justDragged", self.js)
        self.assertIn("S.refocus", self.js)
        self.assertIn("S.selected === n.id && ARROWS[e.key]", self.js)             # the arrows act on the selected step

    def test_the_buttons_are_touch_sized_and_nothing_animates_for_those_who_asked_for_less_motion(self):
        self.assertIn("width: 44px", re.search(r"@media \(pointer: coarse\)[^{]*\{ \.pl-autobtn \{([^}]*)\}", self.css).group(1))     # the corner icon is touch sized
        reduce = self.css[self.css.index("prefers-reduced-motion: reduce"):]
        self.assertIn("transition: none", reduce)
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("pl.moved", "pl.auto.title"):
            self.assertEqual(text.count(f'"{key}"'), 2, key)


class MonitorDrawTest(unittest.TestCase):
    """draw() paints the whole Monitor from one metrics reply, and the poll that calls it shows Offline when it throws, so a name in it that hides a helper
    takes the state pill and every table below it down with it."""

    def test_nothing_inside_the_script_hides_a_helper_it_goes_on_to_call(self):
        js = (WEB / "app.js").read_text(encoding="utf-8")
        top = set(re.findall(r"^const (\w+) = ", js, re.M))
        for name in sorted(top):
            self.assertIsNone(re.search(rf"^[ ]+(?:const|let) {name}\b", js, re.M), f"a local {name} hides the helper of that name")


class ConversationSizeTest(unittest.TestCase):
    """Four buttons set the text size and the width of the conversation for Chat and Agent alike, and the last choice is kept."""

    def setUp(self):
        self.js = (WEB / "chatsize.js").read_text(encoding="utf-8")
        self.html = (WEB / "index.html").read_text(encoding="utf-8")
        self.shell = (WEB / "shell.css").read_text(encoding="utf-8")
        self.i18n = (WEB / "i18n.js").read_text(encoding="utf-8")

    def test_the_buttons_are_in_the_header_both_views_share_and_the_script_is_loaded(self):
        head = self.html[self.html.index('class="sh chathead"'):self.html.index('id="acopy"')]
        for ident in ("vs-font-down", "vs-font-up", "vs-width-down", "vs-width-up"):
            self.assertIn(f'id="{ident}"', head)
            self.assertIn(f'wire("{ident}"', self.js)
        self.assertLess(head.index('id="cs-open"'), head.index('id="vs-group"'))                  # the last thing in the corner
        self.assertIn('src="web/chatsize.js"', self.html)

    def test_one_pair_of_variables_sets_both_views_and_survives_the_session(self):
        self.assertIn("var(--chat-width, 1040px)", self.shell)
        self.assertIn("var(--chat-font, 16px)", (WEB / "app.css").read_text(encoding="utf-8"))
        self.assertIn('"tadamoo.chat.size"', self.js)
        self.assertIn("try {", self.js)                                                         # storage can be missing
        self.assertEqual(self.js.count("localStorage.getItem"), 1)                              # one store for both views

    def test_the_names_exist_in_both_languages_and_the_buttons_are_touch_sized(self):
        for key in ("vs.group", "vs.font-down", "vs.font-up", "vs.width-down", "vs.width-up", "vs.now"):
            self.assertEqual(self.i18n.count(f'"{key}":'), 2, key)
        self.assertIn("min-width: 44px; min-height: 44px", self.shell[self.shell.index("pointer: coarse) { .vs-btn"):])


class DiagramAndRuleOfTwoCardTest(unittest.TestCase):
    def test_a_diagram_that_cannot_be_drawn_says_why_and_offers_to_have_it_fixed(self):
        chat = (WEB / "chat.js").read_text(encoding="utf-8")
        self.assertIn("diagram-why", chat)
        self.assertIn('T("mmd.fixask", why)', chat)
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("mmd.fix", "mmd.fixask", "vis.now"):
            self.assertEqual(text.count(f'"{key}":'), 2, key)

    def test_the_card_of_the_rule_of_two_shows_the_reason_and_can_stop_the_check(self):
        card = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn("b.instructions || b.hook || b.rule_of_two", card)
        self.assertIn('o.value === "two_off" ? T("ch.twooff")', card)
        self.assertEqual((WEB / "i18n.js").read_text(encoding="utf-8").count('"ch.twooff":'), 2)


class LiveVisualsTest(unittest.TestCase):
    """The pictures and diagrams boxes reach the open conversation at once, and the boxes show what that conversation has."""

    def test_a_change_of_a_box_is_sent_to_the_open_conversation(self):
        js = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn("`/${sid}/visuals`", js)
        self.assertIn("function visFromConversation()", js)
        self.assertIn('case "visuals":', js)
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        self.assertEqual(text.count('"ch.vis.now":'), 2)
        self.assertNotIn("next new conversation", text[text.index('"vis.help"'):text.index('"vis.help"') + 400])


class LiveSamplingAndDiagramRepairTest(unittest.TestCase):
    def test_the_temperature_and_the_reply_limit_are_saved_with_the_open_conversation(self):
        chatset = (WEB / "chatset.js").read_text(encoding="utf-8")
        self.assertIn("scope.save(read())", chatset)                                     # the whole panel, to the open conversation's record
        agent = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn('"temperature" in e', agent)
        text = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("ch.settings.temp", "ch.settings.room", "ch.settings.model", "mmd.fixing"):
            self.assertEqual(text.count(f'"{key}":'), 2, key)

    def test_a_diagram_that_cannot_be_drawn_is_repaired_before_the_person_sees_an_error(self):
        chat = (WEB / "chat.js").read_text(encoding="utf-8")
        self.assertIn('"api/diagram/fix"', chat)
        self.assertIn("const TRIES = 2", chat.replace("MAX_FIXES = 60, TRIES = 2", "const TRIES = 2"))
        self.assertIn("gaveUp", chat)
        self.assertIn("keepFix(original, source)", chat)

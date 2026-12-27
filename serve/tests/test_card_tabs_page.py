"""Folder tabs over the containers of every page, page heights that follow the interface size, and the user manual opened from the Help
button: the files are loaded, the manual and its pictures are served from their own folder and nothing else leaks out of it."""
import re
import urllib.error
import urllib.request
from pathlib import Path

from serve.tests import test_api_plans as base

WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
TABS = (WEB / "cardtabs.js").read_text(encoding="utf-8")
TABS_CSS = (WEB / "cardtabs.css").read_text(encoding="utf-8")
SHELL = (WEB / "shell.js").read_text(encoding="utf-8")
HELP = WEB / "help"
MANUAL = (HELP / "index.html").read_text(encoding="utf-8")
DIALOG = (WEB / "helpdialog.js").read_text(encoding="utf-8")


class CardTabsPageTest(base.PlansApiBase):

    def test_a_folder_with_columns_takes_its_contents_height_so_no_column_is_cut(self):
        """Squeezed to the window, the columns that did not fit went off to the side and were cut, more of them when zoomed in."""
        css = (WEB / "cardtabs.css").read_text(encoding="utf-8")
        self.assertIn(".ct-on:has(.ct-cols), .ct-on.ct-cols { flex: 0 0 auto !important; max-height: none !important; overflow: visible !important; }", css)
        self.assertIn(".ct-on:has(.ct-cols):not(.ct-cols) { height: auto !important; }", css)
        app = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn("#view-loader .ldmodelsec.ct-on { display: block !important; flex: 0 0 auto !important;", app)     # Basalt+ > Model in columns
        self.assertIn("#view-loader .ldmodelsec.ct-on > .sh, #view-loader .ldmodelsec.ct-on > #ld-models { column-span: all; }", app)

    def test_a_long_list_scrolls_with_four_rows_and_a_half_in_view(self):
        """Lists of the markup and repeated items shown as a list; side-by-side items make one row; opening a block re-measures them."""
        js = (WEB / "cardtabs.js").read_text(encoding="utf-8")
        self.assertIn("const LIST_ROWS = 4.5;", js)
        self.assertIn("function rowsHeight(list)", js)
        self.assertIn('list.style.setProperty("--ct-list-h", h + "px")', js)
        self.assertIn('attributeFilter: ["hidden", "open"]', js)
        css = (WEB / "cardtabs.css").read_text(encoding="utf-8")
        self.assertIn(".ct-scroll { max-height: min(var(--ct-list-h, 520px), calc(70vh / var(--z, 1)));", css)

    def test_every_collapsible_block_is_always_open(self):
        js = (WEB / "unfold.js").read_text(encoding="utf-8")
        self.assertIn('const OPEN = "details";', js)
        self.assertIn('if (!d.open) d.open = true;', js)
        self.assertIn('<script defer src="web/unfold.js"></script>', (WEB / "index.html").read_text(encoding="utf-8"))
        for name in ("branches.js", "changes.js", "checkpoints.js", "download.js", "models.js", "converter.js", "canary.js"):
            text = (WEB / name).read_text(encoding="utf-8")
            self.assertNotIn("data-fold", text, name)
            self.assertNotIn("dataset.fold", text, name)
        self.assertIn("details.unfolded pre { max-height:", (WEB / "app.css").read_text(encoding="utf-8"))   # a long log scrolls in its box
        self.assertIn("details.unfolded > summary { list-style: none; cursor: default; }", (WEB / "app.css").read_text(encoding="utf-8"))
        loader = (WEB / "loader.js").read_text(encoding="utf-8")
        self.assertIn('const fs = document.createElement("fieldset");', loader)       # Models > Basalt+ > Advanced: plain fields
        self.assertNotIn('adv ? "details" : "fieldset"', loader)

    def test_the_lists_of_models_are_compact_rows_and_the_picked_one_shows_everything(self):
        js = (WEB / "rowlist.js").read_text(encoding="utf-8")
        self.assertIn('const LIST = "ul.mdl-list";', js)
        self.assertIn('li.classList.toggle("mdl-sel", on)', js)
        self.assertIn('e.key !== "Enter" && e.key !== " "', js)                      # by keyboard too
        self.assertIn('<script defer src="web/rowlist.js"></script>', (WEB / "index.html").read_text(encoding="utf-8"))
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn("ul.mdl-rows > li.mdl-card:not(.mdl-sel) > :not(.mdl-h):not(.chips):not(.mdl-act) { display: none; }", css)
        self.assertIn("min-height: 48px", css)

    def test_a_setup_panel_drawn_open_does_not_ask_again_after_a_failure(self):
        js = (WEB / "voicetrain.js").read_text(encoding="utf-8")
        self.assertIn("!(setupMsg[engine] || {}).bad) loadSetup(engine, false)", js)
        self.assertIn('T("vtr.setup.again")', js)
        self.assertEqual(I18N.count('"vtr.setup.again":'), 2)

    def test_lists_scroll_on_every_page_but_logs_and_the_conversation(self):
        js = (WEB / "cardtabs.js").read_text(encoding="utf-8")
        self.assertIn("if (!view.hidden && !view.matches(NO_LIST_VIEW)) scrollLists(view);", js)
        self.assertIn('const NO_LIST_VIEW = "#view-chat";', js)
        self.assertIn(".rl-log, .log, [role='log']", js)
        self.assertIn("const LIST_MAX = 5;", js)

    def test_relaxed_drafting_no_longer_locks_the_technical_session_or_the_slots(self):
        loader = (WEB / "loader.js").read_text(encoding="utf-8")
        self.assertNotIn("el(SIDE).disabled", loader)
        self.assertNotIn('el("server.max-running").disabled', loader)
        self.assertNotIn('"side.blocked":', I18N)

    def test_a_collapsible_group_shown_as_a_folder_is_opened(self):
        """A <details> group (the Loader's Advanced, Why these safe values) becomes a folder whose title is the ear: closed, it showed nothing."""
        self.assertIn("details.ldgroup", TABS)
        self.assertIn('if (on.tagName === "DETAILS" && !on.open) on.open = true;', TABS)
    def fetch(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.headers.get("Content-Type"), r.read(64)
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type"), b""

    def test_the_page_loads_the_folder_tabs_and_the_help_dialog(self):
        for name in ("cardtabs.css", "cardtabs.js", "helpdialog.css", "helpdialog.js"):
            self.assertEqual(HTML.count(f'web/{name}"'), 1, name)
        self.assertIn('id="help-open"', HTML)
        self.assertIn('id="help-dlg"', HTML)
        self.assertNotIn("<iframe", HTML)                                      # the manual's frame is made when it is first opened
        self.assertIn('"web/help/index.html"', DIALOG)
        self.assertIn("applyT(open); applyT(dlg);", DIALOG)

    def test_the_folder_tabs_are_one_row_per_page_for_a_keyboard_and_a_screen_reader_and_never_redrawn_under_a_tap(self):
        for needle in ('setAttribute("role", "tablist")', 'setAttribute("role", "tab")', 'setAttribute("role", "tabpanel")', '"aria-selected"', '"aria-controls"',
                       "ArrowRight", "ArrowLeft", "Home", "End", "#view-chat", 'view.querySelector(".ct-tabs")', "data-ct-group", "row.dataset.sig !== sig",
                       "if (!timer) timer = setTimeout"):
            self.assertIn(needle, TABS, needle)
        self.assertIn("min-height: 44px", TABS_CSS)
        self.assertIn("min-height: 48px", TABS_CSS)
        self.assertIn("break-inside: avoid", TABS_CSS)
        self.assertIn("break-after: avoid", TABS_CSS)
        self.assertIn(".ct-off, .ct-off.ct-cols, .ct-off.ct-flat { display: none !important; }", TABS_CSS)
        self.assertNotIn("innerHTML", TABS)

    def test_every_viewport_height_follows_the_interface_size(self):
        unit = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?(?:dvh|svh|lvh|vh|dvw|svw|lvw|vw|vmin|vmax)\b")
        for css in sorted(WEB.glob("*.css")):
            text = css.read_text(encoding="utf-8")
            bare = [m.group(0) for m in unit.finditer(text) if not text[m.end():m.end() + 15].startswith(" / var(--z, 1)")]
            self.assertEqual(bare, [], css.name)
            self.assertNotIn("/ var(--z, 1)) / var(--z, 1)", text, css.name)

    def test_auto_size_follows_the_window_not_the_browser_zoom(self):
        self.assertIn("const windowWidth = () => window.outerWidth || window.innerWidth;", SHELL)
        self.assertIn("autoScale(windowWidth())", SHELL)

    def test_the_manual_and_its_pictures_are_served_and_nothing_else_leaks_out(self):
        for path, kind in (("/web/help/index.html", "text/html"), ("/web/help/help.css", "text/css"), ("/web/help/help.js", "javascript"),
                           ("/web/help/img/chat--main.webp", "image/webp")):
            code, ctype, _ = self.fetch(path)
            self.assertEqual(code, 200, path)
            self.assertIn(kind, ctype, path)
        for path in ("/web/help/../index.html", "/web/help/%2e%2e/app.js", "/web/help/img/a/b.webp", "/web/help/missing.html", "/web/x.html",
                     "/web/help/img/chat--main.png", "/web/vendor/index.html"):
            self.assertEqual(self.fetch(path)[0], 404, path)

    def test_every_picture_the_manual_shows_exists_and_every_section_is_in_the_index(self):
        pics = re.findall(r'src="img/([\w-]+\.webp)"', MANUAL)
        self.assertGreaterEqual(len(pics), 30)
        for name in pics:
            self.assertTrue((HELP / "img" / name).is_file(), name)
        for sid in re.findall(r'<section id="([\w-]+)"', MANUAL):
            self.assertIn(f'href="#{sid}"', MANUAL, sid)
        self.assertNotIn("innerHTML", (HELP / "help.js").read_text(encoding="utf-8"))

    def test_the_help_strings_are_in_both_languages(self):
        for key in ("help.label", "help.title", "help.newtab", "help.close", "help.open"):
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)


class CardTabsStickyAndStackedTest(base.PlansApiBase):

    def test_the_row_of_ears_stays_at_the_top_of_the_page_while_a_long_container_scrolls_under_it(self):
        self.assertRegex(TABS_CSS, r"\.ct-tabs \{[^}]*position: sticky; top: 0; z-index: 5; background: var\(--bg\);")

    def test_the_columns_depend_on_the_width_alone_and_keep_the_height_they_had(self):
        """A choice that adds or removes content (Cohere or Whisper, a warning, more options) must not change the number of columns or move a block."""
        self.assertIn("function place(target, kids, names, l, keepIt)", TABS)          # each block stays in the column where the person has seen it
        self.assertIn("if (l) l.touched = true;", TABS)
        self.assertIn("const fresh = list.some(", TABS)                               # a page that drew its blocks again is laid out again at once, not 200 ms later
        self.assertNotIn("ct-narrow", TABS + TABS_CSS)
        self.assertIn(".ct-cols:not(.ct-measure) > .ct-brk { break-before: column; }", TABS_CSS)
        self.assertIn(".ct-cols:not(.ct-measure) > .ct-same { break-before: avoid; }", TABS_CSS)
        self.assertIn(".view { scrollbar-gutter: stable; }", TABS_CSS)                 # a scroll bar that comes or goes does not change the width
        blocks = (".vt-grid {", ".vl-list {", "#view-settings {", ".me-cols {", ".tr-cards {", ".pm-grid {", ".pl-side {", ".sm-switches {")
        for name in ("voicetab.css", "voice.css", "shell.css", "memories.css", "traces.css", "permissions.css", "plans.css", "smarthome.css"):
            for line in (WEB / name).read_text(encoding="utf-8").splitlines():
                if any(b in line for b in blocks):
                    self.assertNotIn("repeat(auto-fit", line, name)        # an empty track must keep its width: auto-fill, so the count follows the window

    def test_containers_that_stood_side_by_side_go_one_under_the_other_so_each_can_flow_into_columns(self):
        self.assertIn('cls(box, "ct-stack", stacked);', TABS)
        self.assertIn("if (stacked) for (const p of parts) shape(p);", TABS)
        self.assertIn('"ct-stack"', TABS)                                                       # it is one of the classes this module owns and cleans up
        self.assertIn(".ct-stack { display: block !important; }", TABS_CSS)
        self.assertNotIn("LONG", TABS)                                                           # the columns never depend on how tall the content is: the width alone decides

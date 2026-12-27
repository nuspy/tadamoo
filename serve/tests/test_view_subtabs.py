"""The pages under a tab: Monitor holds Server LLM, Hardware, LOGS, Security and the VRAM Explorer; Settings holds General, Assistant, Permissions,
Personalities, Memories, Web search, Network and access, System, the Wallet and Smart Home; Voice and avatar and Message channels have pages of their own."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
SUB = (WEB / "subtabs.js").read_text(encoding="utf-8")
APP = (WEB / "app.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")


class ViewSubtabsTest(unittest.TestCase):
    def test_hardware_logs_wallet_and_smarthome_are_not_tabs_of_their_own_but_stay_views(self):
        for name in ("hardware", "logs", "wallet", "smarthome"):
            self.assertNotIn(f'id="tab-{name}"', HTML)
            self.assertIn(f'id="view-{name}"', HTML)
            self.assertIn(f'"{name}"', re.search(r"const VIEWS = \[([^\]]*)\]", APP).group(1))
            self.assertIn(f"aria-labelledby=\"sub-{name}\"", HTML)                   # the strip's button names the page
        self.assertIn('const TAB_OF = { hardware: "stats", logs: "stats", security: "stats", vram: "stats", wallet: "settings", smarthome: "settings", voicechat: "voice" };', APP)

    def test_the_strip_is_one_element_filled_by_the_script_and_loaded_after_the_app(self):
        self.assertEqual(HTML.count('id="viewsub"'), 1)
        self.assertLess(HTML.index("web/app.js"), HTML.index("web/subtabs.js"))
        for banned in ("innerHTML", "insertAdjacentHTML", "eval("):
            self.assertNotIn(banned, SUB)
        self.assertRegex(SUB, r"stats: \[[^\]]*sub\.server[^\]]*tab\.hardware[^\]]*tab\.logs")
        self.assertRegex(SUB, r"settings: \[[^\]]*sub\.general[^\]]*sub\.assistant[^\]]*sub\.permissions[^\]]*sub\.personas[^\]]*sub\.memories[^\]]*sub\.websearch[^\]]*sub\.network[^\]]*sub\.system[^\]]*sub\.shortcuts[^\]]*tab\.wallet[^\]]*tab\.smarthome")
        self.assertRegex(SUB, r"voice: \[[^\]]*sub\.v\.try[^\]]*sub\.v\.conversation[^\]]*sub\.v\.avatar[^\]]*sub\.v\.meetings[^\]]*sub\.v\.calls")
        self.assertRegex(SUB, r"channels: \[[^\]]*sub\.ch\.telegram[^\]]*\]")                 # the command line moved to Settings > Shortcuts

    def test_every_settings_section_belongs_to_a_page_and_the_old_index_is_gone(self):
        self.assertNotIn("st-index", HTML)
        block = HTML[HTML.index('id="view-settings"'):HTML.index('id="view-logs"')]
        sections = re.findall(r'<section class="sec [^>]*>', block)
        self.assertGreaterEqual(len(sections), 7)
        for tag in sections:
            self.assertRegex(tag, r'data-sub="(general|assistant|permissions|personas|voice|memories|websearch|network|installs|system|shortcuts)"', tag)

    def test_every_page_of_voice_and_of_the_channels_is_a_section_of_its_view(self):
        voice = HTML[HTML.index('id="view-voice"'):HTML.index('id="view-contacts"')]
        for sub in ("try", "conversation", "avatar", "meetings", "calls"):
            self.assertIn(f'data-sub="{sub}"', voice)
        channels = HTML[HTML.index('id="view-channels"'):HTML.index('id="view-rag"')]
        self.assertIn('data-sub="telegram"', channels)
        settings = HTML[HTML.index('id="view-settings"'):HTML.index('id="view-logs"')]
        self.assertIn('data-sub="shortcuts" id="tm-section"', settings)                             # the command line is a page of Settings > Shortcuts
        self.assertIn('id="tab-channels" data-view="channels"', HTML)
        self.assertIn('"channels"', re.search(r"const VIEWS = \[([^\]]*)\]", APP).group(1))

    def test_the_monitor_has_no_tasks_or_changes_panel_and_the_requests_list_is_long(self):
        monitor = HTML[HTML.index('id="view-stats"'):HTML.index('id="view-plans"')]
        self.assertNotIn("task-root", monitor)
        self.assertNotIn("changes-root", monitor)
        from serve.service_core import REQUESTS_SHOWN
        self.assertGreaterEqual(REQUESTS_SHOWN, 100)

    def test_the_labels_exist_in_both_languages(self):
        for key in ("sub.server", "sub.general", "sub.assistant", "sub.permissions", "sub.system", "sub.v.try", "sub.v.calls", "sub.ch.telegram", "tab.channels"):
            self.assertEqual(I18N.count(f'"{key}":'), 2, key)

    def test_the_voice_conversations_have_their_own_page_under_voice_and_avatar_and_leave_the_chat_list(self):
        chat = (WEB / "agentchat.js").read_text(encoding="utf-8")
        self.assertIn('{ id: "voicechat", view: "voicechat", label: () => T("sub.v.chats") }', SUB)                # a page of the voice strip
        self.assertIn('voicechat: "chat"', APP)                                                                        # drawn with the Chat's own page and code
        self.assertIn('voicechat: "voice"', APP)                                                                       # under the Voice and avatar tab
        self.assertIn('const inContext = x => (inVoice() ? isVoiceSession(x) : !isVoiceSession(x) &&', chat)             # only there, and never in the Chat or Agentic coding


if __name__ == "__main__":
    unittest.main()

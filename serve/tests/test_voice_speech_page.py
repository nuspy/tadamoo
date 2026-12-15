"""The Reading voices card and the hearing of a sentence (Settings > Voice): the files are loaded in the order they need, the card is mounted next to the
cloning card, every string it can show is in both languages (the ones built from the engines' lists too), and nothing the server says goes into HTML.
No server is started."""
import json
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
ROOT = WEB.parents[1]
HTML = (WEB / "index.html").read_text(encoding="utf-8")
SPEECH = (WEB / "voicespeech.js").read_text(encoding="utf-8")
PREVIEW = (WEB / "voicepreview.js").read_text(encoding="utf-8")
CLONE = (WEB / "voiceclone.js").read_text(encoding="utf-8")
TAB = (WEB / "voicetab.js").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")
PARAMS = json.loads((ROOT / "voice" / "callbridge" / "engines" / "speech_params.json").read_text(encoding="utf-8"))


def both(key: str) -> bool:
    return len(re.findall(r'"' + re.escape(key) + r'":', I18N)) == 2          # once for English, once for Italian


class PageTest(unittest.TestCase):
    def test_the_files_load_in_the_order_they_need_and_the_card_sits_before_the_cloning_card(self):
        order = [HTML.index(f'src="web/{n}.js"') for n in ("voicepreview", "voicespeech", "voiceclone")]
        self.assertEqual(order, sorted(order))
        self.assertIn('href="web/voicespeech.css"', HTML)
        self.assertLess(TAB.index("window.VoiceSpeech.settingsCard(api)"), TAB.index("window.VoiceClone.settingsCard(api)"))

    def test_every_string_is_in_both_languages_the_built_ones_too(self):
        keys = set(re.findall(r'T\("(spk\.[\w.]+)"', SPEECH + PREVIEW + CLONE))
        for engine in PARAMS["engines"]:
            keys.add(f"spk.about.{engine}")
        settings = PARAMS["common"] + [s for e in PARAMS["engines"].values() for s in e]
        for s in settings:
            keys |= {f"spk.p.{s['id']}", f"spk.h.{s['id']}", f"spk.g.{s['group']}"}
        keys |= {"spk.pv.default.en", "spk.pv.default.it"}
        built = {"spk.p.", "spk.h.", "spk.g.", "spk.about.", "spk.pv.default."}
        for key in sorted(keys - built):
            self.assertTrue(both(key), key)

    def test_the_server_text_enters_the_page_as_text_only(self):
        for src in (SPEECH, PREVIEW):
            for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
                self.assertNotIn(bad, src)

    def test_the_card_has_the_roles_the_keyboard_and_the_touch_sizes_it_needs(self):
        self.assertIn('setAttribute("role", "tablist")', SPEECH)
        self.assertIn('"ArrowRight"', SPEECH)
        self.assertIn("aria-selected", SPEECH)
        css = (WEB / "voicespeech.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertNotRegex(css, r"overflow-x:\s*scroll")

    def test_the_cloning_card_hears_through_the_shared_preview_not_a_route_of_its_own(self):
        self.assertIn("VoicePreview.hear(ui.api", CLONE)
        self.assertNotIn("/brain/say", CLONE)
        self.assertIn('VoiceSpeech.fields(ui.api, entry, "clone"', CLONE.replace("window.", ""))

    def test_zonos3_reading_settings_are_in_the_reading_card_and_not_in_its_cloning_card(self):
        zonos = (WEB / "voicezonos.js").read_text(encoding="utf-8")
        self.assertIn("api/voice/zonos3", SPEECH)
        self.assertIn('entry.id === "zonos3"', SPEECH)
        self.assertNotIn("ui.rate", zonos)
        self.assertNotIn("ui.speed", zonos)
        self.assertIn('"zs-clone"', zonos)                                                       # how a clip is cloned stays there

    def test_the_other_pages_open_an_engine_panel_through_one_link(self):
        self.assertIn("VoiceSpeech.link(f.engine)", (WEB / "voiceload.js").read_text(encoding="utf-8"))
        self.assertIn("VoiceSpeech.link(readerEngine)", TAB)
        self.assertIn('"tadamoo:speech-engine"', SPEECH)

    def test_an_engine_with_no_language_list_offers_the_languages_of_its_voices(self):
        self.assertIn("ofVoices", SPEECH)

    def test_the_tab_keeps_its_engine_in_this_browser_only(self):
        self.assertIn("localStorage", SPEECH)
        self.assertIn("catch", SPEECH.split("const stored")[1][:200])


if __name__ == "__main__":
    unittest.main()

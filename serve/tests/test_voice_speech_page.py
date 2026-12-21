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
        self.assertIn('entry.id === "zonos3" || entry.id === "zonos3full"', SPEECH)
        self.assertNotIn("ui.rate", zonos)
        self.assertNotIn("ui.speed", zonos)
        self.assertNotIn('"zs-clone"', zonos)                                                    # how a clip is cloned follows the engine: the light version from the fingerprint, the complete one from the reference encoder
        self.assertIn('ui.engine === "zonos3full" ? "reference" : "embedding"', zonos)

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


class ExplicitSaveTest(unittest.TestCase):
    """The reading voices card keeps its values only when Save is pressed; Hear uses what the card shows, saved or not, for every engine."""

    def test_a_change_waits_for_save_and_hear_takes_the_values_on_the_card(self):
        self.assertIn("function control(api, entry, spec, onSaved, onChange, manual)", SPEECH)
        self.assertIn("if (!manual) keep(api, entry.id, onSaved);", SPEECH)                       # the cloning card's own settings are still kept as they are made
        self.assertIn('fields(api, entry, "read", onSaved, refresh, true)', SPEECH)                # the reading panel asks for the manual way
        self.assertIn('T("spk.save")', SPEECH)
        self.assertIn('api("POST", "api/voice/speech-params", { engine: entry.id, values: entry.values })', SPEECH)
        self.assertIn("params: { ...entry.values, ...(entry.zonos || {}) }", SPEECH)               # Hear: the values shown, ZONOS3's two included
        clone = (WEB / "voiceclone.js").read_text(encoding="utf-8")
        self.assertNotIn('"read", onSaved, refresh, true', clone)

    def test_zonos3_reading_settings_wait_for_save_as_well(self):
        self.assertNotIn('api("POST", "api/voice/zonos3", { [key]:', SPEECH)                       # no longer posted as the slider moves
        self.assertIn('api("POST", "api/voice/zonos3", entry.zonos)', SPEECH)

    def test_the_texts_exist_in_both_languages(self):
        i18n = (WEB / "i18n.js").read_text(encoding="utf-8")
        for key in ("spk.save", "spk.revert", "spk.unsaved"):
            self.assertEqual(i18n.count(f'"{key}"'), 2, key)

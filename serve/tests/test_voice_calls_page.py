"""The card of Settings > Voice > Phone calls that says how a call is answered (web/voicecalls.js): it asks the server only through api/voice/calls, puts what the server says
into the page as text, has a control for every choice of the settings, and every text it uses exists in both languages with the same placeholders."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
JS = (WEB / "voicecalls.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
I18N = (WEB / "i18n.js").read_text(encoding="utf-8")


class CallsPageTest(unittest.TestCase):
    def test_the_card_is_loaded_in_the_phone_calls_page(self):
        self.assertIn('src="web/voicecalls.js"', HTML)
        self.assertIn('id="vph-calls-root"', HTML)
        self.assertLess(HTML.index('id="vph-set-root"'), HTML.index('id="vph-calls-root"'))

    def test_it_asks_the_server_only_through_its_own_route(self):
        self.assertIn('"api/voice/calls"', JS)
        self.assertNotRegex(JS, r'fetch\(\s*["`]/')
        self.assertEqual(set(re.findall(r'api\("(?:GET|POST)", "([^"]+)"', JS)), {"api/voice/calls", "api/voice/models", "api/voice/service/call", "api/personas"})
        # the voice service is asked only for the lists of engines and voices, by reading
        self.assertEqual(sorted(re.findall(r'svc\("(GET|POST)", "([^"]+)"', JS)), [("GET", "/engines/voices"), ("GET", "/voices/cloned")])

    def test_the_engine_and_the_voice_are_dropdowns_filled_from_the_voice_service_and_the_cloud_is_a_choice(self):
        self.assertIn('function engineField(v, id = "vc-voice-engine"', JS)
        self.assertIn('function voiceField(v, id = "vc-voice-name"', JS)
        self.assertIn('select(id, T("vc.voice.engine")', JS)
        self.assertIn('select(id, T("vc.voice.name")', JS)
        self.assertIn('["cloud", T("vc.voice.engine.cloud")]', JS)
        self.assertIn("e.is_downloaded", JS)                                       # only the engines that are installed
        self.assertIn("e.engine === v.engine", JS)                                 # the voices are those of the chosen engine
        self.assertIn('put({ engine: x, name: "" })', JS)                          # another engine, another list: the voice goes back to the engine's own
        self.assertIn('text(id, T("vc.voice.name")', JS)                           # the cloud and a silent voice service: the name is typed

    def test_the_personality_has_explicit_choices_and_the_default_one_has_a_name_an_engine_and_a_voice(self):
        self.assertIn('["@chat", T("vc.persona.chat")]', JS)
        self.assertIn('["@default", T("vc.persona.default")]', JS)
        self.assertNotIn('T("vc.persona.same")', JS)                                # no empty choice
        for ident in ("vc-default-name", "vc-default-engine", "vc-default-voice", "vc-first"):
            self.assertIn(ident, JS)

    def test_the_read_only_tools_of_the_brain_are_chosen_in_the_card(self):
        self.assertIn('check("vc-tool-" + t', JS)
        self.assertIn("brain: { tools:", JS)

    def test_what_the_server_says_enters_the_page_as_text(self):
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(banned, JS)

    def test_there_is_a_control_for_every_choice(self):
        for control in ("vc-brain", "vc-effort", "vc-tool-", "vc-voice-engine", "vc-voice-name", "vc-listen", "vc-cloud-tts", "vc-cloud-stt", "vc-duplex", "vc-closing", "vc-over-same",
                        "vc-over-enabled", "vc-over-timeout", "vc-over-duck", "vc-over-offer", "vc-over-smart", "vc-lang-same", "vc-lang-follow"):
            self.assertIn(control, JS)
        for key in ("duck_min_voice_s", "interrupt_min_voice_s", "duck_release_s"):
            self.assertIn(f'"{key}"', JS)

    def test_a_part_goes_back_to_the_voices_own_with_none_and_starts_its_own_with_an_empty_object(self):
        self.assertIn("interruptions: on ? null : {}", JS)
        self.assertIn("language: on ? null : {}", JS)

    def test_every_text_exists_in_english_and_italian_with_the_same_placeholders(self):
        keys = sorted(set(re.findall(r'T\("([a-z_.]+)"', JS)) | {"vi." + k for k in ("duck_min_voice_s", "interrupt_min_voice_s", "duck_release_s")})
        keys = [k for k in keys if not k.endswith(".")]
        self.assertGreater(len(keys), 30)
        for key in keys:
            found = re.findall(r'"' + re.escape(key) + r'": "((?:[^"\\]|\\.)*)"', I18N)
            self.assertGreaterEqual(len(found), 2, key)
            self.assertEqual(sorted(re.findall(r"\{\d+\}", found[0])), sorted(re.findall(r"\{\d+\}", found[1])), key)

    def test_the_controls_are_found_in_the_mobile_layout_classes_the_other_phone_cards_use(self):
        for cls in ("vo-card", "vo-field", "vo-check", "vo-help", "vo-note"):
            self.assertIn(cls, JS)
        self.assertIn("inputMode", JS)
        self.assertNotRegex(JS, r"emoji|[\U0001F300-\U0001FAFF]")


if __name__ == "__main__":
    unittest.main()


class ClonedVoicesRefreshTest(unittest.TestCase):
    """A voice cloned, made again or removed reaches every picker without reloading the page: the cloning card says it (`voices:changed`), the others read the lists again."""

    def test_the_cloning_card_announces_and_the_pickers_listen(self):
        web = Path(__file__).resolve().parents[1] / "web"
        src = {n: (web / f"{n}.js").read_text(encoding="utf-8") for n in ("voiceclone", "personas", "voicecalls", "voicespeech", "voicelanguage")}
        self.assertIn('dispatchEvent(new Event("voices:changed"))', src["voiceclone"])
        for name in ("personas", "voicecalls", "voicespeech", "voicelanguage"):
            self.assertIn('addEventListener("voices:changed"', src[name], name)

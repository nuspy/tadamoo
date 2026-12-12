"""The language of the avatar's own answer picks its voice: the text detector (voice_commands.detect_language), the language session's
`on_reply`, and a session whose brain answers in English while the voice is the Italian one. Stand-in STT, TTS and brain; no model."""
import pytest
from test_language_session import FakeRouter, session
from test_language_streaming import drive, make

from callbridge.language_follow import LanguageSettings
from callbridge.voice_commands import detect_language

HU = "Igen, ez nagyon jó kérdés, és most már tudom, hogy mit szeretnék mondani."
IT = "Sì, questa è una bella domanda, e adesso so che cosa vorrei dire."


@pytest.mark.parametrize("text,code", [
    (HU, "hu"),
    (IT, "it"),
    ("Yes, this is what I think you should do with it.", "en"),
    ("Ciao", None),                                     # one word gives nothing away
    ("", None),
    ("これはテストです", "ja"),
])
def test_the_language_of_a_text(text, code):
    assert detect_language(text) == code


def test_a_tie_between_two_languages_gives_nothing():
    assert detect_language("ciao hello grazie thanks") is None


def test_the_answers_language_moves_the_voice_in_follow_mode_only():
    s = session(LanguageSettings(enabled=("it", "en", "hu")), voice="Shan", engine="xtts", router=FakeRouter(active="xtts"))
    out = s.on_reply("hu")
    assert out.voice == "Shan" and out.engine == "xtts"                  # the same cloned voice, now speaking Hungarian
    assert out is not None and out.changed and out.language == "hu" and out.reason == "reply" and s.language == "hu"
    assert s.on_reply("hu") is None                                       # already there
    assert s.on_reply("fr") is None                                       # not an enabled language
    assert s.on_reply(None) is None
    locked = session(LanguageSettings(enabled=("it", "en", "hu")))
    locked.request("en")
    assert locked.on_reply("hu") is None and locked.language == "en"      # a language the person asked for stays


def test_an_answer_in_another_language_is_read_with_that_languages_voice():
    s, brain, stt, tts, router = make(enabled=("it", "en", "hu"))
    answer = "Yes, this is what I think you should do with it now."

    def respond(text, source="mic", **kw):
        brain.asked.append((text, source))
        yield answer
    brain.respond_stream = respond
    drive(s, stt, tts, ("dimmi qualcosa in inglese per favore adesso", "it"))
    assert s.language == "en" and tts.configured[0][:2] == ("af_heart", "en-us")    # the English voice before the words are sent
    assert brain.languages[0] == ("English", "en")

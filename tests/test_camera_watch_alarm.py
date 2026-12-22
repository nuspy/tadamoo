"""The alarm's sequence with fake effects: the order of the steps, the person's yes, the cool-down, and the stop."""
import threading
import time

from tadamoo.camera_watch import settings, texts
from tadamoo.camera_watch.alarm import Alarm


class Fx:
    def __init__(self, call_status="ended", answer=True):
        self.events, self.call_status, self.answer = [], call_status, answer
        self.lock = threading.Lock()

    def add(self, *e):
        with self.lock:
            self.events.append(e)

    def names(self):
        return [e[0] for e in self.events]

    def notify(self, title, text): self.add("notify", title)
    def confirm(self, question, timeout_s): self.add("confirm", timeout_s); return self.answer
    def call(self, number, language, lines): self.add("call", number, language, lines["alert"]); return {"status": self.call_status}
    def speak(self, text, language): self.add("speak", text, language)
    def siren_on(self, max_volume): self.add("siren_on", max_volume)
    def siren_off(self): self.add("siren_off")
    def restore_volume(self): self.add("restore")
    def log(self, text): pass


def cfg(**alarm):
    base = {"emergency_call": {"enabled": True, "number": "112", "language": "hu", "address": "Nagymező utca 18", "situation": ""},
            "owner_call": {"enabled": True, "number": "+36301234567", "language": "it"},
            "siren": {"enabled": True, "max_volume": True}, "messages": {"enabled": True, "language": "it", "pause_s": 0, "texts": ["uno", "due"]}}
    for k, v in alarm.items():
        base[k] = {**base.get(k, {}), **v} if isinstance(v, dict) else v
    return settings.clean({"alarm": base})


def run(fx, doc, **kw):
    a = Alarm(fx, lambda: doc, burst_s=0.02, max_s=0.3, cooldown_s=kw.pop("cooldown_s", 0), **kw)
    assert a.trigger("people", "Ingresso")
    a.join(10)
    return a


def test_the_notice_comes_first_then_the_call_then_the_siren_with_the_lines():
    fx = Fx()
    run(fx, cfg())
    names = fx.names()
    assert names[0] == "notify" and names.index("call") < names.index("siren_on") and names.index("call") < names.index("speak")
    assert fx.events[names.index("call")][1:3] == ("112", "hu") and "Nagymező utca 18" in fx.events[names.index("call")][3]
    assert [e[1] for e in fx.events if e[0] == "speak"][:2] == ["uno", "due"] and fx.events[-1] == ("restore",)
    assert [e for e in fx.events if e[0] == "call"][1][1] == "+36301234567"          # the owner is called after the emergency service


def test_the_siren_waits_for_the_call_even_when_the_call_failed():
    fx = Fx(call_status="failed")
    run(fx, cfg())
    assert fx.names().index("call") < fx.names().index("siren_on")


def test_with_the_call_off_the_siren_starts_at_once():
    fx = Fx()
    run(fx, cfg(emergency_call={"enabled": False}, owner_call={"enabled": False}))
    assert "call" not in fx.names() and fx.names()[:2] == ["notify", "siren_on"]


def test_the_owner_hears_whether_the_emergency_call_was_made():
    assert "Ho chiamato" in texts.owner("it", "done")["alert"] and "non è andata a buon fine" in texts.owner("it", "failed")["alert"]
    assert "Ho chiamato" not in texts.owner("it", "")["alert"]


def test_waiting_for_the_person_a_no_cancels_the_call_and_a_yes_places_it():
    fx = Fx(answer=False)
    run(fx, cfg(emergency_call={"confirm": {"required": True, "timeout_s": 7, "on_timeout": "call"}}))
    assert "confirm" in fx.names() and [e[1] for e in fx.events if e[0] == "call"] == ["+36301234567"] and fx.events[fx.names().index("confirm")][1] == 7
    fx = Fx(answer=True)
    run(fx, cfg(emergency_call={"confirm": {"required": True}}))
    assert [e[1] for e in fx.events if e[0] == "call"][0] == "112"


def test_no_answer_in_time_calls_or_not_as_set():
    fx = Fx(answer=None)
    run(fx, cfg(emergency_call={"confirm": {"required": True, "on_timeout": "call"}}))
    assert "112" in [e[1] for e in fx.events if e[0] == "call"]
    fx = Fx(answer=None)
    run(fx, cfg(emergency_call={"confirm": {"required": True, "on_timeout": "cancel"}}))
    assert "112" not in [e[1] for e in fx.events if e[0] == "call"]


def test_a_second_alarm_waits_for_the_cool_down():
    fx = Fx()
    a = Alarm(fx, lambda: cfg(), burst_s=0.01, max_s=0.1, cooldown_s=5)
    assert a.trigger("people") and not a.trigger("people")
    a.join(10)
    assert not a.trigger("people")


def test_the_lines_come_from_the_language_when_the_list_is_empty():
    fx = Fx()
    run(fx, cfg(messages={"texts": [], "language": "hu"}))
    assert [e[1] for e in fx.events if e[0] == "speak"][0] == texts.deterrent("hu")[0]


def test_stop_silences_everything():
    fx = Fx()
    a = Alarm(fx, lambda: cfg(emergency_call={"enabled": False}, owner_call={"enabled": False}), burst_s=0.05, max_s=30, cooldown_s=0)
    a.trigger("people")
    time.sleep(0.2)
    a.stop()
    a.join(5)
    assert not a.running and fx.names()[-2:] == ["siren_off", "restore"]


def test_a_failing_effect_does_not_stop_the_rest():
    fx = Fx()
    fx.notify = lambda title, text: (_ for _ in ()).throw(RuntimeError("server down"))
    run(fx, cfg())
    assert "call" in fx.names() and "siren_on" in fx.names()


def test_the_emergency_text_has_the_address_and_every_language_has_one():
    for lang in ("hu", "it", "en", "de", "fr"):
        t = texts.emergency(lang, "Via Roma 1", "Ho sentito dei rumori")
        assert "Via Roma 1" in t["alert"] and "Via Roma 1" in t["repeat"] and t["bye"]

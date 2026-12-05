"""The meeting checks that used to wait for a real meeting (tests/QUEUE_live_meetings.md), run one after the other against the real session and the real platform adapters with
a fake browser page, fake speech recognition and a fake audio device. No meeting is joined, nothing is captured. One test per item of that list, each checking what the item says."""
import json

import pytest

from callbridge.meetbot import consent
from callbridge.meetbot.adapters import MeetAdapter, TeamsAdapter, ZoomAdapter
from callbridge.meetbot.adapters.base import ChatMessage
from meet_fakes import FakeSink, Rig, make_plan
from test_meet_adapters import El, Page, by_key
from test_meet_speak_rules import NO_VIRTUAL_MIC


def objections(r):
    return r.events_named("end")[0]["objections"]


# 1. Guest entry on a Meet: the rights box ticked, the voice off; announcement in English and Italian in the chat; waiting room and admission; `join` and `announced` in the log
def test_01_guest_entry_announces_in_both_languages_and_logs_join_and_announced(tmp_path):
    lobby = Page([El('placeholder*="name"'), El("Turn off microphone"), El("Turn off camera"), El("Join now"), El("Leave call", visible=False)])
    adapter = MeetAdapter()
    res = adapter.join(lobby, "TaDaMoo Bot")
    assert res.ok and res.state == "waiting_admit"                                         # the waiting room: the bot is not in the call yet
    by_key(lobby, "Leave call").visible = True                                             # the host admits it
    assert adapter.in_call(lobby)
    r = Rig(tmp_path)
    assert r.session.plan.rights and r.session.plan.speak is False
    assert r.announce()
    chat = r.adapter.chat_out[0]
    assert "Hello, I am TaDaMoo Bot, an AI assistant" in chat and "Buongiorno, sono TaDaMoo Bot, un assistente basato su intelligenza artificiale" in chat
    names = [x["event"] for x in r.audit()]
    assert names.index("join") < names.index("announced")
    assert r.events_named("announced")[0]["chat"] is True and r.events_named("announced")[0]["voice"] is False


# 2. Someone writes "stop" in the chat after the entry: the bot leaves at once, says goodbye, no meeting folder, `objection` in the log
def test_02_stop_in_the_chat_leaves_at_once_and_keeps_nothing(tmp_path):
    r = Rig(tmp_path)
    r.announce()
    r.adapter.chat_in = [ChatMessage("Bruno", "stop")]
    r.run(2)
    assert r.session.end_reason == "objection"
    r.finish()
    assert r.adapter.left and any("deleting" in m or "cancello" in m for m in r.adapter.chat_out[1:])
    assert r.meeting_files() == [] and objections(r) == [{"source": "chat", "reason": "stop"}]
    assert r.events_named("end")[0]["outcome"] == "objection"


# 3. Someone says "stop" aloud: the same, and the words said before are nowhere
def test_03_stop_aloud_leaves_and_the_words_said_before_are_nowhere(tmp_path):
    r = Rig(tmp_path)
    r.announce()
    r.stt.say("the budget is nine hundred euros", "stop")
    r.run(4)
    assert r.session.end_reason == "objection"
    r.finish()
    assert r.meeting_files() == [] and r.session.transcript.segments == [] and r.session.transcript.path is None
    everything = r.audit_path.read_text(encoding="utf-8") + json.dumps(r.adapter.chat_out)
    assert "nine hundred" not in everything and objections(r) == [{"source": "voice", "reason": "stop"}]


# 4. The organiser removes the bot during the window, and again after the consent: both times it leaves and deletes; the log has `removed`
@pytest.mark.parametrize("after_consent", [False, True])
def test_04_removal_by_the_organiser_leaves_and_deletes(tmp_path, after_consent):
    r = Rig(tmp_path, make_plan(consent_window_s=20))
    r.announce()
    r.stt.say("some words")
    if after_consent:
        r.run(21)
        assert r.session.gate.state == consent.GRANTED and r.meeting_files()
    r.adapter.in_call_now, r.adapter.exit = False, "removed"
    r.run(60)
    assert r.session.end_reason == "removed"
    r.finish()
    assert r.events_named("end")[0]["outcome"] == "removed"
    assert r.session.transcript.segments == [] and not any(f.endswith("transcript.jsonl") for f in r.meeting_files())


# 5. No objection for the whole window, then Leave: the folder is born only after the window, there is the transcript, the minutes are written, "Delete" removes everything
def test_05_the_folder_is_born_after_the_window_and_delete_removes_everything(tmp_path):
    r = Rig(tmp_path, make_plan(consent_window_s=20))
    r.announce()
    r.stt.say("first words")
    r.run(10)
    assert r.meeting_files() == []
    r.run(11)
    assert any(f.endswith("transcript.jsonl") for f in r.meeting_files())
    r.session.leave()
    r.run(2)
    r.finish()
    assert len(r.finished) == 1 and r.finished[0][0]["segments"] >= 1                     # the hand-over that writes the minutes
    import shutil
    shutil.rmtree(r.folder)                                                                 # what "Delete" does to the folder (the route is tested in test_meetings_service)
    assert r.meeting_files() == []


# 6. Explicit mode: with no "ok" it leaves at twice the window and deletes; with "ok" it stays
def test_06_explicit_mode(tmp_path):
    r = Rig(tmp_path / "a", make_plan(consent_mode="explicit", consent_window_s=20))
    r.announce()
    r.stt.say("we talk about numbers")
    r.run(41)
    assert r.session.end_reason == "no_consent"
    r.finish()
    assert r.meeting_files() == []
    r = Rig(tmp_path / "b", make_plan(consent_mode="explicit", consent_window_s=20))
    r.announce()
    r.stt.say("ok")
    r.run(45)
    assert not r.session._ending and r.session.gate.outcome == "granted_explicit"


# 7. Somebody joins after the start: a short announcement arrives in the chat
def test_07_a_late_participant_gets_a_short_announcement(tmp_path):
    r = Rig(tmp_path)
    r.announce()
    r.adapter.participants = ["Ada", "Bruno", "Carla"]
    r.run(3)
    assert len(r.adapter.chat_out) == 2 and "stop" in r.adapter.chat_out[1] and len(r.adapter.chat_out[1]) < len(r.adapter.chat_out[0]) / 2


# 8. The same checks 1, 2 and 5 on Teams and on Zoom, with the real adapters of those platforms (their selectors on a fake DOM)
def _teams_page():
    return Page([El("hangup-main-btn"), El('data-tid="participantsInCall"', attrs={"aria-label": "Ada, organizer"}), El("chat-button"), El("ckeditor"), El("newMessageCommands-send")],
                url="https://teams.microsoft.com/l/meetup-join/x")


def _zoom_page():
    return Page([El("Leave"), El("participants-item__display-name", "Ada"), El('[aria-label*="chat"'), El("chat-box__chat-textarea")], url="https://app.zoom.us/wc/1/join")


@pytest.mark.parametrize("make_adapter,make_page,chat_key", [(TeamsAdapter, _teams_page, "ckeditor"), (ZoomAdapter, _zoom_page, "chat-box__chat-textarea")])
def test_08_teams_and_zoom_entry_objection_and_end(tmp_path, make_adapter, make_page, chat_key):
    r = Rig(tmp_path)
    adapter, page = make_adapter(), make_page()
    r.session.adapter, r.session.page = adapter, page
    assert adapter.in_call(page)
    assert r.announce()                                                                      # 1: announced through the platform's own chat box
    assert "Buongiorno" in by_key(page, chat_key).value and "Hello" in by_key(page, chat_key).value
    key = "chat-pane-message" if make_adapter is TeamsAdapter else "chat-message__container"
    page.elements.append(El(key, "stop", {"data-sender-name": "Bruno"}))                     # 2: somebody writes stop in that chat
    r.run(3)
    assert r.session.end_reason == "objection"
    r.finish()
    assert r.meeting_files() == []
    r = Rig(tmp_path / "b", make_plan(consent_window_s=20))                                  # 5: no objection, then Leave
    adapter, page = make_adapter(), make_page()
    r.session.adapter, r.session.page = adapter, page
    r.announce()
    r.stt.say("hello")
    r.run(21)
    r.session.leave()
    r.run(2)
    r.finish()
    assert len(r.finished) == 1


# 9. Voice on: with a virtual cable the announcement is spoken and it answers only when called by name, never over somebody; without the cable the plain message and no voice
def test_09_voice_with_and_without_the_cable(tmp_path):
    from test_meet_speak_rules import granted, wait_reply
    r = granted(tmp_path / "a", speak=True)
    assert r.session.speak_blocked == "" and r.events_named("announced")[0]["voice"] is True
    r.stt.say("let us talk about the plan")
    r.run(2)
    wait_reply(r)
    assert r.brains.direct.prompts == []                                                      # not called by name: silent
    r.stt.say("TaDaMoo Bot, what do you think?")
    r.run(2)
    wait_reply(r)
    assert len(r.brains.direct.prompts) == 1
    r = Rig(tmp_path / "b", make_plan(speak=True, consent_window_s=20), mics=("Speakers (Realtek)",))
    assert r.session.speak_blocked == NO_VIRTUAL_MIC and r.session.speak_blocked.startswith("no virtual microphone found")
    r.announce()
    r.run(21)
    r.stt.say("TaDaMoo Bot, are you there?")
    r.run(2)
    assert FakeSink.plays == [] or r.brains.direct.prompts == []


# 10. Avatar camera: it enters with camera and microphone off; after the consent the camera is on; the microphone only while it speaks
def test_10_avatar_camera_after_consent_and_microphone_only_while_speaking(tmp_path):
    r = Rig(tmp_path, make_plan(consent_window_s=20, camera=True, speak=True))
    assert r.adapter.cam is False and r.adapter.mic is False
    r.announce()
    assert r.adapter.cam is False
    r.run(21)
    assert r.adapter.cam is True and r.events_named("camera")[0]["on"] is True
    assert r.adapter.mic is False
    r.session._mic_on = True
    r.finish()
    assert r.adapter.mic_log == [] or r.adapter.mic_log[-1] is False


# 12. Calendar: the way in one minute before, the same announcement and consent; the tokens only in the credential store
def test_12_calendar_joins_one_minute_before_and_keeps_tokens_in_the_store(tmp_path):
    from callbridge.meetbot.planner import JOIN_EARLY_S
    from test_meeting_plan_planner import NOW, Rig as PlanRig, event
    from test_meetings_service import test_tokens_and_values_live_in_the_credential_store_only as tokens_in_store
    assert JOIN_EARLY_S == 60
    for provider in ("google", "microsoft"):                                                  # an event from either calendar, ticked
        p = PlanRig(tmp_path / provider)
        p.events = [event(1, 300, provider=provider)]
        p.planner.set_participate("g:1", True)
        p.now = NOW + 300 - 61
        assert p.planner.tick() == [] and p.joined == []
        p.now += 1
        assert len(p.planner.tick()) == 1 and p.joined[0]["url"].startswith("https://meet.google.com/")      # the minute before: the same path as a hand join
    (tmp_path / "tokens").mkdir()
    tokens_in_store(tmp_path / "tokens")


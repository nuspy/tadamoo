"""The Galaxy Watch link (docs/voice/watch.md): the phone connects to the gateway as `device: "watch"` with no render modes and carries the watch's
microphone and speaker. The messages are those of mobile/wear_shared/.../RelayCore.kt, in its order; fake WebSocket, fake STT, TTS and brain."""
from callbridge import voice_gateway as vg
from voice.tests.test_gateway import CLOSED, FRAME, TOKEN, FakeHost, FakeWs


def watch_turn(lang="it"):
    """What the phone's relay sends for one turn of the watch: auth, the phone's choices, then start, the microphone, end."""
    return [
        {"type": "auth", "token": TOKEN, "device": "watch", "render_modes": []},
        {"type": "brain", "brain": "harness"},
        {"type": "persona", "persona": "bella"},
        {"type": "start", "mode": "hold", "lang": lang, "sample_rate": 16000},
        FRAME, FRAME, FRAME,
        {"type": "end"},
    ]


def run(host, script):
    ws = FakeWs([*script, CLOSED])
    vg.Connection(ws, host, authed=True).run()
    return ws


def test_a_watch_gets_the_voice_only_and_the_pc_is_not_asked_about_avatars():
    host = FakeHost()
    ws = run(host, watch_turn())
    ready = ws.json("ready")[0]
    assert (ready["render_mode"], ready["render_modes"], ready["avatar_name"]) == ("none", [], "")
    assert host.phone_calls == []
    assert "visemes" not in ws.kinds and "video_answer" not in ws.kinds


def test_a_turn_of_the_watch_ends_in_the_reply_and_its_voice_in_the_order_the_relay_expects():
    ws = run(FakeHost(), watch_turn())
    kinds = ws.kinds
    assert kinds.index("transcript") < kinds.index("reply") < kinds.index("audio_start") < kinds.index("<pcm>") < kinds.index("audio_end")
    assert kinds.index("audio_end") < kinds.index("done")
    assert ws.json("audio_start")[0]["sample_rate"] > 0


def test_the_phone_choices_sent_after_ready_are_confirmed_to_the_watch_relay():
    ws = run(FakeHost(), watch_turn())
    assert ws.json("brain") == [{"type": "brain", "brain": "harness"}]
    assert ws.json("persona")[0]["persona"] == "bella"


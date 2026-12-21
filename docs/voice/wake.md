# Wake phrase

Saying a phrase ("Hey Shan" by default) opens a voice session by itself, the same way its hotkey would. It is set in
Voice and avatar > Voice conversation, under the hotkeys (`serve/web/voicewake.js`), and runs in the voice service (`voice/wake_service.py`,
`voice/callbridge/wakeword/`). Everything runs on the CPU.

## Settings

voice.json `wake` (`GET`/`POST /api/voice/wake`, `serve/voice_settings.py`; the service reads it in `voice/settings_bridge.py`):

- `action`: `off`, `direct_voice`, `harness_voice`, `direct_avatar`, `harness_avatar`, the four forms of Ctrl+Shift+F1, F2, F4, F5. A hit calls
  `start_session("half", avatar, brain)`; nothing starts while a session is already open.
- `phrase`: 1 to 40 characters. Each phrase has its own folder of takes and its own network.
- `owner_only`: after a hit, the last 2.5 s must match the contact marked as the owner (`is_self` in Contacts) through
  `tadamoo/speech/voiceid.py`. Without the owner's microphone voice nothing opens and the hit says `no_owner_voice`. A training enrols the takes
  as the owner's voice when the owner's contact has none yet.
- `generic`: synthetic voices of the loaded TTS join the takes of the phrase, so other people can use it too. Off by default: the phrase is learned
  from the owner's takes only.
- `sensitivity`: 0.05 to 0.95; the network's threshold is `1 - sensitivity`.

## Listening

`voice/callbridge/wakeword/listener.py`, one 80 ms chunk at a time:

1. The level against the room's floor (the quietest recent level, down at once, up slowly). Below three times the floor nothing else runs.
2. Silero voice detection (the `vad` model; without it every loud chunk counts as voice).
3. openWakeWord's features and the network, only while there is voice and for one second after. The last 3 s of audio are kept, so the
   features start with the beginning of the phrase.
4. With `owner_only`, the voice check on the clip of the hit.
5. The last 1.2 s of the hit are transcribed (language detected, level as it is: raising it made the recognizer invent text) and the session opens
   only if the recognizer wrote the phrase's last word or its first one, as it is or misheard (`sean`, `heishan`, `hei`, Italian `scian`;
   `heard_phrase`). Measured on the 31 takes of one person, that is three cases out of four, so a hit it did not confirm is not final: the phrase
   heard again within 8 s opens the session (`CONFIRM_RETRY_S`). Otherwise the hit says `not_confirmed` with what was written. A recognizer that
   fails does not hold the phrase back.

The listener pauses while a session, a dictation, a recording or a training runs, and waits 3 s after a hit. It runs only with an action, the
features model installed and the phrase trained; `/wake/status` says which is missing (`why_not`).

## Features and network

The `wake` voice model `openwakeword-features` (Voice and avatar > Voice conversation, Apache 2.0, about 2.4 MB): `melspectrogram.onnx` and
`embedding_model.onnx` of openWakeWord v0.5.1. The mel model scales each piece of audio by its own loudest value, so training and listening cut
the audio the same way, 80 ms at a time with 30 ms before it (`Features.live`, `Stream`). The network reads the last 16 embeddings (1.28 s):
1536 -> 64 -> 64 -> 1, trained with torch and run with numpy (`head.py`).

## Training

`voice/callbridge/wakeword/train.py`, from the takes in `<user data>/voice/wakeword/<phrase slug>/`:

- positives: each take of the phrase (at least 20), trimmed and varied 40 times (speed 0.88-1.12, level, room echo, background noise from the
  person's other recordings or synthetic noise), placed to end in the last 0.4 s of a 2.08 s clip; with `generic`, 60 synthetic readings too;
- negatives: the other recordings (the room and speech, and the clips of hits marked "I did not say it"), the same with echo and noise,
  synthetic noise, the first half of each take, and, with a TTS loaded, phrases that sound close;
- positives and negatives weigh the same;
- a tenth of the takes and the last fifth of each recording of the room (at least 4 s) are kept aside, whole: the network is trained on the
  rest, measured on them, then trained again with the kept-aside stretches too. `meta.json` gives the share of unseen takes recognised
  (`recall`), and the false alarms a minute (`false_per_min`) and the share of windows over 0.5 (`false_rate`) on `held_out_s` seconds of
  room never used; without a recording long enough they are not measured (`false_per_min` null).

Each long recording of the phrase is cut into one take per repetition (`split_phrases`): the level is raised for the detection only, a run
with several repetitions is cut at its pauses, and what is left out is counted (`skipped`). The whole recording stays in `rec/` beside the
takes. No external speech dataset is used. False alarms marked in the card become negatives for the next training.

## Routes of the voice service

Through the server's proxy (`serve/voice_proxy.py`):

- `GET /wake/status`
- `POST /wake/record {"kind": "pos"|"neg"}`: one take of the phrase (409 `no_voice` when nobody spoke within 6 s), or 5 s of other sound
- `POST /wake/train`: in the background
- `POST /wake/false-alarm`: the clip of the last hit joins the negatives
- `POST /wake/clear {"kind": "pos"|"neg"|"all"}`

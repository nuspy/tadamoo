# Full duplex on the PC: echo, ducking and the end of a turn

How a voice session on the PC (speakers and microphone, or a phone line) lets the person talk over the avatar. The words said over it are
decided as in `interruptions.md`; this page is the audio around that decision.

## Echo cancellation in the process

`voice/callbridge/echo.py` runs WebRTC's audio processing module, the one browsers run, through livekit's binding (`livekit`, Apache 2.0):
AEC3, noise suppression, high-pass filter and gain control (`aec_noise_suppression`, `aec_gain_control`, both on). It is fed as a browser
feeds it:

- the device streams run in 10 ms blocks (`audio_hfp.HfpAudioIO`); the output callback gives the canceller what goes to the speakers as it
  goes, after the ducking gain; the input callback gives it the microphone as it comes, and queues the cleaned block for `read()`;
- the delay between the two is the device's own timing (output buffer to the DAC plus ADC to the callback);
- one canceller per channel, kept between sessions (`echo.shared`): the PC's microphone and speakers, a phone line, a meeting.

When the binding is missing or a call fails, the microphone goes through as it is and a session that chose full duplex for the canceller
goes on in half duplex (`aec_pc`, `duplex_with_aec`).

## Ducking, pause and release

With a recognizer that has a VAD (`stt_backend` native: it hears the microphone after the canceller), the microphone always reaches the
transcription while the avatar speaks, and `streaming._follow_voice` moves the voice by what the VAD hears:

| After | What happens | Setting |
|---|---|---|
| 0.2 s of the person's voice | the avatar ducks (gain `DUCK_G`, applied in the output callback, so at the next 10 ms block) | `duck_min_voice_s` |
| `interrupt_min_voice_s` (0 by default) | the speakers pause; what is queued waits. At 0 the voice only ducks and goes on while the words are judged | `interrupt_min_voice_s` |
| the words arrive | `interruptions.md` decides: ignored words resume the voice, a request stops it | |
| 2 s with nobody speaking and no words | the voice comes back up and goes on (a noise) | `duck_release_s` |

Pauses in the person's voice shorter than 0.3 s belong to the same run. A recognizer without a VAD keeps the energy rule
(`barge_in_energy_threshold`, `duck_echo_ratio`).

## The end of a turn

`voice/callbridge/smart_turn.py` runs Pipecat's Smart Turn v3.2 (BSD 2-clause, 23 languages, int8 CPU model) on the last 8 s of the cleaned
microphone: the probability that the person has finished. A turn waits for the rest when that probability is under `smart_turn_threshold`
(0.5) or when its words end unfinished (`util._sembra_sospeso`: "e", "perche'", a comma). Half duplex then waits `ptt_turn_pause_max_s`
instead of `brain.turn_pause_s`; full duplex sends a finished turn at once and waits for an unfinished one up to `ptt_turn_pause_max_s`.

The model ships in `voice/models/smart-turn/` (the package puts it there, hash checked); a working copy downloads it once into the voice
models folder and checks its SHA-256. Without it the words decide alone (`smart_turn_enabled`).

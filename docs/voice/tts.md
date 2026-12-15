# Voice: text to speech

The engines are Kokoro, Piper, XTTS v2, Qwen3-TTS (0.6B and 1.7B), Orpheus 3B, Dia 1.6B and ZONOS3-Mini (`zonos3.md`). Their code is in
`voice/callbridge/engines/` (`catalog.py`, `tts_router.py`, `venv_tts.py` and the `*_tts_helper.py` scripts). Nothing here downloads: a
model is installed on request from Models > Voice Service (see `models.md`) and only read afterwards.

## Where the weights are read

Every engine reads its weights from `<models folder>/tts/<model id>/`, the folder that `serve/voice_api.py` fills (marker
`.basalt-model.json`, rule in `service.md`). The engine-to-model table is `catalog.py` (`EngineSpec.model`):

| Engine | Folder under `<models folder>/tts/` | Loaded with |
|---|---|---|
| Kokoro | `kokoro/` (`.onnx` and `voices-v1.0.bin`) | the local files |
| Piper | `piper/` (one `<voice>.onnx` per voice) | `PiperVoice.load(<file>)` |
| XTTS v2 | `xtts-v2/` | `load_checkpoint(checkpoint_dir=<folder>)` |
| Qwen3-TTS | `qwen3tts-0.6b/` or `qwen3tts-1.7b/`, with `base/` and `custom-voice/` | `FasterQwen3TTS.from_pretrained(<folder>)` |
| Orpheus 3B | `orpheus-3b/`, the SNAC codec in `orpheus-3b/snac_24khz/` | `from_pretrained(<folder>, local_files_only=True)`; `SNAC.from_pretrained(<folder>)` |
| Dia 1.6B | `dia-1.6b/` | `from_pretrained(<folder>, local_files_only=True)` |
| ZONOS3-Mini | `zonos3-mini/gguf/` | its native server (`zonos3-server <folder>/gguf/backbone-ptq.gguf`) |

The size of Qwen3-TTS comes from the model chosen in Settings (`qwen3tts_size`). The Qwen3-TTS GGUF backend and its `--prefetch`
command are gone: they fetched weights the catalog does not install. The cache folder settings (`HF_HUB_CACHE`, `TTS_MODELS_DIR`) are
gone too; the helpers get `BASALT_VOICE_MODELS_DIR`, the three `*_OFFLINE` variables and `TTS_VENVS_DIR` (the folder of the Python
environments). `engines/helper_models.py` is what the helpers use to find a model, a voice sample
or the Whisper checkpoint; it imports only the standard library.

## When a model is missing

- The engine raises `ModelNotInstalled` before it starts a helper process, and each helper checks again before it imports torch,
  transformers or any other heavy library. The text is always `<Model name> is not installed: install it from Models > Voice Service.`
- The router does not fall back to another engine: asking for an engine whose model is missing, a voice that belongs to one, or no
  voice at all while that engine is chosen, raises the same error.
- `GET /status` of the service has, for `tts`, `installed: false` and the `reason`. For `vad` it also has `degraded: true` and
  `degraded_reason` (the same text plus "Speech detection uses the energy detector instead."): without Silero the energy detector runs.
- The TTS routes of `handy_compat` answer HTTP 409 with `{status: "error", code: "model_not_installed", model, message}` (`/tts/test`,
  `/models/load`); the TTS WebSocket sends `{type: "error", code: "model_not_installed", message}`. Other errors keep their old answers.
- `/tts/models` rows have `model` and `reason`, and `is_downloaded` is true only when the model is installed and the engine's Python
  environment and helper exist. Piper is a set of independent voices: it is installed (in this list, in the models catalogue and for the
  service) when at least one voice has its `.onnx` and its `.onnx.json`; the catalogue says "n of 4 voices" and keeps the download for the rest.

## Cloned voices

A sample is audio the person gave (`.wav`, `.mp3`, `.flac`, `.ogg`) and lives in `<models folder>/tts/voices/<name>.<ext>`. The routes
are unchanged: `GET /voices/cloned`, `POST /voices/clone` (`name`, `format`, `audio_b64`) and `DELETE /voices/cloned/<name>`. A name
must be one word-like token (letters, digits, `_`, space, `.`, `-`; no path, no leading dot) and the format one of the four above, or the
answer is 400; with no models folder the answer is 409. A transcript `<name>.txt` next to a sample is used by Qwen3-TTS;
without it the sample is transcribed with the local Whisper small checkpoint (`stt/whisper-small`), and Qwen3-TTS clones from the timbre
alone when that checkpoint is missing.

The engine a voice is cloned with is chosen in Settings > Voice (`clone_engine` in `voice.json`: `xtts`, `qwen3tts` or `zonos3`, XTTS v2 until
chosen; `GET` and `POST /api/voice/clone-engine`). XTTS v2 and Qwen3-TTS keep the sample in the cloning folder and speak with it, and a sample
with no engine named is spoken by the chosen one when it is one of those two; ZONOS3-Mini makes a voice of its own from the sample (the avatar
wizard asks it to, `POST /zonos3/clone`). A chosen engine that is not installed is said, never swapped for another.

## Engine settings

Each engine lists what can be set on it in `voice/callbridge/engines/speech_params.json`: an id, a kind (`float`, `int`, `bool`, `text`), a range, a
default, a scope (`read`: how the engine speaks; `clone`: how a voice sample is read) and a group. Every engine also has `split` and `split_chars`:
a long text is cut at the ends of sentences (`engines/split_text.py`), each part is spoken alone and the audio is joined with a 0.15 s pause. The
default is off.

`voice.json` keeps `speech: {engine: {setting: value}}`, only the values that differ from the defaults (`speech_params.clean_all`); a value out of range
is dropped. The server writes it (`GET` and `POST /api/voice/speech-params`, `{"engine", "values"}`, strict), the service reads it into
`Config.speech_params`. The router sends an engine only what differs from the engine's own defaults, in the request's `params` field; an
engine ignores a setting it is not sent and keeps the number it has always used (the defaults in the file are those numbers). The helpers
read them: XTTS (`temperature`, `top_k`, `top_p`, `repetition_penalty`, `length_penalty`; the sample: `max_ref_length`, `gpt_cond_len`, `sound_norm_refs`),
Qwen3-TTS (`instruct`, `temperature`, `top_k`, `top_p`, `repetition_penalty`), Orpheus, Dia, Piper (`noise_scale`, `noise_w_scale`, `volume`).
`POST /tts/test` also takes `params` with an `engine`: values a card has not saved yet, for that sentence only.

Settings > Voice has two cards: Reading voices (one tab per engine: its settings, the voices it reads with, a sentence to hear) and Cloning voices
(the engine a voice is made with and, under it, the voices already made and how a sample is read).

## Selection and placement

`voice.json` reaches the service through `voice/settings_bridge.py` (see `service.md`). The chosen TTS model sets `tts_engine` and the
engine's `device` and `memory` fields: `ram` or `cpu` runs on the CPU, otherwise on the GPU. For `cuda:N` the helpers of the `tts`
service get `CUDA_VISIBLE_DEVICES=N` and see that GPU as `cuda:0`. When the file changes and a TTS router exists, `State.refresh`
calls `engines.aggiorna_tts`: the router makes the chosen engine the active one (no model is loaded), restarts the helpers whose
placement changed, closes all of them when the GPU changed, and follows a new models folder. With no voice and no engine in a request,
the active engine speaks.

## What cannot be run here

Nothing here loads a model, uses a GPU or plays audio. The tests (`voice/tests/test_tts_*.py`) replace torch, transformers, TTS, snac,
faster_qwen3_tts and whisper with fakes and a helper process with a fake `Popen`. Not proven on real weights: the helpers
in their own environments; `SNAC.from_pretrained(<folder>)` taking a local folder;
`FasterQwen3TTS.from_pretrained` reading nothing from the network once given a local folder (it gets no
`local_files_only`, only the offline variables); Piper on `cuda:N` (it runs in the service process, which cannot hide other GPUs).

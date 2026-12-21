# Voice: ZONOS3-Mini

ZONOS3-Mini (Zyphra, Apache-2.0) speaks 43 languages, Hungarian among them, streams, and takes per-line controls of mood and way of
speaking. It runs as the model's own native ggml/CUDA server, which the engine's helper starts and talks to over HTTP on loopback.

## Runtime and weights

- **Code.** The Zyphra/ZONOS3-Mini checkout lives beside the other engines' code, in `voice-engines/zonos3-repo`, at the commit named in
  `tools/windows/build_zonos3.ps1`. That script builds `zonos3-server`, `zac-encoder-cli` and `spk-encoder-cli` for the GPU architecture
  given (default sm_120) and copies them, with the ggml DLLs, into `voice-engines/zonos3/bin`. The same folder is the helper's Python
  environment, with numpy only.
- **Weights.** The `gguf/` folder of the Hugging Face repository at a pinned commit, without the speech-editing variant, goes into
  `<models folder>/tts/zonos3-mini/` (`serve/voice_catalog.py`, downloaded from Models > Voice Service like the other models). The
  27 default voices come with it, each with its reference codes and speaker embedding. It is two models in one folder:
  - **ZONOS3-Mini (light)**, `zonos3-mini`, 1.2 GB: the backbone, the light audio decoder and the speaker encoder; it speaks and clones from the speaker embedding;
  - **ZONOS3-Mini (complete)**, `zonos3-mini-full`, 9 GB: the same plus the full audio decoder (`zac.gguf`), the reference encoder and the SSL teacher. It counts as installed only with
    all its files, and installing it over the light one downloads what is missing.
- **Two engines.** `zonos3` (light decoder, cloning from the embedding) and `zonos3full` (full decoder, cloning from the reference encoder) share the helper, the
  environment, the voices and the pace settings; each is listed on its own in Models, Cloning voices, Reading voices and Spoken language. Which one speaks is
  chosen there, as for any engine; a voice cloned by one can be read by the other.

## Memory

`zonos3_tts_helper.py` starts the server lean: one synthesis at a time (`--batch 1`), one audio decoder lane (`--zac-threads 1`), the
decoder of the engine (`zonos3`: light `zac-keep2.gguf`, 0.45 GB; `zonos3full`: full `zac.gguf`, 2.2 GB more), and no voices of its own
(`--tts-default-voices-dir ""`). Each request carries its voice inline: reference codes, or the speaker embedding as its `.npy` file.
The reference encoder and the SSL teacher (5.6 GB) therefore never load while it speaks. Measured on the RTX 5090 at 600 W: about 2.0 GB
of VRAM, real-time factor 0.04, first audio in 0.04 s.

A helper started for one request while the TTS function is not loaded (the Chat's reader, coding) has `TTS_PLACEMENT=demand` and runs
the decoder on the CPU (`--zac-cpu`): 1.3 GB of VRAM, still five times faster than speech. Loading the function (`TtsRouter._precarica`,
`VenvTtsEngine.pin`) ends that helper; the next one is the function's. The server is in a kill-on-close job of the helper
(`serve/util/winjob.py`), so it ends with it.

## Voices (`engines/zonos3_voices.py`)

- **The model's voices**: `gguf/voices/<language>/<Name>_<lang>[-style]_<F|M>_1.<audio>`, listed by name.
- **The person's voices**, in `<models folder>/tts/zonos3-voices/`:
  - *cloned*: `<name>.json`, the clip, `<name>.embedding.npy` and, in reference mode, `<name>.codes.npy`;
  - *designed*: `<name>.json` alone, holding a base voice and control doses.
- **Drafts.** A voice made but not saved yet is in `.drafts/` and is named `draft:<id>` until it is heard and saved.
- **Mode.** A voice speaks from its codes (reference mode) unless it has none, or the line uses a control that moves the speaker (who,
  texture, room), which needs embedding mode.
- **Cloning** (`voice/zonos3_routes.py`, the mode follows the engine) runs the encoders as programs that end when done:
  - `spk-encoder-cli` on the CPU for the embedding (`zonos3`);
  - for `zonos3full` also `zac-encoder-cli` with the SSL teacher, about 5.6 GB of VRAM for a few seconds.
  
  The clip is decoded, resampled to 44.1 kHz mono and cut to 60 s.

## Pace

Two settings in Settings > Voice (`voice.json` `zonos3`):

- **The model's rate** (`rate`, default 1.0: off) asks for that factor of each voice's natural speaking rate through the speaking-rate
  condition. The natural rate is measured once per voice and language on a fixed text and kept in `zonos3-voices/.rates.json`. The model
  follows it loosely, and above 1 it often cuts the end of a sentence: 4 of 12 sentences came out whole at 1.15, 12 of 12 without it.
- **The speed-up** (`speed`, default 1.15) speeds the finished audio up or down by exactly that factor, with the pitch kept: WSOLA on the
  stream, `zonos3_voices.Stretch`.

The shared `tts_speed` does not apply: it is tuned for another engine's natural pace.

## Expression

The 25 controls of the steering bundle's interface are kept in `engines/zonos3_controls.json`, with their range, safe range and server
directions. They are used in two ways:

- The voice studio's sliders (Settings > Voice, ZONOS3-Mini card) design a voice.
- The brain writes voice tags in its answer, such as `[[voce: gioia 2, ritmo 1]]` (`voice/callbridge/voice_style.py`):
  - the reply processor cuts the answer at the tags, and every sentence carries its style through the TTS client, the WebSocket and the
    worker to the helper, which sends it as `controls`;
  - a tag holds until the next one, `neutro` clears it, and every answer starts neutral;
  - other engines speak the text without the tags, and the screen never shows them.
  
  The brain is told about the tags only when ZONOS3-Mini speaks (`voice_style.instructions`): the direct brain in its system message,
  the agent once per conversation as a `[state] voice_expression:` line.

The directions were fitted on an earlier checkpoint of the model; their effect is to be heard, not assumed.

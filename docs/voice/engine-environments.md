# Engine environments

The heavy TTS engines and the avatar each run in a Python environment of their own, because their PyTorch/CUDA stacks do not fit one
another or the voice service's. TaDaMoo owns them: they live in `voice-engines` of the user data folder (`%APPDATA%\TaDaMoo\voice-engines`),
or in the folder `venvs_dir` of voice.json names. The model weights are a separate matter: they stay in the voice models folder.

| Folder | What it is |
|---|---|
| `xtts`, `dia`, `orpheus`, `voxcpm`, `moss-nano`, `moss-tts`, `zonos3` | one environment per engine (`dia` also serves Qwen3-TTS) |
| `cohere` | Cohere Transcribe 2 (the 2B and the Nano) as the desktop's speech recognition: Python 3.12, PyTorch with CUDA (macOS: without), transformers 5.27; the voice service starts its helper in it |
| `avatar` | the avatar's environment: an overlay on the voice environment's Python and packages, with the MuseTalk/DWPose extras |
| `moss-nano-repo`, `moss-tts-repo`, `zonos3-repo` | the engines' code, each at the commit that was tested |
| `wheels` | the Qwen3-TTS runtime wheel (`tools/windows/qwentts-cpp/build-wheel.ps1` builds it) |
| `ffmpeg-shared` | the shared FFmpeg libraries some engines load |

## Making them

`voice/engines/engines.json` names, for each environment, the Python version, the pinned packages (`voice/engines/requirements/`), the
repositories and the program that finishes it. The setup does it on request (`TaDaMooSetup.exe --voice yes --engines all` or
`--engines xtts,dia`); by hand:

    python -m serve.voice_engines_env status
    python -m serve.voice_engines_env plan    --engine xtts
    python -m serve.voice_engines_env install --engine xtts --engine avatar

An environment that exists is never rebuilt or deleted. Two engines need a build after the packages: `zonos3`
(`tools/windows/build_zonos3.ps1`, the native server) and `avatar` (`tools/windows/build_mmcv.ps1`, mmcv's CUDA ops from source, Visual
Studio and the CUDA toolkit required). The avatar's pins are for Python 3.10, so its overlay needs the voice environment on 3.10.

The engines' own Python is found from `venvs_dir`, else this folder (`voice/callbridge/engines/catalog.py`); the avatar's from
`avatar_python`, else `avatar` here; XTTS for the clause voice (`tadamoo/speech/clausevoice.py`) from `xtts` here and the weights in
`tts/xtts-v2` of the voice models folder.

## Cohere Transcribe 2: what is installed where

| What | Where it comes from |
|---|---|
| the environment `cohere` | the setup on request (`--engines cohere` or `all`), or `python -m serve.voice_engines_env install --engine cohere` |
| the weights of the 2B and of the Nano (desktop) | Download in the voice models list (Models > Voice services), entries `cohere-transcribe-2` and `cohere-transcribe-2-nano` |
| the Nano for the web page (ONNX, WebGPU) and for the Android app (GGUF) | the same list: `cohere-transcribe-2-nano-web` (folder `stt-web`) and `cohere-transcribe-2-nano-phone` (folder `stt-mobile`); the page and the app read them from `api/voice/stt-web` and `api/voice/stt-mobile` and recognize on their own device |

Every file is fixed to a commit and its SHA-256 is checked. `python -m serve.voice_stt_web install` fetches the two client entries without the interface.

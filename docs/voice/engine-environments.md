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

Nobody has to open a console. The environment of an engine is made:

- **by itself**, as soon as a model that runs in it has been downloaded (the Cohere weights bring `cohere`, XTTS brings `xtts`, Qwen3-TTS and Dia bring `dia`, and so on): the
  downloader tells `serve/voice_engines_jobs.py`, which makes it in the background;
- **from the page**: Settings > Voice > *Voice engines* lists the environments, each with its size and an Install button (the person confirms first), the progress of the one being made, a
  Stop, and what could not be done by itself;
- **from the setup**: the setup window asks which heavy voice models to download now (`voice/engines/setup-choices.json`) and makes their environments; `--voice-models` and `--accept-licenses`
  answer it without the window. What is not chosen there is done later from the page.

An installation that fails or is stopped removes the environment it was making: an environment that is there is whole. Only one runs at a time; the others wait. An environment that exists is never
rebuilt or deleted. The same steps run from a terminal for people who like it (`python -m serve.voice_engines_env status | plan | install --engine NAME`), never as the only way.

`voice/engines/engines.json` names, for each environment, the Python version, the pinned packages (`voice/engines/requirements/`), the repositories, the program that finishes it, the catalog engines
it serves (`serves`) and its approximate size (`size_gb`); a `platform` entry replaces keys for one system (windows, linux, macos). Two engines need a build after the packages: `zonos3`
(`tools/windows/build_zonos3.ps1`, the native server) and `avatar` (`tools/windows/build_mmcv.ps1`, mmcv's CUDA ops from source, Visual Studio and the CUDA toolkit required): the page says so and
does not pretend they are done. The avatar's pins are for Python 3.10, so its overlay needs the voice service's Python.

## Cohere Transcribe 2: what is installed where

| What | How it is installed |
|---|---|
| the weights of the 2B and of the Nano (desktop) | Download in Models > Voice services (the Speech recognition card, with the model chosen); the environment `cohere` follows by itself |
| the Nano for the web page (ONNX, run by WebGPU in the browser) | the *Files for the web page* block of Settings > Voice > Speech recognition, with its own Download button; the same on a PC with the engine, one without it and a Linux server |
| the Nano for the Android app | not on the PC: the app fetches it by itself, onto the phone, from its public source (size and SHA-256 of a pinned revision checked) |

Every file is fixed to a commit and its SHA-256 is checked.

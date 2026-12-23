# Hardware profiles: what a PC downloads

The setup, the heavy voice engines' environments and the build scripts read the same answer, `python -m serve.hw_profile`, which takes the adapters of the PC
from `serve/hardware.py` (the reading the Loader uses). Where there is no NVIDIA card nothing CUDA is downloaded.

| Profile | Card | PyTorch | onnxruntime | Basalt-Plus |
|---|---|---|---|---|
| `blackwell` | NVIDIA RTX 50 and other Blackwell | CUDA 13 build | `onnxruntime-gpu` + CUDA 12 libraries | yes |
| `nvidia` | any other NVIDIA card | CUDA 13 build | `onnxruntime-gpu` + CUDA 12 libraries | no |
| `amd` | an AMD card | CPU build | `onnxruntime-directml` | no |
| `cpu` | Intel, or no card that computes | CPU build | `onnxruntime` | no |
| `apple` | a Mac | CPU build | `onnxruntime` | no |

`python -m serve.hw_profile --json` prints the profile with what the setup installs for it; `--arch` prints the CUDA architecture of the newest NVIDIA card
(`8.9`, `12.0`) and exits 1 where there is none.

## The voice service (`voice\venv`)

`voice\requirements.txt` holds what every PC needs. The GPU part is not there: `voice\requirements-nvidia.txt` (onnxruntime-gpu and the CUDA 12 libraries, about
2.4 GB) is installed by the setup only on `blackwell` and `nvidia`, after it removes the CPU onnxruntime the other packages bring (the two are the same module).
On `amd` the setup installs `onnxruntime-directml` the same way. PyTorch comes from the CUDA index on an NVIDIA PC and from the CPU index everywhere else.

## The heavy engines (`voice-engines`)

`serve/voice_engines_env.py` makes each engine's environment from `voice/engines/requirements/`. On a PC without an NVIDIA card the requirements are written first
with PyTorch and torchaudio as `+cpu` and without the packages that only work with CUDA (`nvidia-*`, `triton*`, `flash-linear-attention`), and PyTorch comes from the
CPU index. No engine is refused for the card of the PC. The size shown (`size_gb`, `size_gb_cpu`) is the one of the PC's own download. Python versions the PC does not have
are made by `uv`, which the server's environment carries.

### The avatar, engine by engine

MuseTalk (the avatar engine, `voice/avatar/avatar_worker.py`) runs on a CPU: the worker picks the device by itself and keeps the models in float32 there (half
precision is only for the GPU). Its environment needs mmcv with its operations, built on the PC: `tools/windows/build_mmcv.ps1 -Backend cpu` builds them without CUDA
(default: `cuda` with an NVIDIA card, `cpu` otherwise). It is not real time on a CPU, and the page says so (`slow_on_cpu` in the manifest).

The engines of `voice/avatar_engines/`:

| Engine | On a CPU | Why |
|---|---|---|
| Wav2Lip v2, FeatherTalk, SadTalker | yes (slow), not run | by reading the code: no unconditional `.cuda()` in their inference path; the device is chosen by `torch.cuda.is_available()` or by a parameter (SadTalker's training class `Audio2Pose.forward` does call `.cuda()`, the inference path does not) |
| Ultralight | yes (slow) | the landmark step of its preprocessing put its network on CUDA by name; it now picks the device (`data_utils/get_landmark.py`, a patch listed in its `VENDORED.md`) |
| ER-NeRF | no | `freqencoder`, `gridencoder`, `raymarching` and `shencoder` exist only as CUDA kernels (`src/*.cu`, no CPU implementation) and its face tracking puts tensors on CUDA by name |

Dia and Qwen3-TTS (qwentts.cpp) and ZONOS3 (its ggml server) have a native part built for one backend, the one the card of the PC gets (`python -m serve.hw_profile
--backend`): `cuda` on an NVIDIA card, `vulkan` on an AMD one (the Vulkan SDK is needed to build it), `cpu` otherwise. `tools/windows/qwentts-cpp/build-wheel.ps1` and
`tools/windows/build_zonos3.ps1` take `-Backend` and default to that. The wheel of qwentts.cpp carries the backend in its name (`+cu13win`, `+vulkanwin`, `+cpuwin`);
only the CUDA one asks for the NVIDIA packages.

PyTorch has no ROCm wheels for Windows (its ROCm index holds Linux wheels only), so on an AMD PC the engines that run on PyTorch run on the CPU; the engines that
run on onnxruntime (Kokoro, Piper) use the card through DirectML (`DmlExecutionProvider`, `voice/callbridge/engines/device.py`).

## The kernels

`tools/windows/build_mmcv.ps1`, `build_decision_kernels.ps1` and `build_zonos3.ps1` build for the architecture of the NVIDIA card of the PC (`-Arch` overrides it). They
need the CUDA toolkit and Visual Studio, which the setup does not install.

## Not tested

Nothing here was run on an AMD card or on an NVIDIA card older than the RTX 50: DirectML, the CPU speed of each engine, the kernels for other architectures and the
Vulkan and CPU builds of qwentts.cpp and ZONOS3's server and the CPU build of mmcv (none compiled here), the avatar engines on a CPU were checked by tests of the code that chooses them, not on that hardware. The step that
corrects an existing install (an update on a PC without an NVIDIA card takes out `onnxruntime-gpu` and the CUDA libraries, and puts back `onnxruntime`) is
written in the setup and compiles, but was not run.

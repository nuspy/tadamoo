# ZONOS3-Mini native programs for Windows x64 (compiled parts)

The compiled part of the ZONOS3-Mini voice engine, so that a PC without Visual Studio, CMake, Ninja and Rust can use it: `zonos3-server.exe`, its two reference encoders and the ggml libraries, one archive per backend. TaDaMoo's setup and its voice engine installer download the one that suits the PC (`voice/engines/native.json` has the address and the SHA-256 of each) and unpack it in `voice-engines\zonos3\bin`.

| Archive | For | Size |
|---|---|---|
| `zonos3-bin-cpu-win-x64.zip` | any PC (CPU) | 11 MB |
| `zonos3-bin-vulkan-win-x64.zip` | a PC with a Vulkan GPU (AMD, Intel, NVIDIA) | 24 MB |
| `zonos3-bin-cuda-win-x64.zip` | a PC with an NVIDIA card (CUDA 13: architectures 7.5, 8.0, 8.6, 8.9 and 12.0), with the CUDA 13 runtime libraries it needs (`cudart`, `cublas`, `cublasLt`) | 577 MB |

- **Built from:** Zyphra/ZONOS3-Mini at commit `77a3bafdeb2eb2b99d1c15d2bf3339b6062bfc74` (Apache-2.0; its `LICENSE` and `NOTICE` are in each archive) with `tools/windows/build_zonos3.ps1`, Visual Studio 2026 build tools (MSVC 14.44), CMake and Ninja; the CUDA archive with the CUDA Toolkit 13.1, whose redistributable runtime libraries it carries under NVIDIA's CUDA EULA.
- **Tested:** the CPU build of the same sources spoke an Italian sentence on a PC without an NVIDIA card (run by the session that tested the setup); the CPU and the Vulkan programs start and load their libraries; the CUDA libraries load from a clean unpacking. A synthesis with the Vulkan and CUDA builds was not run, and nothing was run on an AMD or Intel GPU.
- **Not for:** Linux and macOS (the engine is built there by `deploy/linux/install.sh` where the tools are).

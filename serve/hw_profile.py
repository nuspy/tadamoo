"""Which build of the GPU libraries a PC gets.

The setup, the engines' environments and the Loader read the same answer, taken from the adapters of this PC (serve/hardware.py):

  blackwell   an NVIDIA RTX 50 (or another Blackwell): the Basalt-Plus engine, PyTorch and onnxruntime with CUDA
  nvidia      any other NVIDIA card: PyTorch and onnxruntime with CUDA, no Basalt-Plus
  amd         an AMD card: PyTorch on the CPU and onnxruntime-directml
  apple       a Mac
  cpu         no card that computes (or an Intel one): PyTorch and onnxruntime on the CPU, no CUDA libraries at all

    python -m serve.hw_profile            the profile, one word
    python -m serve.hw_profile --json     the profile with what the setup installs for it
    python -m serve.hw_profile --backend  the backend of the native (ggml) libraries: cuda, vulkan or cpu
    python -m serve.hw_profile --arch     the CUDA architecture to build kernels for (8.9, 12.0, ...), for the build scripts; exits 1 without an NVIDIA card
"""
from __future__ import annotations

import json
import sys
from typing import Any

PROFILES = ("blackwell", "nvidia", "amd", "apple", "cpu")

TORCH_CUDA_INDEX = "https://download.pytorch.org/whl/cu130"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"

# What each profile installs on top of the common requirements of the voice service (voice/requirements.txt).
ONNX = {"blackwell": "onnxruntime-gpu", "nvidia": "onnxruntime-gpu", "amd": "onnxruntime-directml", "apple": "onnxruntime", "cpu": "onnxruntime"}


def profile_of(machine: dict) -> str:
    """The profile of a PC from `hardware.machine()`: the strongest family it has."""
    families = set(machine.get("families") or [])
    if "nvidia_blackwell" in families:
        return "blackwell"
    if families & {"nvidia_ada", "nvidia_ampere", "nvidia_turing", "nvidia_other"}:
        return "nvidia"
    if "amd" in families:
        return "amd"
    if "apple" in families:
        return "apple"
    return "cpu"


def cuda(profile: str) -> bool:
    """Whether the profile has CUDA libraries to download."""
    return profile in ("blackwell", "nvidia")


# The native libraries (qwentts.cpp, ZONOS3's ggml server) are built for one backend: CUDA on an NVIDIA card, Vulkan on an AMD one, else the CPU.
BACKEND = {"blackwell": "cuda", "nvidia": "cuda", "amd": "vulkan", "apple": "cpu", "cpu": "cpu"}


def native_backend(profile: str) -> str:
    return BACKEND[profile]


def torch_index(profile: str) -> str:
    """The PyTorch index to install from: CUDA 13 where there is an NVIDIA card, the CPU build everywhere else."""
    return TORCH_CUDA_INDEX if cuda(profile) else TORCH_CPU_INDEX


def cuda_arch(machine: dict) -> str | None:
    """The CUDA architecture of the newest NVIDIA card of this PC ("8.9", "12.0"), the one a kernel is built for; None without one."""
    best: tuple[int, int] | None = None
    for g in machine.get("gpus") or []:
        try:
            major, minor = (int(x) for x in str(g.get("sm") or "").split("."))
        except ValueError:
            continue
        if best is None or (major, minor) > best:
            best = (major, minor)
    return f"{best[0]}.{best[1]}" if best else None


def detect() -> str:
    return profile_of(machine())


def machine() -> dict:
    from serve import hardware
    return hardware.machine()


def describe(profile: str, arch: str | None = None) -> dict[str, Any]:
    return {"profile": profile, "cuda": cuda(profile), "torch_index": torch_index(profile), "onnxruntime": ONNX[profile], "native_backend": native_backend(profile), "cuda_arch": arch}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    seen = machine()
    if "--arch" in args:
        arch = cuda_arch(seen)
        if arch is None:
            print("no NVIDIA card found on this PC", file=sys.stderr)
            return 1
        print(arch)
        return 0
    profile = profile_of(seen)
    if "--backend" in args:
        print(native_backend(profile))
        return 0
    print(json.dumps(describe(profile, cuda_arch(seen))) if "--json" in args else profile)
    return 0


if __name__ == "__main__":
    sys.exit(main())

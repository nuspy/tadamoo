"""The files a browser and a phone need to recognize speech by themselves, with Cohere Transcribe 2 Nano. For a browser: the ONNX build of the model (q4f16)
and the onnxruntime-web files that run it, under `<voice models>/stt-web/`, read from `GET /api/voice/stt-web/<file>`; the recognition runs in the browser, on
its WebGPU. For the Android app: the GGUF of the model (Q4_K_M) under `<voice models>/stt-mobile/`, read once from `GET /api/voice/stt-mobile/<file>` and
kept on the phone; the recognition runs there, on its CPU. Nothing of what is said reaches this server. `python -m serve.voice_stt_web install` fetches the
files: each from a pinned revision, its SHA-256 checked before it is kept."""
from __future__ import annotations

import hashlib
import io
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

MODEL = "cohere-transcribe-2-nano-onnx"
REPO = "onnx-community/cohere-transcribe-2.0-nano-ONNX"
REVISION = "772ddbc4c50b683b944afd58dc48e1bbc9040797"
#: file -> (SHA-256, size)
MODEL_FILES = {
    "config.json": ("4d9f603b73edac55973388bf1bbca680b5d1b9f10a600c894cfb928afef840d6", 2312),
    "generation_config.json": ("66f1c7bee7c16a0ec29b660a9c178693aa3aebc527b5b49491eae5485f947bf4", 250),
    "preprocessor_config.json": ("e4ba22a863a955dedbb99f1aa6ef3e662b38ba9392c331f3827eb9921ab0a2f1", 393),
    "processor_config.json": ("c6b8badb39b4621af0348edf9c2fca088ff178d8b6e664933c5023ced493b773", 1187),
    "special_tokens_map.json": ("d385b32b139031cd70ae6d5010b6ad47803e4e5e672418a8e2a10353eddb09bf", 4086),
    "tokenizer.json": ("e1d0e811976d86979b8d4320d26b52c626b45588b1d9bb39846613bdb054fee5", 1816684),
    "tokenizer_config.json": ("9acb489676f6933e83f121cb0974d1f055b283dca5b7bf7c99cc647c7942abc3", 4238),
    "chat_template.jinja": ("54a355aeca36937a3152140f93316847497717c68bdcbd534ec0db154812746c", 1921),
    "alignment_tokenizer/tokenizer.json": ("408e25243b93fe1e1bf62eb77bc2dece0e969f2a9175d95b0b0ba98aaea40801", 1640211),
    "alignment_tokenizer/tokenizer_config.json": ("0c661b8af99274bf302673793b8e85ae90050d330a8be42cf121f61c64c75f68", 269),
    "onnx/encoder_model_q4f16.onnx": ("2ba39f89770b172014a910b8e4f13fc628ed9f054121652abb12ef208b48c798", 1393159),
    "onnx/encoder_model_q4f16.onnx_data": ("1b842e5a9edefae5767f213df14843905eb82339597979017364449dfe1120a9", 290239210),
    "onnx/decoder_model_merged_q4f16.onnx": ("c11232d0faf9643a03a08d9626ca32458f9ffea1553b5df05d946b89d356e4ad", 306852),
    "onnx/decoder_model_merged_q4f16.onnx_data": ("474b1beb46251fb40f73445571130406609401a7573e04d6bbffb96778e30040", 80740352),
}
ORT_PACKAGE = "onnxruntime-web"
ORT_VERSION = "1.31.1"
#: file in the package's dist/ -> (SHA-256, size)
ORT_FILES = {
    "ort-wasm-simd-threaded.asyncify.mjs": ("59cf781530e1a16df2a291d78798e3ec1152467edaec402d6f9599d85047c302", 53457),
    "ort-wasm-simd-threaded.asyncify.wasm": ("ca319e9539cd0f1e291cf56074760121eaf39650f5dbf84b6e52c07f4b2944ec", 28747738),
}
RUNTIME = "runtime"
MOBILE_REPO = "handy-computer/cohere-transcribe-2.0-nano-gguf"
MOBILE_REVISION = "e964315c3683c5c767418452ccce0819f455ac11"
MOBILE_FILE = "cohere-transcribe-2.0-nano-Q4_K_M.gguf"
MOBILE_SHA256 = "96685bb54510d43e6cd7c729d02931a232466721cc4de3cec5d5d4f3438bcf81"
MOBILE_SIZE = 334728224
CTYPES = {".gguf": "application/octet-stream", ".json": "application/json", ".jinja": "text/plain; charset=utf-8", ".onnx": "application/octet-stream", ".onnx_data": "application/octet-stream",
          ".mjs": "text/javascript", ".wasm": "application/wasm"}


def root() -> Path:
    from serve import voice_settings
    return Path(voice_settings.models_dir()) / "stt-web"


def mobile_root() -> Path:
    from serve import voice_settings
    return Path(voice_settings.models_dir()) / "stt-mobile"


def mobile_installed() -> bool:
    p = mobile_root() / MOBILE_FILE
    return p.is_file() and p.stat().st_size == MOBILE_SIZE


def mobile_info() -> dict:
    return {"installed": mobile_installed(), "file": MOBILE_FILE, "size": MOBILE_SIZE, "sha256": MOBILE_SHA256}


def mobile_resolve(name: str) -> tuple[Path, str] | None:
    return (mobile_root() / MOBILE_FILE, CTYPES[".gguf"]) if name == MOBILE_FILE and mobile_installed() else None


def wanted() -> list[str]:
    return [f"{MODEL}/{f}" for f in MODEL_FILES] + [f"{RUNTIME}/{f}" for f in ORT_FILES]


def installed() -> bool:
    base = root()
    sizes = {f"{MODEL}/{f}": s for f, (_h, s) in MODEL_FILES.items()} | {f"{RUNTIME}/{f}": s for f, (_h, s) in ORT_FILES.items()}
    for rel in wanted():
        p = base / rel
        if not p.is_file() or (rel in sizes and p.stat().st_size != sizes[rel]):
            return False
    return True


def info() -> dict:
    return {"installed": installed(), "model": MODEL, "runtime": RUNTIME, "dtype": "q4f16", "base": "api/voice/stt-web/"}


def resolve(rel: str) -> tuple[Path, str] | None:
    """The file `rel` of the folder and its content type, or None when it is not one of the files this module serves."""
    if rel not in wanted():
        return None
    p = root() / rel
    if not p.is_file():
        return None
    return p, CTYPES.get(p.suffix, "application/octet-stream")


def _fetch(url: str, out: Path, sha: str) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as r, open(part, "wb") as f:
        while True:
            block = r.read(1 << 22)
            if not block:
                break
            h.update(block)
            f.write(block)
    if h.hexdigest() != sha:
        part.unlink()
        raise RuntimeError(f"{url}: the file is not the pinned one (SHA-256 {h.hexdigest()})")
    os.replace(part, out)


def install(log=print) -> None:
    base = root()
    for f, (sha, size) in MODEL_FILES.items():
        dest = base / MODEL / f
        if dest.is_file() and dest.stat().st_size == size:
            continue
        log(f"{MODEL}/{f}")
        _fetch(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{f}", dest, sha)
    if not mobile_installed():
        log(f"{MOBILE_FILE}")
        _fetch(f"https://huggingface.co/{MOBILE_REPO}/resolve/{MOBILE_REVISION}/{MOBILE_FILE}", mobile_root() / MOBILE_FILE, MOBILE_SHA256)
    missing = [f for f in ORT_FILES if not (base / RUNTIME / f).is_file()]
    if missing:
        log(f"{ORT_PACKAGE} {ORT_VERSION}")
        meta = urllib.request.urlopen(f"https://registry.npmjs.org/{ORT_PACKAGE}/{ORT_VERSION}", timeout=60).read()
        import json
        tarball = json.loads(meta)["dist"]["tarball"]
        with tarfile.open(fileobj=io.BytesIO(urllib.request.urlopen(tarball, timeout=300).read()), mode="r:gz") as t:
            for f in missing:
                data = t.extractfile(f"package/dist/{f}").read()
                if hashlib.sha256(data).hexdigest() != ORT_FILES[f][0]:
                    raise RuntimeError(f"{ORT_PACKAGE}/{f}: the file is not the pinned one")
                (base / RUNTIME).mkdir(parents=True, exist_ok=True)
                (base / RUNTIME / f).write_bytes(data)


if __name__ == "__main__":
    if sys.argv[1:] == ["install"]:
        install()
        print("installed" if installed() and mobile_installed() else "incomplete")
    else:
        print("usage: python -m serve.voice_stt_web install")
        sys.exit(2)

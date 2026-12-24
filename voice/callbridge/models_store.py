"""Where the voice models are read from, and the rule that nothing is ever fetched.

Models live in `<models folder>/<service>/<model id>/`. A finished download (TaDaMoo's Settings > Voice) leaves `.basalt-model.json`
there, listing the files and their sizes; a model put there by hand is recognised by its probe files. The folder comes from
`BASALT_VOICE_MODELS_DIR`, set by the service for itself and for every helper process it starts. A loader that finds its model missing
raises `ModelNotInstalled`; none of them downloads anything.

The ids and probe files below mirror serve/voice_catalog.py (the service runs in its own interpreter and cannot import it); a test
in serve/tests keeps the two equal."""
from __future__ import annotations

import json
import os
import re

ROOT_ENV = "BASALT_VOICE_MODELS_DIR"
# what a helper or engine process is given of the service's environment (child_env)
CHILD_ENV_NAMES = frozenset((
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "TEMP", "TMP", "TMPDIR", "HOME", "HOMEDRIVE", "HOMEPATH",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "ALLUSERSPROFILE", "PUBLIC", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER", "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "USERNAME", "USER", "LOGNAME", "COMPUTERNAME", "SHELL", "TERM", "LANG",
    "LANGUAGE", "TZ", "DISPLAY", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "VIRTUAL_ENV", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
    "TADAMOO_MNNCONVERT",
))
CHILD_ENV_PREFIXES = (
    "LC_", "XDG_", "CUDA", "CUDNN", "NVIDIA_", "NV_", "CUBLAS", "TORCH", "PYTORCH_", "PYTHON", "CONDA", "HF_", "HUGGINGFACE_HUB_CACHE",
    "TRANSFORMERS_", "TOKENIZERS_", "OMP_", "MKL_", "KMP_", "OPENBLAS_", "ONNX", "ORT_", "MIMALLOC_", "ESPEAK", "PHONEMIZER_",
    "BASALT_VOICE_", "TTS_", "KOKORO_", "XTTS_", "QWEN3TTS_", "AVATAR_", "MUSETALK_", "DICT_STT_", "CALLBRIDGE_", "CB_",
    "FAKE_",                                                       # the stand-in engines of the tests
)
_SECRET_NAME = re.compile(r"TOKEN(?!IZER)|SECRET|PASSW|CREDENTIAL|(?:^|_)(?:API)?KEY(?:$|_)|APIKEY|_AUTH(?:$|_)")
MARKER = ".basalt-model.json"
VOICES = "voices"
OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}

SERVICES = ("stt", "tts", "avatar", "diarization", "vad", "wake")
DEFAULTS = {"stt": "cohere-transcribe-2", "tts": "kokoro", "avatar": "musetalk-v15", "diarization": "sherpa-diarization",
            "vad": "silero-vad-v4", "wake": "openwakeword-features"}
CPU_SERVICES = ("diarization", "vad", "wake")

_SEG = "sherpa-onnx-pyannote-segmentation-3-0/model.onnx"
_CAMPP = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
# id -> (service, engine, name, probe files)
MODELS = {
    "cohere-transcribe-2": ("stt", "cohere", "Cohere Transcribe 2 (2B)", ()),
    "cohere-transcribe-2-nano": ("stt", "cohere", "Cohere Transcribe 2 Nano", ()),
    "cohere-transcribe-2-nano-web": ("stt", "cohere", "Cohere Transcribe 2 Nano (for the web page)", ('cohere-transcribe-2-nano-onnx/config.json',
        'cohere-transcribe-2-nano-onnx/generation_config.json',
        'cohere-transcribe-2-nano-onnx/preprocessor_config.json',
        'cohere-transcribe-2-nano-onnx/processor_config.json',
        'cohere-transcribe-2-nano-onnx/special_tokens_map.json',
        'cohere-transcribe-2-nano-onnx/tokenizer.json',
        'cohere-transcribe-2-nano-onnx/tokenizer_config.json',
        'cohere-transcribe-2-nano-onnx/chat_template.jinja',
        'cohere-transcribe-2-nano-onnx/alignment_tokenizer/tokenizer.json',
        'cohere-transcribe-2-nano-onnx/alignment_tokenizer/tokenizer_config.json',
        'cohere-transcribe-2-nano-onnx/onnx/encoder_model_q4f16.onnx',
        'cohere-transcribe-2-nano-onnx/onnx/encoder_model_q4f16.onnx_data',
        'cohere-transcribe-2-nano-onnx/onnx/decoder_model_merged_q4f16.onnx',
        'cohere-transcribe-2-nano-onnx/onnx/decoder_model_merged_q4f16.onnx_data',
        'runtime/ort-wasm-simd-threaded.asyncify.mjs',
        'runtime/ort-wasm-simd-threaded.asyncify.wasm',)),
    "whisper-tiny": ("stt", "whisper", "Whisper tiny", ("tiny.pt",)),
    "whisper-base": ("stt", "whisper", "Whisper base", ("base.pt",)),
    "whisper-small": ("stt", "whisper", "Whisper small", ("small.pt",)),
    "whisper-medium": ("stt", "whisper", "Whisper medium", ("medium.pt",)),
    "whisper-large-v3": ("stt", "whisper", "Whisper large-v3", ("large-v3.pt",)),
    "kokoro": ("tts", "kokoro", "Kokoro", ("kokoro-v1.0.fp16.onnx", "voices-v1.0.bin")),
    "piper": ("tts", "piper", "Piper", ("it_IT-riccardo-x_low.onnx", "it_IT-serena-medium.onnx", "en_US-ljspeech-medium.onnx", "en_GB-cori-medium.onnx")),
    "xtts-v2": ("tts", "xtts", "XTTS v2", ()),
    "qwen3tts-0.6b": ("tts", "qwen3tts", "Qwen3-TTS 0.6B", ()),
    "qwen3tts-1.7b": ("tts", "qwen3tts", "Qwen3-TTS 1.7B", ()),
    "orpheus-3b": ("tts", "orpheus", "Orpheus 3B", ()),
    "dia-1.6b": ("tts", "dia", "Dia 1.6B", ()),
    "zonos3-mini": ("tts", "zonos3", "ZONOS3-Mini (light)", ("gguf/backbone-ptq.gguf", "gguf/zac-keep2.gguf", "gguf/steer.gguf", "gguf/spk-encoder.gguf")),
    "zonos3-mini-full": ("tts", "zonos3full", "ZONOS3-Mini (complete)", ("gguf/backbone-ptq.gguf", "gguf/zac-keep2.gguf", "gguf/steer.gguf", "gguf/spk-encoder.gguf",
                                                                       "gguf/zac.gguf", "gguf/zac-encoder.gguf", "gguf/ssl-teacher.gguf")),
    "musetalk-v15": ("avatar", "musetalk", "MuseTalk v1.5 weights", ()),
    "wav2lip-int8": ("avatar", "wav2lip", "Wav2Lip INT8 (for the phones)", ("wav2lip_int8.onnx",)),
    "ultralight-wenet-encoder": ("avatar", "ultralight", "Ultralight wenet audio encoder", ("encoder.onnx",)),
    "engine-landmarks": ("avatar", "ultralight", "Face detector and landmark weights", ("scrfd_2.5g_kps.onnx", "checkpoint_epoch_335.pth.tar")),
    "feathertalk-weights": ("avatar", "feathertalk", "FeatherHuBERT weights", ("feather_hubert.pth",)),
    "wav2lipv2-weights": ("avatar", "wav2lipv2", "Wav2Lip v2 288 px weights", ("wav2lipv2.pth",)),
    "wav2lipv2-yolo-face": ("avatar", "wav2lipv2", "YOLOv8n-face weights", ("yolov8n-face.pt",)),
    "wav2lipv2-landmarks": ("avatar", "wav2lipv2", "WFLW HRNet18 landmark weights", ("config.yaml", "model.pth")),
    "sadtalker-weights": ("avatar", "sadtalker", "SadTalker 256 px weights", ("SadTalker_V0.0.2_256.safetensors", "mapping_00229-model.pth.tar")),
    "sadtalker-gfpgan": ("avatar", "sadtalker", "SadTalker face detector and aligner weights", ("alignment_WFLW_4HG.pth", "detection_Resnet50_Final.pth")),
    "ernerf-audio-encoder": ("avatar", "ernerf", "ER-NeRF audio encoder weights", ("audio_visual_encoder.pth",)),
    "ernerf-bfm": ("avatar", "ernerf", "ER-NeRF 3DMM files (AD-NeRF)", ("exp_info.npy", "keys_info.npy", "sub_mesh.obj", "topology_info.npy")),
    "ernerf-face-parsing": ("avatar", "ernerf", "ER-NeRF face parsing weights", ("79999_iter.pth",)),
    "ernerf-resnet18": ("avatar", "ernerf", "ResNet-18 weights for the face-parsing net", ("resnet18-5c106cde.pth",)),
    "sherpa-diarization": ("diarization", "sherpa-onnx", "sherpa-onnx diarization", (_SEG, _CAMPP)),
    "silero-vad-v4": ("vad", "silero", "Silero VAD v4", ("silero_vad_v4.onnx",)),
    "openwakeword-features": ("wake", "openwakeword", "openWakeWord audio features", ("melspectrogram.onnx", "embedding_model.onnx")),
}

# Where an engine pack goes when it is not `<service>/<id>` (serve/voice_catalog.py `folder`).
FOLDERS = {
    "cohere-transcribe-2-nano-web": "stt-web",
    "zonos3-mini-full": "tts/zonos3-mini",

    "ultralight-wenet-encoder": "avatar-engines/ultralight/weights",
    "engine-landmarks": "avatar-engines/landmarks",
    "feathertalk-weights": "avatar-engines/feathertalk/weights",
    "wav2lipv2-weights": "avatar-engines/wav2lipv2/checkpoints",
    "wav2lipv2-yolo-face": "avatar-engines/wav2lipv2/models/yolov8n-face",
    "wav2lipv2-landmarks": "avatar-engines/wav2lipv2/models/wflw/hrnet18_256x256_p1",
    "sadtalker-weights": "avatar-engines/sadtalker/checkpoints",
    "sadtalker-gfpgan": "avatar-engines/sadtalker/code/gfpgan/weights",
    "ernerf-audio-encoder": "avatar-engines/ernerf/code/checkpoints",
    "ernerf-bfm": "avatar-engines/ernerf/code/NeRF/data_utils/face_tracking/3DMM",
    "ernerf-face-parsing": "avatar-engines/ernerf/code/NeRF/data_utils/face_parsing",
    "ernerf-resnet18": "avatar-engines/ernerf/torch-home/hub/checkpoints",
}


# Versions that go into the folder of a smaller one: a finished download of the smaller one does not make them installed, every probe file must be there.
SHARED_FOLDER = ("zonos3-mini-full",)


class ModelNotInstalled(RuntimeError):
    """A model the service was asked to load is not in the models folder."""

    def __init__(self, model: str, service: str = "", detail: str = ""):
        self.model, self.service = model, service
        name = MODELS[model][2] if model in MODELS else model
        text = f"{name} is not installed: install it from Models > Voice Service."
        super().__init__(text + (f" ({detail})" if detail else ""))


def root() -> str:
    """The models folder of this process, or "" when none was given."""
    return os.environ.get(ROOT_ENV, "").strip()


def folder(service: str, model_id: str, base: str | None = None) -> str:
    """`<models folder>/<service>/<model id>`, or "" when there is no models folder."""
    base = root() if base is None else base
    if not base:
        return ""
    return os.path.join(base, *FOLDERS[model_id].split("/")) if model_id in FOLDERS else os.path.join(base, service, model_id)


def _probes(model_id: str) -> tuple:
    return MODELS[model_id][3] if model_id in MODELS else ()


def piper_installed_voices(where: str, probes) -> list[str]:
    """The Piper voices of `probes` (the .onnx names) that are usable in `where`: the .onnx and its .onnx.json, which Piper cannot load without."""
    return [p[:-len(".onnx")] for p in probes
            if p.endswith(".onnx") and os.path.isfile(os.path.join(where, p)) and os.path.isfile(os.path.join(where, p + ".json"))]


def stt_model_id(cfg) -> str:
    """The catalog id of the speech-to-text weights the config asks for: Cohere Transcribe 2 (the 2B or the Nano) or the Whisper size."""
    if (getattr(cfg, "stt_engine", "whisper") or "whisper") == "cohere":
        return "cohere-transcribe-2" + ("" if (getattr(cfg, "stt_cohere_model", "") or "2b") == "2b" else "-nano")
    return "whisper-" + str(getattr(cfg, "stt_model", "") or "")


def is_installed(model_id: str, base: str | None = None) -> bool:
    """True when the folder holds what a finished download recorded (each file there, of the recorded size), else every probe file.

    Piper is a set of independent voices: it counts as installed when at least one voice is complete, which is also when it can speak."""
    if model_id not in MODELS:
        return False
    where = folder(MODELS[model_id][0], model_id, base)
    if not where:
        return False
    if model_id == "piper":
        return bool(piper_installed_voices(where, _probes(model_id)))
    try:
        with open(os.path.join(where, MARKER), encoding="utf-8") as fh:
            files = json.load(fh).get("files")
    except (OSError, ValueError, AttributeError):
        files = None
    if isinstance(files, list) and files:
        try:
            whole = all(isinstance(f, dict) and os.path.getsize(os.path.join(where, *str(f["name"]).split("/"))) == f["size"] for f in files)
        except (OSError, KeyError, TypeError):
            return False
        return whole and (model_id not in SHARED_FOLDER or all(os.path.isfile(os.path.join(where, *p.split("/"))) for p in _probes(model_id)))
    probes = _probes(model_id)
    if probes:
        return all(os.path.isfile(os.path.join(where, *p.split("/"))) for p in probes)
    return False


def reason(model_id: str, base: str | None = None) -> str:
    """Why a model counts as missing, in plain words; "" when it is installed."""
    if model_id not in MODELS:
        return "no model is chosen" if not model_id else "this model is not in the catalog"
    if is_installed(model_id, base):
        return ""
    return str(ModelNotInstalled(model_id, MODELS[model_id][0]))


def require(model_id: str, base: str | None = None) -> str:
    """The model's folder, or `ModelNotInstalled`."""
    if not is_installed(model_id, base):
        raise ModelNotInstalled(model_id, MODELS.get(model_id, ("",))[0])
    return folder(MODELS[model_id][0], model_id, base)


def whisper_checkpoint(size: str, base: str | None = None) -> str:
    """The checkpoint file of a Whisper size from the models folder, or `ModelNotInstalled`."""
    return os.path.join(require("whisper-" + size, base), size + ".pt")


def voices_dir(base: str | None = None) -> str:
    """The folder of cloned-voice samples, `<models folder>/tts/voices`; "" when there is no models folder."""
    base = root() if base is None else base
    return os.path.join(base, "tts", VOICES) if base else ""


def piper_voices(base: str | None = None) -> str:
    """The folder of Piper voices; it need not exist, a voice that is missing is reported by the loader."""
    return folder("tts", "piper", base)


def silero_path(base: str | None = None) -> str:
    """The Silero VAD file when it is installed, else ""."""
    where = folder("vad", "silero-vad-v4", base)
    path = os.path.join(where, "silero_vad_v4.onnx") if where else ""
    return path if path and os.path.isfile(path) else ""


def wake_features_dir(base: str | None = None) -> str:
    """The folder of openWakeWord's two feature models when both are there, else ""."""
    where = folder("wake", "openwakeword-features", base)
    files = MODELS["openwakeword-features"][3]
    return where if where and all(os.path.isfile(os.path.join(where, f)) for f in files) else ""


# Environment of the helper processes of each service ({service: {name: value}}), set once by the service.
_service_env: dict[str, dict[str, str]] = {}


def set_service_env(service: str, env: dict[str, str]) -> None:
    _service_env[service] = dict(env)


def child_env(base: dict | None = None) -> dict:
    """The variables of `base` (default: this process) that a helper or engine process may see: the system's, the toolkits' and the
    voice engines' own settings, never a token, a key, a secret or a password."""
    out = {}
    for name, value in (os.environ if base is None else base).items():
        up = name.upper()
        if _SECRET_NAME.search(up):
            continue
        if up in CHILD_ENV_NAMES or up.startswith(CHILD_ENV_PREFIXES):
            out[name] = value
    return out


def helper_env(service: str = "", base: dict | None = None) -> dict:
    """The environment for a helper process: `child_env`, offline, the models folder, and the GPU the person chose for that service."""
    env = child_env(base)
    env.update(_service_env.get(service, {}))
    if root():
        env[ROOT_ENV] = root()
    env.update(OFFLINE_ENV)
    return env


def apply_offline() -> None:
    """Make this process offline too (the service calls it at start)."""
    os.environ.update(OFFLINE_ENV)

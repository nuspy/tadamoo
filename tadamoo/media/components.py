"""What each media skill needs on this PC and how to get it: every component is checked first and only the missing ones have steps to run.

The models and their programs belong to LTX Studio, so its own downloader and installers do the work (resume, integrity checks, the environments it keeps).
`check` reads the disk and changes nothing; `steps` lists the commands for what is missing; `install` runs them, one after the other, and checks again.

    python -m tadamoo.media.components check SKILL [--ltx-dir DIR] [--media-file FILE]
    python -m tadamoo.media.components install SKILL [--ltx-dir DIR] [--media-file FILE]
"""
from __future__ import annotations

import glob
import importlib.util
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from tadamoo.media import attention_env, client
from tadamoo.media.settings import DEFAULTS, MediaSettings, attention_env_of, ltx_dir_of, wheels_of
from tadamoo.videoedit.qa import MODELS

LANDMARKERS = MODELS
MEDIAPIPE_URL = "https://storage.googleapis.com/mediapipe-models/"

# id -> label (en, it), the kind of check, and what to run when it is missing. A step is a command (a list) or {"download": url, "to": path}; "{py}" is the Python
# that runs LTX Studio's scripts and "{ltx}" its folder. `ready` components are asked of the worker, which reads LTX Studio's own registry of weights and environments.
COMPONENTS: Dict[str, Dict[str, Any]] = {
    "ltx-studio": {"label": ("LTX Studio, the program that runs the models", "LTX Studio, il programma che esegue i modelli"), "check": "folder",
                   "how": ("LTX Studio is a separate program: install it, then give its folder in the media settings (ltx_dir) or in TADAMOO_LTX_STUDIO.",
                           "LTX Studio e' un programma a parte: installalo, poi indica la sua cartella nelle impostazioni media (ltx_dir) o in TADAMOO_LTX_STUDIO.")},
    "ffmpeg": {"label": ("ffmpeg, the video tool", "ffmpeg, lo strumento per i video"), "check": "program", "program": "ffmpeg",
               "steps": [["winget", "install", "--id", "Gyan.FFmpeg", "-e", "--accept-source-agreements", "--accept-package-agreements"]]},
    "image-model": {"label": ("Qwen-Image 2.1 (pictures and edits, NVFP4)", "Qwen-Image 2.1 (immagini e modifiche, NVFP4)"), "check": "ready", "kind": "image",
                    "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "qwen21-dit-nvfp4"]]},
    "video-model": {"label": ("LTX 2.5 distilled (clips from words or a picture, NVFP4)", "LTX 2.5 distilled (clip da parole o da un'immagine, NVFP4)"), "check": "ready", "kind": "video",
                    "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "ltx25-transformer-nvfp4"]]},
    "talking-head-model": {"label": ("LongCat-Video-Avatar 1.5 (a person who speaks a recording)", "LongCat-Video-Avatar 1.5 (una persona che pronuncia una registrazione)"),
                           "check": "ready", "kind": "avatar", "steps": [["{py}", "{ltx}/scripts/install_longcat_avatar.py"]],
                           "how": ("After the environment, the weights come from LTX Studio's Weights tab (LongCat Avatar, int8).", "Dopo l'ambiente, i pesi si scaricano dal tab Pesi di LTX Studio (LongCat Avatar, int8).")},
    "frame-maker": {"label": ("RIFE (frames made between the real ones, MIT)", "RIFE (fotogrammi intermedi, MIT)"), "check": "ready", "kind": "interpolate",
                    "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "rife-flownet-v4"]]},
    "video-enlarger": {"label": ("FlashVSR+ (larger video with more detail, Apache-2.0)", "FlashVSR+ (video piu' grande e dettagliato, Apache-2.0)"), "check": "ready", "kind": "upscale",
                       "steps": [["{py}", "{ltx}/scripts/install_flashvsrplus.py"], ["{py}", "{ltx}/scripts/download_weights.py", "--ids", "flashvsr-plus-turbo"]]},
    "modify-model": {"label": ("LTX 2.3 with SAM2 (changes the content of a video: the checkpoint, the distilled LoRA, the object tracker)", "LTX 2.3 con SAM2 (cambia il contenuto di un video: checkpoint, distilled LoRA, tracciatore di oggetti)"),
                     "check": "ready", "kind": "modify",
                     "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "ltx23-dev-fp8,ltx23-distilled-lora-384,ltx23-spatial-upscaler,ltx23-gemma-te,sam2-hiera-large,grounding-dino-base"]],
                     "how": ("The inpaint LoRA that works from words (ltx23_inpaint_masked_t2v_rank128_v1_10000steps.safetensors) has no download entry in LTX Studio: put it in the LTX-2 folder of its LoRA folder by hand.",
                             "La LoRA di inpaint che lavora a parole (ltx23_inpaint_masked_t2v_rank128_v1_10000steps.safetensors) non ha una voce di download in LTX Studio: va messa a mano nella cartella LTX-2 delle sue LoRA.")},
    "modify-extras": {"label": ("the LoRAs of the other changes (a photograph of the new thing, the whole video by words, the look of a picture)", "le LoRA delle altre modifiche (foto della cosa nuova, tutto il video a parole, aspetto di un'immagine)"),
                      "check": "catalogue", "ids": ["ltx23-inpaint-r2v", "ltx-iclora-restyle", "file:LoRA/LTX-2/ltx23_edit_anything_global_rank128_v1_9000steps_adamw.safetensors"],
                      "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "ltx23-inpaint-r2v,ltx-iclora-restyle"]],
                      "how": ("The Edit-anything LoRA (ltx23_edit_anything_global_rank128_v1_9000steps_adamw.safetensors) has no download entry in LTX Studio: put it in the LTX-2 folder of its LoRA folder by hand.",
                              "La LoRA Edit-anything (ltx23_edit_anything_global_rank128_v1_9000steps_adamw.safetensors) non ha una voce di download in LTX Studio: va messa a mano nella cartella LTX-2 delle sue LoRA.")},
    "video-attention": {"label": ("SageAttention 2.2.0 for the LTX 2.5 clips (the default attention; a copy of LTX Studio's LTX 2.5 environment with the wheel built for this Python and torch)",
                                  "SageAttention 2.2.0 per i clip LTX 2.5 (l'attenzione di default; una copia dell'ambiente LTX 2.5 di LTX Studio con il wheel costruito per questo Python e questo torch)"),
                        "check": "attention", "steps": [[sys.executable, str(Path(attention_env.__file__)), "install", "--ltx-dir", "{ltx}", "--env", "{attention_env}", "--wheels", "{wheels}"]],
                        "how": ("Without it the clips are made with cuDNN attention and say so. The wheels (sageattention-2.2.0-cp312-cp312-win_amd64.whl and triton_windows-3.9.0.post30-cp312-abi3-win_amd64.whl) go in the folder ltx_wheels of the media settings "
                                "(default E:/AI/Tools/tadamoo_wheels); docs/media/sage-wheel.md says how the first was built and how to build it again. The environment is made as a copy of LTX Studio's LTX 2.5 one in ltx_attention_env.",
                                "Senza di esso i clip usano l'attenzione cuDNN e lo dicono. I wheel (sageattention-2.2.0-cp312-cp312-win_amd64.whl e triton_windows-3.9.0.post30-cp312-abi3-win_amd64.whl) vanno nella cartella ltx_wheels delle impostazioni media "
                                "(di default E:/AI/Tools/tadamoo_wheels); docs/media/sage-wheel.md dice come e' stato costruito il primo e come ricostruirlo. L'ambiente si crea come copia di quello LTX 2.5 di LTX Studio in ltx_attention_env.")},
    "talking-head-accel": {"label": ("FlashAttention and Triton in the talking head's environment (its weights are set to use them; LTX Studio's installer for accelerators, which takes the wheel it keeps for this torch)", "FlashAttention e Triton nell'ambiente della persona che parla (i suoi pesi sono impostati per usarli; l'installatore di acceleratori di LTX Studio, con il wheel che tiene per questo torch)"),
                           "check": "modules", "items": ["avatar:flash_attn", "avatar:triton"], "accel": "flash_attn,triton",
                           "how": ("FlashAttention has no wheel on PyPI for Windows: LTX Studio's installer takes it from its precompiled wheels folder (E:/AI/Tools/precompiled_wheels).", "FlashAttention non ha un wheel su PyPI per Windows: l'installatore di LTX Studio lo prende dalla sua cartella di wheel precompilati (E:/AI/Tools/precompiled_wheels).")},
    "talking-head-fp8": {"label": ("LongCat-Video-Avatar 1.5 fp8 weights (the GPU's own fp8 matmul instead of an int8 weight dequantized at every layer)", "pesi fp8 di LongCat-Video-Avatar 1.5 (il prodotto fp8 della GPU invece di un peso int8 riconvertito a ogni strato)"),
                         "check": "catalogue", "ids": ["lcav15-fp8"], "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "lcav15-fp8"]],
                         "how": ("Then set avatar_precision to fp8 in the media settings.", "Poi imposta avatar_precision su fp8 nelle impostazioni media.")},
    "modify-nvfp4": {"label": ("LTX 2.3 dev nvfp4 (the checkpoint with the GPU's fp4 matmul, smaller in VRAM)", "LTX 2.3 dev nvfp4 (il checkpoint con il prodotto fp4 della GPU, piu' piccolo in VRAM)"),
                     "check": "catalogue", "ids": ["ltx23-dev-nvfp4"], "steps": [["{py}", "{ltx}/scripts/download_weights.py", "--ids", "ltx23-dev-nvfp4"]],
                     "how": ("Then set edit_model to ltx-2.3-22b-dev-nvfp4.safetensors in the media settings.", "Poi imposta edit_model su ltx-2.3-22b-dev-nvfp4.safetensors nelle impostazioni media.")},
    "opencv": {"label": ("OpenCV below version 5 (finds faces in pictures; version 5 ships no face-detector files)", "OpenCV sotto la versione 5 (trova i volti nelle immagini; la versione 5 non ha piu' i file del riconoscitore di volti)"),
               "check": "opencv", "steps": [[sys.executable, "-m", "pip", "install", "opencv-contrib-python<5"]]},
    "mediapipe": {"label": ("the mediapipe package (measures of faces and bodies for the seam detector)", "il pacchetto mediapipe (misure di volti e corpi per il rilevatore di stacchi)"),
                  "check": "module", "module": "mediapipe", "steps": [[sys.executable, "-m", "pip", "install", "mediapipe", "opencv-contrib-python<5"]]},   # OpenCV 5 ships no face-detector files
    "xtts-triton": {"label": ("Triton for the XTTS environment (torch.compile of the voice; the triton-windows package, the one LTX Studio's inference environment uses)",
                              "Triton per l'ambiente di XTTS (torch.compile della voce; il pacchetto triton-windows, quello dell'ambiente di inferenza di LTX Studio)"),
                    "check": "venv_module", "module": "triton", "steps": [["{xtts_py}", "-m", "pip", "install", "-U", "triton-windows"]]},
    "landmarkers": {"label": ("the MediaPipe face and pose models", "i modelli MediaPipe di volto e posa"), "check": "files",
                    "files": {"face_landmarker.task": MEDIAPIPE_URL + "face_landmarker/face_landmarker/float16/1/face_landmarker.task",
                              "pose_landmarker.task": MEDIAPIPE_URL + "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"}},
}

SKILLS: Dict[str, List[str]] = {
    "image-generation": ["ltx-studio", "image-model"],
    "image-editing": ["ltx-studio", "image-model"],
    "video-generation": ["ltx-studio", "video-model", "ffmpeg", "frame-maker", "video-enlarger", "video-attention"],
    "talking-head": ["ltx-studio", "talking-head-model", "talking-head-accel"],
    "video-editing": ["ffmpeg", "opencv", "mediapipe", "landmarkers"],
    "speech-synthesis": ["xtts-triton"],
    "video-modification": ["ltx-studio", "ffmpeg", "modify-model", "modify-extras"],
    "talking-head-fp8": ["ltx-studio", "talking-head-model", "talking-head-fp8"],             # the faster weights, asked for by name: they are 16 GB more
    "video-modification-nvfp4": ["ltx-studio", "modify-model", "modify-nvfp4"],              # the smaller checkpoint, asked for by name: 20 GB more
}


def _opencv_has_face_files() -> bool:
    """OpenCV is importable, is below version 5, and ships the face detector's file."""
    try:
        import cv2
        return int(cv2.__version__.split(".")[0]) < 5 and Path(cv2.data.haarcascades, "haarcascade_frontalface_default.xml").is_file()
    except Exception:
        return False


def _row(cid: str, present: bool, where: str = "") -> Dict[str, Any]:
    spec = COMPONENTS[cid]
    return {"id": cid, "label": spec["label"][0], "label_it": spec["label"][1], "present": present, "where": where}


def check(skill: str, settings: Optional[Dict[str, Any]] = None, command: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """One row for each component of the skill: `{id, label, label_it, present, where}`, and for a missing one `missing` (what is lacking) when LTX Studio says."""
    if skill not in SKILLS:
        raise ValueError(f"no skill named {skill}: " + ", ".join(SKILLS))
    settings = settings or dict(DEFAULTS)
    folder = ltx_dir_of(settings.get("ltx_dir", ""))
    asked: Dict[str, Any] = {}
    rows = []
    for cid in SKILLS[skill]:
        spec = COMPONENTS[cid]
        how = spec["check"]
        if how == "folder":
            row = _row(cid, bool(folder), folder)
        elif how == "program":
            found = shutil.which(spec["program"]) or ""
            row = _row(cid, bool(found), found)
        elif how == "module":
            row = _row(cid, importlib.util.find_spec(spec["module"]) is not None)
        elif how == "opencv":
            row = _row(cid, _opencv_has_face_files())
        elif how == "attention":
            env = attention_env_of(settings)
            row = _row(cid, attention_env.imports(env, "sageattention", "2.2.0"), env)
            if not row["present"]:
                row["missing"] = [f"sageattention 2.2.0 in {env}"] + [f"the wheel {p} in {wheels_of(settings)}" for p in attention_env.WHEELS if not glob.glob(str(Path(wheels_of(settings)) / p))]
        elif how == "venv_module":
            py = _xtts_python(settings)
            found = bool(py) and subprocess.run([py, "-I", "-c", f"import importlib.util,sys;sys.exit(0 if importlib.util.find_spec('{spec['module']}') else 1)"], capture_output=True).returncode == 0
            row = _row(cid, found, py)
        elif how == "files":
            gone = [n for n in spec["files"] if not (LANDMARKERS / n).is_file()]
            row = _row(cid, not gone, str(LANDMARKERS))
            if gone:
                row["missing"] = gone
        elif how == "modules":
            got = client.modules(settings, spec["items"], command) if folder else {"present": {}, "venvs": {}}
            gone = [i for i in spec["items"] if not got["present"].get(i)]
            row = _row(cid, bool(folder) and not gone, folder)
            row["venv"] = next(iter(got["venvs"].values()), "")
            if gone:
                row["missing"] = gone
        elif how == "catalogue":
            got = client.present(settings, spec["ids"], command) if folder else {}
            gone = [i for i in spec["ids"] if not got.get(i)]
            row = _row(cid, bool(folder) and not gone, folder)
            if gone:
                row["missing"] = gone
        else:
            if not asked:
                asked.update(client.check(settings, command, force=True) if folder else {})
            state = asked.get(spec["kind"]) or {}
            row = _row(cid, bool(state.get("ready")), folder)
            if not row["present"]:
                row["missing"] = list(state.get("missing") or []) + ([state["error"]] if state.get("error") else [])
        rows.append(row)
    return rows


def steps(skill: str, settings: Optional[Dict[str, Any]] = None, rows: Optional[List[Dict[str, Any]]] = None, python: str = "") -> List[Dict[str, Any]]:
    """The commands for what is missing, in the order of the skill: `{component, step}` where a step is a command or {"download", "to"}; empty when everything is there.
    A missing LTX Studio has no steps (it is installed by hand: its `how` says so) and the components that need it wait."""
    settings = settings or dict(DEFAULTS)
    rows = rows if rows is not None else check(skill, settings)
    folder = ltx_dir_of(settings.get("ltx_dir", ""))
    py = python or _python(settings, folder)
    out = []
    for row in rows:
        if row["present"]:
            continue
        spec = COMPONENTS[row["id"]]
        for step in spec.get("steps", []):
            if "{ltx}" in " ".join(step) and not folder:
                continue
            if "{xtts_py}" in step and not _xtts_python(settings):
                continue
            out.append({"component": row["id"], "step": [str(a).replace("{py}", py).replace("{ltx}", folder).replace("{xtts_py}", _xtts_python(settings))
                                                          .replace("{attention_env}", attention_env_of(settings)).replace("{wheels}", wheels_of(settings)) for a in step]})
        if spec.get("accel") and folder and row.get("venv"):
            only = ",".join(m.partition(":")[2] for m in row.get("missing", []))
            out.append({"component": row["id"], "step": [py, f"{folder}/scripts/install_accelerators.py", "--venv", row["venv"], "--only", only]})
        for name, url in (spec.get("files") or {}).items():
            if name in row.get("missing", []):
                out.append({"component": row["id"], "step": {"download": url, "to": str(LANDMARKERS / name)}})
    return out


def _xtts_python(settings: Dict[str, Any]) -> str:
    """The Python of the XTTS environment: the one the settings name (`xtts_python`), else the one the voice uses; empty when there is none on this PC."""
    from tadamoo.speech import clausevoice
    for candidate in (settings.get("xtts_python"), clausevoice.default_xtts_python()):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return ""


def _python(settings: Dict[str, Any], folder: str) -> str:
    """The Python that runs LTX Studio's installers and downloader: the one the settings name, LTX Studio's own environment, its inference environment, else this one."""
    for candidate in (settings.get("image_python"), Path(folder) / ".venv" / "Scripts" / "python.exe" if folder else "", r"E:\AI\Tools\inference_server_venv\Scripts\python.exe"):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return sys.executable


def _download(url: str, to: str) -> int:
    target = Path(to)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as got, open(partial, "wb") as out:
            shutil.copyfileobj(got, out)
        partial.replace(target)
        return 0
    except OSError as exc:
        print(f"download of {url} failed: {exc}", file=sys.stderr)
        partial.unlink(missing_ok=True)
        return 1


def install(skill: str, settings: Optional[Dict[str, Any]] = None, run: Callable[[Sequence[str]], int] = lambda argv: subprocess.run(list(argv)).returncode,
            download: Callable[[str, str], int] = _download, say: Callable[[str], None] = print, command: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Runs the steps of what is missing and checks again; stops at the first step that fails. Nothing present is touched."""
    settings = settings or dict(DEFAULTS)
    rows = check(skill, settings, command)
    todo = steps(skill, settings, rows)
    failed = ""
    for item in todo:
        step = item["step"]
        say(f"[{item['component']}] " + (f"download {step['download']}" if isinstance(step, dict) else " ".join(step)))
        code = download(step["download"], step["to"]) if isinstance(step, dict) else run(step)
        if code != 0:
            failed = item["component"]
            break
    after = check(skill, settings, command) if todo else rows
    return {"skill": skill, "ran": len(todo), "failed": failed, "ready": all(r["present"] for r in after), "components": after,
            "by_hand": [COMPONENTS[r["id"]]["how"][0] for r in after if not r["present"] and COMPONENTS[r["id"]].get("how")]}


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="python -m tadamoo.media.components", description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("check", "install"))
    ap.add_argument("skill", choices=sorted(SKILLS))
    ap.add_argument("--ltx-dir", default="")
    ap.add_argument("--media-file", default="", help="the media settings (default: media.json in the user data folder)")
    a = ap.parse_args(argv)
    if a.media_file:
        path = Path(a.media_file)
    else:
        from serve.userdata import user_data_dir
        path = user_data_dir() / "media.json"
    settings = MediaSettings(path).read()
    if a.ltx_dir:
        settings["ltx_dir"] = a.ltx_dir
    if a.action == "check":
        rows = check(a.skill, settings)
        print(json.dumps({"skill": a.skill, "ready": all(r["present"] for r in rows), "components": rows,
                          "steps": [{"component": s["component"], "step": s["step"]} for s in steps(a.skill, settings, rows)]}, indent=1, ensure_ascii=False))
        return 0
    result = install(a.skill, settings)
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())

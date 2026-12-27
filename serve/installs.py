"""Whole functions of TaDaMoo, each installed end to end with one button: the Installations page, the setup wizard and the tab of a function that is not here all use this list.

    GET  /api/installs            {device, functions: [{id, name, what, installed, options, parts, job}], running}
    POST /api/installs            {install: [{id, options}]}   installs those functions, everything they need included; only from the PC the server runs on
    POST /api/installs/cancel     {id}                          stops one; what was downloaded stays, and the next press goes on from there

A function (`Function`) is made of parts (`Part`): a program, a set of packages, a model, or the last step that turns the function on. A part says whether it is already here, what it
downloads and which parts it waits for; those that wait for nothing run at the same time (`WORKERS`), and one that two functions share runs once. The parts themselves are done by
the modules that already know how (serve/components.py, tadamoo/minio_setup.py, serve/voice_engines_jobs.py ...): this one puts them in order. A part that fails stops only the parts
that need it; pressing again does only what is missing. Nothing is compiled on the PC and nothing has to be found by hand."""
from __future__ import annotations

import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from tadamoo.edition import offered

WORKERS = 4                                # parts that run at the same time
HAVE_S = 20.0                              # seconds a look at what is installed is reused
Text = Tuple[str, str]                     # English, Italian


class InstallsError(ValueError):
    def __init__(self, message: str, code: str = "bad_request", status: int = 400) -> None:
        super().__init__(message)
        self.code, self.status = code, status


class Stopped(Exception):
    """The person stopped the installation."""


class Run:
    """What a part is given while it works: it tells how it goes and asks whether to stop."""

    def __init__(self, state: Dict[str, Any], stop: threading.Event) -> None:
        self._state, self._stop = state, stop

    def say(self, text: str = "", done: int = 0, total: int = 0, speed: float = 0.0) -> None:
        self._state.update(text=str(text)[:200], done=int(done), total=int(total), speed=float(speed))

    def cancelled(self) -> bool:
        return self._stop.is_set()

    def check(self) -> None:
        if self._stop.is_set():
            raise Stopped()


@dataclass
class Part:
    id: str
    name: Text
    mb: int                                # megabytes it downloads, about
    have: Callable[[], bool]
    do: Callable[[Run], None]
    after: Sequence[str] = ()
    lane: str = ""                         # parts of one lane never run together (the system's installer takes one at a time)


@dataclass
class Function:
    id: str
    name: Text
    what: Text
    parts: Callable[["Context", Dict[str, Any]], List[Part]]
    options: Callable[["Context"], List[Dict[str, Any]]] = lambda ctx: []
    have: Optional[Callable[["Context"], bool]] = None       # by default: every part of the standard choice is here
    group: str = "more"


@dataclass
class Context:
    """The objects of the running server a part may need, each made only when it is asked for."""
    rag: Callable[[], Any] = lambda: None
    websearch: Callable[[], Any] = lambda: None


def _t(pair: Text) -> Dict[str, str]:
    return {"en": pair[0], "it": pair[1]}


def _choice(cid: str, name: Text, mb: int = 0, note: Text = ("", ""), installed: bool = False, disabled: bool = False) -> Dict[str, Any]:
    return {"id": cid, "name": _t(name), "mb": mb, "note": _t(note), "installed": installed, "disabled": disabled}


def _option(oid: str, name: Text, choices: List[Dict[str, Any]], default: Any, many: bool = False, help: Text = ("", "")) -> Dict[str, Any]:
    return {"id": oid, "name": _t(name), "many": many, "choices": choices, "default": default, "help": _t(help)}


def _picked(options: Dict[str, Any], oid: str) -> List[str]:
    got = options.get(oid)
    return list(got) if isinstance(got, list) else [got] if got else []


# -- this PC ----------------------------------------------------------------------------------------------------------

def _nvidia() -> bool:
    from serve import hw_profile
    from serve.voice_engines_env import current_profile
    return hw_profile.cuda(current_profile())


def _vram_gb() -> float:
    from serve import hardware
    try:
        return float(hardware.gpu(0).get("vram_total") or 0) / 2 ** 30
    except Exception:
        return 0.0


def _device_option(mb_gpu: int, mb_cpu: int) -> Dict[str, Any]:
    card = _nvidia()
    return _option("device", ("Version", "Versione"), [
        _choice("gpu", ("Graphics card (NVIDIA)", "Scheda grafica (NVIDIA)"), mb_gpu, ("much faster", "molto più veloce") if card else ("this PC has no NVIDIA card", "questo PC non ha una scheda NVIDIA"), disabled=not card),
        _choice("cpu", ("Processor only", "Solo processore"), mb_cpu, ("smaller download, slower to use", "scarica meno, più lenta da usare"))], "gpu" if card else "cpu")


# -- parts that other modules already know how to install ---------------------------------------------------------------

def _component(cid: str, after: Sequence[str] = ()) -> Part:
    """One entry of serve/components.py."""
    from serve import components
    spec = components.TABLE[cid]

    def do(run: Run) -> None:
        run.say(spec["name"][0])
        ok, out = components._attempt(spec)
        if not ok:
            raise RuntimeError(out.strip()[-600:] or f"{spec['name'][0]} was not installed: see {spec['link']}")
    lane = "winget" if spec.get("ways") else "pip" if cid in ("psutil", "markitdown", "opencv", "darkweb") else ""
    return Part(cid, spec["name"], spec["mb"], lambda: bool(spec["have"]()), do, after, lane)


def _component_here(cid: str) -> bool:
    """Whether this system can install the part by itself at all (a program that only exists for Windows is not asked of a Linux PC)."""
    from serve import components
    seen = components.view(cid)
    return seen["installable"] or seen["installed"]


def _download(pid: str, name: Text, mb: int, entry: str, dest: Callable[[], str], have: Callable[[], bool], after: Sequence[str] = (), then: Optional[Callable[[str], None]] = None) -> Part:
    def do(run: Run) -> None:
        from serve import downloads
        folder = downloads.Downloader().fetch(entry, dest(), lambda s: run.say(s.get("file") or "", s.get("bytes_done") or 0, s.get("bytes_total") or 0, s.get("speed_bps") or 0), run.cancelled)
        run.check()
        if then:
            then(folder)
    return Part(pid, name, mb, have, do, after)


def _voice_environment(name: str, after: Sequence[str] = ()) -> Part:
    """The Python environment of a voice engine: serve/voice_engines_jobs.py makes one at a time, in the order they are asked."""
    from serve import voice_engines_env as env, voice_engines_jobs as jobs
    spec = env.manifest()["engines"][name]
    size = env.size_gb(name, env.current_profile())

    def do(run: Run) -> None:
        jobs.INSTALLER.start([name])
        while True:
            s = jobs.INSTALLER.status()
            mine = name in (s.get("engines") or []) or name in (s.get("waiting") or [])
            if s["phase"] != "running" or not mine:
                break
            if run.cancelled():
                jobs.INSTALLER.cancel()
                raise Stopped()
            now = next((p["name"] for p in s.get("parts") or [] if p["state"] == "running"), "")
            run.say(now, s.get("bytes_done") or 0, s.get("bytes_total") or 0)
            time.sleep(1.0)
        if not jobs.INSTALLER.installed(name):
            err = s.get("error")
            raise RuntimeError(str(err or (s.get("log") or ["the environment was not made"])[-1])[:600])
    return Part("env:" + name, (spec["name"] + ": its programs", spec["name"] + ": i suoi programmi"), int((size or 0) * 1000), lambda: jobs.INSTALLER.installed(name), do, after)


# -- knowledge ----------------------------------------------------------------------------------------------------------

def _models_root(ctx: Context) -> str:
    """Where the models of the semantic search go: `rag/embedding` of the first models folder; with none set, a folder of the user data that the knowledge settings then name."""
    from serve import models, userdata
    named = ctx.rag().store.settings.read().get("embed_models_dir")
    if named:
        return named
    dirs = models.dirs()
    if dirs:
        return str(Path(dirs[0]) / "rag" / "embedding")
    root = str(userdata.path("models") / "rag" / "embedding")
    Path(root).mkdir(parents=True, exist_ok=True)                          # the settings take only a folder that is there
    ctx.rag().store.settings.write({"embed_models_dir": root})
    return root


def _model_here(ctx: Context, mid: str) -> bool:
    from serve import models
    from tadamoo.rag import model_catalog
    named = ctx.rag().store.settings.read().get("embed_models_dir")
    roots = [named] if named else [str(Path(d) / "rag" / "embedding") for d in models.dirs()]
    folder = model_catalog.folder_of(mid)
    # weights that are still a .part are not a model: a folder counts when its config and at least one whole weights file are there and nothing is half downloaded
    return any((Path(r) / folder / "config.json").is_file() and list((Path(r) / folder).glob("*.safetensors")) and not list((Path(r) / folder).glob("*.part")) for r in roots)


WARM_DOCLING = """
import sys
sys.path.insert(0, sys.argv[1])
from docling.datamodel.base_models import InputFormat
from tadamoo.rag.ingest.docling_worker import build_converter
build_converter("cpu").initialize_pipeline(InputFormat.PDF)
print("ready")
"""


def _docling_marker() -> Path:
    from tadamoo.rag import embed_env
    return embed_env.shared().base / "docling-models"


def _warm_docling(run: Run) -> None:
    """Loads the document reader once: it downloads its own models (page layout, tables, text in images), so that the first document does not wait for them."""
    import os
    from tadamoo.rag import embed_env
    from tadamoo.rag.embed_client import venv_python
    python = venv_python()
    if not python:
        raise RuntimeError("the knowledge environment is not there")
    run.say("Docling")
    kw: Dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    root = Path(__file__).resolve().parent.parent
    log = embed_env.shared().base / "docling-models.log"
    with open(log, "wb") as out:
        proc = subprocess.Popen([str(python), "-c", WARM_DOCLING, str(root)], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                env={**os.environ, "PYTHONUTF8": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}, **kw)
        while proc.poll() is None:
            if run.cancelled():
                proc.kill()
                raise Stopped()
            time.sleep(0.5)
    if proc.returncode:
        raise RuntimeError("Docling: " + log.read_text(encoding="utf-8", errors="replace").strip()[-600:])
    _docling_marker().write_text("ready", encoding="utf-8")


def _knowledge_options(ctx: Context) -> List[Dict[str, Any]]:
    from tadamoo.rag import model_catalog as mc
    big = _nvidia() and _vram_gb() >= 12
    size = {q: sum(mc.MODELS[m]["mb"] for m in ids) for q, ids in mc.QUALITY.items()}
    here = {q: all(_model_here(ctx, m) for m in ids) for q, ids in mc.QUALITY.items()}
    return [_device_option(3400, 1100),
            _option("quality", ("Search quality", "Qualità della ricerca"), [
                _choice("light", ("Light", "Leggera"), size["light"], ("right passage first 6 times out of 10; any PC", "trova al primo colpo 6 volte su 10; va su ogni PC"), here["light"]),
                _choice("best", ("Best", "Migliore"), size["best"], ("right passage first 8 times out of 10; needs a card with 12 GB", "trova al primo colpo 8 volte su 10; serve una scheda da 12 GB"), here["best"], disabled=not big)],
                "best" if here["best"] and big else "light")]


def _knowledge_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    from tadamoo.rag import embed_env, model_catalog as mc
    from tadamoo.rag.embed_client import venv_python
    device = options.get("device") or ("gpu" if _nvidia() else "cpu")
    rag = ctx.rag

    def database(run: Run) -> None:
        run.say("PostgreSQL")
        rag().postgres.make_default()

    def images(run: Run) -> None:
        run.say("MinIO")
        rag().images.install_separate()

    def environment(run: Run) -> None:
        embed_env.shared().install(say=run.say, device=device)

    def models_ready() -> bool:
        return any(_model_here(ctx, m) for m in ("rag-embed-0.6b", "rag-embed-4b"))

    def turn_on(run: Run) -> None:
        wanted = mc.QUALITY[options.get("quality") or "light"]
        api = rag()
        settings: Dict[str, Any] = {"embed_enabled": True, "embed_model": mc.folder_of(wanted[0]), "rerank": len(wanted) > 1, "rerank_model": mc.folder_of(wanted[1]) if len(wanted) > 1 else ""}
        api.store.settings.write(settings)
        if api.service is not None:
            api.service.forget()
        api.embedding()
        for choice in ("embed_env",):
            api.wizard_answer(choice, "installed")

    def is_on() -> bool:
        cfg = rag().store.settings.read()
        chosen = options.get("quality")
        return bool(cfg.get("embed_enabled", True)) and bool(venv_python()) and models_ready() and \
            (not chosen or not cfg.get("embed_model") or cfg["embed_model"] == mc.folder_of(mc.QUALITY[chosen][0]))

    bundled = rag().postgres._bin_dir() is not None, rag().images._exe() is not None
    chosen = mc.QUALITY[options.get("quality") or "light"]
    parts = [
        Part("postgres", ("Database (PostgreSQL with pgvector)", "Database (PostgreSQL con pgvector)"), 0 if bundled[0] else 370, lambda: rag().postgres_ready(), database),
        Part("minio", ("Image store (MinIO)", "Archivio delle immagini (MinIO)"), 0 if bundled[1] else 36, lambda: rag().images_ready(), images),
        Part("rag-env", ("Search engine and document reader (Python, PyTorch, Docling)", "Motore di ricerca e lettore di documenti (Python, PyTorch, Docling)"), 3400 if device == "gpu" else 1100,
             lambda: embed_env.shared().installed() or bool(venv_python()), environment),
        Part("docling-models", ("Models of the document reader", "Modelli del lettore di documenti"), 600, lambda: _docling_marker().is_file(), _warm_docling, ("rag-env",))]
    for m in chosen:
        role = ("Reranker", "Riordino dei risultati") if "rerank" in m else ("Semantic search model", "Modello della ricerca semantica")
        parts.append(_download(m, (f"{role[0]} ({mc.folder_of(m)})", f"{role[1]} ({mc.folder_of(m)})"), mc.MODELS[m]["mb"], m, lambda: _models_root(ctx), lambda m=m: _model_here(ctx, m)))
    parts.append(Part("rag-on", ("Turned on", "Attivazione"), 0, is_on, turn_on, tuple(p.id for p in parts)))
    return parts


# -- the other functions --------------------------------------------------------------------------------------------------

def _simple(*cids: str) -> Callable[[Context, Dict[str, Any]], List[Part]]:
    return lambda ctx, options: [_component(c) for c in cids if _component_here(c)]


def _darkweb_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    from tadamoo.darkweb_runtime import shared

    def tor(run: Run) -> None:
        run.say("Tor")
        shared().install_tor()
    first = [_component("darkweb")] + ([_component("gnupg")] if shared().tor_program() is None and _component_here("gnupg") else [])
    return first + [Part("tor", ("Tor", "Tor"), 25, lambda: shared().tor_program() is not None, tor, tuple(p.id for p in first))]


def _voice_choices(service: str) -> List[Dict[str, Any]]:
    from serve import voice_catalog, voice_settings
    root, out = voice_settings.models_dir(), []
    for e in voice_catalog.models_of(service):
        if e["selectable"] and voice_catalog.downloadable(e)[0]:
            only = ("non-commercial use only", "solo per uso non commerciale") if e["noncommercial"] else ("", "")
            out.append(_choice(e["id"], (e["name"], e["name"]), int(e["size"] / 1e6), only, voice_catalog.installed(e, root)))
    return out


def _voice_parts(ids: Sequence[str]) -> List[Part]:
    """The models chosen, each followed by the programs its engine needs."""
    from serve import voice_catalog, voice_engines_jobs, voice_settings
    parts: Dict[str, Part] = {}
    for i in ids:
        e = voice_catalog.find(i)
        if e is None:
            raise InstallsError(f"no such voice model: {i}")
        parts[i] = _download(i, (e["name"], e["name"]), int(e["size"] / 1e6), i, lambda: str(voice_settings.models_dir()), lambda e=e: voice_catalog.installed(e, voice_settings.models_dir()))
        env = voice_engines_jobs.INSTALLER.env_for(e["engine"])
        if env and "env:" + env not in parts:
            parts["env:" + env] = _voice_environment(env)
    return list(parts.values())


def _speech_options(ctx: Context) -> List[Dict[str, Any]]:
    stt, tts = _voice_choices("stt"), _voice_choices("tts")

    def standard(rows: List[Dict[str, Any]], wanted: str) -> List[str]:
        return [] if any(r["installed"] for r in rows) else [r["id"] for r in rows if r["id"] == wanted]
    from serve import voice_settings
    return [_option("stt", ("Listening (speech to text)", "Ascolto (da voce a testo)"), stt, standard(stt, voice_settings.selected("stt")) or standard(stt, "whisper-small"), True),
            _option("tts", ("Speaking (text to speech)", "Voce (da testo a voce)"), tts, standard(tts, "kokoro"), True),
            _option("extra", ("More", "Altro"), [_choice("stt-web", ("Listening inside the browser", "Ascolto dentro il browser"), 405, ("needs WebGPU", "serve WebGPU"), _component("stt-web").have())], [], True)]


def _speech_have(ctx: Context) -> bool:
    return any(c["installed"] for c in _voice_choices("stt")) and any(c["installed"] for c in _voice_choices("tts"))


def _avatar_options(ctx: Context) -> List[Dict[str, Any]]:
    rows = _voice_choices("avatar")
    return [_option("models", ("Kinds of avatar", "Tipi di avatar"), rows, [] if any(r["installed"] for r in rows) else [r["id"] for r in rows if r["id"] == "musetalk-v15"], True)]


def _avatar_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    parts = [_component(c) for c in ("opencv", "ffmpeg") if _component_here(c)]
    return parts + [p for p in _voice_parts(_picked(options, "models")) if p.id not in {x.id for x in parts}]


def _decision_options(ctx: Context) -> List[Dict[str, Any]]:
    from serve import decision_catalog, voice_settings
    rows = [_choice(e["id"], (e["name"], e["name"]), int(sum(f[2] for f in e["files"]) / 1e6), ("", ""), decision_catalog.installed(e, voice_settings.models_dir())) for e in decision_catalog.CATALOG]
    return [_option("models", ("Models", "Modelli"), rows, [] if any(r["installed"] for r in rows) or not rows else [min(rows, key=lambda r: r["mb"])["id"]], True)]


def _decision_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    from serve import decision_catalog, voice_settings
    parts = [_voice_environment(decision_catalog.ENVIRONMENT)]
    for i in _picked(options, "models"):
        e = decision_catalog.find(i)
        if e is None:
            raise InstallsError(f"no such model: {i}")
        parts.append(_download(i, (e["name"], e["name"]), int(sum(f[2] for f in e["files"]) / 1e6), i, lambda: str(voice_settings.models_dir()),
                               lambda e=e: decision_catalog.installed(e, voice_settings.models_dir())))
    return parts


def _websearch_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    api = ctx.websearch()

    def part(pid: str, name: Text, mb: int) -> Part:
        def do(run: Run) -> None:
            job = api.install(pid)
            while job["state"] == "running":
                run.say((job["lines"] or [""])[-1])
                time.sleep(0.7)
                job = api.job(job["id"])
            if job["state"] != "done":
                raise RuntimeError((job["lines"] or ["it was not installed"])[-1])

        def have() -> bool:
            from tadamoo import websearch as ws
            return bool(api.packages.installed(ws.PROVIDERS[pid]["local"]["package"]))
        return Part("web:" + pid, name, mb, have, do, lane="npm")
    return [part("openwebsearch", ("Web search without keys (open-websearch)", "Ricerca web senza chiavi (open-websearch)"), 60),
            part("playwright", ("Page reader (Playwright)", "Lettore di pagine (Playwright)"), 40)]


def _computer_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    from serve import computer_api, userdata
    from tadamoo.computer import install as installer

    def prefs() -> Any:
        return computer_api.ComputerPrefs(userdata.path("computer.json"))

    def do(run: Run) -> None:
        run.say("agent-desktop")
        computer_api.install_program(prefs())
    return [Part("agent-desktop", ("Mouse, keyboard and screen (agent-desktop)", "Mouse, tastiera e schermo (agent-desktop)"), 15,
                 lambda: bool(installer.installed(computer_api.tools_dir_of(prefs()))), do)]


def _rea_parts(ctx: Context, options: Dict[str, Any]) -> List[Part]:
    from serve import rea_api

    def missing() -> List[Dict[str, Any]]:
        return [t for t in rea_api.TOOLS if rea_api._on(t) and rea_api._ways(t) and not rea_api._detect_path(t)]

    def do(run: Run) -> None:
        rea_api.install(everything=True)
        while True:
            j = rea_api.job_view()
            if not j["running"]:
                break
            run.say(str(j.get("current") or ""), len(j.get("results") or []), len(j.get("plan") or []))
            time.sleep(1.0)
        bad = [str(r.get("id")) for r in j.get("results") or [] if not r.get("ok")]
        if bad:
            raise RuntimeError("not installed: " + ", ".join(bad))
    return [_component("addons"), Part("rea-tools", ("Analysis programs", "Programmi di analisi"), 1500, lambda: not missing(), do, ("addons",), "winget")]


FUNCTIONS: List[Function] = [
    Function("knowledge", ("Knowledge", "Conoscenza"),
             ("Reads your documents and finds the answers in them by meaning, in any language. Everything stays on this PC.",
              "Legge i tuoi documenti e ci trova le risposte in base al significato, in ogni lingua. Resta tutto su questo PC."), _knowledge_parts, _knowledge_options, lambda ctx: bool(ctx.rag().embedding()["available"]), "main"),
    Function("speech", ("Voice", "Voce"), ("TaDaMoo listens and speaks, without sending your voice to anyone.", "TaDaMoo ascolta e parla, senza mandare la tua voce a nessuno."),
             lambda ctx, o: _voice_parts(_picked(o, "stt") + _picked(o, "tts")) + ([_component("stt-web")] if "stt-web" in _picked(o, "extra") else []), _speech_options, _speech_have, "main"),
    Function("avatar", ("Avatar", "Avatar"), ("An animated face that speaks with TaDaMoo's voice, made from a photo or a video.", "Un volto animato che parla con la voce di TaDaMoo, fatto da una foto o da un video."),
             _avatar_parts, _avatar_options, lambda ctx: any(c["installed"] for c in _voice_choices("avatar")) and _component("opencv").have(), "main"),
    Function("websearch", ("Web search", "Ricerca sul web"), ("Searches the web and reads its pages, with no account and no key.", "Cerca sul web e ne legge le pagine, senza account né chiavi."), _websearch_parts, group="main"),
    Function("documents", ("Documents", "Documenti"), ("Reads Word, Excel, PowerPoint and PDF files, and saves as EPUB and RTF too.", "Legge file Word, Excel, PowerPoint e PDF, e salva anche in EPUB e RTF."),
             _simple("markitdown", "pandoc"), group="main"),
    Function("computer", ("Use of this computer", "Uso del computer"), ("TaDaMoo uses the mouse, the keyboard and the windows of this PC.", "TaDaMoo usa il mouse, la tastiera e le finestre di questo PC."), _computer_parts, group="main"),
    Function("darkweb", ("Dark web", "Dark web"), ("Searches and reads .onion sites through Tor.", "Cerca e legge i siti .onion attraverso Tor."), _darkweb_parts),
    Function("decision", ("Decision engine", "Motore decisionale"), ("A small model that makes quick choices in place of the large one.", "Un piccolo modello che fa le scelte rapide al posto di quello grande."),
             _decision_parts, _decision_options, lambda ctx: _decision_parts(ctx, {})[0].have() and any(c["installed"] for c in _decision_options(ctx)[0]["choices"])),
    Function("security", ("Security monitor", "Controllo della sicurezza"), ("Shows which programs connect to the internet.", "Mostra quali programmi si collegano a internet."), _simple("psutil")),
    Function("video", ("Video and cameras", "Video e telecamere"), ("Video clips and cameras.", "Clip video e telecamere."), _simple("ffmpeg")),
    Function("phone", ("Calls through Bluetooth", "Chiamate via Bluetooth"), ("The program that prepares a Bluetooth dongle for phone calls.", "Il programma che prepara un dongle Bluetooth per le telefonate."), _simple("zadig")),
    Function("rea", ("Reverse engineering and long conversations", "Reverse engineering e conversazioni lunghe"),
             ("Analysis of programs, compression of long conversations and the data-leak test.", "Analisi dei programmi, compressione delle conversazioni lunghe e test di fuga dei dati."), _rea_parts),
]
BY_ID = {f.id: f for f in FUNCTIONS}


# -- the engine -----------------------------------------------------------------------------------------------------------

class Engine:
    """Runs the installations: the parts that are ready go at the same time, one that several functions want runs once."""

    def __init__(self, functions: Dict[str, Function] = BY_ID, workers: int = WORKERS) -> None:
        self.functions = functions
        self._lock = threading.RLock()
        self._slots = threading.Semaphore(workers)
        self._lanes: Dict[str, threading.Lock] = {}
        self._running: Dict[str, Tuple[threading.Event, Dict[str, Any]]] = {}      # part id -> (it has ended, its state)
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self._have: Dict[str, Tuple[float, bool]] = {}

    # reading
    def _is_here(self, key: str, have: Callable[[], bool]) -> bool:
        at, value = self._have.get(key, (-1e9, False))
        if time.monotonic() - at < HAVE_S:
            return value
        try:
            value = bool(have())
        except Exception:                                                     # a check that fails is a part that is not usable
            value = False
        self._have[key] = (time.monotonic(), value)
        return value

    def options_of(self, f: Function, ctx: Context, chosen: Any = None) -> Dict[str, Any]:
        """The person's choices, checked against what is offered, with the standard one where nothing was chosen."""
        chosen = chosen if isinstance(chosen, dict) else {}
        out: Dict[str, Any] = {}
        for o in f.options(ctx):
            allowed = [c["id"] for c in o["choices"] if not c["disabled"]]
            got = chosen.get(o["id"], o["default"])
            if o["many"]:
                if not isinstance(got, list) or any(g not in allowed for g in got):
                    raise InstallsError(f"{f.id}: {o['id']} is a list of {', '.join(allowed)}")
            elif got not in allowed:
                raise InstallsError(f"{f.id}: {o['id']} is one of {', '.join(allowed)}")
            out[o["id"]] = got
        return out

    def view(self, f: Function, ctx: Context) -> Dict[str, Any]:
        job = self.job(f.id)
        out: Dict[str, Any] = {"id": f.id, "name": _t(f.name), "what": _t(f.what), "group": f.group, "job": job}
        try:
            out["options"] = f.options(ctx)
            standard = self.options_of(f, ctx)
            parts = f.parts(ctx, standard)
            out["parts"] = [{"id": p.id, "name": _t(p.name), "mb": p.mb, "installed": self._is_here(p.id, p.have)} for p in parts]
            out["installed"] = self._is_here("function:" + f.id, lambda: f.have(ctx)) if f.have else bool(parts) and all(p["installed"] for p in out["parts"])
            out["available"] = bool(parts) or bool(out["options"])
        except Exception as e:                                                 # one function that cannot be looked at does not hide the others
            out.update(options=[], parts=[], installed=False, available=False, error=f"{type(e).__name__}: {e}")
        return out

    def job(self, fid: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            j = self.jobs.get(fid)
            return {**{k: v for k, v in j.items() if k != "stop"}, "parts": [dict(p) for p in j["parts"]]} if j else None

    def running(self) -> bool:
        with self._lock:
            return any(j["state"] == "running" for j in self.jobs.values())

    # doing
    def install(self, fid: Any, ctx: Context, options: Any = None, wait: bool = False) -> None:
        f = self.functions.get(fid) if isinstance(fid, str) else None
        if f is None:
            raise InstallsError("That is not something TaDaMoo can install.", "unknown", 404)
        parts = f.parts(ctx, self.options_of(f, ctx, options))
        if not parts:
            raise InstallsError("There is nothing chosen to install.", "nothing", 409)
        with self._lock:
            if self.jobs.get(fid, {}).get("state") == "running":
                return
            states = [{"id": p.id, "name": _t(p.name), "mb": p.mb, "state": "waiting", "text": "", "done": 0, "total": 0, "speed": 0.0, "error": ""} for p in parts]
            job = {"id": fid, "state": "running", "started": time.time(), "finished": 0.0, "parts": states, "stop": threading.Event()}
            self.jobs[fid] = job
        thread = threading.Thread(target=self._go, args=(job, parts), name=f"install-{fid}", daemon=True)
        thread.start()
        if wait:
            thread.join()

    def cancel(self, fid: Any) -> None:
        with self._lock:
            j = self.jobs.get(fid) if isinstance(fid, str) else None
            if j:
                j["stop"].set()

    def _go(self, job: Dict[str, Any], parts: List[Part]) -> None:
        states = {s["id"]: s for s in job["parts"]}
        ended = {p.id: threading.Event() for p in parts}

        def one(p: Part) -> None:
            s = states[p.id]
            try:
                for a in p.after:
                    if a in ended:
                        ended[a].wait()
                if any(states[a]["state"] != "done" for a in p.after if a in states):
                    s.update(state="skipped")
                    return
                self._part(p, s, job["stop"])
            except Exception as e:
                s.update(state="failed", error=f"{type(e).__name__}: {e}"[:600])
            finally:
                ended[p.id].set()
        threads = [threading.Thread(target=one, args=(p,), name=f"install-{p.id}", daemon=True) for p in parts]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with self._lock:
            self._have.clear()
            whole = all(s["state"] == "done" for s in job["parts"])
            job.update(state="done" if whole else "stopped" if job["stop"].is_set() else "failed", finished=time.time())

    def _part(self, p: Part, s: Dict[str, Any], stop: threading.Event) -> None:
        while True:                                                            # another function may be installing this very part: wait for it instead of doing it twice
            with self._lock:
                other = self._running.get(p.id)
                if other is None:
                    mine = threading.Event()
                    self._running[p.id] = (mine, s)
                    break
            while not other[0].wait(0.5):
                s.update({k: other[1][k] for k in ("text", "done", "total", "speed")}, state="running")
        try:
            lane = self._lanes.setdefault(p.lane, threading.Lock()) if p.lane else None
            try:
                if p.have():
                    s.update(state="done", text="")
                    return
            except Exception:
                pass
            if lane:
                lane.acquire()
            try:
                with self._slots:
                    if stop.is_set():
                        raise Stopped()
                    s.update(state="running")
                    p.do(Run(s, stop))
                    if not p.have():
                        raise RuntimeError("the installation ended, but the part is not found")
                    s.update(state="done", text="", speed=0.0)
            finally:
                if lane:
                    lane.release()
        except Stopped:
            s.update(state="stopped", speed=0.0)
        except Exception as e:
            s.update(state="failed", speed=0.0, error=str(e)[:600] or type(e).__name__)
        finally:
            with self._lock:
                self._running.pop(p.id, None)
                self._have.clear()
            mine.set()


ENGINE = Engine()


def overview(ctx: Context) -> Dict[str, Any]:
    with ThreadPoolExecutor(6) as pool:                                        # each look asks the disk about something else
        views = list(pool.map(lambda f: ENGINE.view(f, ctx), [f for f in FUNCTIONS if offered(f.id)]))
    return {"device": "gpu" if _nvidia() else "cpu", "running": ENGINE.running(), "functions": views}


def route(method: str, path: str, req: Dict[str, Any], ctx: Context) -> Tuple[int, Dict[str, Any]]:
    try:
        if method == "GET" and path == "/api/installs":
            return 200, overview(ctx)
        if method == "POST" and path == "/api/installs":
            wanted = req.get("install")
            if not isinstance(wanted, list) or not wanted or any(not isinstance(w, dict) for w in wanted):
                raise InstallsError("install: a list of {id, options}")
            if any(not offered(str(w.get("id"))) for w in wanted):
                raise InstallsError("this edition does not have it", "edition", 404)
            for w in wanted:
                ENGINE.install(w.get("id"), ctx, w.get("options"))
            return 200, overview(ctx)
        if method == "POST" and path == "/api/installs/cancel":
            ENGINE.cancel(req.get("id"))
            return 200, overview(ctx)
    except InstallsError as exc:
        return exc.status, {"error": {"type": "install", "message": str(exc), "code": exc.code}}
    return 404, {"error": {"message": "not found"}}

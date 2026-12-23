"""Catalogo dei motori TTS: una sola fonte di verita' per bridge e GUI.

Prima ogni pezzo sapeva i motori a modo suo: `/tts/models` aveva una lista
cablata, il router indovinava il motore dal NOME della voce, e la GUI rifaceva
il catalogo Kokoro in TypeScript. Aggiungere un motore voleva dire toccare
quattro punti e dimenticarne almeno uno.

Qui ogni motore e' una `EngineSpec` che dichiara:
  - come si sintetizza (in-process oppure helper in un venv separato);
  - da dove vengono le sue voci (`voices_from`);
  - quali lingue copre.

`elenca(cfg)` restituisce il catalogo con la disponibilita' REALE su disco, ed
e' quello che alimentano sia `GET /tts/models` sia `GET /tts/voices`.

Perche' i venv separati: XTTS, Dia e Orpheus hanno stack torch/CUDA
incompatibili col processo del bridge (che usa onnxruntime). Girano quindi
come subprocess helper.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from .. import models_store

log = logging.getLogger("callbridge.engines.catalog")

def engines_dir() -> str:
    """Radice dei venv dei motori pesanti (uno per motore) e dell'avatar: `voice-engines` nella cartella dati di TaDaMoo."""
    from serve import userdata
    return str(userdata.path("voice-engines"))


@dataclass(frozen=True)
class EngineSpec:
    id: str                      # id stabile usato da GUI e config
    name: str                    # etichetta mostrata all'utente
    engine: str                  # famiglia (== id, tranne alias storici)
    # "builtin"  voci fisse dichiarate qui sotto
    # "cloned"   le voci clonate in <models folder>/tts/voices
    # "piper"    i modelli .onnx presenti nella cartella Piper
    voices_from: str
    langs: tuple[str, ...]       # ISO 639-1; () = nessun vincolo dichiarato
    # Voci fisse (nome, lingua) per voices_from == "builtin".
    voices: tuple[tuple[str, str], ...] = ()
    venv: str = ""               # nome della cartella venv sotto _VENV_ROOT
    helper: str = ""             # helper accanto a questo modulo
    note: str = ""
    realtime: float = 0.0        # velocita' misurata (x realtime), 0 = ignota
    extra_env: dict = field(default_factory=dict)
    # Variabili d'ambiente dell'helper prese dalla config: {ENV: campo_cfg}.
    # Cambiarne una dalla GUI riavvia l'helper (es. il modello di Qwen3-TTS).
    cfg_env: dict = field(default_factory=dict)
    # L'helper sa consegnare l'audio A PEZZI mentre genera ("stream": true nel
    # protocollo stdio). Vedi `VenvTtsEngine.synth_stream`.
    streaming: bool = False
    # Id del modello nel catalogo vocale (models_store.MODELS); `{size}` e' la
    # taglia scelta in config. I pesi si leggono solo da <models folder>/tts/<id>/.
    model: str = ""


# Catalogo Kokoro: 9 lingue, fisse nel modello.
_KOKORO_VOICES = (
    ("if_sara", "it"), ("im_nicola", "it"),
    ("af_heart", "en"), ("am_michael", "en"),
    ("bf_emma", "en"), ("bm_george", "en"),
    ("ff_siwis", "fr"),
    ("ef_dora", "es"), ("em_alex", "es"),
    ("pf_dora", "pt"), ("pm_alex", "pt"),
    ("jf_alpha", "ja"), ("jm_kumo", "ja"),
    ("zf_xiaoxiao", "zh"), ("zm_yunxi", "zh"),
    ("hf_alpha", "hi"), ("hm_omega", "hi"),
)

# Qwen3-TTS: le 9 voci del modello CustomVoice, con la loro lingua madre (le
# usa in tutte le 10 lingue del modello, italiano compreso).
_QWEN3_PRESET = (
    ("vivian", "zh"), ("serena", "zh"), ("uncle_fu", "zh"), ("dylan", "zh"),
    ("eric", "zh"), ("ryan", "en"), ("aiden", "en"), ("ono_anna", "ja"),
    ("sohee", "ko"),
)

# Orpheus: 8 voci fisse, solo inglese.
_ORPHEUS_VOICES = tuple(
    (v, "en") for v in ("tara", "leah", "jess", "mia", "zoe", "leo", "dan", "zac"))


SPECS: tuple[EngineSpec, ...] = (
    EngineSpec(
        id="kokoro", name="Kokoro", engine="kokoro",
        voices_from="builtin", voices=_KOKORO_VOICES,
        langs=("it", "en", "fr", "es", "pt", "ja", "zh", "hi"),
        model="kokoro", note="in-process, il piu' veloce", realtime=6.9),
    EngineSpec(
        id="piper", name="Piper", engine="piper", voices_from="piper",
        langs=(), model="piper",
        note="un modello .onnx per voce, copre le lingue assenti "
             "da Kokoro (es. ungherese)", realtime=5.0),
    EngineSpec(
        id="xtts", name="XTTS v2", engine="xtts", voices_from="cloned",
        langs=("it", "en", "fr", "es", "ru", "de", "pt", "pl", "tr", "nl",
               "cs", "ar", "zh", "ja", "ko", "hu", "hi"),
        venv="xtts", helper="xtts_tts_helper.py", model="xtts-v2",
        note="Coqui, 17 lingue incluso l'ungherese, cloning zero-shot",
        realtime=3.3, streaming=True),
    EngineSpec(
        id="qwen3tts", name="Qwen3-TTS", engine="qwen3tts",
        voices_from="cloned",
        langs=("it", "en", "fr", "de", "es", "pt", "ru", "ja", "ko", "zh"),
        # Venv condiviso con Dia: stesso torch cu128; transformers fissato a
        # 5.15.1, che va bene a entrambi (verificato).
        venv="dia", helper="qwen3tts_tts_helper.py",
        model="qwen3tts-{size}",
        note="Alibaba Qwen: cloning zero-shot + 9 voci preimpostate, streaming "
             "(primo audio ~0,25 s), modelli 0.6B / 1.7B",
        realtime=3.7, streaming=True,
        cfg_env={"QWEN3TTS_SIZE": "qwen3tts_size"}),
    EngineSpec(
        id="orpheus", name="Orpheus 3B", engine="orpheus",
        voices_from="builtin", voices=_ORPHEUS_VOICES, langs=("en",),
        venv="orpheus", helper="orpheus_tts_helper.py", model="orpheus-3b",
        note="tag di espressivita' (<laugh>, <sigh>...) — solo inglese",
        realtime=1.0),
    EngineSpec(
        id="dia", name="Dia 1.6B", engine="dia", voices_from="cloned",
        langs=("en",),
        venv="dia", helper="dia_tts_helper.py", model="dia-1.6b",
        note="dialogo con marcatori non verbali — solo inglese",
        realtime=0.5),
    EngineSpec(
        id="zonos3", name="ZONOS3-Mini (light)", engine="zonos3", voices_from="zonos3",
        langs=("it", "en", "fr", "es", "de", "pt", "nl", "pl", "ru", "sv", "tr", "uk", "cs", "da", "fi", "el", "hu",
               "no", "ro", "sk", "bg", "zh", "ja", "ko", "ar", "he", "vi", "id", "th", "tl", "ms", "ka", "hi",
               "bn", "ta", "te", "mr", "gu", "kn", "ml", "pa", "or", "ur"),
        venv="zonos3", helper="zonos3_tts_helper.py", model="zonos3-mini",
        note="43 lingue con l'ungherese, voci da disegnare e clonare con l'impronta del parlante, emozioni e modo di parlare per frase; decodificatore leggero",
        realtime=25.0, streaming=True, extra_env={"ZONOS3_DECODER": "light"},
        cfg_env={"ZONOS3_RATE": "zonos3_rate", "ZONOS3_SPEED": "zonos3_speed"}),
    EngineSpec(
        id="zonos3full", name="ZONOS3-Mini (complete)", engine="zonos3full", voices_from="zonos3",
        langs=("it", "en", "fr", "es", "de", "pt", "nl", "pl", "ru", "sv", "tr", "uk", "cs", "da", "fi", "el", "hu",
               "no", "ro", "sk", "bg", "zh", "ja", "ko", "ar", "he", "vi", "id", "th", "tl", "ms", "ka", "hi",
               "bn", "ta", "te", "mr", "gu", "kn", "ml", "pa", "or", "ur"),
        venv="zonos3", helper="zonos3_tts_helper.py", model="zonos3-mini-full",
        note="come la leggera, con il decodificatore grande e la clonazione da registrazione",
        realtime=25.0, streaming=True, extra_env={"ZONOS3_DECODER": "full"},
        cfg_env={"ZONOS3_RATE": "zonos3_rate", "ZONOS3_SPEED": "zonos3_speed"}),
    EngineSpec(
        id="cloud", name="Cloud", engine="cloud", voices_from="cloud", langs=(),
        note="la voce di un provider nel cloud (Qwen Cloud o compatibile OpenAI): il testo parlato va al provider"),
)

_BY_ID = {s.id: s for s in SPECS}


def spec(engine_id: str) -> EngineSpec | None:
    return _BY_ID.get((engine_id or "").strip().lower())


# The engines a voice can be cloned with, as Settings > Voice offers them; XTTS and Qwen3-TTS keep the sample in the cloning folder,
# ZONOS3-Mini makes a voice of its own from it.
CLONE_ENGINES = ("xtts", "qwen3tts", "zonos3", "zonos3full")
SAMPLE_ENGINES = ("xtts", "qwen3tts")


def clone_engine(cfg) -> str:
    """The engine chosen in Settings > Voice to clone a voice with; XTTS v2 until one is chosen."""
    chosen = (getattr(cfg, "clone_engine", "") or "").strip().lower()
    return chosen if chosen in CLONE_ENGINES else "xtts"


def sample_engine(cfg) -> str:
    """The engine that speaks a voice kept as a sample in the cloning folder: the chosen one when it reads that folder, else XTTS v2."""
    chosen = clone_engine(cfg)
    return chosen if chosen in SAMPLE_ENGINES else "xtts"


def model_id(cfg, s: EngineSpec) -> str:
    """Id del modello vocale che il motore carica ("" se non ne ha uno)."""
    size = (getattr(cfg, "qwen3tts_size", "") or "0.6B").strip().lower()
    return s.model.format(size=size)


def modello_mancante(cfg, s: EngineSpec) -> str:
    """Perche' il modello del motore non e' nella cartella dei modelli, a parole
    semplici; "" se c'e'."""
    mid = model_id(cfg, s)
    return models_store.reason(mid) if mid else ""


def venv_root(cfg) -> str:
    return (getattr(cfg, "tts_venvs_dir", "") or "").strip() or engines_dir()


PARTIAL = ".installing"      # beside an environment's folder while its install job runs (serve/voice_engines_jobs.py)


def env_installing(cfg, name: str) -> bool:
    """True while the install job of the environment `name` is running: its python.exe may exist before its packages do."""
    return os.path.exists(os.path.join(venv_root(cfg), name + PARTIAL))


def wait_env_installed(cfg, name: str, say=lambda text: None, limit_s: float = 7200.0, poll_s: float = 2.0) -> None:
    """Waits for the install job of the environment `name` to end; `say` is told once that it is waiting."""
    import time
    if not env_installing(cfg, name):
        return
    say("ambiente in installazione")
    end = time.monotonic() + limit_s
    while env_installing(cfg, name):
        if time.monotonic() > end:
            raise RuntimeError(f"the environment {name} is still being installed after {int(limit_s)} s")
        time.sleep(poll_s)


def native_ready(s: EngineSpec) -> bool:
    """True when the engine's compiled part is there (or it needs none): serve/engine_needs.py."""
    try:
        from serve import engine_needs
    except ImportError:                              # the voice service alone, without the server's package: nothing to check
        return True
    return engine_needs.built(s.venv)


def native_missing(s: EngineSpec) -> str:
    """What stops the engine from speaking, in words ("" when nothing does): the compiled program, and the tools this PC lacks to make it."""
    try:
        from serve import engine_needs
    except ImportError:
        return ""
    if not s.venv or engine_needs.built(s.venv):
        return ""
    lacking = engine_needs.missing(s.venv)
    return f"{s.name} is not installed: its native program is not built" + (f" and this PC lacks: {', '.join(lacking)}" if lacking else "; install it from Models > Voice Service")


def venv_python(cfg, s: EngineSpec) -> str:
    """Python del venv del motore ("" se il motore non ne usa uno)."""
    if not s.venv:
        return ""
    return os.path.join(venv_root(cfg), s.venv, "Scripts", "python.exe")


def helper_path(s: EngineSpec) -> str:
    return os.path.join(os.path.dirname(__file__), s.helper) if s.helper else ""


def disponibile(cfg, s: EngineSpec, router=None) -> bool:
    """Disponibilita' REALE: il motore puo' sintetizzare adesso?

    Piper lo sa il router (ha le sue voci in una cartella); per gli altri serve il
    modello nella cartella dei modelli e, per i motori pesanti, il venv e
    l'helper su disco.
    """
    if s.id == "piper":
        return bool(router is not None and router.piper_available)
    if s.id == "cloud":
        from .. import cloud_speech
        return cloud_speech.available(getattr(cfg, "cloud_tts_provider", ""), "tts")
    if modello_mancante(cfg, s):
        return False
    if s.id == "kokoro":
        return True
    py = venv_python(cfg, s)
    return bool(py and os.path.isfile(py) and os.path.isfile(helper_path(s)) and not env_installing(cfg, s.venv))


def voci(cfg, s: EngineSpec, router=None) -> list[dict]:
    """Voci offerte dal motore, nella forma {voice, lang, language}. Nessuna se il motore non ha il suo programma nativo: una voce che non puo' parlare non si offre."""
    if s.venv and not native_ready(s):
        return []
    if s.voices_from == "builtin":
        return [{"voice": v, "lang": lg, "language": lg} for v, lg in s.voices]
    if s.voices_from == "cloud":
        from .. import cloud_speech
        return [{"voice": v, "lang": lg, "language": lg} for v, lg in cloud_speech.voices(getattr(cfg, "cloud_tts_provider", ""))]
    if s.voices_from == "piper":
        nomi = router.piper_voices() if router is not None else []
        # Il nome del modello Piper porta la lingua: hu_HU-anna-medium -> hu
        return [{"voice": n, "lang": n.split("_")[0] if "_" in n else "",
                 "language": n} for n in nomi]
    if s.voices_from == "cloned":
        nomi = _voci_clonate(router)
        # Le voci clonate non hanno una lingua propria: il motore le rende in
        # tutte quelle che dichiara di supportare.
        out = [{"voice": n, "lang": "", "language": "clonata"} for n in nomi]
        # XTTS porta anche 58 speaker DI SERIE, ognuno multilingua: sono
        # utilizzabili senza registrare campioni e non perdono il timbro
        # cambiando lingua. Restavano invisibili perché il catalogo guardava
        # solo la cartella dei cloni.
        if s.id == "xtts":
            out += [{"voice": n, "lang": "", "language": "integrata"}
                    for n in _xtts_speakers(router)]
        # Qwen3-TTS: le voci del modello CustomVoice accanto ai cloni (che usano
        # il modello Base): l'helper sceglie il modello dalla voce.
        if s.id == "qwen3tts":
            out += [{"voice": v, "lang": lg, "language": "preimpostata"}
                    for v, lg in _QWEN3_PRESET]
        return out
    if s.voices_from == "zonos3":
        return zonos3_voci()
    return []


def zonos3_voci(base: str | None = None) -> list[dict]:
    """ZONOS3-Mini's voices: the model's own (with their language) and the person's, saved in <models folder>/tts/zonos3-voices."""
    from . import zonos3_voices as zv
    root = models_store.root() if base is None else base
    own = zv.own_voices(zv.own_dir(root))
    out = [{"voice": v["name"], "lang": v["lang"], "language": "disegnata" if v["kind"] == "design" else "clonata", "own": True}
           for v in own.values()]
    out += [{"voice": n, "lang": v["lang"], "language": "integrata", "gender": v["gender"], "style": v["style"]}
            for n, v in zv.default_voices(models_store.folder("tts", "zonos3-mini", root)).items() if n not in own]
    return out


_xtts_cache: list[str] | None = None


def _xtts_speakers(router) -> list[str]:
    """Nomi dei 58 speaker di serie di XTTS, letti da `speakers_xtts.pth` nella
    cartella del modello.

    Si legge il file direttamente invece di avviare l'helper: caricare XTTS
    per un elenco costerebbe gigabyte e decine di secondi. Memoizzato: il file
    non cambia mai."""
    global _xtts_cache
    if _xtts_cache is not None:
        return _xtts_cache
    _xtts_cache = []
    where = models_store.folder("tts", "xtts-v2")
    p = os.path.join(where, "speakers_xtts.pth") if where else ""
    if not p or not os.path.isfile(p):
        return _xtts_cache
    try:
        import torch
        # solo tensori e dizionari: un file con altri oggetti è rifiutato, mai eseguito come pickle
        dati = torch.load(p, map_location="cpu", weights_only=True) or {}
        _xtts_cache = sorted(str(k) for k in dati)
        log.info("XTTS: %d speaker integrati nel catalogo", len(_xtts_cache))
    except Exception as e:  # noqa: BLE001 - restano le sole voci clonate
        log.warning("XTTS: speaker integrati non letti: %s", e)
    return _xtts_cache


def _voci_clonate(router) -> list[str]:
    if router is None:
        return []
    d = models_store.voices_dir()
    if not d or not os.path.isdir(d):
        return []
    esti = (".wav", ".mp3", ".flac", ".ogg")
    nomi = {os.path.splitext(f)[0] for f in os.listdir(d)
            if f.lower().endswith(esti)}
    return sorted(nomi)


def elenca(cfg, router=None, disponibile_fn=None, con_voci: bool = True) -> list[dict]:
    """Catalogo completo per la GUI: un elemento per motore, con voci e stato.

    `disponibile_fn(spec) -> bool` sostituisce il calcolo della disponibilita'
    (serve a chi non ha un router: vedi `engines.catalogo_motori`); `con_voci=False`
    salta le voci (XTTS leggerebbe i suoi speaker con torch)."""
    out = []
    for s in SPECS:
        ok = disponibile_fn(s) if disponibile_fn is not None else disponibile(cfg, s, router)
        out.append({
            "id": s.id,
            "name": s.name,
            "engine": s.engine,
            "is_downloaded": ok,
            # `is_cloning` resta per compatibilita' con la GUI storica: vuol
            # dire "motore a voci clonate" (prima significava "in download").
            "is_cloning": s.voices_from == "cloned",
            "voices_from": s.voices_from,
            "langs": list(s.langs),
            "note": s.note,
            "realtime": s.realtime,
            "streaming": s.streaming,
            "voices": voci(cfg, s, router) if (ok and con_voci) else [],
            "model": model_id(cfg, s),
            "reason": "" if ok else (modello_mancante(cfg, s) or "the Python environment of this engine is missing"),
        })
    return out

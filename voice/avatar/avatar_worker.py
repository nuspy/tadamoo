"""The avatar worker: a process of its own (MuseTalk, in its own Python environment) that shows a person and, on request, speaks with lip sync.

The client (callbridge/avatar_client.py) starts it with the environment below and talks to it in JSON lines on stdin and stdout.

Environment: MUSETALK_MODELS (the weights folder, `<models folder>/avatar/musetalk-v15`; required), AVATAR_CODE_DIR (the MuseTalk code),
AVATAR_STATE_DIR (preparation statistics), AVATAR_FPS, AVATAR_OUTPUT_HEIGHT, AVATAR_AUDIO_DEVICE. The worker is started offline and refuses
every download: a weight that is not in the folder is an error that names the file.

Commands on stdin:
  {"cmd": "persona", "dir": "<avatar folder>", "clip": "<file name, optional>"}   load an avatar: pick a clip (random when none is named),
      prepare it (cached under <dir>/prepared) and loop it as the idle picture.
  {"cmd": "prepare", "dir": "<avatar folder>", "clip": "<file name>", "id": "<job>"}   prepare one clip and nothing else.
  {"cmd": "cancel", "id": "<job>"}   stop that preparation (handled at once, even before it has started; the files of that clip are removed).
  {"cmd": "speak", "wav": "<path>", "mute": false}   lip sync for the audio; mute plays no sound here.
  {"cmd": "interrupt", "svuota": false}   cut the sentence that is playing (and the queued ones with svuota).
  {"cmd": "frames", "on": true, "port": N}   send every frame, as I420 with the AVI4 header, to the client's frame server on 127.0.0.1:N.
  {"cmd": "stream", "on": true, "port": N}   the same toward the phone gateway.
  {"cmd": "quit"}
Events on stdout: ready, progress {job, phase, done, total, percent, eta_s}, persona_ready {clip, frames}, prepared {id, clip, frames},
prepare_failed {id, message}, cancelled {id}, speaking, playing {preparazione_s}, interrupted, idle, stream, frames, error {message}.
"""
from __future__ import annotations

import os as _os

# Prima di qualunque import di torch: la memoria che torch libera torna subito
# al sistema invece di restare committata (vedi call-bridge/callbridge/memoria.py).
_os.environ.setdefault("MIMALLOC_PURGE_DELAY", "0")

import copy
import glob
import json
import os
import pickle
import queue
import random
import shutil
import struct
import sys
import threading
import time

import cv2
import numpy as np

def log(*a) -> None:
    print("[avatar_worker]", *a, file=sys.stderr, flush=True)


def emit(event: str, **kw) -> None:
    print(json.dumps({"event": event, **kw}), flush=True)


import torch
import torch.utils.model_zoo

# Nothing is fetched: a library that asks for a URL gets an error that names it.
def _no_download(url, *args, **kwargs):
    raise RuntimeError(f"download refused, the worker is offline: {url}")


torch.hub.load_state_dict_from_url = _no_download
torch.utils.model_zoo.load_url = _no_download

# torch >= 2.6 ha weights_only=True di default in torch.load: i checkpoint di
# MuseTalk (unet/dwpose/bisenet) sono in formati legacy e verrebbero rifiutati.
# Sono pesi locali scaricati dai repo ufficiali (fidati): ripristiniamo il
# comportamento pre-2.6 SOLO in questo worker.
_torch_load = torch.load


def _load_trusted(*args, **kwargs):
    kwargs.setdefault("weights_only", False)
    return _torch_load(*args, **kwargs)


torch.load = _load_trusted

# Leve di prestazione, gratuite e senza effetti sulla qualita' (misurate su
# RTX 5090, batch UNet+VAE ripetuto 12 volte, GPU libera):
#   BATCH_SIZE   2       4       6       8      12      16
#   prima     64,9ms  71,2ms  84,5ms  95,9ms 121,2ms 144,1ms
#   dopo      51,3ms  66,5ms  77,4ms  86,0ms 110,8ms 136,4ms
#   guadagno   -21%    -6,5%   -8,4%  -10,4%   -8,5%   -5,3%
# VRAM identica (1807 MB di pesi in fp16, invariata).
# - cudnn.benchmark: l'UNet gira SEMPRE sulla stessa shape (BATCH_SIZE fisso),
#   quindi l'autotune cuDNN sceglie l'algoritmo una volta e lo riusa. E' il caso
#   in cui benchmark=True conviene sempre; con shape variabili farebbe il
#   contrario (riautotune a ogni shape nuova).
# - TF32: matmul/conv in tensor-core a 19 bit di mantissa. Su pesi fp16 la
#   perdita e' sotto il rumore di quantizzazione del modello.
if torch.cuda.is_available():
    torch.backends.cudnn.benchmark = True
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True

# Fotogrammi al secondo generati. E' la leva piu' diretta sul carico GPU
# dell'avatar: il lavoro di UNet/VAE e' proporzionale al numero di fotogrammi,
# quindi scendere da 25 a 16 toglie il 36% del calcolo. Per una testa che parla
# 16 fps restano fluidi — il cinema ne usa 24 e i primi film muti 16.
#
# L'allineamento audio-labiale non si rompe: `get_whisper_chunk` riceve `fps` e
# ricampiona le feature di conseguenza, quindi ogni fotogramma copre la fetta
# di audio giusta. E il ritmo della riproduzione lo detta `frame_period` qui
# sotto, ancorato all'orologio: meno fotogrammi al secondo, non un video piu'
# lento. La traccia WebRTC del gateway non deve combaciare — pubblica a
# cadenza sua l'ultimo fotogramma disponibile.
FPS = int(os.environ.get("AVATAR_FPS") or 25)
# Altezza dei frame generati. 480p e' la risoluzione con cui l'avatar viaggia
# verso l'app: generare gia' a questa misura evita di fondere e trasportare
# fotogrammi a piena risoluzione per poi ridurli. 0 = nessun ridimensionamento.
OUTPUT_HEIGHT = int(os.environ.get("AVATAR_OUTPUT_HEIGHT", "480") or 0)
EXTRA_MARGIN = 10
PARSING_MODE = "jaw"
# Frame generati per passata sulla GPU. Governa la LATENZA della prima battuta:
# il consumatore non parte finche' il primo blocco non e' completo, quindi il
# ritardo e' il tempo di calcolo di UN batch, non BATCH_SIZE/FPS.
# Misure (RTX 5090, con le leve qui sopra attive):
#   BATCH_SIZE    2       4       6       8      12
#   latenza    54,9ms  72,8ms  76,8ms  89,7ms 114,9ms
#   picco GPU   266MB   522MB   778MB  1035MB  1547MB   (oltre i pesi)
#   throughput  36fps   55fps   78fps   89fps  104fps   (servono 25: FPS)
# 4 e' il punto giusto: PICCO DIMEZZATO rispetto a 8 (522 contro 1035 MB
# oltre i pesi) e latenza pure piu' bassa, tenendo comunque 2,2x il tempo
# reale di margine. Il picco conta piu' del throughput: e' la memoria che il
# worker chiede mentre elabora, ed e' quella che spinge il driver a sfrattare
# in shared una fetta del modello LLM (con crollo da 114 a 10 token/s,
# misurato). Sotto 4 il margine sul tempo reale si assottiglia troppo.
#
# Quel margine c'e' su una scheda grande. Su una RTX 4090 da portatile (76 SM) 4 da' 22 fps, sotto il tempo reale, e 8 ne da' 32 (174 e 247 ms a
# blocco): il costo e' quasi tutto il lancio dei kernel, uguale per 4 e per 8 fotogrammi. Sotto i 160 SM si va quindi a 8. AVATAR_BATCH decide a mano.
def _batch_size() -> int:
    wanted = os.environ.get("AVATAR_BATCH", "")
    if wanted.isdigit() and int(wanted) > 0:
        return int(wanted)
    if not torch.cuda.is_available():
        return 4
    return 4 if torch.cuda.get_device_properties(0).multi_processor_count >= 160 else 8


BATCH_SIZE = _batch_size()


def _limita_altezza(frame, altezza: int):
    """Riduce il frame a `altezza` px mantenendo le proporzioni (mai ingrandisce).

    La larghezza viene portata a un numero PARI: i codec video (H.264 in
    particolare, quello di WebRTC) rifiutano dimensioni dispari."""
    if not altezza:
        return frame
    h, w = frame.shape[:2]
    if h <= altezza:
        return frame
    nw = int(round(w * altezza / h))
    nw += nw % 2
    return cv2.resize(frame, (nw, altezza), interpolation=cv2.INTER_AREA)


HERE = os.path.dirname(os.path.abspath(__file__))
CODE_DIR = os.environ.get("AVATAR_CODE_DIR") or os.path.join(HERE, "musetalk")
MODELS_DIR = os.environ.get("MUSETALK_MODELS", "")
STATE_DIR = os.environ.get("AVATAR_STATE_DIR") or os.path.join(HERE, "state")
if not (MODELS_DIR and os.path.isdir(MODELS_DIR) and os.path.isdir(CODE_DIR)):
    emit("error", message=f"the avatar worker needs MUSETALK_MODELS and AVATAR_CODE_DIR to be folders (got {MODELS_DIR!r}, {CODE_DIR!r})")
    raise SystemExit(2)
sys.path.insert(0, CODE_DIR)
os.chdir(CODE_DIR)                  # the DWPose config is read relative to the code

# DWPose/scipy importati SUBITO, prima di transformers/Engine: importarli
# lazy dentro prepare_clip deadlocka il loader DLL di Windows (scipy
# _fitpack resta appeso in create_module col processo gia' pieno di thread
# — diagnosticato con py-spy). Costa ~1 min in piu' all'avvio del worker,
# ma la preparazione diventa affidabile.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import preload                                                      # noqa: E402
preload.load()
from musetalk.utils.preprocessing import get_landmark_and_bbox     # noqa: E402

from musetalk.utils.audio_processor import AudioProcessor          # noqa: E402
from musetalk.utils.blending import (                              # noqa: E402
    get_image_blending, get_image_prepare_material)
from musetalk.utils.face_parsing import FaceParsing                # noqa: E402
from musetalk.utils.utils import datagen, load_all_model           # noqa: E402


# ---------------------------------------------------------------------------
#  Progress + ETA della preparazione clip
# ---------------------------------------------------------------------------
STATS_PATH = os.path.join(STATE_DIR, "prepare-stats.json")

# Ids of the jobs the person cancelled, set by the stdin reader; the preparation looks at its own at every step. A cancel that arrives before the
# job starts still stops it.
_cancelled: set = set()
_job: list = [""]


def _is_cancelled() -> bool:
    return _job[0] in _cancelled


class PrepareCancelled(Exception):
    """The person cancelled the preparation that was running."""



class PrepProgress:
    """Emette eventi {"event":"progress", phase, done, total, percent, eta_s}
    (throttled a 2/s) e mantiene le statistiche di velocita' per fase
    (sec/frame, EMA) in prepare-stats.json: l'ETA usa la velocita' LIVE della
    fase corrente e le statistiche storiche per le fasi future."""

    PHASES = ("extract", "landmark", "latents", "masks")

    def __init__(self) -> None:
        self.stats: dict = {}
        try:
            with open(STATS_PATH, encoding="utf-8") as f:
                self.stats = json.load(f)
        except (OSError, json.JSONDecodeError):
            self.stats = {}
        self.totals: dict[str, int] = {}
        self.phase: str | None = None
        self.done = 0
        self.total = 1
        self._t0 = 0.0
        self._last_emit = 0.0

    def set_totals(self, n_frames: int) -> None:
        n = max(1, n_frames)
        self.totals = {"extract": n, "landmark": n,
                       "latents": n, "masks": 2 * n}

    def begin(self, phase: str, total: int) -> None:
        if _is_cancelled():
            raise PrepareCancelled()
        self.phase = phase
        self.total = max(1, total)
        self.totals[phase] = self.total
        self.done = 0
        self._t0 = time.monotonic()
        self._last_emit = 0.0
        self._emit(force=True)

    def step(self, done: int) -> None:
        if _is_cancelled():
            raise PrepareCancelled()
        self.done = done
        self._emit()

    def end(self) -> None:
        if self.phase is None:
            return
        elapsed = time.monotonic() - self._t0
        if self.done > 0 and elapsed > 0:
            spf = elapsed / self.done
            cur = self.stats.get(self.phase) or {}
            old = cur.get("spf")
            cur["spf"] = spf if old is None else round(0.7 * old + 0.3 * spf, 5)
            cur["n"] = int(cur.get("n", 0)) + 1
            self.stats[self.phase] = cur
            try:
                os.makedirs(os.path.dirname(STATS_PATH), exist_ok=True)
                with open(STATS_PATH, "w", encoding="utf-8") as f:
                    json.dump(self.stats, f, indent=2)
            except OSError as e:  # noqa: BLE001
                log(f"stats di preparazione non salvate: {e}")
        self.done = self.total
        self._emit(force=True)
        self.phase = None

    def _eta_s(self) -> float | None:
        if self.phase is None:
            return None
        elapsed = time.monotonic() - self._t0
        spf_live = (elapsed / self.done) if self.done > 3 else None
        spf_cur = spf_live or (self.stats.get(self.phase) or {}).get("spf")
        if spf_cur is None:
            return None
        eta = (self.total - self.done) * spf_cur
        after = False
        for ph in self.PHASES:
            if ph == self.phase:
                after = True
                continue
            if not after:
                continue
            spf = (self.stats.get(ph) or {}).get("spf")
            tot = self.totals.get(ph)
            if spf is not None and tot:
                eta += spf * tot
        return eta

    def _emit(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit < 0.5:
            return
        self._last_emit = now
        eta = self._eta_s()
        emit("progress", job=_job[0], phase=self.phase, done=self.done, total=self.total,
             percent=round(100.0 * self.done / max(1, self.total), 1),
             eta_s=round(eta, 1) if eta is not None else None)


# ---------------------------------------------------------------------------
#  Frame output: the frames leave the worker over local sockets as I420. The client
#  (the preview, the virtual camera, the gateway's video) and the phone gateway each
#  listen on a port of their own; this process opens no window and no camera.
# ---------------------------------------------------------------------------
#: Frame header; it must match `_MAGIC` / `_INTESTAZIONE` in callbridge/avatar_webrtc.py and avatar_client.py.
_MAGIC = b"AVI4"
_INTESTAZIONE = struct.Struct("<4sII")


class _RemoteSink:
    """Frames to one consumer over a local TCP socket. Nothing is queued: a slow consumer loses frames, because an old frame is of no use."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._sock = None
        self._lock = threading.Lock()
        self.attivo = False

    def collega(self, porta: int) -> None:
        if not porta:
            log(f"{self.name}: no port given")
            return
        import socket
        self.stacca()
        try:
            s = socket.create_connection(("127.0.0.1", int(porta)), timeout=3)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self._lock:
                self._sock = s
                self.attivo = True
            log(f"{self.name}: frames go to port {porta}")
        except OSError as e:
            log(f"{self.name}: not connected: {e}")

    def stacca(self) -> None:
        with self._lock:
            was = self._sock is not None
            self.attivo = False
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None
        if was:
            log(f"{self.name}: closed")

    def push(self, w: int, h: int, yuv: bytes) -> None:
        with self._lock:
            s = self._sock
        if s is None:
            return
        try:
            s.sendall(_INTESTAZIONE.pack(_MAGIC, w, h) + yuv)
        except OSError:
            self.stacca()


_frames_sink = _RemoteSink("frames")        # the client
_remote_sink = _RemoteSink("stream")        # the phone gateway


class VideoSink:
    """Hands each frame to the sinks that are connected; with none connected a frame costs nothing."""

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height

    def send(self, frame_bgr: np.ndarray) -> None:
        if not (_frames_sink.attivo or _remote_sink.attivo):
            return
        h, w = frame_bgr.shape[:2]
        w, h = w - (w % 2), h - (h % 2)          # I420 needs even sides: one pixel is cut rather than the frame refused
        if (h, w) != frame_bgr.shape[:2]:
            frame_bgr = frame_bgr[:h, :w]
        yuv = cv2.cvtColor(np.ascontiguousarray(frame_bgr), cv2.COLOR_BGR2YUV_I420).tobytes()
        _frames_sink.push(w, h, yuv)
        _remote_sink.push(w, h, yuv)

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------
#  Materiale per-clip (preparazione MuseTalk, con cache su disco)
# ---------------------------------------------------------------------------
class ClipMaterial:
    """Frame del loop + coordinate + latenti VAE + maschere di blending."""

    def __init__(self, frames, coords, latents, masks, mask_boxes) -> None:
        self.frames = frames
        self.coords = coords
        self.latents = latents
        self.masks = masks
        self.mask_boxes = mask_boxes

    def __len__(self) -> int:
        return len(self.frames)


class Engine:
    def __init__(self) -> None:
        _t = time.perf_counter

        def _lap(msg, t0):
            log(f"[timing] {msg}: {time.perf_counter() - t0:.2f}s")
            return time.perf_counter()

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        log(f"carico i modelli MuseTalk su {self.device}...")
        t = _t()
        # Primo tocco della GPU: inizializza il contesto CUDA (spesso vari secondi).
        if self.device.type == "cuda":
            torch.zeros(1, device=self.device)
            torch.cuda.synchronize()
            t = _lap("init contesto CUDA", t)
        self.vae, self.unet, self.pe = load_all_model(
            unet_model_path=os.path.join(MODELS_DIR, "musetalkV15", "unet.pth"),
            vae_type=os.path.join(MODELS_DIR, "sd-vae"),
            unet_config=os.path.join(MODELS_DIR, "musetalkV15", "musetalk.json"),
            device=self.device,
            # UNet direttamente in VRAM in fp16, dal file mappato: niente copia
            # fp32 da 3,4 GB in RAM (vedi musetalk/models/unet.py).
            dtype=torch.float16 if self.device.type == "cuda" else None,
        )
        t = _lap("load_all_model (unet+vae+pe da disco)", t)
        if self.device.type == "cuda":                                         # half precision is for the GPU: on a CPU the models stay float32
            self.pe, self.vae.vae, self.unet.model = self.pe.half(), self.vae.vae.half(), self.unet.model.half()
        self.pe = self.pe.to(self.device)
        self.vae.vae = self.vae.vae.to(self.device)
        self.unet.model = self.unet.model.to(self.device)
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        t = _lap("half() + to(device) (unet+vae+pe)", t)
        self.timesteps = torch.tensor([0], device=self.device)
        self.weight_dtype = self.unet.model.dtype

        from transformers import WhisperModel
        self.audio_processor = AudioProcessor(feature_extractor_path=os.path.join(MODELS_DIR, "whisper"))
        t = _lap("AudioProcessor (whisper feature extractor)", t)
        self.whisper = (WhisperModel.from_pretrained(os.path.join(MODELS_DIR, "whisper"), local_files_only=True)
                        .to(device=self.device, dtype=self.weight_dtype).eval())
        self.whisper.requires_grad_(False)
        if self.device.type == "cuda":
            torch.cuda.synchronize()
        t = _lap("WhisperModel.from_pretrained + to(device)", t)
        self.fp = FaceParsing(left_cheek_width=90, right_cheek_width=90)
        t = _lap("FaceParsing init", t)
        # Fine caricamento: i residui CPU (checkpoint, state dict) tornano al
        # sistema subito, non al prossimo giro dell'allocatore.
        import gc
        gc.collect()
        if self.device.type == "cuda":
            torch.cuda.empty_cache()
        log("modelli pronti")

    # --- preparazione di un clip (una tantum, cache su disco) -------------
    def _modelli_prep(self, su_gpu: bool) -> None:
        """Sposta fra GPU e CPU i modelli che servono SOLO a preparare un clip.

        DWPose gira sul processore (musetalk/utils/dwpose_onnx.py) e non occupa
        VRAM. FaceParsing (96 MB) ci entra perche' l'Engine lo istanzia nel
        costruttore. Ma serve soltanto in `prepare_clip`: durante il parlato girano solo pe/unet/vae
        e whisper. Con il clip in cache — il caso NORMALE — restavano in
        memoria senza fare nulla. Qui si parcheggiano su CPU e si riportano su
        GPU solo per la preparazione.

        Non si scaricano e basta perche' l'import deve restare dov'e' (in cima
        al modulo: importarlo tardi deadlocka il loader DLL di Windows, vedi
        la nota sugli import).
        """
        dev = self.device if su_gpu else torch.device("cpu")
        try:
            if getattr(self, "fp", None) is not None and getattr(self.fp, "net", None) is not None:
                self.fp.net.to(dev)
        except Exception as e:  # noqa: BLE001
            log(f"[vram] face-parsing non spostabile: {e}")
        if not su_gpu and self.device.type == "cuda":
            torch.cuda.empty_cache()

    def prepare_clip(self, clip_path: str, cache_dir: str) -> ClipMaterial:
        try:
            return self._prepare_clip(clip_path, cache_dir)
        except BaseException:
            self._modelli_prep(su_gpu=False)         # a failed or cancelled preparation gives the VRAM back too
            raise

    def _prepare_clip(self, clip_path: str, cache_dir: str) -> ClipMaterial:
        latents_p = os.path.join(cache_dir, "latents.pt")
        coords_p = os.path.join(cache_dir, "coords.pkl")
        masks_p = os.path.join(cache_dir, "mask_boxes.pkl")
        frames_d = os.path.join(cache_dir, "frames")
        masks_d = os.path.join(cache_dir, "masks")

        if os.path.isfile(latents_p):
            log(f"cache trovata: {cache_dir}")
            # Clip gia' pronto: i modelli di preparazione non servono.
            self._modelli_prep(su_gpu=False)
            frames = self._read_dir(frames_d)
            masks = self._read_dir(masks_d)
            with open(coords_p, "rb") as f:
                coords = pickle.load(f)
            with open(masks_p, "rb") as f:
                mask_boxes = pickle.load(f)
            latents = torch.load(latents_p)
            return ClipMaterial(frames, coords, latents, masks, mask_boxes)

        log(f"preparazione clip {clip_path} (prima volta: alcuni minuti)...")
        # Serve preparare davvero: i modelli tornano su GPU.
        self._modelli_prep(su_gpu=True)
        shutil.rmtree(cache_dir, ignore_errors=True)
        os.makedirs(frames_d, exist_ok=True)
        os.makedirs(masks_d, exist_ok=True)
        prog = PrepProgress()

        tmp_frames = os.path.join(cache_dir, "src_frames")
        os.makedirs(tmp_frames, exist_ok=True)
        cap = cv2.VideoCapture(clip_path)
        # Totale stimato dal contenitore (puo' essere impreciso: corretto a
        # fine estrazione col conteggio reale).
        total_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
        prog.set_totals(total_est)
        prog.begin("extract", total_est)
        n = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            # Ridimensionamento QUI, una volta sola: da qui in poi landmark,
            # blending e trasporto lavorano tutti sulla risoluzione ridotta.
            # Ridurre a valle costerebbe un resize per ogni fotogramma, 25 volte
            # al secondo, su frame che nel frattempo sono stati fusi a piena
            # risoluzione. La bocca la genera comunque un crop 256x256, quindi
            # scendere a 480p non toglie dettaglio dove conta.
            frame = _limita_altezza(frame, OUTPUT_HEIGHT)
            cv2.imwrite(f"{tmp_frames}/{n:08d}.png", frame)
            n += 1
            prog.step(n)
        cap.release()
        if n == 0:
            raise RuntimeError(f"clip illeggibile: {clip_path}")
        prog.total = n
        prog.set_totals(n)
        prog.end()

        # Landmark a blocchi: get_landmark_and_bbox elabora frame per frame
        # (nessuna dipendenza cross-frame), quindi il chunking e' equivalente
        # e permette progress reale + meno RAM (niente clip intero in memoria).
        img_list = sorted(glob.glob(os.path.join(tmp_frames, "*.png")))
        prog.begin("landmark", len(img_list))
        coord_list, frame_list = [], []
        chunk = 25
        for off in range(0, len(img_list), chunk):
            cl, fl = get_landmark_and_bbox(img_list[off:off + chunk], 0)
            coord_list += cl
            frame_list += fl
            prog.step(min(off + chunk, len(img_list)))
        prog.end()

        prog.begin("latents", len(coord_list))
        latents_list = []
        placeholder = (0.0, 0.0, 0.0, 0.0)
        for i, (bbox, frame) in enumerate(zip(coord_list, frame_list)):
            prog.step(i + 1)
            if bbox == placeholder:
                continue
            x1, y1, x2, y2 = bbox
            y2 = min(y2 + EXTRA_MARGIN, frame.shape[0])
            coord_list[i] = [x1, y1, x2, y2]
            crop = cv2.resize(frame[y1:y2, x1:x2], (256, 256),
                              interpolation=cv2.INTER_LANCZOS4)
            latents_list.append(self.vae.get_latents_for_unet(crop))
        prog.end()

        # Ciclo avanti+indietro (loop senza scatto al riavvolgimento).
        frames = frame_list + frame_list[::-1]
        coords = coord_list + coord_list[::-1]
        latents = latents_list + latents_list[::-1]

        prog.begin("masks", len(frames))
        masks, mask_boxes = [], []
        for i, frame in enumerate(frames):
            cv2.imwrite(f"{frames_d}/{i:08d}.png", frame)
            mask, crop_box = get_image_prepare_material(
                frame, coords[i], fp=self.fp, mode=PARSING_MODE)
            cv2.imwrite(f"{masks_d}/{i:08d}.png", mask)
            masks.append(mask)
            mask_boxes.append(crop_box)
            prog.step(i + 1)
        prog.end()

        with open(coords_p, "wb") as f:
            pickle.dump(coords, f)
        with open(masks_p, "wb") as f:
            pickle.dump(mask_boxes, f)
        torch.save(latents, latents_p)
        shutil.rmtree(tmp_frames, ignore_errors=True)
        self._modelli_prep(su_gpu=False)   # finita: via dalla VRAM
        log(f"preparazione completata: {len(frames)} frame nel ciclo")
        return ClipMaterial(frames, coords, latents, masks, mask_boxes)

    @staticmethod
    def _read_dir(d: str) -> list:
        files = sorted(glob.glob(os.path.join(d, "*.png")),
                       key=lambda x: int(os.path.splitext(os.path.basename(x))[0]))
        return [cv2.imread(f) for f in files]

    # --- sintesi del parlato (wav -> frame con labiale, in streaming) ------
    @torch.inference_mode()
    def lipsync_stream(self, mat: ClipMaterial, wav_path: str,
                       start_idx: int):
        """Generatore: produce i frame con labiale UNO ALLA VOLTA, a blocchi
        di BATCH_SIZE sulla GPU. Il consumatore puo' iniziare a riprodurre
        appena arriva il primo blocco: la latenza e' il TEMPO DI CALCOLO di
        quel blocco (~86 ms a BATCH_SIZE=8 su RTX 5090), non BATCH_SIZE/FPS."""
        _first = not getattr(Engine, "_infer_warmed", False)
        _ta = time.perf_counter()
        feats, librosa_len = self.audio_processor.get_audio_feature(
            wav_path, weight_dtype=self.weight_dtype)
        chunks = self.audio_processor.get_whisper_chunk(
            feats, self.device, self.weight_dtype, self.whisper, librosa_len,
            fps=FPS, audio_padding_length_left=2, audio_padding_length_right=2)
        # Sempre, non solo la prima volta: questo e' il preambolo fisso che
        # l'utente sente come attesa prima che l'avatar apra bocca, e senza
        # misurarlo a ogni battuta non si sa se ottimizzare qui o altrove.
        _t_feat = time.perf_counter() - _ta
        log(f"[timing] feature audio+whisper {_t_feat:.2f}s"
            + (" (prima sintesi)" if _first else ""))

        # I latenti partono dal punto corrente del loop (continuita' visiva).
        cyc = len(mat)
        # The last batch is filled up with its own last chunk and the extra frames are dropped: a smaller one is another shape, for which cuDNN
        # tries its kernels all over again (28 s in the middle of a sentence, measured on an RTX 4090 laptop).
        wanted = len(chunks)
        chunks = list(chunks)
        chunks += chunks[-1:] * (-wanted % BATCH_SIZE)
        lat_cycle = [mat.latents[(start_idx + i) % cyc] for i in range(len(chunks))]
        produced = 0
        # Tempi di TUTTI i batch, non solo del primo. Serve a distinguere due
        # spiegazioni che dall'esterno si somigliano: se il primo batch costa
        # 1,5s e i successivi 70ms e' un avviamento (kernel, allocazioni,
        # cache fredda) e si attacca quello; se costano tutti 1,5s e'
        # throughput, e allora o la GPU e' contesa o il modello non e' dove
        # crediamo. Senza questa riga si vedeva solo il primo e si tirava a
        # indovinare.
        _tempi_batch: list[float] = []
        # Profilo dei PRIMI batch, se richiesto. Il primo costa venti volte i
        # successivi e nessuna ipotesi esterna ha retto (clock, empty_cache,
        # thread, dati): serve vedere DENTRO, kernel per kernel. Si attiva con
        # `avatar_profile` in configurazione, una volta sola per processo, e
        # scrive un riepilogo nel log piu' una traccia per Chrome/Perfetto.
        _prof = None
        # `_infer_warmed` e' False solo durante il riscaldamento: quello si
        # salta, perche' il suo generatore non viene esaurito e paga comunque
        # la compilazione dei kernel — due motivi per cui non dice nulla.
        if (os.environ.get("AVATAR_PROFILE") == "1"
                and getattr(Engine, "_infer_warmed", False)
                and not getattr(Engine, "_profilato", False)):
            Engine._profilato = True
            from torch.profiler import ProfilerActivity, profile
            _prof = profile(
                activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA],
                record_shapes=True, with_stack=False, profile_memory=False)
            _prof.__enter__()
            log("[profilo] attivo sui primi batch")
        gen = datagen(chunks, lat_cycle, BATCH_SIZE)
        for whisper_batch, latent_batch in gen:
            _tb = time.perf_counter()
            # Il PRIMO batch di ogni battuta costa ~10 volte i successivi e
            # non si sapeva perche'. Qui lo si spacchetta nelle sue tre fasi,
            # sincronizzando fra l'una e l'altra: senza sync i tempi sarebbero
            # fittizi, perche' CUDA accoda e torna subito, e tutto il lavoro
            # finirebbe attribuito all'ultima riga che aspetta davvero.
            _dett = produced == 0 and self.device.type == "cuda"
            audio_feat = self.pe(whisper_batch.to(self.device))
            if _dett:
                torch.cuda.synchronize(); _t_pe = time.perf_counter()
            latent_batch = latent_batch.to(device=self.device,
                                           dtype=self.unet.model.dtype)
            pred = self.unet.model(latent_batch, self.timesteps,
                                   encoder_hidden_states=audio_feat).sample
            if _dett:
                torch.cuda.synchronize(); _t_unet = time.perf_counter()
            pred = pred.to(device=self.device, dtype=self.vae.vae.dtype)
            recon = self.vae.decode_latents(pred)
            if _dett:
                torch.cuda.synchronize()
                log(f"[timing] dettaglio primo batch: pe {(_t_pe-_tb)*1000:.0f} ms, "
                    f"unet {(_t_unet-_t_pe)*1000:.0f} ms, "
                    f"vae {(time.perf_counter()-_t_unet)*1000:.0f} ms")
            if self.device.type == "cuda":
                # Gratuito: `decode_latents` chiude con `.cpu()`, che e' gia'
                # una copia bloccante e quindi ha gia' sincronizzato. Questa
                # riga rende la misura esplicita invece che dipendente da un
                # dettaglio di un altro modulo.
                torch.cuda.synchronize()
            _tempi_batch.append(time.perf_counter() - _tb)
            if _prof is not None and len(_tempi_batch) >= 3:
                # Si chiude QUI e non dopo il ciclo: il generatore puo' non
                # venire esaurito (il consumatore esce quando ha i fotogrammi
                # che gli servono) e allora __exit__ non arriverebbe mai.
                # Succedeva, e il riepilogo non compariva affatto.
                _prof.__exit__(None, None, None)
                try:
                    log("[profilo] primi 3 batch: "
                        + ", ".join(f"{x*1000:.0f} ms" for x in _tempi_batch))
                    nl = chr(10)
                    log("[profilo] per tempo CUDA:" + nl
                        + _prof.key_averages().table(
                            sort_by="self_cuda_time_total", row_limit=14))
                    log("[profilo] per tempo CPU:" + nl
                        + _prof.key_averages().table(
                            sort_by="self_cpu_time_total", row_limit=14))
                    fuori = os.path.join(os.environ.get("TEMP", "."),
                                         "avatar_profilo.json")
                    _prof.export_chrome_trace(fuori)
                    log(f"[profilo] traccia in {fuori}")
                except Exception as e:  # noqa: BLE001
                    log(f"[profilo] riepilogo fallito: {type(e).__name__}: {e}")
                _prof = None
            if produced == 0:
                log(f"[timing] primo batch UNet+VAE {_tempi_batch[0]:.2f}s"
                    + (" (compilazione kernel cuDNN)" if _first else ""))
                Engine._infer_warmed = True
                _first = False
            for res in recon[:wanted - produced]:
                idx = (start_idx + produced) % cyc
                bbox = mat.coords[idx]
                ori = copy.deepcopy(mat.frames[idx])
                x1, y1, x2, y2 = bbox
                try:
                    res = cv2.resize(res.astype(np.uint8), (x2 - x1, y2 - y1))
                except Exception:  # noqa: BLE001 - bbox degenere
                    produced += 1
                    yield ori
                    continue
                produced += 1
                yield get_image_blending(ori, res, bbox, mat.masks[idx],
                                         mat.mask_boxes[idx])
        if len(_tempi_batch) > 1:
            resto = _tempi_batch[1:]
            log(f"[timing] batch: {len(_tempi_batch)} totali, primo "
                f"{_tempi_batch[0]*1000:.0f} ms, successivi "
                f"{sum(resto)/len(resto)*1000:.0f} ms in media "
                f"(max {max(resto)*1000:.0f})")

    def warmup_infer(self, mat: ClipMaterial) -> None:
        """Esegue UNA inferenza fittizia (audio silenzioso) per compilare i
        kernel cuDNN di UNet/VAE e scaldare Whisper: cosi' la PRIMA battuta reale
        non paga gli ~8s di prima esecuzione (misurati: ~3.7s feature+whisper,
        ~4.2s compilazione kernel). One-time per processo. I frame prodotti si
        scartano (non passano dal sink -> niente output sulla webcam virtuale)."""
        import tempfile
        import wave
        sr = 16000
        silent = np.zeros(int(sr * 1.0), dtype="<i2")  # 1s di silenzio
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(silent.tobytes())
            t0 = time.perf_counter()
            for _ in self.lipsync_stream(mat, path, 0):
                break  # il primo frame implica gia' il primo batch = compilazione
            log(f"[timing] warmup inferenza completato in {time.perf_counter()-t0:.2f}s")
        finally:
            try:
                os.remove(path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
#  Loop principale: idle + speak, comandi da stdin
# ---------------------------------------------------------------------------
def play_wav_async(wav_path: str) -> threading.Thread:
    import soundfile as sf
    import sounddevice as sd
    data, sr = sf.read(wav_path, dtype="float32")
    dev = os.environ.get("AVATAR_AUDIO_DEVICE")
    dev = int(dev) if dev not in (None, "",) else None

    def _run() -> None:
        try:
            sd.play(data, sr, device=dev)
            sd.wait()
        except Exception as e:  # noqa: BLE001
            log(f"riproduzione audio fallita: {e}")
    t = threading.Thread(target=_run, daemon=True)
    return t


class Produttore:
    """UN SOLO thread per tutta l'inferenza dell'avatar, per sempre.

    Non e' una raffinatezza di stile: PyTorch tiene le cache dei piani di
    esecuzione cuDNN in variabili THREAD_LOCAL (i piani non sono thread-safe
    fra engine diversi), quindi con `cudnn.benchmark = True` un thread appena
    nato riparte da cache VUOTA e riautotuna da zero tutte le convoluzioni di
    UNet+VAE. Misurato col profiler sui primi tre batch di una battuta:

        aten::cudnn_convolution   954 ms di CPU propria   (402 chiamate)
        cudaDeviceSynchronize     250 ms                  (546 chiamate!)
        cudaFree / cudaMalloc      72 ms
        --------------------------------------------------------------
        CPU totale 1,55 s   contro   CUDA totale 0,28 s

    Cioe': del "primo batch da 1450 ms" (contro i 70 ms dei successivi) la GPU
    ne usava 70; il resto era la CPU che provava e cronometrava algoritmi di
    convoluzione, con 546 sincronizzazioni. Prima ogni battuta nasceva in un
    thread suo e quindi ripagava l'autotune INTERO, ogni volta. Ecco perche' il
    riscaldamento all'avvio non serviva a niente (girava in un altro thread) e
    perche' lo stesso codice fuori dal worker costava 65 ms: nel test l'inferenza
    stava sempre nello stesso thread.

    Riusando questo thread l'autotune si paga una volta sola, al riscaldamento.
    """

    def __init__(self) -> None:
        self._lavori: "queue.Queue[tuple]" = queue.Queue()
        threading.Thread(target=self._loop, name="lipsync-gen",
                         daemon=True).start()

    def _loop(self) -> None:
        while True:
            fn, fine = self._lavori.get()
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                log(f"[produttore] lavoro fallito: {type(e).__name__}: {e}")
            finally:
                fine.set()

    def esegui(self, fn) -> threading.Event:
        """Accoda un lavoro; l'Event restituito si chiude quando ha finito."""
        fine = threading.Event()
        self._lavori.put((fn, fine))
        return fine


def _cache_of(pdir: str, clip: str) -> str:
    """Where the prepared material of a clip lives. The height is part of what it was prepared for: frames, masks and coordinates are in scale."""
    stem = os.path.splitext(os.path.basename(clip))[0]
    return os.path.join(pdir, "prepared", stem + (f"__h{OUTPUT_HEIGHT}" if OUTPUT_HEIGHT else ""))


def _start_vram_backing() -> None:
    """Gives back the commit Windows charges for the GPU memory (callbridge/engines/vram_backing.py, loaded from its file: it needs only the standard library)."""
    import importlib.util
    try:
        path = os.path.join(HERE, "..", "callbridge", "engines", "vram_backing.py")
        spec = importlib.util.spec_from_file_location("vram_backing", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.start_sweeper()
    except Exception as e:  # noqa: BLE001 (a missing file only means the commit stays as it is)
        log(f"vram_backing not started: {e}")


def main() -> int:
    _start_vram_backing()
    engine = Engine()
    emit("ready")

    mat: ClipMaterial | None = None
    sink: VideoSink | None = None
    idx = 0
    speak_q: "queue.Queue[str]" = queue.Queue()
    stop = threading.Event()
    # Interruzione della battuta in corso: gestita DIRETTAMENTE dal reader
    # (non passa dalla coda comandi, che durante lo speak non viene letta).
    interrupt = threading.Event()
    produttore = Produttore()
    # Battuta precedente da abbandonare: il produttore e' unico e sequenziale,
    # quindi se una generazione interrotta restasse appesa su frame_q.put()
    # bloccherebbe TUTTE le battute successive. Si segnala l'abbandono prima di
    # accodare la nuova.
    abbandona: "threading.Event | None" = None

    def reader() -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except json.JSONDecodeError:
                emit("error", message="JSON non valido")
                continue
            if cmd.get("cmd") == "interrupt":
                interrupt.set()
                if cmd.get("svuota"):
                    # Senza questo, `interrupt` tronca SOLO la battuta in corso:
                    # il ciclo principale sfila subito la successiva da speak_q e
                    # fa `interrupt.clear()`, cosi' l'avatar riprende ad animare
                    # proprio la risposta che si voleva abbandonare. Chi
                    # interrompe una conversazione vuole fermare tutto il
                    # discorso, non una frase sola.
                    buttate = 0
                    while True:
                        try:
                            speak_q.get_nowait()
                            buttate += 1
                        except queue.Empty:
                            break
                    if buttate:
                        log(f"[interrupt] scartate {buttate} battute in coda")
                continue
            if cmd.get("cmd") == "cancel":
                # Handled by the reader like interrupt: the main loop is busy preparing.
                _cancelled.add(str(cmd.get("id") or ""))
                continue
            speak_q.put(json.dumps(cmd))
            if cmd.get("cmd") == "quit":
                break
        stop.set()

    threading.Thread(target=reader, daemon=True).start()

    frame_period = 1.0 / FPS
    next_t = time.monotonic()
    while not stop.is_set():
        # comandi pendenti
        try:
            raw = speak_q.get_nowait()
            cmd = json.loads(raw)
            what = cmd.get("cmd")
            if what == "quit":
                break
            if what == "frames":
                if cmd.get("on"):
                    _frames_sink.collega(int(cmd.get("port") or 0))
                else:
                    _frames_sink.stacca()
                emit("frames", on=_frames_sink.attivo)
                continue
            if what == "prepare":
                _job[0] = str(cmd.get("id") or "")
                cache = ""
                try:
                    pdir = cmd["dir"]
                    clip = os.path.join(pdir, "clips", os.path.basename(cmd["clip"]))
                    cache = _cache_of(pdir, clip)
                    os.makedirs(cache, exist_ok=True)
                    prepared = engine.prepare_clip(clip, cache)
                    emit("prepared", id=_job[0], clip=os.path.basename(clip), frames=len(prepared))
                    del prepared
                except PrepareCancelled:
                    shutil.rmtree(cache, ignore_errors=True)
                    emit("cancelled", id=_job[0])
                except Exception as e:  # noqa: BLE001 - reported to the job, the worker goes on
                    emit("prepare_failed", id=_job[0], message=str(e) or e.__class__.__name__)
                finally:
                    _cancelled.discard(_job[0])
                    _job[0] = ""
                continue
            if what == "stream":
                # The phone gateway asks for (or closes) the video.
                if cmd.get("on"):
                    _remote_sink.collega(int(cmd.get("port") or 0))
                else:
                    _remote_sink.stacca()
                emit("stream", on=_remote_sink.attivo)
                continue
            if what == "persona":
                _cancelled.discard("")
                pdir = cmd["dir"]
                clip = cmd.get("clip")
                if clip:
                    clip = os.path.join(pdir, "clips", os.path.basename(clip))
                else:
                    clips = sorted(glob.glob(os.path.join(pdir, "clips", "*.mp4")))
                    if not clips:
                        emit("error", message=f"no clip in {pdir}")
                        continue
                    clip = random.choice(clips)
                cache = _cache_of(pdir, clip)
                os.makedirs(cache, exist_ok=True)
                try:
                    mat = engine.prepare_clip(clip, cache)
                except PrepareCancelled:
                    shutil.rmtree(cache, ignore_errors=True)
                    emit("error", message="preparation cancelled")
                    mat = None
                    continue
                except Exception as e:  # noqa: BLE001
                    emit("error", message=f"preparation failed: {e}")
                    mat = None
                    continue
                h, w = mat.frames[0].shape[:2]
                if sink is not None:
                    sink.close()
                sink = VideoSink(w, h)
                idx = 0
                # Warmup inferenza (una volta per processo): compila i kernel
                # cuDNN e scalda Whisper ORA (al preload, in background) cosi' la
                # prima battuta reale non paga gli ~8s di prima esecuzione.
                if not getattr(Engine, "_infer_warmed", False):
                    # DENTRO il produttore, non qui: e' quel thread che
                    # deve trovarsi le cache cuDNN calde (vedi Produttore).
                    # Eseguito nel thread sbagliato, il riscaldamento non
                    # serviva a nulla e ogni battuta ripagava 1400 ms.
                    try:
                        produttore.esegui(
                            lambda m=mat: engine.warmup_infer(m)).wait(180)
                    except Exception as e:  # noqa: BLE001 - warmup non fatale
                        log(f"warmup inferenza fallito (non fatale): {e}")
                emit("persona_ready", clip=os.path.basename(clip),
                     frames=len(mat))
            elif what == "speak":
                if mat is None or sink is None:
                    emit("error", message="nessuna persona caricata")
                    continue
                wav = cmd["wav"]
                emit("speaking", wav=os.path.basename(wav))
                interrupt.clear()

                # --- produttore: genera i frame a blocchi in un thread ----
                frame_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=FPS * 8)
                gen_done = threading.Event()
                gen_err: list[Exception | None] = [None]

                if abbandona is not None:
                    abbandona.set()      # sveglia l'eventuale battuta appesa
                abbandona = mia = threading.Event()

                def _produce(mat=mat, wav=wav, start=idx, mia=mia) -> None:
                    try:
                        for f in engine.lipsync_stream(mat, wav, start):
                            # `put` con scadenza, non bloccante a vita: se il
                            # consumatore ha smesso di leggere (interruzione) il
                            # produttore deve uscire, altrimenti tiene occupato
                            # l'unico thread di inferenza.
                            while True:
                                if (interrupt.is_set() or stop.is_set()
                                        or mia.is_set()):
                                    return
                                try:
                                    frame_q.put(f, timeout=0.2)
                                    break
                                except queue.Full:
                                    continue
                    except Exception as e:  # noqa: BLE001
                        gen_err[0] = e
                    finally:
                        gen_done.set()

                produttore.esegui(_produce)

                # --- prebuffer: il primo blocco basta per partire ---------
                _t_batt = time.perf_counter()
                prebuf: list[np.ndarray] = []
                while (len(prebuf) < BATCH_SIZE
                       and not interrupt.is_set()
                       and not (gen_done.is_set() and frame_q.empty())):
                    try:
                        prebuf.append(frame_q.get(timeout=2))
                    except queue.Empty:
                        continue  # setup audio/whisper ancora in corso
                if interrupt.is_set():
                    # Interrotto prima ancora di partire: niente errore.
                    while not frame_q.empty():
                        try:
                            frame_q.get_nowait()
                        except queue.Empty:
                            break
                    emit("interrupted", frames=0)
                    emit("idle")
                    continue
                if not prebuf:
                    emit("error", message=f"lipsync fallito: {gen_err[0]}")
                    continue

                # --- consumatore: 25 fps ancorati all'avvio dell'audio ----
                # `mute`: labiale senza suono locale. Serve quando la voce esce
                # da un'altra parte (il telefono, via gateway): sentirla anche
                # dalle casse del PC significherebbe sentirla due volte e
                # sfasata. I fotogrammi restano ancorati al tempo, non
                # all'audio, quindi la temporizzazione non cambia.
                audio_t = None if cmd.get("mute") else play_wav_async(wav)
                if audio_t is not None:
                    audio_t.start()
                # "speaking" viene emesso APPENA ARRIVA il comando, prima di
                # generare i fotogrammi: chi lo aspettasse per sincronizzarsi
                # partirebbe con l'anticipo della generazione. "playing" invece
                # segna l'istante esatto in cui il video comincia a scorrere, ed
                # e' quello a cui va agganciata la voce che esce altrove.
                # Questo e' l'istante che il gateway attende prima di mandare
                # la voce: il totale qui sotto e' il ritardo percepito fra "la
                # LLM ha finito" e "l'avatar apre bocca".
                _preparazione = time.perf_counter() - _t_batt
                log(f"[timing] battuta pronta in {_preparazione:.2f}s "
                    f"(prebuffer {BATCH_SIZE} frame)")
                # `preparazione_s` viaggia fino al gateway perche' e' il SOLO
                # numero che misura il preambolo vero del labiale. Il gateway
                # finora cronometrava la propria POST, che include l'attesa in
                # `speak_q` dietro le battute gia' accodate: misurato, 0,10-0,17 s
                # di preparazione contro POST da 2 s quando la coda non e' vuota.
                emit("playing", wav=os.path.basename(wav),
                     preparazione_s=round(_preparazione, 3))
                t0 = time.monotonic()
                k = 0          # istante video (frame teorico dall'inizio audio)
                fetched = 0    # frame realmente estratti dal produttore
                last = prebuf[0]
                ripetuti = 0
                interrupted = False
                while True:
                    if stop.is_set() or interrupt.is_set():
                        interrupted = interrupt.is_set()
                        break
                    # Frame per l'istante k: scarta gli eventuali ritardatari
                    # (riallineamento dopo un buco di generazione).
                    got = None
                    while fetched <= k:
                        if prebuf:
                            cand = prebuf.pop(0)
                        else:
                            left = (t0 + (k + 1) * frame_period) - time.monotonic()
                            try:
                                cand = frame_q.get(timeout=max(0.0, left))
                            except queue.Empty:
                                break
                        fetched += 1
                        got = cand
                    if got is not None:
                        last = got
                    elif gen_done.is_set() and frame_q.empty():
                        break  # battuta completata
                    else:
                        # Buco di generazione: si ripete l'ultimo fotogramma.
                        # Contarli e' l'unica misura OGGETTIVA della fluidita':
                        # un labiale "a scatti" per pochi fotogrammi al secondo
                        # e' una scelta, uno che si blocca perche' la GPU non
                        # sta dietro e' un difetto, e a occhio si somigliano.
                        ripetuti += 1
                    sink.send(last)
                    idx = (idx + 1) % len(mat)
                    k += 1
                    delay = (t0 + k * frame_period) - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)

                if k:
                    quota = 100.0 * ripetuti / k
                    log(f"[timing] battuta resa: {k} fotogrammi, {ripetuti} "
                        f"ripetuti ({quota:.0f}%)"
                        + ("  <- la generazione non sta dietro" if quota > 10
                           else ""))
                if interrupted:
                    try:
                        import sounddevice as sd
                        sd.stop()
                    except Exception:  # noqa: BLE001
                        pass
                    while not frame_q.empty():
                        try:
                            frame_q.get_nowait()
                        except queue.Empty:
                            break
                    log(f"battuta interrotta dopo {k} frame")
                    emit("interrupted", frames=k)
                elif audio_t is not None:
                    audio_t.join(timeout=5)
                next_t = time.monotonic()
                # Battuta finita: si restituiscono al driver le attivazioni
                # trattenute dal caching allocator di torch. Durante la
                # generazione il worker oscilla di ~1,9 GB (misurato), e quel
                # picco resta prenotato anche a bocca chiusa: e' cio' che
                # spinge il driver a sfrattare in shared una fetta del modello
                # LLM, facendone crollare la velocita'. Costa qualche ms alla
                # prima allocazione della battuta successiva, che e' dentro il
                # prebuffer e non si sente.
                # AVATAR_EMPTY_CACHE=0 per NON restituire la cache: serve a
                # capire se il costo del primo batch nasce qui.
                if (torch.cuda.is_available()
                        and os.environ.get("AVATAR_EMPTY_CACHE", "1") != "0"):
                    torch.cuda.empty_cache()
                emit("idle")
        except queue.Empty:
            pass

        # idle: cicla i frame del template
        if mat is not None and sink is not None:
            sink.send(mat.frames[idx])
            idx = (idx + 1) % len(mat)
        next_t += frame_period
        delay = next_t - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        else:
            next_t = time.monotonic()

    if sink is not None:
        sink.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

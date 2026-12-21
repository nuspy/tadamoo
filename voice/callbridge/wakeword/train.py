"""Training the network of a phrase from the person's recordings.

Positives: each take of the phrase, trimmed to its sound, varied (speed, level, room echo, background noise) and placed so that it ends in
the last 0.4 s of a 2.08 s clip, as the live features see a phrase that has just ended. Synthetic voices of the loaded TTS join only with
`generic`. Negatives: the person's other recordings (speech, the room, false alarms they marked), the same with echo and noise, synthetic
noise, and, with a TTS loaded, phrases that sound close to the phrase. A tenth of the takes and the last fifth of each long recording of the
room are kept aside, whole, to say how the network does on takes and on sound it never saw; the network is then trained again on everything.
Everything runs on the CPU."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Callable

import numpy as np

from .features import CLIP_SAMPLES, DIM, FRAMES, RATE, Features
from .head import HIDDEN, Head
from .store import PhraseStore

log = logging.getLogger("callbridge.wakeword.train")

MIN_POSITIVES = 20
VARIANTS = 40                          # versions of each take of the phrase
NEG_HOP = 4                            # embeddings between two negative windows of a long recording
EPOCHS = 30
HOLD_OUT = 0.2                         # the share at the end of each recording of the room kept aside to measure false alarms
HOLD_MIN_S = 4.0                       # a recording gives a stretch to keep aside only when that stretch lasts this long
EVENT_GAP_S = 1.0                      # scores over the threshold closer than this are one false alarm
WINDOW_S = 0.08
NEAR_TEMPLATES = ("ehi {w}", "hey {w}", "ciao {w}", "ok {w}", "{w}", "hey man", "ehi", "hey", "sì", "senti")


@dataclass
class Result:
    positives: int = 0
    negatives: int = 0
    held_out: int = 0
    recall: float = 0.0                 # held-out takes of the phrase recognised at the default threshold
    false_rate: float = 0.0             # held-out room windows that fired
    false_per_min: float | None = None  # false alarms a minute on the room sound kept aside (None: no recording long enough to keep a stretch)
    held_out_s: float = 0.0
    seconds: float = 0.0
    notes: list = field(default_factory=list)


class TrainError(Exception):
    """Training cannot start or did not finish; the message is for the person."""


def trim(audio: np.ndarray, pad: int = 1600) -> np.ndarray:
    """The take from a little before its first loud sample to a little after its last."""
    level = np.abs(audio)
    loud = np.flatnonzero(level > max(0.02, 0.15 * level.max()))
    if not len(loud):
        return audio
    return audio[max(0, loud[0] - pad):loud[-1] + pad]


def _speed(audio: np.ndarray, factor: float) -> np.ndarray:
    from scipy.signal import resample_poly
    r = Fraction(factor).limit_denominator(20)
    return resample_poly(audio, r.denominator, r.numerator).astype(np.float32)


def _echo(audio: np.ndarray, rng) -> np.ndarray:
    from scipy.signal import fftconvolve
    n = int(RATE * rng.uniform(0.05, 0.4))
    rir = rng.standard_normal(n) * np.exp(-np.linspace(0, rng.uniform(4, 9), n))
    rir[0] = 1.0
    wet = fftconvolve(audio, rir)[:len(audio)]
    wet /= max(1e-6, np.abs(wet).max()) / max(1e-6, np.abs(audio).max())
    mix = rng.uniform(0.2, 0.7)
    return ((1 - mix) * audio + mix * wet).astype(np.float32)


def noise(n: int, rng) -> np.ndarray:
    kind = rng.integers(4)
    if kind == 0:
        x = rng.standard_normal(n)
    elif kind == 1:                                        # pink
        spec = np.fft.rfft(rng.standard_normal(n))
        spec /= np.sqrt(np.arange(1, len(spec) + 1))
        x = np.fft.irfft(spec, n)
    elif kind == 2:                                        # brown
        x = np.cumsum(rng.standard_normal(n))
        x -= np.convolve(x, np.ones(800) / 800, mode="same")
    else:                                                  # mains hum and its harmonics
        t = np.arange(n) / RATE
        f = rng.choice([50.0, 60.0])
        x = sum(np.sin(2 * np.pi * f * k * t + rng.uniform(0, 6)) / k for k in (1, 2, 3)) + 0.1 * rng.standard_normal(n)
    return (x / max(1e-6, np.abs(x).max())).astype(np.float32)


def _background(n: int, ambient: list[np.ndarray], rng) -> np.ndarray:
    long_enough = [a for a in ambient if len(a) > n]
    if long_enough and rng.random() < 0.6:
        a = long_enough[rng.integers(len(long_enough))]
        start = rng.integers(len(a) - n)
        return a[start:start + n].copy()
    return noise(n, rng)


def _mix(signal: np.ndarray, back: np.ndarray, snr_db: float) -> np.ndarray:
    ps = float(np.mean(signal ** 2)) + 1e-9
    pb = float(np.mean(back ** 2)) + 1e-9
    return signal + back * np.sqrt(ps / (pb * 10 ** (snr_db / 10)))


def vary(take: np.ndarray, ambient: list[np.ndarray], rng) -> np.ndarray:
    """One 2.08 s clip with the take, changed, ending in its last 0.4 s."""
    x = _speed(take, rng.uniform(0.88, 1.12))
    if rng.random() < 0.5:
        x = _echo(x, rng)
    x = x * 10 ** (rng.uniform(-8, 6) / 20)
    x = x[-(CLIP_SAMPLES - 800):]
    end = CLIP_SAMPLES - int(rng.uniform(0.0, 0.4) * RATE)
    clip = np.zeros(CLIP_SAMPLES, np.float32)
    clip[max(0, end - len(x)):end] = x[-min(len(x), end):]
    back = _background(CLIP_SAMPLES, ambient, rng)
    return np.clip(_mix(clip, back, rng.uniform(3, 30)) if rng.random() < 0.85 else clip, -1, 1).astype(np.float32)


def _windows(emb: np.ndarray, hop: int = NEG_HOP) -> np.ndarray:
    if emb.shape[0] < FRAMES:
        return np.zeros((0, FRAMES, DIM), np.float32)
    return np.stack([emb[i:i + FRAMES] for i in range(0, emb.shape[0] - FRAMES + 1, hop)])


def _split_ambient(ambient: list[np.ndarray]) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """(what trains, what is kept aside): the end of each recording long enough to give a stretch."""
    train_part, held = [], []
    for a in ambient:
        cut = int(len(a) * (1 - HOLD_OUT))
        if len(a) - cut >= HOLD_MIN_S * RATE:
            train_part.append(a[:cut])
            held.append(a[cut:])
        else:
            train_part.append(a)
    return train_part, held


def false_alarms(head: Head, features: Features, stretches: list[np.ndarray], threshold: float = 0.5) -> tuple[float, float, float]:
    """(share of windows over the threshold, alarms a minute, seconds) on stretches heard one after the other, every 80 ms as the listener does."""
    windows = fired = events = 0
    for a in stretches:
        emb = features.live(np.clip(a, -1, 1))
        if emb.shape[0] < FRAMES:
            continue
        scores = head.scores(np.stack([emb[i:i + FRAMES] for i in range(emb.shape[0] - FRAMES + 1)]))
        over = np.flatnonzero(scores >= threshold)
        windows += len(scores)
        fired += len(over)
        events += int(np.sum(np.diff(over) * WINDOW_S > EVENT_GAP_S)) + (1 if len(over) else 0)
    seconds = windows * WINDOW_S
    return (fired / windows if windows else 0.0), (events * 60 / seconds if seconds else 0.0), seconds


def _last_window(f: Features, clip: np.ndarray) -> np.ndarray | None:
    emb = f.tail(clip)
    return emb if emb.shape[0] == FRAMES else None


def _near_words(phrase: str) -> list[str]:
    words = phrase.split()
    last = words[-1] if words else phrase
    swaps = {last, last[:-1] + "m" if len(last) > 2 else last, last + "a", "Gianni", "Sean", "Shanghai", "Johnny"}
    return sorted({t.format(w=w) for t in NEAR_TEMPLATES for w in swaps} - {phrase.lower(), phrase})


def train(store: PhraseStore, features: Features, synth: Callable | None = None, generic: bool = False,
          progress: Callable[[str, float], None] = lambda step, share: None, seed: int = 0) -> Result:
    """Train and save the network of `store`'s phrase. `synth(text, k) -> list[np.ndarray]` gives k synthetic readings at 16 kHz (None: no
    TTS loaded); it is used for the positives only with `generic`, and always, when there, for phrases that sound close."""
    started = time.monotonic()
    rng = np.random.default_rng(seed)
    takes = [trim(t) for t in store.load("pos")]
    if len(takes) < MIN_POSITIVES:
        raise TrainError(f"Record the phrase at least {MIN_POSITIVES} times first (now {len(takes)}).")
    ambient, held_room = _split_ambient(store.load("neg"))
    res = Result()
    order = rng.permutation(len(takes))
    held = max(2, len(takes) // 10)
    test_takes, train_takes = [takes[i] for i in order[:held]], [takes[i] for i in order[held:]]
    if generic:
        if synth is None:
            raise TrainError("Training for everyone needs the TTS loaded: start it in Models > Voice services.")
        progress("synthetic voices", 0.05)
        train_takes += [trim(a) for a in synth(store.phrase, 60)]
        res.notes.append("synthetic voices added to the takes")

    progress("takes", 0.1)
    pos = []
    for i, take in enumerate(train_takes):
        for _ in range(VARIANTS):
            w = _last_window(features, vary(take, ambient, rng))
            if w is not None:
                pos.append(w)
        progress("takes", 0.1 + 0.5 * (i + 1) / len(train_takes))
    test_pos = [w for take in test_takes for _ in range(5) if (w := _last_window(features, vary(take, ambient, rng))) is not None]

    progress("other sounds", 0.6)
    neg = []
    for a in ambient:
        for x in (a, _echo(a, rng), _mix(a, noise(len(a), rng), rng.uniform(5, 20))):
            neg.extend(_windows(features.live(np.clip(x, -1, 1))))
    for _ in range(150):
        neg.extend(_windows(features.live(noise(CLIP_SAMPLES * 2, rng) * rng.uniform(0.01, 0.5))))
    if synth is not None:
        near = _near_words(store.phrase)
        for text in near:
            for a in synth(text, 2):
                clip = np.zeros(CLIP_SAMPLES, np.float32)
                end = CLIP_SAMPLES - int(rng.uniform(0, 0.4) * RATE)
                a = trim(a)[-end:]
                clip[end - len(a):end] = a
                if (w := _last_window(features, clip)) is not None:
                    neg.append(w)
        res.notes.append(f"{len(near)} phrases that sound close")
    else:
        res.notes.append("no TTS loaded: no phrases that sound close")
    for take in train_takes:                               # half a take is not the phrase
        cut = take[:len(take) // 2]
        clip = np.zeros(CLIP_SAMPLES, np.float32)
        clip[-len(cut):] = cut[-CLIP_SAMPLES:]
        if (w := _last_window(features, clip)) is not None:
            neg.append(w)
    neg = np.asarray(neg, np.float32)

    progress("training", 0.75)
    pos = np.asarray(pos, np.float32)
    head = _fit(pos, neg, rng)
    res.recall = float(np.mean(head.scores(np.asarray(test_pos)) >= 0.5)) if test_pos else 0.0
    if held_room:
        res.false_rate, res.false_per_min, res.held_out_s = false_alarms(head, features, held_room)
        res.false_rate, res.false_per_min, res.held_out_s = round(res.false_rate, 4), round(res.false_per_min, 2), round(res.held_out_s, 1)
        extra = [w for a in held_room for w in _windows(features.live(np.clip(a, -1, 1)))]
        progress("training", 0.9)
        neg = np.concatenate([neg, np.asarray(extra, np.float32)]) if extra else neg
        head = _fit(pos, neg, rng)
    else:
        res.false_per_min = None
        res.notes.append("no recording of the room long enough to keep a stretch aside: false alarms not measured")
    res.positives, res.negatives, res.held_out = len(pos), len(neg), len(test_takes)
    store.dir.mkdir(parents=True, exist_ok=True)
    head.save(str(store.head_path))
    res.seconds = round(time.monotonic() - started, 1)
    store.save_meta({"positives": res.positives, "negatives": res.negatives, "held_out_takes": res.held_out, "recall": round(res.recall, 3),
                     "false_rate": res.false_rate, "false_per_min": res.false_per_min, "held_out_s": res.held_out_s, "seconds": res.seconds,
                     "generic": generic, "notes": res.notes})
    progress("done", 1.0)
    log.info("wake phrase %r trained: %d positives, %d negatives, held-out recall %.2f, false alarms %s on %.0f s of the room, %.0fs",
             store.phrase, res.positives, res.negatives, res.recall,
             "not measured" if res.false_per_min is None else f"{res.false_per_min:.1f} a minute", res.held_out_s, res.seconds)
    return res


def _fit(pos: np.ndarray, neg: np.ndarray, rng) -> Head:
    import torch
    torch.manual_seed(int(rng.integers(1 << 30)))
    x = torch.from_numpy(np.concatenate([pos, neg]).reshape(-1, FRAMES * DIM))
    y = torch.from_numpy(np.concatenate([np.ones(len(pos)), np.zeros(len(neg))]).astype(np.float32))
    net = torch.nn.Sequential(torch.nn.Linear(FRAMES * DIM, HIDDEN), torch.nn.ReLU(), torch.nn.Linear(HIDDEN, HIDDEN), torch.nn.ReLU(),
                              torch.nn.Linear(HIDDEN, 1))
    opt = torch.optim.Adam(net.parameters(), lr=1e-3, weight_decay=1e-4)
    loss_fn = torch.nn.BCEWithLogitsLoss()
    n = len(y)
    for _ in range(EPOCHS):
        for idx in torch.randperm(n).split(256):
            opt.zero_grad()
            loss = loss_fn(net(x[idx]).squeeze(1), y[idx])
            loss.backward()
            opt.step()
    l1, l2, l3 = net[0], net[2], net[4]
    return Head({"w1": l1.weight.detach().numpy().T, "b1": l1.bias.detach().numpy(), "w2": l2.weight.detach().numpy().T,
                 "b2": l2.bias.detach().numpy(), "w3": l3.weight.detach().numpy().T, "b3": l3.bias.detach().numpy()})

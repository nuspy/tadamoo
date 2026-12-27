"""What the vendored SadTalker needs on a current NumPy, and its models kept loaded between sentences. The vendored files stay as they are upstream."""
from __future__ import annotations

import numpy as np


def names() -> None:
    """The names the upstream code and its libraries use and newer NumPy releases dropped; before anything of it is imported."""
    for name, kind in (("float", float), ("int", int), ("bool", bool), ("VisibleDeprecationWarning", DeprecationWarning)):
        if name not in np.__dict__:
            setattr(np, name, kind)


def adapt(module) -> None:
    """`module` is TFG/SadTalker.py, imported: the shift of the face alignment as two numbers (it was a column, which np.array no longer mixes with numbers), and each
    network built once instead of at every sentence."""
    from src.face3d.util import preprocess
    pos = preprocess.POS

    def flat(*args):
        t, s = pos(*args)
        return np.ravel(t), s
    preprocess.POS = flat
    for name in ("Audio2Coeff", "CropAndExtract", "AnimateFromCoeff"):
        setattr(module, name, once(getattr(module, name)))


def once(build):
    made = {}

    def get(paths, device):
        key = repr(sorted(paths.items())) + str(device)
        if key not in made:
            made[key] = build(paths, device)
        return made[key]
    return get

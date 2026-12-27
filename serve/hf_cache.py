"""The folder of Hugging Face's downloads, when the one the PC names is not there.

HF_HOME and its companions may name a drive that is not connected today (an external disk). Every program that downloads a model then fails with
"the system cannot find the path". `drop_missing_drive` leaves such a variable out of this process and of what it starts, and the download goes to
the default folder of the person's account. A folder that does not exist yet on a drive that does is left alone: it is made by the download."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, MutableMapping, Optional

NAMES = ("HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_XET_CACHE", "HF_ASSETS_CACHE", "TRANSFORMERS_CACHE")


def drop_missing_drive(env: Optional[MutableMapping[str, str]] = None) -> List[str]:
    env = os.environ if env is None else env
    gone = []
    for name in NAMES:
        anchor = Path(env.get(name) or "").anchor
        if anchor and not os.path.isdir(anchor):
            del env[name]
            gone.append(name)
    return gone

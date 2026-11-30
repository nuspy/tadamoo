"""Names for conversations: an adjective and a noun joined by a hyphen (`exciting-chair`), none of them one already in use."""
from __future__ import annotations

import random
from typing import Iterable

from tadamoo.namer_words import ADJECTIVES, NOUNS

TRIES = 50


def generate(taken: Iterable[str] = (), rng: random.Random | None = None) -> str:
    """A new name that is not among `taken` (compared without case); after many collisions a short number is added."""
    pick = rng or random
    used = {str(t).strip().lower() for t in taken}
    for _ in range(TRIES):
        name = f"{pick.choice(ADJECTIVES)}-{pick.choice(NOUNS)}"
        if name not in used:
            return name
    while True:
        name = f"{pick.choice(ADJECTIVES)}-{pick.choice(NOUNS)}-{pick.randrange(10, 100)}"
        if name not in used:
            return name

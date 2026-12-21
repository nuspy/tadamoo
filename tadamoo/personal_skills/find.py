"""Which of the person's skills they mean: the exact name, a part of it, a name with a typo, or only a general description of what it does.

`find(rows, query)` returns `(row, candidates)`: the skill when one is clearly the one meant, otherwise None and the best few to choose from (the model or the person chooses; nothing is guessed
between two that fit as well)."""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

STOP = frozenset("""a al alla alle allo agli ai il lo la le i gli un una uno di del della delle dei degli da dal dalla in nel nella su sul per con che e o ed
quella quello quelle quelli questa questo queste questi mia mio mie miei the of to for and or with from in on my this that skill skills abilita usa usare uso avvia avvialo avvia esegui eseguire lancia fai fare use run start launch do""".split())
SHOWN = 4


def _words(text: str) -> List[str]:
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [w for w in re.findall(r"[a-z0-9]+", text) if w not in STOP and len(w) > 1]


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 4 and word[-1] in "aeio" else word


def score(row: Dict[str, Any], query: str) -> float:
    """How well a skill fits what was said: words of the name count twice, words of the description once, a near spelling of a word counts a little less."""
    wanted = [_stem(w) for w in _words(query)]
    if not wanted:
        return 0.0
    name = [_stem(w) for w in _words(row.get("name"))]
    desc = [_stem(w) for w in _words(row.get("description"))]
    total = 0.0
    for w in wanted:
        if w in name:
            total += 2.0
        elif difflib.get_close_matches(w, name, n=1, cutoff=0.8):
            total += 1.6
        elif w in desc:
            total += 1.0
        elif difflib.get_close_matches(w, desc, n=1, cutoff=0.85):
            total += 0.7
    return total / (2.0 * len(wanted))


def find(rows: List[Dict[str, Any]], query: str) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    plain = " ".join(str(query or "").lower().split())
    for r in rows:
        if plain in (str(r.get("slug") or "").lower(), " ".join(str(r.get("name") or "").lower().split())):
            return r, []
    ranked = sorted(((score(r, query), r) for r in rows), key=lambda x: -x[0])
    ranked = [(s, r) for s, r in ranked if s > 0]
    if not ranked:
        return None, []
    best = ranked[0][0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    if best >= 0.5 and best - second >= 0.25:
        return ranked[0][1], []
    return None, [r for s, r in ranked[:SHOWN] if s >= max(0.2, best * 0.5)]

"""The length a text was asked to have, and whether a text has it.

A request that states a length ("40,000 words", "120 pages") sets a target: the number, and the band around it inside which a text is right
(tadamoo/longform.py, `length_band`; narrow when the request says the length is exact). `check` is the one place that says whether a text
respects its target; it counts words and calls no model. Each part of a text written in parts has its share of the target (`part_target`):
a part under it is made longer before it is kept, asked again for as long as a round adds words (`progress`), and a text that is still
outside its band ends the job as incomplete, with the numbers, never as a final answer."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Optional, Union

from tadamoo import longform as lf

MET, SHORT, LONG = "met", "short", "long"
MIN_GAIN_WORDS = 50                 # a round that adds fewer words than this has not moved the text
MIN_GAIN_SHARE = 0.05               # ... or less than this share of what was missing before it


@dataclass(frozen=True)
class LengthTarget:
    """The words a text was asked to have and the least and the most it may have."""
    words: int
    low: int
    high: int
    exact: bool = False


def target(words: Any, exact: bool = False) -> Optional[LengthTarget]:
    """The target for `words`; None when no length was asked."""
    if isinstance(words, bool) or not isinstance(words, (int, float)) or words <= 0:
        return None
    low, high = lf.length_band(int(words), exact)
    return LengthTarget(int(words), low, high, bool(exact))


def target_of(request: str) -> Optional[LengthTarget]:
    """The target a request states in its own words ("10,000 words", "20 pagine"); None when it names no length."""
    return target(lf.asked_words(request), lf.asks_exactly(request)) if isinstance(request, str) else None


@dataclass(frozen=True)
class LengthCheck:
    """A text measured against its target."""
    status: str
    words: int
    target: LengthTarget

    @property
    def respected(self) -> bool:
        return self.status == MET

    @property
    def missing(self) -> int:
        """The words still to write to reach the number asked, for a text under its band."""
        return max(0, self.target.words - self.words) if self.status == SHORT else 0

    @property
    def excess(self) -> int:
        """The words over the most allowed, for a text above its band."""
        return max(0, self.words - self.target.high) if self.status == LONG else 0

    def as_dict(self) -> Dict[str, Any]:
        return {"status": self.status, "respected": self.respected, "words": self.words, "asked": self.target.words,
                "band": [self.target.low, self.target.high], "exact": self.target.exact, "missing": self.missing, "excess": self.excess,
                "said": self.sentence()}

    def sentence(self) -> str:
        """The outcome in one line, with the numbers."""
        t = self.target
        asked = f"{t.words} words asked ({t.low} to {t.high} accepted)"
        if self.status == MET:
            return f"Length respected: {self.words} words, {asked}."
        if self.status == SHORT:
            return f"Length not respected: {self.words} words, {asked}; {t.low - self.words} under the least accepted."
        return f"Length not respected: {self.words} words, {asked}; {self.excess} over the most accepted."


def check(text: Union[str, int], asked: LengthTarget) -> LengthCheck:
    """Whether `text` (or a count of words) respects the target: inside the band, under it or over it."""
    words = text if isinstance(text, int) and not isinstance(text, bool) else lf.count_words(str(text))
    status = SHORT if words < asked.low else LONG if words > asked.high else MET
    return LengthCheck(status, int(words), asked)


def progress(before: LengthCheck, after: LengthCheck) -> bool:
    """Whether a round of additions moved a short text enough to ask for another one."""
    gained = after.words - before.words
    return gained >= MIN_GAIN_WORDS and gained >= MIN_GAIN_SHARE * before.missing


def part_target(asked: LengthTarget, words: int) -> LengthTarget:
    """The target of one part planned at `words`, with the same share under and over it as the whole text has: when every part is inside
    its own band, the text is inside the band of the length asked."""
    words = max(1, int(words))
    return LengthTarget(words, int(math.ceil(words * asked.low / asked.words)), int(math.ceil(words * asked.high / asked.words)), asked.exact)

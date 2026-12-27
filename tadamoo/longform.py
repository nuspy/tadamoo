"""Long final texts in bounded segments (docs/longform.md).

A model asked for ten thousand words in one turn ends its turn early. Here the text is planned, then written one segment
per call, each call with a bounded length, the plan and the end of the text so far as context. Content that must not
change (images, link targets, code, diagrams, math, HTML, citations) is replaced by markers before any model call and put
back byte for byte at the end. Every segment is checked by plain code before it is kept, and a problem that remains after
the retries is reported, never hidden.

`LongAnswer` drives any client with the `chat_completion` of `tadamoo.client.TadamooClient` and `tadamoo.llm.client.RoutedClient`
(the loaded model, or a cloud route), and yields progress events. Everything else here is a pure function.
"""
from __future__ import annotations

import json
import math
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from tadamoo.continuation import cut_point, join_continuation
from tadamoo.markdown_chunks import joiner, split_markdown, whole_blocks

MODES = ("write", "translate", "rewrite")
MIN_WORDS = 50                      # the fewest words a text asked for may have; there is no most
RETRIES_MAX = 3
HIGH_RATIO = 1.6                        # a segment over this times its target is flagged; under it is judged by the band of a stated length (`ASKED_BAND`)
REQUEST_KEPT = 1200                     # characters of the request of a part that its closing event carries
SHORT_IS_NOT_CAPACITY = 0.5             # a part under this share of its target is a failure, not what the model can write in one part: nothing is learned from it
TRANSCRIPT_SHARE = 0.6                  # past this share of the context the earlier segments are dropped from the prompt
ANCHOR_WORDS = 120                      # the end of the text so far, repeated in a prompt that carries no earlier segments
CHARS_PER_TOKEN = 3.0
SAMPLING_FIELDS = ("temperature", "top_p", "top_k", "min_p", "repetition_penalty", "presence_penalty", "frequency_penalty", "penalty_last_n",
                   "seed", "reasoning_effort")      # the request's own sampling and thinking level, passed on to every call that writes
SIDE_TIMEOUT_S = 180.0                  # a short technical call is not waited for longer than this
STOP_SHORT_SEGMENTS = 2                 # a written text stops after this many segments in a row under half their target
FAILURE_WAITS = (2.0, 5.0, 15.0, 30.0, 60.0)     # seconds before each new try of a part whose call failed for a reason waiting can cure
REPLAN_PARTS = 3                        # the parts whose middle share of what they were asked decides a new part size

BLOCK_KINDS = ("FM", "CODE", "MATH", "HTML", "REF")     # markers that stand alone on a line and keep their order
MARK_RE = re.compile(r"⟦\s*([A-Z]{1,6}\d+)\s*⟧")

LANGUAGES = {"en": "English", "it": "Italian", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese"}
LANGUAGE_NAMES = {**{v.lower(): k for k, v in LANGUAGES.items()},
                  "italiano": "it", "inglese": "en", "spagnolo": "es", "francese": "fr", "tedesco": "de", "portoghese": "pt",
                  "español": "es", "français": "fr", "deutsch": "de", "português": "pt"}
# how many words a text has in the second language per word of the first (a guide for the length of a translation)
LENGTH_RATIO = {("en", "it"): 1.15, ("it", "en"): 0.87, ("en", "es"): 1.1, ("es", "en"): 0.9, ("en", "fr"): 1.15,
                ("fr", "en"): 0.87, ("en", "pt"): 1.1, ("pt", "en"): 0.9}
STOPWORDS = {
    "en": "the and of to is in that it for with as was on are this be by not you have from or at an they which".split(),
    "it": "il di che è e la per un una in con non le si del della da sono come più gli dei nel alla ma anche questo".split(),
    "es": "el de que y la en un una por con no los se las del para es como más pero su al lo este".split(),
    "fr": "le de et la les des en un une que pour dans est pas qui sur au avec ce il plus par sont".split(),
    "de": "der die und das ist nicht den von zu mit sich auf für ein eine dem des im auch als es an".split(),
    "pt": "o de que e a do da em um uma para com não os se as dos por mais como mas ao é este".split(),
}


class LongformError(ValueError):
    """A request or a source the mode cannot take; the message says what to change."""


# -- protected content ---------------------------------------------------------------------------------------------

FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
IMAGE_RE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)")
LINK_RE = re.compile(r"(?<!!)\[([^\]\n]+)\]\(([^)\n]+)\)")
REF_RE = re.compile(r"^\[(?!\^)[^\]]+\]:[ \t]*\S.*$")
URL_RE = re.compile(r"(?:https?://|ftp://|file://|www\.|tadamoo-file:)[^\s<>()\[\]⟦⟧\"']+")
CITE_RE = re.compile(r"\[S\d+(?:\s*[,;]\s*S\d+)*\]")
FOOTNOTE_RE = re.compile(r"\[\^[^\]\s]+\](?!:)")
HTML_BLOCK_RE = re.compile(r"^\s*<(?:!--|/?(?:div|p|table|details|summary|img|iframe|video|audio|figure|section|center|pre|ul|ol|"
                           r"h[1-6]|script|style|svg|picture|a|br|hr)\b)", re.I)
TRAILING = ".,;:!?"


class Protected:
    """The originals behind the markers of one text."""

    def __init__(self) -> None:
        self.items: Dict[str, str] = {}
        self._count: Dict[str, int] = {}

    def add(self, kind: str, original: str) -> str:
        self._count[kind] = n = self._count.get(kind, 0) + 1
        key = f"{kind}{n}"
        self.items[key] = original
        return f"⟦{key}⟧"

    def restore(self, text: str, drop_unknown: bool = True) -> str:
        """The text with every marker replaced by its original; an unknown marker is removed. Originals may hold markers
        of earlier items (a link around code), so this repeats until none is left."""
        for _ in range(6):
            new = MARK_RE.sub(lambda m: self.items.get(m.group(1), "" if drop_unknown else m.group(0)), text)
            if new == text:
                break
            text = new
        return text


def normalize_marks(text: str) -> str:
    """Markers a model wrote with stray spaces, as `⟦KEY⟧`."""
    return MARK_RE.sub(lambda m: f"⟦{m.group(1)}⟧", text)


def marks_in(text: str) -> List[str]:
    return MARK_RE.findall(text)


def _fenced(lines: List[str], prot: Protected) -> List[str]:
    out: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = FENCE_RE.match(line)
        if m:
            fence = m.group(1)
            end = len(lines) - 1
            for j in range(i + 1, len(lines)):
                c = FENCE_RE.match(lines[j])
                if c and c.group(1)[0] == fence[0] and len(c.group(1)) >= len(fence) and not lines[j].strip()[len(c.group(1)):].strip():
                    end = j
                    break
            out.append(prot.add("CODE", "\n".join(lines[i:end + 1])))
            i = end + 1
            continue
        stripped = line.strip()
        if stripped.startswith("$$"):
            end = i if stripped.endswith("$$") and len(stripped) > 3 else len(lines) - 1
            if end != i:
                for j in range(i + 1, len(lines)):
                    if "$$" in lines[j]:
                        end = j
                        break
            out.append(prot.add("MATH", "\n".join(lines[i:end + 1])))
            i = end + 1
            continue
        if HTML_BLOCK_RE.match(line):
            end = i
            while end + 1 < len(lines) and lines[end + 1].strip():
                end += 1
            out.append(prot.add("HTML", "\n".join(lines[i:end + 1])))
            i = end + 1
            continue
        out.append(line)
        i += 1
    return out


def protect(text: str) -> Tuple[str, Protected]:
    """(text with markers, the originals). Line endings become \\n."""
    prot = Protected()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    head: List[str] = []
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() in ("---", "..."):
                head = [prot.add("FM", "\n".join(lines[:j + 1]))]
                lines = lines[j + 1:]
                break
    lines = head + _fenced(lines, prot)
    lines = [prot.add("REF", ln) if REF_RE.match(ln) else ln for ln in lines]
    text = "\n".join(lines)
    text = INLINE_CODE_RE.sub(lambda m: prot.add("IC", m.group(0)), text)
    text = IMAGE_RE.sub(lambda m: prot.add("IMG", m.group(0)), text)
    text = LINK_RE.sub(lambda m: f"[{m.group(1)}]({prot.add('URL', m.group(2))})", text)

    def bare(m: "re.Match[str]") -> str:
        url = m.group(0)
        tail = ""
        while url and url[-1] in TRAILING:
            url, tail = url[:-1], url[-1] + tail
        return prot.add("URL", url) + tail if url else m.group(0)
    text = URL_RE.sub(bare, text)
    text = CITE_RE.sub(lambda m: prot.add("CITE", m.group(0)), text)
    text = FOOTNOTE_RE.sub(lambda m: prot.add("FN", m.group(0)), text)
    return text, prot


# -- when a request needs parts -------------------------------------------------------------------------------------------

GENERAL_REPLY_TOKENS = 10000        # the reply length taken when none is set for the model or provider and none was measured
WORDS_PER_TOKEN_PERCENT = 60        # the words a token makes, in percent, when none is set


@dataclass(frozen=True)
class Capacity:
    """What one reply of the model or provider in use holds: its length in tokens (set by hand for it, else measured, else the general number) and
    the words a token makes. A text longer than `words` is written in parts, each at most `words` long, and the tokens shown are these words
    turned back. Words and tokens are converted here and nowhere else (serve/lengthprobe.py and the provider's record hold the two numbers)."""
    tokens: int = GENERAL_REPLY_TOKENS
    percent: int = WORDS_PER_TOKEN_PERCENT

    @property
    def words(self) -> int:
        return max(1, int(self.tokens * self.percent / 100))

    def tokens_for(self, words: float) -> int:
        return int(round(words * 100 / self.percent))


def capacity(limit: int = 0, percent: int = 0) -> Capacity:
    """The capacity of a route from its numbers (0: not set): the declared, else the measured length, else the general one."""
    return Capacity(int(limit) if limit and limit > 0 else GENERAL_REPLY_TOKENS, int(percent) if percent and percent > 0 else WORDS_PER_TOKEN_PERCENT)


WORDS_ASKED_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:[.,' ]\d{3})+|\d+(?:[.,]\d+)?)\s*(k\b)?\s*(?:-\s*)?(?:words?|parole|palabras|mots|wörter|palavras)\b", re.I)
PAGES_ASKED_RE = re.compile(r"(?<![\w.])(\d+)\s*(?:pages?|pagine|páginas|paginas|seiten)\b", re.I)
WORDS_PER_PAGE = 450
WRITE_VERB_RE = re.compile(r"\b(?:write|draft|compose|scrivi|scrivimi|redigi|stendi|prepara|genera|escribe|écris|schreibe)\b", re.I)
CHAPTER_RE = re.compile(r"\b(?:chapters?|capitol[oi])\b", re.I)
KIND_RE = re.compile(r"\b(?:report|relazione|rapporto|saggio|essay|ebook|libro|book|article|articolo|tesi|guida|guide|racconto|story)\b", re.I)
TRANSLATE_RE = re.compile(r"\b(?:translate|traduci|traduzione|traducir|traduire|übersetze)\b", re.I)
REWRITE_RE = re.compile(r"\b(?:rewrite|riscrivi|riscrittura|riformula|reescribe|réécris|umschreiben)\b", re.I)
ANALYSE_RE = re.compile(r"\b(?:analy[sz]e|analysis|analizza|analisi|riassumi|summari[sz]e)\b", re.I)


def request_language(text: str) -> str:
    """The language of a request, or '' when it cannot be told (a short request is judged from fewer words than a long text)."""
    return detect_language(text, min_words=4)


ASKED_BAND = (0.8, 1.25)            # a length the person stated is an order of magnitude: a text within this share of it is right
EXACT_BAND = (0.97, 1.03)           # the same when the person wrote that the length is exact
EXACT_RE = re.compile(r"\b(exactly|precisely|exact|esattamente|precisamente|di preciso|esatte|esatti)\b", re.I)


def asks_exactly(text: str) -> bool:
    """Whether the request says its length is exact; without that, a stated length is approximate."""
    return isinstance(text, str) and bool(EXACT_RE.search(text))


def length_band(words: int, exact: bool = False) -> Tuple[int, int]:
    """The least and the most words of a text that was asked about `words` long and is right."""
    low, high = EXACT_BAND if exact else ASKED_BAND
    return int(words * low), int(math.ceil(words * high))


def asked_words(text: str) -> int:
    """The length a request asks for, in words ("10,000 words", "10.000 parole", "20 pages"); 0 when it names none."""
    best = 0
    for m in WORDS_ASKED_RE.finditer(text):
        raw = re.sub(r"[.,' ](?=\d{3}\b)", "", m.group(1))
        try:
            value = float(raw.replace(",", ".")) * (1000 if m.group(2) else 1)
        except ValueError:
            continue
        best = max(best, int(value))
    for m in PAGES_ASKED_RE.finditer(text):
        best = max(best, int(m.group(1)) * WORDS_PER_PAGE)
    return best


HINT_RE = re.compile(r"\n*\[long answer:([^\]\n]*)\][ \t]*$")
FEW_WORDS = 8                       # a message this short that names no text and no length (thanks, a go-ahead) asks for none


def asks_for_text(text: str) -> bool:
    """Whether a message could be asking for a text to be written: it is more than a few words, or it names a writing, a kind of text, its
    chapters or a length. A control left on for a whole conversation writes nothing for a message that is none of these."""
    return (count_words(text) > FEW_WORDS or bool(WRITE_VERB_RE.search(text) or KIND_RE.search(text) or CHAPTER_RE.search(text) or TRANSLATE_RE.search(text)
                                                  or REWRITE_RE.search(text)) or asked_words(text) > 0)


SIZES = ("fixed", "heuristic", "hybrid")     # fixed: words is the target, as given. heuristic: no words at all, judged once the agent has looked at the
# request. hybrid: words bounds that same judgment instead of fixing it (serve/longflow.py's LongFlow, hint_words + stated)


def parse_hint(text: str, cap: Optional[Capacity] = None) -> Optional[Dict[str, Any]]:
    """The line the Agentic coding tab's Long answer control puts at the end of a message ("[long answer: mode=translate; words=5000; language=it]"):
    the request without it, the mode, the words and the other fields, or None when the message has no such line. `size` (a plain write only) is
    "fixed" when the line has no size field of its own, for a line from before this existed."""
    m = HINT_RE.search(text) if isinstance(text, str) else None
    if m is None:
        return None
    fields = {k.strip(): v.strip() for k, v in (p.split("=", 1) for p in m.group(1).split(";") if "=" in p)}
    body = text[:m.start()].rstrip()
    mode = fields.get("mode") if fields.get("mode") in MODES else "write"
    size = fields.get("size") if fields.get("size") in SIZES else "fixed"
    cap = cap or capacity()
    words = int(fields["words"]) if fields.get("words", "").isdigit() else max(count_words(body), cap.words)
    return {"mode": mode, "size": size, "words": words, "parts": chunk_count(words, 0, cap.words), "reason": "asked", "text": body, "fields": fields}


def detect_long_request(text: str, source_words: int = 0, cap: Optional[Capacity] = None) -> Optional[Dict[str, Any]]:
    """A request that needs parts, found by plain rules, or None. `source_words` are the words of an attached text; `cap`, what one reply of the
    route holds: a text longer than its words goes in parts. The answer holds the mode, the words the text will have, the number of parts and why."""
    if not isinstance(text, str) or not text.strip():
        return None
    cap = cap or capacity()
    typed, asked = count_words(text), asked_words(text)
    size = max(typed, source_words)

    def over(words: int, times: int = 1) -> bool:
        return words > times * cap.words

    def found(mode: str, words: int, reason: str) -> Dict[str, Any]:
        return {"mode": mode, "words": words, "tokens": cap.tokens_for(words), "parts": chunk_count(words, 0, cap.words), "reason": reason}
    if TRANSLATE_RE.search(text) or REWRITE_RE.search(text):
        mode = "translate" if TRANSLATE_RE.search(text) else "rewrite"
        return found(mode, size, "source") if over(size) else None
    if ANALYSE_RE.search(text) and over(size, 2):
        return found("write", size // 2, "source")
    if over(asked) and (WRITE_VERB_RE.search(text) or CHAPTER_RE.search(text) or KIND_RE.search(text) or over(asked, 2)):       # twice the threshold needs no writing verb
        if length_band(asked, asks_exactly(text))[0] <= cap.words:
            return None                                     # one reply may still be right within the band of the length: it is tried in one go
        return {**found("write", asked, "length"), "auto": True}       # not even the low end of the band fits one reply: the parts start at once
    return None


NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
                "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12}
PIECE_NOUNS = {"chapter": "chapter", "chapters": "chapter", "capitoli": "chapter", "section": "section", "sections": "section", "sezioni": "section",
               "article": "article", "articles": "article", "articoli": "article", "essay": "essay", "essays": "essay", "saggi": "essay",
               "story": "story", "stories": "story", "racconti": "story", "lesson": "lesson", "lessons": "lesson", "lezioni": "lesson",
               "post": "post", "posts": "post", "part": "part", "parts": "part", "parti": "part"}
PIECE_LABEL = {"en": {"chapter": "Chapter", "section": "Section", "article": "Article", "essay": "Essay", "story": "Story", "lesson": "Lesson",
                      "post": "Post", "part": "Part"},
               "it": {"chapter": "Capitolo", "section": "Sezione", "article": "Articolo", "essay": "Saggio", "story": "Racconto", "lesson": "Lezione",
                      "post": "Post", "part": "Parte"}}
PIECE_RE = re.compile(r"(?<![\w.])(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\s+(?:[\w'-]+\s+){0,2}?(" + "|".join(sorted(PIECE_NOUNS, key=len, reverse=True)) + r")\b", re.I)
LIST_ITEM_RE = re.compile(r"^[ \t]*(?:\d{1,2}[.)]|[-*\u2022])[ \t]+(\S.*)$", re.M)
PIECES_RANGE = (2, 40)
PIECE_TITLE_CHARS = 80


def separate_texts(text: str) -> Optional[Dict[str, Any]]:
    """A request for several texts that stand apart ("write the 10 chapters", "scrivi dodici capitoli"): the kind, the count and a title for each
    (the items of a numbered list when it has as many as the count, else "Chapter 1", ...); None when it does not ask to write or names no count."""
    if not isinstance(text, str) or not WRITE_VERB_RE.search(text):
        return None
    m = PIECE_RE.search(text)
    if m is None:
        return None
    raw = m.group(1).lower()
    count = int(raw) if raw.isdigit() else NUMBER_WORDS[raw]
    if not PIECES_RANGE[0] <= count <= PIECES_RANGE[1]:
        return None
    kind = PIECE_NOUNS[m.group(2).lower()]
    items = [" ".join(i.split())[:PIECE_TITLE_CHARS] for i in LIST_ITEM_RE.findall(text)]
    label = PIECE_LABEL["it" if request_language(text) == "it" else "en"][kind]
    titles = items[:count] if len(items) >= count else [f"{label} {i}" for i in range(1, count + 1)]
    return {"kind": kind, "count": count, "titles": titles}


TARGET_RE = re.compile(r"\b(?:into|in|to|a|en|al|ins|auf|para|vers|em)\s+(" + "|".join(sorted(map(re.escape, LANGUAGE_NAMES), key=len, reverse=True)) + r")\b", re.I)
INSTRUCTION_WORDS = 60              # a request's first paragraph is its instruction when it is this short and the source follows


def target_language(text: str) -> str:
    """The language a request names as the one to translate into ("into Italian", "in inglese"), as a code; '' when it names none."""
    m = TARGET_RE.search(text[:400])
    return language_code(m.group(1)) if m else ""


def split_request(text: str) -> Tuple[str, str]:
    """(instruction, source) of a translate or rewrite request that holds both: the first paragraph when it is short and a text follows it;
    otherwise ('', the whole request)."""
    head, sep, rest = text.strip().partition("\n\n")
    if sep and rest.strip() and 0 < len(head.split()) <= INSTRUCTION_WORDS:
        return head.strip(), rest.strip()
    return "", text.strip()


# -- splitting -----------------------------------------------------------------------------------------------------

def count_words(text: str) -> int:
    return len(MARK_RE.sub(" ", text).split())


HEADING_RE = re.compile(r"^#{1,6}\s")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
TABLE_RE = re.compile(r"^\s*\|")


def split_units(text: str) -> List[str]:
    """Paragraphs, headings, tables, lists (with their continuation lines) and block markers, in order. A unit is never cut."""
    lines = text.split("\n")
    units: List[List[str]] = []
    cur: List[str] = []

    def close() -> None:
        nonlocal cur
        while cur and not cur[-1].strip():
            cur.pop()
        if cur:
            units.append(cur)
        cur = []
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = FENCE_RE.match(line)
        if fence:                          # a code block left in the text (protect off) is one unit, blank lines and all
            close()
            marker = fence.group(1)
            j = i + 1
            while j < len(lines) and not (len(lines[j].strip()) >= len(marker) and set(lines[j].strip()) == {marker[0]}):
                j += 1
            units.append(lines[i:j + 1])
            i = j + 1
            continue
        if not line.strip():
            nxt = next((x for x in lines[i + 1:] if x.strip()), "")
            if cur and LIST_RE.match(cur[0]) and nxt and (LIST_RE.match(nxt) or nxt[:1] in (" ", "\t")):
                cur.append(line)           # a list goes on after a blank line
            else:
                close()
            i += 1
            continue
        if HEADING_RE.match(line):
            close()
            units.append([line])
            i += 1
            continue
        if cur and bool(TABLE_RE.match(line)) != bool(TABLE_RE.match(cur[0])):
            close()
        cur.append(line)
        i += 1
    close()
    return ["\n".join(u) for u in units]


def _split_sentences(unit: str, limit: int) -> List[str]:
    """A paragraph over `limit` words, cut at sentence ends (and at words when it has none)."""
    pieces: List[str] = []
    for sentence in re.split(r"(?<=[.!?…])\s+", unit):
        words = sentence.split()
        while len(words) > limit:
            pieces.append(" ".join(words[:limit]))
            words = words[limit:]
        if words:
            pieces.append(" ".join(words))
    out: List[str] = []
    cur: List[str] = []
    for piece in pieces:
        if cur and sum(map(count_words, cur)) + count_words(piece) > limit:
            out.append(" ".join(cur))
            cur = []
        cur.append(piece)
    if cur:
        out.append(" ".join(cur))
    return out


def _split_block(unit: str, soft: int) -> List[str]:
    """A table or code block of more than `soft` words as pieces of about `soft` words (tadamoo/markdown_chunks.py)."""
    limit = max(200, int(len(unit) * soft / max(1, count_words(unit))))
    try:
        return split_markdown(unit, limit)
    except ValueError:
        return [unit]


def pack(units: List[str], soft: int) -> List[str]:
    """Segments of about `soft` words from whole units. A heading stays with the unit after it; a table stays whole."""
    hard = int(soft * 1.4)
    glued: List[str] = []
    for u in units:
        if glued and HEADING_RE.match(glued[-1]) and "\n" not in glued[-1] and not HEADING_RE.match(u):
            glued[-1] = glued[-1] + "\n\n" + u
        else:
            glued.append(u)
    flat: List[str] = []
    for u in glued:
        if count_words(u) > hard and (TABLE_RE.match(u) or FENCE_RE.match(u)):
            flat.extend(_split_block(u, soft))                  # a table or code block over the limit: cut at rows or lines, header or fence repeated
        elif count_words(u) > hard and not LIST_RE.match(u):
            flat.extend(_split_sentences(u, soft))
        elif count_words(u) > hard and LIST_RE.match(u):
            items = re.split(r"\n(?=\s*(?:[-*+]|\d+[.)])\s)", u)
            cur: List[str] = []
            for it in items:
                if cur and sum(map(count_words, cur)) + count_words(it) > soft:
                    flat.append("\n".join(cur))
                    cur = []
                cur.append(it)
            flat.append("\n".join(cur))
        else:
            flat.append(u)
    segments: List[str] = []
    cur2: List[str] = []
    words = 0
    for u in flat:
        w = count_words(u)
        if cur2 and words + w > hard:
            segments.append("\n\n".join(cur2))
            cur2, words = [], 0
        cur2.append(u)
        words += w
        if words >= soft:
            segments.append("\n\n".join(cur2))
            cur2, words = [], 0
    if cur2:
        if segments and words < soft * 0.25 and count_words(segments[-1]) + words <= hard * 1.2:
            segments[-1] += "\n\n" + "\n\n".join(cur2)      # a short tail joins the segment before it
        else:
            segments.append("\n\n".join(cur2))
    return segments


# -- language and shape checks -------------------------------------------------------------------------------------

def language_code(name: Any) -> str:
    """A language as a two-letter code when it is one of the known ones, else ''."""
    if not isinstance(name, str):
        return ""
    key = name.strip().lower()
    return key if key in LANGUAGES else LANGUAGE_NAMES.get(key, "")


def detect_language(text: str, min_words: int = 30) -> str:
    """The language of a text when it is clearly one of the known ones, else ''."""
    words = [w.lower() for w in re.findall(r"[^\W\d_]+", MARK_RE.sub(" ", text))]
    if len(words) < min_words:
        return ""
    scores = sorted(((sum(1 for w in words if w in set(sw)) / len(words), code) for code, sw in STOPWORDS.items()), reverse=True)
    (best, code), (second, _) = scores[0], scores[1]
    return code if best >= 0.12 and best >= second * 1.4 else ""


def table_shapes(text: str) -> List[int]:
    """The column count of each table in order (a run of lines that start with a pipe)."""
    shapes: List[int] = []
    run: List[str] = []
    for line in text.split("\n") + [""]:
        if TABLE_RE.match(line):
            run.append(line)
        else:
            if run:
                cols = {len(re.sub(r"\\\|", "", r).strip().strip("|").split("|")) for r in run}
                shapes.append(next(iter(cols)) if len(cols) == 1 else -1)
            run = []
    return shapes


def heading_levels(text: str) -> List[int]:
    return [len(m.group(1)) for m in re.finditer(r"^(#{1,6})\s", text, re.M)]


def ends_midword(text: str) -> bool:
    """A paragraph that ends on a letter with no closing mark: the model ended its turn inside a sentence."""
    lines = [ln for ln in text.rstrip().split("\n") if ln.strip()]
    if not lines:
        return False
    last = lines[-1].strip()
    if HEADING_RE.match(last) or LIST_RE.match(last) or last[:1] in "|>`" or last.endswith("⟧") or len(last.split()) < 5:
        return False
    return last[-1].isalpha()


def ngram_repeat_ratio(text: str, n: int = 6) -> float:
    """The share of the text's n-word groups that already appeared earlier in it."""
    words = MARK_RE.sub(" ", text).lower().split()
    if len(words) < n * 4:
        return 0.0
    seen: set = set()
    repeated = 0
    total = len(words) - n + 1
    for i in range(total):
        gram = tuple(words[i:i + n])
        if gram in seen:
            repeated += 1
        seen.add(gram)
    return repeated / total


def trim_overlap(previous: str, new: str, minimum: int = 8) -> str:
    """`new` without the words at its start that repeat the end of `previous` (the model began a little early)."""
    before = previous.split()[-ANCHOR_WORDS:]
    after = new.split()
    for k in range(min(len(before), len(after), 60), minimum - 1, -1):
        if before[-k:] == after[:k]:
            rest = new.lstrip()
            for _ in range(k):
                rest = rest.split(None, 1)[1] if len(rest.split(None, 1)) > 1 else ""
            return rest
    return new


LEAK_RE = re.compile(r"^\s*(?:sure|certainly|of course|here(?:'s| is| are)|ecco\b|claro|voici|hier ist)|part \d+ of \d+|"
                     r"write only the part|source of this part|previous part", re.I)


@dataclass
class Issue:
    code: str
    detail: str = ""
    hard: bool = True
    retry: bool = True

    def as_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "detail": self.detail, "hard": self.hard}


def check_segment(out: str, *, source: str = "", expected_marks: Optional[List[str]] = None, finish: str = "stop",
                  lo: float = 0.0, hi: float = 0.0, language: str = "", mode: str = "write",
                  earlier: str = "", glossary: Optional[Dict[str, str]] = None) -> List[Issue]:
    """What is wrong with a segment's text (markers still in it), found by plain code. `expected_marks` are the markers of the
    source segment, in order; `lo` and `hi` bound the words; `earlier` is the text before this segment."""
    issues: List[Issue] = []
    if not out.strip():
        return [Issue("empty", "the segment has no text")]
    if finish == "length":
        issues.append(Issue("truncated", "the output limit ended the segment"))
    elif ends_midword(out):
        issues.append(Issue("cut_midword", "the segment ends in the middle of a sentence"))
    found = marks_in(out)
    expected = list(expected_marks or [])
    missing = [m for m in expected if m not in found]
    extra = sorted({m for m in found if m not in expected})
    doubled = sorted({m for m in found if found.count(m) > 1})
    if missing:
        issues.append(Issue("markers_missing", "missing " + ", ".join(f"⟦{m}⟧" for m in missing[:8])))
    if extra or doubled:
        issues.append(Issue("markers_extra", "unknown or repeated " + ", ".join(f"⟦{m}⟧" for m in (extra + doubled)[:8])))
    if not missing and not extra and not doubled:
        blocks = lambda ms: [m for m in ms if re.sub(r"\d+$", "", m) in BLOCK_KINDS]
        if blocks(found) != blocks(expected):
            issues.append(Issue("markers_order", "block markers are not in their order"))
    words = count_words(out)
    if hi and words > hi:
        issues.append(Issue("too_long", f"{words} words, over {int(hi)}", hard=False, retry=False))
    if lo and words < lo:
        issues.append(Issue("too_short", f"{words} words, under {int(lo)}", hard=False, retry=False))
    if language and words >= 30:
        seen = detect_language(out)
        if seen and seen != language:
            issues.append(Issue("language", f"written in {LANGUAGES[seen]}, not {LANGUAGES[language]}"))
    if LEAK_RE.search(out[:200]) or LEAK_RE.search(MARK_RE.sub("", out)[-200:]):
        issues.append(Issue("leaked", "the text holds a remark about the task or the instructions"))
    if ngram_repeat_ratio(out) > 0.3:
        issues.append(Issue("repeated", "the text repeats itself"))
    paragraphs = [p.strip() for p in earlier.split("\n\n") if len(p.strip()) > 80]
    if paragraphs and any(p.strip() in paragraphs for p in out.split("\n\n") if len(p.strip()) > 80):
        issues.append(Issue("duplicate", "a paragraph of an earlier segment is written again"))
    if sum(1 for ln in out.split("\n") if FENCE_RE.match(ln)) % 2:
        issues.append(Issue("fence", "a code fence is not closed"))
    shapes = table_shapes(out)
    if -1 in shapes or (source and table_shapes(source) != shapes):
        issues.append(Issue("table", "a table changed shape"))
    if mode == "translate":
        if source and heading_levels(source) != heading_levels(out):
            issues.append(Issue("headings", "the headings differ from the source", hard=False, retry=False))
        lost = [n for n in dict.fromkeys(re.findall(r"\d[\d.,]*\d|\d", MARK_RE.sub(" ", source))) if n not in out]
        if lost:
            issues.append(Issue("numbers", "numbers of the source not found: " + ", ".join(lost[:5]), hard=False, retry=False))
        absent = [f"{k} -> {v}" for k, v in (glossary or {}).items() if k.lower() in source.lower() and v.lower() not in out.lower()]
        if absent:
            issues.append(Issue("glossary", "glossary terms not used: " + "; ".join(absent[:4]), hard=False, retry=False))
    return issues


# -- request ---------------------------------------------------------------------------------------------------------

@dataclass
class Spec:
    mode: str = "write"
    task: str = ""                      # write: what to write; translate and rewrite: what to do
    source: str = ""                    # translate and rewrite: the text
    target_words: int = 0
    language: str = ""                  # code when known, else as the person wrote it
    style: str = ""
    glossary: Dict[str, str] = field(default_factory=dict)
    segment_words: int = 0              # 0: the words a part holds (part_max)
    part_max: int = 0                   # the most words a part is planned at; 0: the general capacity's
    words_percent: int = 0              # the words a token makes, in percent; 0: the general one
    sections: int = 0
    headings: Optional[bool] = None
    retries: int = 1
    protect: bool = True
    max_segments: int = 0               # the most parts a text may be planned in, written by the person; 0: no limit (`segments_cap`)
    max_seconds: float = 0.0
    context_tokens: int = 0
    end_turn_bias: Optional[float] = None
    outline: List[Dict[str, Any]] = field(default_factory=list)     # sections the caller planned: heading, goal, target_words, key_points
    title: str = ""
    exact: bool = False                 # the request said the length is exact: the band around it is narrow
    declared: bool = False              # the request stated the length (or gave the plan), so nothing is asked of the model about it

    def part_cap(self) -> int:
        """The most words a part is planned at."""
        return self.part_max or capacity().words

    def tokens_for(self, words: float) -> int:
        """The tokens that many words take, at the words a token makes for this text's route."""
        return Capacity(percent=self.words_percent or WORDS_PER_TOKEN_PERCENT).tokens_for(words)

    def segments_cap(self) -> int:
        """The most parts this text may be planned in."""
        return self.max_segments or math.inf

    def segment(self) -> int:
        """The words a segment aims at: the request's, else what a part holds."""
        return self.segment_words or self.part_cap()

    @staticmethod
    def from_request(raw: Any, task_text: str = "", cap: Optional[Capacity] = None) -> "Spec":
        """The long-answer options of a request (`true` for the defaults). LongformError for anything the mode cannot take."""
        if raw is True:
            raw = {}
        if not isinstance(raw, dict):
            raise LongformError("long_answer: true or an object")
        known = {"mode", "task", "instruction", "source", "target_words", "exact", "target_language", "language", "style", "glossary",
                 "segment_words", "sections", "headings", "retries", "protect", "max_segments", "max_seconds", "context_tokens",
                 "end_turn_bias", "outline", "title", "size"}
        unknown = sorted(set(raw) - known)
        if unknown:
            raise LongformError(f"long_answer: unknown field {unknown[0]!r}")
        size = raw.get("size", "fixed")
        if size not in SIZES:
            raise LongformError(f"long_answer.size: one of {', '.join(SIZES)}")

        def number(key: str, lo: float, hi: float, default: float, whole: bool = True) -> Any:
            v = raw.get(key)
            if v is None:
                return default
            if isinstance(v, bool) or not isinstance(v, (int, float)) or (whole and int(v) != v) or not lo <= v <= hi:
                raise LongformError(f"long_answer.{key}: a {'whole ' if whole else ''}number from {lo:g} to {hi:g}")
            return int(v) if whole else float(v)
        mode = {"generate": "write"}.get(raw.get("mode") or "write", raw.get("mode") or "write")
        if mode not in MODES:
            raise LongformError(f"long_answer.mode: one of {', '.join(MODES)}")
        for key in ("task", "instruction", "source", "target_language", "language", "style"):
            if raw.get(key) is not None and not isinstance(raw[key], str):
                raise LongformError(f"long_answer.{key}: text")
        outline = clean_outline(raw.get("outline"))
        if outline and mode != "write":
            raise LongformError("long_answer.outline: only for write")
        glossary = raw.get("glossary") or {}
        if not isinstance(glossary, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in glossary.items()):
            raise LongformError("long_answer.glossary: an object of terms and their translations")
        text = (raw.get("task") or raw.get("instruction") or "").strip()
        source = (raw.get("source") or "").strip()
        target = number("target_words", MIN_WORDS, math.inf, 0)
        if mode == "write":
            text = text or task_text.strip()
            fallback = 0 if size == "heuristic" else (cap or capacity()).words           # heuristic judges freely: no number fills in behind its back
            target = target or (sum(r["target_words"] for r in outline if r["target_words"]) if outline else 0) or fallback
            if not text:
                raise LongformError("long_answer: write needs a task (the last user message, or `task`)")
        else:
            source = source or task_text.strip()
            if not source:
                raise LongformError(f"long_answer: {mode} needs the text in `source` (or as the last user message)")
            if mode == "translate" and not (raw.get("target_language") or raw.get("language")):
                raise LongformError("long_answer: translate needs `target_language`")
            if mode == "rewrite" and not text:
                raise LongformError("long_answer: rewrite needs `instruction` (what to change)")
        lang = (raw.get("target_language") or raw.get("language") or "").strip()
        retries = number("retries", 0, RETRIES_MAX, 1)
        headings = raw.get("headings")
        if headings is not None and not isinstance(headings, bool):
            raise LongformError("long_answer.headings: true or false")
        if not isinstance(raw.get("protect", True), bool):
            raise LongformError("long_answer.protect: true or false")
        bias = raw.get("end_turn_bias")
        if bias is not None and (isinstance(bias, bool) or not isinstance(bias, (int, float)) or not -20 <= bias <= 0):
            raise LongformError("long_answer.end_turn_bias: a number from -20 to 0")
        return Spec(mode=mode, task=text, source=source, target_words=target, language=language_code(lang) or lang,
                    style=(raw.get("style") or "").strip(), glossary=dict(glossary),
                    segment_words=number("segment_words", 1, (cap or capacity()).words, 0),
                    part_max=cap.words if cap else 0, words_percent=cap.percent if cap else 0,
                    sections=number("sections", 0, math.inf, 0), headings=headings, retries=retries,
                    protect=raw.get("protect", True), max_segments=number("max_segments", 1, math.inf, 0),
                    max_seconds=number("max_seconds", 0, 86400 * 7, 0.0, whole=False), context_tokens=number("context_tokens", 0, 10 ** 8, 0),
                    end_turn_bias=float(bias) if bias is not None else None, outline=outline,
                    title=" ".join(str(raw.get("title") or "").split())[:160],
                    exact=bool(raw.get("exact")) or asks_exactly(text),
                    declared=mode == "write" and size == "fixed" and (raw.get("target_words") is not None or bool(outline)))


@dataclass
class Segment:
    index: int
    heading: str = ""
    goal: str = ""
    points: List[str] = field(default_factory=list)
    source: str = ""                    # masked source of this segment (translate, rewrite)
    words: int = 0                      # the words it should have
    marks: List[str] = field(default_factory=list)
    rows: List[Tuple[int, str, bool]] = field(default_factory=list)     # outline sections it covers: (number, heading, begins here)
    instruction: str = ""               # the exact task for the writer of this part, when the planner handed one over
    sections: List[Dict[str, Any]] = field(default_factory=list)       # the planned sections it covers, as `resplit` cut them (their own tasks and points)


# -- the plan ----------------------------------------------------------------------------------------------------------

def outline_request(spec: Spec, sections: int) -> str:
    return (f"Plan a text of about {spec.target_words} words in {sections} sections, to be written one section at a time.\n"
            f"Task: {spec.task}\n"
            + (f"Language: {LANGUAGES.get(spec.language, spec.language)}.\n" if spec.language else "")
            + 'Reply with only a JSON object: {"title": string, "sections": [{"heading": string, "goal": string, '
              '"target_words": integer, "key_points": [string]}]}. The sections follow each other without overlap and cover the task.')


def parse_outline(text: str, sections: int, target_words: int) -> Optional[Tuple[str, List[Segment]]]:
    """(title, segments) from a model's outline reply, or None when it holds no usable one. Words are scaled to the target."""
    decoder = json.JSONDecoder()
    for start in (m.start() for m in re.finditer(r"\{", text)):
        try:
            obj, _ = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        rows = obj.get("sections") if isinstance(obj, dict) else None
        if not isinstance(rows, list) or not 1 <= len(rows) <= max(2 * sections, 8):
            continue
        segments: List[Segment] = []
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not isinstance(row.get("heading", ""), str):
                break
            pts = row.get("key_points") if isinstance(row.get("key_points"), list) else []
            w = row.get("target_words")
            segments.append(Segment(i, heading=" ".join(str(row.get("heading") or "").split())[:120],
                                    goal=" ".join(str(row.get("goal") or "").split())[:400],
                                    points=[" ".join(str(p).split())[:200] for p in pts[:8]],
                                    words=int(w) if isinstance(w, (int, float)) and not isinstance(w, bool) and w > 0 else 0))
        else:
            total = sum(s.words for s in segments)
            for s in segments:
                s.words = int(round(s.words * target_words / total)) if total and s.words else target_words // len(segments)
            return (" ".join(str(obj.get("title") or "").split())[:160], segments)
    return None


def clean_outline(raw: Any) -> List[Dict[str, Any]]:
    """A caller's outline as rows {heading, goal, target_words, key_points}; LongformError for one that is not a list of sections."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not 1 <= len(raw) <= 200:
        raise LongformError("long_answer.outline: a list of 1 to 200 sections")
    rows = []
    for i, row in enumerate(raw, 1):
        if not isinstance(row, dict):
            raise LongformError(f"long_answer.outline[{i}]: an object with heading, goal, target_words, key_points")
        words = row.get("target_words")
        if words is not None and (isinstance(words, bool) or not isinstance(words, (int, float)) or words < 0):
            raise LongformError(f"long_answer.outline[{i}].target_words: a positive number")
        points = row.get("key_points") if isinstance(row.get("key_points"), list) else []
        rows.append({"heading": " ".join(str(row.get("heading") or "").split())[:120], "goal": " ".join(str(row.get("goal") or "").split())[:400],
                     "target_words": int(words or 0), "key_points": [" ".join(str(p).split())[:200] for p in points[:8]]})
    return rows


def chunk_count(total_words: int, chunk_words: int = 0, part_max: int = 0) -> int:
    """How many parts a text of `total_words` is written in: parts of `chunk_words` (0: what a part holds), kept within what a part holds
    (`part_max`, 0: the general threshold's)."""
    cap = part_max or capacity().words
    size = min(chunk_words or cap, cap)
    n = max(1, round(total_words / size))
    while total_words / n > cap:
        n += 1
    return n


def next_size(seen: List[Tuple[int, int]], size: int, full: int, cut: bool, boost: float) -> Tuple[int, bool, float]:
    """(the size the parts still to write are planned at, whether they were cut, how much more to ask of a part than it is planned at), from
    (words written, words planned) of the parts since the plan last changed. One short part is noise; the middle of the last REPLAN_PARTS
    decides. Under the band of a length the parts are cut once to what they wrote; still under it after the cut, the model writes a share of
    what it is asked rather than a fixed amount, so the parts keep their size and are asked for more by that share. At the top of the band
    after a cut they grow back by that band, up to the size a part holds."""
    if len(seen) < REPLAN_PARTS:
        return size, cut, boost
    last = seen[-REPLAN_PARTS:]
    share = sorted(w / a for w, a in last if a)[len(last) // 2]
    wrote = sorted(w for w, _a in last)[len(last) // 2]
    if share < ASKED_BAND[0]:
        if not cut:
            return max(1, min(size, wrote)), True, boost
        return size, cut, boost / share
    if size < full and share >= 1.0:
        return min(full, int(size * ASKED_BAND[1])), cut, boost
    return size, cut, boost


def _sections_of(p: Segment, k: int) -> List[Dict[str, Any]]:
    """The planned sections a part covers, as resplit keeps them: each with its own task and points, never the merged text of a part."""
    if p.sections:
        return [dict(s, points=list(s["points"])) for s in p.sections]
    begun = bool(p.rows) and not any(first for _n, _h, first in p.rows)
    return [{"key": ("part", k), "heading": p.heading, "goal": p.goal, "instruction": p.instruction, "points": list(p.points), "words": p.words,
             "begun": begun}]


def resplit(parts: List[Segment], size: int, missing: int = 0) -> List[Segment]:
    """The parts still to be written, cut again so that none has more words than `size`: the number of parts follows from the words left plus
    the `missing` ones of the part just written. Each new part takes the planned sections that fall in its share with their own tasks; a
    section written over several parts gives each of them its share of the points and says which share it is, so no part is asked to
    write the whole section again."""
    merged: List[Dict[str, Any]] = []
    by_key: Dict[Any, Dict[str, Any]] = {}
    for k, p in enumerate(parts):
        for s in _sections_of(p, k):
            if s["key"] in by_key:
                m = by_key[s["key"]]
                m["words"] += s["words"]
                m["points"] += [x for x in s["points"] if x not in m["points"]]
            else:
                by_key[s["key"]] = s
                merged.append(s)
    rows = [{"heading": m["heading"], "goal": m["goal"], "target_words": m["words"], "key_points": []} for m in merged]
    out = chunks_from_outline(rows, sum(m["words"] for m in merged) + max(0, missing), size, size)
    cover: Dict[int, List[int]] = {}
    for i, seg in enumerate(out):
        for r, _h, _first in seg.rows:
            cover.setdefault(r - 1, []).append(i)
    for i, seg in enumerate(out):
        rows_, goals, tasks, secs, points = [], [], [], [], []
        for r, heading, first in seg.rows:
            m = merged[r - 1]
            mine = cover[r - 1]
            j, n = mine.index(i), len(mine)
            starts = first and not m["begun"]
            share = m["points"][j * len(m["points"]) // n:(j + 1) * len(m["points"]) // n] if n > 1 else list(m["points"])
            rows_.append((r, heading, starts))
            goal = m["goal"] or m["heading"]
            goals.append(goal if starts else f"Continue: {goal}")
            task = m["instruction"]
            if task and n > 1:
                task += (f"\n(Share {j + 1} of {n} of this section: write only this share, with the points listed for this part"
                         + ("" if starts else ", going on from where the text stops") + ".)")
            tasks.append(task)
            points += [x for x in share if x not in points]
            secs.append({**m, "points": share, "words": int(round(m["words"] / n)), "begun": m["begun"] or j > 0})
        seg.rows, seg.points, seg.sections = rows_, points, secs
        seg.goal = " | ".join(goals)
        seg.instruction = "\n".join(t for t in dict.fromkeys(tasks) if t)
        seg.heading = next((h for _n, h, first in rows_ if first and h), "")
    return out


def chunks_from_outline(rows: List[Dict[str, Any]], total_words: int, chunk_words: int = 0, part_max: int = 0) -> List[Segment]:
    """The parts of a planned text: the number comes from the total, and each part takes the sections that fall in its share of the words
    (a section longer than a part is written over several, a short one shares a part with its neighbours)."""
    n = chunk_count(total_words, chunk_words, part_max)
    known = sum(r["target_words"] for r in rows)
    sizes = [r["target_words"] * total_words / known if known and r["target_words"] else total_words / len(rows) for r in rows]
    scale = total_words / (sum(sizes) or 1)
    sizes = [x * scale for x in sizes]
    starts = [sum(sizes[:i]) for i in range(len(rows))]
    share = total_words / n
    chosen: List[List[int]] = [[] for _ in range(n)]
    for r, (a, size) in enumerate(zip(starts, sizes)):
        b = a + size
        lap = [max(0.0, min(b, (i + 1) * share) - max(a, i * share)) for i in range(n)]
        hit = [i for i in range(n) if lap[i] >= 0.05 * share or lap[i] >= 0.5 * size]
        for i in hit or [lap.index(max(lap))]:
            chosen[i].append(r)
    out: List[Segment] = []
    begun: set = set()
    for i, picked in enumerate(chosen):
        seg = Segment(i, words=int(round(share)))
        for r in picked:
            row = rows[r]
            first = r not in begun
            begun.add(r)
            seg.rows.append((r + 1, row["heading"], first))
            goal = row["goal"] or row["heading"]
            seg.goal = (seg.goal + " | " if seg.goal else "") + (goal if first else f"Continue: {goal}")
            seg.points += [p for p in row["key_points"] if p not in seg.points]
        seg.heading = next((h for _, h, first in seg.rows if first and h), "")
        out.append(seg)
    return out


def even_outline(spec: Spec, sections: int) -> List[Segment]:
    return [Segment(i, goal="Continue the text so that, with the other parts, it does the task.", words=spec.target_words // sections)
            for i in range(sections)]


def source_plan(spec: Spec, masked: str, prot: Protected) -> List[Segment]:
    """Translate and rewrite: the source blocks are the plan, and each block's length decides the length of its part."""
    pieces = pack(split_units(masked), spec.segment())
    total = sum(count_words(p) for p in pieces) or 1
    ratio = 1.0
    if spec.mode == "translate":
        ratio = LENGTH_RATIO.get((detect_language(MARK_RE.sub(" ", masked)), spec.language), 1.0)
    elif spec.target_words:
        ratio = spec.target_words / total
    return [Segment(i, source=p, words=max(1, int(round(count_words(p) * ratio))), marks=marks_in(p)) for i, p in enumerate(pieces)]


# -- prompts -----------------------------------------------------------------------------------------------------------

def brief(spec: Spec, plan: List[Segment], title: str = "") -> str:
    lang = LANGUAGES.get(spec.language, spec.language)
    rules = [
        "Write only the part asked in the current message: no preface, no notes, no remarks about the task.",
        "Start exactly where the previous part ended. Never restate earlier parts. Never summarise or conclude unless this is the last part.",
        "Copy every marker of the form ⟦NAME12⟧ unchanged, once each, in the same place. Never translate, explain or change a marker.",
        "Keep headings, lists, tables, numbering and Markdown structure. End the part after a whole paragraph, list item, table or code block, never inside one.",
        "Keep to the length asked for the part.",
    ]
    if spec.glossary:
        rules.append("Use the glossary terms exactly.")
    if lang:
        rules.append(f"Write in {lang}.")
    lines = ["You are writing one long text in separate parts, one part per message. Rules:"]
    lines += [f"{i}. {r}" for i, r in enumerate(rules, 1)]
    if spec.mode == "write":
        lines.append(f"\nTask: {spec.task}")
        if title:
            lines.append(f"Title: {title}")
        if spec.outline:
            lines.append("Plan of the whole text (it is written in parts, so keep to your part):")
            lines += [f"{i}. {r['heading'] + ': ' if r['heading'] else ''}{r['goal']}".rstrip()
                      + (f" (about {r['target_words']} words)" if r["target_words"] else "") for i, r in enumerate(spec.outline, 1)]
        elif any(s.heading or s.goal for s in plan):
            lines.append("Plan:")
            lines += [f"{s.index + 1}. {s.heading + ': ' if s.heading else ''}{s.goal}".rstrip() for s in plan]
    elif spec.mode == "translate":
        lines.append(f"\nTranslate the source into {lang}, part by part, faithfully and completely: every sentence, nothing added, "
                     "nothing left out.")
    else:
        lines.append(f"\nRewrite the source part by part. {spec.task}\nKeep the facts, the order and everything not asked to change.")
    if spec.style:
        lines.append(f"Style: {spec.style}")
    if spec.glossary:
        lines.append("Glossary:")
        lines += [f"- {k} => {v}" for k, v in spec.glossary.items()]
    return "\n".join(lines)


def segment_request(spec: Spec, seg: Segment, total: int, ask: int, headings: bool, anchor: str = "", done: Optional[List[str]] = None) -> str:
    k = seg.index + 1
    out = [f"Part {k} of {total}."]
    if done:
        out.append("Already written, one line per part:\n" + "\n".join(done))
    if spec.mode == "write":
        if seg.rows:
            out.append("Sections of the plan in this part, in order: " + "; ".join(
                f"{n}. {h or 'untitled'} ({'starts here' if first else 'continues from the previous part'})" for n, h, first in seg.rows))
        if headings:
            begins = [h for _, h, first in seg.rows if first and h] if seg.rows else ([seg.heading] if seg.heading else [])
            if begins:
                out.append("Write these headings where their sections start: " + ", ".join(f"`## {h}`" for h in begins) + ".")
        if seg.instruction:
            out.append("Your task for this part:\n" + seg.instruction)
        elif seg.goal:
            out.append(f"Goal: {seg.goal}")
        if seg.points:
            out.append("Key points:\n" + "\n".join(f"- {p}" for p in seg.points))
        out.append(f"Length: about {ask} words.")
        out.append("Begin the text." if k == 1 else "Restart exactly after the last text written. Do not summarise what came before.")
        out.append("This is the last part: close the text properly." if k == total else "Do not conclude.")
    else:
        what = "translation" if spec.mode == "translate" else "rewritten text"
        out.append("Source of this part (between the lines):\n-----\n" + seg.source + "\n-----")
        out.append(f"Output only the {what} of this part, about {ask} words.")
    if anchor:
        out.append("The text so far ends with (do not repeat it):\n-----\n" + anchor + "\n-----")
    return "\n".join(out)


def done_line(seg: Segment) -> str:
    """One line for a part already written, for the prompt of a layout that no longer carries the parts themselves."""
    label = "; ".join(h for _, h, _first in seg.rows if h) or seg.heading or seg.goal[:80] or "part"
    return f"{seg.index + 1}. {label[:120]} (done)"


def correction(issues: List[Issue]) -> str:
    return ("Correction: your previous attempt was rejected: " + "; ".join(f"{i.code} ({i.detail})" if i.detail else i.code for i in issues)
            + ". Write this part again, complete and correct, with every marker exactly once.")


CONTINUE_NOTE = "Continue exactly where you stopped. Do not repeat anything already written."
CONTINUE_LEFT = " This part was asked at about {target} words and has {have}: write about {left} more and bring it to its end."
CONTINUE_CLOSE = " This part was asked at about {target} words and has {have} already: bring it to its end now, in a paragraph or two."
CLOSE_SHARE = 0.1                       # with less than this share of a part's words left, a continuation is asked to close the part
MORE_NOTE = ("This part has {have} words and was planned at {target}: it is too short. Write about {add} more words that go right after its end and "
             "belong to this same part: develop what it covers further, with new detail, examples or steps that are not written yet. Write only the "
             "new text: no heading of another part, no summary, no conclusion, nothing already written.")
LONGER_NOTE = ("Your text of this part had {have} words and it must have at least {least} (it was planned at {target}). Write the whole part again, "
               "longer: develop every point further and keep its closing at the end.")
SHORTER_NOTE = ("Your text of this part had {have} words and it may have at most {most}. Write the whole part again, shorter, in about {target} words: "
                "keep every point, their order and the closing; say each thing once, with fewer examples and asides. Do not turn it into a summary "
                "and do not drop a point.")
SHORTER_ROUNDS = 2                      # times a part that is too long is asked for again, shorter
OVER_PLAN = 1.05                        # written over this share of what was planned so far: the parts still to write are planned shorter
LEAST_SHARE = 0.4                       # a part is never planned under this share of what it was planned at
ADDITION_REFUSED = ("empty", "leaked", "repeated", "duplicate", "language", "fence", "table", "markers_extra")     # what is wrong with an addition that is not kept


def estimate_tokens(messages: List[Dict[str, Any]]) -> int:
    return int(sum(len(str(m.get("content") or "")) for m in messages) / CHARS_PER_TOKEN) + 8 * len(messages)


DELIVERY_CHARS = 3000                   # a part reaches the reader in pieces of about this many characters, each ending between Markdown blocks


def delivery(seam: str, text: str) -> List[str]:
    """A written part as the pieces it is delivered in, the seam to the part before it in front of the first: whole Markdown blocks, so a piece
    never ends inside a code block, a table or a list item and a reader that draws Markdown as it arrives never sees one half drawn. The pieces
    joined are `seam + text`."""
    pieces = whole_blocks(text, DELIVERY_CHARS) or [""]
    pieces[0] = seam + pieces[0]
    return pieces


def join_parts(parts: List[str]) -> str:
    """The written parts as one text: a blank line between them, a line end where the second goes on with the list or the table the first ends in."""
    out = ""
    for i, part in enumerate(parts):
        out += (joiner(parts[i - 1], part) if i else "") + part
    return out


def _side(client: Any = None) -> Dict[str, Any]:
    """The request fields that select the short technical session for the short calls (estimate, plan, review); empty where this build has none."""
    try:
        from tadamoo.side import side_extra
    except ImportError:
        return {}
    return dict(side_extra(client=client, use="longform"))


# -- the run -----------------------------------------------------------------------------------------------------------

class Cancelled(Exception):
    """Raised inside a model call that the person stopped."""


@dataclass
class Totals:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    calls: int = 0

    def add(self, usage: Dict[str, Any]) -> None:
        self.calls += 1
        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.completion_tokens += int(usage.get("completion_tokens") or 0)
        self.cached_tokens += int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)


class LongAnswer:
    """Writes one long text. `run()` yields events as dicts with an `event` key:

    plan, segment_start, segment_progress, segment_done, delta, verify, done. Heartbeats are `None`. A model error is raised after
    the events of what was already delivered. `cancel` is checked between calls and inside them."""

    def __init__(self, client: Any, spec: Spec, *, prior: Optional[List[Dict[str, Any]]] = None, system: str = "",
                 cancel: Optional[threading.Event] = None, sampling: Optional[Dict[str, Any]] = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.client, self.spec = client, spec
        self.prior = list(prior or [])              # earlier conversation turns (text), kept ahead of the parts
        self.system = system.strip()
        self.cancel = cancel or threading.Event()
        self.sampling = dict(sampling or {})
        self.clock = clock
        self.totals = Totals()
        self.prot = Protected()
        self.warnings: List[Dict[str, Any]] = []
        self.parts: List[str] = []                  # accepted segments, markers restored, in order
        self.title = ""
        self._at = 0                                # the segment being written (1-based), 0 while planning
        self.waits: Tuple[float, ...] = FAILURE_WAITS
        self.asked_words = 0                        # the length the request stated, set by the caller that knows it: the text is then held to it (tadamoo/job/length.py)
        self._truncated = False

    # -- model calls

    def _call(self, messages: List[Dict[str, Any]], max_tokens: int, *, side: bool = False,
              response_format: Optional[Dict[str, Any]] = None) -> Iterator[Any]:
        """Yields None or a segment_progress event while the model writes; returns (text, finish). A `side` call is a short technical
        one: sampling off, the side session's fields added, and `response_format` constrains the reply."""
        text: List[str] = []

        def on_delta(kind: str, piece: str) -> None:
            if self.cancel.is_set():
                from tadamoo.client import StreamCancelled
                raise StreamCancelled()
            if kind == "content":
                text.append(piece)

        def work(out: "queue.Queue[Tuple[str, Any]]") -> None:
            try:
                if side:
                    result = self.client.chat_completion(messages=messages, max_tokens=max_tokens, temperature=0.0, response_format=response_format,
                                                         extra={"reasoning_effort": "none", **_side(self.client)}, timeout=SIDE_TIMEOUT_S, on_delta=on_delta)
                else:
                    extra = dict(self.sampling)                  # the thinking level and the sampling are the caller's
                    if self.spec.end_turn_bias is not None:
                        extra["end_turn_bias"] = self.spec.end_turn_bias
                    form = {"response_format": response_format} if response_format else {}
                    result = self.client.chat_completion(messages=messages, max_tokens=max_tokens, extra=extra, timeout=3600.0, on_delta=on_delta, **form)
                out.put(("done", result))
            except BaseException as exc:                 # handed to the caller's thread
                out.put(("error", exc))
        attempt = 0
        while True:
            text.clear()
            out: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
            threading.Thread(target=work, args=(out,), daemon=True, name="longform-call").start()
            last = 0.0
            while True:
                try:
                    kind, value = out.get(timeout=0.5)
                except queue.Empty:
                    now = self.clock()
                    if now - last >= 1.0 and not side:
                        last = now
                        yield {"event": "segment_progress", "index": self._at, "words": sum(len(p.split()) for p in text)}
                    else:
                        yield None
                    continue
                break
            if kind != "error":
                break
            from tadamoo.client import StreamCancelled
            if isinstance(value, StreamCancelled) or self.cancel.is_set():
                raise Cancelled()
            wait = self._wait_before_retry(value, attempt, side)
            if wait is None:
                raise value
            attempt += 1
            yield {"event": "retrying", "index": self._at, "attempt": attempt, "of": len(self.waits), "wait_s": wait, "error": str(value)[:200]}
            until = time.monotonic() + wait
            while time.monotonic() < until:
                if self.cancel.wait(max(0.0, min(0.5, until - time.monotonic()))):
                    raise Cancelled()
                yield None
        choice = value["choices"][0]
        self.totals.add(value.get("usage") or {})
        return (choice["message"].get("content") or "", choice.get("finish_reason") or "stop")

    def _wait_before_retry(self, failure: BaseException, attempt: int, side: bool) -> Optional[float]:
        """How long to wait before asking again for a call that failed, or None when it is not asked again: a short technical call has a
        fallback of its own, and only a failure that waiting can cure (the provider unreachable, busy, loading, a server fault) is worth
        another try, as for the conversation's own calls (tadamoo/error_classifier.py)."""
        from tadamoo import error_classifier
        from tadamoo.client import TadamooError
        if side or attempt >= len(self.waits) or not isinstance(failure, TadamooError):
            return None
        return self.waits[attempt] if error_classifier.classify(failure.status, str(failure)) == error_classifier.TRANSIENT else None

    def _complete(self, messages: List[Dict[str, Any]], cap: int, words: int = 0) -> Iterator[Any]:
        """One part, continued when the limit or a mid-sentence end cut it. With `words`, what the part was asked at, a continuation is
        told how many are left, so that a part cut on the way does not grow past what was asked. Returns (text, finish, continuations)."""
        text, finish = yield from self._call(messages, cap)
        conts, last = 0, text
        while (finish == "length" or (finish == "stop" and ends_midword(text))) and not self.cancel.is_set():
            conts += 1
            note = CONTINUE_NOTE
            if words > 0:
                have = count_words(text)
                note += (CONTINUE_LEFT if words - have > CLOSE_SHARE * words else CONTINUE_CLOSE).format(target=words, have=have, left=max(0, words - have))
            more = [*messages, {"role": "assistant", "content": text[:cut_point(text)]}, {"role": "user", "content": note}]
            piece, finish = yield from self._call(more, cap)
            if not piece.strip() or piece.strip() == last.strip():
                break                                                      # nothing new: going on would only ask again the same
            last = piece
            text = join_continuation(text, piece)
        return text, finish, conts

    # -- the plan

    def _plan(self) -> Iterator[Any]:
        spec = self.spec
        if spec.mode != "write":
            masked, self.prot = protect(spec.source) if spec.protect else (spec.source.replace("\r\n", "\n"), Protected())
            plan = source_plan(spec, masked, self.prot)
            if len(plan) > spec.segments_cap():
                raise LongformError(f"the source needs {len(plan)} segments, over the limit of {spec.segments_cap()}; raise max_segments")
            return plan, False
        if spec.outline:
            self.title = spec.title
            plan = chunks_from_outline(spec.outline, spec.target_words, spec.segment_words, spec.part_max)
            if len(plan) > spec.segments_cap():
                raise LongformError(f"the plan needs {len(plan)} parts, over the limit of {spec.segments_cap()}; raise max_segments")
            return plan, False
        sections = spec.sections or max(1, round(spec.target_words / spec.segment()))
        if sections > spec.segments_cap():
            raise LongformError(f"the text needs {sections} segments, over the limit of {spec.segments_cap()}; raise max_segments")
        if sections == 1:
            return [Segment(0, goal="", words=spec.target_words)], False
        messages = [{"role": "user", "content": outline_request(spec, sections)}]
        for _ in range(2):
            reply, _finish = yield from self._call(messages, None)
            found = parse_outline(reply, sections, spec.target_words)
            if found:
                self.title, plan = found
                if len(plan) > spec.segments_cap():
                    raise LongformError(f"the outline has {len(plan)} sections, over the limit of {spec.segments_cap()}")
                return plan, False
            messages = [*messages, {"role": "assistant", "content": reply},
                        {"role": "user", "content": "That was not usable. Reply with only the JSON object, nothing before or after it."}]
        return even_outline(spec, sections), True

    # -- the parts

    def _segment(self, seg: Segment, plan: List[Segment], history: List[Dict[str, Any]], headings: bool, ask: int, rolling: bool,
                 system: str) -> Iterator[Any]:
        spec = self.spec
        lo, hi = seg.words * ASKED_BAND[0], ask * HIGH_RATIO
        cap = None                                                                  # a part is not cut by a limit of ours
        language = language_code(spec.language)
        earlier = "\n\n".join(self.parts)
        anchor = " ".join(earlier.split()[-ANCHOR_WORDS:]) if (rolling or seg.instruction) and earlier else ""
        done = [done_line(p) for p in plan[:seg.index]] if rolling else None
        user = segment_request(spec, seg, len(plan), ask, headings, anchor, done)
        base = [{"role": "system", "content": system}, *self.prior, *([] if rolling else history)]
        feedback: List[Issue] = []
        raw, issues, finish, tries = "", [], "stop", 0
        while True:
            content = user + (("\n\n" + correction(feedback)) if feedback else "")
            raw, finish, conts = yield from self._complete([*base, {"role": "user", "content": content}], cap, ask if spec.mode == "write" else 0)
            raw = normalize_marks(raw).strip()
            if spec.mode == "write" and self.parts:
                raw = trim_overlap(self.parts[-1], raw)
            issues = check_segment(raw, source=seg.source, expected_marks=seg.marks, finish=finish, lo=lo, hi=hi, language=language,
                                   mode=spec.mode, earlier=earlier, glossary=spec.glossary)
            again = [i for i in issues if i.retry]
            if not again or tries >= spec.retries or self.cancel.is_set():
                break
            tries += 1
            feedback = again
        return raw, issues, finish, tries, user

    def length_target(self) -> Any:
        """The length this text was asked to have (tadamoo/job/length.py), or None when the request stated none."""
        from tadamoo.job import length
        return length.target(self.asked_words, self.spec.exact)

    def _lengthen(self, seg: Segment, plan: List[Segment], raw: str, finish: str, user: str, base: List[Dict[str, Any]]) -> Iterator[Any]:
        """A part under its share of the length asked is made longer before it is kept: more text is asked for after its end (the last
        part, which closes the text, is asked for again whole), for as long as a round adds words. What is added is checked by plain code
        and left out when it is not good. Returns (text, finish)."""
        from tadamoo.job import length
        asked = self.length_target()
        if asked is None:
            return raw, finish
        mine = length.part_target(asked, seg.words)
        last = seg.index + 1 == len(plan)
        earlier = "\n\n".join(self.parts)
        language = language_code(self.spec.language)
        now, rounds = length.check(raw, mine), 0
        while now.status == length.SHORT and not self.cancel.is_set():
            rounds += 1
            yield {"event": "length", "index": seg.index + 1, "round": rounds, "how": "rewrite" if last else "add", **now.as_dict()}
            if last:
                note = LONGER_NOTE.format(have=now.words, least=mine.low, target=mine.words)
                text, new_finish, _ = yield from self._complete([*base, {"role": "user", "content": user + "\n\n" + note}], None)
                text = normalize_marks(text).strip()
                if self.parts:
                    text = trim_overlap(self.parts[-1], text)
            else:
                note = MORE_NOTE.format(have=now.words, target=mine.words, add=now.missing)
                more, new_finish, _ = yield from self._complete([*base, {"role": "user", "content": user}, {"role": "assistant", "content": raw},
                                                                 {"role": "user", "content": note}], None)
                more = trim_overlap(raw, normalize_marks(more).strip())
                text = raw + joiner(raw, more) + more if more else raw
            refused = [i.code for i in check_segment(text, expected_marks=seg.marks, finish=new_finish, language=language, mode=self.spec.mode,
                                                     earlier=earlier) if i.code in ADDITION_REFUSED]
            after = length.check(text, mine)
            if refused or not length.progress(now, after):            # nothing usable came: asking again would ask the same
                self.warnings.append({"code": "length_stuck", "segment": seg.index + 1,
                                      "detail": ("not kept: " + ", ".join(refused)) if refused else f"a round added {after.words - now.words} words"})
                break
            raw, finish, now = text, new_finish, after
        if last:
            raw, finish = yield from self._shorten(seg, asked, raw, finish, user, base)
        return raw, finish

    def _shorten(self, seg: Segment, asked: Any, raw: str, finish: str, user: str, base: List[Dict[str, Any]]) -> Iterator[Any]:
        """The part that closes the text, when with it the text passes the most the length asked allows, is asked for again whole and
        shorter, SHORTER_ROUNDS times at most. A rewrite is kept when plain code finds nothing wrong with it, it is shorter, and the text
        does not fall under the least allowed. Returns (text, finish)."""
        from tadamoo.job import length
        before = sum(count_words(p) for p in self.parts)
        most = asked.high - before
        if most < 1:                                        # the parts before it are already over: this one cannot bring the text back
            return raw, finish
        mine = length.LengthTarget(max(1, min(most, asked.words - before)), max(1, min(most, asked.low - before)), most, asked.exact)
        language, earlier = language_code(self.spec.language), "\n\n".join(self.parts)
        now, rounds = length.check(raw, mine), 0
        while now.status == length.LONG and rounds < SHORTER_ROUNDS and not self.cancel.is_set():
            rounds += 1
            yield {"event": "length", "index": seg.index + 1, "round": rounds, "how": "shorter", **now.as_dict()}
            note = SHORTER_NOTE.format(have=now.words, most=mine.high, target=mine.words)
            text, new_finish, _ = yield from self._complete([*base, {"role": "user", "content": user + "\n\n" + note}], None)
            text = normalize_marks(text).strip()
            if self.parts:
                text = trim_overlap(self.parts[-1], text)
            refused = [i.code for i in check_segment(text, expected_marks=seg.marks, finish=new_finish, language=language, mode=self.spec.mode,
                                                     earlier=earlier) if i.code in ADDITION_REFUSED]
            after = length.check(text, mine)
            if refused or after.words >= now.words or after.status == length.SHORT:
                self.warnings.append({"code": "length_stuck", "segment": seg.index + 1,
                                      "detail": ("not kept: " + ", ".join(refused)) if refused else f"asked for again shorter, it came with {after.words} words"})
                break
            raw, finish, now = text, new_finish, after
        return raw, finish

    def _plan_shorter(self, plan: List[Segment], at: int) -> bool:
        """With a length asked, when the parts written have more words than they were planned at, the parts still to write are planned
        shorter by what is over, each in its share, so that the text ends at the length asked. True when the plan changed."""
        asked = self.length_target()
        left_plan = sum(s.words for s in plan[at:])
        if asked is None or not self.parts or left_plan <= 0:
            return False
        written = sum(count_words(p) for p in self.parts)
        planned = sum(s.words for s in plan[:at])
        left = asked.words - written
        if written <= planned * OVER_PLAN or left >= left_plan:
            return False
        share = max(LEAST_SHARE, left / left_plan)
        for s in plan[at:]:
            s.words = max(1, int(round(s.words * share)))
        return True

    def _with_length(self, done: Dict[str, Any]) -> Dict[str, Any]:
        """The closing event with the text measured against the length asked: a text outside its band is not finished (`stopped: "length"`)."""
        from tadamoo.job import length
        asked = self.length_target()
        if asked is None or not self.parts:
            return done
        found = length.check(sum(count_words(p) for p in self.parts), asked)
        self.warnings[:] = [w for w in self.warnings if w.get("code") not in ("length_short", "length_long")]
        stopped = "" if done.get("stopped") == "length" else done.get("stopped") or ""
        finish = done["finish"] if stopped else ("length" if self._truncated else "stop")
        if not found.respected:
            self.warnings.append({"code": "length_" + found.status, "segment": len(self.parts), "detail": found.sentence()})
            if not stopped:
                stopped, finish = "length", "length"
        return {**done, "stopped": stopped, "finish": finish, "warnings": self.warnings, "length": found.as_dict()}

    def _finish_part(self, raw: str, seg: Segment) -> Tuple[str, List[Dict[str, Any]]]:
        """The segment as it goes into the answer: markers back, a marker used twice kept once, a block marker that was lost put
        at the end of the part. Returns (text, warnings)."""
        notes: List[Dict[str, Any]] = []
        seen: set = set()

        def once(m: "re.Match[str]") -> str:
            key = m.group(1)
            if key not in seg.marks or key in seen:
                return ""
            seen.add(key)
            return m.group(0)
        text = MARK_RE.sub(once, raw) if seg.marks or marks_in(raw) else raw
        lost = [k for k in seg.marks if k not in seen]
        if lost:
            blocks = [k for k in lost if re.sub(r"\d+$", "", k) in BLOCK_KINDS or k.startswith("IMG")]
            if blocks:
                text += "\n\n" + "\n\n".join(f"⟦{k}⟧" for k in blocks)
            notes.append({"code": "markers_lost", "segment": seg.index + 1, "detail":
                          "; ".join(f"{k}: {self.prot.items.get(k, '')[:60]!r}" for k in lost[:6]), "put_back": blocks})
        return self.prot.restore(text), notes

    def run(self) -> Iterator[Optional[Dict[str, Any]]]:
        spec = self.spec
        started = self.clock()
        try:
            plan, fallback = yield from self._plan()
        except Cancelled:
            yield {"event": "done", "finish": "length", "stopped": "cancelled", "words": 0, "target_words": 0, "segments": 0, "of": 0,
                   "warnings": [], "seconds": round(self.clock() - started, 1),
                   "usage": {"prompt_tokens": self.totals.prompt_tokens, "completion_tokens": self.totals.completion_tokens,
                             "cached_tokens": self.totals.cached_tokens, "calls": self.totals.calls}}
            return
        headings = spec.headings if spec.headings is not None else (spec.mode == "write" and len(plan) >= 3)
        yield {"event": "plan", "mode": spec.mode, "title": self.title, "fallback": fallback,
               "segments": [{"index": s.index + 1, "heading": s.heading, "words": s.words} for s in plan],
               "target_words": sum(s.words for s in plan)}
        def system_for() -> str:
            text = brief(spec, plan, self.title)
            return self.system + "\n\n" + text if self.system else text
        system = system_for()
        history: List[Dict[str, Any]] = []
        context = spec.context_tokens
        # a new text carries the plan, a line for each part done and the end of the text, never the parts themselves: the prompt stays the size
        # of one part however long the text grows
        rolling, short_run, produced, cancelled, stopped = spec.mode == "write", 0, 0, False, ""
        truncated = False
        full_size = size = spec.part_cap()                      # what a part is planned at, and what it is planned at now
        cut, boost = False, 1.0                                 # whether the parts were cut once, and how much more than planned a part is asked for
        seen: List[Tuple[int, int]] = []                        # (words written, words asked) of the parts since the plan was last cut
        made_up = 0                                             # the words added to those parts after their first writing, for the length asked
        for seg in plan:
            if self.cancel.is_set():
                cancelled = True
                break
            if spec.max_seconds and self.clock() - started > spec.max_seconds:
                stopped = "time"
                break
            if self.asked_words and spec.mode == "write" and self._plan_shorter(plan, seg.index):
                system = system_for()
                yield {"event": "replan", "after": seg.index, "observed_words": sum(count_words(p) for p in self.parts), "target": self.asked_words,
                       "size": size, "reason": "length", "segments": [{"index": s.index + 1, "heading": s.heading, "words": s.words} for s in plan[seg.index:]]}
            ask = int(round(seg.words * boost)) if spec.mode == "write" else seg.words
            probe = [{"role": "system", "content": system}, *self.prior, *history,
                     {"role": "user", "content": segment_request(spec, seg, len(plan), ask, headings)}]
            if context and not rolling and estimate_tokens(probe) > context * TRANSCRIPT_SHARE:
                rolling = True
            self._at = seg.index + 1
            yield {"event": "segment_start", "index": seg.index + 1, "of": len(plan), "heading": seg.heading, "words": seg.words,
                   "layout": "rolling" if rolling else "transcript"}
            before = (self.totals.calls, self.totals.prompt_tokens, self.totals.completion_tokens)
            try:
                got = yield from self._segment(seg, plan, history, headings, ask, rolling, system)
            except Cancelled:
                cancelled = True
                break
            raw, issues, finish, tries, user = got
            if self.cancel.is_set():
                cancelled = True
                break
            wrote, wrote_finish = count_words(raw), finish     # what the model wrote of the part in one go: what the size of the parts is learned from
            if self.asked_words:
                try:
                    raw, finish = yield from self._lengthen(seg, plan, raw, finish, user,
                                                            [{"role": "system", "content": system}, *self.prior, *([] if rolling else history)])
                except Cancelled:
                    cancelled = True
                    break
                if count_words(raw) != wrote:
                    least = seg.words * ASKED_BAND[0]
                    issues = [i for i in issues if i.code != "too_short"] + ([Issue("too_short", f"{count_words(raw)} words, under {int(least)}", hard=False, retry=False)]
                                                                             if count_words(raw) < least else [])
            text, notes = self._finish_part(raw, seg)
            produced = count_words(raw)
            warns = [{"code": i.code, "segment": seg.index + 1, "detail": i.detail} for i in issues if i.code != "markers_missing"] + notes
            truncated = truncated or any(i.code in ("truncated", "cut_midword") for i in issues)
            self.warnings += warns
            history += [{"role": "user", "content": user}, {"role": "assistant", "content": raw}]
            seam = joiner(self.parts[-1], text) if self.parts else ""
            self.parts.append(text)
            yield {"event": "segment_done", "index": seg.index + 1, "of": len(plan), "words": count_words(text), "target": seg.words,
                   "retries": tries, "warnings": warns, "finish": finish, "calls": self.totals.calls - before[0],
                   "prompt_tokens": self.totals.prompt_tokens - before[1], "completion_tokens": self.totals.completion_tokens - before[2],
                   "request": user[:REQUEST_KEPT]}
            for piece in delivery(seam, text):
                yield {"event": "delta", "text": piece}
            short_run = short_run + 1 if spec.mode == "write" and produced < SHORT_IS_NOT_CAPACITY * seg.words else 0
            if spec.mode == "write" and wrote_finish == "stop" and wrote >= SHORT_IS_NOT_CAPACITY * seg.words:
                seen.append((wrote, seg.words))                 # a part under half its target is a failure, not what the model writes in one part
                made_up += produced - wrote
            new_size, cut, new_boost = next_size(seen, size, full_size, cut, boost)
            if new_boost != boost:                              # the parts keep their size and are asked for more: the share is read again from here
                boost, seen, made_up = new_boost, [], 0
            if spec.mode == "write" and new_size != size and seg.index + 1 < len(plan):
                # what the last parts wrote says the model writes parts of another size now: the parts still to write are cut to it, and the
                # words the short parts lacked go to them
                missing = max(0, sum(max(0, planned - written) for written, planned in seen) - made_up)
                new = resplit(plan[seg.index + 1:], new_size, missing)
                for k, s in enumerate(new):
                    s.index = seg.index + 1 + k
                plan[seg.index + 1:] = new
                size, seen, made_up = new_size, [], 0
                system = system_for()
                yield {"event": "replan", "after": seg.index + 1, "observed_words": produced, "target": seg.words, "size": new_size,
                       "segments": [{"index": s.index + 1, "heading": s.heading, "words": s.words} for s in new]}
            if short_run >= STOP_SHORT_SEGMENTS and seg.index + 1 < len(plan):
                stopped = "short_segments"
                self.warnings.append({"code": "stopped_short", "segment": seg.index + 1,
                                      "detail": f"the model wrote under half of what was asked in {STOP_SHORT_SEGMENTS} segments in a row"})
                break
        words = sum(count_words(p) for p in self.parts)
        if cancelled:
            stopped = "cancelled"
        elif len(self.parts) < len(plan) and not stopped:
            stopped = "incomplete"
        total = sum(s.words for s in plan)
        if stopped == "time":
            self.warnings.append({"code": "stopped_time", "segment": len(self.parts), "detail": "the time limit was reached"})
        band = length_band(total, spec.exact)
        self._truncated = truncated
        done = self._with_length({"event": "done", "finish": "length" if (truncated or stopped in ("short_segments", "time", "incomplete", "cancelled")) else "stop",
                                  "stopped": stopped, "words": words, "target_words": total, "segments": len(self.parts), "of": len(plan),
                                  "warnings": self.warnings, "seconds": round(self.clock() - started, 1),
                                  "usage": {"prompt_tokens": self.totals.prompt_tokens, "completion_tokens": self.totals.completion_tokens,
                                            "cached_tokens": self.totals.cached_tokens, "calls": self.totals.calls}})
        yield {"event": "verify", "words": words, "target_words": total, "ratio": round(words / total, 2) if total else None,
               "band": list(band), "within_band": band[0] <= words <= band[1],
               "segments": len(self.parts), "of": len(plan), "warnings": self.warnings, **({"length": done["length"]} if "length" in done else {})}
        yield done

    def text(self) -> str:
        return join_parts(self.parts)

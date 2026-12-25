"""What the browser tools and the computer tools have in common: how the model works on something it can see and act on, a page or a window.

`Numbers` gives every element a number that stays its own from one reading to the next, so what was read a few steps ago can still be acted on. `changes`
says what an action did as the difference between two readings, so the whole page or window is not read again after each click.
`METHOD` is the way of working, the same for both, told once in the prompt."""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, Hashable, List, Optional, Sequence, Tuple

LISTED = 60                  # how many new or changed elements a change lists; the rest is counted
GONE = 8                     # how many of the elements that went away are named
WORDS = 250                  # how much of the text that appeared is told
ROWS_SHOWN = 500             # how many rows of a list one answer gives
WHOLE_SHARE = 0.6            # when this share of the elements is new, it is another page: it is given whole

METHOD = """Working on a web page or in a window (the {tools} tools): the same way for every site and every program.
- Read once, then act. A reading numbers the elements; a number stays that element's own until it goes away, so act on what you have read without opening or reading it again. To press something, press it: reading again is not a step towards it.
- Do in one call what goes together: fill a whole form with {fill}, with the button that ends it as `then_click`. One call for each field is slow.
- The result of an action says what changed: what is new, what changed, what went away. Go on from there. Read again only when something you need is not in it, and then look for it with `contains` instead of reading everything.
- "Nothing changed" means that the action did nothing: do not repeat it. Look for what stopped it (a message, a field that is required, a dialog in front, a disabled button) or take another way.
- What takes time (an upload, a check, a page that is being made) is waited for with {wait} and `contains`, the words that say it is ready.
- What you see of a list is often only its start. Before you compare, count, or say that something is not there, get all of it with {rows}: it scrolls and turns the pages by itself. To work on one row, let it stop there with `until`.
- Use elements by number first; a picture is for what has no elements (a canvas, a drawing) or to judge how something looks.
- Before a step that cannot be undone, check on the page or in the window that everything is as asked; after it, that it was accepted."""


def method(names: Sequence[str]) -> str:
    """METHOD for the tools a conversation has; '' when it has neither family."""
    web, desk = "browser_click" in names, "computer_click" in names
    if not (web or desk):
        return ""
    pick = lambda kind: " or ".join(f"`{p}_{kind}`" for p, has in (("browser", web), ("computer", desk)) if has and f"{p}_{kind}" in names)
    tools = " and ".join(f"`{p}_*`" for p, has in (("browser", web), ("computer", desk)) if has)
    return METHOD.format(tools=tools, fill=pick("fill"), wait=pick("wait"), rows=pick("rows"))


class Numbers:
    """The numbers of the elements of one page or window, kept from one reading to the next. Elements are told apart by a key (what they are and what they are
    called); the ones that share a key are told apart by their order, and when there is one more or one less of them all take new numbers, so an old number
    never points at the wrong twin."""

    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self._known: Dict[Hashable, List[int]] = {}
        self._next = 1
        self._now: Dict[int, int] = {}                      # number -> place in the last reading

    def assign(self, keys: Sequence[Hashable]) -> List[int]:
        count = Counter(keys)
        for key, n in count.items():
            if len(self._known.get(key, ())) != n:
                self._known[key] = []
        out: List[int] = []
        seen: Counter = Counter()
        for key in keys:
            held = self._known[key]
            if seen[key] == len(held):
                held.append(self._next)
                self._next += 1
            out.append(held[seen[key]])
            seen[key] += 1
        self._now = {number: i for i, number in enumerate(out)}
        return out

    def place(self, number: Any) -> Optional[int]:
        """Where the element with this number was in the last reading (0 first), or None when it is not there."""
        return self._now.get(number) if isinstance(number, int) and not isinstance(number, bool) else None


def merge_rows(have: List[str], seen: List[str]) -> List[str]:
    """The rows of a list read in windows that overlap, in order: `seen` is laid where it goes on from `have`. Two rows with the same words stay two."""
    if not seen:
        return have
    for i in range(len(have)):
        if have[i:i + len(seen)] == seen[:len(have) - i]:
            return have[:i] + seen if i + len(seen) >= len(have) else have
    return have + seen


def rows_text(rows: Sequence[Tuple[str, str]], whole: bool, contains: str = "", most: int = ROWS_SHOWN) -> str:
    """The rows of a list as the model reads them: (text, where it is) each, numbered in the order of the list, only those with `contains` when it is given."""
    words = " ".join(contains.split()).lower()
    kept = [(i, text, where) for i, (text, where) in enumerate(rows, 1) if words in " ".join(text.split()).lower()]
    head = f"{len(rows)} row{'s' if len(rows) != 1 else ''}, " + ("the whole list." if whole else "and the list goes on: call it again with more seconds, or say with `until` what you look for.")
    if words:
        head += f" {len(kept)} with {contains!r}:"
    lines = [head] + [f"{i}. {text[:400]}" + (f"  ({where})" if where else "") for i, text, where in kept[:most]]
    if len(kept) > most:
        lines.append(f"... and {len(kept) - most} more rows: ask only for the ones you need with `contains`.")
    return "\n".join(lines)


def cut_words(text: str, most: int) -> str:
    words = text.split(" ")
    return text if len(words) <= most else " ".join(words[:most]) + f" ... ({len(words) - most} more words)"


def changes(before: Dict[int, str], after: Dict[int, str], text_before: str = "", text_after: str = "") -> Tuple[List[str], bool]:
    """(what is different as lines, whether so much is that the whole should be given instead). `before` and `after` are the lines that describe the elements, by
    number; the texts are what the page says."""
    new = [n for n in after if n not in before]
    other = [n for n in after if n in before and before[n] != after[n]]
    gone = [n for n in before if n not in after]
    if after and len(new) > max(12, WHOLE_SHARE * len(after)):
        return [], True
    lines: List[str] = []
    for title, numbers in (("New:", new), ("Changed:", other)):
        if numbers:
            lines += [title, *(after[n] for n in numbers[:LISTED])]
            if len(numbers) > LISTED:
                lines.append(f"... and {len(numbers) - LISTED} more")
    if gone:
        lines.append("Gone: " + "; ".join(before[n].strip()[:70] for n in gone[:GONE]) + (f"; and {len(gone) - GONE} more" if len(gone) > GONE else ""))
    was, now = Counter(said(text_before)), Counter(said(text_after))
    called = " ".join(after.values())
    appeared = [t for t in said(text_after) if now[t] > was[t] and t not in called]
    left = [t for t in said(text_before) if was[t] > now[t] and t not in " ".join(before.values())]
    if appeared:
        lines += ["Text that appeared:", cut_words("\n".join(dict.fromkeys(appeared)), WORDS)]
    if left:
        lines.append("Text that went away: " + cut_words(" / ".join(dict.fromkeys(left)), 40))
    return lines, False


def said(text: str) -> List[str]:
    return [t for t in (" ".join(line.split()) for line in text.splitlines()) if t]


def yes(value: Any) -> Optional[bool]:
    """Whether a value written for a box to tick means ticked; None when it is not one of the words for it."""
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    return True if word in ("true", "yes", "on", "1", "checked") else False if word in ("false", "no", "off", "0", "unchecked") else None


def fields_of(fields: Any, ref: str) -> List[Dict[str, Any]]:
    """The `fields` of a fill call as a list of {ref, value}, from a list, or its JSON text, or an object {number: value}. ValueError says what is wrong."""
    import json
    if isinstance(fields, str):
        fields = json.loads(fields)
    if isinstance(fields, dict):
        fields = [{ref: int(k), "value": v} for k, v in fields.items()] if ref not in fields else [fields]
    if not isinstance(fields, list) or not fields:
        raise ValueError(f"`fields` is a list of {{\"{ref}\": number, \"value\": what to put there}}")
    for f in fields:
        if not isinstance(f, dict) or not isinstance(f.get(ref), int) or "value" not in f:
            raise ValueError(f"each of `fields` needs `{ref}` (the number of the element) and `value`: {str(f)[:80]}")
    return fields

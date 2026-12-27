"""The length a text was asked to have (tadamoo/job/length.py): the one check that says whether a text respects it, and the parts made longer
before they are kept. Scripted models, no engine."""
import re

import pytest

from tadamoo import longform as lf
from tadamoo.job import length
from test_longform_flow import PART, WORDS, Script, filler, flow, part_text, run


# -- the check itself --------------------------------------------------------------------------------------------------

def test_a_stated_length_is_a_target_with_the_band_a_text_is_right_in():
    asked = length.target(40000)
    assert (asked.words, asked.low, asked.high, asked.exact) == (40000, 32000, 50000, False)
    exact = length.target(40000, exact=True)
    assert (exact.low, exact.high) == (38800, 41200)
    assert length.target(0) is None and length.target(None) is None and length.target(True) is None


def test_the_target_is_read_from_the_persons_own_words():
    assert length.target_of("Scrivi un libro di 40.000 parole sui fiumi").words == 40000
    assert length.target_of("Write exactly 12,000 words about rivers").exact is True
    assert length.target_of("a book of 120 pages").words == 120 * lf.WORDS_PER_PAGE
    assert length.target_of("hello") is None and length.target_of(None) is None


@pytest.mark.parametrize("words,status,missing,excess", [(31999, "short", 8001, 0), (32000, "met", 0, 0), (40000, "met", 0, 0), (50000, "met", 0, 0), (50001, "long", 0, 1)])
def test_a_text_is_inside_its_band_under_it_or_over_it(words, status, missing, excess):
    found = length.check(words, length.target(40000))
    assert (found.status, found.missing, found.excess, found.respected) == (status, missing, excess, status == "met")
    shown = found.as_dict()
    assert shown["band"] == [32000, 50000] and shown["asked"] == 40000 and shown["words"] == words and shown["respected"] is (status == "met")
    assert ("Length respected" if status == "met" else "Length not respected") in shown["said"] and str(words) in shown["said"]


def test_the_check_counts_the_words_of_a_text_and_calls_no_model():
    assert length.check("uno due tre quattro", length.target(4, exact=True)).respected
    assert length.check("uno due", length.target(1000)).status == "short"


@pytest.mark.parametrize("exact", [False, True])
def test_parts_that_are_each_inside_their_share_make_a_text_inside_its_band(exact):
    asked = length.target(40000, exact)
    plan = [9000, 9000, 9000, 9000, 4000]
    shares = [length.part_target(asked, w) for w in plan]
    assert sum(s.low for s in shares) >= asked.low                      # every part at its least: the text is at least at its least
    assert all(s.low <= s.words <= s.high for s in shares)


def test_a_round_that_adds_too_little_is_not_asked_for_again():
    mine = length.part_target(length.target(40000), 4000)
    before = length.check(2000, mine)
    assert length.progress(before, length.check(2900, mine)) is True
    assert length.progress(before, length.check(2040, mine)) is False       # under MIN_GAIN_WORDS
    assert length.progress(before, length.check(2090, mine)) is False       # under MIN_GAIN_SHARE of the 2000 missing
    assert length.progress(before, length.check(2000, mine)) is False


# -- the engine holds a stated length -----------------------------------------------------------------------------------

class Short(Script):
    """Writes `share` of what a part asks. Asked for more, `more` says what it does: "comply" (writes what is asked), "nothing" (a few
    words), "leak" (text that holds a remark about the task)."""

    def __init__(self, share=0.6, more="comply", **kw):
        super().__init__(**kw)
        self.share, self.more = share, more

    def _part(self, messages, last):
        part = next(m["content"] for m in reversed(messages) if m["role"] == "user" and re.search(r"Part \d+ of \d+", m["content"]))
        k = int(re.search(r"Part (\d+) of (\d+)", part).group(1))
        add = re.search(r"Write about (\d+) more words", last)
        if add:
            if self.more == "nothing":
                return "A few more words only."
            text = f"Further detail of chapter {k}. " + filler(f"{k}add{len(self.calls)}", int(add.group(1))) + "."
            return text + " This was part 2 of 3." if self.more == "leak" else text
        asked = int(re.search(r"about (\d+) words", last).group(1))
        if "Write the whole part again, longer" in last and self.more == "comply":
            return part_text(k, asked)
        return part_text(k, int(asked * self.share))


def words_of(f):
    return sum(lf.count_words(p) for p in f.parts)


def test_a_part_under_its_share_of_a_stated_length_is_made_longer_before_it_is_kept():
    model = Short()
    f = flow(model, stated=True)
    events, done = run(f)
    asked = length.target(WORDS)
    assert done["stopped"] == "" and done["finish"] == "stop" and done["length"]["respected"] is True
    assert asked.low <= words_of(f) <= asked.high and done["length"]["words"] == words_of(f)
    notes = [c["messages"][-1]["content"] for c in model.of("part")]
    assert sum("more words that go right after its end" in n for n in notes) == 2          # the two parts that are not the last: more text after their end
    assert sum("Write the whole part again, longer" in n for n in notes) == 1              # the last part closes the text: written again whole
    rounds = [e for e in events if e["event"] == "length"]
    assert [(e["index"], e["how"], e["status"]) for e in rounds] == [(1, "add", "short"), (2, "add", "short"), (3, "rewrite", "short")]
    assert all(lf.count_words(p) >= length.part_target(asked, PART).low for p in f.parts)
    assert "Further detail of chapter 1." in f.parts[0] and f.parts[0].index("Closing paragraph of chapter 1") < f.parts[0].index("Further detail of chapter 1.")
    assert "".join(e["text"] for e in events if e["event"] == "delta") == f.text()        # what was delivered is the text as it ended, in order
    assert [w["code"] for w in done["warnings"]] == []


def test_a_text_still_under_the_stated_length_is_not_finished_and_says_the_numbers():
    model = Short(more="nothing")
    f = flow(model, stated=True)
    events, done = run(f)
    assert done["stopped"] == "length" and done["finish"] == "length" and done["length"]["respected"] is False
    assert done["length"]["status"] == "short" and done["length"]["asked"] == WORDS and done["length"]["words"] == words_of(f) < length.target(WORDS).low
    codes = [w["code"] for w in done["warnings"]]
    assert codes.count("length_short") == 1 and codes.count("length_stuck") == 3
    assert f"{WORDS} words asked" in next(w["detail"] for w in done["warnings"] if w["code"] == "length_short")
    assert len(model.of("part")) == 6                                   # one more call for each part, and no more: a round that adds nothing is not asked again
    assert len(model.of("review")) >= 1                                 # the text is whole: it is still checked


def test_what_is_added_is_checked_and_left_out_when_it_is_not_good():
    model = Short(more="leak")
    f = flow(model, stated=True)
    events, done = run(f)
    assert "This was part 2 of 3." not in f.text() and "Further detail" not in f.text()
    stuck = [w for w in done["warnings"] if w["code"] == "length_stuck"]
    assert len(stuck) == 3 and "not kept: leaked" in stuck[0]["detail"]
    assert done["stopped"] == "length" and done["length"]["status"] == "short"


def test_a_text_over_the_stated_length_is_not_finished_either():
    f = flow(Short(share=2.0), stated=True)
    events, done = run(f)
    assert done["stopped"] == "length" and done["length"]["status"] == "long" and done["length"]["excess"] > 0
    assert "length_long" in [w["code"] for w in done["warnings"]]


def test_a_length_nobody_stated_is_not_held():
    model = Short()
    f = flow(model, stated=False, hint_words=WORDS)
    events, done = run(f)
    assert "length" not in done and done["stopped"] == "" and len(model.of("part")) == 3
    assert not [e for e in events if e["event"] == "length"]


def test_the_check_of_the_text_can_change_it_and_the_length_is_measured_after_it():
    def cut_a_chapter(user, n):                                         # the reviewer has most of a chapter removed
        return {"fixes": [{"op": "delete", "chunk": 2, "anchor": "Opening paragraph of chapter 2 sets the scene", "instruction": "repeats chapter 1"}]}
    f = flow(Short(share=0.82, review=cut_a_chapter), stated=True)
    events, done = run(f)
    assert done["length"]["words"] == words_of(f)                       # the words of the text as it is after the fixes
    assert (done["stopped"] == "length") is (not done["length"]["respected"])

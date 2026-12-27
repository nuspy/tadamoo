"""The length a text was asked to have (tadamoo/job/length.py): the one check that says whether a text respects it. No model."""
import pytest

from tadamoo import longform as lf
from tadamoo.job import length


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

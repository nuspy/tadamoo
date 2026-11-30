"""The names of conversations: an adjective and a noun, never one that is taken."""
import random

from tadamoo import namer
from tadamoo.namer_words import ADJECTIVES, NOUNS


def test_a_name_is_an_adjective_and_a_noun():
    adjective, noun = namer.generate().split("-")
    assert adjective in ADJECTIVES and noun in NOUNS


def test_a_name_that_is_taken_is_not_made_again_whatever_the_case():
    rng = random.Random(1)
    first = namer.generate(rng=rng)
    again = namer.generate({first.upper()}, rng=random.Random(1))
    assert again != first


def test_after_too_many_collisions_a_number_is_added(monkeypatch):
    monkeypatch.setattr(namer, "ADJECTIVES", ["one"])
    monkeypatch.setattr(namer, "NOUNS", ["name"])
    assert namer.generate({"one-name"}).startswith("one-name-")

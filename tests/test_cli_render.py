"""An answer's Markdown coloured for a terminal (tadamoo/cli_render.py)."""
from tadamoo import cli_render

ESC = "\x1b["


def test_headings_bold_lists_and_code_get_colours_and_the_text_stays():
    out = cli_render.render("# Titolo\n\nUn **forte** e `codice`.\n\n- uno\n- due\n\n```python\nprint('x')\n```", 60)
    assert ESC in out and "Titolo" in out and "forte" in out and "uno" in out and "print" in out
    assert "**" not in out and "```" not in out                                  # the marks are gone, the look stays


def test_the_accent_colours_the_headings_and_a_style_of_the_theme_replaces_one():
    out = cli_render.render("## Sezione", 40, "#FF0000")
    assert "38;2;255;0;0" in out
    out = cli_render.render("## Sezione", 40, "#FF0000", {"markdown.h2": "bold green"})
    assert "38;2;255;0;0" not in out and ESC in out


def test_a_wrong_accent_a_wrong_style_and_a_silly_width_are_not_a_failure():
    assert "Ciao" in cli_render.render("Ciao", "wide", "red", {"markdown.h2": "not a style at all"})
    assert cli_render.render("", 80) == ""
    assert "Ciao" in cli_render.render("Ciao", 5)                                # the width is held to 20 at least

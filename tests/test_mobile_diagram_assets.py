"""The Android app draws a Mermaid diagram with the same library as the PC's page: the copy in the app's assets is the one in serve/web/vendor, and the page
that holds it has the places the app fills in."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "mobile" / "assets" / "diagram"


def test_the_app_carries_the_library_of_the_pc_page():
    assert (ASSETS / "mermaid.min.js").read_bytes() == (ROOT / "serve" / "web" / "vendor" / "mermaid.min.js").read_bytes()


def test_the_page_has_every_place_the_app_fills_in_once():
    page = (ASSETS / "page.html").read_text(encoding="utf-8")
    for mark in ("/*MODE*/", "/*THEME*/", "/*SOURCE*/", "/*MERMAID*/"):
        assert page.count(mark) == 1, mark
    assert "tdm.postMessage" in page and "function draw(" in page or "async function draw(" in page


def test_the_assets_are_declared_in_the_pubspec():
    assert "- assets/diagram/" in (ROOT / "mobile" / "pubspec.yaml").read_text(encoding="utf-8")

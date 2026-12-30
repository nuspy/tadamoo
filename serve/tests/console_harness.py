"""Shared paths for the tests of the console's web files, which run in Node from the page's own scripts."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")
APP_CSS = (ROOT / "serve" / "web" / "app.css").read_text(encoding="utf-8")

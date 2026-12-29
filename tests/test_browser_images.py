"""`browser_images`: the pictures an open page shows (a results list of lodgings, a gallery, a car offer), each with the name of what it belongs to, in a real browser."""
import http.server
import json
import struct
import sys
import threading
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo.browser import find_browser, register_browser_tools
from tadamoo.secrets_broker import SecretsBroker
from tadamoo.tools.registry import ToolRegistry

needs_browser = pytest.mark.skipif(find_browser() is None, reason="needs Edge or Chrome on this PC")


def png(width=8, height=8):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


HOTELS = """<!doctype html><title>Hotels in La Rochelle</title><meta property="og:image" content="/img/cover.png">
<header><img src="/img/logo.png" width="300" height="90" alt="site logo"></header>
<div data-testid="property-card"><img src="/img/small-hotel1.png" srcset="/img/small-hotel1.png 1x, /img/big-hotel1.png 2x" width="300" height="200" alt="">
  <h3 data-testid="title">ibis Budget La Rochelle Centre Gare</h3><p>0.9 km from the harbour. 60 EUR per night.</p></div>
<div data-testid="property-card"><picture><source srcset="/img/hotel2-wide.png 800w"><img src="/img/hotel2.png" width="300" height="200" alt="Hotel Alizea front"></picture>
  <h3 data-testid="title">Hotel Alizea</h3><p>Near the old port. 45 EUR per night.</p></div>
<div data-testid="property-card"><div style="background-image: url('/img/hotel3.png'); width: 300px; height: 200px" aria-label="Grand studio"></div>
  <h3 data-testid="title">Grand studio moderne</h3><p>Parking included.</p></div>
<img src="/img/flag.png" width="24" height="16" alt="flag"><img src="/img/pixel.png" width="1" height="1"><img src="/img/icons.svg" width="200" height="200">
"""


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/hotels":
            body, kind = HOTELS.encode("utf-8"), "text/html; charset=utf-8"
        elif self.path == "/empty":
            body, kind = b"<!doctype html><title>Empty</title><h1>No photos here</h1>", "text/html"
        else:
            body, kind = png(), "image/png"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def agent(tmp_path):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    registry = ToolRegistry()
    browser = register_browser_tools(registry, SecretsBroker(), profile_dir=tmp_path / "profile", headless=True, allow_private=True)
    yield registry, f"http://127.0.0.1:{server.server_address[1]}"
    browser.close()
    server.shutdown()


@needs_browser
def test_the_pictures_of_the_open_page_come_with_the_name_of_what_they_belong_to_and_the_large_version(agent):
    registry, site = agent
    registry.execute("browser_open", {"url": site + "/hotels"})
    out = registry.execute("browser_images", {})
    assert "Pictures of Hotels in La Rochelle" in out
    assert "/img/cover.png" in out                                                           # the page's own picture first
    assert "/img/big-hotel1.png" in out and "small-hotel1" not in out                        # the largest address of a srcset
    assert "/img/hotel2-wide.png" in out                                                     # a <picture> source
    assert "/img/hotel3.png" in out                                                          # a picture drawn as a background
    for name in ("ibis Budget La Rochelle Centre Gare", "Hotel Alizea", "Grand studio moderne"):
        assert name in out, name
    for noise in ("logo.png", "flag.png", "pixel.png", "icons.svg"):
        assert noise not in out, noise                                                       # logos, flags, pixels and vector sprites are not photos


@needs_browser
def test_the_pictures_can_be_narrowed_to_one_lodging_and_limited_and_a_page_without_any_says_so(agent):
    registry, site = agent
    registry.execute("browser_open", {"url": site + "/hotels"})
    one = registry.execute("browser_images", {"contains": "alizea"})
    assert "hotel2-wide.png" in one and "hotel3.png" not in one and "1 shown" in one
    assert "2 shown" in registry.execute("browser_images", {"limit": 2})
    none = registry.execute("browser_images", {"contains": "castle"})
    assert "No picture of a useful size" in none and "castle" in none
    registry.execute("browser_open", {"url": site + "/empty"})
    assert "No picture of a useful size" in registry.execute("browser_images", {})

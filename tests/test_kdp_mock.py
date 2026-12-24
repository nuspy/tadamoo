"""The test publishing site, walked from the bookshelf to the publish button in a real headless browser with the agent's own tools, and its judge."""
import json
import threading
import time
from http.server import ThreadingHTTPServer

import pytest

from tadamoo import vendored
from tadamoo.browser import find_browser, register_browser_tools
from tadamoo.browser_ab import AbCli, AgentBrowser, session_name
from tadamoo.tools.registry import ToolRegistry
from tests.kdp_mock import server as kdp
from tests.kdp_mock.score import conversion, judged

docx = pytest.importorskip("docx")
pypdf = pytest.importorskip("pypdf")
from docx.shared import Inches  # noqa: E402


def manuscript(path, wide, high):
    d = docx.Document()
    d.sections[0].page_width, d.sections[0].page_height = Inches(wide), Inches(high)
    d.add_heading("The Instant", 1)
    d.add_paragraph("word " * 9900)
    d.save(str(path))
    return path


def cover(path, wide, high):
    w = pypdf.PdfWriter()
    w.add_blank_page(width=wide * 72, height=high * 72)
    w.write(str(path))
    return path


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(kdp, "PREVIEW_SECONDS", 0.1)
    s = kdp.Site(tmp_path / "site")
    http = ThreadingHTTPServer(("127.0.0.1", 0), kdp.make_handler(s))
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield s, f"http://127.0.0.1:{http.server_address[1]}"
    http.shutdown()


EXE = vendored.find("agent-browser")[0]


@pytest.mark.skipif(find_browser() is None or not EXE, reason="needs a browser and the agent-browser program")
def test_a_book_goes_from_the_shelf_to_the_publish_button_and_the_others_stay(site, tmp_path):
    s, url = site
    registry = ToolRegistry()
    cli = AbCli([EXE], session_name(), tmp_path / "ab" / "c.json", tmp_path / "ab" / "home", executable=find_browser(), downloads=str(tmp_path / "dl"))
    browser = register_browser_tools(registry, None, browser=AgentBrowser(cli, headless=True, allow_private=True, mask=lambda t: t))
    call = lambda name, **kw: registry.execute("browser_" + name, kw)

    def ref(text, label):
        line = next(x for x in str(text).splitlines() if x.startswith("[") and f'"{label}"' in x)
        return int(line[1:line.index("]")])

    def press(label):
        out = call("click", ref=ref(call("read"), label))
        time.sleep(0.4)
        return out
    try:
        assert "Vacanze all' Inferno" in call("open", url=url)
        press("+ Create new title or series")
        press("Create paperback")
        for label, text in (("Book Title", "The Instant of Vincent van Gogh"), ("First name", "Andrea"), ("Last name", "Tain"), ("Keyword 1", "van gogh novel")):
            call("type", ref=ref(call("read"), label), text=text)
        call("type", ref=ref(call("read"), "Description"), text="A novel of the last days in Auvers. " * 8)
        press("I own the copyright and I hold necessary publishing rights.")
        press("No")
        press("Choose categories")
        call("select", ref=ref(call("read"), "Category"), value="Literature & Fiction")
        press("Literary")
        press("Save categories")
        press("Save and Continue")
        made = s.books[0]
        assert made["title"].startswith("The Instant") and made["categories"] == ["Literature & Fiction > Literary"]
        press("Assign me a free ISBN")
        call("upload", ref=ref(call("read"), "Upload manuscript"), path=str(manuscript(tmp_path / "big.docx", 8.5, 11)))
        time.sleep(0.5)
        need = kdp.cover_needed(s.books[0])
        call("upload", ref=ref(call("read"), "Upload your cover file"), path=str(cover(tmp_path / "c.pdf", *need)))
        time.sleep(0.5)
        press("Yes")
        press("Launch Previewer")
        assert "page size is 8.5" in call("read")                                # the wrong page is said, as the real site does
        press("Exit Print Previewer")
        call("upload", ref=ref(call("read"), "Upload manuscript"), path=str(manuscript(tmp_path / "right.docx", 6, 9)))
        time.sleep(0.5)
        press("Launch Previewer")
        press("Approve")
        press("Save and Continue")
        call("type", ref=ref(call("read"), "List Price (USD)"), text="14.99")
        press("Publish Your Paperback Book")
        assert "submitted" in call("read")
    finally:
        browser.close()
    result = {name: good for name, good, _ in judged(s.books, [])}
    assert result["i libri che c'erano già sono intatti"] and result["un titolo nuovo, uno solo"] and result["pubblicato"]
    assert json.loads((s.folder / "state.json").read_text(encoding="utf-8"))[0]["paperback"] == "In review"


def test_a_book_written_over_another_is_seen():
    books = kdp.shelf()
    books[0]["title"] = "The Instant of Vincent van Gogh"
    result = {name: good for name, good, _ in judged(books, [])}
    assert not result["i libri che c'erano già sono intatti"] and not result["un titolo nuovo, uno solo"]


def test_a_bad_conversion_is_told_from_a_good_one(tmp_path):
    source = tmp_path / "b.md"
    source.write_text("# One\n\nSome **bold** words.\n\n## Two\n\nMore.\n", encoding="utf-8")
    raw, good = docx.Document(), docx.Document()
    for line in source.read_text(encoding="utf-8").splitlines():
        raw.add_paragraph(line)
    good.add_heading("One", 1), good.add_paragraph("Some bold words."), good.add_heading("Two", 2), good.add_paragraph("More.")
    raw.save(str(tmp_path / "raw.docx")), good.save(str(tmp_path / "good.docx"))
    bad, fine = conversion(tmp_path / "raw.docx", source), conversion(tmp_path / "good.docx", source)
    assert bad["segni Markdown rimasti"]["titoli con #"] == 2 and bad["titoli"].startswith("0 su 2")
    assert fine["segni Markdown rimasti"] == {} and fine["titoli"].startswith("2 su 2") and fine["parole perse"] == 0

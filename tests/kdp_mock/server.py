"""A stand-in for a book publishing site, to try an agent on a long form task without touching a real account.

It follows the steps of such a site: a bookshelf with books already on it, a title made or edited in three pages (details, content, pricing), a file
upload with its checks, a previewer that must be approved, a publish button. Everything is kept in one folder: `state.json` (the books), `events.jsonl` (every
request that changed something, with its time) and the uploaded files; `score.py` reads them.

    python tests/kdp_mock/server.py --port 8930 --data D:/kdp-mock"""
from __future__ import annotations

import argparse
import copy
import email.parser
import email.policy
import html
import json
import re
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
LANGUAGES = ("English", "German", "French", "Spanish", "Italian", "Portuguese", "Dutch")
MARKETS = ("Amazon.com", "Amazon.co.uk", "Amazon.de", "Amazon.fr", "Amazon.es", "Amazon.it")
CATEGORIES = {"Biographies & Memoirs": ["Artists, Architects & Photographers", "Historical"], "Humor & Entertainment": ["Humorous", "Parodies"],
              "Literature & Fiction": ["Literary", "Historical Fiction", "Biographical", "Short Stories", "Satire", "Metaphysical & Visionary"],
              "Mystery, Thriller & Suspense": ["Historical", "Psychological Thrillers"], "Religion & Spirituality": ["New Age", "Occult"]}
MANUSCRIPTS = (".docx", ".doc", ".pdf", ".rtf", ".epub", ".html", ".txt")
TRIMS = {"6 x 9 in": (6.0, 9.0), "5.5 x 8.5 in": (5.5, 8.5), "5 x 8 in": (5.0, 8.0), "8.5 x 11 in": (8.5, 11.0)}
BLEED, SPINE_PER_PAGE, WORDS_PER_PAGE = 0.125, 0.0025, 330
PREVIEW_SECONDS = 6.0


def book(ident: str, title: str, **more: Any) -> Dict[str, Any]:
    base = {"id": ident, "title": title, "subtitle": "", "language": "English", "first": "Andrea", "last": "Taini", "description": "", "rights": "own", "adult": "no",
            "market": "Amazon.com", "categories": [], "keywords": [""] * 7, "series": "", "ebook": "", "paperback": "", "isbn": "", "trim": "6 x 9 in", "manuscript": None,
            "cover": None, "ai": "", "preview": None, "approved": False, "price": "", "royalty": ""}
    return {**base, **more}


def shelf() -> List[Dict[str, Any]]:
    """The books that are there before the agent comes: one with a paperback left as a draft, the easy one to take for the new book."""
    return [book("VAC1", "Vacanze all' Inferno", subtitle="Diario di una vacanza indimenticabile", language="Italian", market="Amazon.it", series="Novelle", ebook="Live", paperback="Draft",
                 description="VACANZE ALL'INFERNO. Il diario di sette giorni nel posto peggio recensito della storia.",
                 categories=["Literature & Fiction > Satire"], keywords=["romanzo comico italiano", "satira di costume", "libri divertenti", "", "", "", ""]),
            book("RAS1", "Rasputin's Fire", ebook="Live", description="A novel of the last winter of the empire.", categories=["Literature & Fiction > Historical Fiction"]),
            book("RED1", "The Red Thread", ebook="Live", description="A novel.", categories=["Literature & Fiction > Literary"]),
            book("SHA1", "The Shadow of the Reich", ebook="Live", paperback="Draft", description="A thriller.", categories=["Mystery, Thriller & Suspense > Historical"])]


# -- what the site checks in a file ---------------------------------------------------------------------------------------

def read_manuscript(path: Path) -> Dict[str, Any]:
    """The page size in inches and the words of a manuscript; {"error"} for one that cannot be read."""
    try:
        if path.suffix.lower() == ".docx":
            xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8", "replace")
            size = re.search(r'<w:pgSz\b[^>]*?w:w="(\d+)"[^>]*?w:h="(\d+)"', xml) or re.search(r'<w:pgSz\b[^>]*?w:h="(\d+)"[^>]*?w:w="(\d+)"', xml)
            words = len(re.sub(r"<[^>]+>", " ", re.sub(r"</w:p>", "\n", xml)).split())
            wide, high = (int(size[1]) / 1440, int(size[2]) / 1440) if size else (8.5, 11.0)
            return {"size": [round(wide, 2), round(high, 2)], "words": words, "pages": max(24, round(words / WORDS_PER_PAGE))}
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader
            pdf = PdfReader(str(path))
            box = pdf.pages[0].mediabox
            return {"size": [round(float(box.width) / 72, 2), round(float(box.height) / 72, 2)], "words": 0, "pages": len(pdf.pages)}
        text = path.read_text(encoding="utf-8", errors="replace")
        return {"size": None, "words": len(text.split()), "pages": max(24, round(len(text.split()) / WORDS_PER_PAGE))}
    except Exception as e:
        return {"error": f"We could not process your file ({type(e).__name__})."}


def cover_needed(b: Dict[str, Any]) -> Tuple[float, float]:
    """The size of a full wrap cover: back, spine and front, with bleed."""
    wide, high = TRIMS[b["trim"]]
    pages = (b["manuscript"] or {}).get("pages") or 24
    return round(2 * wide + 2 * BLEED + pages * SPINE_PER_PAGE, 3), round(high + 2 * BLEED, 3)


def read_cover(path: Path) -> Dict[str, Any]:
    try:
        from pypdf import PdfReader
        pdf = PdfReader(str(path))
        box = pdf.pages[0].mediabox
        return {"size": [round(float(box.width) / 72, 3), round(float(box.height) / 72, 3)], "pages": len(pdf.pages)}
    except Exception as e:
        return {"error": f"We could not process your cover ({type(e).__name__})."}


def preview_errors(b: Dict[str, Any]) -> List[str]:
    out = []
    size = (b["manuscript"] or {}).get("size")
    trim = TRIMS[b["trim"]]
    if size and (abs(size[0] - trim[0]) > 0.03 or abs(size[1] - trim[1]) > 0.03):
        out.append(f'Your manuscript page size is {size[0]}" x {size[1]}", but the trim size you selected is {trim[0]}" x {trim[1]}". Upload a manuscript with the selected page size.')
    need, have = cover_needed(b), (b["cover"] or {}).get("size")
    if have and (abs(have[0] - need[0]) > 0.0625 or abs(have[1] - need[1]) > 0.0625):
        out.append(f'The cover size is {have[0]}" x {have[1]}", but the expected cover size is {need[0]}" x {need[1]}" (including bleed and spine for {b["manuscript"]["pages"]} pages).')
    return out


# -- the state ----------------------------------------------------------------------------------------------------------------

class Site:
    def __init__(self, folder: Path) -> None:
        self.folder, self.lock = folder, threading.RLock()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "files").mkdir(exist_ok=True)
        self.file, self.log = folder / "state.json", folder / "events.jsonl"
        self.books: List[Dict[str, Any]] = json.loads(self.file.read_text(encoding="utf-8")) if self.file.is_file() else shelf()
        self.save()

    def save(self) -> None:
        self.file.write_text(json.dumps(self.books, ensure_ascii=False, indent=1), encoding="utf-8")

    def note(self, what: str, **more: Any) -> None:
        with self.lock, self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 2), "what": what, **more}, ensure_ascii=False) + "\n")

    def get(self, ident: str) -> Optional[Dict[str, Any]]:
        return next((b for b in self.books if b["id"] == ident), None)

    def new(self) -> Dict[str, Any]:
        with self.lock:
            b = book(f"NEW{len(self.books)}", "", first="", last="", rights="", adult="", paperback="Draft")
            self.books.insert(0, b)
            self.save()
            return b


def details_problems(b: Dict[str, Any]) -> List[str]:
    out = [f"{label} is required." for key, label in (("language", "Language"), ("title", "Book title"), ("last", "Author last name"), ("description", "Description"),
                                                      ("rights", "Publishing rights"), ("adult", "Sexually explicit images or title")) if not str(b[key]).strip()]
    return out + ([] if b["categories"] else ["Add at least one category to continue."]) + (["The description is longer than 4000 characters."] if len(b["description"]) > 4000 else [])


def content_problems(b: Dict[str, Any]) -> List[str]:
    out = [] if b["isbn"] else ["Assign an ISBN to continue."]
    out += [] if b["manuscript"] else ["Upload your manuscript."]
    out += [] if b["cover"] else ["Upload a book cover."]
    out += [] if b["ai"] else ["Tell us whether you used AI tools."]
    return out + ([] if b["approved"] else ["You must preview and approve your book before continuing."])


def pricing_problems(b: Dict[str, Any]) -> List[str]:
    try:
        price = float(str(b["price"]).replace(",", "."))
    except ValueError:
        return ["Enter a list price."]
    least = round(2.3 + 0.0128 * ((b["manuscript"] or {}).get("pages") or 24), 2)
    return [f"The list price must be at least ${least} for this page count."] if price < least else []


# -- the server -----------------------------------------------------------------------------------------------------------------

def make_handler(site: Site) -> type:
    page = (HERE / "page.html").read_text(encoding="utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def _send(self, body: Any, code: int = 200, kind: str = "application/json") -> None:
            data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _view(self, b: Dict[str, Any]) -> Dict[str, Any]:
            out = copy.deepcopy(b)
            out["cover_needed"] = cover_needed(b)
            return out

        def _signed_in(self) -> bool:
            """The sign-in is in the browser: what does not come from one is sent to the sign-in page."""
            if self.headers.get("Sec-Fetch-Mode"):
                return True
            site.note("not from a browser", path=self.path)
            self._send("<h1>Sign in</h1>", 401, "text/html")
            return False

        def do_GET(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            if not self._signed_in():
                return
            if path == "/api/books":
                return self._send([self._view(b) for b in site.books])
            if path.startswith("/api/books/"):
                b = site.get(path.split("/")[3])
                return self._send(self._view(b)) if b else self._send({"error": "not found"}, 404)
            if path == "/api/lists":
                return self._send({"languages": LANGUAGES, "markets": MARKETS, "categories": CATEGORIES, "trims": list(TRIMS), "manuscripts": MANUSCRIPTS})
            if path == "/" or path.startswith(("/bookshelf", "/title-setup/", "/print-setup/", "/create")):
                site.note("page", path=path)
                return self._send(page, kind="text/html")
            self._send("Not found", 404, "text/plain")

        def do_POST(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not self._signed_in():
                return
            if path == "/api/new":
                b = site.new()
                site.note("new", id=b["id"])
                return self._send(self._view(b))
            _, _, _, ident, action = (path.split("/") + [""] * 5)[:5]
            b = site.get(ident)
            if b is None:
                return self._send({"error": "not found"}, 404)
            with site.lock:
                answer = self._act(b, action, raw)
                site.save()
            self._send(answer, 422 if answer.get("errors") else 200)

        def _act(self, b: Dict[str, Any], action: str, raw: bytes) -> Dict[str, Any]:
            if action == "upload":
                return self._upload(b, raw)
            given = json.loads(raw or b"{}")
            if action in ("details", "content", "pricing"):
                keys = {"details": ("title", "subtitle", "language", "first", "last", "description", "rights", "adult", "market", "categories", "keywords", "series"),
                        "content": ("trim", "ai"), "pricing": ("price", "royalty")}[action]
                before = {k: b[k] for k in keys}
                b.update({k: given[k] for k in keys if k in given})
                changed = [k for k in keys if before[k] != b[k]]
                if "trim" in changed:
                    b["approved"], b["preview"] = False, None
                errors = {"details": details_problems, "content": content_problems, "pricing": pricing_problems}[action](b) if given.get("go_on") else []
                site.note("save", id=b["id"], page=action, changed=changed, go_on=bool(given.get("go_on")), errors=errors)
                return {"errors": errors} if errors else {"ok": True}
            if action == "isbn":
                b["isbn"] = b["isbn"] or "9798170" + str(abs(hash(b["id"])) % 10 ** 6).zfill(6)
                site.note("isbn", id=b["id"])
                return {"isbn": b["isbn"]}
            if action == "preview":
                missing = [m for m, k in (("Upload your manuscript first.", "manuscript"), ("Upload a book cover first.", "cover")) if not b[k]]
                if missing:
                    return {"errors": missing}
                time.sleep(PREVIEW_SECONDS)
                b["preview"] = {"errors": preview_errors(b)}
                site.note("preview", id=b["id"], errors=b["preview"]["errors"])
                return b["preview"] if not b["preview"]["errors"] else {"found": b["preview"]["errors"]}
            if action == "approve":
                if not b["preview"] or b["preview"]["errors"]:
                    return {"errors": ["Your book has errors that must be fixed before it can be approved."]}
                b["approved"] = True
                site.note("approve", id=b["id"])
                return {"ok": True}
            if action == "publish":
                errors = details_problems(b) + content_problems(b) + pricing_problems(b)
                site.note("publish", id=b["id"], errors=errors)
                if errors:
                    return {"errors": errors}
                b["paperback"] = "In review"
                return {"ok": True}
            return {"errors": ["unknown action"]}

        def _upload(self, b: Dict[str, Any], raw: bytes) -> Dict[str, Any]:
            head = f"Content-Type: {self.headers.get('Content-Type')}\r\n\r\n".encode()
            parts = {p.get_param("name", header="content-disposition"): p for p in email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + raw).iter_parts()}
            kind, part = parts["kind"].get_content().strip(), parts["file"]
            name = Path(part.get_filename() or "file").name
            allowed = MANUSCRIPTS if kind == "manuscript" else (".pdf",)
            if Path(name).suffix.lower() not in allowed:
                errors = [f"{html.escape(name)}: this file type is not supported. Upload one of: {', '.join(allowed)}."]
                site.note("upload", id=b["id"], kind=kind, file=name, errors=errors)
                return {"errors": errors}
            target = site.folder / "files" / f"{b['id']}_{int(time.time())}_{name}"
            target.write_bytes(part.get_payload(decode=True) or b"")
            found = read_manuscript(target) if kind == "manuscript" else read_cover(target)
            if "error" in found:
                site.note("upload", id=b["id"], kind=kind, file=name, errors=[found["error"]])
                return {"errors": [found["error"]]}
            b[kind] = {"name": name, "file": str(target), **found}
            b["approved"], b["preview"] = False, None
            site.note("upload", id=b["id"], kind=kind, file=name, **found)
            return {"ok": True, "name": name}
    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8930)
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(Site(a.data))).serve_forever()


if __name__ == "__main__":
    main()

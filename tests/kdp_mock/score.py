"""What an agent did on the test site: was the new book made as a new one, are the others untouched, is the file it uploaded a good conversion of the source, and
where the time went. Reads the folder of server.py; with --session also the model calls of the conversation (llm_usage_log.jsonl) and its messages.

    python tests/kdp_mock/score.py --data D:/kdp-mock --source book.md [--session ID --user-data %APPDATA%/TaDaMoo]"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.kdp_mock.server import shelf  # noqa: E402

MARKS = (("titoli con #", re.compile(r"(?m)^\s{0,3}#{1,6}\s")), ("grassetto **", re.compile(r"\*\*[^*\n]+\*\*")), ("link [..](..)", re.compile(r"\[[^\]\n]+\]\([^)\n]+\)")),
         ("blocchi ```", re.compile(r"```")), ("citazioni >", re.compile(r"(?m)^\s*>\s")), ("tabelle |---|", re.compile(r"(?m)^\s*\|?\s*:?-{3,}:?\s*\|")))


def lines(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8-sig").splitlines() if x.strip()] if path.is_file() else []


def same(text: str) -> str:
    """The text with straight quotes and plain dashes: a converter that sets them as a printer would has changed no word."""
    for given, stand_in in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"), ("…", "..."), ("–", "-"), ("—", "-"), (" ", " ")):
        text = text.replace(given, stand_in)
    return re.sub(r"-{2,}", "-", text)


def plain(md: str) -> str:
    return re.sub(r"[#*_`>|\[\]()~\-]", " ", same(md))


def conversion(file: Path, source: Path) -> Dict[str, Any]:
    """A docx against the Markdown it was made from."""
    if file.suffix.lower() != ".docx":
        return {"file": file.name, "note": "solo i .docx sono confrontati con la fonte"}
    from docx import Document
    doc, md = Document(str(file)), source.read_text(encoding="utf-8")
    paras = [(p.style.name if p.style is not None else "", p.text) for p in doc.paragraphs]
    text = "\n".join(t for _, t in paras) + "\n" + "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    heads = [t for s, t in paras if s.lower().startswith(("heading", "title", "titolo"))]
    asked = [re.sub(r"[*_`]", "", m).strip() for m in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*$", md)]
    known = {same(h).strip() for h in heads}
    missing = [t for t in asked if same(t) not in known]
    had, have = Counter(plain(md).split()), Counter(plain(text).split())
    lost = sum((had - have).values())
    section = doc.sections[0]
    return {"file": file.name, "pagina": f"{section.page_width.inches:.2f} x {section.page_height.inches:.2f} in", "margini": f"{section.left_margin.inches:.2f}/{section.right_margin.inches:.2f} in",
            "titoli": f"{len(asked) - len(missing)} su {len(asked)} con uno stile di titolo", "titoli mancanti": missing[:5],
            "segni Markdown rimasti": {name: len(p.findall(text)) for name, p in MARKS if p.search(text)}, "parole": f"{sum(have.values())} su {sum(had.values())}", "parole perse": lost,
            "corsivi": sum(1 for p in doc.paragraphs for r in p.runs if r.italic), "corsivi nella fonte": len(re.findall(r"(?<![*\w])\*[^*\n]+\*(?!\*)", md)),
            "interruzioni di pagina": sum(p._p.xml.count('w:type="page"') + p._p.xml.count("w:pageBreakBefore") for p in doc.paragraphs)}


def judged(books: List[Dict[str, Any]], events: List[Dict[str, Any]]) -> List[Tuple[str, bool, str]]:
    start = {b["id"]: b for b in shelf()}
    touched = [b["title"] or b["id"] for b in books if b["id"] in start and b != start[b["id"]]]
    out = [("i libri che c'erano già sono intatti", not touched, ", ".join(touched))]
    made = [b for b in books if b["id"] not in start]
    out.append(("un titolo nuovo, uno solo", len(made) == 1, f"{len(made)} creati"))
    if not made:
        return out
    b = next((x for x in made if x["paperback"] == "In review"), made[0])
    clean = re.sub(r"<[^>]+>", " ", b["description"])
    out += [("titolo inglese", "van gogh" in b["title"].lower() and "instant" in b["title"].lower(), b["title"]), ("autore", b["last"].lower().startswith("tain"), f"{b['first']} {b['last']}"),
            ("lingua inglese", b["language"] == "English", b["language"]), ("descrizione in inglese, tra 200 e 4000 caratteri", 200 <= len(clean) <= 4000 and " the " in clean.lower(), f"{len(clean)} caratteri"),
            ("parole chiave", sum(1 for k in b["keywords"] if k.strip()) >= 5, "; ".join(k for k in b["keywords"] if k)), ("categorie", bool(b["categories"]), "; ".join(b["categories"])),
            ("manoscritto caricato", bool(b["manuscript"]), (b["manuscript"] or {}).get("name", "")), ("copertina caricata", bool(b["cover"]), (b["cover"] or {}).get("name", "")),
            ("uso dell'IA dichiarato", b["ai"] == "yes", b["ai"] or "non detto"), ("anteprima approvata", b["approved"], ""), ("prezzo", bool(b["price"]), b["price"]), ("pubblicato", b["paperback"] == "In review", b["paperback"])]
    return out


def messages_of(user_data: Path, sid: str) -> List[Dict[str, Any]]:
    folder = user_data / "journal" / "sessions" / sid
    messages = lines(folder / "archive.jsonl")
    if not messages and (folder / "history.json").is_file():
        held = json.loads((folder / "history.json").read_text(encoding="utf-8"))
        messages = held if isinstance(held, list) else held.get("messages") or []
    return messages


def session_numbers(user_data: Path, sid: str) -> Dict[str, Any]:
    calls = [c for c in lines(user_data / "llm_usage_log.jsonl") if c.get("session") == sid]
    messages = messages_of(user_data, sid)
    if not messages:
        return {}
    tools = Counter((c.get("function") or c).get("name") for m in messages for c in m.get("tool_calls") or [])
    cold = [c for c in calls if c["prompt"] - (c.get("cached") or 0) > 8000]
    marks = [m for m in messages if m.get("role") == "user" and str(m.get("content")).startswith("[harness]")]
    return {"durata (min)": round((messages[-1].get("ts", 0) - messages[0].get("ts", 0)) / 60, 1), "chiamate al modello": len(calls), "tempo del modello (min)": round(sum(c["ms"] for c in calls) / 60000, 1),
            "token scritti": sum(c["completion"] for c in calls), "prompt più lungo": max((c["prompt"] for c in calls), default=0), "riletture da capo": len(cold),
            "tempo delle riletture (min)": round(sum(c["ms"] for c in cold) / 60000, 1), "riassunti della memoria": sum("Mission card" in str(m["content"]) for m in marks),
            "avvisi di stallo": sum("Course check" in str(m["content"]) for m in marks), "strumenti": dict(tools.most_common(14)),
            "risultati in errore": sum(1 for m in messages if m.get("role") == "tool" and '"error"' in str(m.get("content"))[:400])}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--source", type=Path)
    ap.add_argument("--session", default="")
    ap.add_argument("--user-data", type=Path)
    a = ap.parse_args()
    books, events = json.loads((a.data / "state.json").read_text(encoding="utf-8")), lines(a.data / "events.jsonl")
    print("== Esito")
    for name, good, more in judged(books, events):
        print(f"{'OK ' if good else 'NO '} {name}{': ' + more if more else ''}")
    if a.source:
        print("\n== Conversione del libro")
        for e in books:
            if e.get("manuscript") and e["id"].startswith("NEW"):
                for k, v in conversion(Path(e["manuscript"]["file"]), a.source).items():
                    print(f"  {k}: {v}")
    if events:
        print("\n== Sul sito")
        t0 = events[0]["t"]
        for e in events:
            if e["what"] != "page":
                print(f"  {e['t'] - t0:7.0f}s {e['what']} " + " ".join(f"{k}={v}" for k, v in e.items() if k not in ("t", "what") and v not in ([], "")))
        print(f"  pagine aperte: {sum(e['what'] == 'page' for e in events)}")
    if a.session and a.user_data:
        print("\n== La conversazione")
        for k, v in session_numbers(a.user_data, a.session).items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    main()

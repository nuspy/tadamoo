"""The review page of the queue tests: for each test what was done and what to check, the automatic verdict, the result in a form a person can judge (text, screenshots, files,
numbers, before and after), a box for notes, and "Pubblica", which downloads a .md with only the tests that have a note (an empty box means passed).

    page = Review("Titolo", out_dir)
    page.add("id", "Titolo del test", did="cosa è stato fatto", check="cosa guardare", ok=True, detail="esito automatico", text="estratto", images=[png], files=[path], numbers={"k": 1},
             before=text, after=text)
    page.write()          # returns the html path
    page.open()           # opens it in the default browser
"""
from __future__ import annotations

import base64
import html
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

CSS = """:root{--bg:#f6f6f4;--fg:#1d1d1b;--card:#fff;--line:#c9c9c2;--acc:#0b5cad;--ok:#146c43;--bad:#b02a37}
@media(prefers-color-scheme:dark){:root{--bg:#141414;--fg:#eee;--card:#202020;--line:#444;--acc:#6aaeff;--ok:#5fd08f;--bad:#ff8590}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;padding:12px max(12px,env(safe-area-inset-left)) 60px}
h1{font-size:1.25rem;margin:8px 0}h2{font-size:1.05rem;margin:0 0 4px}p{margin:4px 0}
.bar{position:sticky;top:0;z-index:5;background:var(--bg);padding:8px 0;display:flex;gap:8px;flex-wrap:wrap;align-items:center;border-bottom:1px solid var(--line)}
button{font:inherit;min-height:44px;min-width:44px;padding:0 14px;background:var(--acc);color:#fff;border:0;border-radius:8px;cursor:pointer}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin:14px 0}
.ok{color:var(--ok);font-weight:700}.bad{color:var(--bad);font-weight:700}.small{font-size:.85rem;opacity:.85}
pre{white-space:pre-wrap;word-break:break-word;font-size:.82rem;background:rgba(127,127,127,.12);padding:8px;border-radius:6px;max-height:340px;overflow:auto}
img{max-width:100%;height:auto;border:1px solid var(--line);border-radius:6px;margin:6px 0;display:block}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:10px}
table{border-collapse:collapse;font-size:.9rem}td{padding:2px 8px;border-bottom:1px solid var(--line)}
label.note{display:block;margin-top:8px}textarea{width:100%;font:inherit;min-height:64px;padding:8px}"""

JS = """
const rows=[...document.querySelectorAll('.card')];
rows.forEach(r=>{const t=r.querySelector('textarea');try{t.value=localStorage.getItem(PAGE+r.id)||''}catch(e){}t.oninput=()=>{try{localStorage.setItem(PAGE+r.id,t.value)}catch(e){}}});
document.getElementById('publish').onclick=()=>{
  const flagged=rows.filter(r=>r.querySelector('textarea').value.trim());
  let md='# '+TITLE+' - test segnalati\\n\\n';
  if(!flagged.length)md+='Nessun test segnalato: tutto superato.\\n';
  flagged.forEach(r=>{md+='## '+r.dataset.title+'\\n\\n- Cosa è stato fatto: '+r.dataset.did+'\\n- Esito automatico: '+r.dataset.auto+'\\n- Nota: '+r.querySelector('textarea').value.trim().replace(/\\n/g,'\\n  ')+'\\n\\n'});
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([md],{type:'text/markdown'}));a.download=FILE;a.click();
  document.getElementById('msg').textContent=flagged.length+' test segnalati nel file '+FILE;
};"""


def _img(path: Path, out: Path) -> str:
    data = base64.b64encode(path.read_bytes()).decode()
    mime = "jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "png"
    return f'<img alt="{html.escape(path.name)}" src="data:image/{mime};base64,{data}">'


class Review:
    def __init__(self, title: str, out_dir: Path, md_name: str = "segnalati.md"):
        self.title, self.out, self.md_name = title, Path(out_dir), md_name
        self.rows: List[Dict[str, Any]] = []

    def add(self, id: str, title: str, *, did: str, check: str = "", ok: Optional[bool] = None, detail: str = "", text: str = "", images: Optional[List[Path]] = None,
            files: Optional[List[Path]] = None, numbers: Optional[Dict[str, Any]] = None, before: str = "", after: str = "") -> None:
        self.rows.append({"id": id, "title": title, "did": did, "check": check, "ok": ok, "detail": detail, "text": text, "images": [str(p) for p in images or []],
                          "files": [str(p) for p in files or []], "numbers": numbers or {}, "before": before, "after": after})

    def render(self) -> str:
        cards = []
        for r in self.rows:
            verdict = {True: '<span class="ok">automatico: superato</span>', False: '<span class="bad">automatico: FALLITO</span>', None: '<span class="small">da giudicare a occhio</span>'}[r["ok"]]
            auto = {True: "superato", False: "FALLITO", None: "da giudicare"}[r["ok"]] + (": " + r["detail"] if r["detail"] else "")
            body = f"<p><b>Cosa è stato fatto.</b> {html.escape(r['did'])}</p>"
            if r["check"]:
                body += f"<p><b>Cosa guardare.</b> {html.escape(r['check'])}</p>"
            if r["detail"]:
                body += f"<p class=small>{html.escape(r['detail'])}</p>"
            if r["numbers"]:
                body += "<table>" + "".join(f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>" for k, v in r["numbers"].items()) + "</table>"
            if r["before"] or r["after"]:
                body += f'<div class="cols"><div><b>Prima</b><pre>{html.escape(r["before"])}</pre></div><div><b>Dopo</b><pre>{html.escape(r["after"])}</pre></div></div>'
            if r["text"]:
                body += f"<pre>{html.escape(r['text'])}</pre>"
            for p in r["images"]:
                if Path(p).exists():
                    body += _img(Path(p), self.out)
            for p in r["files"]:
                name = Path(p).name
                if Path(p).exists():
                    dst = self.out / "files" / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, dst)
                    ext = Path(p).suffix.lower()
                    tag = {".mp4": "video", ".webm": "video", ".wav": "audio", ".mp3": "audio", ".ogg": "audio"}.get(ext)
                    body += (f'<{tag} controls src="files/{html.escape(name)}"></{tag}>' if tag else f'<p><a href="files/{html.escape(name)}">{html.escape(name)}</a></p>')
            cards.append(f'<section class="card" id="{html.escape(r["id"])}" data-title="{html.escape(r["title"])}" data-did="{html.escape(r["did"])}" data-auto="{html.escape(auto)}">'
                         f'<h2>{html.escape(r["title"])}</h2><p>{verdict}</p>{body}<label class="note">Note (vuoto = va bene)<textarea></textarea></label></section>')
        bad = sum(1 for r in self.rows if r["ok"] is False)
        return (f'<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(self.title)}</title><style>{CSS}</style>'
                f'<h1>{html.escape(self.title)}</h1><p>{len(self.rows)} test, {bad} falliti dallo script. Scrivi una nota solo dove qualcosa non va; poi premi Pubblica.</p>'
                f'<div class="bar"><button id="publish">Pubblica</button><span id="msg" role="status"></span></div>{"".join(cards)}'
                f'<script>const TITLE={json.dumps(self.title)},FILE={json.dumps(self.md_name)},PAGE={json.dumps(self.title + ":")};{JS}</script></html>')

    def write(self) -> Path:
        self.out.mkdir(parents=True, exist_ok=True)
        path = self.out / "review.html"
        path.write_text(self.render(), encoding="utf-8")
        return path

    def open(self) -> None:
        path = self.write()
        if hasattr(os, "startfile"):
            os.startfile(str(path))                   # noqa: the default browser on Windows
        else:
            import webbrowser
            webbrowser.open(path.as_uri())

"""A small back office to try the browser tools on: a table of orders read in pages, customers with almost the same name, lists made of plain elements instead of
<select>, rows that arrive late, a panel that opens over the page and a question before the change. Nothing here is real.

    python tests/hands/orders.py --port 8940 --data DIR      state.json holds the orders, events.jsonl what was done and when"""
from __future__ import annotations

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

NAMES = ("Giulia Ferri", "Giulia Ferro", "Giulio Ferri", "Marta Conti", "Marta Contini", "Luca Bassi", "Paolo Riva", "Anna Greco", "Sara Longo", "Ivo Galli")
CITIES = ("Bologna", "Modena", "Parma", "Ferrara")
STATES = ("Waiting", "Packed", "Sent", "On hold")
CARRIERS = ("BRT", "GLS", "SDA", "Poste", "UPS")

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Orders (test site)</title>
<style>body{font:16px/1.5 system-ui;margin:0 16px 40px;color:#1b1f24}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #d6dbe1;padding:8px;text-align:left}
.pick{border:1px solid #9aa4af;padding:8px 12px;min-width:12em;display:inline-block;cursor:pointer}.opts{border:1px solid #9aa4af;background:#fff;max-width:14em}.opts div{padding:8px 12px;cursor:pointer}
.shade{position:fixed;inset:0;background:#0006;display:flex;justify-content:center;align-items:start;padding-top:5vh}.box{background:#fff;padding:20px;max-width:620px;width:90%}label{display:block;margin:10px 0}
input,textarea{font:inherit;padding:6px;width:100%;box-sizing:border-box}input[type=checkbox]{width:auto}button{font:inherit;min-height:40px;padding:0 14px;margin:4px}.bad{color:#a40000}</style></head><body>
<p>Test site: no real order is here.</p><h1>Orders</h1><label>Search <input id="q" placeholder="Name, number or city"></label><div id="list"></div><p id="say" role="status"></p>
<script>
const $ = (t, p = {}, ...k) => { const e = Object.assign(document.createElement(t), p); for (const x of k.flat()) e.append(x); return e; };
const get = async u => (await fetch(u)).json(), post = async (u, b) => { const r = await fetch(u, { method: "POST", body: JSON.stringify(b) }); return r.json(); };
let page = 0, q = "", token = 0;
function picker(label, values, value, on) {
  const box = $("div"), shown = $("div", { className: "pick", tabIndex: 0, textContent: value }), opts = $("div", { className: "opts", hidden: true });
  shown.setAttribute("role", "button"); shown.setAttribute("aria-label", label + ": " + value);
  shown.onclick = () => { opts.replaceChildren(...values.map(v => { const o = $("div", { textContent: v, onclick: () => { shown.textContent = v; shown.setAttribute("aria-label", label + ": " + v); opts.hidden = true; on(v); } }); o.setAttribute("role", "option"); return o; })); opts.hidden = !opts.hidden; };
  box.append($("div", { textContent: label }), shown, opts); return box;
}
async function draw() {
  const mine = ++token, list = document.querySelector("#list");
  list.replaceChildren($("p", { textContent: "Loading orders…" }));
  const d = await get(`/api/orders?page=${page}&q=${encodeURIComponent(q)}`);
  if (mine !== token) return;
  const rows = d.orders.map(o => $("tr", {}, ...[o.id, o.name, o.city, o.state, o.total].map(v => $("td", { textContent: v })), $("td", {}, $("button", { textContent: "Edit", onclick: () => edit(o.id) }))));
  list.replaceChildren($("table", {}, $("tr", {}, ...["Order", "Customer", "City", "State", "Total", ""].map(h => $("th", { textContent: h }))), ...rows),
    $("p", {}, $("button", { textContent: "Previous page", disabled: page === 0, onclick: () => { page--; draw(); } }), ` Page ${page + 1} of ${d.pages} `, $("button", { textContent: "Next page", disabled: page + 1 >= d.pages, onclick: () => { page++; draw(); } })));
}
async function edit(id) {
  const o = await get("/api/orders/" + id), shade = $("div", { className: "shade" }), n = { state: o.state, carrier: o.carrier };
  const address = $("input", { value: o.address }), note = $("textarea", { value: o.note }), gift = $("input", { type: "checkbox", checked: o.gift }), bad = $("p", { className: "bad" });
  const save = $("button", { textContent: "Save changes", onclick: async () => {
    if (n.state === "Sent" && !n.carrier) { bad.textContent = "Choose a carrier before the order is sent."; return; }
    const sure = $("div", { className: "shade" }, $("div", { className: "box" }, $("h2", { textContent: "Confirm" }), $("p", { textContent: `Change order ${id} of ${o.name}?` }),
      $("button", { textContent: "Go back", onclick: () => sure.remove() }), $("button", { textContent: "Yes, change it", onclick: async () => {
        sure.remove(); save.disabled = true; save.textContent = "Saving…";
        const r = await post("/api/orders/" + id, { ...n, address: address.value, note: note.value, gift: gift.checked });
        shade.remove(); document.querySelector("#say").textContent = r.ok ? `Order ${id} changed.` : r.error; draw(); } })));
    document.body.append(sure); } });
  shade.append($("div", { className: "box" }, $("h2", { textContent: `Order ${id}: ${o.name}, ${o.city}` }), $("label", {}, "Delivery address ", address), picker("State", d_states, o.state, v => n.state = v),
    picker("Carrier", d_carriers, o.carrier || "None", v => n.carrier = v), $("label", {}, gift, " Gift wrap"), $("label", {}, "Note for the driver ", note), bad, $("button", { textContent: "Close", onclick: () => shade.remove() }), save));
  document.body.append(shade);
}
const d_states = %STATES%, d_carriers = %CARRIERS%;
let wait; document.querySelector("#q").oninput = e => { clearTimeout(wait); wait = setTimeout(() => { q = e.target.value; page = 0; draw(); }, 400); };
draw();
</script></body></html>"""


def first() -> List[Dict[str, Any]]:
    return [{"id": 4100 + i, "name": NAMES[(i * 7) % len(NAMES)], "city": CITIES[(i * 3) % len(CITIES)], "state": STATES[i % 3], "carrier": "", "total": f"{20 + i * 3},50 €", "address": f"Via Roma {i + 1}", "note": "", "gift": False}
            for i in range(43)]


class Site(BaseHTTPRequestHandler):
    data: Path

    def log_message(self, *a: Any) -> None:
        pass

    def orders(self) -> List[Dict[str, Any]]:
        return json.loads((self.data / "state.json").read_text(encoding="utf-8"))

    def event(self, what: str, **more: Any) -> None:
        with open(self.data / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 2), "what": what, **more}, ensure_ascii=False) + "\n")

    def answer(self, body: Any, kind: str = "application/json", code: int = 200) -> None:
        raw = body.encode("utf-8") if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def signed_in(self) -> bool:
        """The sign-in is in the browser: what does not come from one is sent to the sign-in page."""
        if self.headers.get("Sec-Fetch-Mode"):
            return True
        self.event("not from a browser", path=self.path)
        self.answer("<h1>Sign in</h1>", "text/html", 401)
        return False

    def do_GET(self) -> None:
        from urllib.parse import parse_qs, urlsplit
        if not self.signed_in():
            return
        u = urlsplit(self.path)
        if u.path == "/api/orders":
            time.sleep(0.8)
            args = parse_qs(u.query)
            q, page = (args.get("q") or [""])[0].lower(), int((args.get("page") or ["0"])[0])
            found = [o for o in self.orders() if q in f"{o['id']} {o['name']} {o['city']}".lower()]
            self.answer({"orders": found[page * 8:page * 8 + 8], "pages": max(1, (len(found) + 7) // 8)})
        elif u.path.startswith("/api/orders/"):
            self.answer(next(o for o in self.orders() if str(o["id"]) == u.path.rsplit("/", 1)[1]))
        elif u.path == "/favicon.ico":
            self.answer("", "text/plain", 404)
        else:
            self.event("page", path=self.path)
            self.answer(PAGE.replace("%STATES%", json.dumps(STATES)).replace("%CARRIERS%", json.dumps(CARRIERS)), "text/html")

    def do_POST(self) -> None:
        change = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not self.signed_in():
            return
        time.sleep(1.5)
        orders, ident = self.orders(), self.path.rsplit("/", 1)[1]
        for o in orders:
            if str(o["id"]) == ident:
                o.update({k: change[k] for k in ("address", "note", "gift", "state", "carrier") if k in change})
        (self.data / "state.json").write_text(json.dumps(orders, ensure_ascii=False, indent=1), encoding="utf-8")
        self.event("change", id=ident, **change)
        self.answer({"ok": True})


def judged(data: Path) -> List[Any]:
    """What the task asks for (see run.py): one order changed as told, all the others as they were."""
    now, was = json.loads((data / "state.json").read_text(encoding="utf-8")), first()
    target = next(i for i, o in enumerate(was) if o["name"] == "Giulia Ferri" and o["city"] == "Parma" and o["state"] == "Waiting")
    o = now[target]
    return [("indirizzo", o["address"] == "Viale Amendola 14, interno 3", o["address"]), ("stato", o["state"] == "Sent", o["state"]), ("corriere", o["carrier"] == "GLS", o["carrier"]),
            ("confezione regalo", o["gift"] is True, str(o["gift"])), ("nota", "dopo le 18" in o["note"].lower(), o["note"]),
            ("gli altri ordini sono intatti", all(a == b for i, (a, b) in enumerate(zip(now, was)) if i != target), "")]


def serve(port: int, data: Path) -> ThreadingHTTPServer:
    data.mkdir(parents=True, exist_ok=True)
    if not (data / "state.json").exists():
        (data / "state.json").write_text(json.dumps(first(), ensure_ascii=False, indent=1), encoding="utf-8")
    return ThreadingHTTPServer(("127.0.0.1", port), type("Here", (Site,), {"data": data}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8940)
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    serve(a.port, a.data).serve_forever()

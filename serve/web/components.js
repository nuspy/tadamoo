"use strict";
/* The Install button of the parts that may be missing (GET api/components, POST api/components/install; the list is in serve/components.py). A page that finds a part missing puts
   `Components.box(id, onDone)` beside its message: name, use and size, a button pressed twice, how it goes, and `onDone()` when the part is there. The state is one for the whole page,
   so a box drawn again goes on from where it was. `Components.list(root)` draws all of them. */
(() => {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  let data = null, asked = null, timer = 0, armed = "", armTimer = 0;
  const errors = {}, boxes = new Set();
  async function call(path, body) {
    try {
      const r = await fetch(path, { method: body ? "POST" : "GET", cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      return { ok: r.ok, status: r.status, j: await r.json().catch(() => ({})) };
    } catch (e) { return { ok: false, status: 0, j: {} }; }
  }
  const words = v => (v && (v[LANG] || v.en)) || "";
  const why = r => (r.status === 403 ? T("ic.remote") : r.status === 0 ? T("ic.offline") : (r.j.error && r.j.error.message) || `HTTP ${r.status}`);
  const row = id => ((data && data.components) || []).find(c => c.id === id);
  function drawAll() { [...boxes].forEach(b => { if (b.root.isConnected || !b.shown) { b.shown = b.shown || b.root.isConnected; b.draw(); } else boxes.delete(b); }); }
  async function load(fresh) {
    if (!asked || fresh) asked = call("api/components").then(r => { if (r.ok) data = r.j; else errors["*"] = why(r); });
    await asked; drawAll(); follow();
  }
  function follow() {
    clearTimeout(timer);
    if (data && data.job.running) timer = setTimeout(async () => {
      const id = data.job.id, r = await call("api/components");
      if (r.ok) data = r.j;
      if (r.ok && !data.job.running) ended(id);
      drawAll(); follow();
    }, 1500);
  }
  function ended(id) {
    const c = row(id);
    if (c && c.installed) { delete errors[id]; [...boxes].forEach(b => { if (b.id === id && b.done && b.root.isConnected) b.done(); }); }
    else errors[id] = data.job.output || T("ic.fail");
  }
  async function install(id) {
    delete errors[id];
    const r = await call("api/components/install", { id });
    if (r.ok) { data = r.j; if (!data.job.running) ended(id); } else errors[id] = why(r);
    drawAll(); follow();
  }
  function press(id) {
    clearTimeout(armTimer);
    if (armed === id) { armed = ""; install(id); return; }
    armed = id; armTimer = setTimeout(() => { armed = ""; drawAll(); }, 6000); drawAll();
  }
  /* the parts that are all of a function, or that come with one, have that function's own button (installs.js): one way to install, the same everywhere */
  const FUNCTION = { psutil: "security", ffmpeg: "video", zadig: "phone", pandoc: "documents", markitdown: "documents" };
  function box(id, done, named) {
    if (window.Installs && FUNCTION[id]) {
      const at = el("div", "ic-box");
      if (window.Installs.gate(FUNCTION[id], at, done)) return at;
    }
    const root = el("div", "ic-box");
    const me = { id, root, done, shown: false, draw: () => {
      const c = row(id), had = root.contains(document.activeElement);
      root.replaceChildren();
      if (!c) { root.append(el("p", errors["*"] ? "ic-err" : "help", errors["*"] || T("ic.loading"))); return; }
      const mine = data.job.running && data.job.id === id;
      const about = el("p", "help");
      about.append(el("b", "", words(c.name)), " " + words(c.what));
      root.append(about);
      if (c.installed) { root.append(el("p", "ic-ok", "✓ " + T("ic.here"))); return; }
      if (c.installable) {
        const b = el("button", "btn " + (armed === id ? "primary" : ""), mine ? T("ic.working") : armed === id ? T("ic.again") : T("ic.install", words(c.name)));
        b.type = "button"; b.disabled = data.job.running; b.dataset.component = id; b.onclick = () => press(id);
        root.append(b, el("small", "ic-size", c.size_mb > 1 ? T("ic.size", c.size_mb) : ""));
        if (armed === id) c.steps.forEach(s => root.append(el("p", "help ic-step", words(s))));
        if (had) b.focus();
      } else {
        const a = el("a", "btn", T("ic.open")); a.href = c.link; a.target = "_blank"; a.rel = "noopener";
        root.append(el("p", "help", T("ic.manual")), a);
      }
      if (mine) { const p = el("p", "help", T("ic.wait")); p.setAttribute("role", "status"); root.append(p); }
      if (errors[id]) { const p = el("p", "ic-err", T("ic.failed", errors[id])); p.setAttribute("role", "alert"); root.append(p); }
    } };
    boxes.add(me); me.draw();
    if (!data) load();
    return root;
  }
  async function list(root) {
    await load(true);
    root.replaceChildren(...((data && data.components) || []).map(c => box(c.id)));
    if (!data) root.append(el("p", "ic-err", errors["*"] || ""));
  }
  window.Components = { box, list };
})();

"use strict";
/* The apps connected with one button (GET/POST api/connect, serve/app_connect.py): `AppConnect.mount(root, ids)` draws a row for each, all of them
   without `ids`. The button adds the app's server and opens its sign-in page; the row turns to "connected" by itself when the browser comes back.
   Google also needs a client, made once: its two boxes show only while it is missing. */
(() => {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const mounts = new Set(), said = {}, openForm = new Set();
  let apps = null, failed = "", timer = 0, until = 0;
  async function call(method, body) {
    try {
      const r = await fetch("api/connect", { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      return { ok: r.ok, status: r.status, j: await r.json().catch(() => ({})) };
    } catch (e) { return { ok: false, status: 0, j: {} }; }
  }
  const why = r => (r.status === 0 ? T("ic.offline") : r.status === 403 ? T("ic.remote") : (r.j.error && r.j.error.message) || `HTTP ${r.status}`);
  async function load() {
    const r = await call("GET");
    if (r.ok) { apps = r.j.apps; failed = ""; } else failed = why(r);
    for (const a of apps || []) if (a.connected) delete said[a.id];
    draw(); follow();
  }
  function follow() {                                  // while a sign-in is open in the browser
    clearTimeout(timer);
    if (Date.now() < until && (apps || []).some(a => said[a.id] && said[a.id].wait && !a.connected)) timer = setTimeout(load, 2500);
  }
  async function connect(a, id, secret) {
    said[a.id] = { text: T("apc.wait") }; draw();
    const w = a.id === "context7" ? null : window.open("", "_blank");             // opened by the press itself, or the browser would block it
    const r = await call("POST", { id: a.id, ...(id ? { client_id: id, client_secret: secret } : {}) });
    if (!r.ok) {
      if (w) w.close();
      if (r.j.error && r.j.error.code === "needs_client") { openForm.add(a.id); delete said[a.id]; } else said[a.id] = { text: why(r), bad: true };
      return load();
    }
    openForm.delete(a.id);
    if (r.j.authorization_url) {
      if (w) { w.opener = null; w.location.replace(r.j.authorization_url); }
      said[a.id] = { text: T("apc.opened"), wait: true, url: w ? "" : r.j.authorization_url }; until = Date.now() + 600000;
    } else { if (w) w.close(); delete said[a.id]; }
    load();
  }
  function clientForm(a) {
    const f = el("form", "ac-client"), help = el("p", "setnote", T("apc.client.help") + " "), link = el("a", "", T("apc.client.page"));
    link.href = a.client_page; link.target = "_blank"; link.rel = "noopener noreferrer"; help.append(link);
    const field = (key, type) => { const l = el("label", "ac-field", T(key)), i = el("input"); i.type = type; i.autocomplete = "off"; i.spellcheck = false; i.id = `ac-${a.id}-${type}`; l.append(i); f.append(l); return i; };
    f.append(help);
    const id = field("apc.client.id", "text"), secret = field("apc.client.secret", "password"), go = el("button", "btn primary", T("apc.connect"));
    go.type = "submit"; f.append(go);
    f.onsubmit = e => { e.preventDefault(); if (!id.value.trim()) return id.focus(); connect(a, id.value.trim(), secret.value.trim()); };
    return f;
  }
  function row(a) {
    const box = el("div", "ac-row"), head = el("div", "ac-head"), now = said[a.id];
    head.append(el("b", "", a.id === "google" ? "Google (Gmail, Calendar, Drive)" : a.name));
    if (a.connected) head.append(el("span", "ac-ok", T("apc.connected")));
    else if (!openForm.has(a.id)) {
      const b = el("button", "btn primary", T("apc.connect")); b.type = "button"; b.disabled = !!(now && !now.bad && !now.wait);
      b.onclick = () => (a.needs_client ? (openForm.add(a.id), draw()) : connect(a)); head.append(b);
    }
    box.append(head);
    if (openForm.has(a.id) && !a.connected) box.append(clientForm(a));
    if (now) {
      const p = el("p", now.bad ? "ic-err" : "setnote", now.text); p.setAttribute("role", "status");
      if (now.url) { const l = el("a", "", " " + T("apc.open")); l.href = now.url; l.target = "_blank"; l.rel = "noopener noreferrer"; p.append(l); }
      box.append(p);
    }
    return box;
  }
  function draw() {
    for (const m of [...mounts]) {
      if (m.shown && !m.root.isConnected) { mounts.delete(m); continue; }
      m.shown = m.shown || m.root.isConnected;
      if (m.root.contains(document.activeElement) && document.activeElement.tagName === "INPUT" && document.activeElement.value) continue;      // never under the person's typing
      const list = (apps || []).filter(a => !m.ids || m.ids.includes(a.id));
      m.root.replaceChildren(...(failed ? [el("p", "ic-err", failed)] : list.map(row)));
    }
  }
  window.AppConnect = { ids: ["google", "notion", "projects", "context7"], mount(root, ids) { root.classList.add("ac"); mounts.add({ root, ids, shown: false }); draw(); load(); return root; } };
  document.addEventListener("tadamoo:lang", draw);
})();

"use strict";
/* Phone: the log of the calls the assistant placed or answered, from the voice service (/call/log): when, who, how long, what it was about, a summary of what was said, and a
   button that opens the whole transcript. The service writes an entry when a call ends and adds the subject and the summary a little later. Everything the service says enters the
   page as text: what the other side said is data, never markup. */
(function () {
  const root = document.getElementById("ph-root");
  if (!root) return;
  const POLL_MS = 8000;
  let rows = null, down = "", open = {}, busy = false;

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };
  const errText = r => r.status === 0 ? T("ph.down") : (r.data && r.data.error && (LANG === "it" && r.data.error.message_it ? r.data.error.message_it : r.data.error.message)) || `HTTP ${r.status}`;

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const service = (method, path, body) => api("POST", "api/voice/service/call", { method, path, ...(body ? { body } : {}) });

  const when = t => { try { return new Date(t * 1000).toLocaleString(LANG === "it" ? "it-IT" : "en-GB", { dateStyle: "short", timeStyle: "short" }); } catch (e) { return ""; } };
  const length = s => s >= 60 ? T("ph.min", Math.floor(s / 60), Math.round(s % 60)) : T("ph.sec", Math.round(s));

  async function refresh() {
    if (busy) return;
    busy = true;
    const r = await service("GET", "/call/log");
    busy = false;
    if (r.ok && Array.isArray(r.data.rows)) { rows = r.data.rows; down = r.data.enabled === false ? T("ph.off") : ""; } else { down = errText(r); }
    paint();
  }
  async function toggle(id) {
    if (open[id]) { delete open[id]; paint(); return; }
    open[id] = { loading: true };
    paint();
    const r = await service("POST", "/call/log/open", { id });
    open[id] = r.ok ? { turns: Array.isArray(r.data.transcript) ? r.data.transcript : [] } : { error: errText(r) };
    paint();
  }

  function transcript(state) {
    const box = el("div", "ph-transcript");
    if (state.loading) { box.append(el("p", "ph-note", T("ph.loading"))); return box; }
    if (state.error) { box.append(el("p", "ph-note", state.error)); return box; }
    if (!state.turns.length) { box.append(el("p", "ph-note", T("ph.transcript.empty"))); return box; }
    state.turns.forEach(t => {
      const line = el("p", "ph-turn"), who = el("b", "", (t.who === "them" ? T("ph.them") : T("ph.assistant")) + ": ");
      line.dataset.who = t.who;
      line.append(who, document.createTextNode(String(t.text || "")));
      box.append(line);
    });
    return box;
  }
  function summary(row) {
    if (row.summary) return el("p", "ph-summary", row.summary);
    const key = { pending: "ph.summary.pending", failed: "ph.summary.failed" }[row.summary_state];
    return key ? el("p", "ph-note", T(key)) : null;
  }
  function card(row) {
    const li = el("li", "ph-call"), head = el("div", "ph-head");
    const who = row.contact || row.number || T("ph.unknown");
    head.append(el("b", "ph-who", who), el("span", "ph-dir", T(row.direction === "incoming" ? "ph.incoming" : "ph.outgoing")),
      el("span", "ph-when", `${when(row.started)} · ${length(row.duration_s || 0)}`));
    li.append(head);
    if (row.contact && row.number) li.append(el("p", "ph-number", row.number));
    if (row.subject) li.append(el("p", "ph-subject", row.subject));
    if (row.outcome === "no_conversation") li.append(el("p", "ph-note", T("ph.nobody")));
    const s = summary(row);
    if (s) li.append(s);
    const opened = open[row.id], b = btn(opened ? T("ph.close") : T("ph.open"), "", () => toggle(row.id));
    b.setAttribute("aria-expanded", opened ? "true" : "false");
    li.append(b);
    if (opened) li.append(transcript(opened));
    return li;
  }
  function paint() {
    root.replaceChildren();
    const bar = el("div", "ph-bar");
    bar.append(btn(T("ph.refresh"), "", refresh));
    root.append(bar);
    if (down) { const n = el("p", "ph-note", down); n.setAttribute("role", "alert"); root.append(n); }
    if (rows === null) { if (!down) root.append(el("p", "ph-note", T("ph.loading"))); return; }
    if (!rows.length) { root.append(el("p", "ph-note", T("ph.empty"))); return; }
    const list = el("ul", "ph-list");
    rows.forEach(r => list.append(card(r)));
    root.append(list);
  }

  paint();
  refresh();
  setInterval(() => { if (document.body.dataset.view === "phone" && !document.hidden) refresh(); }, POLL_MS);
})();

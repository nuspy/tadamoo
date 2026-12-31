"use strict";
/* Settings > Network > Outbox: the messages TaDaMoo and other agents leave for each other, newest first, each with who has read it; a message can be left and removed from here.
   GET and POST api/outbox/box. What a message says is put in the page as text. */
(() => {
  const root = document.getElementById("ob-root");
  if (!root) return;
  const PAGE = 20, CUT = 400;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const S = { rows: null, names: [], more: false, busy: false, note: "", bad: false, open: new Set(), draft: { to: "", subject: "", text: "" }, reply: null, sure: "" };

  async function call(method, path, payload) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(payload ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: payload ? JSON.stringify(payload) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const why = r => (r.status === 0 ? T("ob.offline") : ((r.data.error || {}).message || `HTTP ${r.status}`));
  const say = (text, bad) => { S.note = text; S.bad = !!bad; };
  const when = iso => { const d = new Date(iso); return isNaN(d) ? String(iso || "") : d.toLocaleString(document.documentElement.lang || undefined, { dateStyle: "medium", timeStyle: "short" }); };

  async function load(older) {
    const last = older && S.rows && S.rows.length ? S.rows[S.rows.length - 1].seq : 0;
    const r = await call("GET", `api/outbox/box?view=all&limit=${PAGE}${last ? "&before=" + last : ""}`);
    if (r.ok) { S.rows = last ? S.rows.concat(r.data.messages) : r.data.messages; S.names = r.data.names; S.more = r.data.messages.length === PAGE; }
    else say(why(r), true);
    paint();
  }
  async function act(payload, done) {
    S.busy = true; paint();
    const r = await call("POST", "api/outbox/box", payload);
    S.busy = false;
    say(r.ok ? done : why(r), !r.ok);
    if (r.ok) await load(); else paint();
    return r.ok;
  }
  const button = (text, label, fn, primary) => {
    const b = el("button", primary ? "btn primary" : "btn", text);
    b.type = "button"; b.disabled = S.busy; b.onclick = fn;
    if (label) b.setAttribute("aria-label", label);
    return b;
  };

  function status(m) {
    if (m.to && m.read_by.length) return T("ob.read.one", m.read_by[0].reader || T("ob.someone"), when(m.read_by[0].at));
    if (m.read_by.length) return T("ob.read.many", m.read_by.map(r => r.reader || T("ob.someone")).join(", "));
    return T("ob.unread");
  }
  function row(m) {
    const li = el("li", "ob-row"), head = el("div", "ob-head"), who = el("span", "ob-who", T("ob.fromto", m.from, m.to || T("ob.everyone")));
    const state = el("span", "ob-state", status(m));
    state.dataset.read = m.read_by.length ? "1" : "0";
    head.append(who, el("time", "ob-time", when(m.timestamp)));
    li.append(head);
    if (m.subject) li.append(el("p", "ob-subject", m.subject));
    const long = m.text.length > CUT, open = S.open.has(m.id), text = el("p", "ob-text", long && !open ? m.text.slice(0, CUT) + "\u2026" : m.text);
    li.append(text, state);
    const acts = el("div", "ob-actions"), about = m.subject || m.text.slice(0, 40);
    if (long) { const b = button(T(open ? "ob.less" : "ob.whole"), "", () => { open ? S.open.delete(m.id) : S.open.add(m.id); paint(); }); b.setAttribute("aria-expanded", String(open)); acts.append(b); }
    if (m.from !== "TaDaMoo" && S.names.includes(m.from)) acts.append(button(T("ob.reply"), T("ob.reply.of", about), () => {
      S.reply = m; S.draft = { to: m.from, subject: m.subject, text: "" }; paint(); document.getElementById("ob-text").focus();
    }));
    acts.append(S.sure === m.id
      ? button(T("ob.delete.sure"), T("ob.delete.of", about), () => { S.sure = ""; act({ action: "delete", id: m.id }, T("ob.deleted")); })
      : button(T("ob.delete"), T("ob.delete.of", about), () => { S.sure = m.id; paint(); }));
    li.append(acts);
    return li;
  }
  function field(id, label, control, help) {
    const f = el("div", "ob-field"), l = el("label", "", label);
    control.id = id; l.htmlFor = id; control.disabled = S.busy;
    f.append(l, control);
    if (help) { const h = el("p", "ob-help", help); h.id = id + "-h"; control.setAttribute("aria-describedby", h.id); f.append(h); }
    return f;
  }
  function form() {
    const box = el("section", "ob-card"), h = el("h3", "ob-h", S.reply ? T("ob.replying", S.reply.from) : T("ob.new"));
    h.id = "ob-new-h"; box.setAttribute("aria-labelledby", h.id);
    const to = el("select"), subject = el("input"), text = el("textarea");
    for (const n of ["", ...S.names]) { const o = el("option", "", n || T("ob.everyone")); o.value = n; to.append(o); }
    to.value = S.draft.to; subject.type = "text"; subject.maxLength = 200; subject.value = S.draft.subject; text.rows = 4; text.value = S.draft.text;
    to.onchange = () => { S.draft.to = to.value; };
    subject.oninput = () => { S.draft.subject = subject.value; };
    text.oninput = () => { S.draft.text = text.value; };
    const acts = el("div", "ob-actions");
    acts.append(button(T("ob.leave"), "", async () => {
      if (!S.draft.text.trim()) { say(T("ob.need"), true); paint(); return; }
      const ok = await act({ action: "leave", ...S.draft, ...(S.reply ? { reply_to: S.reply.id } : {}) }, T("ob.left"));
      if (ok) { S.draft = { to: "", subject: "", text: "" }; S.reply = null; paint(); }
    }, true));
    if (S.reply) acts.append(button(T("ob.cancel"), "", () => { S.reply = null; S.draft = { to: "", subject: "", text: "" }; paint(); }));
    box.append(h, field("ob-to", T("ob.to"), to, T("ob.to.help")), field("ob-subject", T("ob.subject"), subject), field("ob-text", T("ob.text"), text), acts);
    return box;
  }
  function paint() {
    root.replaceChildren(el("p", "ob-help", T("ob.intro")));
    const note = el("p", "ob-note", S.note);
    note.setAttribute("role", S.bad ? "alert" : "status"); note.dataset.bad = S.bad ? "1" : "0";
    root.append(note);
    if (!S.rows) { if (!S.note) root.append(el("p", "ob-help", T("ob.loading"))); return; }
    const box = el("section", "ob-card"), h = el("h3", "ob-h", T("ob.messages")), top = el("div", "ob-actions"), ul = el("ul", "ob-list");
    h.id = "ob-list-h"; box.setAttribute("aria-labelledby", h.id);
    top.append(button(T("ob.refresh"), "", () => { say(""); load(); }));
    for (const m of S.rows) ul.append(row(m));
    box.append(h, top, S.rows.length ? ul : el("p", "ob-help", T("ob.none")));
    if (S.more) box.append(button(T("ob.older"), "", () => load(true)));
    root.append(box, form());
  }
  paint();
  load();
  document.addEventListener("tadamoo:sub", e => { if (e.detail === "network") load(); });      // what arrived since the page was last seen
  window.OutboxPage = { load };
})();

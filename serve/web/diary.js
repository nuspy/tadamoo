"use strict";
/* Settings > Memories > Diary: the pages TaDaMoo writes about each day (tadamoo/diary.py), with the conversation each line comes from. GET api/diary, POST
   api/diary/settings|delete|clear. What a page says is put in the page as text. */
(() => {
  const root = document.getElementById("di-root");
  if (!root) return;
  const SECTIONS = ["facts", "decisions", "mistakes", "open", "self"], ARM_MS = 4000, POLL_MS = 15000;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  let S = null, note = "", query = "", before = "", armed = "", armTimer = 0, finding = 0, timer = 0;
  const active = () => document.body.dataset.view === "settings" && !document.getElementById("view-settings").hidden && !document.getElementById("di-section").hidden;
  const date = day => { const d = new Date(day + "T12:00:00"); return isNaN(d) ? day : d.toLocaleDateString(LANG === "it" ? "it-IT" : "en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" }); };

  async function call(method, path, payload) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(payload ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: payload ? JSON.stringify(payload) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      note = r.ok ? "" : (data.error || {}).message || `HTTP ${r.status}`;
      return r.ok ? data : null;
    } catch (e) { note = T("ob.offline"); return null; }
  }
  async function load() {
    const got = await call("GET", "api/diary?" + new URLSearchParams({ before, q: query }));
    if (got) S = got;
    paint();
  }
  async function act(action, payload) {
    const got = await call("POST", "api/diary/" + action, payload);
    if (!got) return paint();
    await load();
  }
  function poll() {
    clearTimeout(timer);
    if (active() && !document.hidden) timer = setTimeout(async () => { if (S && S.worker.writing && !armed && document.activeElement?.id !== "di-q") await load(); poll(); }, POLL_MS);
  }
  const button = (id, text, label, fn, warn) => {
    const b = el("button", "btn " + (warn ? "me-warn" : "ghost"), text);
    b.type = "button"; b.id = id; b.onclick = fn;
    if (label) { b.setAttribute("aria-label", label); b.title = label; }
    return b;
  };
  function twice(id, text, sure, label, fn) {
    return button(id, armed === id ? sure : text, armed === id ? "" : label, () => {
      clearTimeout(armTimer);
      if (armed === id) { armed = ""; fn(); return; }
      armed = id; armTimer = setTimeout(() => { armed = ""; paint(); }, ARM_MS); paint();
    }, armed === id);
  }
  function toggle(name) {
    const row = el("label", "me-check"), cb = el("input"), text = el("span");
    cb.type = "checkbox"; cb.id = "di-" + name; cb.checked = S.settings[name]; cb.onchange = () => act("settings", { [name]: cb.checked });
    text.append(el("b", "", T("di." + name)), el("span", "help", T(`di.${name}.help`)));
    row.append(cb, text);
    return row;
  }
  function line(x) {
    const li = el("li"), acts = el("div", "di-acts"), text = el("span", x.closed ? "di-closed" : "", x.text + (x.closed ? ` (${T("di.closed", date(x.closed))})` : ""));
    if (x.conversation !== "self") {
      acts.append(button("di-o-" + x.id, "\u2197", T("di.source", x.title || T("di.untitled")), () => document.dispatchEvent(new CustomEvent("tadamoo:open-session", { detail: { id: x.conversation } }))));
    }
    acts.append(twice("di-d-" + x.id, "\u2715", T("di.delete.sure"), T("di.delete"), () => act("delete", { id: x.id })));
    li.append(text, acts);
    return li;
  }
  function page(p) {
    const box = el("article", "di-page");
    box.append(el("h3", "", date(p.day) + (p.done ? "" : ` (${T("di.partial")})`)));
    if (p.opening && !query) box.append(el("p", "di-open", p.opening));
    SECTIONS.forEach(name => {
      const mine = p.lines.filter(x => x.section === name);
      if (!mine.length) return;
      const list = el("ul", "di-lines");
      mine.forEach(x => list.append(line(x)));
      box.append(el("h4", "", T("di.sec." + name)), list);
    });
    return box;
  }
  function paint() {
    if (!S) { root.replaceChildren(el("p", note ? "mb-bad" : "dim", note || T("me.loading"))); return; }
    const focus = document.activeElement && root.contains(document.activeElement) ? document.activeElement.id : "", at = focus === "di-q" ? document.activeElement.selectionStart : 0;
    const out = [el("p", "me-intro", T("di.intro"))];
    if (note) { const bad = el("p", "mb-bad", note); bad.setAttribute("role", "alert"); out.push(bad); }
    out.push(toggle("write"), toggle("use"));
    if (S.worker.error) out.push(el("p", "mb-bad", T("di.error", S.worker.error)));
    else if (S.worker.writing) out.push(el("p", "help", T("di.writing", date(S.worker.writing))));
    const bar = el("div", "di-bar"), q = el("input");
    q.type = "search"; q.id = "di-q"; q.value = query; q.placeholder = T("di.search"); q.setAttribute("aria-label", T("di.search")); q.autocomplete = "off";
    q.oninput = () => { clearTimeout(finding); query = q.value; before = ""; finding = setTimeout(load, 300); };
    bar.append(q);
    out.push(bar);
    if (S.pages.length) out.push(...S.pages.map(page)); else out.push(el("p", "dim", T(query ? "di.nomatch" : "di.none")));
    const foot = el("div", "di-bar");
    if (before) foot.append(button("di-latest", T("di.latest"), "", () => { before = ""; load(); }));
    if (S.older) foot.append(button("di-older", T("di.older"), "", () => { before = S.older; load(); }));
    if (S.pages.length && !query) foot.append(twice("di-clear", T("di.clear"), T("di.clear.sure"), "", () => act("clear", { confirm: true })));
    if (foot.childNodes.length) out.push(foot);
    root.replaceChildren(...out);
    const again = focus && document.getElementById(focus);
    if (again) { again.focus({ preventScroll: true }); if (focus === "di-q") again.setSelectionRange(at, at); }
  }
  document.addEventListener("tadamoo:sub", e => { if (e.detail === "memories") { load(); poll(); } else clearTimeout(timer); });
  document.addEventListener("tadamoo:lang", () => { if (S) paint(); });
  document.addEventListener("visibilitychange", poll);
})();

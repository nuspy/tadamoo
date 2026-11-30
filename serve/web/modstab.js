/* The Mods tab of Connectors: the mods installed (on or off, how much of each runs here, remove) and a way to look in a folder or a GitHub repository for more and install one. All text is set as text. */
const modsTab = (() => {
  const T = (k, ...a) => (window.t ? window.t(k, ...a) : k);
  const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  const S = { mods: [], found: [], note: "", noteBad: false, busy: false, reports: {}, updates: null };
  let box = null;

  async function call(method, path, body) {
    try {
      const r = await fetch("api/mods" + path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(window.authHeaders ? authHeaders() : {}) }, body: body ? JSON.stringify(body) : undefined });
      let j = {};
      try { j = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, json: j, error: (j.error && j.error.message) || "" };
    } catch (e) { return { ok: false, json: {}, error: String(e && e.message || e) }; }
  }

  function say(text, bad) { S.note = text || ""; S.noteBad = !!bad; paint(); }

  async function refresh() {
    const r = await call("GET", "");
    if (r.ok) S.mods = r.json.mods || [];
    else say(r.error || T("mod.tab.failed"), true);
    paint();
  }

  const levelText = level => T("mod.tab.level." + (level || "none"));

  async function report(id) {
    const r = await call("GET", `/${encodeURIComponent(id)}/report`);
    if (r.ok) { S.reports[id] = r.json.compat; paint(); } else say(r.error, true);
  }

  async function loadUpdates() {
    const r = await call("GET", "/updates");
    if (r.ok) { S.updates = r.json; paint(); document.dispatchEvent(new CustomEvent("tadamoo:mods-updates")); }
  }

  async function checkNow() {
    S.busy = true; paint();
    const r = await call("POST", "/updates", {});
    S.busy = false;
    if (r.ok) S.updates = r.json; else say(r.error, true);
    paint(); document.dispatchEvent(new CustomEvent("tadamoo:mods-updates"));
  }

  function updatesBox() {
    const u = S.updates || {};
    const el = mk("section", "mod-updates");
    el.append(mk("h3", "cx-bh", T("mod.tab.updates")));
    const api = u.api || {};
    if (api.checked === false) el.append(mk("p", "help", api.why || ""));
    else if (api.checked) el.append(mk("p", "help", T("mod.tab.api", api.version || "?", api.answered, api.names) + ((api.new || []).length ? " " + T("mod.tab.api.new", api.new.length) : "")));
    (u.mods || []).filter(m => m.update).forEach(m => {
      const row = mk("div", "mod-row");
      row.append(mk("span", "mod-name", T("mod.tab.newer", m.name)));
      const b = mk("button", "btn primary", T("mod.tab.update")); b.type = "button"; b.disabled = S.busy; b.onclick = () => install(m.source, m.name);
      row.append(b);
      el.append(row);
    });
    const check = mk("button", "btn ghost", T("mod.tab.check")); check.type = "button"; check.disabled = S.busy; check.onclick = checkNow;
    el.append(check);
    return el;
  }

  async function toggle(id, on) {
    const r = await call("POST", `/${encodeURIComponent(id)}`, { enabled: on });
    if (!r.ok) say(r.error, true);
    await refresh();
  }

  async function remove(id) {
    const r = await call("POST", `/${encodeURIComponent(id)}/remove`, {});
    say(r.ok ? T("mod.tab.removed", id) : r.error, !r.ok);
    await refresh();
  }

  async function search(source, query) {
    S.busy = true; paint();
    const q = new URLSearchParams({ source, q: query || "" });
    const r = await call("GET", "/search?" + q);
    S.busy = false;
    S.found = r.ok ? (r.json.found || []) : [];
    say(r.ok ? (S.found.length ? "" : T("mod.tab.nothing")) : r.error, !r.ok);
  }

  async function install(source, name) {
    S.busy = true; paint();
    const r = await call("POST", "/install", { source, name });
    S.busy = false;
    if (r.ok) { S.reports[r.json.mod.id] = r.json.compat; say(T("mod.tab.installed.done") + ": " + r.json.mod.name, false); }
    else say(r.error, true);
    await refresh();
  }

  function compatBox(c) {
    const el = mk("div", "mod-compat");
    el.append(mk("strong", "", levelText(c.level)));
    if ((c.missing_events || []).length || (c.missing_calls || []).length) {
      el.append(mk("div", "help", T("mod.tab.missing", [...(c.missing_events || []), ...(c.missing_calls || [])].join(", "))));
    }
    return el;
  }

  function row(m) {
    const li = mk("li", "mod-row");
    const head = mk("div", "mod-row-head");
    const sw = mk("input"); sw.type = "checkbox"; sw.checked = !!m.enabled; sw.id = "modsw-" + m.id; sw.setAttribute("role", "switch");
    sw.onchange = () => toggle(m.id, sw.checked);
    const label = mk("label", "mod-name", `${m.name} ${m.version}`); label.htmlFor = sw.id;
    head.append(sw, label);
    li.append(head);
    if (m.description) li.append(mk("p", "help", m.description));
    const acts = mk("div", "mod-acts");
    const rep = mk("button", "btn ghost", T("mod.tab.report")); rep.type = "button"; rep.onclick = () => report(m.id);
    const del = mk("button", "btn ghost", T("mod.tab.remove")); del.type = "button"; del.onclick = () => remove(m.id);
    acts.append(rep, del);
    li.append(acts);
    if (S.reports[m.id]) li.append(compatBox(S.reports[m.id]));
    return li;
  }

  function paint() {
    if (!box) return;
    box.replaceChildren();
    box.append(mk("h3", "cx-bh", `${T("mod.tab.installed")} (${S.mods.length})`));
    if (!S.mods.length) box.append(mk("p", "help", T("mod.tab.none")));
    else { const ul = mk("ul", "mod-list"); S.mods.forEach(m => ul.append(row(m))); box.append(ul); }

    box.append(updatesBox());
    box.append(mk("h3", "cx-bh", T("mod.tab.add")));
    const form = mk("form", "mod-add");
    const src = mk("input"); src.type = "text"; src.placeholder = T("mod.tab.source"); src.setAttribute("aria-label", T("mod.tab.source")); src.value = S.source || "";
    const find = mk("input"); find.type = "text"; find.placeholder = T("mod.tab.query"); find.setAttribute("aria-label", T("mod.tab.query"));
    const go = mk("button", "btn primary", T("mod.tab.search")); go.type = "submit"; go.disabled = S.busy;
    form.onsubmit = ev => { ev.preventDefault(); S.source = src.value.trim(); if (S.source) search(S.source, find.value.trim()); };
    form.append(src, find, go);
    box.append(form);
    if (S.note) { const n = mk("p", S.noteBad ? "help mod-bad" : "help", S.note); n.setAttribute("role", S.noteBad ? "alert" : "status"); box.append(n); }
    if (S.found.length) {
      const ul = mk("ul", "mod-list");
      S.found.forEach(f => {
        const li = mk("li", "mod-row");
        li.append(mk("div", "mod-name", `${f.name} ${f.version}`));
        if (f.description) li.append(mk("p", "help", f.description));
        li.append(compatBox(f.compat));
        const b = mk("button", "btn primary", T("mod.tab.install")); b.type = "button"; b.disabled = S.busy; b.onclick = () => install(S.source, f.name);
        li.append(b);
        ul.append(li);
      });
      box.append(ul);
    }
  }

  return { view() { box = mk("section", "mod-tab"); paint(); refresh(); loadUpdates(); return box; }, badge: () => (S.updates && S.updates.pending) || 0, loadUpdates };
})();

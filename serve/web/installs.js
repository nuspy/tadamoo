"use strict";
/* Whole functions installed with one button (GET/POST api/installs, serve/installs.py).
   `Installs.page(root)`    the Installations page: every function with what it is, what it puts here, its choices (graphics card or processor, which models) and its state
   `Installs.gate(id, root)` for the tab of a function: draws the install button alone in `root` and answers true while the function is not here; `onReady` is called when it is
   `Installs.picker(root)`  the same list with ticks, for the setup wizard; `Installs.start(list)` installs what was ticked, all together */
(() => {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const words = v => (v && (v[LANG] || v.en)) || "";
  let data = null, asked = null, timer = 0, failed = "", known = {};
  const chosen = {}, drawers = new Set(), open = new Set(), ticked = new Set();
  async function call(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      return { ok: r.ok, status: r.status, j: await r.json().catch(() => ({})) };
    } catch (e) { return { ok: false, status: 0, j: {} }; }
  }
  const why = r => (r.status === 403 ? T("ic.remote") : r.status === 0 ? T("ic.offline") : (r.j.error && r.j.error.message) || `HTTP ${r.status}`);
  const row = id => ((data && data.functions) || []).find(f => f.id === id);
  const busy = f => !!(f && f.job && f.job.state === "running");
  const size = mb => (mb >= 1000 ? T("in.gb", nfmt(mb / 1000, 1)) : T("in.mb", nfmt(mb, 0)));

  function take(j) {
    data = j;
    for (const f of j.functions) {
      const was = known[f.id];
      known[f.id] = f.installed && !busy(f);
      if (was === false && known[f.id]) [...drawers].forEach(d => { if (d.id === f.id && d.ready && d.root.isConnected) d.ready(); });
    }
  }
  async function load(fresh) {
    if (!asked || fresh) asked = call("GET", "api/installs").then(r => { if (r.ok) { failed = ""; take(r.j); } else failed = why(r); });
    await asked; drawAll(); follow();
  }
  function follow() {
    clearTimeout(timer);
    if (data && data.running) timer = setTimeout(() => load(true), 1500);
  }
  function drawAll() { [...drawers].forEach(d => { if (d.root.isConnected || !d.shown) { d.shown = d.shown || d.root.isConnected; d.draw(); } else drawers.delete(d); }); }

  /* ---- the choices ---- */
  function optionsOf(f) {
    const mine = chosen[f.id] = chosen[f.id] || {};
    for (const o of f.options || []) if (mine[o.id] === undefined) mine[o.id] = o.many ? [...o.default] : o.default;
    return mine;
  }
  function total(f) {
    const o = optionsOf(f), missing = p => !p.installed;
    // the parts are listed for the standard choice: what another choice changes is counted from its own size
    let mb = f.parts.filter(missing).reduce((n, p) => n + p.mb, 0);
    for (const opt of f.options || []) for (const c of opt.choices) {
      const std = opt.many ? opt.default.includes(c.id) : opt.default === c.id, now = opt.many ? o[opt.id].includes(c.id) : o[opt.id] === c.id;
      if (std !== now && !c.installed) mb += now ? c.mb : -c.mb;
    }
    return Math.max(0, mb);
  }
  function choices(f, redraw) {
    const box = el("div", "in-opts"), mine = optionsOf(f);
    for (const o of f.options || []) {
      const set = el("fieldset", "in-opt"); set.append(el("legend", "", words(o.name)));
      for (const c of o.choices) {
        const l = el("label", "in-choice"), i = el("input");
        i.type = o.many ? "checkbox" : "radio"; i.name = `in-${f.id}-${o.id}`; i.value = c.id; i.id = `in-${f.id}-${o.id}-${c.id}`;
        i.disabled = c.disabled || busy(f) || (o.many && c.installed);
        i.checked = o.many ? c.installed || mine[o.id].includes(c.id) : mine[o.id] === c.id;
        i.onchange = () => { mine[o.id] = o.many ? (i.checked ? [...mine[o.id], c.id] : mine[o.id].filter(x => x !== c.id)) : c.id; redraw(); };
        const about = [c.installed ? T("ic.here") : c.mb ? size(c.mb) : "", words(c.note)].filter(Boolean).join(" · ");
        const t = el("span", "in-ct"); t.append(el("b", "", words(c.name)), el("small", "", about));
        l.append(i, t); set.append(l);
      }
      box.append(set);
    }
    return box;
  }

  /* ---- how it goes ---- */
  function progress(f) {
    const box = el("div", "in-parts"), job = f.job;
    const said = { waiting: T("in.s.waiting"), running: T("in.s.running"), done: T("in.s.done"), failed: T("in.s.failed"), skipped: T("in.s.skipped"), stopped: T("in.s.stopped") };
    for (const p of job.parts) {
      const line = el("div", "in-part"), pct = p.total > 0 ? Math.min(100, Math.floor(100 * p.done / p.total)) : null;
      line.dataset.state = p.state;
      const more = p.state === "running" ? [pct != null ? `${pct}%` : "", p.speed > 0 ? `${nfmt(p.speed / 1e6, 1)} MB/s` : ""].filter(Boolean).join(" · ") : "";
      line.append(el("span", "in-pn", words(p.name)), el("span", "in-ps", more || said[p.state] || p.state));
      if (p.state === "running") {
        const bar = el("progress", "in-bar"); bar.max = 100; if (pct != null) bar.value = pct; bar.setAttribute("aria-label", words(p.name)); line.append(bar);
      }
      if (p.error) line.append(el("p", "ic-err", p.error));
      box.append(line);
    }
    return box;
  }
  async function start(list) {
    const r = await call("POST", "api/installs", { install: list });
    if (r.ok) { take(r.j); failed = ""; list.forEach(w => delete chosen[w.id]); } else failed = why(r);
    drawAll(); follow();
    return r.ok;
  }
  async function stop(id) { const r = await call("POST", "api/installs/cancel", { id }); if (r.ok) take(r.j); drawAll(); follow(); }

  function action(f) {
    const box = el("div", "in-act");
    if (busy(f)) {
      const b = el("button", "btn", T("in.stop")); b.type = "button"; b.onclick = () => stop(f.id);
      box.append(b, el("small", "ic-size", T("ic.wait")));
      return box;
    }
    const extra = (f.options || []).some(o => o.many && optionsOf(f)[o.id].some(id => !(o.choices.find(c => c.id === id) || {}).installed)), whole = f.parts.every(p => p.installed);
    if (f.installed && whole && !extra) return box;
    const again = f.job && f.job.state !== "done";
    const b = el("button", "btn primary in-go", T(again ? "in.retry" : f.installed ? (extra ? "in.add" : "in.complete") : "in.install", words(f.name)));
    b.type = "button"; b.dataset.install = f.id; b.onclick = () => { b.disabled = true; start([{ id: f.id, options: optionsOf(f) }]); };
    const mb = total(f);
    box.append(b, el("small", "ic-size", mb > 0 ? T("in.size", size(mb)) : ""));
    return box;
  }
  function what(f) {
    const d = el("details", "in-what"); d.open = open.has(f.id); d.addEventListener("toggle", () => (d.open ? open.add(f.id) : open.delete(f.id)));
    d.append(el("summary", "", T("in.what")));
    const ul = el("ul");
    for (const p of f.parts) ul.append(el("li", "", `${words(p.name)} · ${p.installed ? T("ic.here") : p.mb ? size(p.mb) : T("in.nodl")}`));
    d.append(ul);
    return d;
  }
  function card(f, redraw) {
    const c = el("section", "in-card"), head = el("div", "in-head");
    c.dataset.function = f.id;
    head.append(el("h3", "", words(f.name)), el("span", "in-state " + (busy(f) ? "run" : f.installed ? "ok" : ""), busy(f) ? T("in.s.running") : f.installed ? T("ic.here") : T("in.missing")));
    c.append(head, el("p", "help", words(f.what)));
    if (f.error) c.append(el("p", "ic-err", f.error));
    if (!f.available) { if (!f.error) c.append(el("p", "help", T("ic.manual"))); return c; }
    if (busy(f)) c.append(progress(f));
    else { c.append(choices(f, redraw)); if (f.parts.length) c.append(what(f)); if (f.job && f.job.state !== "done") c.append(progress(f)); }
    c.append(action(f));
    return c;
  }
  function add(id, root, paint, ready) {
    [...drawers].forEach(d => { if (d.root === root) drawers.delete(d); });
    const d = { id, root, ready, shown: false, draw: () => {
      const at = document.activeElement && root.contains(document.activeElement) ? document.activeElement.id : "";
      root.replaceChildren(...paint(() => d.draw()));
      const back = at && document.getElementById(at); if (back) back.focus({ preventScroll: true });
    } };
    drawers.add(d); d.draw(); load(!data || !data.running);
  }
  const wait = () => [el("p", failed ? "ic-err" : "help", failed || T("ic.loading"))];

  let apps = null;                                   // the apps connected with one button (appconnect.js): one element, kept while the page is drawn again
  function page(root) {
    if (!apps && window.AppConnect) apps = window.AppConnect.mount(el("div"));
    add("*", root, redraw => {
      if (!data) return wait();
      const out = failed ? [el("p", "ic-err", failed)] : [];
      for (const g of ["main", "more"]) { const grid = el("div", "in-grid"); data.functions.filter(f => f.group === g).forEach(f => grid.append(card(f, redraw))); out.push(el("h2", "in-group", T("in.g." + g)), grid); }
      if (apps) out.push(el("h2", "in-group", T("apc.title")), el("p", "help", T("apc.help")), apps);
      const links = el("div", "in-links");
      for (const [key, go] of [["in.l.models", () => view("loader")], ["in.l.connectors", () => view("connectors")]]) { const b = el("button", "btn", T(key)); b.type = "button"; b.onclick = go; links.append(b); }
      out.push(el("h2", "in-group", T("in.g.other")), el("p", "help", T("in.other")), links);
      return out;
    });
  }
  /* true while the function is not here: the tab then shows this and nothing else */
  function gate(id, root, onReady) {
    const f = row(id);
    if (f && f.installed && !busy(f)) return false;
    if (![...drawers].some(d => d.root === root && d.id === id)) {
      add(id, root, redraw => {
        if (!data) return wait();
        const now = row(id), box = el("div", "in-gate");
        box.append(card(now, redraw));
        return failed ? [el("p", "ic-err", failed), box] : [box];
      }, onReady);
    }
    return true;
  }
  async function missing(id) { if (!data) await load(); const f = row(id); return !!f && (!f.installed || busy(f)); }

  function picker(root) {
    add("*", root, redraw => {
      if (!data) return wait();
      return data.functions.filter(f => f.available).map(f => {
        const c = el("section", "in-card"), l = el("label", "in-tick"), i = el("input"), t = el("span", "in-ct");
        i.type = "checkbox"; i.id = "in-tick-" + f.id; i.checked = ticked.has(f.id) || (f.installed && !busy(f)) || busy(f); i.disabled = f.installed || busy(f);
        i.onchange = () => { i.checked ? ticked.add(f.id) : ticked.delete(f.id); redraw(); };
        t.append(el("b", "", words(f.name)), el("small", "", `${words(f.what)} ${f.installed ? T("ic.here") : T("in.size", size(total(f)))}`));
        l.append(i, t); c.append(l);
        if (busy(f)) c.append(progress(f)); else if (ticked.has(f.id)) c.append(choices(f, redraw));
        return c;
      });
    });
  }
  async function startTicked() {
    const list = [...ticked].map(row).filter(f => f && !busy(f)).map(f => ({ id: f.id, options: optionsOf(f) }));
    if (!list.length) return "";
    if (!await start(list)) return failed;
    ticked.clear();
    return "";
  }
  window.Installs = { page, gate, missing, picker, startTicked, error: () => failed };

  const root = document.getElementById("in-root");
  const shown = () => { if (root && viewOn === "settings" && !root.closest("[data-sub]").hidden) page(root); };
  document.addEventListener("tadamoo:sub", shown);
  document.addEventListener("tadamoo:view", () => setTimeout(shown, 0));
  document.addEventListener("tadamoo:lang", drawAll);
})();

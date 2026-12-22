"use strict";
/* Models > Decisional: the small models that answer typed questions (a choice among a few options), and which function uses which.
   An engine is a model of this PC (loaded when asked, unloaded when idle) or Jev. A function that judges is pointed at one of them, or at none:
   then the loaded model judges. Everything the server says is put in the page as text. */
(() => {
  const panel = document.getElementById("ld-decision");
  if (!panel) return;
  const h = (tag, cls, ...kids) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    kids.flat().forEach(k => { if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k))); });
    return e;
  };
  const btn = (text, cls, onclick) => { const b = h("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };
  const field = (label, input, help) => { const l = h("label", "pv-field", h("span", "", label), input); if (help) l.append(h("small", "dim", help)); return l; };
  const input = (type, value, attrs) => { const i = h("input"); i.type = type; i.value = value == null ? "" : value; i.autocomplete = "off"; i.spellcheck = false; Object.assign(i, attrs || {}); return i; };
  const select = (options, value) => { const s = h("select", "", options.map(([v, t]) => Object.assign(h("option", "", t), { value: v }))); s.value = value; return s; };

  const tests = {};   // the last test result of each engine, kept across redraws
  const plans = {};   // per downloadable model: the plan shown, the license acknowledgement, the line under the card
  const plan = id => plans[id] || (plans[id] = { plan: null, err: "", checking: false, ack: false, msg: "", bad: false });
  const pick = o => (o && (LANG === "it" ? o.it : o.en)) || (o && o.en) || "";
  const size = n => (n >= 1e8 ? T("vo.size.gb", (n / 1e9).toFixed(1)) : T("vo.size.mb", Math.max(1, Math.round(n / 1e6))));
  let dlTimer = 0;
  let state = null, note = "", noteBad = false, adding = false, timer = 0, installing = false, job = null;

  async function call(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const why = r => (r.status === 0 ? T("pv.e.offline") : (r.data && r.data.error && r.data.error.message) || `HTTP ${r.status}`);
  const say = (text, bad) => { note = text; noteBad = !!bad; const n = panel.querySelector(".dc-note"); if (n) { n.textContent = note; n.dataset.bad = bad ? "1" : ""; n.hidden = !note; } };
  async function act(path, body, ok) {
    const r = await call("POST", path, body || {});
    if (r.ok) { if (r.data && r.data.engines) state = r.data; say(ok || T("pv.saved")); draw(); } else say(why(r), true);
    return r;
  }

  async function refresh() {
    const r = await call("GET", "api/decision");
    if (r.ok) { state = r.data; draw(); } else if (!state) panel.replaceChildren(h("p", "setnote warnnote", why(r)));
    const jr = await call("GET", "api/voice/engines");
    if (jr.ok) {
      job = jr.data.job || null;
      const was = installing;
      installing = !!(job && job.phase === "running" && (job.engines || []).includes("decision"));
      if (was && !installing) { const r2 = await call("GET", "api/decision"); if (r2.ok) { state = r2.data; draw(); } }
    }
    clearTimeout(timer);
    if (!panel.hidden && (installing || (state && state.engines.some(e => e.state === "loading")))) timer = setTimeout(refresh, 2500);
    if (state && state.download && ["running", "verifying"].includes(state.download.phase)) pollDownload();
  }

  /* ---- the models that can be installed from here ---- */
  async function pollDownload() {
    clearTimeout(dlTimer);
    if (panel.hidden || !state) return;
    const r = await call("GET", "api/decision/download/status");
    if (!r.ok) return;
    const was = state.download && state.download.phase;
    state.download = r.data;
    if (["running", "verifying"].includes(r.data.phase)) {
      const old = panel.querySelector(".dc-run");
      if (old) old.replaceWith(runBox()); else draw();
      dlTimer = setTimeout(pollDownload, 1000);
    } else if (["running", "verifying"].includes(was)) await refresh();
  }
  async function openPlan(m) {
    const s = plan(m.id);
    s.checking = true; s.err = ""; s.ack = false; draw();
    const r = await call("GET", "api/decision/download/plan?id=" + encodeURIComponent(m.id));
    s.checking = false;
    if (r.ok) s.plan = r.data; else s.err = why(r);
    draw();
  }
  async function confirmDownload(m) {
    const s = plan(m.id), p = s.plan;
    const r = await call("POST", "api/decision/download", { id: m.id, token: p.token, confirm: true, ack: s.ack });
    if (r.ok) { s.plan = null; s.ack = false; s.msg = ""; state.download = r.data; draw(); pollDownload(); return; }
    s.msg = why(r); s.bad = true;
    if (r.data && r.data.plan) s.plan = r.data.plan;
    draw();
  }
  function planView(m, s) {
    const p = s.plan, box = h("div", "dc-plan");
    box.append(h("h4", "", T("dc.cat.plan", m.name)), h("p", "", T("dc.cat.files", p.files.length, size(p.remaining_bytes), size(p.total_bytes))),
      h("p", "", T("dc.cat.dest", p.folder)));
    if (p.free_bytes != null) box.append(h("p", "", T("dc.cat.free", size(p.free_bytes))));
    box.append(h("div", "dc-license", h("b", "", T("dc.cat.license", p.license.name)), h("p", "", pick(p.license))));
    if (p.problems.length) {
      const bad = h("div", "dc-problems", h("b", "", T("dc.cat.problems")), h("ul", "", p.problems.map(x => h("li", "", (LANG === "it" ? x.text_it : x.text) || x.text))));
      bad.setAttribute("role", "alert"); box.append(bad);
    }
    const ack = input("checkbox", ""); ack.checked = s.ack; ack.disabled = !p.ok;
    ack.onchange = () => { s.ack = ack.checked; draw(); };
    const go = btn(T("dc.cat.confirm"), "primary", () => confirmDownload(m));
    go.disabled = !p.ok || !s.ack;
    box.append(h("label", "dc-check", ack, h("span", "", T("dc.cat.ack"))), h("p", "dim", T("dc.cat.env")),
      h("div", "pv-actions", go, btn(T("dc.cat.cancel"), "ghost", () => { s.plan = null; s.ack = false; draw(); })));
    return box;
  }
  function modelCard(m, busy) {
    const s = plan(m.id), card = h("li", "pv-card dc-model");
    const same = p => String(p || "").split("\\").join("/").replace(/\/+$/, "").toLowerCase();
    const used = state.engines.find(e => e.local && same(e.model) === same(m.path));
    card.append(h("div", "pv-head", h("b", "", m.name), h("span", "pv-badge", m.license.name), h("span", "pv-badge", size(m.size)),
      h("span", "dc-state", m.installed ? T("dc.cat.in") : T("dc.cat.not"))), h("p", "dim pv-meta", pick(m.notes)), h("p", "dim pv-meta", T("dc.cat.libs", m.libs.join(", "))));
    const row = h("div", "pv-actions");
    if (m.installed) {
      if (used) row.append(h("span", "dim", T("dc.cat.used", used.name)));
      else row.append(btn(T("dc.cat.use"), "", () => act("api/decision/engines", { type: "decision", name: m.name, model: m.path, device: "cuda", idle_minutes: state.idle_default }, T("dc.cat.added", m.name))));
      card.append(row);
    } else if (s.checking) card.append(h("p", "dim", T("dc.cat.checking")));
    else if (s.plan) card.append(planView(m, s));
    else {
      const b = btn(T("dc.cat.install"), "primary", () => openPlan(m)); b.disabled = busy;
      row.append(b);
      card.append(row);
      if (busy) card.append(h("p", "dim", T("dc.cat.busy")));
      if (s.err) card.append(h("p", "setnote warnnote", s.err));
    }
    if (s.msg) card.append(h("p", "setnote pv-testnote", s.msg));
    return card;
  }
  function runBox() {
    const d = (state && state.download) || {}, box = h("div", "dc-run");
    if (!d.id || d.phase === "idle" || !state.catalog.some(m => m.id === d.id)) { box.hidden = true; return box; }
    const pct = d.bytes_total ? Math.floor(100 * d.bytes_done / d.bytes_total) : 0, running = ["running", "verifying"].includes(d.phase);
    box.append(h("b", "", running ? T("dc.cat.running", d.name) : d.name));
    if (running) {
      const bar = h("div", "dc-progress"); bar.setAttribute("role", "progressbar"); bar.setAttribute("aria-valuemin", "0"); bar.setAttribute("aria-valuemax", "100");
      bar.setAttribute("aria-valuenow", String(pct)); bar.setAttribute("aria-label", d.name);
      const fill = h("div", "dc-fill"); fill.style.width = pct + "%"; bar.append(fill);
      box.append(bar, h("p", "dim", [d.phase === "verifying" ? T("dc.cat.verifying") : pct + "%", d.speed_bps > 1 ? (d.speed_bps / 1e6).toFixed(1) + " MB/s" : ""].filter(Boolean).join("  ")),
        btn(T("dc.cat.stop"), "ghost", async () => { await call("POST", "api/decision/download/cancel", {}); pollDownload(); }));
    } else if (d.phase === "done") box.append(h("p", "setnote", installing ? T("dc.env.busy") : T("dc.cat.done")));
    else if (d.phase === "cancelled") box.append(h("p", "setnote", T("dc.cat.stopped")));
    else if (d.phase === "failed") box.append(h("p", "setnote warnnote", T("dc.cat.failed", d.error ? pick({ it: d.error.it, en: d.error.en }) : "")));
    return box;
  }
  function modelsSection() {
    const sec = h("section", "sec dc-models"), busy = !!(state.download && ["running", "verifying"].includes(state.download.phase));
    sec.append(h("div", "sh", h("b", "", T("dc.cat"))), h("p", "setnote", T("dc.cat.help")));
    const list = h("ul", "pv-list");
    state.catalog.forEach(m => list.append(modelCard(m, busy)));
    sec.append(list, runBox());
    return sec;
  }

  /* ---- the environment the models run in ---- */
  function environmentSection() {
    const env = state.environment, sec = h("section", "sec dc-env");
    const mark = ok => h("span", "pv-badge", (ok ? "✓ " : "✗ ") + "");
    sec.append(h("div", "sh", h("b", "", T("dc.env"))), h("p", "setnote", T("dc.env.help")));
    if (!env.installed) {
      const go = btn(installing ? T("dc.env.busy") : T("dc.env.install"), "primary", async () => {
        if (!go.dataset.armed) { go.dataset.armed = "1"; go.textContent = T("dc.env.sure"); setTimeout(() => { go.dataset.armed = ""; go.textContent = T("dc.env.install"); }, 5000); return; }
        const r = await call("POST", "api/voice/engines/install", { engines: ["decision"], confirm: true });
        if (r.ok) { installing = true; say(T("dc.env.started")); refresh(); } else say(why(r), true);
      });
      go.disabled = installing;
      sec.append(h("p", "setnote warnnote", T("dc.env.missing")), go);
      if (installing && job && job.log) sec.append(h("pre", "dc-log", job.log.slice(-6).join("\n")));
      return sec;
    }
    const f = env.fast;
    sec.append(h("p", "dc-fast", mark(true), T("dc.env.ready"), " ", mark(f.flash_linear_attention), "flash-linear-attention ", mark(f.causal_conv1d), "causal-conv1d ", mark(f.mamba_ssm), "mamba-ssm"));
    if (!f.flash_linear_attention || !f.causal_conv1d || !f.mamba_ssm) sec.append(h("p", "setnote warnnote", T("dc.env.slow")));
    return sec;
  }

  /* ---- the engines ---- */
  function engineCard(e) {
    const card = h("li", "pv-card dc-engine");
    const run = e.run || {};
    const where = e.local ? (e.device === "cuda" ? "GPU" : "CPU") : T("pv.outside");
    const status = e.local ? (e.state === "unloaded" ? T("dc.unloaded") : T("dc.loaded", run.vram_mb || 0, run.idle_s || 0, run.requests || 0)) : (e.has_key ? T("pv.key.yes") : T("pv.key.no"));
    card.append(h("div", "pv-head", h("b", "", e.name), h("span", "pv-badge", e.type_label), h("span", "pv-badge", where), h("span", "dc-state", status)),
      h("p", "dim pv-meta", e.model || e.base_url || "—"));
    const row = h("div", "pv-actions");
    const out = h("p", "setnote pv-testnote dc-test"); out.setAttribute("role", "status");
    const show = (text, bad) => { tests[e.id] = text ? { text, bad: !!bad } : null; out.textContent = text || ""; out.dataset.bad = bad ? "1" : ""; out.hidden = !text; };
    show((tests[e.id] || {}).text, (tests[e.id] || {}).bad);
    if (e.local) {
      const dev = select([["cuda", "GPU (cuda)"], ["cpu", "CPU"]], e.device), idle = input("number", e.idle_minutes, { min: 0, max: 1440, step: 1, inputMode: "numeric" });
      const model = input("text", e.model);
      const test = btn(T("dc.test"), "", async () => {
        test.disabled = true; show(T("dc.test.busy"));
        const r = await call("POST", `api/decision/engines/${e.id}/test`, {});
        test.disabled = false;
        if (r.ok && r.data.ok) show(T("dc.test.ok", r.data.ms, r.data.load_s)); else show(T("dc.test.bad", r.data.error || (r.ok ? T("dc.test.wrong", r.data.choice) : why(r))), true);
        refresh();
      });
      row.append(btn(T("dc.load"), "", () => act(`api/decision/engines/${e.id}/load`, {}, T("dc.loaded.say"))), btn(T("dc.unload"), "ghost", () => act(`api/decision/engines/${e.id}/unload`, {}, T("dc.unloaded.say"))), test);
      card.append(h("div", "dc-fields", field(T("dc.model"), model), field(T("dc.device"), dev), field(T("dc.idle"), idle, T("dc.idle.help"))), row);
      row.append(btn(T("pv.save"), "primary", () => act(`api/decision/engines/${e.id}`, { model: model.value, device: dev.value, idle_minutes: idle.value })));
    } else card.append(row);
    let armed = false, t = 0;
    const del = btn(T("pv.remove"), "ghost", async () => {
      if (!armed) { armed = true; del.textContent = T("pv.remove.sure"); t = setTimeout(() => { armed = false; del.textContent = T("pv.remove"); }, 4000); return; }
      clearTimeout(t); act(`api/decision/engines/${e.id}/remove`, {}, T("pv.removed", e.name));
    });
    row.append(del);
    card.append(out);
    return card;
  }

  function addForm() {
    const f = h("form", "pv-form"); f.noValidate = true;
    const kind = select([["decision", T("dc.kind.local")], ["jev", T("dc.kind.jev")]], "decision");
    const found = select([["", "—"], ...state.found.map(m => [m.path, `${m.name} (${m.mb} MB)`])], "");
    const model = input("text", "", { placeholder: state.models_dir }), name = input("text", ""), url = input("text", ""), key = input("password", "");
    const dev = select([["cuda", "GPU (cuda)"], ["cpu", "CPU"]], "cuda"), idle = input("number", state.idle_default, { min: 0, max: 1440, step: 1, inputMode: "numeric" });
    found.onchange = () => { if (found.value) { model.value = found.value; if (!name.value) name.value = found.options[found.selectedIndex].text.replace(/ \(.*/, ""); } };
    const local = [field(T("dc.found"), found), field(T("dc.model"), model, T("dc.model.help")), field(T("dc.device"), dev), field(T("dc.idle"), idle, T("dc.idle.help"))];
    const cloud = [field(T("pv.f.url"), url, T("dc.jev.url")), field(T("pv.f.key"), key)];
    const show = () => { local.forEach(x => { x.hidden = kind.value !== "decision"; }); cloud.forEach(x => { x.hidden = kind.value !== "jev"; }); };
    kind.onchange = show; show();
    f.append(field(T("pv.f.type"), kind), field(T("pv.f.name"), name), ...local, ...cloud, h("div", "pv-actions", btn(T("pv.add"), "primary", async () => {
      const body = kind.value === "decision" ? { type: "decision", name: name.value, model: model.value, device: dev.value, idle_minutes: idle.value }
        : { type: "jev", name: name.value, base_url: url.value, api_key: key.value };
      const r = await act("api/decision/engines", body, T("pv.saved")); if (r.ok) adding = false;
    })));
    return f;
  }

  function enginesSection() {
    const sec = h("section", "sec dc-engines");
    sec.append(h("div", "sh", h("b", "", T("dc.engines"))), h("p", "setnote", T("dc.engines.help")));
    const list = h("ul", "pv-list");
    if (!state.engines.length) list.append(h("li", "dim", T("dc.none")));
    state.engines.forEach(e => list.append(engineCard(e)));
    sec.append(list);
    const add = h("details", "pv-add"); add.open = adding; add.ontoggle = () => { adding = add.open; };
    add.append(h("summary", "", T("dc.new")), addForm());
    sec.append(add);
    const dir = input("text", state.models_dir);
    sec.append(h("div", "dc-dir", field(T("dc.dir"), dir, T("dc.dir.help")), btn(T("pv.save"), "", () => act("api/decision/models-dir", { path: dir.value }))));
    return sec;
  }

  /* ---- which function uses which engine ---- */
  function featuresSection() {
    const sec = h("section", "sec dc-features");
    sec.append(h("div", "sh", h("b", "", T("dc.features"))), h("p", "setnote", T("dc.features.help")));
    const table = h("table", "pv-table");
    table.append(h("thead", "", h("tr", "", ["pv.fn", "pv.data", "dc.engine", "pv.consent", "pv.status"].map(k => h("th", "", T(k))))));
    const body = h("tbody");
    state.features.forEach(f => {
      const sel = select([["", T("dc.loadedmodel")], ...state.engines.map(e => [e.id, `${e.name} (${e.local ? T("pv.onpc") : T("pv.outside")})`])], f.engine);
      sel.setAttribute("aria-label", f.label);
      sel.onchange = async () => { const r = await act("api/decision/assign", { function: f.id, engine: sel.value }); if (!r.ok) sel.value = f.engine; };
      const consent = h("input"); consent.type = "checkbox"; consent.checked = f.consent; consent.disabled = !f.needs_consent;
      consent.setAttribute("aria-label", T("pv.consent.for", f.label));
      consent.onchange = async () => { const r = await call("POST", "api/llm/consent", { function: f.id, allowed: consent.checked }); say(r.ok ? T("pv.saved") : why(r), !r.ok); refresh(); };
      const outside = f.engine && !(state.engines.find(e => e.id === f.engine) || {}).local;
      const cell = (key, cls, ...kids) => { const td = h("td", cls, ...kids); td.dataset.label = T(key); return td; };
      body.append(h("tr", "", cell("pv.fn", "", f.label), cell("pv.data", "", T("pv.data." + f.data)), cell("dc.engine", "", sel),
        cell("pv.consent", "", f.needs_consent && outside ? consent : h("span", "dim", "—")), cell("pv.status", f.ok ? "" : "pv-bad", f.ok ? T("pv.ok") : f.why)));
    });
    table.append(body);
    sec.append(h("div", "pv-scroll", table));
    return sec;
  }

  function draw() {
    if (!state) return;
    const n = h("p", "setnote pv-note dc-note", note); n.setAttribute("role", "status"); n.hidden = !note; n.dataset.bad = noteBad ? "1" : "";
    panel.replaceChildren(n, environmentSection(), modelsSection(), enginesSection(), featuresSection());
  }

  document.addEventListener("basalt:models-sub", e => { if (e.detail === "decision") refresh(); else clearTimeout(timer); });
  document.addEventListener("tadamoo:key", () => { if (!panel.hidden) refresh(); });
})();

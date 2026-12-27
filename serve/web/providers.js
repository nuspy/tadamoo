"use strict";
/* Models > Providers: which provider each internal function of TaDaMoo uses (the Chat, the agent's loop, the planner, the judges),
   and the providers themselves (a model in this PC, a cloud service, a command-line agent, Jev that judges).
   What other programs see of this server does not change: it is the loaded model. Keys are write-only: they go to the server,
   which keeps them in the Windows credential manager; this page is only told that there is one. Everything the server says is
   put in the page as text. */
(() => {
  const SUB_KEY = "basalt.models.sub";
  const view = document.getElementById("view-loader");
  const panel = document.getElementById("ld-providers"), qwen = document.getElementById("ld-qwen"), conv = document.getElementById("ld-converter");
  if (!view || !panel) return;
  const load = (k, d) => { try { return localStorage.getItem(k) ?? d; } catch (e) { return d; } };
  const keep = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* this page only */ } };
  const h = (tag, cls, ...kids) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    kids.flat().forEach(k => { if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k))); });
    return e;
  };
  const btn = (text, cls, onclick) => { const b = h("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };

  const PRIMARY = "@primary";                                                    // a function that follows the Primary model
  let state = null, busy = false, editing = "", note = "", noteBad = false, loadProfiles = [];

  async function call(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  function explain(res) {
    const err = (res.data && res.data.error) || {};
    if (res.status === 0) return T("pv.e.offline");
    if (err.code === "not_allowed" && err.message) return err.message;           // the reason is specific: which function, which provider
    const key = err.code ? "pv.e." + err.code : "";
    return key && T(key) !== key ? T(key) : (err.message || `HTTP ${res.status}`);
  }
  const say = (t, bad) => { note = t; noteBad = !!bad; drawNote(); };
  function drawNote() { const n = panel.querySelector(".pv-note"); if (n) { n.textContent = note; n.dataset.bad = noteBad ? "1" : ""; n.hidden = !note; } }

  /* ---- the two sub-tabs ---- */
  function sub(which) {
    const prov = which === "providers", cv = which === "converter", lc = which === "llamacpp", vc = which === "voicesvc", us = which === "usage", bn = which === "bench", dc = which === "decision";
    panel.hidden = !prov; qwen.hidden = prov || cv || lc || vc || us || bn || dc;
    const dcPanel = document.getElementById("ld-decision");
    if (dcPanel) dcPanel.hidden = !dc;
    const dcTab = document.getElementById("sub-decision");
    if (dcTab) dcTab.setAttribute("aria-selected", String(dc));
    for (const [id, on] of [["ld-providers-extra", prov], ["ld-voicesvc-more", vc], ["ld-bench", bn]]) { const p = document.getElementById(id); if (p) p.hidden = !on; }
    const bnTab = document.getElementById("sub-bench");
    if (bnTab) bnTab.setAttribute("aria-selected", String(bn));
    const usPanel = document.getElementById("ld-usage");
    if (usPanel) usPanel.hidden = !us;
    const usTab = document.getElementById("sub-usage");
    if (usTab) usTab.setAttribute("aria-selected", String(us));
    const vcPanel = document.getElementById("ld-voicesvc");
    if (vcPanel) vcPanel.hidden = !vc;
    const vcTab = document.getElementById("sub-voicesvc");
    if (vcTab) vcTab.setAttribute("aria-selected", String(vc));
    if (conv) conv.hidden = !cv;
    const lcPanel = document.getElementById("ld-llamacpp");
    if (lcPanel) lcPanel.hidden = !lc;
    document.getElementById("sub-providers").setAttribute("aria-selected", String(prov));
    document.getElementById("sub-qwen").setAttribute("aria-selected", String(!prov && !cv && !lc && !vc && !us && !bn && !dc));
    const tab = document.getElementById("sub-converter");
    if (tab) tab.setAttribute("aria-selected", String(cv));
    const lcTab = document.getElementById("sub-llamacpp");
    if (lcTab) lcTab.setAttribute("aria-selected", String(lc));
    keep(SUB_KEY, which);
    if (prov) refresh();
    document.dispatchEvent(new CustomEvent("basalt:models-sub", { detail: which }));
  }
  document.getElementById("sub-providers").onclick = () => sub("providers");
  document.getElementById("sub-qwen").onclick = () => sub("qwen");
  const convTab = document.getElementById("sub-converter");
  if (convTab) convTab.onclick = () => sub("converter");
  const lcTabBtn = document.getElementById("sub-llamacpp");
  if (lcTabBtn) lcTabBtn.onclick = () => sub("llamacpp");
  const vcTabBtn = document.getElementById("sub-voicesvc");
  if (vcTabBtn) vcTabBtn.onclick = () => sub("voicesvc");
  const dcTabBtn = document.getElementById("sub-decision");
  if (dcTabBtn) dcTabBtn.onclick = () => sub("decision");
  const bnTabBtn = document.getElementById("sub-bench");
  if (bnTabBtn) bnTabBtn.onclick = () => sub("bench");
  const usTabBtn = document.getElementById("sub-usage");
  if (usTabBtn) usTabBtn.onclick = () => sub("usage");

  /* ---- reading ---- */
  async function refresh() {
    const r = await call("GET", "api/llm");
    if (r.ok) {
      state = r.data;
      const pr = await call("GET", "api/profiles");                              // the Loader's load profiles, for a route to this server
      loadProfiles = pr.ok ? (pr.data.load || []).map(p => p.name) : [];
      const pe = await call("GET", "api/personas");                              // the personalities a council role can take its job from
      personas = pe.ok ? (pe.data.personas || []).map(x => ({ slug: x.slug, name: x.name })) : [];
      draw();
    } else if (!state) { panel.replaceChildren(r.status === 401 ? keyForm(explain(r)) : h("p", "setnote warnnote", explain(r))); }
  }
  /* A server that wants a key answers 401 to every request while the page's key is missing or wrong: the panel says so and takes the key itself,
     so the tab is not a dead end. The key goes the way the page's own key box sends it, and the panel loads again when one arrives. */
  function keyForm(message) {
    const f = h("form", "sec pv-key"), input = h("input");
    input.type = "password"; input.id = "pv-key-input"; input.autocomplete = "off"; input.placeholder = T("pv.key.label"); input.setAttribute("aria-label", T("pv.key.label"));
    const go = h("button", "primary", T("pv.key.go")); go.type = "submit";
    f.append(h("p", "setnote warnnote", message), h("p", "setnote", T("pv.key.help")), input, go);
    f.onsubmit = e => {
      e.preventDefault();
      const key = input.value.trim();
      if (!key) { input.focus(); return; }
      window.setServerKey(key);
      document.dispatchEvent(new CustomEvent("tadamoo:key"));
    };
    return f;
  }
  document.addEventListener("tadamoo:key", () => { if (!state) refresh(); });

  /* ---- the strip: what is loaded and who uses it ---- */
  async function strip() {
    const box = h("section", "sec pv-strip");
    let st = null;
    try { const r = await fetch("v1/status", { cache: "no-store", headers: authHeaders() }); if (r.ok) st = await r.json(); } catch (e) { /* offline */ }
    const users = state.functions.filter(f => !f.now.provider).map(f => f.label);
    box.append(h("b", "", T("pv.loaded")), " ", st && st.loaded ? st.model : T("pv.noneLoaded"),
      h("span", "dim", " · " + T("pv.usedBy", users.length ? users.join(", ") : "—")));
    return box;
  }

  /* ---- the Primary model: one choice that every function set to it follows, at once ---- */
  function primarySection() {
    const pr = state.primary, sec = h("section", "sec pv-primary");
    const sel = h("select", "", [Object.assign(h("option", "", T("pv.primary.local")), { value: "" }), ...pr.options.map(o => Object.assign(h("option", "", o.label), { value: o.id }))]);
    sel.value = pr.id; sel.id = "pv-primary-sel";
    sel.onchange = async () => {
      const r = await call("POST", "api/llm/primary", { primary: sel.value });
      if (r.ok) { state = r.data; say(T("pv.saved")); document.dispatchEvent(new CustomEvent("basalt:llm-changed")); } else { say(explain(r), true); sel.value = pr.id; }
      draw();
    };
    sec.append(h("div", "sh", h("b", "", T("pv.primary"))), h("p", "setnote", T("pv.primary.help")),
      h("div", "pv-primary-row", field("pv-primary", T("pv.primary"), sel)),
      h("p", "setnote pv-primary-now", T("pv.primary.now", pr.label)), contextLine(pr.context));
    return sec;
  }

  /* ---- the table of functions ---- */
  function providerOptions(f) {
    const opts = [Object.assign(h("option", "", T("pv.local")), { value: "" }), Object.assign(h("option", "", T("pv.primary.option")), { value: PRIMARY })];
    state.providers.forEach(p => {
      if (f.kind === "chat" && (p.judge_only || p.speech_only)) return;
      if (f.kind === "chat" && f.tools && p.agent_only) return;
      opts.push(Object.assign(h("option", "", `${p.name} (${p.is_local ? T("pv.onpc") : T("pv.outside")})`), { value: p.id }));
    });
    return opts;
  }
  function functionsTable() {
    const sec = h("section", "sec pv-functions");
    sec.append(h("div", "sh", h("b", "", T("pv.functions"))), h("p", "setnote", T("pv.functions.help")), h("p", "setnote", T("pv.local.help")));
    const table = h("table", "pv-table");
    table.append(h("thead", "", h("tr", "", ["pv.fn", "pv.data", "pv.provider", "pv.status"].map(k => h("th", "", T(k))))));
    const body = h("tbody");
    state.functions.forEach(f => {
      if (f.kind === "judge") return;                                         // the judging functions are pointed at an engine in Models > Decisional
      const sel = h("select", "", providerOptions(f));
      sel.value = f.provider; sel.setAttribute("aria-label", f.label);
      sel.onchange = async () => {
        const r = await call("POST", "api/llm/assign", { function: f.id, provider: sel.value });
        if (r.ok) { state = r.data; say(T("pv.saved")); document.dispatchEvent(new CustomEvent("basalt:llm-changed")); } else { say(explain(r), true); sel.value = f.provider; }
        draw();
      };
      let force = null;
      if (f.id === "technical") {                                             // the provider that does the quick jobs also for a conversation on this PC
        const box = h("input"); box.type = "checkbox"; box.checked = !!f.forced; box.disabled = !f.now.provider; box.title = T("tech.force.help");
        box.onchange = async () => {
          const r = await call("POST", "api/llm/technical/force", { on: box.checked });
          if (r.ok) { state = r.data; say(T("pv.saved")); } else say(explain(r), true);
          draw();
        };
        force = h("label", "pv-force", box, h("span", "", T("tech.force")));
      }
      const target = f.provider === PRIMARY ? state.primary.id : f.provider;
      const outside = target && !(state.providers.find(p => p.id === target) || {}).is_local;
      const cell = (key, cls, ...kids) => { const td = h("td", cls, ...kids); td.dataset.label = T(key); return td; };          // the label shows on a narrow screen, where a row is a card
      body.append(h("tr", "", cell("pv.fn", "", f.label), cell("pv.data", "", T("pv.data." + f.data)), cell("pv.provider", "", sel, force),
        cell("pv.status", f.ok ? "" : "pv-bad", f.ok ? T("pv.ok") : f.why, outside && f.data === "personal" ? h("div", "dim", T("pv.outside.note")) : null, h("div", "dim pv-now", f.now.via === "refused" ? T("pv.via.refused") : T("pv.f.now", f.now.label)))));
    });
    table.append(body);
    sec.append(h("div", "pv-scroll", table));
    return sec;
  }

  /* ---- other programs calling this server with the OpenAI or the Anthropic interface: the provider chosen for them in the table, else the loaded local model ---- */
  function externalRequests() {
    const sec = h("section", "sec pv-external");
    sec.append(h("div", "sh", h("b", "", T("pv.external"))), h("p", "pv-external-who", T("pv.external.who")), h("p", "setnote", T("pv.external.help")));
    return sec;
  }

  /* ---- the council: the roles with their route, rounds, the cap on calls and when the model may convene it ---- */
  let draft = null, dirty = false, personas = [];
  const touch = () => { dirty = true; };
  const clone = o => JSON.parse(JSON.stringify(o));
  const outsideRoute = pid => { const to = pid === PRIMARY ? state.primary.id : pid; return !!to && !((state.providers.find(p => p.id === to) || {}).is_local); };
  const option = (value, text) => Object.assign(h("option", "", text), { value });
  const routeOptions = () => [option("", T("pv.local")), option(PRIMARY, T("pv.primary.option")), ...state.providers.filter(p => !p.judge_only && !p.speech_only).map(p => option(p.id, `${p.name} (${p.is_local ? T("pv.onpc") : T("pv.outside")})`))];
  const personaOptions = role => [option("", T("pv.council.persona.none")), ...personas.map(x => option(x.slug, x.name)),
    ...(role.persona && !personas.some(x => x.slug === role.persona) ? [option(role.persona, T("pe.gone", role.persona))] : [])];
  const nameOfRoute = pid => pid === PRIMARY ? T("pv.primary.option") : (state.providers.find(p => p.id === pid) || {}).name || T("pv.local.short");

  /* one role, closed to a line (enabled box, name, route) and opened to its fields */
  function roleBox(role, moderator, lim) {
    const box = h("details", "pv-crole"), sum = h("summary", "pv-crole-sum");
    const on = h("input"); on.type = "checkbox"; on.checked = role.enabled !== false; on.setAttribute("aria-label", T("pv.council.enabled", role.name));
    const tick = h("label", "pv-tick", on);
    on.onclick = e => e.stopPropagation(); tick.onclick = e => e.stopPropagation();
    on.onchange = () => { role.enabled = on.checked; touch(); box.dataset.off = role.enabled ? "" : "1"; };
    box.dataset.off = role.enabled === false ? "1" : "";
    const title = h("span", "pv-crole-name", role.name || "…"), where = h("span", "pv-badge", nameOfRoute(role.route));
    sum.append(...(moderator ? [] : [tick]), title, where, role.ok === false && role.route ? h("span", "pv-bad", "!") : "");
    const name = h("input"), job = h("textarea"), persona = h("select", "", personaOptions(role)), route = h("select", "", routeOptions());
    name.type = "text"; name.maxLength = lim.name; name.value = role.name; name.autocomplete = "off";
    job.rows = 2; job.maxLength = lim.job; job.value = role.job; persona.value = role.persona || ""; route.value = role.route || "";
    name.oninput = () => { role.name = name.value; title.textContent = name.value || "…"; touch(); };
    job.oninput = () => { role.job = job.value; touch(); };
    persona.onchange = () => { role.persona = persona.value; touch(); };
    route.onchange = () => { role.route = route.value; touch(); where.textContent = nameOfRoute(role.route); };
    const body = h("div", "pv-crole-body", field("", T("pv.council.name"), name), field("", T("pv.council.persona"), persona, T("pv.council.persona.help")),
      field("", T("pv.council.job"), job), field("", T("pv.council.route"), route),
      role.ok === false && role.route && role.why ? h("p", "setnote pv-bad", role.why) : null);
    box.append(sum, body);
    return { box, body };
  }

  function councilSection() {
    const c = state.council, lim = c.limits, sec = h("section", "sec pv-council");
    if (!draft || !dirty) { draft = clone(c.settings); dirty = false; }
    const cur = draft;
    sec.append(h("div", "sh", h("b", "", T("pv.council"))), h("p", "setnote", T("pv.council.help")));
    const num = (value, min, max, set) => { const i = h("input"); i.type = "number"; i.min = String(min); i.max = String(max); i.value = value; i.inputMode = "numeric"; i.oninput = () => { set(i.value === "" ? NaN : Number(i.value)); touch(); }; return i; };
    const auto = h("select", "", ["off", "ask", "auto"].map(m => option(m, T("pv.council.auto." + m))));
    auto.value = cur.council_auto; auto.onchange = () => { cur.council_auto = auto.value; touch(); };
    sec.append(h("div", "pv-cgrid", field("pv-c-rounds", T("pv.council.rounds"), num(cur.rounds, 1, lim.rounds, v => { cur.rounds = v; }), T("pv.council.rounds.help", lim.rounds)),
      field("pv-c-cap", T("pv.council.cap"), num(cur.max_calls, 0, 100000, v => { cur.max_calls = v; }), T("pv.council.cap.help", lim.calls_min)),
      field("pv-c-auto", T("pv.council.auto"), auto, T("pv.council.auto.help"))));
    const list = h("div", "pv-clist");
    cur.roles.forEach((r, i) => {
      const { box, body } = roleBox(r, false, lim);
      body.append(btn(T("pv.council.remove"), "ghost", () => { cur.roles.splice(i, 1); touch(); draw(); }));
      list.append(box);
    });
    sec.append(h("div", "pv-chead", h("b", "", T("pv.council.advisers", cur.roles.filter(r => r.enabled !== false).length, cur.roles.length))), list);
    sec.append(btn(T("pv.council.add"), "", () => { if (cur.roles.length < lim.roles) { cur.roles.push({ id: "", name: "", job: "", enabled: true, persona: "", route: state.primary.default_for_new ? PRIMARY : "", consent: false }); touch(); draw(); } }));
    sec.append(h("div", "pv-chead", h("b", "", T("pv.council.moderator"))), roleBox(cur.moderator, true, lim).box);
    const e = c.estimate;
    const cost = h("p", "pv-cost", e.ready ? T("pv.council.cost", e.calls_min, e.calls_max, e.read_tokens_min, e.read_tokens_max, e.written_tokens_max) : T("pv.council.few"));
    cost.setAttribute("role", "status");
    sec.append(cost);
    (e.notes || []).forEach(n => sec.append(h("p", "setnote warnnote", n)));
    if (e.outside_calls_max) sec.append(h("p", "setnote warnnote", T("pv.council.outside", e.outside_calls_max)));
    if (dirty) sec.append(h("p", "setnote", T("pv.council.unsaved")));
    const send = () => ({ rounds: cur.rounds, max_calls: cur.max_calls || 0, council_auto: cur.council_auto,
      roles: cur.roles.map(r => ({ id: r.id, name: r.name, job: r.job, enabled: r.enabled !== false, persona: r.persona || "", route: r.route || "" })),
      moderator: { name: cur.moderator.name, job: cur.moderator.job, persona: cur.moderator.persona || "", route: cur.moderator.route || "" } });
    const save = async body => { const r = await call("POST", "api/llm/council", body); if (r.ok) { state = r.data; dirty = false; draft = null; say(T("pv.saved")); draw(); } else say(explain(r), true); };
    sec.append(h("div", "pv-actions", btn(T("pv.save"), "primary", () => save(send())), btn(T("pv.council.reset"), "ghost", () => save(c.defaults))));
    return sec;
  }

  /* ---- the providers ---- */
  /* the order of the list is the order the providers are tried in when the chosen route does not answer */
  async function putOrder(ids) {
    const r = await call("POST", "api/llm/providers/order", { ids });
    if (r.ok) { say(T("pv.order.saved")); await refresh(); } else say(explain(r), true);
  }
  function moved(id, to) {                                                    // the ids with `id` put at position `to`
    const ids = state.providers.map(x => x.id).filter(x => x !== id);
    ids.splice(Math.max(0, Math.min(ids.length, to)), 0, id);
    return ids;
  }
  function orderControls(p, i, n) {
    const up = btn("▲", "ghost", () => putOrder(moved(p.id, i - 1))), down = btn("▼", "ghost", () => putOrder(moved(p.id, i + 1)));
    up.setAttribute("aria-label", T("pv.order.up", p.name)); down.setAttribute("aria-label", T("pv.order.down", p.name));
    up.disabled = i === 0; down.disabled = i === n - 1;
    return h("div", "pv-order", h("span", "pv-pos", String(i + 1)), up, down);
  }
  let dragged = "";
  function dragRows(card, p, i) {                                             // a mouse drags a card onto another; touch and keyboard use the arrows
    card.draggable = editing !== p.id;
    card.addEventListener("dragstart", e => { dragged = p.id; e.dataTransfer.effectAllowed = "move"; try { e.dataTransfer.setData("text/plain", p.id); } catch (err) { /* the id is kept in `dragged` */ } card.classList.add("pv-dragging"); });
    card.addEventListener("dragend", () => { dragged = ""; card.classList.remove("pv-dragging"); });
    card.addEventListener("dragover", e => { if (dragged && dragged !== p.id) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; } });
    card.addEventListener("drop", e => { e.preventDefault(); if (dragged && dragged !== p.id) putOrder(moved(dragged, i)); dragged = ""; });
  }
  function contextLine(c) {                                                  // the context a route works with, and where the number comes from
    const line = h("p", "dim pv-meta pv-ctxline", T("pv.ctx." + c.from, nfmt(c.tokens)) + (c.declared ? " · " + T("pv.ctx.declared", nfmt(c.declared)) : ""));
    line.dataset.from = c.from;
    if (c.declared && c.tokens > c.declared) line.classList.add("over");
    return line;
  }
  function providerCard(p, i, n) {
    const card = h("li", "pv-card");
    dragRows(card, p, i);
    const head = h("div", "pv-head", orderControls(p, i, n), h("b", "", p.name), h("span", "pv-badge", p.is_local ? T("pv.onpc") : T("pv.outside")),
      p.judge_only ? h("span", "pv-badge", T("pv.judgeOnly")) : null, p.speech_only ? h("span", "pv-badge", T("pv.speechOnly")) : null, p.agent_only ? h("span", "pv-badge", T("pv.agentOnly")) : null);
    const meta = h("p", "dim pv-meta", `${p.label || p.type}${p.model ? " · " + p.model : ""}${p.base_url ? " · " + p.base_url : ""} · ${p.has_key ? T("pv.key.yes") : T("pv.key.no")}`);
    const cap = p.daily_token_cap ? h("p", "dim pv-meta", T("pv.cap", nfmt(p.used_today), nfmt(p.daily_token_cap))) : null;
    const ctx = p.judge_only || p.speech_only ? null : contextLine(p.context);
    const row = h("div", "pv-actions");
    const test = btn(T("pv.test"), "", async () => { test.disabled = true; const r = await call("POST", `api/llm/providers/${p.id}/test`, {}); test.disabled = false; say(r.ok && r.data.ok ? T("pv.test.ok", p.name) : T("pv.test.bad", p.name, (r.data && r.data.error) || (r.data && r.data.note) || explain(r)), !(r.ok && r.data.ok)); });
    row.append(test, btn(T("pv.edit"), "ghost", () => { editing = p.id; draw(); }), removeButton(p));
    card.append(head, meta);
    if (ctx) card.append(ctx);
    if (cap) card.append(cap);
    card.append(row);
    if (editing === p.id) card.append(keptForm(p));
    return card;
  }
  function removeButton(p) {
    let armed = false, timer = 0;
    const b = btn(T("pv.remove"), "ghost", async () => {                      // two presses: it is not given back
      if (!armed) { armed = true; b.textContent = T("pv.remove.sure"); timer = setTimeout(() => { armed = false; b.textContent = T("pv.remove"); }, 4000); return; }
      clearTimeout(timer);
      const r = await call("POST", `api/llm/providers/${p.id}/remove`, {});
      if (r.ok) { say(T("pv.removed", p.name)); await refresh(); } else say(explain(r), true);
    });
    return b;
  }

  function field(id, label, input, help) {
    const l = h("label", "pv-field", h("span", "", label), input);
    if (help) l.append(h("small", "dim", help));
    return l;
  }
  /* a form someone has begun to fill in: the page draws itself again when it reads the server, and it must not come back empty */
  const begun = new Map();                                                               // the provider's id ("" for a new one) -> its form
  function keptForm(existing) {
    const id = existing ? existing.id : "";
    if (begun.has(id)) return begun.get(id);
    const f = form(existing), keepIt = () => begun.set(id, f);
    ["input", "change", "click"].forEach(k => f.addEventListener(k, keepIt, true));      // capture: before Save and Cancel, which let it go
    return f;
  }
  function form(existing) {
    const f = h("form", "pv-form"); f.noValidate = true;
    const type = h("select", "", state.types.filter(t => t.type !== "jev" || (existing && existing.type === "jev")).map(t => Object.assign(h("option", "", t.label), { value: t.type })));
    if (existing && !state.types.some(t => t.type === existing.type)) type.append(Object.assign(h("option", "", existing.label || existing.type), { value: existing.type }));
    const profile = h("select", "", [Object.assign(h("option", "", T("pv.f.profile.default")), { value: "" }), ...loadProfiles.map(n => Object.assign(h("option", "", n), { value: n }))]);
    const name = h("input"), url = h("input"), model = h("input"), key = h("input"), cap = h("input"), level = h("select", "", state.reasoning_levels.map(l => Object.assign(h("option", "", l.label || l.value), { value: l.value })));
    key.type = "password"; key.autocomplete = "off"; key.spellcheck = false;
    cap.type = "number"; cap.min = "0"; cap.step = "1000"; cap.inputMode = "numeric";
    const ctx = h("input"), most = h("input"), out = h("input"), reply = h("input");     // most: the longest the model takes, from the provider's list or written by hand
    const auto = h("input"), idleMin = h("input"), startCmd = h("input");                     // unload by itself when idle: for the models that run on this PC
    auto.type = "checkbox"; idleMin.type = "number"; idleMin.min = "1"; idleMin.max = "1440"; idleMin.step = "1"; idleMin.inputMode = "numeric";
    startCmd.type = "text"; startCmd.autocomplete = "off"; startCmd.spellcheck = false;
    idleMin.value = existing && existing.idle_minutes ? existing.idle_minutes : 10;
    if (existing) { auto.checked = !!existing.auto_unload; startCmd.value = existing.start_command || ""; }
    [ctx, most, out, reply].forEach(i => { i.type = "number"; i.min = "0"; i.step = "1000"; i.inputMode = "numeric"; });
    [name, url, model].forEach(i => { i.type = "text"; i.autocomplete = "off"; i.spellcheck = false; });
    if (existing) { ctx.value = existing.context_window || ""; most.value = existing.context_declared || ""; out.value = existing.max_output || ""; reply.value = existing.reply_length || ""; }
    if (existing) { profile.value = existing.profile || ""; type.value = existing.type; name.value = existing.name || ""; url.value = existing.base_url || ""; model.value = existing.model || ""; cap.value = existing.daily_token_cap || ""; level.value = existing.reasoning_level || "inherit"; }
    const hint = () => { const t = state.types.find(x => x.type === type.value) || {}; url.placeholder = t.base_url || ""; key.placeholder = existing && existing.has_key ? T("pv.key.keep") : ""; };
    const profileField = field("pv-profile", T("pv.f.profile"), profile, T("pv.f.profile.help"));
    const here = () => type.value === "basalt";
    const limitFields = [field("pv-most", T("pv.f.most"), most, T("pv.f.most.help")), field("pv-ctx", T("pv.f.ctx"), ctx, T("pv.f.ctx.help")), field("pv-out", T("pv.f.out"), out, T("pv.f.out.help")), field("pv-reply", T("pv.f.reply"), reply, T("pv.f.reply.help"))];
    const canIdle = () => ["basalt", "lmstudio", "vllm", "llamacpp"].includes(type.value);
    const startField = field("pv-startcmd", T("pv.f.startcmd"), startCmd, T("pv.f.startcmd.help"));
    const idleFields = [h("label", "pv-field pv-check", auto, h("span", "", T("pv.f.auto"))), field("pv-idle", T("pv.f.idle"), idleMin, T("pv.f.idle.help")), startField];
    const levelField = field("pv-level", T("pv.f.level"), level);              // a model run on this PC takes its reasoning level from where it is loaded
    const idleShow = () => { idleFields.forEach(x => { x.hidden = !canIdle(); }); startField.hidden = type.value !== "vllm"; levelField.hidden = canIdle(); };
    const idleBody = () => canIdle() ? { auto_unload: auto.checked, idle_minutes: idleMin.value === "" ? 10 : idleMin.value, ...(type.value === "vllm" ? { start_command: startCmd.value } : {}) } : {};
    type.onchange = () => { hint(); profileField.hidden = !here(); limitFields.forEach(x => { x.hidden = here(); }); idleShow(); }; hint(); profileField.hidden = !here(); limitFields.forEach(x => { x.hidden = here(); }); idleShow();
    /* the models of the provider: loaded with the address and key as they are in the form (or the saved key), picked from a list, or typed */
    const pick = h("select", "pv-pick"); pick.hidden = true; pick.setAttribute("aria-label", T("pv.f.model"));
    let listed = [], mostOf = model.value;                                               // the model the number in `most` belongs to
    const over = h("small", "pv-over"); over.setAttribute("role", "status"); over.hidden = true;
    const overLook = () => {                                                             // as for a model's file: over what is declared it is red, and used as written
      const declared = Number(most.value) || 0, high = declared > 0 && Number(ctx.value) > declared;
      ctx.placeholder = String(declared || state.context_assumed || "");
      ctx.classList.toggle("over", high); over.hidden = !high;
      over.textContent = high ? T("pv.ctx.over", nfmt(Number(ctx.value)), nfmt(declared)) : "";
    };
    ctx.addEventListener("input", overLook);
    most.addEventListener("input", () => { mostOf = model.value; overLook(); });
    model.addEventListener("input", () => {                                              // another model: the number was not its own
      const given = (listed.find(m => m.id === model.value) || {}).context;
      if (given) most.value = given; else if (mostOf && model.value !== mostOf) most.value = "";
      if (given || !most.value) mostOf = given ? model.value : "";
      overLook();
    });
    pick.onchange = () => {                                                              // the context the provider gives with its list is taken when the model is picked, and saved with the rest
      if (!pick.value) return;
      model.value = pick.value;
      const given = (listed.find(m => m.id === pick.value) || {}).context;
      if (given || pick.value !== mostOf) most.value = given || "";
      mostOf = pick.value;
      overLook();
      const row = listed.find(m => m.id === pick.value) || {};
      loadNote.textContent = !given ? T("pv.f.load.noctx") : row.from === "docs" ? T(row.max_output ? "pv.f.load.docs.out" : "pv.f.load.docs", nfmt(given), nfmt(row.max_output || 0)) : T("pv.f.load.ctx", nfmt(given));
    };
    const loadNote = h("small", "dim pv-loadnote"); loadNote.setAttribute("role", "status"); loadNote.setAttribute("aria-live", "polite");
    const loadBtn = btn(T("pv.f.load"), "ghost pv-load", async () => {
      if (!canLoad()) { loadNote.textContent = T("pv.f.load.hint"); return; }              // greyed, but still reachable: tap or focus says why
      loadBtn.setAttribute("aria-busy", "true"); loadNote.textContent = T("pv.f.load.busy");
      const r = await call("POST", "api/llm/models", { type: type.value, base_url: url.value, api_key: key.value, id: existing ? existing.id : "" });
      loadBtn.removeAttribute("aria-busy");
      if (!r.ok) { loadNote.textContent = T("pv.f.load.bad", (r.data.error && r.data.error.message) || explain(r)); return; }
      const list = listed = r.data.models || [];
      pick.replaceChildren(Object.assign(h("option", "", "—"), { value: "" }), ...list.map(m => Object.assign(h("option", "", m.label && m.label !== m.id ? `${m.label} (${m.id})` : m.id), { value: m.id })));
      pick.value = list.some(m => m.id === model.value) ? model.value : ""; pick.hidden = !list.length;
      loadNote.textContent = T("pv.f.load.ok", list.length);
    });
    loadBtn.id = "pv-load-btn"; loadBtn.setAttribute("aria-describedby", "pv-load-hint-" + (existing ? existing.id : "new")); loadNote.id = "pv-load-hint-" + (existing ? existing.id : "new");
    const canLoad = () => {                                                              // the address (typed, or the kind's own) and the key (typed, saved, or none needed)
      const t = state.types.find(x => x.type === type.value) || {};
      if (/_cli$/.test(type.value)) return true;
      return !!((url.value.trim() || t.base_url) && (key.value.trim() || (existing && existing.has_key) || t.auth === "none"));
    };
    const syncLoad = () => { const off = !canLoad(); loadBtn.setAttribute("aria-disabled", String(off)); loadBtn.classList.toggle("is-off", off); loadBtn.title = off ? T("pv.f.load.hint") : ""; if (!off && loadNote.textContent === T("pv.f.load.hint")) loadNote.textContent = ""; };
    [url, key].forEach(i => i.addEventListener("input", syncLoad)); type.addEventListener("change", syncLoad);
    loadBtn.addEventListener("focus", () => { if (!canLoad()) loadNote.textContent = T("pv.f.load.hint"); });
    const modelRow = h("div", "pv-modelrow", model, loadBtn);
    f.append(field("pv-type", T("pv.f.type"), type), field("pv-name", T("pv.f.name"), name), field("pv-url", T("pv.f.url"), url, T("pv.f.url.help")),
      field("pv-model", T("pv.f.model"), modelRow, loadNote), h("div", "pv-pickrow", pick), field("pv-key", T("pv.f.key"), key, T("pv.f.key.help")),
      profileField, levelField, field("pv-cap", T("pv.f.cap"), cap, T("pv.f.cap.help")), ...limitFields, ...idleFields);
    limitFields[1].append(over); overLook();
    syncLoad();
    const testNote = h("p", "setnote pv-testnote"); testNote.setAttribute("role", "status"); testNote.setAttribute("aria-live", "polite");
    const testBtn = btn(T("pv.f.test"), "", async () => {                                // one small request with the form's values; nothing is saved
      testBtn.disabled = true; testNote.dataset.bad = ""; testNote.textContent = T("pv.f.test.busy");
      const r = await call("POST", "api/llm/try", { type: type.value, base_url: url.value, api_key: key.value, model: model.value, id: existing ? existing.id : "" });
      testBtn.disabled = false;
      const ok = r.ok && r.data.ok;
      testNote.dataset.bad = ok ? "" : "1";
      testNote.textContent = ok ? T("pv.f.test.ok", r.data.ms) : T("pv.f.test.bad", (r.data && r.data.error && r.data.error.message) || (r.data && r.data.error) || explain(r));
    });
    f.append(h("div", "pv-actions", btn(existing ? T("pv.save") : T("pv.add"), "primary", async () => {
      const body = { ...idleBody(), type: type.value, name: name.value, base_url: url.value, model: model.value, api_key: key.value, reasoning_level: canIdle() ? "inherit" : level.value, daily_token_cap: cap.value === "" ? 0 : cap.value, profile: here() ? profile.value : "", context_window: here() ? 0 : ctx.value, context_declared: here() ? 0 : most.value, max_output: here() ? 0 : out.value, reply_length: here() ? 0 : reply.value };
      const r = existing ? await call("POST", `api/llm/providers/${existing.id}`, body) : await call("POST", "api/llm/providers", body);
      if (r.ok) { editing = ""; key.value = ""; begun.delete(existing ? existing.id : ""); say(T("pv.saved")); await refresh(); } else say(explain(r), true);
    }), testBtn, existing ? btn(T("pv.cancel"), "ghost", () => { editing = ""; begun.delete(existing.id); draw(); }) : null), testNote);
    return f;
  }
  function providersSection() {
    const sec = h("section", "sec pv-providers");
    sec.append(h("div", "sh", h("b", "", T("pv.providers"))), h("p", "setnote", T("pv.providers.help")));
    const list = h("ul", "pv-list"), shown = state.providers.filter(p => !p.judge_only);        // Jev and the decision engines are listed in Models > Decisional
    if (!shown.length) list.append(h("li", "dim", T("pv.none")));
    shown.forEach((p, i) => list.append(providerCard(p, i, shown.length)));
    sec.append(list);
    const add = h("details", "pv-add"); add.append(h("summary", "", T("pv.new")), keptForm(null));
    sec.append(add);
    if (state.shared.length) {
      sec.append(h("div", "pv-import", h("p", "setnote", T("pv.import.help")), ...state.shared.map(s => {
        const done = state.imported.includes(s.path);
        return btn(done ? T("pv.import.done", s.path) : T("pv.import.copy", s.providers, s.path), "ghost", async () => {
          const r = await call("POST", "api/llm/import", { path: s.path });
          if (r.ok) { state = r.data; say(r.data.already ? T("pv.import.already") : T("pv.import.ok", r.data.imported)); draw(); } else say(explain(r), true);
        });
      })));
    }
    return sec;
  }

  async function draw() {
    if (!state) return;
    const top = await strip();
    const noteEl = h("p", "setnote pv-note", note); noteEl.setAttribute("role", "status"); noteEl.hidden = !note; noteEl.dataset.bad = noteBad ? "1" : "";
    // the main model, its providers, which one each function uses and the outside programs belong together: one folder (cardtabs.js), the council its own
    const together = h("div", "pv-together", primarySection(), providersSection(), functionsTable(), externalRequests());
    together.dataset.ctGroup = "1"; together.dataset.ctTitle = T("pv.together");
    const at = document.activeElement, writing = at && panel.contains(at) ? at : null;
    panel.replaceChildren(noteEl, top, together, councilSection());
    if (writing && panel.contains(writing)) writing.focus({ preventScroll: true });
  }

  document.addEventListener("tadamoo:view", e => { if (e.detail === "loader" && !panel.hidden) refresh(); });
  applyT(view.querySelector(".subtabs"));
  const saved = load(SUB_KEY, "qwen");
  sub(["providers", "converter", "llamacpp", "voicesvc", "usage", "bench", "decision"].includes(saved) ? saved : "qwen");
  if (saved.startsWith("engine:")) keep(SUB_KEY, saved);                       // engines.js restores its own tab
})();

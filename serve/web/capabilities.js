"use strict";
/* The capabilities found on this PC, drawn where each belongs: the visual analysis in Models > Providers; the skills and MCP servers found here as a
   tree (usable unless the person turns them off) in Connectors > Skills and > MCP servers, by kind; the MCP apps in Connectors > MCP apps; and in
   Connectors > Sources and search online the skill folders, the settings of the search online (which sources are asked, the minimum score and the
   weights, whether the best candidate above the minimum is installed without asking), the install requests the agent queued (the person installs
   one candidate or rejects the request), the list of what TaDaMoo installed, with Remove, and the other entries of the tree. What an MCP app may do
   when it calls a tool is set in Settings > Permissions. Everything the server says is put in the page as text. */
(() => {
  const hosts = { visual: document.getElementById("cp-host-visual"), tree: document.getElementById("cp-host-tree"),
                  apps: document.getElementById("cp-host-apps"), sources: document.getElementById("cp-host-sources") };
  if (!hosts.tree) return;
  const TREE_KINDS = { skill: ["skill"], mcp_server: ["mcp"] };                  // the sub-tab of Connectors that shows each kind; the rest under Sources
  let cxSub = "skill";
  let state = null, filter = "", note = "", noteBad = false, review = null, requests = [], visionOn = null, signed = {}, waiting = 0, online = null, armed = 0, armTimer = 0;
  let ownClient = {}, redirectUri = "", clientOpen = "", oauthEntries = [];
  const opened = new Set();

  const h = (tag, cls, ...kids) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    kids.flat().forEach(k => { if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k))); });
    return e;
  };
  const btn = (text, cls, fn, tip) => { const b = h("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = fn; if (tip) b.title = tip; return b; };
  const pick = o => (o && (o[LANG] || o.en)) || "";

  async function call(method, path, payload) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(payload ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: payload ? JSON.stringify(payload) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const why = r => {
    const e = (r.data && r.data.error) || {};
    if (r.status === 0) return T("cp.e.offline");
    const k = e.code ? "cp.e." + e.code : "";
    return k && T(k) !== k ? T(k) : (e.message || `HTTP ${r.status}`);
  };
  const say = (t, bad) => { note = t; noteBad = !!bad; paintNote(); };
  function paintNote() { Object.values(hosts).forEach(x => { const n = x && x.querySelector(".cp-note"); if (n) { n.textContent = note; n.dataset.bad = noteBad ? "1" : ""; n.hidden = !note; } }); }

  async function loadSignins() {
    const a = await call("GET", "api/mcp/auth");
    if (a.ok) {
      signed = Object.fromEntries((a.data.servers || []).map(s => [s.id, !!s.signed_in]));
      ownClient = Object.fromEntries((a.data.servers || []).map(s => [s.id, !!s.own_client]));
      redirectUri = a.data.redirect_uri || "";
      oauthEntries = a.data.oauth_entries || [];
    }
    return signed;
  }
  /* the OAuth client the person created at the service, for a server that does not register one by itself */
  function clientForm(e) {
    const id = h("input"), secret = h("input");
    id.type = "text"; id.id = "cp-client-id"; id.autocomplete = "off"; id.spellcheck = false;
    secret.type = "password"; secret.id = "cp-client-secret"; secret.autocomplete = "new-password";
    const send = async (cid, sec, done, entry) => {
      const r = await call("POST", "api/mcp/auth/client", { id: e.id, client_id: cid, client_secret: sec, ...(entry ? { vault_entry: entry } : {}) });
      if (!r.ok) { say(why(r), true); return; }
      clientOpen = ""; await loadSignins(); say(T(done, e.name)); draw();
    };
    /* an OAuth client already in the vault, or the id and the secret typed here */
    const from = h("select"); from.id = "cp-client-from";
    from.append(Object.assign(h("option", "", T("cp.client.typed")), { value: "" }), ...oauthEntries.map(o => Object.assign(h("option", "", `${o.label} (${o.id})`), { value: o.id })));
    const idLabel = h("label", "cp-field", h("span", "", T("cp.client.id")), id), secretLabel = h("label", "cp-field", h("span", "", T("cp.client.secret")), secret);
    from.onchange = () => { idLabel.hidden = secretLabel.hidden = !!from.value; };
    const form = h("form", "cp-client", h("p", "setnote", T("cp.client.help")), redirectUri ? h("p", "setnote", T("cp.client.redirect", redirectUri)) : null,
      oauthEntries.length ? h("label", "cp-field", h("span", "", T("cp.client.from")), from) : null, idLabel, secretLabel);
    const save = h("button", "btn primary", T("cp.client.save")); save.type = "submit";
    form.append(h("div", "cp-actions", save, ownClient[e.id] ? btn(T("cp.client.remove"), "ghost", () => send("", "", "cp.client.removed")) : null,
      btn(T("cp.close"), "ghost", () => { clientOpen = ""; draw(); })));
    form.onsubmit = ev => {
      ev.preventDefault();
      if (from.value) send("", "", "cp.client.saved", from.value);
      else if (id.value.trim()) send(id.value.trim(), secret.value.trim(), "cp.client.saved");
      else id.focus();
    };
    return form;
  }
  /* the person signs in in their browser: look again every few seconds until the server says it worked */
  function watchSignin(id, name) {
    clearInterval(waiting);
    let left = 100;
    waiting = setInterval(async () => {
      await loadSignins();
      if (signed[id]) { clearInterval(waiting); say(T("cp.signin.done", name)); draw(); } else if (--left <= 0) { clearInterval(waiting); say(T("cp.signin.late"), true); }
    }, 3000);
  }
  async function signIn(e) {
    const r = await call("POST", "api/mcp/auth/start", { id: e.id });
    if (!r.ok) { say(why(r), true); return; }
    if (!r.data.authorization_url) { say(T(r.data.signed_in ? "cp.signin.already" : "cp.signin.none", e.name)); await loadSignins(); draw(); return; }
    const w = window.open(r.data.authorization_url, "_blank");            // noopener would make it return null
    if (w) w.opener = null;
    say(T(w ? "cp.signin.opened" : "cp.signin.blocked", e.name));
    watchSignin(e.id, e.name);
  }
  async function load() {
    await loadSignins();
    const r = await call("GET", "api/capabilities");
    const o = await call("GET", "api/capabilities/online");
    if (o.ok) online = o.data;
    const q = await call("GET", "api/capabilities/requests");
    if (q.ok) requests = q.data.requests || [];
    if (r.ok) { state = r.data; draw(); } else if (!state) Object.values(hosts).forEach(x => { if (x) x.replaceChildren(h("p", "setnote warnnote", why(r))); });
    try {
      const m = await fetch("v1/models", { cache: "no-store", headers: authHeaders() });
      if (m.ok) { const j = await m.json(); visionOn = (j.data || []).some(x => ((x.architecture || {}).input_modalities || []).includes("image")); draw(); }
    } catch (e) { /* the server may be off */ }
  }
  async function act(path, payload) {
    const r = await call("POST", path, payload);
    if (r.ok) { state = r.data; return true; }
    say(why(r), true);
    return false;
  }

  function visualBox() {
    const sel = h("select", "", state.visual_options.map(o => Object.assign(h("option", "", o.id === "builtin" ? T("cp.v.builtin") : o.id === "none" ? T("cp.v.none") : `${o.label} (${o.origin})`),
      { value: o.id })));
    sel.value = state.settings.visual; sel.id = "cp-visual";
    sel.onchange = async () => { if (await act("api/capabilities/settings", { visual: sel.value })) say(T("cp.saved")); draw(); };
    const vision = visionOn === null ? "" : visionOn ? T("cp.v.on") : T("cp.v.off");
    return h("div", "cp-visual", h("label", "", h("b", "", T("cp.visual")), sel), h("p", "setnote", T("cp.visual.help")), vision ? h("p", "setnote", vision) : null);
  }

  function foldersBox() {
    const area = h("textarea"); area.id = "cp-dirs"; area.rows = 3; area.spellcheck = false; area.value = (state.settings.skill_dirs || []).join("\n");
    area.placeholder = T("cp.dirs.ph"); area.setAttribute("aria-label", T("cp.dirs"));
    const save = btn(T("cp.dirs.save"), "", async () => {
      const dirs = area.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
      if (await act("api/capabilities/settings", { skill_dirs: dirs })) say(T("cp.saved")); draw();
    });
    return h("div", "cp-visual", h("label", "", h("b", "", T("cp.dirs")), area), h("p", "setnote", T("cp.dirs.help")), save);
  }

  /* MCP Apps (docs/mcp-apps.md): which apps stay running, where an app opens, what happens when an app calls a tool of its server */
  function appsBox() {
    const s = state.settings.apps || {}, known = state.apps_known || [], running = window.mcpApps ? window.mcpApps.running() : [];
    const save = async changes => { if (await act("api/capabilities/settings", { apps: changes })) { say(T("ma.set.saved")); if (window.mcpApps) window.mcpApps.reloadConfig(); } draw(); };
    const choose = (label, name, options, current) => {
      const sel = h("select", "", options.map(([v, t]) => Object.assign(h("option", "", t), { value: v }))); sel.value = current; sel.id = "ma-" + name; sel.setAttribute("aria-label", label);
      sel.onchange = () => save({ [name]: sel.value });
      return h("label", "cp-num", h("span", "", label), sel);
    };
    const rows = known.map(a => {
      const on = (s.on || []).includes(a.key), cb = h("input"); cb.type = "checkbox"; cb.checked = on; cb.setAttribute("aria-label", T("ma.set.on") + ": " + a.name);
      cb.onchange = () => save({ on: cb.checked ? [...(s.on || []), a.key] : (s.on || []).filter(k => k !== a.key) });
      return h("li", "cp-app", h("label", "", cb, " ", h("b", "", a.name), " ", h("span", "setnote", `${a.server} · ${T("ma.set.on")}`)), running.includes(a.key) ? h("span", "setnote", " · " + T("ma.set.running")) : null);
    });
    return h("div", "cp-visual cp-apps", h("b", "", T("ma.set.title")), h("p", "setnote", T("ma.set.hint")),
      choose(T("ma.set.display"), "display", [["panel", T("ma.set.display.panel")], ["dialog", T("ma.set.display.dialog")]], s.display || "panel"),
      h("p", "setnote", T("ma.set.calls") + ": " + T("ma.set.calls." + (s.tool_calls || "run"))), btn(T("pm.change"), "", () => openPage("settings", "permissions")),
      h("b", "", T("ma.set.known")), rows.length ? h("ul", "cp-applist", rows) : h("p", "setnote", T("ma.set.none")));
  }

  async function saveOnline(changes) {
    const r = await call("POST", "api/capabilities/online", changes);
    if (r.ok) { online = r.data; say(T("cp.saved")); } else say(why(r), true);
    draw();
  }
  function numberField(label, value, fn, tip) {
    const input = h("input"); input.type = "number"; input.min = "0"; input.max = "100"; input.step = "1"; input.value = String(Math.round(value));
    input.setAttribute("aria-label", label);
    if (tip) input.title = tip;
    input.onchange = () => { const v = Number(input.value); if (input.value === "" || !(v >= 0 && v <= 100)) { draw(); return; } fn(v); };
    return h("label", "cp-num", h("span", "", label), input);
  }
  const when = iso => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleDateString(LANG); };
  function removeButton(it) {
    const first = armed !== it.id;
    return btn(first ? T("cp.on.remove") : T("cp.on.remove2", it.name), first ? "ghost" : "primary", async () => {
      if (first) {                                                        // the first press only arms it; a second one within a few seconds deletes
        armed = it.id; clearTimeout(armTimer); armTimer = setTimeout(() => { armed = 0; draw(); }, 6000); draw(); return;
      }
      armed = 0; clearTimeout(armTimer);
      const r = await call("POST", "api/capabilities/remove", { id: it.id });
      if (r.ok) { online = r.data; await load(); say(T("cp.on.removed", it.name)); } else { say(why(r), true); draw(); }
    });
  }
  function onlineBox() {
    const s = online.settings, sec = h("section", "cp-online");
    const sources = h("fieldset", "cp-fs", h("legend", "", T("cp.on.sources")));
    online.sources.forEach(k => {
      const box = h("input"); box.type = "checkbox"; box.checked = !!s.sources[k];
      box.onchange = () => saveOnline({ sources: { [k]: box.checked } });
      sources.append(h("label", "cp-check", box, h("span", "", T("cp.src." + k))));
    });
    const weights = h("div", "cp-weights");
    online.weights.forEach(k => weights.append(numberField(T("cp.w." + k), s.weights[k], v => saveOnline({ weights: { [k]: v } }), T("cp.w.tip"))));
    const market = h("textarea"); market.rows = 3; market.value = s.marketplaces.join("\n"); market.setAttribute("aria-label", T("cp.on.market"));
    market.onchange = () => saveOnline({ marketplaces: market.value.split(/\s*\n\s*/).map(x => x.trim()).filter(Boolean) });
    const auto = h("input"); auto.type = "checkbox"; auto.checked = !!s.auto_install;
    auto.onchange = async () => {
      if (auto.checked && !(await riskConfirm([T("cp.on.risk")]))) { auto.checked = false; return; }
      saveOnline({ auto_install: auto.checked });
    };
    const list = h("ul", "cp-list");
    online.installed.forEach(it => {
      const li = h("li", "cp-entry", h("div", "cp-head", h("b", "", it.name), h("span", "cp-badge", T("cp.kind." + it.kind)), h("span", "cp-badge", it.source),
        it.version ? h("span", "cp-badge", T("cp.on.version", it.version)) : null, when(it.installed_at) ? h("span", "cp-badge", when(it.installed_at)) : null));
      if (it.keys.length) li.append(h("p", "setnote", T("cp.on.keys", it.keys.map(k => k.entry).join(", "))));
      li.append(h("div", "cp-actions", removeButton(it)));
      list.append(li);
    });
    sec.append(h("h3", "", T("cp.on.title")), h("p", "setnote", T("cp.on.help")), h("p", "setnote cp-scorenote", T("cp.on.score")), sources,
      !online.tools.npm ? h("p", "setnote warnnote", T("cp.on.nonpm")) : "", !online.tools.uv && !online.tools.pip ? h("p", "setnote warnnote", T("cp.on.nopy")) : "",
      numberField(T("cp.on.min"), s.min_score, v => saveOnline({ min_score: v }), T("cp.on.min.tip")),
      h("fieldset", "cp-fs", h("legend", "", T("cp.on.weights")), h("p", "setnote", T("cp.on.weights.help")), weights),
      h("label", "cp-field", h("span", "", T("cp.on.market")), market),
      h("label", "cp-check", auto, h("span", "", T("cp.on.auto"))), s.auto_install ? riskLabel(T("cp.on.risk")) : "",
      h("h4", "", T("cp.on.installed")), online.installed.length ? list : h("p", "dim", T("cp.on.none")));
    return sec;
  }

  async function decide(r, path, payload, doneText) {
    const res = await call("POST", path, payload);
    if (res.ok) { if (res.data.entries) state = res.data; requests = res.data.requests || requests; say(doneText); } else say(why(res), true);
    await load();
  }
  function requestsBox() {
    const sec = h("section", "cp-online cp-requests");
    sec.append(h("h3", "", T("cp.rq.title")), h("p", "setnote", T("cp.rq.help")));
    if (!requests.length) { sec.append(h("p", "dim", T("cp.rq.none"))); return sec; }
    requests.forEach(r => {
      const li = h("div", "cp-entry", h("div", "cp-head", h("b", "", T("cp.rq.need", r.need)), h("span", "cp-badge", T("cp.rq.status." + r.status))));
      if (r.detail) li.append(h("p", "setnote", r.detail));
      r.candidates.forEach((c, i) => {
        const card = c.card;
        const block = h("div", "cp-cand", h("div", "cp-head", h("b", "", card.name), h("span", "cp-badge", T("cp.kind." + card.kind)), h("span", "cp-badge", card.source),
          card.version ? h("span", "cp-badge", T("cp.on.version", card.version)) : null, h("span", "cp-badge", T("cp.rq.score", card.score))),
          h("p", "dim cp-desc", c.summary || card.description), h("p", "setnote", T("cp.rq.command", card.command)),
          card.keys.length ? h("p", "setnote", T("cp.rq.keys", card.keys.join(", "))) : null,
          c.pros || c.cons ? h("p", "setnote", h("b", "", T("cp.rq.pros") + ": "), c.pros || "-", h("br"), h("b", "", T("cp.rq.cons") + ": "), c.cons || "-") : h("p", "setnote", T("cp.rq.nocompare")));
        if (r.status === "pending") block.append(h("div", "cp-actions", btn(T("cp.rq.install"), "primary", () => decide(r, "api/capabilities/requests/approve", { id: r.id, number: i + 1 }, T("cp.rq.done", card.name)), T("cp.rq.install.tip"))));
        li.append(block);
      });
      if (r.status === "pending") li.append(h("div", "cp-actions", btn(T("cp.rq.reject"), "ghost", () => decide(r, "api/capabilities/requests/reject", { id: r.id }, T("cp.rq.rejected")), T("cp.rq.reject.tip"))));
      sec.append(li);
    });
    return sec;
  }

  function entryRow(e) {
    const row = h("li", "cp-entry");
    row.append(h("div", "cp-head", h("b", "", e.name), h("span", "cp-badge", T("cp.kind." + e.kind)), h("span", "cp-badge", e.origin),
      h("span", "cp-badge cp-" + e.state, T("cp.state." + e.state))), h("p", "dim cp-desc", e.description));
    if (e.kind !== "builtin") {
      const acts = h("div", "cp-actions");
      acts.append(btn(T("cp.review"), "ghost", async () => { const r = await call("GET", "api/capabilities/review?id=" + encodeURIComponent(e.id)); if (r.ok) { review = r.data; draw(); } else say(why(r), true); }));
      if (e.remote && e.state === "approved") {
        acts.append(h("span", "cp-badge", T(signed[e.id] ? "cp.signed" : "cp.notsigned")));
        if (ownClient[e.id]) acts.append(h("span", "cp-badge", T("cp.client.own")));
        acts.append(btn(T("cp.client"), "ghost", () => { clientOpen = clientOpen === e.id ? "" : e.id; draw(); }, T("cp.client.tip")));
        acts.append(btn(T(signed[e.id] ? "cp.signin.again" : "cp.signin"), "", () => signIn(e), T("cp.signin.tip")));
        if (signed[e.id]) acts.append(btn(T("cp.signout"), "ghost", async () => {
          const o = await call("POST", "api/mcp/auth/signout", { id: e.id });
          if (o.ok) { await loadSignins(); say(T("cp.signout.done", e.name)); draw(); } else say(why(o), true);
        }, T("cp.signout.tip")));
      }
      const off = state.settings.off.includes(e.id);
      acts.append(btn(off ? T("cp.turnon") : T("cp.turnoff"), "ghost", async () => {
        const next = off ? state.settings.off.filter(x => x !== e.id) : [...state.settings.off, e.id];
        if (await act("api/capabilities/settings", { off: next })) say(T("cp.saved")); draw();
      }, T(off ? "cp.turnon.tip" : "cp.turnoff.tip")));
      const mv = h("select", "", state.nodes.map(n => Object.assign(h("option", "", n), { value: n })));
      mv.value = e.node; mv.setAttribute("aria-label", T("cp.move", e.name)); mv.title = T("cp.move.tip");
      mv.onchange = async () => { if (await act("api/capabilities/move", { id: e.id, node: mv.value })) say(T("cp.saved")); draw(); };
      acts.append(mv);
      row.append(acts);
      if (e.remote && e.state === "approved" && clientOpen === e.id) row.append(clientForm(e));
    }
    if (review && review.entry.id === e.id) {
      row.append(h("div", "cp-review", h("p", "setnote", T("cp.review.help")), h("pre", "cp-text", review.text), h("div", "cp-actions",
        btn(T("cp.close"), "ghost", () => { review = null; draw(); }))));
    }
    return row;
  }

  const ownKind = e => Object.entries(TREE_KINDS).some(([, kinds]) => kinds.includes(e.kind));
  function tree(where) {                                                       // where: a sub-tab of Connectors, or "sources" for the other kinds
    const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
    const kinds = TREE_KINDS[where];
    const match = e => (kinds ? kinds.includes(e.kind) : !ownKind(e)) && (!words.length || words.every(w => `${e.name} ${e.description} ${e.id} ${e.node}`.toLowerCase().includes(w)));
    const sec = h("div", "cp-tree");
    Object.entries(state.roots).forEach(([root, info]) => {
      const mine = state.entries.filter(e => e.node.split("/")[0] === root && match(e));
      if (!mine.length) return;
      const det = h("details", "cp-root"); det.open = opened.has(root) || !!words.length;
      det.ontoggle = () => { if (det.open) opened.add(root); else opened.delete(root); };
      det.append(h("summary", "", `${pick(info)} (${mine.length})`), h("ul", "cp-list", mine.map(entryRow)));
      sec.append(det);
    });
    if (!sec.children.length) sec.append(h("p", "dim", T("cp.none")));
    return sec;
  }

  function noteLine() { const n = h("p", "setnote cp-note", note); n.setAttribute("role", "status"); n.hidden = !note; n.dataset.bad = noteBad ? "1" : ""; return n; }
  function treeBlock(where) {
    const search = h("input"); search.type = "search"; search.value = filter; search.placeholder = T("cp.search"); search.setAttribute("aria-label", T("cp.search"));
    search.oninput = () => {
      filter = search.value; const pos = search.selectionStart, host = search.closest(".stcaps-body"); draw();
      const s = host && host.querySelector("input[type=search]"); if (s) { s.focus(); s.setSelectionRange(pos, pos); }
    };
    return [h("div", "cp-bar", search, btn(T("cp.rescan"), "", async () => { const r = await call("POST", "api/capabilities/rescan", {}); if (r.ok) { state = r.data; say(T("cp.rescanned", state.entries.length)); } else say(why(r), true); draw(); }, T("cp.rescan.tip"))),
      h("p", "setnote", T("cp.top", state.tree_top)), h("p", "setnote", T("cp.actions.help")), tree(where)];
  }
  function draw() {
    if (!state) return;
    if (hosts.visual) hosts.visual.replaceChildren(noteLine(), visualBox());
    if (hosts.apps) hosts.apps.replaceChildren(noteLine(), appsBox());
    hosts.tree.replaceChildren(h("p", "setnote", T("cp.help")), noteLine(), ...treeBlock(TREE_KINDS[cxSub] ? cxSub : "skill"));
    if (hosts.sources) hosts.sources.replaceChildren(noteLine(), foldersBox(), requestsBox(), online ? onlineBox() : "", h("h3", "", T("cp.found.other")), ...treeBlock("sources"));
  }

  document.addEventListener("tadamoo:capabilities-changed", load);                  // something was imported, re-imported or deleted (imported.js)
  document.addEventListener("tadamoo:view", e => { if (e.detail === "connectors" || e.detail === "loader") load(); });
  document.addEventListener("tadamoo:cx-sub", e => { cxSub = e.detail; draw(); });
  if (["connectors", "loader"].includes(document.body.dataset.view)) load();
})();

"use strict";
/* Settings > Permissions: what the agent may do without asking, one card per channel - the Chat, the voice, Telegram (api/permission-level), the
   command line (api/terminal), the phones (api/remote/limits) - and what happens when an MCP app calls a tool of its server (api/capabilities/settings).
   The other pages show these values read only, with a button to here. Everything the server says is put in the page as text. */
(() => {
  const root = document.getElementById("pm-root");
  if (!root) return;
  const LEVELS = ["plan", "read_only", "default", "auto"];
  let L = null, term = null, phones = null, caps = null, failed = "";
  const notes = {};

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const box = (cls, ...kids) => { const e = el("div", cls); e.append(...kids); return e; };
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };
  const why = r => r.status === 0 ? T("pm.e.offline") : ((r.data && r.data.error && r.data.error.message) || `HTTP ${r.status}`);
  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const note = key => { const n = el("p", "setnote pm-note", (notes[key] || {}).text || ""); n.setAttribute("role", "status"); n.dataset.bad = (notes[key] || {}).bad ? "1" : ""; n.hidden = !n.textContent; return n; };
  const told = (key, r, okText) => { notes[key] = r.ok ? { text: okText, bad: false } : { text: T("lvl.e.save", why(r)), bad: true }; };
  const changed = () => document.dispatchEvent(new CustomEvent("tadamoo:permission-level"));

  function card(id, title, help, ...kids) {
    const s = el("section", "pm-card"), h = el("h3", "pm-h", title);
    s.id = "pm-card-" + id; h.id = "pm-h-" + id; s.setAttribute("aria-labelledby", h.id);
    s.append(h, ...(help ? [el("p", "setnote", help)] : []), ...kids, note(id));
    return s;
  }

  /* the Chat, the voice and Telegram: one of the four levels, kept by the server per channel */
  function levelCard(channel) {
    const set = el("fieldset", "vt-seg pm-seg"), level = L.levels[channel];
    set.append(el("legend", "sr", T("pm.ch." + channel)));
    for (const m of LEVELS) {
      const lab = el("label", "vt-opt"), input = el("input"), txt = el("span", "vt-opt-t");
      input.type = "radio"; input.name = "pm-" + channel; input.value = m; input.id = `pm-${channel}-${m}`; input.checked = level === m;
      input.onchange = async () => {
        const r = await api("POST", "api/permission-level", { channel, level: m });
        if (r.ok) L = (await api("GET", "api/permission-level")).data || L;
        told(channel, r, T("pm.saved"));
        draw(input.id);
        if (r.ok) changed();
      };
      txt.append(el("b", "", T("ag.mode." + m)), el("span", "vt-opt-d", T("ag.mode." + m + ".d")));
      lab.append(input, txt);
      set.append(lab);
    }
    const kids = [set];
    if (level === "auto") kids.push(el("p", "setnote warnnote", T("ag.auto.risk")));
    return card(channel, T("pm.ch." + channel), T("pm.ch." + channel + ".help"), ...kids);
  }

  /* the command line: the level a line of the PowerShell module may ask for, or the Chat's */
  function terminalCard() {
    if (!term) return card("terminal", T("pm.ch.terminal"), "", el("p", "setnote", notes.terminalLoad || T("pm.loading")));
    const sel = el("select");
    sel.id = "pm-terminal";
    ["", ...term.modes].forEach(k => { const o = el("option", "", T("tm.mode." + (k || "inherit"))); o.value = k; sel.append(o); });
    sel.value = term.mode;
    sel.onchange = async () => {
      const r = await api("POST", "api/terminal", { mode: sel.value });
      if (r.ok) term = r.data;
      told("terminal", r, T("pm.saved"));
      draw(sel.id);
      if (r.ok) changed();
    };
    const lab = el("label", "", T("tm.mode")); lab.htmlFor = sel.id;
    return card("terminal", T("pm.ch.terminal"), T("tm.mode.help"), box("pm-field", lab, sel));
  }

  /* the phones: whether a phone chooses its own level, and otherwise the highest one and the rules that let a kind of command run */
  function phonesCard() {
    if (!phones) return card("phones", T("pm.ch.phones"), "", el("p", "setnote", notes.phonesLoad || T("pm.loading")));
    const P = phones;
    const chooses = el("input"), choosesLab = el("label", "pm-check", T("mb.lim.chooses"));
    chooses.type = "checkbox"; chooses.id = "mb-chooses"; chooses.checked = !!P.phone_chooses; choosesLab.prepend(chooses);
    const mode = el("select"), modeLab = el("label", "", T("mb.lim.mode")), rules = el("textarea"), rulesLab = el("label", "", T("mb.lim.rules"));
    mode.id = "mb-maxmode"; modeLab.htmlFor = mode.id; rules.id = "mb-rules"; rulesLab.htmlFor = rules.id;
    P.modes.forEach(m => { const o = el("option", "", T("mb.mode." + m)); o.value = m; mode.append(o); });
    mode.value = P.max_mode; rules.value = P.rules.join("\n"); rules.rows = 3; rules.spellcheck = false; rules.placeholder = "shell_command:pytest *";
    const help = el("p", "setnote", T("mb.lim.mode.help." + P.max_mode));
    mode.onchange = () => { help.textContent = T("mb.lim.mode.help." + mode.value); };
    const fixed = el("div", "pm-fixed");                       // what applies only while phones may not choose
    const lock = () => { fixed.hidden = chooses.checked; };
    chooses.onchange = lock; lock();
    const save = btn(T("mb.lim.save"), "primary", async () => {
      const r = await api("POST", "api/remote/limits", { phone_chooses: chooses.checked, max_mode: mode.value, rules: rules.value.split("\n").map(x => x.trim()).filter(Boolean) });
      if (r.ok) phones = r.data.limits || phones;
      told("phones", r, T("mb.lim.saved"));
      draw("mb-save");
    }, "mb-save");
    save.title = T("mb.lim.save.tip");
    fixed.append(modeLab, mode, help, rulesLab, rules, el("p", "setnote", T("mb.lim.rules.help")));
    return card("phones", T("pm.ch.phones"), T("mb.lim.help"), choosesLab, el("p", "setnote", T("mb.lim.chooses.help")), fixed, save);
  }

  /* MCP apps: what happens when an app calls a tool of its own server */
  function appsCard() {
    if (!caps) return card("apps", T("pm.ch.apps"), "", el("p", "setnote", notes.appsLoad || T("pm.loading")));
    const sel = el("select");
    sel.id = "ma-tool_calls";
    [["run", T("ma.set.calls.run")], ["ask", T("ma.set.calls.ask")], ["refuse", T("ma.set.calls.refuse")]].forEach(([v, t]) => { const o = el("option", "", t); o.value = v; sel.append(o); });
    sel.value = caps.tool_calls || "run";
    sel.onchange = async () => {
      const r = await api("POST", "api/capabilities/settings", { apps: { tool_calls: sel.value } });
      if (r.ok) { caps = (r.data.settings && r.data.settings.apps) || caps; if (window.mcpApps) window.mcpApps.reloadConfig(); }
      told("apps", r, T("ma.set.saved"));
      draw(sel.id);
    };
    const lab = el("label", "", T("ma.set.calls")); lab.htmlFor = sel.id;
    return card("apps", T("pm.ch.apps"), T("pm.ch.apps.help"), box("pm-field", lab, sel));
  }

  function draw(focusId) {
    if (!L) { root.replaceChildren(el("p", "setnote", failed || T("pm.loading"))); return; }
    root.replaceChildren(el("p", "setnote", T("pm.intro")), el("p", "setnote", T("lvl.risk")),
      box("pm-grid", levelCard("chat"), levelCard("voice"), levelCard("telegram"), terminalCard(), phonesCard(), appsCard()));
    const f = focusId && document.getElementById(focusId);
    if (f) f.focus({ preventScroll: true });
  }

  async function load() {
    const [l, t, p, c] = await Promise.all([api("GET", "api/permission-level"), api("GET", "api/terminal"), api("GET", "api/remote"), api("GET", "api/capabilities")]);
    if (l.ok) { L = l.data; failed = ""; } else failed = T("lvl.e.load", why(l));
    if (t.ok) term = t.data; else notes.terminalLoad = why(t);
    if (p.ok) phones = p.data.limits; else notes.phonesLoad = why(p);
    if (c.ok) caps = (c.data.settings && c.data.settings.apps) || {}; else notes.appsLoad = why(c);
    draw();
  }

  document.addEventListener("tadamoo:sub", e => { if (e.detail === "permissions") load(); });
  document.addEventListener("tadamoo:lang", () => { if (L) draw(); });
})();

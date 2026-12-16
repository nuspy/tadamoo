"use strict";
/* Settings > Voice > Phone calls: how a call is answered. What differs from the Voice for a call: the brain, its effort and its read-only tools, the voice engine and
   the voice (chosen from what the voice service has installed, or the cloud), the cloud providers that speak and listen, full or half duplex, the wait for the goodbye,
   speaking over the call and the language. Each part starts as the Voice's own ("same"); the choices are voice.json `calls` and `cloud_speech` (GET and POST
   api/voice/calls, this PC only). The engines and their voices are read from the voice service (the same lists as the personalities'). A change reaches the next
   call, never one in progress. What the server says enters the page as text. */
(function () {
  const host = document.getElementById("vph-calls-root");
  if (!host) return;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const EFFORTS = ["none", "minimal", "low", "medium", "high", "xhigh", "max"];
  const SECONDS = [["duck_min_voice_s", 0.05, 2], ["interrupt_min_voice_s", 0.1, 3], ["duck_release_s", 0.5, 10]];
  const TOOLS = ["calendar"];
  let cfg = null, note = { text: "", bad: false };
  let personas = [];        // [{slug, name}] of Settings > Personalities; empty while the server does not answer
  let catalog = null;       // {entries, cloned, model}: the voice service's engines with their voices, and the engine the Voice speaks with; null while it does not answer

  const msgOf = r => {
    const e = r.data && r.data.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || (r.status === 0 ? T("vc.e.offline") : `HTTP ${r.status}`);
  };
  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  async function save(change) {
    const r = await api("POST", "api/voice/calls", change);
    if (r.ok) { cfg = r.data; note = { text: T("vc.saved"), bad: false }; } else note = { text: msgOf(r), bad: true };
    paint();
  }
  function field(id, label, control, help) {
    const row = el("div", "vo-field"), lab = el("label", "", label);
    lab.htmlFor = id; control.id = id;
    row.append(lab, control);
    if (help) row.append(el("p", "vo-help", help));
    return row;
  }
  function select(id, label, options, value, onchange, help) {
    const sel = el("select");
    options.forEach(([v, text]) => { const o = el("option", "", text); o.value = v; sel.append(o); });
    sel.value = value;
    sel.onchange = () => onchange(sel.value);
    return field(id, label, sel, help);
  }
  const svc = (method, path) => api("POST", "api/voice/service/call", { method, path });
  async function loadCatalog() {
    const [list, cloned, models] = await Promise.all([svc("GET", "/engines/voices"), svc("GET", "/voices/cloned"), api("GET", "api/voice/models")]);
    if (!list.ok) { catalog = null; return; }
    const tts = models.ok ? (models.data.services || []).find(x => x.id === "tts") : null;
    catalog = { entries: list.data.models || [], model: tts ? tts.selected : "",
      cloned: ((cloned.ok && cloned.data.voices) || []).map(x => (typeof x === "string" ? x : (x && x.name) || "")).filter(Boolean) };
  }
  function check(id, label, checked, onchange) {
    const row = el("label", "vo-check"), input = el("input");
    input.type = "checkbox"; input.id = id; input.checked = checked; input.onchange = () => onchange(input.checked);
    row.append(input, el("span", "", label));
    return row;
  }
  function number(id, label, value, min, max, step, onchange, help) {
    const input = el("input");
    input.type = "number"; input.min = String(min); input.max = String(max); input.step = String(step); input.inputMode = "decimal"; input.value = String(value);
    input.onchange = () => onchange(Number(input.value));
    return field(id, label, input, help);
  }
  function text(id, label, value, max, onchange, placeholder, help) {
    const input = el("input");
    input.type = "text"; input.maxLength = max; input.value = value; input.autocomplete = "off"; input.spellcheck = false; input.placeholder = placeholder || "";
    input.onchange = () => onchange(input.value.trim());
    return field(id, label, input, help);
  }
  const same = [["", T("vc.same")]];

  function brainBlock() {
    const b = cfg.brain, on = new Set(b.tools || []);
    const tools = TOOLS.map(t => check("vc-tool-" + t, T("vc.tools." + t), on.has(t), v => save({ brain: { tools: TOOLS.filter(x => (x === t ? v : on.has(x))) } })));
    return [select("vc-brain", T("vc.brain"), [...same, ["direct", T("vc.brain.direct")], ["harness", T("vc.brain.harness")]], b.mode, v => save({ brain: { mode: v } }), T("vc.brain.help")),
      select("vc-effort", T("vc.effort"), [...same, ...EFFORTS.map(e => [e, e])], b.effort, v => save({ brain: { effort: v } })),
      el("h4", "vo-h", T("vc.tools")), el("p", "vo-help", T("vc.tools.help")), ...tools];
  }
  function personaBlock() {
    const options = [["@chat", T("vc.persona.chat")], ["@default", T("vc.persona.default")], ...personas.map(p => [p.slug, p.name || p.slug])];
    if (cfg.persona && !options.some(o => o[0] === cfg.persona)) options.push([cfg.persona, T("vc.persona.missing", cfg.persona)]);
    const out = [select("vc-persona", T("vc.persona"), options, cfg.persona || "@chat", v => save({ persona: v }), T("vc.persona.help"))];
    if (cfg.persona === "@default") {                                                 // the default personality of calls: what it is called, and its engine and voice
      const d = cfg.default_persona || { name: "", engine: "", voice: "" };
      const as = { engine: d.engine, name: d.voice };
      const put = ch => save({ default_persona: "engine" in ch ? { engine: ch.engine, voice: "" } : { voice: ch.name } });
      out.push(text("vc-default-name", T("vc.default.name"), d.name, 60, x => save({ default_persona: { name: x } }), "", T("vc.default.name.help")),
        engineField(as, "vc-default-engine", put), voiceField(as, "vc-default-voice", put));
    }
    return out;
  }
  function firstBlock() {
    return [select("vc-first", T("vc.first"), [["agent", T("vc.first.agent")], ["callee", T("vc.first.callee")]], cfg.speak_first || "agent", v => save({ speak_first: v }), T("vc.first.help"))];
  }
  function engineField(v, id = "vc-voice-engine", put = ch => save({ voice: ch })) {
    const options = [...same, ["cloud", T("vc.voice.engine.cloud")], ...(catalog ? catalog.entries.filter(e => e.is_downloaded).map(e => [e.engine, e.name]) : [])];
    if (v.engine && !options.some(o => o[0] === v.engine)) options.push([v.engine, v.engine]);        // a stored engine the service does not list stays visible
    // another engine has other voices: the voice goes back to the engine's own when the engine changes
    return select(id, T("vc.voice.engine"), options, v.engine, x => put({ engine: x, name: "" }), T(catalog ? "vc.voice.engine.help" : "vc.voice.engine.down"));
  }
  function voiceField(v, id = "vc-voice-name", put = ch => save({ voice: ch })) {
    const entry = !catalog || v.engine === "cloud" ? null
      : v.engine ? catalog.entries.find(e => e.engine === v.engine) : catalog.entries.find(e => e.model === catalog.model);
    if (!entry) return text(id, T("vc.voice.name"), v.name, 80, x => put({ name: x }), "", T(v.engine === "cloud" ? "vc.voice.name.cloud" : "vc.voice.name.free"));
    const names = [...new Set([...(entry.voices || []).map(x => x.voice), ...(entry.is_cloning ? catalog.cloned : [])])];
    const options = [...same, ...names.map(n => [n, n])];
    if (v.name && !names.includes(v.name)) options.push([v.name, v.name]);                              // a stored voice the engine does not list stays visible
    return select(id, T("vc.voice.name"), options, v.name, x => put({ name: x }), names.length ? "" : T("vc.voice.name.none", entry.name));
  }
  function voiceBlock() {
    const v = cfg.voice, listen = cfg.listen, tts = cfg.providers.filter(p => p.role === "tts"), stt = cfg.providers.filter(p => p.role === "stt");
    const provider = (id, label, list, value, role) => select(id, label, [["", T("vc.cloud.none")], ...list.map(p => [p.id, p.name + (p.ready ? "" : " (" + T("vc.cloud.nokey") + ")")])], value, x => save({ cloud: { [role]: x } }));
    return [engineField(v), voiceField(v),
      select("vc-listen", T("vc.listen"), [...same, ["local", T("vc.listen.local")], ["cloud", T("vc.listen.cloud")]], listen, x => save({ listen: x })),
      provider("vc-cloud-tts", T("vc.cloud.tts"), tts, cfg.cloud.tts, "tts"), provider("vc-cloud-stt", T("vc.cloud.stt"), stt, cfg.cloud.stt, "stt"), el("p", "vo-help", T("vc.cloud.help"))];
  }
  function overBlock() {
    const i = cfg.interruptions, own = !i.same;
    const out = [el("h4", "vo-h", T("vc.over.title")), check("vc-over-same", T("vc.over.same"), i.same, on => save({ interruptions: on ? null : {} }))];
    if (!own) return out;
    out.push(check("vc-over-enabled", T("vi.enabled"), i.enabled, v => save({ interruptions: { enabled: v } })),
      number("vc-over-timeout", T("vi.timeout"), i.judge_timeout_ms, 200, 5000, 50, v => save({ interruptions: { judge_timeout_ms: v } })),
      number("vc-over-duck", T("vi.duck"), Math.round(i.duck_level * 100), 0, 90, 5, v => save({ interruptions: { duck_level: v / 100 } })),
      check("vc-over-offer", T("vi.offer"), i.resume_offer, v => save({ interruptions: { resume_offer: v } })));
    SECONDS.forEach(([key, lo, hi]) => out.push(number("vc-over-" + key, T("vi." + key), i[key], lo, hi, 0.05, v => save({ interruptions: { [key]: v } }))));
    out.push(check("vc-over-smart", T("vi.smart_turn"), i.smart_turn, v => save({ interruptions: { smart_turn: v } })));
    return out;
  }
  function languageBlock() {
    const l = cfg.language, own = !l.same;
    const out = [el("h4", "vo-h", T("vc.lang.title")), check("vc-lang-same", T("vc.lang.same"), l.same, on => save({ language: on ? null : {} }))];
    if (!own) return out;
    out.push(check("vc-lang-follow", T("vc.lang.follow"), l.follow, v => save({ language: { follow: v } })), el("p", "vo-help", T("vc.lang.voices")));
    l.enabled.forEach(code => out.push(text("vc-lang-voice-" + code, code, l.voices[code] || "", 80, v => save({ language: { voices: { ...l.voices, [code]: v } } }))));
    return out;
  }

  function paint() {
    host.replaceChildren();
    const box = el("div", "vo-card vo-calls"), h = el("h3", "vo-h", T("vc.title"));
    h.id = "vc-h"; box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "vo-help", T("vc.intro")));
    if (!cfg) { box.append(note.text ? el("p", "vo-note", note.text) : el("p", "vo-help", "…")); host.append(box); return; }
    box.append(...brainBlock(), ...personaBlock(), ...firstBlock(), ...voiceBlock(),
      select("vc-duplex", T("vc.duplex"), [...same, ["full", T("vc.duplex.full")], ["half", T("vc.duplex.half")]], cfg.duplex, v => save({ duplex: v })),
      number("vc-closing", T("vc.closing"), cfg.closing_seconds, 3, 60, 1, v => save({ closing_seconds: v }), T("vc.closing.help")),
      ...overBlock(), ...languageBlock());
    const n = el("p", "vo-note", note.text);
    n.hidden = !note.text; n.dataset.bad = note.bad ? "1" : ""; n.setAttribute("role", note.bad ? "alert" : "status");
    box.append(n);
    host.append(box);
  }
  async function refresh() {
    const r = await api("GET", "api/voice/calls");
    if (r.ok) cfg = r.data; else note = { text: msgOf(r), bad: true };
    paint();
    const p = await api("GET", "api/personas");
    personas = p.ok ? (p.data.personas || []) : [];
    paint();
    await loadCatalog();
    paint();
  }
  window.addEventListener("voices:changed", () => { if (cfg) loadCatalog().then(paint); });          // a voice was cloned, made again or removed
  paint();
  refresh();
})();

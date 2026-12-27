"use strict";
/* Models > Voice services, under the three functions: one card per helper service (diarization, voice activity, embeddings, the wake phrase's audio features). A card chooses the model (engine, weight, license,
   languages), where it is loaded (device, VRAM or RAM) and says whether it is installed; a model that is not installed offers "Download and
   install" (voicedl.js). Speech to text, speech synthesis and the avatar are not here: they are set in Models > Voice services, the one place
   where the voice functions are chosen and loaded. The models folder is set here; changing it moves nothing.
   Everything the server says enters the page as text. */
(function () {
  const host = document.getElementById("vo-root");
  if (!host) return;

  const POLL_MS = 1000, GIB = 1e9, MIB = 1e6;
  const SERVICES = {
    stt: () => T("vo.svc.stt"), tts: () => T("vo.svc.tts"), avatar: () => T("vo.svc.avatar"),
    diarization: () => T("vo.svc.diarization"), vad: () => T("vo.svc.vad"),
    wake: () => T("vo.svc.wake"),
  };
  const VERIFY = {
    license: () => T("vo.vf.license"), size: () => T("vo.vf.size"), sha256: () => T("vo.vf.sha256"), source: () => T("vo.vf.source"),
    "license-card": () => T("vo.vf.licensecard"), "face-parse": () => T("vo.vf.faceparse"),
  };
  const DEVICES = ["auto", "cpu", "cuda:0", "cuda:1"];
  const FUNCTIONS = ["stt", "tts", "avatar"];                  // chosen and loaded in Models > Voice services
  let S = null, loadFailed = "";
  const ui = {};                                      // per service: the line under the card
  const st = id => ui[id] || (ui[id] = { msg: "", bad: false });
  let dirMsg = { text: "", bad: false };

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };
  const pick = o => (o && (LANG === "it" ? o.it : o.en)) || (o && o.en) || "";
  const errText = r => r.status === 0 ? T("vo.e.offline") : (r.data && r.data.error && (LANG === "it" && r.data.error.message_it ? r.data.error.message_it : r.data.error.message)) || `HTTP ${r.status}`;
  const active = () => document.body.dataset.view === "loader" && !document.getElementById("view-loader").hidden && !document.getElementById("ld-voicesvc-more").hidden;
  const gb = n => n >= GIB / 10 ? T("vo.size.gb", (n / GIB).toFixed(1)) : T("vo.size.mb", Math.max(1, Math.round(n / MIB)));
  const mdl = (svc, id) => svc.models.find(m => m.id === id);

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }

  const dl = VoiceDownload({ models: () => S, ids: ["diarization", "vad", "wake"], root: host, runId: "vo-run", repaint: () => paint(), refresh: () => refresh(), active });

  /* ---- loading and drawing ---- */
  async function refresh() {
    const r = await api("GET", "api/voice/models");
    if (r.ok) { S = r.data; loadFailed = ""; } else loadFailed = errText(r);
    paint();
    return r.ok;
  }
  function paint() {
    const focus = document.activeElement && host.contains(document.activeElement) ? document.activeElement.id : "";
    if (!S) { host.replaceChildren(el("p", "vo-intro", loadFailed || T("vo.loading"))); return; }
    const list = el("div", "vo-list");
    S.services.filter(svc => !FUNCTIONS.includes(svc.id)).forEach(svc => list.append(card(svc)));
    host.replaceChildren(el("p", "vo-intro", T("vo.intro")), functionsBox(), folderBox(), dl.runBox(), list);
    if (focus) { const f = document.getElementById(focus); if (f) f.focus({ preventScroll: true }); }
  }
  function note(text, bad) {
    const n = el("p", "vo-note", text);
    n.setAttribute("role", bad ? "alert" : "status");
    n.dataset.bad = bad ? "1" : "";
    n.hidden = !text;
    return n;
  }
  function field(id, label, control) {
    const row = el("div", "vo-field"), lab = el("label", "", label);
    lab.htmlFor = id; control.id = id;
    row.append(lab, control);
    return row;
  }
  function select(options, value, onchange) {
    const sel = el("select");
    options.forEach(([v, text]) => { const o = el("option", "", text); o.value = v; sel.append(o); });
    sel.value = value;
    sel.onchange = () => onchange(sel.value);
    return sel;
  }

  /* ---- the voice functions are not set here ---- */
  function functionsBox() {
    const box = el("div", "vo-box");
    box.append(el("p", "vo-help", T("vo.functions.moved")),
      btn(T("vl.open.tab"), "ghost", () => { view("loader"); document.getElementById("sub-voicesvc").click(); }, "vo-open-functions"));
    return box;
  }

  /* ---- the models folder ---- */
  function folderBox() {
    const box = el("div", "vo-box"), input = el("input");
    input.type = "text"; input.value = S.models_dir; input.autocomplete = "off"; input.spellcheck = false;
    const save = btn(T("vo.dir.save"), "primary", async () => {
      const r = await api("POST", "api/voice/models-dir", { path: input.value.trim() });
      if (r.ok) { S = r.data; dirMsg = { text: T("vo.dir.saved"), bad: false }; } else dirMsg = { text: errText(r), bad: true };
      paint();
    }, "vo-dir-save");
    const form = el("div", "vo-form");
    form.append(field("vo-dir", T("vo.dir.label"), input), save);
    box.append(el("h3", "vo-h", T("vo.dir.title")), form, el("p", "vo-help", T("vo.dir.help")), el("p", "vo-help", T("vo.dir.default", S.default_models_dir)), note(dirMsg.text, dirMsg.bad));
    return box;
  }

  /* ---- a service ---- */
  function chip(text, cls) { return el("span", "vo-chip " + (cls || ""), text); }
  function facts(m) {
    const dl = el("dl", "vo-facts");
    const add = (k, v) => { dl.append(el("dt", "", k), el("dd", "", v)); };
    add(T("vo.engine"), m.engine);
    add(T("vo.weight"), m.size ? gb(m.size) : T("vo.size.unknown"));
    add(T("vo.license"), m.license.name);
    add(T("vo.languages"), m.languages.length ? m.languages.join(", ") : T("vo.lang.none"));
    add(T("vo.env"), pick(m.venv));
    return dl;
  }
  function card(svc) {
    const s = st(svc.id), box = el("section", "vo-card");
    box.id = "vo-card-" + svc.id;
    const h = el("h3", "vo-h", SERVICES[svc.id]());
    h.id = "vo-h-" + svc.id;
    box.setAttribute("aria-labelledby", h.id);
    box.append(h);
    const own = svc.models.filter(x => x.selectable !== false);        // a file for the phones is not a model the function loads
    if (!own.length) { box.append(el("p", "vo-help", T("vo.none"))); return box; }
    const m = mdl(svc, svc.selected) || own[0];
    const pickModel = select(own.map(x => [x.id, x.name + (x.size ? " (" + gb(x.size) + ")" : "")]), m.id, async id => {
      const r = await api("POST", "api/voice/select", { service: svc.id, model: id });
      if (r.ok) { S = r.data; s.plan = null; s.ack = s.nc = false; s.msg = ""; } else { s.msg = errText(r); s.bad = true; }
      paint();
    });
    box.append(field("vo-model-" + svc.id, T("vo.model"), pickModel));
    const state = el("div", "vo-state");
    const parts = m.parts && Array.isArray(m.parts.installed) ? m.parts : null;                    // a set of independent voices (Piper): each counts
    const partial = !!parts && parts.installed.length > 0 && parts.installed.length < parts.total;
    state.append(chip(partial ? T("vo.state.partial", String(parts.installed.length), String(parts.total)) : (m.installed ? T("vo.state.installed") : T("vo.state.missing")), m.installed ? "vo-ok" : "vo-off"));
    if (m.noncommercial) state.append(chip(T("vo.noncommercial"), "vo-warn"));
    if (m.verify) state.append(chip(T("vo.verify"), "vo-warn"));
    box.append(state, facts(m), el("p", "vo-help", pick(m.notes)));
    if (m.verify) box.append(el("p", "vo-help", T("vo.verify.help", m.verify_fields.map(f => (VERIFY[f] || (() => f))()).join(", "))));
    for (const x of svc.models.filter(y => y.selectable === false)) {
      const line = el("p", "vo-help vo-phone-file", T("vo.phones.file", x.name, x.installed ? T("vo.state.installed") : T("vo.state.missing")));
      line.append(" " + pick(x.notes) + " " + T("vo.noncommercial") + (x.verify ? ", " + T("vo.verify") : "") + ".");
      box.append(line);
    }
    box.append(placement(svc));
    if (!m.installed || partial) box.append(dl.part(svc, m));
    box.append(note(s.msg, s.bad));
    return box;
  }
  function placement(svc) {
    const p = svc.placement, row = el("div", "vo-place");
    const devices = DEVICES.includes(p.device) ? DEVICES : DEVICES.concat([p.device]);
    const change = async body => {
      const r = await api("POST", "api/voice/placement", { service: svc.id, device: p.device, memory: p.memory, ...body });
      const s = st(svc.id);
      if (r.ok) { S = r.data; s.msg = ""; } else { s.msg = errText(r); s.bad = true; }
      paint();
    };
    const dev = select(devices.map(d => [d, d === "auto" ? T("vo.device.auto") : d === "cpu" ? T("vo.device.cpu") : T("vo.device.gpu", d.split(":")[1])]), p.device,
      d => change(d === "cpu" ? { device: d, memory: "ram" } : { device: d }));
    const mem = select([["vram", T("vo.memory.vram")], ["ram", T("vo.memory.ram")]], p.memory, v => change(v === "vram" && p.device === "cpu" ? { device: "auto", memory: v } : { memory: v }));
    row.append(field("vo-device-" + svc.id, T("vo.device"), dev), field("vo-memory-" + svc.id, T("vo.memory"), mem));
    return row;
  }

  /* ---- when the tab is shown ---- */
  document.addEventListener("basalt:models-sub", e => {
    if (e.detail !== "voicesvc") { dl.stop(); return; }
    refresh().then(() => dl.poll());
  });
  document.addEventListener("tadamoo:lang", () => { if (S) paint(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && active()) dl.poll(); });
  if (active()) refresh();
})();

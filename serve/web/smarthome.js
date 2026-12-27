"use strict";
/* Settings > Smart Home: the cameras, what the watch records and sends, and what the alarm does when it sees people inside (the notice in the app, the
   call to the emergency service, the call to the owner, the siren and the spoken lines). The page keeps a draft of the settings; "Save" sends all of it,
   while the two switches at the top change only the watch and the alarm. A camera's password goes in and never comes out. Everything the server
   says is put in the page as text. */
(() => {
  const root = document.getElementById("sm-root");
  if (!root) return;
  const live = document.getElementById("sm-live");
  let data = null, draft = null, note = "", noteBad = false, shots = {}, found = null, busy = "", dirty = false;

  const h = (tag, cls, ...kids) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    kids.flat().forEach(k => { if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k))); });
    return e;
  };
  const btn = (text, cls, fn) => { const b = h("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = fn; return b; };
  const clone = o => JSON.parse(JSON.stringify(o));

  async function call(method, path, payload) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(payload ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: payload ? JSON.stringify(payload) : undefined });
      let body = {};
      try { body = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data: body };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const why = r => (r.status === 0 ? T("sm.e.offline") : ((r.data.error || {}).message || `HTTP ${r.status}`));
  function say(text, bad) {
    note = text; noteBad = !!bad;
    const n = root.querySelector(".sm-note"); if (n) { n.textContent = note; n.dataset.bad = noteBad ? "1" : ""; n.hidden = !note; }
    if (live) { live.textContent = ""; setTimeout(() => { live.textContent = note; }, 50); }
  }

  /* ---- form pieces: each one writes straight into the draft ---- */
  const field = (labelText, input, help, cls) => {
    const id = input.id || (input.id = "sm-f-" + Math.random().toString(36).slice(2, 8));
    const l = h("label", "", labelText); l.htmlFor = id;
    return h("div", "field " + (cls || ""), l, input, help ? h("p", "help", help) : null);
  };
  const text = (obj, key, opts = {}) => {
    const i = h("input"); i.type = opts.type || "text"; i.value = obj[key] ?? ""; i.autocomplete = "off"; i.spellcheck = false;
    if (opts.mode) i.inputMode = opts.mode;
    if (opts.placeholder) i.placeholder = opts.placeholder;
    i.oninput = () => { obj[key] = i.value; dirty = true; if (opts.on) opts.on(i.value); };
    return i;
  };
  const num = (obj, key, min, max, step) => {
    const i = h("input"); i.type = "number"; i.inputMode = "decimal"; i.min = min; i.max = max; i.step = step || 1; i.value = obj[key];
    i.oninput = () => { const v = parseFloat(i.value); if (Number.isFinite(v)) { obj[key] = v; dirty = true; } };
    return i;
  };
  const check = (obj, key, title, help, on) => {
    const i = h("input"); i.type = "checkbox"; i.checked = !!obj[key];
    i.onchange = () => { obj[key] = i.checked; dirty = true; if (on) on(i.checked); };
    return h("label", "sm-check", i, h("span", "", title, help ? h("small", "", help) : null));
  };
  const select = (obj, key, options) => {
    const s = h("select", "", options.map(([v, t]) => Object.assign(h("option", "", t), { value: v })));
    s.value = obj[key]; s.onchange = () => { obj[key] = s.value; dirty = true; };
    return s;
  };
  const lines = (obj, key, rows) => {
    const t = h("textarea"); t.rows = rows || 4; t.value = (obj[key] || []).join("\n"); t.spellcheck = false;
    t.oninput = () => { obj[key] = t.value.split("\n").map(x => x.trim()).filter(Boolean); dirty = true; };
    return t;
  };
  const LANGS = [["it", "Italiano"], ["hu", "Magyar"], ["en", "English"], ["de", "Deutsch"], ["fr", "Français"], ["es", "Español"]];
  const section = (title, ...kids) => h("section", "sec sm-sec", h("div", "sh", h("b", "", title)), h("div", "sm-body", ...kids));
  const sub = (title, on, ...kids) => { const s = h("div", "sm-sub", h("h3", "", title), ...kids); s.dataset.off = on ? "" : "1"; return s; };

  /* ---- the state and the two switches ---- */
  function stateLine() {
    const st = data.status || {};
    if (!st.running) return T("sm.state.stopped");
    const cams = (st.cameras || []).map(c => `${c.name}: ${c.error ? c.error : (c.frame_age_s == null ? T("sm.state.waiting") : T("sm.state.seen", c.frame_age_s))}${c.recording ? " · " + T("sm.state.rec") : ""}${c.person ? " · " + T("sm.state.person") : (c.motion ? " · " + T("sm.state.motion") : "")}`);
    const al = st.alarm && st.alarm.state && st.alarm.state !== "idle" ? " · " + T("sm.alarm.state." + st.alarm.state) : "";
    return [T("sm.state.running"), ...cams].join(" · ") + al + (st.person_detector && st.person_detector !== "ready" && st.person_detector !== "off" ? " · " + T("sm.state.nodetector", st.person_detector) : "");
  }
  async function flip(body) {
    busy = "switch"; draw();
    const r = await call("POST", "api/smarthome/switch", body);
    busy = "";
    if (r.ok) { data = r.data; if (!dirty) draft = clone(data.settings); else { draft.watch.on = data.settings.watch.on; draft.alarm.armed = data.settings.alarm.armed; } say(""); } else say(why(r), true);
    draw();
  }
  function switches() {
    const s = data.settings, st = data.status || {};
    const watch = h("div", "sm-switch", h("b", "", T("sm.watch.t")), h("p", "sm-state", T("sm.watch.d")), h("p", "sm-state", stateLine()),
      btn(s.watch.on ? T("sm.watch.stop") : T("sm.watch.start"), s.watch.on ? "" : "primary", () => flip({ watch_on: !s.watch.on })));
    watch.dataset.on = s.watch.on ? "1" : "";
    const armed = h("div", "sm-switch", h("b", "", T("sm.arm.t")), h("p", "sm-state", T("sm.arm.d")),
      h("p", "sm-state", s.alarm.armed ? T("sm.arm.on") : T("sm.arm.off")),
      btn(s.alarm.armed ? T("sm.arm.disarm") : T("sm.arm.arm"), s.alarm.armed ? "primary" : "", () => flip({ armed: !s.alarm.armed })));
    armed.dataset.on = s.alarm.armed ? "1" : ""; armed.dataset.alarm = "1";
    if (!s.cameras.length) armed.append(h("p", "sm-state", T("sm.arm.nocam")));
    return h("div", "sm-switches", watch, armed);
  }

  /* ---- cameras ---- */
  async function testCamera(c, key) {
    shots[key] = { wait: true }; draw();
    const body = { id: c.id, name: c.name, url: c.url, user: c.user };
    if ("password" in c) body.password = c.password;
    const r = await call("POST", "api/smarthome/camera-test", body);
    shots[key] = r.ok ? r.data : { ok: false, error: why(r) };
    draw();
  }
  function cameraCard(c, i) {
    const key = c.id || "n" + i;
    const fields = h("div", "sm-fields",
      field(T("sm.cam.name"), text(c, "name")),
      field(T("sm.cam.url"), text(c, "url", { placeholder: "rtsp://192.168.1.20:554/live/ch0", mode: "url" }), T("sm.cam.url.d"), "wide"),
      field(T("sm.cam.user"), text(c, "user")),
      field(T("sm.cam.pw"), Object.assign(text(c, "password", { type: "password", placeholder: c.has_password && !("password" in c) ? T("sm.cam.pw.kept") : "" }), { value: "" }), T("sm.cam.pw.d")));
    const pw = fields.querySelector("input[type=password]");
    pw.oninput = () => { c.password = pw.value; dirty = true; };
    const shot = shots[key], out = [];
    if (shot) {
      if (shot.wait) out.push(h("p", "sm-state", T("sm.cam.testing")));
      else if (shot.ok) {
        const img = h("img", "sm-shot"); img.alt = T("sm.cam.shot.alt", c.name); img.src = "data:image/jpeg;base64," + shot.jpeg_b64;
        out.push(img, h("p", "sm-state", T("sm.cam.ok", shot.width || "?", shot.height || "?", shot.seconds)));
      } else out.push(h("p", "sm-note", shot.error || T("sm.cam.fail")));
    }
    const li = h("li", "sm-card", fields, check(c, "enabled", T("sm.cam.enabled")), h("div", "sm-actions", btn(T("sm.cam.test"), "", () => testCamera(c, key)),
      btn(T("sm.cam.remove"), "ghost", () => { draft.cameras.splice(i, 1); dirty = true; draw(); })), ...out);
    return li;
  }
  async function discover() {
    found = { wait: true }; draw();
    const r = await call("GET", "api/smarthome/discover");
    found = r.ok ? r.data : { error: why(r) };
    draw();
  }
  function camerasSection() {
    const list = h("ul", "sm-list", draft.cameras.map(cameraCard));
    if (!draft.cameras.length) list.append(h("li", "", h("p", "sm-state", T("sm.cam.none"))));
    const add = (url) => { draft.cameras.push({ id: "", name: T("sm.cam.new"), url: url || "rtsp://", user: "", enabled: true }); dirty = true; draw(); };
    const bar = h("div", "sm-actions", btn(T("sm.cam.add"), "primary", () => add("")), btn(T("sm.cam.find"), "", discover));
    let result = null;
    if (found) {
      if (found.wait) result = h("p", "sm-state", T("sm.cam.finding"));
      else if (found.error) result = h("p", "sm-note", found.error);
      else result = h("div", "sm-fields wide", h("p", "sm-state", found.found.length ? T("sm.cam.found", found.network) : T("sm.cam.nonefound", found.network)),
        h("div", "sm-found", found.found.map(f => btn(`${f.ip}:${f.port}`, "", () => { found = null; add(f.url); }))));
    }
    return section(T("sm.cam.t"), h("p", "sm-lead", T("sm.cam.lead")), list, bar, result);
  }

  /* ---- recording ---- */
  function recordingSection() {
    const w = draft.watch, up = w.upload;
    return section(T("sm.rec.t"), h("p", "sm-lead", T("sm.rec.lead")),
      h("div", "sm-fields",
        field(T("sm.rec.pre"), num(w, "pre_s", 0, 60)), field(T("sm.rec.post"), num(w, "post_s", 1, 300)), field(T("sm.rec.max"), num(w, "max_s", 10, 3600)),
        field(T("sm.rec.area"), num(w, "motion_area", 0.0005, 0.5, 0.001), T("sm.rec.area.d")), field(T("sm.rec.keep"), num(w, "keep_days", 1, 365))),
      sub(T("sm.up.t"), up.enabled, check(up, "enabled", T("sm.up.on"), T("sm.up.on.d"), () => draw()),
        h("div", "sm-fields", field(T("sm.up.target"), text(up, "target", { placeholder: "root@100.84.121.75:/opt/camera" }), T("sm.up.target.d"), "wide"))));
  }

  /* ---- the alarm ---- */
  const EXAMPLES = { hu: ["A rendőrséget értesítettük.", "A rendőrség hamarosan megérkezik.", "Ön magánterületen tartózkodik.", "A következmények súlyosak lesznek."],
    it: ["La polizia è stata avvisata.", "La polizia sta per arrivare.", "Siete in una proprietà privata.", "Le conseguenze saranno gravi."],
    en: ["The police have been called.", "The police are about to arrive.", "You are on private property.", "The consequences will be serious."] };
  function alarmSection() {
    const a = draft.alarm, e = a.emergency_call, o = a.owner_call, s = a.siren, m = a.messages;
    const emergency = sub(T("sm.em.t"), e.enabled,
      check(e, "enabled", T("sm.em.on"), T("sm.em.on.d"), () => draw()),
      h("div", "sm-fields",
        field(T("sm.em.number"), text(e, "number", { mode: "tel" }), T("sm.em.number.d")), field(T("sm.em.lang"), select(e, "language", LANGS), T("sm.em.lang.d")),
        field(T("sm.em.addr"), text(e, "address", { placeholder: "Nagymező utca 18, 1065 Budapest, első emelet, jobb oldali ajtó" }), T("sm.em.addr.d"), "wide"),
        field(T("sm.em.sit"), text(e, "situation"), T("sm.em.sit.d"), "wide")),
      check(e.confirm, "required", T("sm.em.confirm"), T("sm.em.confirm.d"), () => draw()),
      e.confirm.required ? h("div", "sm-fields", field(T("sm.em.timeout"), num(e.confirm, "timeout_s", 5, 600)),
        field(T("sm.em.ontimeout"), select(e.confirm, "on_timeout", [["call", T("sm.em.ontimeout.call")], ["cancel", T("sm.em.ontimeout.cancel")]]))) : null,
      check(e.shout, "enabled", T("sm.em.shout"), T("sm.em.shout.d"), () => draw()),
      e.shout.enabled ? field(T("sm.em.phrases"), lines(e.shout, "phrases", 4), T("sm.em.phrases.d"), "wide") : null);
    const owner = sub(T("sm.ow.t"), o.enabled, check(o, "enabled", T("sm.ow.on"), T("sm.ow.on.d"), () => draw()),
      h("div", "sm-fields", field(T("sm.ow.number"), text(o, "number", { mode: "tel", placeholder: "+39 …" }), T("sm.ow.number.d")), field(T("sm.ow.lang"), select(o, "language", LANGS))));
    const sound = sub(T("sm.si.t"), s.enabled || m.enabled, check(s, "enabled", T("sm.si.on"), T("sm.si.on.d")), check(s, "max_volume", T("sm.si.max"), T("sm.si.max.d")),
      check(m, "enabled", T("sm.ms.on"), T("sm.ms.on.d")),
      h("div", "sm-fields", field(T("sm.ms.lang"), select(m, "language", LANGS)), field(T("sm.ms.pause"), num(m, "pause_s", 0, 60))),
      field(T("sm.ms.texts"), lines(m, "texts", 5), T("sm.ms.texts.d")),
      h("div", "sm-actions", btn(T("sm.ms.example"), "ghost", () => { m.texts = (EXAMPLES[m.language] || EXAMPLES.en).slice(); dirty = true; draw(); })));
    return section(T("sm.al.t"), h("p", "sm-lead", T("sm.al.lead")),
      h("div", "sm-fields", field(T("sm.al.secs"), num(a, "person_seconds", 0, 60, 0.5), T("sm.al.secs.d")), field(T("sm.al.conf"), num(a, "person_confidence", 0.2, 0.95, 0.05), T("sm.al.conf.d"))),
      check(a, "notify_app", T("sm.al.notify"), T("sm.al.notify.d")), emergency, owner, sound);
  }

  function saveBar() {
    const bar = h("div", "sm-save", btn(T("smh.save"), "primary", save), btn(T("sm.revert"), "ghost", () => { draft = clone(data.settings); dirty = false; say(""); draw(); }),
      h("span", "sm-state", dirty ? T("sm.dirty") : ""));
    return bar;
  }
  async function save() {
    const body = clone(draft);
    body.cameras.forEach(c => { delete c.has_password; });
    const r = await call("POST", "api/smarthome", body);
    if (r.ok) { data = r.data; draft = clone(data.settings); dirty = false; say(T("sm.saved")); } else say(why(r), true);
    draw();
  }

  function draw() {
    if (!data || !draft) return;
    const n = h("p", "sm-note", note); n.hidden = !note; n.dataset.bad = noteBad ? "1" : "";
    root.replaceChildren(h("div", "sm-top", h("p", "sm-lead", T("sm.lead")), n, switches()), camerasSection(), recordingSection(), alarmSection(), saveBar());
  }
  const inField = () => { const a = document.activeElement; return !!a && root.contains(a) && a.matches("input, select, textarea"); };
  async function load(quiet) {
    const r = await call("GET", "api/smarthome");
    if (!r.ok) { if (!document.getElementById("view-smarthome").hidden) root.replaceChildren(h("p", "sm-note", why(r))); return; }
    data = r.data;
    if (!draft || (!dirty && !inField())) draft = clone(data.settings);
    if (quiet && (inField() || dirty)) return;
    draw();
  }
  load();
  setInterval(() => { if (!document.hidden && !document.getElementById("view-smarthome").hidden && !inField()) load(true); }, 5000);
  document.addEventListener("tadamoo:view", e => { if (e.detail === "smarthome") load(true); });
  document.addEventListener("tadamoo:key", () => { if (!document.getElementById("view-smarthome").hidden) load(true); });
  applyT(document.getElementById("view-smarthome"));
})();

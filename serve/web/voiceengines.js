"use strict";
/* The Avatar engines card of Voice and avatar > Links: for each kind of screen (this PC, the web page, the Android app, the ESP32) the engines that run there,
   with what each costs (size, speed note, licence, what it needs), whether it can be used for the avatar of the chosen personality, a radio to choose
   it and the output height to draw at. The engines and their availability come from the voice service (GET api/voice/avatar/engines, which the server
   completes with the choice kept in voice.json); a choice is POST api/voice/avatar/engines/select. Everything the server says enters the page as text.
   voicetab.js puts the card in Voice and avatar > Links; the Avatar card of the Voice tab shows webLine(). */
(function () {
  const TARGETS = ["android", "esp32"];         // the PC draws with the avatar chosen in Models > Voice Service
  const REFRESH_MS = 30000;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const clear = node => { while (node.firstChild) node.firstChild.remove(); return node; };
  const msgOf = r => {
    const e = r.data && r.data.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || (r.status === 0 ? T("ve.e.offline") : `HTTP ${r.status}`);
  };
  const words = o => (o && (o[LANG] || o.en)) || "";

  let fn = null, othersOpen = false, data = null, down = "", note = { text: "", bad: false }, root = null, at = 0, inflight = null;

  function weightText(i) {
    if (i.weight_mb == null) return T("ve.weight.nm");
    if (i.weight_mb === 0) return T("ve.weight.none");
    return T("ve.weight", i.weight_mb >= 1000 ? `${(i.weight_mb / 1000).toFixed(1)} GB` : `${i.weight_mb} MB`);
  }
  function trainText(t) {
    if (!t.needed) return "";
    if (t.video_minutes) return T("ve.train.min", t.video_minutes[0], t.video_minutes[1]) + (t.gpu ? " " + T("ve.train.gpu") : "");
    return T("ve.train.long");
  }
  const badge = (text, kind, id) => { const b = el("span", "ve-badge" + (kind ? " ve-" + kind : ""), text); if (id) b.id = id; return b; };

  function row(target, i, chosen, api) {
    const li = el("li", "ve-row"), pick = el("label", "ve-pick"), input = el("input");
    li.dataset.engine = i.id; li.dataset.chosen = chosen ? "1" : "0";
    input.type = "radio"; input.name = `ve-${target}`; input.value = i.id; input.id = `ve-${target}-${i.id}`; input.checked = chosen;
    input.onchange = () => { if (input.checked) choose(api, target, i.id); };
    pick.append(input, el("strong", "ve-name", i.id === "visemes" ? T("ve.name.visemes") : i.name));
    const badges = el("div", "ve-badges"), lic = i.license, st = i.status || {};
    badges.append(badge(T(i.kind === "personalized" ? "ve.kind.personalized" : "ve.kind.generic"), i.kind === "personalized" ? "train" : ""), badge(weightText(i)));
    if (lic.noncommercial) badges.append(badge(T("ve.lic.nc"), "warn"));
    if (lic.verify) badges.append(badge(T("ve.lic.verify"), "warn"));
    if (!lic.noncommercial && !lic.verify) badges.append(badge(T("ve.lic", lic.id)));
    badges.append(badge(st.available ? T("ve.avail.yes") : T("ve.avail.no"), st.available ? "ok" : "off"));
    li.append(pick, badges);
    const more = el("details", "ve-more"), summary = el("summary", "", T("ve.more"));       // the detail of the engine in use is open, the others fold away
    more.open = chosen;
    more.append(summary, el("p", "ve-text", i.id === "visemes" ? T("ve.name.visemes.d") : words(i.performance)), el("p", "ve-text ve-lic", words(lic.note)));
    if (!st.available) more.append(Object.assign(el("p", "ve-text ve-why", (LANG === "it" && st.reason_it) || st.reason || ""), { id: `ve-${target}-${i.id}-why` }));
    const train = trainText(i.training);
    if (train) more.append(el("p", "ve-text", train));
    if (i.needs && i.needs.length) {
      const ul = el("ul", "ve-list");
      more.append(el("p", "ve-text ve-needs-h", T("ve.needs")), ul);
      i.needs.forEach(n => ul.append(el("li", "", words(n))));
    }
    if (window.VoiceEngineSetup) more.append(window.VoiceEngineSetup.panel(i.id, api));       // the Set up panel of a PC engine: voicesetup.js
    li.append(more);
    return li;
  }

  function resolutionField(target, current, api) {
    const wrap = el("div", "vt-field ve-res"), label = el("label", "", T("ve.res")), sel = el("select");
    const info = data.engines.find(e => e.id === data.selection.engines[target]);
    label.htmlFor = sel.id = `ve-res-${target}`;
    const heights = data.resolutions[target] || [];
    heights.forEach(h => {
      const o = el("option", "", info && info.native_resolution === h ? T("ve.res.native", h) : T("ve.res.opt", h));
      o.value = String(h); o.selected = h === current; sel.append(o);
    });
    sel.onchange = () => choose(api, target, data.selection.engines[target], Number(sel.value));
    wrap.append(label, sel, el("p", "vt-help", T("ve.res.help")));
    if (info && info.native_resolution && current > info.native_resolution) wrap.append(el("p", "vt-help ve-up", T("ve.res.up", current, info.native_resolution)));
    return wrap;
  }

  function paintTarget(target, api) {
    const set = el("fieldset", "ve-set"), legend = el("legend", "ve-legend", T("ve.t." + target));
    set.id = `ve-set-${target}`;
    set.append(legend, el("p", "vt-help", T("ve.t." + target + ".help")));
    const list = el("ul", "ve-rows"), chosen = data.selection.engines[target];
    data.engines.filter(i => i.runs_on.includes(target) && (i.integrated || i.id === chosen)).forEach(i => list.append(row(target, i, i.id === chosen, api)));
    set.append(list, resolutionField(target, data.selection.resolution[target], api));
    return set;
  }

  function pcBox() {                                         // which avatar draws on this PC; it is chosen and installed in one place only
    const box = el("div", "ve-pc"), line = el("p", "vt-chips");
    box.append(el("h4", "ve-legend", T("ve.t.pc")), el("p", "vt-help", T("ve.t.pc.help")), line);
    if (fn) line.append(el("span", "vt-chip", T("ve.pc.now", fn.name || fn.model)), el("span", "vt-chip " + (fn.installed ? "vt-ok" : "vt-warn"), T(fn.installed ? "ve.pc.have" : "ve.pc.missing")));
    else line.append(el("span", "vt-help", T("ve.pc.unknown")));
    const go = el("button", "btn", T("ve.pc.change"));
    go.type = "button"; go.id = "ve-pc-change";
    go.onclick = () => { view("loader"); const s = document.getElementById("sub-voicesvc"); if (s) s.click(); };
    box.append(go);
    return box;
  }

  function paint(api) {
    if (!root) return;
    const active = document.activeElement && document.activeElement.id, body = clear(root.body);
    if (at) body.append(pcBox());                               // it shows with the voice service off too: the choice is made without it
    if (data) {
      const more = el("details", "ve-others");
      more.open = othersOpen; more.ontoggle = () => { othersOpen = more.open; };
      more.append(el("summary", "", T("ve.others")), el("p", "vt-help", data.avatar ? T("ve.avatar", data.avatar) : T("ve.avatar.none")));
      TARGETS.forEach(t => more.append(paintTarget(t, api)));
      body.append(more);
    } else if (!at || fn === null) body.append(el("p", "vt-help", down || T("ve.loading")));
    root.note.textContent = note.text; root.note.hidden = !note.text; root.note.dataset.bad = note.bad ? "1" : "0";
    const again = active && document.getElementById(active);
    if (again && root.box.contains(again) && !again.disabled) again.focus({ preventScroll: true });
  }

  async function refresh(api) {
    if (inflight) return inflight;
    inflight = (async () => {
      const [r, f] = await Promise.all([api("GET", "api/voice/avatar/engines"), api("GET", "api/voice/functions")]);
      fn = (f.ok && (f.data.functions || []).find(x => x.id === "avatar")) || null;
      if (r.ok) { data = r.data; down = ""; } else { data = null; down = msgOf(r); }
      at = Date.now(); inflight = null;
      document.dispatchEvent(new CustomEvent("tadamoo:avatar-engines"));
    })();
    return inflight;
  }

  async function choose(api, target, engine, resolution) {
    note = { text: "", bad: false };
    const body = { target, engine };
    if (resolution != null) body.resolution = resolution;
    const r = await api("POST", "api/voice/avatar/engines/select", body);
    if (r.ok) {
      data = { ...data, selection: { ...data.selection, ...r.data.selection }, resolutions: r.data.resolutions };
      note = { text: T("ve.saved"), bad: false };
      document.dispatchEvent(new CustomEvent("tadamoo:avatar-engines"));
    } else note = { text: msgOf(r), bad: true };
    paint(api);
  }

  function settingsCard(api) {
    const box = el("section", "vt-card ve-card"), h = el("h3", "vt-h", T("ve.face"));
    h.id = "vb-h-engines"; box.setAttribute("aria-labelledby", h.id);
    const body = el("div", "ve-body"), n = el("p", "vt-note"), again = el("button", "btn", T("ve.refresh"));
    n.id = "ve-note"; n.setAttribute("role", "status"); n.hidden = true;
    again.type = "button"; again.id = "ve-refresh";
    again.onclick = async () => { note = { text: "", bad: false }; await refresh(api); paint(api); };
    box.append(h, el("p", "vt-help", T("ve.intro")), body, n, again);
    root = { box, body, note: n };
    paint(api);
    refresh(api).then(() => paint(api));
    return box;
  }

  /* The line over the video of the Avatar page: which avatar draws it. */
  function webLine(api) {
    if (api && (!fn || Date.now() - at > REFRESH_MS) && !inflight && Date.now() - at > 5000) refresh(api);
    return fn && fn.installed ? T("ve.preview", fn.name) : "";
  }

  window.VoiceEngines = { settingsCard, refresh, webLine };
})();

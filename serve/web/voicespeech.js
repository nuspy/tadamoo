"use strict";
/* The "Reading voices" card of Settings > Voice: one panel per speech engine (a tab each) with what can be set on it, a way to hear the values on a sentence
   and the voices the engine reads with. The settings and their ranges come from the server (GET api/voice/speech-params, from the list the voice service
   reads); a change is kept as it is made (POST api/voice/speech-params) and applies wherever that engine speaks: the chat, the voice, the avatar and the
   phone. Making new voices is the other card (voiceclone.js); its panels use `VoiceSpeech.fields` for the settings of how a sample is read.
   Nothing the server says goes into HTML. voicetab.js puts the card in Settings > Voice. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const KEY = "tadamoo.speech.engine";
  const SAVE_MS = 500;
  const msgOf = r => {
    const d = r.data || {}, e = d.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || d.message || (r.status === 0 ? T("spk.e.offline") : `HTTP ${r.status}`);
  };
  const stored = () => { try { return localStorage.getItem(KEY) || ""; } catch (e) { return ""; } };
  const remember = v => { try { localStorage.setItem(KEY, v); } catch (e) { /* this browser only */ } };
  const decimals = step => { const s = String(step); return s.includes(".") ? s.length - s.indexOf(".") - 1 : 0; };
  const langName = code => { try { return new Intl.DisplayNames([LANG], { type: "language" }).of(code) || code; } catch (e) { return code; } };

  const state = { entries: null, voices: null, cloned: [], loading: null, saving: {}, timers: {} };
  window.addEventListener("voices:changed", () => { state.loading = null; });          // a voice was cloned, made again or removed: the next read takes the lists again

  /* ---- reading and keeping */
  function load(api, force) {
    if (state.loading && !force) return state.loading;
    state.loading = (async () => {
      const [p, v, c] = await Promise.all([
        api("GET", "api/voice/speech-params"),
        api("POST", "api/voice/service/call", { method: "GET", path: "/engines/voices" }),
        api("POST", "api/voice/service/call", { method: "GET", path: "/voices/cloned" })]);
      state.entries = p.ok ? p.data.engines : null;
      state.voices = v.ok && v.data ? (v.data.models || []) : [];
      state.cloned = c.ok && c.data ? (c.data.voices || []).map(x => x.name) : [];
      state.error = p.ok ? "" : msgOf(p);
      return state;
    })();
    return state.loading;
  }
  const entryOf = id => (state.entries || []).find(e => e.id === id);
  const voicesOf = id => (state.voices || []).find(e => e.id === id) || null;

  // the values are kept a moment after the last change, all of the engine's together
  function keep(api, engine, onSaved) {
    clearTimeout(state.timers[engine]);
    state.timers[engine] = setTimeout(async () => {
      const entry = entryOf(engine);
      const r = await api("POST", "api/voice/speech-params", { engine, values: entry.values });
      if (r.ok) { Object.assign(entry, r.data); onSaved(""); } else onSaved(msgOf(r));
    }, SAVE_MS);
  }

  /* ---- one setting */
  function control(api, entry, spec, onSaved, onChange, manual) {
    const id = `sp-${entry.id}-${spec.id}`, wrap = el("div", "sp-ctl"), label = el("label", "", T("spk.p." + spec.id));
    label.htmlFor = id;
    const set = v => { entry.values[spec.id] = v; if (!manual) keep(api, entry.id, onSaved); if (onChange) onChange(); };
    const help = el("p", "vt-help sp-help", T("spk.h." + spec.id));
    help.id = id + "-h";
    let input;
    if (spec.kind === "bool") {
      input = el("input"); input.type = "checkbox"; input.checked = !!entry.values[spec.id];
      input.onchange = () => set(input.checked);
      wrap.classList.add("sp-check");
      wrap.append(input, label, help);
    } else if (spec.kind === "text") {
      input = el("input"); input.type = "text"; input.maxLength = spec.max || 200; input.autocomplete = "off"; input.spellcheck = false;
      input.value = entry.values[spec.id] || "";
      input.onchange = () => set(input.value.trim());
      wrap.append(label, input, help);
    } else {
      const out = el("output", "sp-out"), digits = decimals(spec.step);
      input = el("input"); input.type = "range"; input.min = spec.min; input.max = spec.max; input.step = spec.step;
      input.value = entry.values[spec.id];
      out.htmlFor = id; out.textContent = Number(input.value).toFixed(digits);
      input.oninput = () => { out.textContent = Number(input.value).toFixed(digits); };
      input.onchange = () => set(spec.kind === "int" ? Math.round(Number(input.value)) : Number(input.value));
      const row = el("div", "sp-row");
      row.append(input, out);
      wrap.append(label, row, help);
    }
    input.id = id;
    input.setAttribute("aria-describedby", help.id);
    return wrap;
  }

  /* the settings of one scope ("read": how the engine speaks; "clone": how a voice sample is read) as groups of controls */
  function fields(api, entry, scope, onSaved, onChange, manual) {
    const box = el("div", "sp-fields");
    const groups = [];
    for (const s of entry.specs.filter(x => x.scope === scope)) {
      let g = groups.find(x => x.name === s.group);
      if (!g) { g = { name: s.group, specs: [] }; groups.push(g); }
      g.specs.push(s);
    }
    for (const g of groups) {
      const fs = el("fieldset", "sp-group"), lg = el("legend", "", T("spk.g." + g.name));
      fs.append(lg);
      for (const s of g.specs) fs.append(control(api, entry, s, onSaved, onChange, manual));
      box.append(fs);
    }
    return box;
  }

  /* ---- hearing */
  function preview(api, entry, ui) {
    const box = el("div", "sp-preview"), id = `sp-pv-${entry.id}`;
    box.append(el("h4", "sp-sub", T("spk.pv.title")));
    const voiceF = el("div", "vt-field"), voiceL = el("label", "", T("spk.pv.voice")), voice = el("select");
    voice.id = id + "-voice"; voiceL.htmlFor = voice.id; voiceF.append(voiceL, voice);
    const langF = el("div", "vt-field"), langL = el("label", "", T("spk.pv.lang")), lang = el("select");
    lang.id = id + "-lang"; langL.htmlFor = lang.id; langF.append(langL, lang);
    const textF = el("div", "vt-field"), textL = el("label", "", T("spk.pv.text")), text = el("input");
    text.type = "text"; text.id = id + "-text"; text.maxLength = 400; text.autocomplete = "off"; textL.htmlFor = text.id; textF.append(textL, text);
    const hear = el("button", "btn primary", T("spk.pv.hear")), stop = el("button", "btn", T("spk.pv.stop"));
    hear.type = "button"; stop.type = "button"; stop.hidden = true;
    const status = el("p", "vt-help sp-status"); status.setAttribute("role", "status");
    const row = el("div", "sp-actions");
    row.append(hear, stop);
    box.append(voiceF, langF, textF, row, status);

    // an engine that lists its languages offers those; one that does not (Piper: the language is the voice's) offers the languages of its voices
    const v = voicesOf(entry.id), ofVoices = [...new Set(((v && v.voices) || []).map(x => x.lang).filter(Boolean))];
    const langs = (v && v.langs && v.langs.length) ? v.langs : (ofVoices.length ? ofVoices : ["en", "it"]);
    for (const l of langs) { const o = el("option", "", langName(l)); o.value = l; lang.append(o); }
    lang.value = langs.includes(LANG) ? LANG : langs[0];
    const sentence = () => T("spk.pv.default." + (["it", "en"].includes(lang.value) ? lang.value : "en"));
    let typed = false;
    text.value = sentence();
    text.oninput = () => { typed = true; };

    const fill = () => {
      const keepV = voice.value;
      voice.replaceChildren();
      let names = [];
      if (v) {
        const own = (v.voices || []).filter(x => !x.lang || x.lang === lang.value || v.voices_from === "cloned" || v.voices_from === "zonos3");
        names = own.map(x => x.voice);
        if (v.voices_from === "cloned") names = names.concat(state.cloned.filter(n => !names.includes(n)));
      }
      if (!names.length) {
        const o = el("option", "", T("spk.pv.novoice")); o.value = ""; voice.append(o);
        voice.disabled = true; hear.disabled = true;
        return;
      }
      voice.disabled = false; hear.disabled = false;
      for (const n of [...new Set(names)]) { const o = el("option", "", n); o.value = n; voice.append(o); }
      voice.value = names.includes(keepV) ? keepV : names[0];
    };
    lang.onchange = () => { if (!typed) text.value = sentence(); fill(); };
    fill();

    const idle = () => { hear.disabled = voice.disabled; stop.hidden = true; };
    hear.onclick = async () => {
      if (!text.value.trim()) { status.textContent = T("spk.pv.empty"); status.dataset.bad = "1"; return; }
      hear.disabled = true; stop.hidden = false; status.dataset.bad = "0";
      status.textContent = T("spk.pv.working", entry.name);
      const r = await VoicePreview.hear(api, { engine: entry.id, voice: voice.value, lang: lang.value, text: text.value.trim(), params: { ...entry.values, ...(entry.zonos || {}) } });
      if (!r.ok) { status.textContent = r.message; status.dataset.bad = "1"; idle(); return; }
      status.textContent = T("spk.pv.done", r.seconds.toFixed(1), r.wall.toFixed(1));
      r.finished.then(idle);
    };
    stop.onclick = () => { VoicePreview.stop(); idle(); };
    ui.hear = hear;
    return box;
  }

  /* ZONOS3-Mini's own reading settings, kept by the server with the others of the engine (api/voice/zonos3): how fast it speaks and how fast the words come */
  function zonosReading(api, entry, onSaved, refresh) {
    const box = el("fieldset", "sp-group"), lg = el("legend", "", T("spk.g.voice"));
    box.append(lg);
    const pct = v => (v >= 1 ? "+" : "\u2212") + Math.round(Math.abs(v - 1) * 100) + "%";
    api("GET", "api/voice/zonos3").then(r => {
      if (!r.ok) { onSaved(msgOf(r)); return; }
      if (!entry.zonosSaved) entry.zonosSaved = { rate: r.data.rate, speed: r.data.speed };
      if (!entry.zonos) entry.zonos = { ...entry.zonosSaved };
      for (const [key, label, help, min, max] of [["rate", "zs.rate", "zs.rate.help", 0.7, 1.6], ["speed", "zs.speed", "zs.speed.help", 0.7, 1.5]]) {
        const id = "sp-zonos3-" + key, wrap = el("div", "sp-ctl"), lab = el("label", "", T(label)), row = el("div", "sp-row"), input = el("input"), out = el("output", "sp-out"), h = el("p", "vt-help sp-help", T(help));
        input.type = "range"; input.min = min; input.max = max; input.step = 0.05; input.value = entry.zonos[key]; input.id = id; lab.htmlFor = id; out.htmlFor = id; out.textContent = pct(Number(input.value));
        h.id = id + "-h"; input.setAttribute("aria-describedby", h.id);
        input.oninput = () => { out.textContent = pct(Number(input.value)); entry.zonos[key] = Number(input.value); refresh(); };
        row.append(input, out);
        wrap.append(lab, row, h);
        box.append(wrap);
      }
    });
    return box;
  }

  /* ---- the panel of one engine */
  function panel(api, entry) {
    const box = el("div", "sp-panel"), ui = {};
    const v = voicesOf(entry.id);
    box.append(el("p", "vt-help", T("spk.about." + entry.id)));
    if (v && !v.is_downloaded && v.reason) box.append(el("p", "vt-note", v.reason));
    const note = el("p", "vt-help sp-saved"); note.setAttribute("role", "status");
    const onSaved = bad => { note.textContent = bad || T("spk.saved"); note.dataset.bad = bad ? "1" : "0"; };
    // the values on the card are kept only when Save is pressed; Hear uses what the card shows
    if (!entry.saved) entry.saved = { ...entry.values };
    const save = el("button", "btn primary", T("spk.save")), revert = el("button", "btn", T("spk.revert")), reset = el("button", "btn", T("spk.reset"));
    const unsaved = el("p", "vt-note sp-unsaved", T("spk.unsaved"));
    save.type = "button"; revert.type = "button"; reset.type = "button";
    const dirty = () => JSON.stringify(entry.values) !== JSON.stringify(entry.saved) || (!!entry.zonos && JSON.stringify(entry.zonos) !== JSON.stringify(entry.zonosSaved));
    const refresh = () => {
      const d = dirty();
      save.disabled = !d; revert.disabled = !d; unsaved.hidden = !d;
      const tab = document.getElementById("sp-tab-" + entry.id);
      if (tab) tab.dataset.dirty = d ? "1" : "";
    };
    if (entry.id === "zonos3" || entry.id === "zonos3full") box.append(zonosReading(api, entry, onSaved, refresh));
    box.append(fields(api, entry, "read", onSaved, refresh, true));
    save.onclick = async () => {
      let bad = "";
      if (JSON.stringify(entry.values) !== JSON.stringify(entry.saved)) {
        const r = await api("POST", "api/voice/speech-params", { engine: entry.id, values: entry.values });
        if (r.ok) { Object.assign(entry, r.data); entry.saved = { ...entry.values }; } else bad = msgOf(r);
      }
      if (!bad && entry.zonos && JSON.stringify(entry.zonos) !== JSON.stringify(entry.zonosSaved)) {
        const w = await api("POST", "api/voice/zonos3", entry.zonos);
        if (w.ok) entry.zonosSaved = { ...entry.zonos }; else bad = msgOf(w);
      }
      onSaved(bad);
      refresh();
    };
    revert.onclick = () => { entry.values = { ...entry.saved }; if (entry.zonosSaved) entry.zonos = { ...entry.zonosSaved }; remember(entry.id); render(); };
    reset.onclick = () => { Object.assign(entry.values, entry.defaults); if (entry.zonos) entry.zonos = { rate: 1.0, speed: 1.15 }; remember(entry.id); render(); };
    const row = el("div", "sp-actions");
    row.append(save, revert, reset);
    box.append(unsaved, row, note, preview(api, entry, ui));
    refresh();
    return box;
  }

  /* ---- the card */
  let root = null, apiFn = null;
  function render() {
    if (!root) return;
    root.replaceChildren();
    if (!state.entries) { root.append(el("p", "vt-note", state.error || T("spk.loading"))); return; }
    const want = stored(), current = state.entries.some(e => e.id === want) ? want : state.entries[0].id;
    const tabs = el("div", "sp-tabs");
    tabs.setAttribute("role", "tablist"); tabs.setAttribute("aria-label", T("spk.engine"));
    const host = el("div", "sp-host");
    host.setAttribute("role", "tabpanel");
    const show = id => {
      remember(id);
      VoicePreview.stop();
      for (const b of tabs.children) { const on = b.dataset.engine === id; b.setAttribute("aria-selected", on ? "true" : "false"); b.tabIndex = on ? 0 : -1; }
      host.setAttribute("aria-labelledby", "sp-tab-" + id);
      host.replaceChildren(panel(apiFn, entryOf(id)));
    };
    for (const e of state.entries) {
      const v = voicesOf(e.id);
      const b = el("button", "btn sp-tab", (v && v.name) || e.id);
      b.type = "button"; b.id = "sp-tab-" + e.id; b.dataset.engine = e.id; b.setAttribute("role", "tab");
      b.onclick = () => show(e.id);
      b.onkeydown = ev => {
        const i = [...tabs.children].indexOf(b), n = tabs.children.length;
        const to = ev.key === "ArrowRight" ? (i + 1) % n : ev.key === "ArrowLeft" ? (i + n - 1) % n : -1;
        if (to >= 0) { ev.preventDefault(); tabs.children[to].focus(); tabs.children[to].click(); }
      };
      tabs.append(b);
    }
    root.append(tabs, host);
    show(current);
  }

  function settingsCard(api) {
    apiFn = api;
    const box = el("section", "vt-card sp-card"), h = el("h3", "vt-h", T("spk.title"));
    h.id = "sp-h"; box.setAttribute("aria-labelledby", h.id);
    root = el("div", "sp-root");
    box.append(h, el("p", "vt-help", T("spk.intro")), root);
    render();
    load(api, true).then(render);
    return box;
  }

  /* a way in from the other pages (Models > Voice Service, the Voice tab): the engine's panel in Settings > Voice */
  function open(engine) {
    remember(engine);
    window.dispatchEvent(new CustomEvent("tadamoo:speech-engine", { detail: engine }));
    const settings = document.getElementById("tab-settings"), sub = document.getElementById("sub-voice");
    if (settings) settings.click();
    if (sub) sub.click();
    const card = document.getElementById("sp-h");
    if (card) setTimeout(() => card.scrollIntoView({ block: "start" }), 200);
  }
  function link(engine) {
    const b = el("button", "btn sp-open", T("spk.open"));
    b.type = "button";
    b.onclick = () => open(engine);
    return b;
  }
  window.addEventListener("tadamoo:speech-engine", () => render());

  window.VoiceSpeech = { settingsCard, load, fields, entryOf, voicesOf, state, keep, open, link };
})();

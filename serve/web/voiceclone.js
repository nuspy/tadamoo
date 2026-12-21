"use strict";
/* The "Cloning voices" card of Settings > Voice: the engine a voice is cloned with (GET and POST api/voice/clone-engine; voice.json `clone_engine`,
   this PC only) and, under it, the card of that engine for making voices. XTTS v2 and Qwen3-TTS keep the voice sample and speak with it: their
   panel lists the voices already cloned (heard, made again from a new sample, removed) and takes a new sample from a file or the microphone. ZONOS3-Mini
   makes a voice of its own from the sample: its own card (voicezonos.js) is shown in the panel. The choice is read when a voice is made (the avatar
   wizard's voice sample) and by the voice service for a sample kept in the cloning folder; a voice made before keeps the engine it was made with.
   The service does the work (POST api/voice/service/call; the sample goes to api/voice/clone-sample, relayed unread). Nothing the server says goes
   into HTML. voicetab.js puts the card under the language card. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const msgOf = r => {
    const d = r.data || {}, e = d.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || d.message || (r.status === 0 ? T("cl.e.offline") : `HTTP ${r.status}`);
  };
  const SAMPLE_ENGINES = ["xtts", "qwen3tts"];
  const SAMPLE_MIN_S = 3, SAMPLE_MAX_S = 60;

  let state = null, note = { text: "", bad: false }, busy = false;
  const st = { voices: null, busy: "", confirm: "", redo: "", pending: null, rec: null, engine: "" };
  const ui = {};

  const svc = (method, path, body) => ui.api("POST", "api/voice/service/call", body === undefined ? { method, path } : { method, path, body });
  function say(text, bad) { note = { text, bad: !!bad }; paintNote(); }
  function paintNote() {
    if (!ui.note) return;
    ui.note.textContent = note.text; ui.note.hidden = !note.text; ui.note.dataset.bad = note.bad ? "1" : "0";
    ui.note.setAttribute("role", note.bad ? "alert" : "status");
  }
  async function step(name, fn) {
    st.busy = name; say(""); paint();
    try { return await fn(); } finally { st.busy = ""; paint(); }
  }

  /* ---- the choice of engine */
  async function save(engine) {
    busy = true; say(""); paint();
    const r = await ui.api("POST", "api/voice/clone-engine", { engine });
    busy = false;
    if (r.ok) { state = r.data; say(T("cl.saved")); mountPanel(); } else say(msgOf(r), true);
    paint();
  }

  /* ---- the voices of the sample engines */
  const sizeOf = n => (n / 1048576 >= 0.1 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");
  const dateOf = s => { try { return new Date(s * 1000).toLocaleDateString(LANG); } catch (e) { return ""; } };
  async function loadVoices() {
    const r = await svc("GET", "/voices/cloned");
    if (r.ok) st.voices = (r.data && r.data.voices) || []; else { st.voices = []; say(msgOf(r), true); }
    paint();
    window.dispatchEvent(new Event("voices:changed"));            // the pickers of the other cards read the list again (a voice made, made again or removed)
  }
  function paintVoices() {
    if (!ui.voices) return;
    ui.voices.replaceChildren();
    if (st.voices && !st.voices.length) ui.voices.append(el("li", "vt-help", T("cl.voices.empty")));
    for (const v of st.voices || []) {
      const li = el("li", "cl-voice"), name = el("span", "cl-vname", v.name);
      const info = el("span", "cl-vinfo", [String(v.format || "").toUpperCase(), sizeOf(v.size_bytes || 0), dateOf(v.modified), v.transcript ? T("cl.v.transcript") : ""].filter(Boolean).join(" · "));
      const acts = el("span", "cl-acts");
      const hear = el("button", "btn", T("cl.hear"));
      hear.type = "button"; hear.disabled = !!st.busy;
      hear.setAttribute("aria-label", T("cl.hear.voice", v.name));
      hear.onclick = () => step("hear", async () => {
        say(T("cl.hearing"));
        const e = window.VoiceSpeech && window.VoiceSpeech.entryOf(st.engine);
        const r = await VoicePreview.hear(ui.api, { engine: st.engine, voice: v.name, lang: LANG, text: T("cl.sample.text"), params: e ? e.values : undefined });
        say(r.ok ? T("spk.pv.done", r.seconds.toFixed(1), r.wall.toFixed(1)) : r.message, !r.ok);
      });
      const again = el("button", "btn", T("cl.redo"));
      again.type = "button"; again.disabled = !!st.busy;
      again.setAttribute("aria-label", T("cl.redo.voice", v.name));
      again.onclick = () => { st.redo = v.name; st.pending = null; say(T("cl.redo.hint", v.name)); paint(); ui.file.scrollIntoView({ block: "center" }); ui.file.focus(); };
      const sure = st.confirm === v.name, del = el("button", "btn cl-del", T(sure ? "cl.del.confirm" : "cl.del"));
      del.type = "button"; del.disabled = !!st.busy;
      del.setAttribute("aria-label", T(sure ? "cl.del.confirm" : "cl.del") + " " + v.name);
      del.onclick = () => {
        if (!sure) { st.confirm = v.name; paint(); return; }
        st.confirm = "";
        step("delete", async () => {
          const r = await svc("POST", "/voices/cloned/delete", { name: v.name });
          if (r.ok) { st.voices = r.data.voices; if (st.redo === v.name) st.redo = ""; say(T("cl.deleted", v.name)); } else say(msgOf(r), true);
        });
      };
      acts.append(hear, again, del);
      li.append(name, info, acts);
      ui.voices.append(li);
    }
  }

  /* ---- a new voice, or an old one made again, from a file or the microphone */
  function pick(file) {
    st.pending = file; say(""); paint();
  }
  async function startRec() {
    try {
      const rec = await VoiceRec.start(SAMPLE_MAX_S, () => stopRec());
      if (!rec) { say(T("cl.e.mic"), true); return; }
      st.rec = rec; say(T("cl.rec.on")); paint();
    } catch (e) { say(T("cl.e.mic"), true); }
  }
  function stopRec() {
    const r = st.rec;
    if (!r) return;
    st.rec = null;
    const file = r.stop(SAMPLE_MIN_S);
    if (!file) { say(T("cl.e.short", SAMPLE_MIN_S), true); paint(); return; }
    pick(file);
  }
  function make() {
    const name = (st.redo || ui.name.value).trim();
    if (!name || !st.pending) { say(T("cl.e.name"), true); return; }
    const redo = !!st.redo;
    step("clone", async () => {
      say(T("cl.cloning"));
      const fields = { name };
      const words = ui.transcript ? ui.transcript.value.trim() : "";
      if (words) fields.transcript = words;
      const r = await VoiceRec.upload(st.pending, "api/voice/clone-sample", fields);
      if (!r.ok) { say(msgOf(r), true); return; }
      st.voices = r.data.voices || st.voices;
      st.pending = null; st.redo = ""; ui.name.value = ""; if (ui.transcript) ui.transcript.value = ""; ui.file.value = "";
      say(T(redo || r.data.replaced ? "cl.replaced" : "cl.saved.voice", name));
    });
  }

  function samplePanel(engine) {
    const box = el("div", "cl-panel"), engineName = T("cl.name." + engine);
    box.append(el("h4", "cl-sub", T("cl.samples.title", engineName)), el("p", "vt-help", T("cl.samples.help", SAMPLE_MIN_S, SAMPLE_MAX_S)));
    ui.voices = el("ul", "cl-voices");
    ui.voices.setAttribute("aria-label", T("cl.samples.title", engineName));
    box.append(ui.voices);
    const form = el("div", "cl-form");
    form.append(el("h4", "cl-sub", T("cl.form.title")));
    ui.formTitle = form.firstChild;
    const nf = el("div", "vt-field"), nl = el("label", "", T("cl.name")), name = el("input");
    name.type = "text"; name.id = "cl-name"; name.maxLength = 64; name.autocomplete = "off"; name.placeholder = T("cl.name.ph"); nl.htmlFor = name.id;
    nf.append(nl, name);
    const ff = el("div", "vt-field"), fl = el("label", "", T("cl.file")), file = el("input");
    file.type = "file"; file.id = "cl-file"; file.accept = ".wav,.mp3,.flac,.ogg,audio/wav,audio/mpeg,audio/flac,audio/ogg"; fl.htmlFor = file.id;
    file.onchange = () => { if (file.files && file.files[0]) pick(file.files[0]); };
    ff.append(fl, file);
    const rec = el("button", "btn", T("cl.rec.start"));
    rec.type = "button"; rec.onclick = () => st.rec ? stopRec() : startRec();
    ui.name = name; ui.file = file; ui.rec = rec;
    ui.picked = el("p", "vt-help");
    form.append(nf, ff, rec, ui.picked);
    ui.transcript = null;
    if (engine === "qwen3tts") {
      const tf = el("div", "vt-field"), tl = el("label", "", T("cl.transcript")), tx = el("textarea");
      tx.id = "cl-transcript"; tx.rows = 2; tx.maxLength = 2000; tl.htmlFor = tx.id;
      tf.append(tl, tx, el("p", "vt-help", T("cl.transcript.help")));
      ui.transcript = tx; form.append(tf);
    }
    const go = el("button", "btn primary", T("cl.go")), cancel = el("button", "btn", T("cl.cancel"));
    go.type = "button"; go.onclick = make;
    cancel.type = "button"; cancel.onclick = () => { st.redo = ""; st.pending = null; ui.file.value = ""; say(""); paint(); };
    ui.go = go; ui.cancel = cancel;
    const row = el("div", "cl-row");
    row.append(go, cancel);
    form.append(row);
    box.append(form);
    box.append(sampleSettings(engine));
    return box;
  }
  /* how the engine reads a sample (the settings of scope "clone", kept like the reading ones): shown when the engine has some */
  function sampleSettings(engine) {
    const holder = el("div", "cl-read");
    if (!window.VoiceSpeech) return holder;
    window.VoiceSpeech.load(ui.api).then(() => {
      const entry = window.VoiceSpeech.entryOf(engine);
      if (!entry || !entry.specs.some(s => s.scope === "clone") || !holder.isConnected) return;
      holder.append(el("h4", "cl-sub", T("spk.samples.title")), el("p", "vt-help", T("spk.samples.help")),
        window.VoiceSpeech.fields(ui.api, entry, "clone", bad => say(bad || T("spk.saved"), !!bad)));
    });
    return holder;
  }
  function paintForm() {
    if (!ui.go) return;
    const redo = !!st.redo, working = !!st.busy;
    ui.name.value = redo ? st.redo : ui.name.value;
    ui.name.disabled = redo || working;
    ui.formTitle.textContent = redo ? T("cl.redo.title", st.redo) : T("cl.form.title");
    ui.go.textContent = T(redo ? "cl.go.redo" : "cl.go");
    ui.go.disabled = working || !st.pending || !(redo || ui.name.value.trim());
    ui.cancel.hidden = !(redo || st.pending);
    ui.file.disabled = working;
    ui.rec.disabled = working && !st.rec;
    ui.rec.textContent = T(st.rec ? "cl.rec.stop" : "cl.rec.start");
    ui.rec.setAttribute("aria-pressed", st.rec ? "true" : "false");
    ui.picked.textContent = st.pending ? T("cl.picked", st.pending.name || "", sizeOf(st.pending.size || 0)) : "";
    if (ui.box) ui.box.setAttribute("aria-busy", working ? "true" : "false");
  }

  /* ---- the panel of the chosen engine */
  function mountPanel() {
    st.engine = state ? state.engine : "";
    st.pending = null; st.redo = ""; st.confirm = "";
    ui.voices = ui.name = ui.file = ui.rec = ui.go = ui.cancel = ui.picked = ui.transcript = ui.formTitle = null;
    ui.panel.replaceChildren();
    if (!state) return;
    if (state.engine === "zonos3" || state.engine === "zonos3full") {
      if (window.VoiceZonos) ui.panel.append(window.VoiceZonos.settingsCard(ui.api, state.engine));
      return;
    }
    if (!SAMPLE_ENGINES.includes(state.engine)) return;
    ui.panel.append(samplePanel(state.engine));
    st.voices = null;
    loadVoices();
  }
  function paint() {
    if (ui.select) {
      ui.select.disabled = busy || !state || !!st.busy;
      if (state) { ui.select.value = state.engine; ui.about.textContent = T("cl.about." + state.engine); }
    }
    paintVoices();
    paintForm();
    paintNote();
  }

  function build(api) {
    const box = el("section", "vt-card cl-card"), h = el("h3", "vt-h", T("cl.title"));
    h.id = "cl-h"; box.setAttribute("aria-labelledby", h.id);
    const field = el("div", "cl-field"), label = el("label", "", T("cl.engine")), select = el("select");
    label.htmlFor = "cl-engine"; select.id = "cl-engine";
    for (const id of ["xtts", "qwen3tts", "zonos3", "zonos3full"]) { const o = el("option", "", T("cl.name." + id)); o.value = id; select.append(o); }
    select.onchange = () => save(select.value);
    const about = el("p", "vt-help"); about.id = "cl-about"; select.setAttribute("aria-describedby", about.id);
    field.append(label, select, about);
    const status = el("p", "vt-note"); status.id = "cl-note"; status.hidden = true;
    const panel = el("div", "cl-engine-panel"); panel.id = "cl-panel";
    box.append(h, el("p", "vt-help", T("cl.intro")), field, status, panel);
    Object.assign(ui, { api, box, select, about, note: status, panel });
    return box;
  }

  function settingsCard(api) {
    const box = build(api);
    paint();
    api("GET", "api/voice/clone-engine").then(r => {
      if (r.ok) { state = r.data; mountPanel(); } else note = { text: msgOf(r), bad: true };
      paint();
    });
    return box;
  }

  window.VoiceClone = { settingsCard };
})();

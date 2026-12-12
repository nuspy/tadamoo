"use strict";
/* The ZONOS3-Mini card of Voice and avatar > Voice conversation: the engine's settings (GET and POST api/voice/zonos3: the audio decoder, the
   model's speaking rate as a factor of each voice's natural one, a speed-up of the audio on top, how a voice is cloned), its voices (heard,
   the person's removed), a voice designed with the bundle's controls and a voice cloned from a file or the microphone, each heard as a draft
   before it is saved under a name. The voice service does the work (POST api/voice/service/call with /zonos3/...; the clip goes to
   api/voice/zonos3/clone, relayed unread). voicetab.js puts the card under the words card. Nothing the service says goes into HTML. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const msgOf = r => {
    const d = r.data || {}, e = d.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || d.message || (r.status === 0 ? T("zs.e.offline") : `HTTP ${r.status}`);
  };
  const LANGS = ["it", "hu", "en", "de", "fr", "es"];
  const CLIP_MAX_S = 60, CLIP_MIN_S = 3;

  const st = { settings: null, studio: null, busy: "", note: { text: "", bad: false }, design: {}, base: "", designDraft: "", designKey: "",
               cloneDraft: "", cloneSeconds: 0, rec: null, confirm: "" };
  const ui = {};

  /* ---- talking to the server */
  const svc = (method, path, body) => ui.api("POST", "api/voice/service/call", body === undefined ? { method, path } : { method, path, body });
  function say(text, bad) { st.note = { text, bad: !!bad }; paintNote(); }
  async function step(name, fn) {
    st.busy = name; say(""); paint();
    try { return await fn(); } finally { st.busy = ""; paint(); }
  }
  function play(r) {
    if (!r.ok || !r.data.audio_b64) { say(msgOf(r), true); return; }
    try { new Audio("data:audio/wav;base64," + r.data.audio_b64).play(); } catch (e) { say(T("zs.e.play"), true); }
  }
  const sample = () => ({ text: ui.text.value.trim() || T("zs.text.default"), lang: ui.lang.value });
  const preview = (voice, style) => svc("POST", "/zonos3/preview", { voice, ...sample(), ...(style ? { style } : {}) });

  async function load() {
    const [s, studio] = await Promise.all([ui.api("GET", "api/voice/zonos3"), svc("GET", "/zonos3/studio")]);
    if (s.ok) st.settings = s.data; else say(msgOf(s), true);
    if (studio.ok) { st.studio = studio.data; if (!st.base && studio.data.voices.length) st.base = pickBase(studio.data.voices); }
    else say(msgOf(studio), true);
    build(); paint();
  }
  function pickBase(voices) {
    const it = voices.find(v => v.lang === "it" && !v.own);
    return (it || voices[0]).voice;
  }

  /* ---- settings */
  async function saveSetting(key, value) {
    const r = await ui.api("POST", "api/voice/zonos3", { [key]: value });
    if (r.ok) { st.settings = r.data; say(T("zs.saved")); } else say(msgOf(r), true);
    paint();
  }
  function settingsBlock() {
    const box = el("div", "zs-block");
    box.append(el("h4", "zs-sub", T("zs.set.title")));
    ui.decoder = select("zs-decoder", T("zs.decoder"), [["light", T("zs.decoder.light")], ["full", T("zs.decoder.full")]], v => saveSetting("decoder", v), box, T("zs.decoder.help"));
    ui.rate = range("zs-rate", T("zs.rate"), 0.7, 1.6, 0.05, v => saveSetting("rate", v), box, T("zs.rate.help"));
    ui.speed = range("zs-speed", T("zs.speed"), 0.7, 1.5, 0.05, v => saveSetting("speed", v), box, T("zs.speed.help"));
    ui.clone = select("zs-clone", T("zs.clone.mode"), [["embedding", T("zs.clone.embedding")], ["reference", T("zs.clone.reference")]], v => saveSetting("clone", v), box, T("zs.clone.help"));
    return box;
  }
  function select(id, label, options, onChange, box, help) {
    const f = el("div", "vt-field"), lab = el("label", "", label), s = el("select");
    s.id = id; lab.htmlFor = id;
    for (const [v, text] of options) { const o = el("option", "", text); o.value = v; s.append(o); }
    s.onchange = () => onChange(s.value);
    f.append(lab, s);
    if (help) f.append(el("p", "vt-help", help));
    box.append(f);
    return s;
  }
  function range(id, label, min, max, stepv, onChange, box, help) {
    const f = el("div", "vt-field zs-range"), lab = el("label", "", label), row = el("div", "zs-range-row"), r = el("input"), out = el("output", "zs-out");
    r.type = "range"; r.min = min; r.max = max; r.step = stepv; r.id = id; lab.htmlFor = id; out.htmlFor = id;
    r.oninput = () => { out.textContent = pct(Number(r.value)); };
    r.onchange = () => onChange(Number(r.value));
    row.append(r, out);
    f.append(lab, row);
    if (help) f.append(el("p", "vt-help", help));
    box.append(f);
    r.out = out;
    return r;
  }
  const pct = v => (v >= 1 ? "+" : "−") + Math.round(Math.abs(v - 1) * 100) + "%";

  /* ---- the voices */
  function voiceLabel(v) {
    if (v.own) return T(v.language === "disegnata" ? "zs.kind.design" : "zs.kind.clone");
    return [v.lang && v.lang.toUpperCase(), v.gender === "f" ? T("zs.f") : v.gender === "m" ? T("zs.m") : "", v.style].filter(Boolean).join(" · ");
  }
  function voicesBlock() {
    const box = el("div", "zs-block");
    box.append(el("h4", "zs-sub", T("zs.voices.title")), el("p", "vt-help", T("zs.voices.help")));
    ui.voices = el("ul", "zs-voices");
    ui.voices.setAttribute("aria-label", T("zs.voices.title"));
    box.append(ui.voices);
    return box;
  }
  function paintVoices() {
    ui.voices.replaceChildren();
    for (const v of (st.studio && st.studio.voices) || []) {
      const li = el("li", "zs-voice"), name = el("span", "zs-vname", v.voice), info = el("span", "zs-vinfo", voiceLabel(v)), acts = el("span", "zs-acts");
      const hear = el("button", "btn", T("zs.hear"));
      hear.type = "button"; hear.disabled = !!st.busy;
      hear.setAttribute("aria-label", T("zs.hear.voice", v.voice));
      hear.onclick = () => step("hear", async () => play(await preview(v.voice)));
      acts.append(hear);
      if (v.own) {
        const del = el("button", "btn zs-del", st.confirm === v.voice ? T("zs.del.confirm") : T("zs.del"));
        del.type = "button"; del.disabled = !!st.busy;
        del.setAttribute("aria-label", (st.confirm === v.voice ? T("zs.del.confirm") : T("zs.del")) + " " + v.voice);
        del.onclick = () => {
          if (st.confirm !== v.voice) { st.confirm = v.voice; paint(); return; }
          st.confirm = "";
          step("delete", async () => {
            const r = await svc("POST", "/zonos3/voices/delete", { name: v.voice });
            if (r.ok) { st.studio.voices = r.data.voices; say(T("zs.deleted", v.voice)); } else say(msgOf(r), true);
          });
        };
        acts.append(del);
      }
      li.append(name, info, acts);
      ui.voices.append(li);
    }
  }

  /* ---- design */
  function designBlock() {
    const box = el("div", "zs-block");
    box.append(el("h4", "zs-sub", T("zs.design.title")), el("p", "vt-help", T("zs.design.help")));
    const f = el("div", "vt-field"), lab = el("label", "", T("zs.base")), s = el("select");
    s.id = "zs-base"; lab.htmlFor = s.id;
    s.onchange = () => { st.base = s.value; st.designDraft = ""; };
    f.append(lab, s);
    ui.base = s;
    box.append(f);
    const groups = (st.studio && st.studio.groups) || [];
    ui.sliders = {};
    for (const g of groups) {
      const fs = el("fieldset", "zs-group"), lg = el("legend", "", T("zs.g." + g));
      fs.append(lg);
      for (const c of st.studio.controls.filter(x => x.group === g)) {
        const id = "zs-c-" + c.id, row = el("div", "zs-ctl"), lab2 = el("label", "", T("zs.c." + c.id)), r = el("input"), out = el("output", "zs-out", "0");
        r.type = "range"; r.id = id; lab2.htmlFor = id; out.htmlFor = id;
        r.min = c.safe[0]; r.max = c.safe[1]; r.step = 0.5; r.value = 0;
        r.oninput = () => { out.textContent = r.value; st.design[c.id] = Number(r.value); if (!st.design[c.id]) delete st.design[c.id]; };
        const ends = el("span", "zs-poles", c.poles ? T("zs.p." + c.poles[0]) + " ↔ " + T("zs.p." + c.poles[1]) : "");
        row.append(lab2, r, out, ends);
        if (c.raw) row.title = T("zs.raw");
        fs.append(row);
        ui.sliders[c.id] = r;
      }
      box.append(fs);
    }
    const acts = el("div", "zs-row"), hear = el("button", "btn primary", T("zs.hear")), reset = el("button", "btn", T("zs.reset"));
    hear.type = reset.type = "button";
    hear.onclick = () => step("design", async () => { const d = await designDraft(); if (d) play(await preview(d)); });
    reset.onclick = () => { st.design = {}; for (const r of Object.values(ui.sliders)) { r.value = 0; r.dispatchEvent(new Event("input")); } st.designDraft = ""; };
    acts.append(hear, reset);
    ui.designHear = hear;
    box.append(acts, el("p", "vt-help", T("zs.raw")), saveRow("design"));
    return box;
  }
  async function designDraft() {
    const key = JSON.stringify([st.base, st.design]);
    if (st.designDraft && st.designKey === key) return st.designDraft;
    const r = await svc("POST", "/zonos3/design", { base: st.base, controls: st.design, lang: ui.lang.value });
    if (!r.ok) { say(msgOf(r), true); return ""; }
    st.designDraft = r.data.draft; st.designKey = key;
    return st.designDraft;
  }

  /* ---- clone */
  function cloneBlock() {
    const box = el("div", "zs-block");
    box.append(el("h4", "zs-sub", T("zs.clone.title")), el("p", "vt-help", T("zs.clone.help2", CLIP_MIN_S, CLIP_MAX_S)));
    const f = el("div", "vt-field"), lab = el("label", "", T("zs.file")), input = el("input");
    input.type = "file"; input.accept = ".wav,.flac,.ogg,audio/wav,audio/flac,audio/ogg"; input.id = "zs-file"; lab.htmlFor = input.id;
    input.onchange = () => { if (input.files && input.files[0]) cloneFrom(input.files[0]); input.value = ""; };
    f.append(lab, input);
    const rec = el("button", "btn", T("zs.rec.start"));
    rec.type = "button";
    rec.onclick = () => st.rec ? stopRec() : startRec();
    ui.rec = rec; ui.file = input;
    const hear = el("button", "btn primary", T("zs.hear"));
    hear.type = "button";
    hear.onclick = () => step("hear", async () => play(await preview(st.cloneDraft)));
    ui.cloneHear = hear;
    ui.cloneState = el("p", "vt-help");
    const row = el("div", "zs-row");
    row.append(rec, hear);
    box.append(f, row, ui.cloneState, saveRow("clone"));
    return box;
  }
  function cloneFrom(blob) {
    return step("clone", async () => {
      const mode = (st.settings && st.settings.clone) || "embedding", lang = ui.lang.value;
      say(T(mode === "reference" ? "zs.cloning.reference" : "zs.cloning"));
      const r = await upload(blob, `api/voice/zonos3/clone?mode=${encodeURIComponent(mode)}&lang=${encodeURIComponent(lang)}`);
      if (!r.ok) { say(msgOf(r), true); return; }
      st.cloneDraft = r.data.draft; st.cloneSeconds = r.data.seconds;
      say(T("zs.cloned", r.data.seconds));
      play(await preview(st.cloneDraft));
    });
  }
  function upload(blob, url) {
    return new Promise(resolve => {
      const x = new XMLHttpRequest(), form = new FormData();
      form.append("file", blob, blob.name || "clip.wav");
      x.open("POST", url);
      const h = authHeaders();
      Object.keys(h).forEach(k => x.setRequestHeader(k, h[k]));
      x.onload = () => { let data = {}; try { data = JSON.parse(x.responseText); } catch (e) { /* no body */ } resolve({ ok: x.status >= 200 && x.status < 300, status: x.status, data }); };
      x.onerror = () => resolve({ ok: false, status: 0, data: {} });
      x.send(form);
    });
  }
  async function startRec() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !AC) { say(T("zs.e.mic"), true); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const ctx = new AC(), src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1), chunks = [];
      proc.onaudioprocess = e => {
        chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
        if (chunks.length * 4096 / ctx.sampleRate >= CLIP_MAX_S) stopRec();
      };
      src.connect(proc); proc.connect(ctx.destination);
      st.rec = { stream, ctx, proc, chunks, t0: Date.now() };
      say(T("zs.rec.on")); paint();
    } catch (e) { say(T("zs.e.mic"), true); }
  }
  function stopRec() {
    const r = st.rec;
    if (!r) return;
    st.rec = null;
    try { r.proc.disconnect(); r.stream.getTracks().forEach(t => t.stop()); } catch (e) { /* already stopped */ }
    const rate = r.ctx.sampleRate;
    r.ctx.close();
    const n = r.chunks.reduce((a, c) => a + c.length, 0), all = new Float32Array(n);
    let o = 0;
    for (const c of r.chunks) { all.set(c, o); o += c.length; }
    if (n / rate < CLIP_MIN_S) { say(T("zs.e.short", CLIP_MIN_S), true); paint(); return; }
    cloneFrom(new File([wav(all, rate)], "microphone.wav", { type: "audio/wav" }));
  }
  function wav(x, rate) {
    const buf = new ArrayBuffer(44 + x.length * 2), v = new DataView(buf), w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + x.length * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
    v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, "data"); v.setUint32(40, x.length * 2, true);
    for (let i = 0; i < x.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x[i])) * 32767, true);
    return buf;
  }

  /* ---- saving a draft */
  function saveRow(kind) {
    const f = el("div", "vt-field"), lab = el("label", "", T("zs.name")), row = el("div", "zs-row"), input = el("input"), btn = el("button", "btn primary", T("zs.save"));
    input.type = "text"; input.id = "zs-name-" + kind; input.maxLength = 40; input.autocomplete = "off"; lab.htmlFor = input.id;
    input.placeholder = T("zs.name.ph");
    btn.type = "button";
    btn.onclick = () => step("save", async () => {
      const draft = kind === "design" ? await designDraft() : st.cloneDraft, name = input.value.trim();
      if (!draft || !name) { say(T("zs.e.name"), true); return; }
      const r = await svc("POST", "/zonos3/voices", { draft, name });
      if (!r.ok) { say(msgOf(r), true); return; }
      st.studio.voices = r.data.voices;
      if (kind === "design") st.designDraft = ""; else st.cloneDraft = "";
      input.value = "";
      say(T("zs.saved.voice", r.data.voice.name));
    });
    input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); btn.click(); } };
    row.append(input, btn);
    f.append(lab, row);
    ui["save_" + kind] = btn;
    return f;
  }

  /* ---- the card */
  function build() {
    const s = st.studio;
    ui.body.replaceChildren();
    if (!s) return;
    if (!s.installed) { ui.body.append(el("p", "vt-note", T("zs.missing"))); return; }
    const sampleRow = el("div", "zs-row zs-sample"), tf = el("div", "vt-field"), tl = el("label", "", T("zs.text")), text = el("input");
    text.type = "text"; text.id = "zs-text"; text.maxLength = 400; text.value = T("zs.text.default"); tl.htmlFor = text.id;
    tf.append(tl, text);
    const lf = el("div", "vt-field"), ll = el("label", "", T("zs.lang")), lang = el("select");
    lang.id = "zs-lang"; ll.htmlFor = lang.id;
    for (const l of LANGS) { const o = el("option", "", T("zs.lang." + l)); o.value = l; lang.append(o); }
    lang.value = LANG === "it" ? "it" : "en";
    lf.append(ll, lang);
    sampleRow.append(tf, lf);
    ui.text = text; ui.lang = lang;
    ui.body.append(settingsBlock(), sampleRow, voicesBlock(), designBlock(), cloneBlock());
  }
  function paint() {
    if (!ui.body) return;
    const s = st.settings, busy = !!st.busy;
    if (s && ui.decoder) {
      ui.decoder.value = s.decoder; ui.clone.value = s.clone;
      ui.rate.value = s.rate; ui.rate.out.textContent = pct(s.rate);
      ui.speed.value = s.speed; ui.speed.out.textContent = pct(s.speed);
      const dec = (st.studio && st.studio.decoders) || {}, cl = (st.studio && st.studio.clone) || {};
      [...ui.decoder.options].forEach(o => { o.disabled = dec[o.value] === false; });
      [...ui.clone.options].forEach(o => { o.disabled = cl[o.value] === false; });
    }
    if (ui.voices) paintVoices();
    if (ui.base && st.studio) {
      const keep = st.base;
      ui.base.replaceChildren(...st.studio.voices.map(v => { const o = el("option", "", v.voice + (voiceLabel(v) ? " — " + voiceLabel(v) : "")); o.value = v.voice; return o; }));
      ui.base.value = keep;
    }
    for (const b of [ui.designHear, ui.save_design, ui.save_clone, ui.file]) if (b) b.disabled = busy;
    if (ui.rec) { ui.rec.disabled = busy && !st.rec; ui.rec.textContent = T(st.rec ? "zs.rec.stop" : "zs.rec.start"); ui.rec.setAttribute("aria-pressed", st.rec ? "true" : "false"); }
    if (ui.cloneHear) ui.cloneHear.disabled = busy || !st.cloneDraft;
    if (ui.save_clone) ui.save_clone.disabled = busy || !st.cloneDraft;
    if (ui.cloneState) ui.cloneState.textContent = st.cloneDraft ? T("zs.cloned", st.cloneSeconds) : "";
    if (ui.box) ui.box.setAttribute("aria-busy", busy ? "true" : "false");
  }
  function paintNote() {
    if (!ui.note) return;
    ui.note.textContent = st.note.text; ui.note.hidden = !st.note.text; ui.note.dataset.bad = st.note.bad ? "1" : "0";
    ui.note.setAttribute("role", st.note.bad ? "alert" : "status");
  }

  function settingsCard(api) {
    const box = el("section", "vt-card zs-card"), h = el("h3", "vt-h", T("zs.title"));
    h.id = "zs-h"; box.setAttribute("aria-labelledby", h.id);
    ui.api = api; ui.box = box; ui.body = el("div", "zs-body"); ui.note = el("p", "vt-note");
    ui.note.hidden = true;
    box.append(h, el("p", "vt-help", T("zs.intro")), ui.note, ui.body);
    load();
    return box;
  }

  window.VoiceZonos = { settingsCard };
})();

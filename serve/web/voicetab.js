"use strict";
/* The Voice and avatar tab, pages under the strip (subtabs.js): Try it (Hold to talk, Speak a test sentence, the last exchange, the voice
   service's own up/down state - read only: it is chosen and loaded in Models > Voice Service), Links (which personality answers and with which
   voice, the Chat reader's voice, the avatar's engine for each screen), Avatar (voiceavatar.js live: the avatars, the creation of a new one),
   Meetings (voicemeet.js live) and Phone calls (telephony.js live). How the voice works is configured in Settings > Voice, which this script
   also paints (svRoot): the conversation, the wake phrase, the archives, barge-in, meetings, the avatar's output and acceleration, the spoken
   language, the person's words and ZONOS3-Mini; the permission level is only shown, it is set in Settings > Permissions. The microphone and
   the speakers are the PC's, and the voice service owns them; the page only asks the server, which forwards a fixed list of requests
   (serve/voice_proxy.py). Everything the server says enters the page as text. */
(function () {
  // Voice and avatar > Links (setRoot): which personality answers and with which voice, the Chat reader's voice, the avatar's engine per screen.
  // Settings > Voice (svRoot): how the voice works. Its loading (model, device, memory, start and stop) is Models > Voice Service.
  const root = document.getElementById("vt-root"), setRoot = document.getElementById("vb-root"), svRoot = document.getElementById("sv-root");
  const avatarRoot = document.getElementById("va-root"), meetRoot = document.getElementById("vm-root");
  if (!root) return;

  const POLL_MS = 2500;
  const MODES = ["direct", "harness", "auto"];
  let B = null, L = null, personas = [], personasOk = false, timer = 0, loadFailed = "";
  let live = { up: false, reason: "", fns: null, state: null };
  let talk = { down: false, starting: false, active: false, msg: "", bad: false }, say = { busy: false, msg: "", bad: false };
  let sayText = "", talkSig = "", brainMsg = { text: "", bad: false }, levelMsg = "";
  let voiceConfirm = { busy: false, msg: "", bad: false, pick: "" }, contactsCache = null;

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };
  const errText = r => r.status === 0 ? T("vt.e.offline") : (r.data && r.data.error && (LANG === "it" && r.data.error.message_it ? r.data.error.message_it : r.data.error.message)) || `HTTP ${r.status}`;
  const active = () => document.body.dataset.view === "voice" && !document.getElementById("view-voice").hidden;
  const settingsShown = () => document.body.dataset.view === "settings" && svRoot && !svRoot.closest("section").hidden;

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const svc = (method, path, body) => api("POST", "api/voice/service/call", { method, path, ...(body ? { body } : {}) });

  /* ---- the skeleton: the cards, each repainted on its own; the avatar's and the meetings' have a page each ---- */
  const parts = {};
  function card(id, host) {
    const key = { talk: "vt.talk", last: "vt.last", service: "vt.service", avatar: "vt.avatar", meetings: "vt.meetings" }[id];
    const s = el("section", "vt-card"), h = el("h3", "vt-h", T(key));
    h.id = "vt-h-" + id; s.id = "vt-card-" + id; s.setAttribute("aria-labelledby", h.id);
    s.append(h);
    parts[id] = { s, h };
    host.append(s);
    return s;
  }
  function livePage(host, id) {                                         // the live card; its settings are in Settings > Voice
    if (!host) return null;
    const col = el("div", "vt-col vt-col-avatar");
    host.replaceChildren(col);
    card(id, col);
    return parts[id].s;
  }
  function build() {
    root.replaceChildren();
    root.append(el("p", "vt-intro", T("vt.intro")));
    const status = el("p", "sr"); status.id = "vt-live"; status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite");
    root.append(status);
    // two columns while there is room: talk+last (try it and what came of it), the service's state
    const grid = el("div", "vt-grid");
    for (const ids of [["talk", "last"], ["service"]]) {
      const col = el("div", "vt-col");
      ids.forEach(id => card(id, col));
      grid.append(col);
    }
    root.append(grid);
    const avatar = livePage(avatarRoot, "avatar"), meetings = livePage(meetRoot, "meetings");
    if (window.VoiceAvatar && avatar) window.VoiceAvatar.mount(avatar, avatarCtx);
    if (window.VoiceMeet && meetings) window.VoiceMeet.mount(meetings, avatarCtx);
  }
  const body = id => { const h = parts[id].h; while (h.nextSibling) h.nextSibling.remove(); return parts[id].s; };
  const chip = (text, cls) => el("span", "vt-chip " + (cls || ""), text);
  const note = (text, bad) => { const n = el("p", "vt-note", text); n.setAttribute("role", bad ? "alert" : "status"); n.dataset.bad = bad ? "1" : ""; n.hidden = !text; return n; };
  const openModels = () => { view("loader"); const s = document.getElementById("sub-voicesvc"); if (s) s.click(); };
  const avatarCtx = {
    live: () => live, personas: () => personas, persona: () => (B ? B.persona : ""), svc, api, openModels,
    reloadPersonas: async () => { const p = await api("GET", "api/personas"); personasOk = p.ok; personas = p.ok ? (p.data.personas || []) : []; paintSettings(); }
  };

  /* ---- the service, in one line: up or down, and where the full picture is ---- */
  function paintService() {
    const s = body("service"), row = el("div", "vt-chips");
    row.append(chip(live.up ? T("vt.service.up") : T("vt.service.down"), live.up ? "vt-ok" : "vt-off"));
    s.append(row);
    if (!live.up && live.reason) s.append(note(live.reason, true));
    if (live.up && live.state && live.state.overlay && live.state.overlay.available === false) s.append(note(T("vt.overlay.off"), true));
    s.append(btn(T("vt.fn.open"), "ghost", openModels, "vt-open-models"));
  }

  /* ---- who answers ---- */
  function modePick() {
    const set = el("fieldset", "vt-seg");
    set.append(el("legend", "vt-legend", T("vt.mode.legend")));
    for (const m of MODES) {
      const lab = el("label", "vt-opt"), input = el("input"), txt = el("span", "vt-opt-t");
      input.type = "radio"; input.name = "vb-mode"; input.value = m; input.id = "vb-mode-" + m; input.checked = B.mode === m;
      input.onchange = () => saveBrain({ mode: m });
      txt.append(el("b", "", T("vt.mode." + m)), el("span", "vt-opt-d", T("vt.mode." + m + ".d")));
      lab.append(input, txt);
      set.append(lab);
    }
    return set;
  }
  function personaPick() {
    const row = el("div", "vt-field"), lab = el("label", "", T("vt.persona")), sel = el("select");
    lab.htmlFor = sel.id = "vb-persona";
    const none = el("option", "", T("vt.persona.none"));
    none.value = "";
    sel.append(none);
    personas.forEach(p => { const o = el("option", "", p.name || p.slug); o.value = p.slug; sel.append(o); });
    if (B.persona && !personas.some(p => p.slug === B.persona)) { const o = el("option", "", T("vt.persona.missing", B.persona)); o.value = B.persona; sel.append(o); }
    sel.value = B.persona;
    sel.onchange = () => saveBrain({ persona: sel.value });
    row.append(lab, sel);
    if (!personasOk) row.append(el("p", "vt-help", T("vt.persona.offline")));
    return row;
  }
  function effortPick() {                                                 // how long the model thinks before a spoken answer, both brains
    const wrap = el("div", "vt-field"), label = el("label", "", T("vt.effort")), s = el("select");
    label.htmlFor = "vb-effort"; s.id = "vb-effort";
    const levels = [["", "vt.effort.default"], ["none", "vt.effort.none"], ["minimal", "vt.effort.minimal"], ["low", "vt.effort.low"], ["medium", "vt.effort.medium"],
                    ["high", "vt.effort.high"], ["xhigh", "vt.effort.xhigh"], ["max", "vt.effort.max"]];
    for (const [lv, key] of levels) {
      const o = el("option", "", T(key)); o.value = lv; o.selected = (B.effort || "") === lv; s.append(o);
    }
    s.onchange = () => saveBrain({ effort: s.value });
    wrap.append(label, s, el("p", "vt-help", T("vt.effort.help")));
    return wrap;
  }
  function permission() {                                                 // set in Settings > Permissions; shown here
    const wrap = el("div", "vt-field");
    wrap.append(el("b", "", T("vt.perm")), el("p", "vt-help", L ? T("pm.now", T("ag.mode." + L.levels.voice)) : (levelMsg || T("vt.loading"))),
      btn(T("pm.change"), "ghost", () => openPage("settings", "permissions"), "vb-perm-open"));
    return wrap;
  }
  async function loadLevels() {
    const r = await api("GET", "api/permission-level");
    if (r.ok) { L = r.data; levelMsg = ""; } else levelMsg = T("lvl.e.load", errText(r));
  }
  function hotkeys() {
    const wrap = el("div", "vt-field"), row = el("label", "vt-check"), input = el("input");
    input.type = "checkbox"; input.id = "vb-hotkeys"; input.checked = !!B.hotkeys;
    input.onchange = () => saveBrain({ hotkeys: input.checked });
    row.append(input, el("span", "", T("vt.hotkeys")));
    wrap.append(row, el("p", "vt-help", T("vt.hotkeys.help")));
    return wrap;
  }
  function seconds(key, id, labelKey, helpKey, lo, hi, dflt) {            // half duplex: a number of seconds of voice.json brain
    const wrap = el("div", "vt-field"), label = el("label", "", T(labelKey)), input = el("input");
    label.htmlFor = "vb-" + id; input.id = "vb-" + id; input.type = "number"; input.min = String(lo); input.max = String(hi); input.step = "0.1"; input.inputMode = "decimal";
    input.value = String(B[key] ?? dflt);
    input.onchange = () => { const v = parseFloat(input.value); if (v >= lo && v <= hi) saveBrain({ [key]: v }); };
    wrap.append(label, input, el("p", "vt-help", T(helpKey)));
    return wrap;
  }
  const turnPause = () => seconds("turn_pause_s", "pause", "vt.pause", "vt.pause.help", 0.8, 5, 1.5);
  const firstPiece = () => seconds("tts_first_s", "first", "vt.first", "vt.first.help", 1, 10, 3);
  const pieceMax = () => seconds("tts_piece_max_s", "piecemax", "vt.piecemax", "vt.piecemax.help", 5, 60, 30);
  async function saveBrain(change) {
    const r = await api("POST", "api/voice/brain", change);
    if (r.ok) { B = r.data; brainMsg = { text: T("vt.saved"), bad: false }; } else brainMsg = { text: errText(r), bad: true };
    paintSettings();
    const keep = change.hotkeys !== undefined ? "-hotkeys" : change.mode ? "-mode-" + change.mode : "";
    const f = keep && document.getElementById("vb" + keep);
    if (f && document.body.contains(f) && !document.activeElement.matches("input, select, button")) f.focus({ preventScroll: true });
  }
  function archivesPick() {
    return window.VoiceArchives.picker({ id: "vb-archives", label: T("va.brain.label"), help: T("va.brain.help"), ids: B.archives || [],
      onSave: async ids => { const r = await api("POST", "api/voice/brain", { archives: ids }); if (r.ok) B = r.data; } });       // no repaint: the checklist keeps its focus
  }
  /* where an archive that asks by voice asks (headphones): kept with the meetings' settings, set here beside the archives */
  let privOut = null;
  function privateOutput() {
    const lab = el("label", "", T("vm.set.private")), input = el("input"), row = el("div", "vt-field");
    input.id = "vb-private-output"; lab.htmlFor = input.id; input.type = "text"; input.maxLength = 80; input.autocomplete = "off";
    input.value = privOut || "";
    input.onchange = async () => { const r = await api("POST", "api/voice/meetings", { private_output: input.value }); if (r.ok) privOut = r.data.private_output || ""; };
    if (privOut === null) {
      privOut = "";
      api("GET", "api/voice/meetings").then(r => { if (r.ok) { privOut = r.data.private_output || ""; if (document.activeElement !== input) input.value = privOut; } });
    }
    row.append(lab, input, el("p", "vt-help", T("vm.set.private.help")));
    return row;
  }
  /* the voice the Chat reads its answers with: kept by this browser, like the reader itself (chatvoice.js) */
  const READER_KEY = "tadamoo.chat.voice", READER_ENGINE_KEY = "tadamoo.chat.voice.engine";      // chatvoice.js reads both
  let readerVoices = null, readerEngine = "";
  function readerCard() {
    const s = el("section", "vt-card"), h = el("h3", "vt-h", T("vt.reader.title")), sel = el("select"), lab = el("label", "", T("vt.reader.voice"));
    h.id = "vt-reader-h"; s.setAttribute("aria-labelledby", h.id);
    sel.id = "vb-reader-voice"; lab.htmlFor = sel.id;
    let now = "", nowEngine = "";
    try { now = localStorage.getItem(READER_KEY) || ""; nowEngine = localStorage.getItem(READER_ENGINE_KEY) || ""; } catch (e) { /* no storage: the default */ }
    sel.append(new Option(T("vt.reader.default"), ""));
    (readerVoices || []).forEach(v => sel.append(new Option(v.lang ? `${v.voice} (${v.lang})` : v.voice, v.voice)));
    // a voice chosen with another engine stays visible, marked: the reader uses the active engine's default voice instead of loading that engine
    const other = now && (nowEngine && readerEngine && nowEngine !== readerEngine || !(readerVoices || []).some(v => v.voice === now));
    if (other) sel.append(new Option(T("vt.reader.other", now, nowEngine || "?"), now));
    sel.value = now;
    sel.onchange = () => {
      try {
        if (sel.value) { localStorage.setItem(READER_KEY, sel.value); localStorage.setItem(READER_ENGINE_KEY, readerEngine); }
        else { localStorage.removeItem(READER_KEY); localStorage.removeItem(READER_ENGINE_KEY); }
      } catch (e) { /* kept for this page only */ }
    };
    const row = el("div", "vt-field");
    row.append(lab, sel);
    s.append(h, el("p", "vt-help", T("vt.reader.help")), ...(readerEngine ? [el("p", "vt-help", T("vt.reader.of", readerEngine))] : []), row,
      ...(readerEngine && window.VoiceSpeech ? [window.VoiceSpeech.link(readerEngine)] : []));
    if (readerVoices === null) {
      readerVoices = [];
      api("GET", "tts/voices").then(r => { if (r.ok && Array.isArray(r.data.voices)) { readerVoices = r.data.voices; readerEngine = r.data.model || ""; paintSettings(); } });
    }
    return s;
  }
  function paintSettings() {
    if (!setRoot && !svRoot) return;
    if (!B) { for (const r of [setRoot, svRoot]) if (r) r.replaceChildren(el("p", "vt-help", loadFailed || T("vt.loading"))); return; }
    if (setRoot) {
      const who = el("section", "vt-card"), h = el("h3", "vt-h", T("vt.link.title"));
      h.id = "vb-h2"; who.setAttribute("aria-labelledby", h.id);
      who.append(h, el("p", "vt-help", T("vt.link.intro")), personaPick(), note(brainMsg.text, brainMsg.bad));
      const grid = el("div", "vt-grid"), left = el("div", "vt-col"), right = el("div", "vt-col");
      left.append(who, readerCard());
      right.append(...(window.VoiceEngines ? [window.VoiceEngines.settingsCard(api)] : []));
      grid.append(left, right);
      setRoot.replaceChildren(grid);
    }
    if (svRoot) {
      const conv = el("section", "vt-card"), h = el("h3", "vt-h", T("vt.set.title"));
      h.id = "sv-h2"; conv.setAttribute("aria-labelledby", h.id);
      conv.append(h, el("p", "vt-help", T("vt.set.intro")), modePick(), effortPick(), permission(), hotkeys(), turnPause(), firstPiece(), pieceMax(), note(brainMsg.text, brainMsg.bad));
      const grid = el("div", "vt-grid"), left = el("div", "vt-col"), right = el("div", "vt-col");
      // the conversation and the wake phrase that opens it are one folder, side by side (cardtabs.js); dictation is in Settings > Shortcuts
      const pair = el("div", "vt-pair");
      pair.dataset.ctGroup = "1"; pair.dataset.ctTitle = T("vt.set.title");
      pair.append(conv, ...(window.VoiceWake ? [window.VoiceWake.settingsCard(api)] : []));
      left.append(pair, ...(window.VoiceArchives ? [archivesPick(), privateOutput()] : []), ...(window.VoiceInterrupt ? [window.VoiceInterrupt.settingsCard(api)] : []),
        ...(window.VoiceMeet ? [window.VoiceMeet.settingsCard(api)] : []), ...(window.VoiceAvatar ? [window.VoiceAvatar.settingsCard(api)] : []),
        ...(window.VoiceEnhance ? [window.VoiceEnhance.settingsCard(api)] : []));
      right.append(...(window.VoiceLanguage ? [window.VoiceLanguage.settingsCard(api, svc)] : []), ...(window.VoiceStt ? [window.VoiceStt.settingsCard(api)] : []), ...(window.VoiceEnv ? [window.VoiceEnv.settingsCard(api)] : []), ...(window.VoiceWords ? [window.VoiceWords.settingsCard(api)] : []),
        ...(window.VoiceSpeech ? [window.VoiceSpeech.settingsCard(api)] : []), ...(window.VoiceClone ? [window.VoiceClone.settingsCard(api)] : []));
      grid.append(left, right);
      svRoot.replaceChildren(grid);
    }
  }

  /* ---- try it ---- */
  function why() {
    if (!live.up) return T("vt.off.service", live.reason || T("vt.service.down"));
    const missing = ["stt", "tts"].filter(f => !(live.fns && live.fns[f] && live.fns[f].state === "loaded"));
    return missing.length ? T("vt.off.fns", missing.map(f => T("vt.fn." + f)).join(", ")) : "";
  }
  const sessionOf = () => (live.state && live.state.session) || {};
  const voiceOf = () => (live.state && live.state.voice) || { active: false };
  const sigOf = () => JSON.stringify([why(), sessionOf().active, sessionOf().phase, sessionOf().brain, voiceOf(), talk, say, voiceConfirm]);
  function paintTalk() {
    talkSig = sigOf();
    const s = body("talk"), reason = why(), sess = sessionOf();
    const label = talk.active ? T("vt.talk.holding") : talk.starting ? T("vt.talk.starting") : T("vt.talk.hold");
    const hold = btn(label, "primary vt-hold", () => { /* the press and the release below decide */ }, "vt-hold");
    hold.disabled = !!reason;
    hold.setAttribute("aria-pressed", String(talk.active || talk.starting));
    hold.oncontextmenu = e => e.preventDefault();
    hold.onpointerdown = e => { if (hold.disabled) return; e.preventDefault(); if (hold.setPointerCapture && e.pointerId != null) hold.setPointerCapture(e.pointerId); press(); };
    hold.onpointerup = hold.onpointercancel = () => release();
    hold.onkeydown = e => { if ((e.key === " " || e.key === "Enter") && !e.repeat && !hold.disabled) { e.preventDefault(); press(); } };
    hold.onkeyup = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); release(); } };
    s.append(el("p", "vt-help", T("vt.talk.mic")), hold);
    if (reason) s.append(note(reason, true));
    if (sess.active) {
      const row = el("div", "vt-chips");
      row.append(chip(T("vt.sess.on", T("vt.mode." + (sess.brain || "direct")), T("vt.phase." + (sess.phase || "idle"))), "vt-ok"), btn(T("vt.talk.stop"), "ghost", stopSession, "vt-stop"));
      s.append(row);
      s.append(voiceBox());
    }
    s.append(note(talk.msg, talk.bad));
    const f = el("div", "vt-field"), lab = el("label", "", T("vt.say.label")), input = el("input");
    input.type = "text"; input.id = "vt-say"; input.value = sayText; input.maxLength = 300; input.autocomplete = "off"; lab.htmlFor = "vt-say";
    const go = btn(say.busy ? T("vt.say.busy") : T("vt.say.button"), "", speak, "vt-say-go");
    go.disabled = !!reason || say.busy || !sayText.trim();
    input.oninput = () => { sayText = input.value; go.disabled = !!why() || say.busy || !sayText.trim(); };
    f.append(lab, input);
    s.append(f, go, note(say.msg, say.bad));
  }
  function voiceBox() {
    const v = voiceOf(), box = el("div", "vt-voice");
    const id = v.identity;
    if (id) box.append(chip(T(id.confident ? "vt.voice.match" : "vt.voice.maybe", id.name), id.confident ? "vt-ok" : ""));
    else box.append(el("p", "vt-help", T("vt.voice.none")));
    const row = el("div", "vt-chips vt-voice-row");
    const sel = document.createElement("select");
    sel.append(new Option(T("vt.voice.pick"), ""));
    if (contactsCache) for (const c of contactsCache) sel.append(new Option(c.name, c.id));
    sel.value = voiceConfirm.pick;
    sel.disabled = !contactsCache || voiceConfirm.busy;
    sel.onchange = () => { voiceConfirm.pick = sel.value; };
    const go = btn(voiceConfirm.busy ? T("vt.voice.confirm.busy") : T("vt.voice.confirm.button"), "", confirmVoice, "vt-voice-go");
    go.disabled = voiceConfirm.busy || !voiceConfirm.pick;
    row.append(sel, go);
    box.append(row, note(voiceConfirm.msg, voiceConfirm.bad));
    if (contactsCache === null) loadContactsCache();
    return box;
  }
  async function loadContactsCache() {
    contactsCache = [];
    const r = await api("GET", "api/contacts");
    if (r.ok && Array.isArray(r.data.contacts)) contactsCache = r.data.contacts;
    paintTalk();
  }
  async function confirmVoice() {
    if (!voiceConfirm.pick) return;
    voiceConfirm = { ...voiceConfirm, busy: true, msg: "", bad: false };
    paintTalk();
    const r = await svc("POST", "/brain/voice/confirm", { contact_id: voiceConfirm.pick });
    voiceConfirm = { pick: "", busy: false, msg: r.ok ? T("vt.voice.confirm.done") : errText(r), bad: !r.ok };
    paintTalk();
  }
  async function press() {
    if (talk.down) return;
    talk = { ...talk, down: true, starting: true, msg: "", bad: false };
    paintTalk();
    const r = await svc("POST", "/session/start", { mode: "half" });
    talk.starting = false;
    if (r.ok) talk.active = true; else { talk.msg = r.data && r.data.error && r.data.error.code === "not_loaded" ? why() || errText(r) : errText(r); talk.bad = true; talk.down = false; }
    if (talk.active && !talk.down) { await stopSession(); return; }       // let go before it had started
    paintTalk();
    refreshLive();
  }
  function release() {
    if (!talk.down) return;
    talk.down = false;
    if (talk.active) stopSession(); else paintTalk();
  }
  async function stopSession() {
    const r = await svc("POST", "/session/stop");
    talk.active = false; talk.down = false;
    if (!r.ok) { talk.msg = errText(r); talk.bad = true; }
    paintTalk();
    refreshLive();
  }
  async function speak() {
    say = { busy: true, msg: "", bad: false };
    paintTalk();
    const r = await svc("POST", "/brain/say", { text: sayText.trim() });
    say = { busy: false, msg: r.ok ? T("vt.say.done") : errText(r), bad: !r.ok };
    paintTalk();
  }

  /* ---- the last exchange ---- */
  function paintLast() {
    const s = body("last"), st = live.state;
    if (st && st.pending) {
      const p = st.pending;
      s.append(note(p.voice ? T("vt.pending.voice") : T("vt.pending.screen"), !p.voice));
      if (!p.voice) s.append(btn(T("vt.pending.open"), "ghost", () => view("chat"), "vt-open-chat"));
    }
    const x = st && st.last;
    if (!x) { s.append(el("p", "vt-help", T("vt.last.none"))); return; }
    const dl = el("dl", "vt-ex");
    const add = (k, v, cls) => { dl.append(el("dt", "", k), el("dd", cls || "", v)); };
    add(T("vt.last.you"), x.user);
    add(T("vt.last.reply"), x.reply, "vt-full");
    add(T("vt.last.spoken"), x.spoken);
    s.append(chip(T("vt.last.mode", T("vt.mode." + x.mode)), "vt-ok"), dl);
    if (x.error) s.append(note(x.error, true));
  }

  /* ---- the avatar ---- */
  function paintAvatar() { if (window.VoiceAvatar) window.VoiceAvatar.update(); if (window.VoiceMeet) window.VoiceMeet.update(); }

  function paintAll() { paintService(); paintTalk(); paintLast(); paintAvatar(); paintSettings(); }

  /* ---- loading ---- */
  async function loadSettings() {
    const [b, p] = await Promise.all([api("GET", "api/voice/brain"), api("GET", "api/personas"), loadLevels()]);
    if (b.ok) { B = b.data; loadFailed = ""; } else loadFailed = errText(b);
    personasOk = p.ok; personas = p.ok ? (p.data.personas || []) : [];
    paintSettings();
  }
  async function refreshLive() {
    const [st, fn] = await Promise.all([svc("GET", "/brain/state"), svc("GET", "/functions")]);
    const was = live.up;
    live = { up: st.ok, reason: st.ok ? "" : errText(st), fns: fn.ok ? fn.data.functions : null, state: st.ok ? st.data : null };
    if (!live.up) talk.active = false;
    if (was !== live.up) { const l = document.getElementById("vt-live"); if (l) l.textContent = live.up ? T("vt.service.up") : T("vt.service.down"); }
    paintService(); paintLast(); paintAvatar();
    const typing = document.activeElement && document.activeElement.id === "vt-say", holding = talk.down || talk.starting;
    if (!typing && !holding && sigOf() !== talkSig) paintTalk();                     // the button is not replaced under a finger
    else { const h = document.getElementById("vt-hold"); if (h && !holding) h.disabled = !!why(); }
  }
  function tick() {
    clearTimeout(timer);
    if (!active()) return;
    refreshLive().finally(() => { timer = setTimeout(tick, POLL_MS); });
  }

  const translate = () => applyT(document.getElementById("view-voice"));
  sayText = T("vt.say.sample");
  translate();
  build();
  paintAll();
  document.addEventListener("tadamoo:view", e => {
    if (e.detail === "voice") { loadSettings(); tick(); } else clearTimeout(timer);
  });
  document.addEventListener("tadamoo:permission-level", () => { if (active() || settingsShown()) loadSettings(); });
  document.addEventListener("tadamoo:sub", e => { if (e.detail === "voice") loadSettings(); });           // Settings > Voice
  document.addEventListener("tadamoo:lang", () => { sayText = T("vt.say.sample"); translate(); build(); paintAll(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) release(); else if (active()) tick(); });
  window.addEventListener("blur", () => release());
  if (active()) { loadSettings(); tick(); }
})();

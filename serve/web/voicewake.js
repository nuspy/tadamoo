"use strict";
/* The "Wake phrase" card of Settings > Voice/Avatar > Common, under the hotkeys: what the phrase opens (one of the four forms of the hotkeys, or
   off), full or half duplex, the phrase, whether only the owner's voice counts, whether synthetic voices join the training, how readily it fires, and the training
   itself (record the phrase said again and again in one long recording, record the room going on, train, clear). The choices are voice.json `wake` (GET and POST api/voice/wake); the takes, the
   training and the live listener are the voice service's /wake/* routes, asked through the server (serve/voice_proxy.py). voicetab.js puts the
   card in the common panel. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const msgOf = r => {
    const e = r.data && r.data.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || (r.status === 0 ? T("vw.e.offline") : `HTTP ${r.status}`);
  };
  const ACTIONS = ["off", "voice", "avatar"], DUPLEX = ["full", "half"];
  const MIN_POS = 20, GOOD_POS = 30;

  let cfg = null, st = null, note = { text: "", bad: false }, busy = "", confirmClear = false, timer = null;
  const ui = {};

  const call = (api, method, path, body) => api("POST", "api/voice/service/call", body === undefined ? { method, path } : { method, path, body });

  function whyText(s) {
    if (!s) return T("vw.live.down");
    const keys = { off: "vw.why.off", no_features: "vw.why.features", not_trained: "vw.why.train", not_started: "vw.why.start" };
    if (s.why_not) return T(keys[s.why_not] || "vw.why.start");
    const l = s.listener || {};
    return T("vw.live.on", (l.score || 0).toFixed(2), (l.threshold || 0).toFixed(2), String(l.hits || 0));
  }

  function hitText(h) {
    if (!h) return "";
    const when = new Date(h.at * 1000).toLocaleTimeString();
    const res = { opened: T("vw.hit.opened"), not_owner: T("vw.hit.notowner"), no_owner_voice: T("vw.hit.noowner"), session_active: T("vw.hit.busy"), not_confirmed: T("vw.hit.notconfirmed", h.heard || "") }[h.result] || h.result || "…";
    return T("vw.hit", when, h.score.toFixed(2), res);
  }

  function paint() {
    ui.title.textContent = T("vw.title", cfg ? cfg.phrase : "Hey Shan");
    if (cfg) {
      ui.action.value = cfg.action;
      ui.duplex.value = cfg.duplex;
      if (document.activeElement !== ui.phrase) ui.phrase.value = cfg.phrase;
      ui.owner.checked = cfg.owner_only;
      ui.generic.checked = cfg.generic;
      if (document.activeElement !== ui.sens) ui.sens.value = String(cfg.sensitivity);
      ui.sensVal.textContent = Math.round(cfg.sensitivity * 100) + "%";
      if (document.activeElement !== ui.idle) ui.idle.value = String(cfg.idle_s);
    }
    const takes = (st && st.takes) || { pos: 0, neg: 0 };
    ui.count.textContent = T("vw.takes", String(takes.pos), String(GOOD_POS), String(st ? st.neg_seconds : 0));
    const job = st && st.job, running = job && job.phase === "running";
    const rec = st && st.recording, recKind = rec ? rec.kind : "";
    const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    ui.train.disabled = !st || !!busy || running || !!rec || takes.pos < MIN_POS || !st.features_installed;
    ui.recPos.disabled = !st || !!busy || running || recKind === "neg";
    ui.recNeg.disabled = !st || !!busy || running || recKind === "pos";
    ui.clear.disabled = !st || !!busy || running || !!rec || (takes.pos + takes.neg === 0 && !st.trained);
    ui.clear.textContent = confirmClear ? T("vw.clear.confirm") : T("vw.clear");
    ui.recPos.textContent = recKind === "pos" ? T("vw.rec.pos.stop", clock(rec.seconds)) : busy === "pos" ? T("vw.rec.splitting") : T("vw.rec.pos");
    ui.recNeg.textContent = recKind === "neg" ? T("vw.rec.neg.stop", clock(rec.seconds)) : T("vw.rec.neg");
    ui.level.hidden = !rec;
    if (rec) ui.level.value = Math.min(1, rec.level * 8);
    let jobText = "";
    if (running) jobText = T("vw.job.running", job.step || "", String(Math.round((job.share || 0) * 100)));
    else if (job && job.phase === "error") jobText = T("vw.job.error", job.error || "");
    else if (st && st.trained && st.training) {
      const m = st.training;
      const when = String(m.trained_at || "").replace("T", " "), recall = String(Math.round((m.recall || 0) * 100)), takes = String(m.held_out_takes || 0);
      jobText = m.false_per_min == null ? T("vw.job.done.nomeasure", when, recall, takes)
        : T("vw.job.done", when, recall, takes, m.false_per_min.toFixed(1), String(Math.round(m.held_out_s || 0)));
    }
    ui.job.textContent = jobText; ui.job.hidden = !jobText;
    ui.live.textContent = whyText(st);
    const hit = st && st.listener && st.listener.last_hit;
    ui.hit.textContent = hitText(hit); ui.hit.hidden = !hit;
    ui.falseBtn.hidden = !(hit && Date.now() / 1000 - hit.at < 120);
    ui.note.textContent = note.text; ui.note.hidden = !note.text; ui.note.dataset.bad = note.bad ? "1" : "0";
    ui.note.setAttribute("role", note.bad ? "alert" : "status");
  }

  async function refresh(api) {
    const r = await call(api, "GET", "/wake/status");
    st = r.ok && r.data && !r.data.error ? r.data : null;
    paint();
  }

  async function save(api, change) {
    note = { text: "", bad: false };
    const r = await api("POST", "api/voice/wake", change);
    if (r.ok) { cfg = r.data; note = { text: T("vw.saved"), bad: false }; } else note = { text: msgOf(r), bad: true };
    paint();
    if (r.ok) setTimeout(() => refresh(api), 1500);             // the service reads the file at its next request, then applies it
  }

  async function record(api, kind) {
    if (st && st.recording && st.recording.kind === kind) {             // the second press stops it and keeps it
      busy = kind; paint();
      const r = await call(api, "POST", "/wake/record/stop");
      busy = "";
      const d = r.data || {};
      if (r.ok && d.status === "saved") note = { text: d.kind === "pos" ? T("vw.rec.saved", String(d.saved), String(d.seconds)) + (d.skipped ? " " + T("vw.rec.skipped", String(d.skipped)) : "") : T("vw.rec.neg.saved", String(d.seconds)), bad: false };
      else if (r.ok && d.status === "no_voice") note = { text: T("vw.rec.novoice"), bad: true };
      else note = { text: msgOf(r), bad: true };
      await refresh(api);
      return;
    }
    const r = await call(api, "POST", "/wake/record/start", { kind });
    note = r.ok ? { text: kind === "pos" ? T("vw.rec.say", cfg ? cfg.phrase : "") : T("vw.rec.other"), bad: false } : { text: msgOf(r), bad: true };
    await refresh(api);
  }

  async function act(api, path, body, okText) {
    note = { text: "", bad: false };
    const r = await call(api, "POST", path, body);
    note = r.ok ? { text: okText, bad: false } : { text: msgOf(r), bad: true };
    await refresh(api);
  }

  function field(cls) { return el("div", "vw-field" + (cls ? " " + cls : "")); }

  function build(api) {
    const box = el("section", "vt-card vw-card"), h = el("h3", "vt-h", T("vw.title", "Hey Shan"));
    h.id = "vw-h"; box.setAttribute("aria-labelledby", h.id);
    const badge = el("p", "vw-badge", T("vw.badge"));

    const fa = field(), la = el("label", "", T("vw.action")), action = el("select");
    la.htmlFor = "vw-action"; action.id = "vw-action";
    ACTIONS.forEach(a => { const o = el("option", "", T("vw.a." + a)); o.value = a; action.append(o); });
    action.onchange = () => save(api, { action: action.value });
    fa.append(la, action, el("p", "vt-help", T("vw.action.help")));

    const fd = field(), ld = el("label", "", T("vw.duplex")), duplex = el("select");
    ld.htmlFor = "vw-duplex"; duplex.id = "vw-duplex";
    DUPLEX.forEach(d => { const o = el("option", "", T("vw.d." + d)); o.value = d; duplex.append(o); });
    duplex.onchange = () => save(api, { duplex: duplex.value });
    fd.append(ld, duplex, el("p", "vt-help", T("vw.duplex.help")));

    const fp = field(), lp = el("label", "", T("vw.phrase")), phrase = el("input");
    lp.htmlFor = "vw-phrase"; phrase.id = "vw-phrase"; phrase.type = "text"; phrase.maxLength = 40; phrase.autocomplete = "off"; phrase.spellcheck = false;
    phrase.onchange = () => save(api, { phrase: phrase.value });
    fp.append(lp, phrase, el("p", "vt-help", T("vw.phrase.help")));

    const fo = field(), ro = el("label", "vt-check"), owner = el("input");
    owner.type = "checkbox"; owner.id = "vw-owner"; owner.onchange = () => save(api, { owner_only: owner.checked });
    ro.append(owner, el("span", "", T("vw.owner")));
    fo.append(ro, el("p", "vt-help", T("vw.owner.help")));

    const fg = field(), rg = el("label", "vt-check"), generic = el("input");
    generic.type = "checkbox"; generic.id = "vw-generic"; generic.onchange = () => save(api, { generic: generic.checked });
    rg.append(generic, el("span", "", T("vw.generic")));
    fg.append(rg, el("p", "vt-help", T("vw.generic.help")));

    const fs = field(), ls = el("label", "", T("vw.sens")), row = el("div", "vw-range"), sens = el("input"), sensVal = el("output", "vw-val");
    ls.htmlFor = "vw-sens"; sens.id = "vw-sens"; sens.type = "range"; sens.min = "0.05"; sens.max = "0.95"; sens.step = "0.05";
    sensVal.htmlFor = "vw-sens";
    sens.oninput = () => { sensVal.textContent = Math.round(parseFloat(sens.value) * 100) + "%"; };
    sens.onchange = () => save(api, { sensitivity: parseFloat(sens.value) });
    row.append(sens, sensVal);
    fs.append(ls, row, el("p", "vt-help", T("vw.sens.help")));

    const fi = field(), li = el("label", "", T("vw.idle")), idle = el("input");
    li.htmlFor = "vw-idle"; idle.id = "vw-idle"; idle.type = "number"; idle.min = "5"; idle.max = "600"; idle.step = "1"; idle.inputMode = "numeric";
    idle.onchange = () => save(api, { idle_s: parseInt(idle.value, 10) });
    fi.append(li, idle, el("p", "vt-help", T("vw.idle.help")));

    const tr = el("div", "vw-train"), th = el("h4", "vw-h4", T("vw.train.title"));
    const count = el("p", "vt-help"), bar = el("div", "vw-bar");
    const mk = (id, cls, fn) => { const b = el("button", "btn" + (cls ? " " + cls : "")); b.type = "button"; b.id = id; b.onclick = fn; return b; };
    const recPos = mk("vw-rec-pos", "primary", () => record(api, "pos"));
    const recNeg = mk("vw-rec-neg", "", () => record(api, "neg"));
    const train = mk("vw-train-btn", "", () => act(api, "/wake/train", undefined, T("vw.train.started")));
    train.textContent = T("vw.train");
    const clear = mk("vw-clear", "", () => {
      if (!confirmClear) { confirmClear = true; paint(); setTimeout(() => { confirmClear = false; paint(); }, 6000); return; }
      confirmClear = false;
      act(api, "/wake/clear", { kind: "all" }, T("vw.cleared"));
    });
    bar.append(recPos, recNeg, train, clear);
    const level = el("meter", "vw-level"); level.min = 0; level.max = 1; level.hidden = true; level.setAttribute("aria-label", T("vw.rec.level"));
    const job = el("p", "vt-help"); job.id = "vw-job"; job.setAttribute("aria-live", "polite");
    tr.append(th, el("p", "vt-help", T("vw.train.help", String(MIN_POS), String(GOOD_POS))), count, bar, level, job);

    const lv = el("div", "vw-live"); lv.setAttribute("aria-live", "polite");
    const live = el("p", "vt-help"), hit = el("p", "vt-help"), falseBtn = mk("vw-false", "", () => act(api, "/wake/false-alarm", undefined, T("vw.false.saved")));
    falseBtn.textContent = T("vw.false");
    lv.append(live, hit, falseBtn);

    const status = el("p", "vt-note"); status.id = "vw-note"; status.hidden = true;
    box.append(badge, h, el("p", "vt-help", T("vw.intro")), fa, fd, fp, fi, fo, fg, fs, tr, lv, status);
    Object.assign(ui, { title: h, idle, level, action, duplex, phrase, owner, generic, sens, sensVal, count, recPos, recNeg, train, clear, job, live, hit, falseBtn, note: status });
    return box;
  }

  function settingsCard(api) {
    if (timer) { clearInterval(timer); timer = null; }
    const box = build(api);
    paint();
    api("GET", "api/voice/wake").then(r => { if (r.ok) cfg = r.data; else note = { text: msgOf(r), bad: true }; paint(); });
    refresh(api);
    timer = setInterval(() => {
      if (!box.isConnected) { clearInterval(timer); timer = null; return; }
      if (!document.hidden && !busy) refresh(api);
    }, 1000);
    return box;
  }

  window.VoiceWake = { settingsCard };
})();

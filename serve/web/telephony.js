"use strict";
/* Real phone calls: the rules the voice service follows (transport, approval, who may be called, the disclosure and auto-answer policy) in
   Settings > Voice, and what is live now (pending approvals, the recent log, who is on the line) in Voice and avatar > Phone calls. Split out of
   voice.js, which keeps only the helper models. The numbers automatic calls may reach are the Contacts tab's: this page links there.
   Everything the server says enters the page as text. */
(function () {
  const host = document.getElementById("vph-root");
  const rulesHost = document.getElementById("vph-set-root");
  if (!host) return;

  const POLL_MS = 3000;
  const TRANSPORTS = { off: () => T("vo.tel.transport.off"), auto: () => T("vo.tel.transport.auto"), gsm: () => T("vo.tel.transport.gsm"), android: () => T("vo.tel.transport.android") };
  const APPROVALS = { manual: () => T("vo.tel.approval.manual"), auto: () => T("vo.tel.approval.auto") };
  const INTROS = { ai: () => T("vo.tel.opening.ai"), ai_behalf: () => T("vo.tel.opening.ai_behalf"), name: () => T("vo.tel.opening.name"), none: () => T("vo.tel.opening.none") };
  const CONTROLS = { auto: () => T("vo.tel.control.auto"), adb: () => T("vo.tel.control.adb"), app: () => T("vo.tel.control.app") };
  let telPhones = { radio: "", connected: false, address: "", name: "", chosen: "", phones: [], down: true };
  let TEL = null, telMsg = { text: "", bad: false }, telLive = { pending: [], rows: [], down: false, voice: { active: false } }, telTimer = 0;
  let telVoiceConfirm = { busy: false, msg: "", bad: false, pick: "" }, telContactsCache = null;

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };
  const errText = r => r.status === 0 ? T("vo.e.offline") : (r.data && r.data.error && (LANG === "it" && r.data.error.message_it ? r.data.error.message_it : r.data.error.message)) || `HTTP ${r.status}`;
  const active = () => document.body.dataset.view === "voice" && !document.getElementById("view-voice").hidden && !document.getElementById("vph-section").hidden;
  const chip = (text, cls) => el("span", "vo-chip " + (cls || ""), text);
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

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  async function serviceGet(path) { return api("POST", "api/voice/service/call", { method: "GET", path }); }

  async function refresh() {
    const t = await api("GET", "api/voice/telephony");
    if (t.ok) { TEL = t.data; telMsg = { text: "", bad: false }; } else telMsg = { text: errText(t), bad: true };
    await loadTelLive();
    paint();
    return t.ok;
  }
  async function loadTelLive() {
    const [a, l, v, ph] = await Promise.all([serviceGet("/call/approvals"), serviceGet("/call/audit"), serviceGet("/call/voice"), serviceGet("/call/phone")]);
    telPhones = ph.ok && Array.isArray(ph.data.phones) ? { ...ph.data, down: false } : { radio: "", connected: false, address: "", name: "", chosen: "", phones: [], down: true };
    telLive = { pending: a.ok && Array.isArray(a.data.pending) ? a.data.pending : [], rows: l.ok && Array.isArray(l.data.rows) ? l.data.rows : [],
      down: !a.ok, voice: v.ok ? v.data : { active: false } };
  }
  async function saveTel(change) {
    const r = await api("POST", "api/voice/telephony", change);
    if (r.ok) { TEL = r.data; telMsg = { text: change.on_behalf_of !== undefined || change.ai_name !== undefined || change.contacts !== undefined || change.adb_address !== undefined || change.bluetooth_phone !== undefined ? T("vo.tel.saved") : "", bad: false }; } else telMsg = { text: errText(r), bad: true };
    paint();
  }
  function telSelect(id, label, options, value, key) {
    return field(id, label, select(options, value, v => saveTel({ [key]: v })));
  }
  function telCheck(id, text, checked, key) {
    const row = el("label", "vo-check"), input = el("input");
    input.type = "checkbox"; input.id = id; input.checked = checked;
    input.onchange = () => saveTel({ [key]: input.checked });
    row.append(input, el("span", "", text));
    return row;
  }

  function paint() {
    const focus = document.activeElement && document.activeElement.id;
    if (rulesHost) rulesHost.replaceChildren(telephonyBox());
    host.replaceChildren(liveCard(), ...(callsLogCard() ? [callsLogCard()] : []));
    if (focus) { const f = document.getElementById(focus); if (f) f.focus({ preventScroll: true }); }
  }
  // The log of calls with what both sides said, a search and the deletion (web/phone.js), mounted once: a repaint of the page moves it, it keeps its state
  let logBox = null;
  function callsLogCard() {
    if (!logBox && globalThis.PhoneLog) {                    // phone.js loads after this file: a first paint that comes sooner shows the card on the next one
      logBox = el("div", "vo-card vo-tel");
      const h = el("h3", "vo-h", T("vo.tel.log")), root = el("div", "ph-root");
      h.id = "vo-tel-log-h";
      logBox.setAttribute("aria-labelledby", h.id);
      logBox.append(h, root);
      globalThis.PhoneLog.mount(root, { prefix: "vo-tel-log", active });
    }
    return logBox;
  }
  // Voice and avatar > Phone calls: what is live (pending approvals, the recent log, who is on the line); the rules are in Settings > Voice
  function liveCard() {
    const box = el("div", "vo-card vo-tel"), h = el("h3", "vo-h", T("sub.v.calls"));
    h.id = "vo-tel-live-h";
    box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "vo-help", T("sv.calls.live")), note(telMsg.text, telMsg.bad), telLiveBox());
    return box;
  }
  function telephonyBox() {
    const box = el("div", "vo-card vo-tel"), h = el("h3", "vo-h", T("vo.tel.title"));
    box.id = "vo-tel"; h.id = "vo-tel-h";
    box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "vo-help", T("vo.tel.intro")));
    if (!TEL) { box.append(note(telMsg.text, telMsg.bad)); return box; }
    box.append(telSelect("vo-tel-transport", T("vo.tel.transport"), Object.keys(TRANSPORTS).map(v => [v, TRANSPORTS[v]()]), TEL.transport, "transport"));
    if (TEL.transport === "auto" || TEL.transport === "android") box.append(bluetoothForm(), androidForm());
    box.append(telSelect("vo-tel-approval", T("vo.tel.approval"), Object.keys(APPROVALS).map(v => [v, APPROVALS[v]()]), TEL.outgoing_approval, "outgoing_approval"),
      el("p", "vo-help", T("vo.tel.approval.help")));
    if (window.VoiceArchives) box.append(window.VoiceArchives.picker({ id: "vo-tel-archives", label: T("va.calls.label"), help: T("va.calls.help"), ids: TEL.archives || [],
      onSave: async ids => { const r = await api("POST", "api/voice/telephony", { archives: ids }); if (r.ok) TEL = r.data; } }));       // no repaint: the checklist keeps its focus
    if (TEL.outgoing_approval === "auto") box.append(note(T("vo.tel.approval.warn"), true));
    box.append(telCheck("vo-tel-contacts-only", T("vo.tel.contacts.only"), TEL.auto_contacts_only, "auto_contacts_only"), el("p", "vo-help", T("vo.tel.contacts.only.help")));
    box.append(telSelect("vo-tel-intro", T("vo.tel.opening"), Object.keys(INTROS).map(v => [v, INTROS[v]()]), TEL.call_intro, "call_intro"), el("p", "vo-help", T("vo.tel.opening.help")));
    if (!TEL.ai_disclosure_on_start) box.append(note(T("vo.tel.opening.warn"), true));
    box.append(telCheck("vo-tel-answer", T("vo.tel.answer"), TEL.incoming_auto_answer, "incoming_auto_answer"), el("p", "vo-help", T("vo.tel.answer.help")));
    if (TEL.incoming_auto_answer) {
      const rings = el("input");
      rings.type = "number"; rings.min = "1"; rings.max = "10"; rings.step = "1"; rings.inputMode = "numeric"; rings.value = String(TEL.answer_after_rings || 4);
      rings.onchange = () => saveTel({ answer_after_rings: Number(rings.value) });
      box.append(field("vo-tel-rings", T("vo.tel.rings"), rings), el("p", "vo-help", T("vo.tel.rings.help")), note(T("vo.tel.answer.warn"), true));
    }
    box.append(telCheck("vo-tel-phone", T("vo.tel.phone"), TEL.phone_calls, "phone_calls"), el("p", "vo-help", T("vo.tel.phone.help")));
    if (TEL.phone_calls) box.append(note(T("vo.tel.phone.warn"), true));
    const aiName = el("input"), who = el("input"), form = el("div", "vo-form");
    aiName.type = "text"; aiName.value = TEL.ai_name; aiName.maxLength = 80; aiName.autocomplete = "off"; aiName.placeholder = T("vo.tel.aiName.empty");
    who.type = "text"; who.value = TEL.on_behalf_of; who.maxLength = 80; who.autocomplete = "off";
    form.append(field("vo-tel-ainame", T("vo.tel.aiName"), aiName), el("p", "vo-help", T("vo.tel.aiName.help")),
      field("vo-tel-behalf", T("vo.tel.behalf"), who), el("p", "vo-help", T("vo.tel.behalf.help")),
      btn(T("vo.tel.save"), "primary", () => saveTel({ ai_name: aiName.value.trim(), on_behalf_of: who.value.trim() }), "vo-tel-save"));
    box.append(form, listsForm(), note(telMsg.text, telMsg.bad));
    return box;
  }
  // The Android connector: the dongle's driver (libusbK), installed with Zadig for the one dongle the person chooses
  let connector = null, connectorMsg = { text: "", bad: false };
  async function loadConnector() {
    const r = await api("GET", "api/voice/connector");
    connector = r.ok ? r.data : { devices: [], zadig: false };
    connectorMsg = r.ok ? { text: "", bad: false } : { text: errText(r), bad: true };
    paint();
  }
  async function installConnector(d, confirmed) {
    const r = await api("POST", "api/voice/connector/install", { vid: d.vid, pid: d.pid, ...(confirmed ? { confirm_windows_radio: true } : {}) });
    const err = r.data && r.data.error;
    if (r.ok && r.data.status === "started") connectorMsg = { text: T("vo.tel.conn.started") + " " + (r.data.steps || []).join(" "), bad: false };
    else if (r.ok) connectorMsg = { text: T("vo.tel.conn.ready"), bad: false };
    else if (err && err.code === "windows_radio") { if (window.confirm(T("vo.tel.conn.windows"))) return installConnector(d, true); connectorMsg = { text: "", bad: false }; }
    else connectorMsg = { text: errText(r), bad: true };
    paint();
    if (r.ok) loadConnector();
  }
  function connectorBox() {
    const box = el("div", "vo-form vo-connector"), open = btn(T("vo.tel.conn.button"), "primary", loadConnector, "vo-tel-connector");
    box.append(open, el("p", "vo-help", T("vo.tel.conn.help")));
    if (connector) {
      if (!connector.devices.length) box.append(note(T("vo.tel.conn.none"), true));
      connector.devices.forEach(d => {
        const row = el("div", "vo-bar"), label = el("span", "", `${d.name || "?"} (${d.vid.toUpperCase()} ${d.pid.toUpperCase()})`);
        row.append(label, chip(d.ready ? T("vo.tel.conn.ok") : d.windows_bluetooth ? T("vo.tel.conn.windowsdrv") : d.driver, d.ready ? "ok" : ""));
        if (!d.ready) row.append(btn(T("vo.tel.conn.install"), "", () => installConnector(d, false), "vo-tel-connector-install"));
        box.append(row);
      });
      if (!connector.zadig) { box.append(note(T("vo.tel.conn.nozadig"), true)); if (window.Components) box.append(window.Components.box("zadig", loadConnector)); }
    }
    box.append(note(connectorMsg.text, connectorMsg.bad));
    return box;
  }
  // The phones to choose from: the ones paired with the radio and the one on the line, by the name they gave; none chosen is automatic (the phone that connects)
  function phonesBox() {
    const box = el("div", "vo-phones"), p = telPhones, chosen = (TEL.bluetooth_phone || "").toUpperCase();
    box.append(el("h4", "vo-h2", T("vo.tel.phones")), el("p", "vo-help", T("vo.tel.phones.help", p.radio || "TaDaMoo")));
    if (p.connected) box.append(el("p", "vo-line", T("vo.tel.phones.now", p.name ? `${p.name} (${p.address})` : p.address)));
    const choice = (value, label, chips) => {
      const row = el("label", "vo-check"), input = el("input");
      input.type = "radio"; input.name = "vo-tel-phone-choice"; input.value = value; input.checked = chosen === value;
      input.onchange = () => saveTel({ bluetooth_phone: value });
      row.append(input, el("span", "", label), ...chips);
      return row;
    };
    box.append(choice("", T("vo.tel.phones.auto"), []));
    p.phones.forEach(ph => box.append(choice(ph.address.toUpperCase(), ph.name ? `${ph.name} (${ph.address})` : `${T("vo.tel.phones.unnamed")} (${ph.address})`,
      [ph.connected ? chip(T("vo.tel.phones.connected"), "ok") : null, ph.paired ? chip(T("vo.tel.phones.paired")) : chip(T("vo.tel.phones.notpaired"), "warn")].filter(Boolean))));
    if (!p.phones.length) box.append(note(p.down ? T("vo.tel.down") : T("vo.tel.phones.none"), false));
    box.append(btn(T("vo.tel.phones.refresh"), "ghost", async () => { await loadTelLive(); paint(); }, "vo-tel-phones-refresh"));
    return box;
  }
  function bluetoothForm() {
    const form = el("div", "vo-form vo-bluetooth"), addr = el("input"), current = TEL.bluetooth_radio || "";
    const options = [["", T("vo.tel.bt.off")], ["auto", T("vo.tel.bt.auto")]];
    if (current && current !== "auto") options.push([current, current]);
    form.append(telSelect("vo-tel-bt", T("vo.tel.bt"), options, current, "bluetooth_radio"), el("p", "vo-help", T("vo.tel.bt.help")));
    if (current) {
      form.append(phonesBox());
      addr.type = "text"; addr.value = TEL.bluetooth_phone || ""; addr.maxLength = 17; addr.autocomplete = "off"; addr.spellcheck = false;
      addr.placeholder = "AA:BB:CC:DD:EE:FF";
      form.append(field("vo-tel-btphone", T("vo.tel.btphone"), addr), btn(T("vo.tel.save"), "primary", () => saveTel({ bluetooth_phone: addr.value.trim() }), "vo-tel-btphone-save"),
        el("p", "vo-help", T("vo.tel.btphone.help")));
    }
    form.append(connectorBox());
    return form;
  }
  function androidForm() {
    const form = el("div", "vo-form vo-android"), addr = el("input");
    form.append(telSelect("vo-tel-control", T("vo.tel.control"), Object.keys(CONTROLS).map(v => [v, CONTROLS[v]()]), TEL.android_control || "auto", "android_control"),
      el("p", "vo-help", T("vo.tel.control.help")));
    if (TEL.android_control !== "app") {
      addr.type = "text"; addr.value = TEL.adb_address || ""; addr.maxLength = 80; addr.autocomplete = "off"; addr.spellcheck = false; addr.inputMode = "url";
      addr.placeholder = "100.101.102.103:5555";
      form.append(field("vo-tel-adb", T("vo.tel.adb"), addr), btn(T("vo.tel.save"), "primary", () => saveTel({ adb_address: addr.value.trim() }), "vo-tel-adb-save"),
        el("p", "vo-help", T("vo.tel.adb.help")));
    }
    return form;
  }
  const linesOf = area => area.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  function listsForm() {
    const form = el("div", "vo-form vo-lists"), prefixes = el("textarea");
    prefixes.rows = 6; prefixes.value = TEL.premium_prefixes.join("\n"); prefixes.autocomplete = "off"; prefixes.spellcheck = false;
    form.append(el("p", "vo-help", T("vo.tel.contacts.where")), btn(T("vo.tel.contacts.open"), "", () => view("contacts"), "vo-tel-contacts-open"),
      field("vo-tel-premium", T("vo.tel.premium"), prefixes), el("p", "vo-help", T("vo.tel.premium.help")),
      btn(T("vo.tel.save"), "primary", () => saveTel({ premium_prefixes: linesOf(prefixes) }), "vo-tel-lists-save"));
    if (!TEL.premium_prefixes.length) form.append(note(T("vo.tel.premium.warn"), true));
    return form;
  }
  const word = (prefix, value) => { const s = T(prefix + value); return s === prefix + value ? String(value || "") : s; };
  function telVoiceBox() {
    const v = telLive.voice || { active: false };
    if (!v.active) return null;
    const box = el("div", "vo-tel-voice");
    const id = v.identity;
    if (id) box.append(el("p", "vo-help", T(id.confident ? "vo.tel.voice.match" : "vo.tel.voice.maybe", id.name)));
    else box.append(el("p", "vo-help", T("vo.tel.voice.none")));
    const row = el("div", "vo-bar");
    const sel = document.createElement("select");
    sel.append(new Option(T("vo.tel.voice.pick"), ""));
    if (telContactsCache) for (const c of telContactsCache) sel.append(new Option(c.name, c.id));
    sel.value = telVoiceConfirm.pick;
    sel.disabled = !telContactsCache || telVoiceConfirm.busy;
    sel.onchange = () => { telVoiceConfirm.pick = sel.value; };
    const go = btn(telVoiceConfirm.busy ? T("vo.tel.voice.busy") : T("vo.tel.voice.confirm"), "", confirmTelVoice, "vo-tel-voice-go");
    go.disabled = telVoiceConfirm.busy || !telVoiceConfirm.pick;
    row.append(sel, go);
    box.append(row, note(telVoiceConfirm.msg, telVoiceConfirm.bad));
    if (telContactsCache === null) loadTelContactsCache();
    return box;
  }
  async function loadTelContactsCache() {
    telContactsCache = [];
    const r = await api("GET", "api/contacts");
    if (r.ok && Array.isArray(r.data.contacts)) telContactsCache = r.data.contacts;
    repaintTelLive();
  }
  async function confirmTelVoice() {
    if (!telVoiceConfirm.pick) return;
    telVoiceConfirm = { ...telVoiceConfirm, busy: true, msg: "", bad: false };
    repaintTelLive();
    const r = await api("POST", "api/voice/service/call", { method: "POST", path: "/call/voice/confirm", body: { contact_id: telVoiceConfirm.pick } });
    telVoiceConfirm = { pick: "", busy: false, msg: r.ok ? T("vo.tel.voice.done") : errText(r), bad: !r.ok };
    repaintTelLive();
  }
  function telLiveBox() {
    const wrap = el("div", "vo-tel-live");
    wrap.id = "vo-tel-live";
    if (telLive.down) wrap.append(note(T("vo.tel.down"), false));
    const vb = telVoiceBox();
    if (vb) wrap.append(vb);
    wrap.append(el("h4", "vo-h2", T("vo.tel.pending")));
    if (!telLive.pending.length) wrap.append(el("p", "vo-help", T("vo.tel.pending.none")));
    const list = el("ul", "vo-tel-rows");
    telLive.pending.forEach(p => {
      const li = el("li", "");
      li.append(el("p", "vo-line", T("vo.tel.pending.line", p.number, p.greeting)));
      const bar = el("div", "vo-bar");
      bar.append(btn(T("vo.tel.approve"), "primary", () => decide(p.id, "approve"), "vo-tel-yes-" + p.id), btn(T("vo.tel.deny"), "ghost", () => decide(p.id, "deny"), "vo-tel-no-" + p.id));
      li.append(bar);
      list.append(li);
    });
    wrap.append(list, el("h4", "vo-h2", T("vo.tel.recent")));
    const rows = el("ul", "vo-tel-rows");
    telLive.rows.slice(-8).reverse().forEach(r => {
      const when = String(r.ts || "").replace("T", " ").replace("+00:00", "");
      const what = word("vo.tel.ev.", r.event) + (r.reason ? " (" + r.reason + ")" : r.outcome ? " (" + r.outcome + ")" : "");
      rows.append(el("li", "", T("vo.tel.row", when, word("vo.tel.dir.", r.direction), r.number || "", r.origin || "", what)));
    });
    if (!rows.children.length) wrap.append(el("p", "vo-help", T("vo.tel.recent.none")));
    wrap.append(rows, btn(T("vo.tel.refresh"), "ghost", async () => { await loadTelLive(); repaintTelLive(); }, "vo-tel-refresh"));
    return wrap;
  }
  function repaintTelLive() {
    const old = document.getElementById("vo-tel-live");
    if (old) old.replaceWith(telLiveBox());
  }
  async function decide(id, verdict) {
    const r = await api("POST", "api/voice/service/call", { method: "POST", path: "/call/approvals/" + id + "/" + verdict });
    telMsg = r.ok ? { text: T("vo.tel.decided"), bad: false } : { text: errText(r), bad: true };
    await loadTelLive();
    paint();
  }
  function poll() {
    clearTimeout(telTimer);
    if (!active()) return;
    loadTelLive().then(() => { repaintTelLive(); telTimer = setTimeout(poll, POLL_MS); });
  }

  document.addEventListener("tadamoo:sub", e => {
    if (e.detail === "voice:calls") refresh().then(poll);
    else { clearTimeout(telTimer); if (e.detail === "voice") refresh(); }             // Settings > Voice: the rules
  });
  document.addEventListener("tadamoo:lang", () => { if (TEL) paint(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && active()) poll(); });
  if (active()) refresh().then(poll);
})();

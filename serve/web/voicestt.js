"use strict";
/* The "Speech recognition" card of Settings > Voice: one block of settings for Cohere Transcribe 2 and one for Whisper, and the engine each client of
   this harness uses (the web page, the Android and iOS apps). Which engine the desktop runs is chosen in Models > Voice services (the one place that loads
   and starts it); here each engine's own setting is kept: Transcribe 2 its weight (2B, or Nano), Whisper its size. The block of the engine in use
   changes the setting; the other one offers to make that engine the one in use. The choices are voice.json (api/voice/select, api/voice/stt-clients),
   so they stay for the next session. Mac and Linux run this same desktop app and keep their own voice.json. Everything the server says enters the page as text. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const msgOf = r => {
    const e = r.data && r.data.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || (r.status === 0 ? T("vs.e.offline") : `HTTP ${r.status}`);
  };
  const ENGINES = { cohere: { name: "Cohere Transcribe 2", first: "cohere-transcribe-2" }, whisper: { name: "Whisper", first: "whisper-small" } };
  const CLIENTS = { web: ["cohere"], android: ["cohere", "system"], ios: ["cohere", "system"] };

  let models = [], current = "", clients = null, note = { text: "", bad: false };
  let body = null, dl = null;              // the whole answer of api/voice/models, which the download component reads the running download from; the component
  const ui = {};

  const engineOf = id => (models.find(m => m.id === id) || {}).engine || (id.startsWith("cohere") ? "cohere" : "whisper");
  const nameOf = m => m.name + (m.size ? " (" + T("vs.gb", (m.size / 1e9).toFixed(1)) + ")" : "") + (m.installed ? "" : " - " + T("vs.notinstalled"));

  function select(id, label, options, value, onchange, disabled) {
    const w = el("div", "vs-field"), l = el("label", "", label), s = el("select");
    l.htmlFor = id; s.id = id;
    options.forEach(([v, text]) => { const o = el("option", "", text); o.value = v; s.append(o); });
    s.value = value; s.disabled = !!disabled; s.onchange = () => onchange(s.value);
    w.append(l, s);
    return w;
  }

  function firstOf(engine) {                            // the weight a switch to the engine starts on: one that is installed, else the smallest (never a big one that this PC may not run)
    const mine = models.filter(m => m.selectable !== false && engineOf(m.id) === engine);
    return (mine.find(m => m.installed) || mine.slice().sort((a, b) => (a.size || 1e18) - (b.size || 1e18))[0] || { id: ENGINES[engine].first }).id;
  }
  function engineBlock(api, engine) {
    const box = el("div", "vs-block"), active = engineOf(current) === engine, h = el("h4", "vs-h", ENGINES[engine].name);
    h.id = "vs-h-" + engine;
    box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "vs-chip " + (active ? "vs-on" : ""), active ? T("vs.active") : T("vs.inactive")));
    const mine = models.filter(m => m.selectable !== false && engineOf(m.id) === engine).map(m => [m.id, nameOf(m)]);
    const value = active ? current : firstOf(engine);
    box.append(select("vs-model-" + engine, engine === "cohere" ? T("vs.weight") : T("vs.size"), mine, value, v => choose(api, v), !active),
      el("p", "vt-help", engine === "cohere" ? T("vs.cohere.help") : T("vs.whisper.help")));
    if (engine === "cohere" && window.VoiceEnv) box.append(window.VoiceEnv.slot(api, "cohere", true));
    if (!active) box.append(btn(T("vs.use", ENGINES[engine].name), "", () => choose(api, firstOf(engine)), "vs-use-" + engine));
    return box;
  }
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };

  // the files the web page and the phone apps recognize speech with: they are not models of this PC's function, so no card of Models > Voice services offers them
  function filesBlock() {
    const box = el("div", "vs-block"), h = el("h4", "vs-h", T("vs.files"));
    h.id = "vs-h-files";
    box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "vt-help", T("vs.files.help")));
    models.filter(m => m.selectable === false).forEach(m => {
      const row = el("div", "vs-file");
      row.append(el("p", "vs-chip " + (m.installed ? "vs-on" : ""), m.installed ? T("vs.files.have") : T("vs.files.missing")),
        el("p", "vt-help", m.name + (m.size ? " (" + T("vs.gb", (m.size / 1e9).toFixed(1)) + ")" : "")));
      if (!m.installed && dl) row.append(dl.part({ id: "vs-" + m.id }, m));
      box.append(row);
    });
    if (dl) box.append(dl.runBox());
    return box;
  }

  function clientsBlock(api) {
    const box = el("div", "vs-block"), h = el("h4", "vs-h", T("vs.clients"));
    h.id = "vs-h-clients";
    box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "vt-help", T("vs.clients.help")));
    Object.keys(CLIENTS).forEach(c => {
      const options = CLIENTS[c].map(e => [e, e === "system" ? T("vs.system") : ENGINES[e].name + (e === "cohere" ? " (Nano)" : "")]);
      box.append(select("vs-client-" + c, T("vs.client." + c), options, clients ? clients[c] : "cohere", v => saveClient(api, c, v), !clients));
    });
    box.append(el("p", "vt-help", T("vs.desktops")));
    return box;
  }

  function paint(api) {
    if (!ui.root) return;
    const kids = [ui.title, ui.intro, engineBlock(api, "cohere"), engineBlock(api, "whisper"), clientsBlock(api), filesBlock(), ui.note];
    ui.note.textContent = note.text; ui.note.hidden = !note.text; ui.note.dataset.bad = note.bad ? "1" : "0";
    ui.note.setAttribute("role", note.bad ? "alert" : "status");
    ui.root.replaceChildren(...kids);
  }

  async function choose(api, model) {
    const r = await api("POST", "api/voice/select", { service: "stt", model });
    if (r.ok) { current = model; note = { text: T("vs.saved"), bad: false }; } else note = { text: msgOf(r), bad: true };
    paint(api);
  }
  async function saveClient(api, client, engine) {
    const r = await api("POST", "api/voice/stt-clients", { [client]: engine });
    if (r.ok) { clients = r.data; note = { text: T("vs.saved"), bad: false }; } else note = { text: msgOf(r), bad: true };
    paint(api);
  }
  async function load(api) {
    const [m, f, c] = await Promise.all([api("GET", "api/voice/models"), api("GET", "api/voice/functions"), api("GET", "api/voice/stt-clients")]);
    if (m.ok) { body = m.data; models = ((m.data.services || []).find(s => s.id === "stt") || { models: [] }).models; }
    else note = { text: msgOf(m), bad: true };
    if (f.ok) current = ((f.data.functions || []).find(x => x.id === "stt") || {}).model || current;
    if (c.ok) clients = c.data;
    if (!dl && window.VoiceDownload && body) {
      dl = window.VoiceDownload({ models: () => body, ids: ["stt"], root: ui.root, runId: "vs-run", repaint: () => paint(api), refresh: () => load(api), active: () => !!ui.root && ui.root.isConnected });
    }
    paint(api);
    if (dl) dl.poll();
  }

  function settingsCard(api) {
    const box = el("section", "vt-card");
    box.id = "vs-card";
    const title = el("h3", "vt-h", T("vs.title"));
    title.id = "vs-h";
    box.setAttribute("aria-labelledby", title.id);
    const status = el("p", "vt-note"); status.id = "vs-note"; status.hidden = true;
    Object.assign(ui, { root: box, title, intro: el("p", "vt-help", T("vs.intro")), note: status });
    paint(api);
    load(api);
    return box;
  }

  window.VoiceStt = { settingsCard };
})();

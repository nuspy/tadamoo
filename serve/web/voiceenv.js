"use strict";
/* The Python environments of the heavy voice engines (XTTS, Dia and Qwen3-TTS, Orpheus, VoxCPM, MOSS, ZONOS3, the avatar, Cohere Transcribe 2), made from the page:
   which are on this PC, a button for each that is missing (its size is shown and the person confirms first), the progress of the one being made with a Stop, and
   what could not be done by itself. The server makes the environment of an engine by itself as soon as a model that runs in it has been downloaded; this card is for
   making one before, and for seeing it happen. The answer of GET api/voice/engines is { engines, job }; install and stop are POST api/voice/engines/install and
   /cancel. Everything the server says enters the page as text.
   window.VoiceEnv = { settingsCard(api), slot(api, engine, weightsHere) }: the overview card of Settings > Voice, and the part of an engine's own card that offers its environment: it
   shows only while the environment is missing (an Install button with the size, then the progress and a Stop) and nothing once it is there or when the engine needs none. */
(function () {
  const POLL_MS = 1500;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };
  const msgOf = r => {
    const e = r.data && r.data.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || (r.status === 0 ? T("ve.offline") : `HTTP ${r.status}`);
  };

  let data = null, asked = "", note = { text: "", bad: false }, timer = 0;
  const cards = new Set(), slots = new Set();                        // the nodes to repaint: the overview card and the parts of single engines' cards

  const job = () => (data && data.job) || { phase: "idle", engines: [], waiting: [], log: [], warnings: [] };
  const running = () => job().phase === "running";

  function jobBox(api) {
    const j = job(), box = el("div", "ve-job");
    box.setAttribute("role", "status");
    if (j.phase === "running") {
      box.append(el("p", "ve-line", T("ve.running", j.engines.join(", "))));
      if (j.steps_total) box.append(el("p", "ve-line", T("ve.step", j.step_index, j.steps_total, j.step || "")));
      const last = (j.log || []).slice(-1)[0];
      if (last) box.append(el("p", "ve-log", last.slice(0, 200)));
      if ((j.waiting || []).length) box.append(el("p", "vt-help", T("ve.waiting", j.waiting.join(", "))));
      box.append(btn(T("ve.stop"), "ghost", () => stop(api), "ve-stop"));
    } else if (j.phase === "done") box.append(el("p", "ve-line", T("ve.done")));
    else if (j.phase === "cancelled") box.append(el("p", "ve-line", T("ve.cancelled")));
    else if (j.phase === "failed") { const p = el("p", "ve-line", T("ve.failed", j.error || "")); p.setAttribute("role", "alert"); box.append(p); }
    (j.warnings || []).forEach(w => box.append(el("p", "vt-help", T("ve.warn", w))));
    box.hidden = j.phase === "idle";
    return box;
  }

  function row(api, e) {
    const box = el("div", "ve-row"), j = job(), mine = running() && j.engines.includes(e.id);
    box.append(el("p", "ve-name", e.name), el("p", "vs-chip " + (e.installed ? "vs-on" : ""), e.installed ? T("ve.have") : T("ve.missing")));
    const bits = [];
    if (e.serves && e.serves.length) bits.push(T("ve.serves", e.serves.join(", ")));
    if (e.python) bits.push(T("ve.python", e.python));
    if (bits.length) box.append(el("p", "vt-help", bits.join(" · ")));
    if (e.installed || mine) return box;
    if (e.supported === false) { box.append(el("p", "vt-help", T("ve.needs_cuda", e.name))); return box; }
    if (asked === e.id) {
      const p = el("p", "vt-help", T("ve.confirm", e.name, e.size_gb || "?"));
      box.append(p, btn(T("ve.go"), "primary", () => install(api, e.id), "ve-go-" + e.id), btn(T("ve.no"), "ghost", () => { asked = ""; paintAll(api); }, "ve-no-" + e.id));
    } else {
      const b = btn(T("ve.install", e.size_gb || "?"), "primary", () => { asked = e.id; paintAll(api); }, "ve-install-" + e.id);
      b.disabled = running();
      box.append(b);
      if ((j.waiting || []).includes(e.id)) box.append(el("p", "vt-help", T("ve.queued")));
    }
    return box;
  }

  function paintCard(api, root) {
    const kids = [el("h3", "vt-h", T("ve.title")), el("p", "vt-help", T("ve.help"))];
    if (!data) kids.push(el("p", "vt-help", note.text || T("vt.loading")));
    else {
      kids.push(jobBox(api));
      data.engines.forEach(e => kids.push(row(api, e)));
    }
    if (note.text && data) { const n = el("p", "vt-note", note.text); n.dataset.bad = note.bad ? "1" : "0"; n.setAttribute("role", note.bad ? "alert" : "status"); kids.push(n); }
    root.replaceChildren(...kids);
  }

  // the part of an engine's card: nothing when its environment is there (or none is needed), else the button, or the progress of the one being made
  function paintSlot(api, root, engine, weightsHere) {
    const e = data && data.engines.find(x => x.serves.includes(engine));
    root.replaceChildren();
    if (!e || e.installed) return;
    const j = job(), mine = running() && j.engines.includes(e.id);
    if (e.supported === false) { root.append(el("p", "vt-help", T("ve.needs_cuda", e.name))); return; }
    if (!mine && j.phase === "failed" && (j.engines || []).includes(e.id)) {                           // what went wrong stays in front of the button that tries again
      const bad = el("p", "ve-line", T("ve.failed", j.error || ""));
      bad.setAttribute("role", "alert");
      root.append(bad);
      (j.log || []).slice(-3).forEach(line => root.append(el("p", "ve-log", line.slice(0, 200))));
      (j.warnings || []).forEach(w => root.append(el("p", "vt-help", T("ve.warn", w))));
    }
    if (mine) {
      root.append(el("p", "vt-help", T("ve.slot.making", e.name)));
      if (j.steps_total) root.append(el("p", "ve-log", T("ve.step", j.step_index, j.steps_total, j.step || "")));
      const last = (j.log || []).slice(-1)[0];
      if (last) root.append(el("p", "ve-log", last.slice(0, 160)));
      root.append(btn(T("ve.stop"), "ghost", () => stop(api), "ve-stop-" + e.id));
      return;
    }
    if (!weightsHere) { root.append(el("p", "vt-help", T("ve.slot.after", e.size_gb || "?"))); return; }
    if (asked === e.id) {
      root.append(el("p", "vt-help", T("ve.confirm", e.name, e.size_gb || "?")), btn(T("ve.go"), "primary", () => install(api, e.id), "ve-go-" + e.id),
        btn(T("ve.no"), "ghost", () => { asked = ""; paintAll(api); }, "ve-no-" + e.id));
      return;
    }
    root.append(el("p", "vt-help", T("ve.slot.missing", e.name)));
    const b = btn(T("ve.slot.button", e.size_gb || "?"), "primary", () => { asked = e.id; paintAll(api); }, "ve-slot-" + e.id);
    b.disabled = running();
    root.append(b);
  }

  function paintAll(api) {
    cards.forEach(r => { if (r.isConnected) paintCard(api, r); else cards.delete(r); });
    for (const s of [...slots]) { if (s.root.isConnected) paintSlot(api, s.root, s.engine, s.weightsHere); else slots.delete(s); }
  }

  async function load(api) {
    const r = await api("GET", "api/voice/engines");
    if (r.ok) data = r.data; else note = { text: msgOf(r), bad: true };
    paintAll(api);
    clearTimeout(timer);
    if (running() && (cards.size || slots.size)) timer = setTimeout(() => load(api), POLL_MS);
  }
  async function install(api, id) {
    const r = await api("POST", "api/voice/engines/install", { engines: [id], confirm: true });
    asked = "";
    note = r.ok ? { text: "", bad: false } : { text: msgOf(r), bad: true };
    if (r.ok && data) data.job = r.data;
    await load(api);
  }
  async function stop(api) {
    const r = await api("POST", "api/voice/engines/cancel", {});
    if (!r.ok) note = { text: msgOf(r), bad: true };
    await load(api);
  }

  function settingsCard(api) {
    const box = el("section", "vt-card");
    box.id = "ve-card";
    cards.add(box);
    paintCard(api, box);
    load(api);
    return box;
  }
  function slot(api, engine, weightsHere) {
    const box = el("div", "ve-slot"), s = { root: box, engine, weightsHere: weightsHere !== false };
    slots.add(s);
    paintSlot(api, box, engine, s.weightsHere);
    if (!data) load(api);
    return box;
  }

  window.VoiceEnv = { settingsCard, slot };
})();

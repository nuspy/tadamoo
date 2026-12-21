"use strict";
/* Learn a skill: in Connectors > Skills, the switch that starts and stops the recording of what the person does on the PC (tadamoo/learn). While it runs the person works in other
   windows, so the same commands are on the red indicator the recorder shows and on hot keys; here the switch shows how it goes. The server answers GET api/voice/learn
   ({active, status, recordings}) and takes POST api/voice/learn/start|stop|pause|resume|mark. Everything the server says enters the page as text. */
(function () {
  const POLL_MS = 1000;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick, id) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; if (id) b.id = id; return b; };
  const S = { info: null, note: { text: "", bad: false }, busy: false, name: "", mic: true, timer: 0 };
  const root = () => document.getElementById("learn-root");

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const msgOf = r => (r.data && r.data.error && r.data.error.message) || (r.status === 0 ? T("learn.offline") : `HTTP ${r.status}`);
  const clock = s => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

  const narrationText = n => !n || !n.state ? "" : " · " + (n.state === "done" ? T("learn.voice.done", n.total || 0) : n.state === "running" ? T("learn.voice.running", n.done || 0, n.total || 0) : T("learn.voice.unavailable", n.reason || ""));

  function paint() {
    const box = root();
    if (!box) return;
    const info = S.info, st = info && info.status, active = !!(info && info.active);
    const kids = [el("p", "vt-help", T("learn.intro"))];
    if (!active) {
      const name = el("input"); name.type = "text"; name.id = "learn-name"; name.placeholder = T("learn.name"); name.value = S.name; name.maxLength = 60;
      name.oninput = () => { S.name = name.value; };
      const row = el("div", "learn-row");
      row.append(name, btn(T("learn.start"), "primary", start, "learn-start"));
      const mic = el("input"); mic.type = "checkbox"; mic.id = "learn-mic"; mic.checked = S.mic; mic.onchange = () => { S.mic = mic.checked; };
      const micLabel = el("label", "learn-check"); micLabel.append(mic, el("span", "", T("learn.mic")));
      kids.push(row, micLabel);
    } else {
      const state = st && st.state === "starting" ? T("learn.state.starting") : st && st.paused ? T("learn.state.paused", clock(st.seconds || 0)) : T("learn.state.rec", clock((st && st.seconds) || 0), (st && st.events) || 0);
      const p = el("p", "learn-state", state);
      p.setAttribute("role", "status");
      kids.push(p);
      const row = el("div", "learn-row");
      row.append(btn(T("learn.stop"), "danger", stop, "learn-stop"), btn(st && st.paused ? T("learn.resume") : T("learn.pause"), "", () => send(st && st.paused ? "resume" : "pause"), "learn-pause"),
        btn(T("learn.variable"), "", () => send("mark", { name: "variable" }), "learn-mark"));
      kids.push(row, el("p", "vt-help", T("learn.hotkeys")));
      const need = ((st && st.notes) || []).filter(n => n.startsWith("needs_elevation:")).map(n => n.slice(16));
      if (need.length) kids.push(el("p", "vt-note", T("learn.elevation", need.join(", "))), btn(T("learn.elevate"), "", () => send("elevate"), "learn-elevate"));
      if (((st && st.notes) || []).includes("elevation_declined")) kids.push(el("p", "vt-help", T("learn.declined")));
      if (((st && st.notes) || []).includes("no_microphone")) kids.push(el("p", "vt-help", T("learn.nomic")));
      if (st && st.mic) kids.push(el("p", "vt-help", T("learn.sentences", st.sentences || 0)));
    }
    if (S.note.text) { const n = el("p", "vt-note", S.note.text); n.dataset.bad = S.note.bad ? "1" : "0"; n.setAttribute("role", S.note.bad ? "alert" : "status"); kids.push(n); }
    const av = el("details", "learn-av"); av.append(el("summary", "", T("learn.av.title")), el("p", "vt-help", T("learn.av.text")));
    kids.push(av);
    const list = (info && info.recordings) || [];
    if (list.length) {
      const h = el("h4", "vt-h", T("learn.list"));
      const ul = el("ul", "learn-list");
      list.slice(0, 5).forEach(r => {
        const li = el("li", "learn-item", `${r.name || T("learn.noname")} · ${(r.started || "").replace("T", " ").slice(0, 16)} · ${T("learn.events", r.events || 0)} · ${T("learn.state." + (r.state || "unknown"))}${narrationText(r.narration)}`);
        if (r.state === "stopped" && window.LearnReview) li.append(" ", btn(T("learn.review"), "", () => window.LearnReview.open(r.id)));
        ul.append(li);
      });
      kids.push(h, ul);
    }
    box.replaceChildren(...kids);
  }

  async function load() {
    const r = await api("GET", "api/voice/learn");
    if (r.ok) S.info = r.data; else S.note = { text: msgOf(r), bad: true };
    paint();
    clearTimeout(S.timer);
    const box = root();
    if (box && box.isConnected && S.info && S.info.active) S.timer = setTimeout(load, POLL_MS);
  }
  async function start() {
    S.note = { text: "", bad: false };
    const r = await api("POST", "api/voice/learn/start", { name: S.name, lang: LANG === "en" ? "en" : "it", mic: S.mic });
    if (!r.ok) S.note = { text: msgOf(r), bad: true }; else S.name = "";
    await load();
  }
  async function stop() {
    const r = await api("POST", "api/voice/learn/stop", {});
    S.note = r.ok ? { text: T("learn.stopped"), bad: false } : { text: msgOf(r), bad: true };
    await load();
  }
  async function send(cmd, body) {
    const r = await api("POST", "api/voice/learn/" + cmd, body || {});
    if (!r.ok) S.note = { text: msgOf(r), bad: true };
    await load();
  }

  window.LearnSkill = { mount() { paint(); load(); } };
  document.addEventListener("DOMContentLoaded", () => {
    const box = root();
    if (!box) return;
    paint();
    document.addEventListener("tadamoo:cx-sub", e => { if (e && e.detail === "skill") load(); });
    load();
  });
})();

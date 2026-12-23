"use strict";
/* The one progress bar of every download and install of the program: a bar that fills, what is done of the total (bytes and parts), the phase, the parts that are
   done, running, waiting and failed, the error with a Retry, and a Stop. A page gives it the state it has and it draws the same thing everywhere; it keeps no
   state of its own.
   window.ProgressBar.render({ id, title, phase, done, total, estimated, speed, eta, parts, error, onRetry, onStop, note })
     phase: "waiting" | "download" | "install" | "verify" | "start" | "done" | "failed" | "cancelled"
     done/total: bytes (total 0 or missing: the bar runs without a fill and says so); estimated: the total is an expectation, not a measure
     parts: [{ name, state: "done" | "running" | "pending" | "failed", bytes }]
   window.ProgressBar.fromDownload(status), .fromJob(job) turn what the server says into that shape. Everything given enters the page as text. */
(function () {
  const GIB = 1e9, MIB = 1e6;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const size = n => n >= GIB / 10 ? T("pb.gb", (n / GIB).toFixed(1)) : T("pb.mb", Math.max(0, Math.round(n / MIB)));
  const clock = s => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? T("pb.eta.h", h, m) : m ? T("pb.eta.m", m) : T("pb.eta.s", s); };
  const GLYPH = { done: "✓", running: "…", pending: "·", failed: "✗" };

  function render(s) {
    const box = el("div", "pb"), total = Number(s.total) || 0, done = Math.min(Number(s.done) || 0, total || Infinity);
    const phase = s.phase || "download", running = ["waiting", "download", "install", "verify", "start"].includes(phase);
    const frac = typeof s.fraction === "number" && !total ? Math.max(0, Math.min(1, s.fraction)) : null;        // work with no byte count (a conversion, a check): only a share
    const pct = total ? Math.floor(100 * done / total) : frac != null ? Math.floor(100 * frac) : phase === "done" ? 100 : 0;
    if (s.id) box.id = s.id;
    box.dataset.phase = phase;
    const head = el("div", "pb-head");
    head.append(el("strong", "pb-title", s.title || ""), el("span", "pb-phase", T("pb.phase." + phase)));
    box.append(head);
    const bar = el("div", "pb-bar" + (running && !total && frac == null ? " pb-run" : ""));
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuemin", "0"); bar.setAttribute("aria-valuemax", "100");
    bar.setAttribute("aria-label", (s.title || "") + " " + T("pb.phase." + phase));
    if (total || frac != null || phase === "done") bar.setAttribute("aria-valuenow", String(pct));
    const fill = el("div", "pb-fill"); fill.style.width = pct + "%"; bar.append(fill);
    box.append(bar);
    const bits = [];
    if (total) bits.push(T("pb.of", size(done), (s.estimated ? "≈ " : "") + size(total), pct));
    else if (frac != null) bits.push(pct + "%");
    else if (running) bits.push(T("pb.unknown"));
    if (s.step) bits.push(s.step);
    const parts = s.parts || [];
    if (parts.length) bits.push(T("pb.parts", parts.filter(p => p.state === "done").length, parts.length));
    if (s.speed > 1 && running) bits.push(T("pb.speed", (s.speed / MIB).toFixed(1)));
    if (s.eta != null && s.eta >= 0 && running) bits.push(T("pb.eta", clock(s.eta)));
    if (bits.length) box.append(el("p", "pb-line", bits.join("  ·  ")));
    if (s.note) box.append(el("p", "pb-note", s.note));
    if (parts.length > 1) {
      const det = el("details", "pb-parts");
      if (parts.some(p => p.state === "failed" || p.state === "running")) det.open = true;
      det.append(el("summary", "", T("pb.list")));
      const ul = el("ul", "");
      parts.forEach(p => {
        const li = el("li", "pb-part pb-" + p.state);
        li.append(el("span", "pb-glyph", GLYPH[p.state] || "·"), el("span", "pb-name", p.name), el("span", "pb-state", T("pb.part." + p.state) + (p.bytes ? " · " + size(p.bytes) : "")));
        ul.append(li);
      });
      det.append(ul);
      box.append(det);
    }
    if (s.error) {
      const err = el("p", "pb-error", s.error);
      err.setAttribute("role", "alert");
      box.append(err);
    }
    const acts = el("div", "pb-acts");
    if (running && s.onStop) { const b = el("button", "btn ghost", T("pb.stop")); b.type = "button"; b.onclick = s.onStop; if (s.id) b.id = s.id + "-stop"; acts.append(b); }
    if ((phase === "failed" || phase === "cancelled") && s.onRetry) { const b = el("button", "btn primary", T("pb.retry")); b.type = "button"; b.onclick = s.onRetry; if (s.id) b.id = s.id + "-retry"; acts.append(b); }
    if (acts.children.length) box.append(acts);
    return box;
  }

  // the server's description of a model download (serve/downloads.py)
  function fromDownload(d, hooks) {
    const phase = { running: "download", verifying: "verify", done: "done", failed: "failed", cancelled: "cancelled" }[d.phase] || "waiting";
    const err = d.error ? (LANG === "it" && d.error.it ? d.error.it : d.error.en) : "";
    return { id: (hooks || {}).id, title: d.name, phase, done: d.bytes_done, total: d.bytes_total, speed: d.speed_bps, eta: d.eta_s,
      parts: (d.parts || []).map(p => ({ name: p.name, state: p.state, bytes: p.bytes })), error: err, onStop: (hooks || {}).onStop, onRetry: (hooks || {}).onRetry };
  }

  // the server's description of an environment install job (serve/voice_engines_jobs.py)
  function fromJob(j, hooks) {
    const phase = { running: "install", done: "done", failed: "failed", cancelled: "cancelled" }[j.phase] || "waiting";
    return { id: (hooks || {}).id, title: (j.engines || []).join(", "), phase, done: j.bytes_done, total: j.bytes_total, estimated: j.estimated,
      parts: j.parts || [], error: j.phase === "failed" ? j.error || "" : "", note: (j.waiting || []).length ? T("ve.waiting", j.waiting.join(", ")) : "",
      onStop: (hooks || {}).onStop, onRetry: (hooks || {}).onRetry };
  }

  window.ProgressBar = { render, fromDownload, fromJob };
})();

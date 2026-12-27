"use strict";
/* "Work until done": the one command for long work, a button beside Send and its window. The switch (api/persistence) is one choice for every
   conversation, kept on the server: while it is on, the agent goes on by itself until what was asked is done and checked. The window also has the two
   ways of asking that need something said first: a goal followed point by point (target.js) and a text with its own length, language or glossary
   (longform.js). A request sent from the prompt box needs neither: its length and what it asks for are read from its words. */
(() => {
  const btn = document.getElementById("work-open"), dlg = document.getElementById("work-dlg"), box = document.getElementById("wk-on"), msg = document.getElementById("wk-msg");
  if (!btn || !dlg) return;
  const WAYS = ["auto", "goal", "long"], el = id => document.getElementById(id);
  let on = true;
  const status = t => { const s = el("chat-status"); if (s) s.textContent = t; };
  const long = () => !!(window.longAnswer && window.longAnswer.armed());
  function paint() {
    btn.textContent = T(on ? "wud.on" : "wud.off") + (long() ? ` · ${T("wk.long")}` : "");
    btn.title = T("wk.open.tip");
    btn.dataset.on = on ? "1" : "";
    box.checked = on;
  }
  async function load() {
    try {
      const r = await fetch("api/persistence", { cache: "no-store", headers: authHeaders() });
      if (r.ok) on = !!(await r.json()).on;
    } catch (e) { /* the server is not there yet: the default shows */ }
    paint();
  }
  box.onchange = async () => {
    msg.textContent = "";
    try {
      const r = await fetch("api/persistence", { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify({ on: box.checked }) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      on = !!(await r.json()).on;
      status(T(on ? "wud.now.on" : "wud.now.off"));
    } catch (e) { msg.textContent = T("wud.fail"); }
    paint();
  };
  function show(way) {
    WAYS.forEach(w => {
      const here = w === way, tab = el("wk-t-" + w);
      el("wk-" + w).hidden = !here;
      tab.setAttribute("aria-selected", String(here)); tab.tabIndex = here ? 0 : -1;
    });
    if (way === "goal" && window.targetPanel) window.targetPanel.show();
    if (way === "long" && window.longAnswer) window.longAnswer.show();
  }
  WAYS.forEach((w, n) => {
    const tab = el("wk-t-" + w);
    tab.onclick = () => show(w);
    tab.onkeydown = e => {
      const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      const next = WAYS[(n + step + WAYS.length) % WAYS.length];
      show(next); el("wk-t-" + next).focus();
    };
  });
  btn.onclick = () => {
    msg.textContent = "";
    if (!dlg.open) dlg.showModal();
    show(long() ? "long" : window.targetPanel && window.targetPanel.running() ? "goal" : "auto");
  };
  el("wk-close").onclick = () => dlg.close();
  document.addEventListener("tadamoo:lang", paint);
  document.addEventListener("tadamoo:longanswer", paint);
  paint();
  load();
})();

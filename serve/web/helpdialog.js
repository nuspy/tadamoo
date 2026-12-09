"use strict";
/* The Help button under the server address: opens the user manual (web/help/index.html) in a dialog of its own, loaded on the first opening. */
(function () {
  function start() {
    const open = document.getElementById("help-open"), dlg = document.getElementById("help-dlg"), frame = document.getElementById("help-frame");
    if (!open || !dlg || !frame) return;
    applyT(open); applyT(dlg);
    frame.title = T("help.title");
    const label = T("help.open");
    open.title = label; open.setAttribute("aria-label", label);
    open.addEventListener("click", () => {
      if (!frame.src) frame.src = "web/help/index.html";
      dlg.showModal();
    });
    document.getElementById("help-close").addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });
    dlg.addEventListener("close", () => open.focus());
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

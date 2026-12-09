"use strict";
/* The Help button under the server address: opens the user manual (web/help/index.html) in a dialog of its own, made on the first opening, so the page holds no frame until then. */
(function () {
  function start() {
    const open = document.getElementById("help-open"), dlg = document.getElementById("help-dlg");
    if (!open || !dlg) return;
    applyT(open); applyT(dlg);
    const label = T("help.open");
    open.title = label; open.setAttribute("aria-label", label);
    open.addEventListener("click", () => {
      if (!dlg.querySelector("iframe")) {
        const frame = document.createElement("iframe");
        frame.className = "helpdlg-frame"; frame.title = T("help.title"); frame.src = "web/help/index.html";
        dlg.append(frame);
      }
      dlg.showModal();
    });
    document.getElementById("help-close").addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });
    dlg.addEventListener("close", () => open.focus());
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

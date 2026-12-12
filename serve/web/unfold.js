"use strict";
/* Collapsible blocks of settings and forms are always open: their title stays as a heading and a click on it no longer folds them. The
   viewers of long content (reasoning and tool calls in a conversation, diffs, logs, commands, reports) keep folding: they match FOLD, or
   their page marks them data-fold. It only opens blocks and marks them: the pages keep drawing them as before. */
(function () {
  const FOLD = "[data-fold], .think, .atool, .agroup, .compacted, .orig, .diagram-src, .ac-cause, .um-file, .im-files, .sk-md, .psk-asked, .vtr-more";
  const OPEN = "details:not(" + FOLD + ")";

  function unfold(root) {
    const found = root.matches && root.matches(OPEN) ? [root, ...root.querySelectorAll(OPEN)] : root.querySelectorAll(OPEN);
    for (const d of found) {
      if (!d.classList.contains("unfolded")) {
        d.classList.add("unfolded");
        const sum = d.querySelector(":scope > summary");
        if (sum) { sum.setAttribute("role", "heading"); sum.setAttribute("aria-level", "3"); sum.tabIndex = -1; }
      }
      if (!d.open) d.open = true;               // a page that closes it again, or draws it closed, gets it opened
    }
  }

  // a click on the title of an open block does nothing; a control inside the title (a switch, a button) still works
  document.addEventListener("click", e => {
    const sum = e.target.closest("details.unfolded > summary");
    if (sum && !e.target.closest("input, button, select, textarea, a, label")) e.preventDefault();
  }, true);

  function start() {
    unfold(document);
    // only what changed is looked at: a conversation that streams adds nodes all the time
    new MutationObserver(list => {
      for (const m of list) {
        if (m.type === "attributes") { if (m.target.matches(OPEN)) unfold(m.target); continue; }
        for (const n of m.addedNodes) if (n.nodeType === 1) unfold(n);
      }
    })
      .observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["open"] });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

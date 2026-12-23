"use strict";
/* What is only help or a message is an icon with a tooltip: the hint of the message box is the tooltip of the box, the line the voice writes (an error, a state) is an icon
   whose tooltip is that line, and a button drawn as an icon alone says what it is on hover. The words stay in the page for a screen reader. */
(() => {
  const mirror = (from, to, attr) => {
    const src = document.getElementById(from), dst = document.getElementById(to);
    if (!src || !dst) return;
    const copy = () => { const t = (src.textContent || "").trim(); if (t) dst.setAttribute(attr, t); else dst.removeAttribute(attr); };
    copy();
    new MutationObserver(copy).observe(src, { childList: true, characterData: true, subtree: true });
  };
  const nameIcons = () => {
    for (const b of document.querySelectorAll(".vcbtn")) {
      const t = (b.textContent || "").trim();
      if (t && b.title !== t) b.title = t;
    }
  };
  function start() {
    mirror("chat-hint", "prompt", "title");
    mirror("vc-state", "vc-state", "title");
    nameIcons();
    new MutationObserver(nameIcons).observe(document.getElementById("vc-bar") || document.body, { childList: true, characterData: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();

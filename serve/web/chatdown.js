"use strict";
/* The way to the end of a chat: while the last line shown is more than LINES lines above the end of the conversation, a round button with a down arrow appears over the
   composer; a click scrolls quickly to the end and the button goes. Both chats (Chat and Agent) use it, whichever is shown. */
(function () {
  const LINES = 20, SPEED_MS = 260;
  const boxes = ["msgs", "amsgs"].map(id => document.getElementById(id)).filter(Boolean);
  const composer = document.getElementById("composer");
  if (!boxes.length || !composer || !composer.parentNode) return;

  const host = document.createElement("div");
  host.className = "chat-down-host";
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "chat-down"; btn.hidden = true;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("width", "22"); svg.setAttribute("height", "22"); svg.setAttribute("aria-hidden", "true");
  const arrow = document.createElementNS(ns, "path");
  for (const [k, v] of Object.entries({ fill: "none", stroke: "currentColor", "stroke-width": "2.4", "stroke-linecap": "round", "stroke-linejoin": "round", d: "M12 5v13M6 13l6 6 6-6" })) arrow.setAttribute(k, v);
  svg.append(arrow); btn.append(svg);
  host.append(btn);
  composer.parentNode.insertBefore(host, composer);
  const words = () => (typeof T === "function" ? T("ch.down") : "Scroll to the end");
  const label = () => { btn.title = words(); btn.setAttribute("aria-label", words()); };
  label();
  document.addEventListener("tadamoo:lang", label);

  /* the same choice the chats make: the box when it scrolls by itself, else the page */
  const shown = () => boxes.find(b => !b.hidden && b.offsetParent !== null) || null;
  const scrollerOf = box => (box.scrollHeight > box.clientHeight + 1 && getComputedStyle(box).overflowY !== "visible") ? box : document.scrollingElement;
  const lineOf = box => { const l = parseFloat(getComputedStyle(box).lineHeight); return l > 0 ? l : (parseFloat(getComputedStyle(box).fontSize) || 16) * 1.6; };
  const left = s => s.scrollHeight - s.scrollTop - s.clientHeight;

  let raf = 0, flying = false;
  function paint() {
    const box = shown();
    host.style.setProperty("--composer-h", composer.offsetHeight + "px");
    if (!box) { btn.hidden = true; return; }
    const s = scrollerOf(box);
    btn.hidden = flying || left(s) / lineOf(box) <= LINES;
  }
  const soon = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; paint(); }); };

  btn.addEventListener("click", () => {
    const box = shown();
    if (!box) return;
    const s = scrollerOf(box), from = s.scrollTop, t0 = performance.now();
    flying = true; btn.hidden = true;
    const calm = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    const step = now => {
      const k = calm ? 1 : Math.min(1, (now - t0) / SPEED_MS), e = 1 - Math.pow(1 - k, 3);
      s.scrollTop = from + (s.scrollHeight - s.clientHeight - from) * e;
      if (k < 1) requestAnimationFrame(step);
      else { s.scrollTop = s.scrollHeight; flying = false; paint(); }
    };
    requestAnimationFrame(step);
  });

  for (const b of boxes) {
    b.addEventListener("scroll", soon, { passive: true });
    new MutationObserver(soon).observe(b, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["hidden", "open"] });
  }
  document.addEventListener("scroll", soon, { passive: true });
  window.addEventListener("resize", soon);
  if (window.ResizeObserver) { const ro = new ResizeObserver(soon); boxes.forEach(b => ro.observe(b)); ro.observe(composer); }
  new MutationObserver(soon).observe(boxes[0].parentNode, { attributes: true, subtree: true, attributeFilter: ["hidden"] });
  soon();
})();

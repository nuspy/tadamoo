"use strict";
/* The user manual: the search box hides the sections without the words, a picture opens larger in a dialog. */
(function () {
  const q = document.getElementById("q"), none = document.getElementById("none");
  const sections = [...document.querySelectorAll("main section")];
  const fold = s => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  q.addEventListener("input", () => {
    const words = fold(q.value).split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const s of sections) {
      const ok = words.every(w => fold(s.textContent).includes(w));
      s.hidden = !ok; if (ok) shown++;
    }
    none.hidden = shown > 0;
  });
  const zoom = document.getElementById("zoom"), zimg = document.getElementById("zimg");
  for (const img of document.querySelectorAll("figure img")) {
    img.tabIndex = 0;
    const open = () => { zimg.src = img.src; zimg.alt = img.alt; zoom.showModal(); };
    img.addEventListener("click", open);
    img.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
  }
  document.getElementById("zx").addEventListener("click", () => zoom.close());
  zoom.addEventListener("click", e => { if (e.target === zoom) zoom.close(); });
})();

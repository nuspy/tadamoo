"use strict";
/* The lists of models (Models > Basalt+ > Model, Download models) as compact rows: each model one line (its name, state, figures and its
   action), so four or five rows fit the list's box. The row the person picks (tap, Enter or Space) shows everything about the model in
   place; picking it again, or another, brings it back to one line. The pick is kept while the page redraws the list. It only adds classes
   and attributes: the pages keep drawing their cards as before. */
(function () {
  const LIST = "ul.mdl-list";
  const ROW = "li.mdl-card";
  const picked = new Map();                       // a list (its classes) -> the model picked in it
  const keyOf = li => li.dataset.id || li.dataset.path || ((li.querySelector(".mdl-h b") || {}).textContent || "");
  const listOf = ul => [...ul.classList].filter(c => c !== "mdl-rows" && !c.startsWith("ct-")).sort().join(".");

  function shape(ul) {
    ul.classList.add("mdl-rows");
    const want = picked.get(listOf(ul));
    for (const li of ul.children) {
      if (!li.matches(ROW)) continue;
      const on = !!want && keyOf(li) === want;
      if (li.tabIndex !== 0) li.tabIndex = 0;
      if (li.classList.contains("mdl-sel") !== on) li.classList.toggle("mdl-sel", on);
      const expanded = on ? "true" : "false";
      if (li.getAttribute("aria-expanded") !== expanded) li.setAttribute("aria-expanded", expanded);
    }
  }
  const shapeAll = () => { for (const ul of document.querySelectorAll(LIST)) shape(ul); };

  function pick(li) {
    const ul = li.parentElement, key = listOf(ul);
    picked.set(key, li.classList.contains("mdl-sel") ? "" : keyOf(li));
    shape(ul);
    if (window.CardTabs) window.CardTabs.refresh();   // the list's box takes the new row heights
  }

  document.addEventListener("click", e => {
    const li = e.target.closest("ul.mdl-rows > " + ROW);
    if (!li || e.target.closest("button, a, input, select, textarea, label, form, summary")) return;
    pick(li);
  });
  document.addEventListener("keydown", e => {
    if ((e.key !== "Enter" && e.key !== " ") || !e.target.matches("ul.mdl-rows > " + ROW)) return;
    e.preventDefault();
    pick(e.target);
  });

  let queued = false;
  function start() {
    shapeAll();
    new MutationObserver(() => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; shapeAll(); });
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

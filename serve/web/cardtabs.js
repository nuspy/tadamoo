"use strict";
/* Folder tabs over the containers of every page: where a page shows two or more containers stacked one under the other (the `section.sec` boxes
   of a sub-tab, or the cards a panel draws), a row of tabs shaped like folder ears goes above them and only the chosen one is shown; the choice is
   kept per page in this browser. The second-level sub-tabs stay as they are: these ears are a third level, drawn differently. A long container is
   laid out in two columns on a wide screen, and a long list inside it scrolls in its own box. Containers side by side (a grid or a row) and the
   Chat are left alone. It only adds classes and its tab rows: the pages keep drawing their containers as before. */
(function () {
  const BOX = "section.sec, section.vt-card";
  const SKIP = "#view-chat, [data-ct-skip]";
  const KEY = "tadamoo.cardtabs";
  const LONG = 0.9;                     // a container taller than this share of the window flows into columns
  const COL = 440;                      // the narrowest column, in CSS pixels
  const LIST_ITEMS = 8;                 // a list with more items than this, and taller than LIST_PX, scrolls in its box
  const LIST_PX = 360;
  let chosen = {};
  try { chosen = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { chosen = {}; }
  const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(chosen)); } catch (e) { /* this browser only */ } };
  let timer = 0, building = false, uid = 0;

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  function shown(box) {
    // shown by the page (its own `hidden`, its view, its sub-tab), whatever these tabs did
    return !box.hidden && !box.closest("[hidden]") && getComputedStyle(box.parentElement).display !== "none";
  }

  function titleOf(box) {
    const ref = (box.getAttribute("aria-labelledby") || "").split(/\s+/)[0];
    let h = ref && document.getElementById(ref);
    for (const sel of [":scope > .sh b", ":scope > h2", ":scope > h3", ":scope > header h3", ":scope > .vt-h", ":scope > div > .vt-h", ":scope > .sh"]) {
      if (h) break;
      h = box.querySelector(sel);
    }
    const text = (h && h.textContent) || box.getAttribute("aria-label") || "";
    return text.replace(/\s+/g, " ").trim();
  }

  function stacked(parent) {
    const cs = getComputedStyle(parent);
    if (cs.display.includes("grid")) return cs.gridTemplateColumns.trim().split(/\s+/).length <= 1;
    if (cs.display.includes("flex")) return cs.flexDirection.startsWith("column");
    return true;
  }

  function groups() {
    const byParent = new Map();
    for (const box of document.querySelectorAll(BOX)) {
      if (box.closest(SKIP) || !box.parentElement || !shown(box) || !titleOf(box)) continue;
      const list = byParent.get(box.parentElement) || [];
      list.push(box);
      byParent.set(box.parentElement, list);
    }
    return [...byParent].filter(([parent, boxes]) => boxes.length >= 2 && stacked(parent));
  }

  function keyOf(parent, boxes) {
    const view = parent.closest(".view");
    // the view and the sub-tab, not the titles: a container that comes or goes keeps the choice of the others
    return [(view && view.id) || "page", boxes[0].dataset.sub || parent.id || parent.className].join(":");
  }

  function tabsFor(parent, boxes, key) {
    let row = parent.querySelector(":scope > .ct-tabs[data-ct-key=\"" + CSS.escape(key) + "\"]");
    const titles = boxes.map(titleOf);
    let pick = chosen[key];
    if (!titles.includes(pick)) pick = titles[0];
    if (!row) {
      row = el("div", "ct-tabs"); row.setAttribute("role", "tablist"); row.dataset.ctKey = key;
      row.addEventListener("keydown", onKey);
    }
    if (row.nextElementSibling !== boxes[0]) parent.insertBefore(row, boxes[0]);
    row.replaceChildren();
    boxes.forEach((box, i) => {
      if (!box.id) box.id = "ct-box-" + (++uid);
      const on = titles[i] === pick;
      const tab = el("button", "ct-tab", titles[i]);
      tab.type = "button"; tab.setAttribute("role", "tab"); tab.setAttribute("aria-selected", on ? "true" : "false");
      tab.setAttribute("aria-controls", box.id); tab.tabIndex = on ? 0 : -1; tab.title = titles[i];
      tab.onclick = () => { chosen[key] = titles[i]; keep(); schedule(0); };
      row.append(tab);
      box.classList.toggle("ct-off", !on);
      box.classList.toggle("ct-on", on);
      box.setAttribute("role", "tabpanel");
      if (on) shape(box);
    });
    const gap = parseFloat(getComputedStyle(parent).rowGap) || 0;
    row.style.marginBottom = gap ? -(gap + 1) + "px" : "";
    return row;
  }

  function onKey(e) {
    const tabs = [...e.currentTarget.querySelectorAll(".ct-tab")], i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    const t = tabs[(next + tabs.length) % tabs.length];
    t.click();
    requestAnimationFrame(() => { const row = e.target.closest(".ct-tabs"); const again = row && row.querySelectorAll(".ct-tab")[(next + tabs.length) % tabs.length]; if (again) again.focus(); });
  }

  // the element whose children are the container's groups of settings: down through single wrappers, past the title bar
  function groupsOf(box) {
    let el = box;
    for (let depth = 0; depth < 6; depth++) {
      const kids = [...el.children].filter(c => !c.matches(".sh, .ct-tabs, [hidden], script, style") && getComputedStyle(c).display !== "none");
      if (kids.length !== 1) return kids.length >= 3 ? el : null;
      el = kids[0];
    }
    return null;
  }

  function shape(box) {
    // a long container flows its groups into as many columns as the width holds (each at least COL wide), top to bottom so a heading stays
    // with what follows it; tables, charts and boxes that already lay out their own columns are left alone. A long list scrolls in its box.
    for (const old of box.querySelectorAll(".ct-cols")) old.classList.remove("ct-cols");
    const target = groupsOf(box);
    if (target && !target.querySelector("table, canvas, svg, video, .ct-tabs, iframe")) {
      const cs = getComputedStyle(target);
      const ownGrid = cs.display.includes("grid") && cs.gridTemplateColumns.trim().split(/\s+/).length > 1;
      const ownRow = cs.display.includes("flex") && !cs.flexDirection.startsWith("column");
      const tall = box.getBoundingClientRect().height > window.innerHeight * LONG;
      if (!ownGrid && !ownRow && tall && target.getBoundingClientRect().width >= 2 * COL) {
        target.style.setProperty("--ct-gap", (parseFloat(cs.rowGap) || 0) + "px");
        target.classList.add("ct-cols");
      }
    }
    for (const list of box.querySelectorAll("ul, ol, table, [role='list']")) {
      if (list.closest(".ct-scroll") && !list.classList.contains("ct-scroll")) continue;
      const items = list.matches("table") ? list.querySelectorAll("tr").length : list.children.length;
      list.classList.toggle("ct-scroll", items > LIST_ITEMS && list.scrollHeight > LIST_PX);
    }
  }

  function build() {
    building = true;
    try {
      const live = new Set();
      for (const [parent, boxes] of groups()) live.add(tabsFor(parent, boxes, keyOf(parent, boxes)));
      for (const row of document.querySelectorAll(".ct-tabs")) {
        if (live.has(row)) continue;
        row.remove();
      }
      // a container no longer in a group (its sub-tab changed, it is alone now) is shown again
      for (const box of document.querySelectorAll(".ct-off, .ct-on")) {
        const row = box.parentElement && box.parentElement.querySelector(":scope > .ct-tabs");
        if (!row || !row.querySelector("[aria-controls=\"" + CSS.escape(box.id) + "\"]")) box.classList.remove("ct-off", "ct-on");
      }
    } finally {
      building = false;
    }
  }

  // A page that brings an element forward (scrolls to it, focuses it: the command palette, a "Change in ..." link) opens the folder tab of
  // every container that hides it, at once, so the element is there to see.
  function reveal(target) {
    let box = target && target.closest && target.closest(".ct-off");
    for (let guard = 0; box && guard < 6; guard++) {
      const row = box.parentElement && box.parentElement.querySelector(":scope > .ct-tabs");
      const tab = row && row.querySelector("[aria-controls=\"" + CSS.escape(box.id) + "\"]");
      if (!tab) { box.classList.remove("ct-off", "ct-on"); break; }
      chosen[row.dataset.ctKey] = tab.textContent; keep();
      build();
      box = target.closest(".ct-off");
    }
  }
  for (const [proto, name] of [[Element.prototype, "scrollIntoView"], [HTMLElement.prototype, "focus"]]) {
    const own = proto[name];
    proto[name] = function (...args) {
      if (this.closest && !building) {
        const box = this.closest(BOX);
        if (box && !box.classList.contains("ct-on") && !box.classList.contains("ct-off")) { clearTimeout(timer); build(); }   // tabs not drawn yet: draw them now
        if (this.closest(".ct-off")) reveal(this);
      }
      return own.apply(this, args);
    };
  }

  function schedule(ms) {
    clearTimeout(timer);
    timer = setTimeout(build, ms == null ? 150 : ms);
  }

  function ours(m) {
    const nodes = [...m.addedNodes, ...m.removedNodes];
    return nodes.length > 0 && nodes.every(n => n.nodeType === 1 && (n.classList.contains("ct-tabs") || n.classList.contains("ct-tab")));
  }

  function start() {
    new MutationObserver(list => {
      if (building) return;
      if (list.every(ours)) return;
      schedule();
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
    window.addEventListener("resize", () => schedule(250));
    schedule(0);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
  window.CardTabs = { refresh: () => schedule(0), reveal };
})();

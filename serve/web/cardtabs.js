"use strict";
/* Folder tabs over the containers of every page: one row of tabs shaped like folder ears per sub-tab, one ear per container, and only the
   chosen container is shown, across the whole width; the containers that are not chosen are hidden together with the columns that hold only
   them. The choice is kept per page in this browser. The second-level sub-tabs stay as they are: these ears are a third level, drawn
   differently. A container is laid out in as many columns as the width holds (the number depends on the width alone, never on how tall the content is
   or on a choice made in it), its columns keep the height they have had so what a choice adds does not move the rest, and a long list inside it scrolls in its own box. The Chat
   and anything marked data-ct-skip are left alone. It only adds classes and its tab rows: the pages keep drawing their containers as before. */
(function () {
  // a container, or a group of them a page marks with data-ct-group (one folder, titled by data-ct-title)
  const BOX = "section.sec, section.vt-card, section.vl-card, section.rg-box, div.me-block, [data-ct-group], .ldform fieldset.ldgroup, .ldform details.ldgroup, details.ldsafe";   // the last two: the groups of the engine's load form
  // the pages kept as they were drawn before the tabs: the Chat, Plans, Cron Jobs and every page of Monitor
  const SKIP = "#view-chat, #view-plans, #view-cron, #view-stats, #view-hardware, #view-logs, #view-security, #view-vram, [data-ct-skip], dialog";
  const NO_LIST_VIEW = "#view-chat";      // the conversation: its replies keep their lists as written
  const MINE = ["ct-off", "ct-on", "ct-wrap", "ct-flat", "ct-page", "ct-stack"];
  const KEY = "tadamoo.cardtabs";
  const reserved = new Map();           // per container and width: the tallest its columns have been, kept so that a shorter choice leaves the layout as it is
  const COL = 440;                      // the narrowest column, in CSS pixels
  const LIST_MAX = 5;                   // a list of more rows than this scrolls,
  const LIST_ROWS = 4.5;                // in a box this many rows tall: the half row says there is more
  // repeated items that are not a list in the markup but are shown as one; form fields, groups of them and plain paragraphs are not a list
  // where a list is left as drawn: the load form, the tabs, the text of a reply or a document, code and logs
  const NO_LIST = ".ldform, .ct-tabs, .msg, .msgs, .md, .bubble, pre, code, dialog, [data-ct-skip], .rl-log, .log, [role='log']";
  const NOT_ITEM = ".field, fieldset, details.ldgroup, label, input, select, textarea, button, p, h2, h3, h4, legend, section, .ct-tabs, .sh";
  const EVERY = 200;                    // at most one redraw in this many milliseconds while a page keeps changing
  let chosen = {};
  try { chosen = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { chosen = {}; }
  const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(chosen)); } catch (e) { /* this browser only */ } };
  let timer = 0, building = false, uid = 0, lastBuild = -1e9;

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const ourOwn = e => MINE.some(c => e.classList.contains(c));
  // a class is written only when it changes: rewriting the same one still counts as a change for the browser and for the page's observers
  const cls = (e, name, on) => { if (e.classList.contains(name) !== on) e.classList.toggle(name, on); };

  function shown(box, view) {
    // shown by the page (its `hidden`, its sub-tab, its own styles), whatever these tabs did
    for (let a = box; a && a !== view; a = a.parentElement) {
      if (a.hidden) return false;
      if (!ourOwn(a) && getComputedStyle(a).display === "none") return false;
    }
    return true;
  }

  function titleOf(box) {
    if (box.dataset.ctTitle) return box.dataset.ctTitle.trim();
    const ref = (box.getAttribute("aria-labelledby") || "").split(/\s+/)[0];
    let h = ref && document.getElementById(ref);
    for (const sel of [":scope > .sh b", ":scope > h2", ":scope > h3", ":scope > header h3", ":scope > .vt-h", ":scope > div > .vt-h", ":scope > legend", ":scope > summary", ":scope > details > summary", ":scope > .sh"]) {
      if (h) break;
      h = box.querySelector(sel);
    }
    const text = (h && h.textContent) || box.getAttribute("aria-label") || "";
    return text.replace(/\s+/g, " ").trim();
  }

  // The containers of a view that get an ear: a container holding two or more containers is a frame and its inner ones get the ears; one
  // holding a single inner container keeps the ear itself.
  function tabsOf(view) {
    const all = [...view.querySelectorAll(BOX)].filter(b => !b.closest(SKIP) && shown(b, view) && titleOf(b));
    const set = new Set(all);
    const inner = box => all.filter(b => b !== box && box.contains(b) && nearest(b) === box);
    const nearest = b => { for (let a = b.parentElement; a && a !== view; a = a.parentElement) if (set.has(a)) return a; return null; };
    const expand = box => { if (box.matches("[data-ct-group]")) return [box]; const kids = inner(box); return kids.length >= 2 ? kids.flatMap(expand) : [box]; };
    return all.filter(b => !nearest(b)).flatMap(expand);
  }

  function keyOf(view, boxes) {
    // the view and its sub-tab, not the titles: a container that comes or goes keeps the choice of the others
    const sub = boxes[0].closest("[data-sub]");
    return view.id + ":" + ((sub && view.contains(sub) && sub.dataset.sub) || "");
  }

  function multi(e) {
    const cs = getComputedStyle(e);
    if (cs.display.includes("grid")) return cs.gridTemplateColumns.trim().split(/\s+/).length > 1;
    if (cs.display.includes("flex")) return !cs.flexDirection.startsWith("column");
    return false;
  }

  function draw(view, boxes, marks) {
    const key = keyOf(view, boxes), titles = boxes.map(titleOf);
    let pick = chosen[key];
    if (!titles.includes(pick)) pick = titles[0];
    const on = boxes[titles.indexOf(pick)];
    boxes.forEach(b => { if (!b.id) b.id = "ct-box-" + (++uid); });

    let row = view.querySelector(".ct-tabs");
    if (!row) {
      row = el("div", "ct-tabs"); row.setAttribute("role", "tablist");
      row.addEventListener("keydown", onKey);
      row.addEventListener("click", e => {
        const tab = e.target.closest(".ct-tab");
        if (!tab) return;
        chosen[row.dataset.ctKey] = tab.dataset.title; keep();
        clearTimeout(timer); timer = 0; build();
      });
    }
    // the row goes right above the containers, in the smallest part of the page that holds them all: under what the page puts first (its own
    // sub-tabs, a filter, a heading), never above it
    let common = boxes[0].parentElement;
    while (common !== view && !boxes.every(b => common.contains(b))) common = common.parentElement;
    let top = boxes[0];
    while (top.parentElement && top.parentElement !== common) top = top.parentElement;
    if (row.nextElementSibling !== top) common.insertBefore(row, top);
    // the ears are drawn again only when they change, so a page that redraws itself many times a second never takes a tap away
    const sig = key + "\u0001" + titles.join("\u0001") + "\u0001" + boxes.map(b => b.id).join(",") + "\u0001" + pick;
    if (row.dataset.sig !== sig) {
      row.dataset.sig = sig; row.dataset.ctKey = key;
      const focused = row.contains(document.activeElement);
      row.replaceChildren(...boxes.map((box, i) => {
        const yes = box === on, tab = el("button", "ct-tab", titles[i]);
        tab.type = "button"; tab.dataset.title = titles[i]; tab.title = titles[i];
        tab.setAttribute("role", "tab"); tab.setAttribute("aria-selected", yes ? "true" : "false");
        tab.setAttribute("aria-controls", box.id); tab.tabIndex = yes ? 0 : -1;
        return tab;
      }));
      if (focused) row.querySelector('[aria-selected="true"]').focus();
    }

    marks.add(view).add(on);
    cls(view, "ct-page", true);
    cls(on, "ct-on", true); cls(on, "ct-off", false);
    if (on.tagName === "DETAILS" && !on.open) on.open = true;            // a collapsible group shown as a folder: its title is the ear, its fields show
    if (on.getAttribute("role") !== "tabpanel") on.setAttribute("role", "tabpanel");
    // what holds the chosen container widens; one that held it side by side with other containers becomes a single column, so the chosen
    // one takes the whole width (a list beside it, which is no container, stays beside it)
    for (let a = on.parentElement, path = on; a && a !== view; path = a, a = a.parentElement) {
      cls(a, "ct-off", false);
      cls(a, "ct-wrap", true); marks.add(a);
      const beside = [...a.children].some(c => c !== path && boxes.some(b => c.contains(b)));
      cls(a, "ct-flat", beside && (a.classList.contains("ct-flat") || multi(a)));
    }
    // every other container is hidden, together with the highest part of the page that holds it and not the chosen one
    for (const box of boxes) {
      if (box === on) continue;
      if (box.getAttribute("role") !== "tabpanel") box.setAttribute("role", "tabpanel");
      let top = box;
      while (top.parentElement && top.parentElement !== view && !top.parentElement.contains(on)) top = top.parentElement;
      cls(top, "ct-off", true); marks.add(top);
    }
    shape(on);
  }

  function onKey(e) {
    const tabs = [...e.currentTarget.querySelectorAll(".ct-tab")], i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    tabs[(next + tabs.length) % tabs.length].click();
    const row = e.currentTarget, again = row.querySelectorAll(".ct-tab")[(next + tabs.length) % tabs.length];
    if (again) again.focus();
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
    // Nothing is taken off to be measured: changing how a container is laid out rebuilds it, and that closes a drop-down open inside it.
    if (box.contains(document.activeElement) && document.activeElement !== document.body) return;   // the person is using it: leave it as it is
    const target = groupsOf(box);
    let cols = false;
    if (target && !target.querySelector("table, canvas, svg, video, .ct-tabs, iframe")) {
      const was = target.classList.contains("ct-cols");
      const wide = target.getBoundingClientRect().width >= 2 * COL;
      if (was) cols = wide;
      else {
        const cs = getComputedStyle(target);
        cols = wide && !multi(target);
        if (cols) { target.style.setProperty("--ct-gap", (parseFloat(cs.rowGap) || 0) + "px"); target.classList.add("ct-cols"); }
      }
      if (was && !cols) target.classList.remove("ct-cols");
      if (cols) reserve(box, target);
      else { target.style.removeProperty("--ct-h"); cls(target, "ct-measure", false); }
    }
    // a folder of two or more containers side by side that is long as a whole (a long one next to a short one): they go one under the other, each as
    // wide as the page, and each long one flows into columns: the width that was empty beside the long one is used and the page is not scrolled down
    let stacked = false, parts = [];
    if (!target && !cols && !box.querySelector("table, canvas, svg, video, iframe")) {
      parts = [...box.children].filter(c => c.matches(BOX) && !c.hidden && getComputedStyle(c).display !== "none");
      stacked = parts.length >= 2;
    }
    cls(box, "ct-stack", stacked);
    for (const old of box.querySelectorAll(".ct-cols")) if (old !== target || !cols) cls(old, "ct-cols", false);
    if (stacked) for (const p of parts) shape(p);                   // after the cleanup above: the columns of a part are its own
    scrollLists(box);
  }

  // The columns of a container keep the height they have had at this width: filled top to bottom up to that height, so a choice that makes a block
  // longer or shorter changes the length of its own column and moves nothing into another. The height grows only when the content no longer fits
  // in the columns the width holds (then the columns are balanced again, once); a new width starts again from the content.
  function reserve(box, target) {
    const key = (box.closest(".view") || {}).id + "|" + (box.id || titleOf(box)), width = Math.round(target.getBoundingClientRect().width);
    const seen = reserved.get(key);
    target.classList.add("ct-measure");
    target.style.setProperty("--ct-h", "auto");
    const balanced = Math.ceil(target.getBoundingClientRect().height);
    target.classList.remove("ct-measure");
    const height = seen && seen.width === width ? Math.max(seen.height, balanced) : balanced;
    reserved.set(key, { width, height });
    target.style.setProperty("--ct-h", height + "px");
  }

  // every long list of a part of the page scrolls in its own box
  function scrollLists(box) {
    for (const list of lists(box)) {
      if (list.parentElement.closest(".ct-scroll")) { cls(list, "ct-scroll", false); continue; }   // one scrolling box, not one inside another
      const h = rowsHeight(list);
      cls(list, "ct-scroll", h > 0);
      if (h > 0) list.style.setProperty("--ct-list-h", h + "px");
      else list.style.removeProperty("--ct-list-h");
    }
  }

  // the lists of a container: the ones the markup calls lists, and any element whose children are mostly the same repeated item
  function lists(box) {
    const found = new Set(box.querySelectorAll("ul, ol, table, [role='list']"));
    for (const e of box.querySelectorAll("div")) {
      const kids = [...e.children].filter(c => !c.hidden);
      if (kids.length <= LIST_MAX || kids.some(c => c.matches(NOT_ITEM) || c.querySelector(".field, fieldset"))) continue;
      const sig = c => c.tagName + "." + [...c.classList].filter(k => !k.startsWith("ct-")).sort().join(".");
      const counts = new Map();
      for (const c of kids) counts.set(sig(c), (counts.get(sig(c)) || 0) + 1);
      if (Math.max(...counts.values()) >= kids.length * 0.8) found.add(e);
    }
    return [...found].filter(l => !l.closest(NO_LIST) && l.offsetParent);
  }

  // the height of the first LIST_ROWS rows of a list, in CSS pixels; 0 when it has LIST_MAX rows or fewer. Items that sit side by side
  // (chips, a grid of cards) make one row; the scroll position does not change where an item sits in its list.
  function rowsHeight(list) {
    const items = list.matches("table") ? [...list.querySelectorAll("tr")] : [...list.children];
    const tops = [];
    for (const it of items) {
      if (it.hidden || !it.offsetParent) continue;
      if (!tops.length || it.offsetTop > tops[tops.length - 1].top + 1) tops.push({ top: it.offsetTop, h: it.offsetHeight });
    }
    const whole = Math.floor(LIST_ROWS);
    if (tops.length <= LIST_MAX) return 0;
    const pad = parseFloat(getComputedStyle(list).paddingTop) || 0;
    return Math.round(pad + tops[whole].top - tops[0].top + tops[whole].h * (LIST_ROWS - whole));
  }

  function build() {
    building = true;
    lastBuild = performance.now();
    try {
      const marks = new Set();
      for (const view of document.querySelectorAll(".view")) {
        const row = view.querySelector(".ct-tabs");
        const boxes = view.hidden || view.matches(SKIP) ? [] : tabsOf(view);
        if (boxes.length >= 2) draw(view, boxes, marks);
        else if (row) row.remove();
        if (!view.hidden && !view.matches(NO_LIST_VIEW)) scrollLists(view);   // the pages with no folders too
      }
      // what is no longer part of a row of tabs (its sub-tab changed, it is alone now) is shown as the page draws it
      for (const e of document.querySelectorAll(".ct-off, .ct-on, .ct-wrap, .ct-flat, .ct-page")) {
        if (marks.has(e)) {
          if (e.classList.contains("ct-off")) for (const c of ["ct-on", "ct-wrap", "ct-flat", "ct-page", "ct-cols", "ct-stack"]) cls(e, c, false);
        } else for (const c of MINE) cls(e, c, false);
      }
    } finally {
      building = false;
    }
  }

  // A page that brings an element forward (scrolls to it, focuses it: the command palette, a "Change in ..." link) opens the folder tab of
  // the container that holds it, at once, so the element is there to see.
  function reveal(target) {
    const view = target && target.closest && target.closest(".view");
    const row = view && view.querySelector(".ct-tabs");
    if (!row || !target.closest(".ct-off")) return;
    for (const tab of row.querySelectorAll(".ct-tab")) {
      const box = document.getElementById(tab.getAttribute("aria-controls"));
      if (box && box.contains(target)) { chosen[row.dataset.ctKey] = tab.dataset.title; keep(); build(); return; }
    }
  }
  for (const [proto, name] of [[Element.prototype, "scrollIntoView"], [HTMLElement.prototype, "focus"]]) {
    const own = proto[name];
    proto[name] = function (...args) {
      if (this.closest && !building && !this.closest(SKIP)) {
        const view = this.closest(".view");
        if (view && this.closest(BOX) && !view.classList.contains("ct-page")) { clearTimeout(timer); timer = 0; build(); }   // tabs not drawn yet
        if (this.closest(".ct-off")) reveal(this);
      }
      return own.apply(this, args);
    };
  }

  // a page that keeps changing is redrawn at most every EVERY ms (a pending redraw is never pushed back, so it always comes)
  function schedule(ms) {
    if (ms === 0) { clearTimeout(timer); timer = setTimeout(() => { timer = 0; build(); }, 0); return; }
    if (!timer) timer = setTimeout(() => { timer = 0; build(); }, ms == null ? EVERY : ms);
  }

  function ours(m) {
    const nodes = [...m.addedNodes, ...m.removedNodes];
    return nodes.length > 0 && nodes.every(n => n.nodeType === 1 && (n.classList.contains("ct-tabs") || n.classList.contains("ct-tab")));
  }

  function start() {
    new MutationObserver(list => {
      if (building) return;
      if (list.every(ours)) return;
      // a page that drew its containers again is laid out again at once, before the browser paints them without their folders and columns (a flash of
      // the page as it was drawn); one that keeps changing is redrawn at most every EVERY ms, the redraw it asked for never pushed back
      const fresh = list.some(m => [...m.addedNodes].some(n => n.nodeType === 1 && !n.closest(SKIP) && (n.matches(BOX) || n.querySelector(BOX))));
      if (fresh || performance.now() - lastBuild >= EVERY) { clearTimeout(timer); timer = 0; build(); } else schedule();
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "open"] });
    window.addEventListener("resize", () => schedule(250));
    schedule(0);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
  window.CardTabs = { refresh: () => schedule(0), reveal };
})();

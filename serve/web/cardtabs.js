"use strict";
/* Folder tabs over the containers of every page: one row of tabs shaped like folder ears per sub-tab, one ear per container, and only the
   chosen container is shown, across the whole width; the containers that are not chosen are hidden together with the columns that hold only
   them. The choice is kept per page in this browser. The second-level sub-tabs stay as they are: these ears are a third level, drawn
   differently. A container is laid out in as many columns as the width holds (the number depends on the width alone), and each block stays in the column where the person has
   seen it: what a choice adds or takes away only lengthens or shortens its own column, and a long list inside it scrolls in its own box. The Chat
   and anything marked data-ct-skip are left alone. It only adds classes and its tab rows: the pages keep drawing their containers as before. */
(function () {
  // a container, or a group of them a page marks with data-ct-group (one folder, titled by data-ct-title)
  const BOX = "section.sec, section.vt-card, section.vl-card, section.rg-box, div.me-block, [data-ct-group], .ldform fieldset.ldgroup, .ldform details.ldgroup, details.ldsafe";   // the last two: the groups of the engine's load form
  // the pages kept as they were drawn before the tabs: the Chat, Plans, Cron Jobs and every page of Monitor
  const SKIP = "#view-chat, #view-plans, #view-cron, #view-stats, #view-hardware, #view-logs, #view-security, #view-vram, [data-ct-skip], dialog";
  const NO_LIST_VIEW = "#view-chat";      // the conversation: its replies keep their lists as written
  const MINE = ["ct-off", "ct-on", "ct-wrap", "ct-flat", "ct-page", "ct-stack"];
  const KEY = "tadamoo.cardtabs";
  const layouts = new Map();            // per container and width: whether it is in columns, stacked, and the column of each block (see `layoutOf`)
  const SETTLE = 3000;                  // a page may still be filling itself for this long: until then, and until the person touches it, its blocks may be laid out anew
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

  // `plan`: what the saved arrangement says of this page (layout.js): the containers its row shows, in what order, the open one, whether there is a row
  function draw(view, all, marks, plan) {
    const boxes = plan ? plan.show : all;
    const key = keyOf(view, all), titles = boxes.map(titleOf);
    let pick = chosen[key];
    if (plan && plan.pick) pick = titleOf(plan.pick);
    if (!titles.includes(pick)) pick = titles[0];
    const on = boxes[titles.indexOf(pick)];
    boxes.forEach(b => { if (!b.id) b.id = "ct-box-" + (++uid); });

    let row = view.querySelector(".ct-tabs");
    if (plan && !plan.row) { if (row) row.remove(); } else {
    if (!row) {
      row = el("div", "ct-tabs"); row.setAttribute("role", "tablist");
      row.addEventListener("keydown", onKey);
      row.addEventListener("click", e => {
        const tab = e.target.closest(".ct-tab");
        if (!tab) return;
        chosen[row.dataset.ctKey] = tab.dataset.title; keep();
        if (window.Layout) window.Layout.picked(tab.dataset.lyNode);
        clearTimeout(timer); timer = 0; build();
      });
    }
    // the row goes right above the containers, in the smallest part of the page that holds them all: under what the page puts first (its own
    // sub-tabs, a filter, a heading), never above it
    let common = boxes[0].parentElement;
    while (common !== view && !all.every(b => common.contains(b))) common = common.parentElement;
    let top = all[0];
    while (top.parentElement && top.parentElement !== common) top = top.parentElement;
    if (row.nextElementSibling !== top) common.insertBefore(row, top);
    // the ears are drawn again only when they change, so a page that redraws itself many times a second never takes a tap away
    const sig = key + "\u0001" + titles.join("\u0001") + "\u0001" + boxes.map(b => b.id).join(",") + "\u0001" + pick + (plan ? "\u0001" + boxes.map(plan.ids).join("\u0001") : "");
    if (row.dataset.sig !== sig) {
      row.dataset.sig = sig; row.dataset.ctKey = key;
      const focused = row.contains(document.activeElement);
      row.replaceChildren(...boxes.map((box, i) => {
        const yes = box === on, tab = el("button", "ct-tab", titles[i]);
        tab.type = "button"; tab.dataset.title = titles[i]; tab.title = titles[i];
        tab.setAttribute("role", "tab"); tab.setAttribute("aria-selected", yes ? "true" : "false");
        tab.setAttribute("aria-controls", box.id); tab.tabIndex = yes ? 0 : -1;
        if (plan) tab.dataset.lyNode = plan.ids(box);
        return tab;
      }));
      if (focused) row.querySelector('[aria-selected="true"]').focus({ preventScroll: true });
      if (plan) row.dataset.lyParent = plan.parent; else delete row.dataset.lyParent;
    }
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
      const beside = [...a.children].some(c => c !== path && all.some(b => c.contains(b)));
      cls(a, "ct-flat", beside && (a.classList.contains("ct-flat") || multi(a)));
    }
    // every other container is hidden, together with the highest part of the page that holds it and not the chosen one
    for (const box of all) {
      if (box === on) continue;
      if (box.getAttribute("role") !== "tabpanel") box.setAttribute("role", "tabpanel");
      let top = box;
      while (top.parentElement && top.parentElement !== view && !top.parentElement.contains(on)) top = top.parentElement;
      cls(top, "ct-off", true); marks.add(top);
    }
    shape(on);
  }

  // the containers of a page all at once, in the columns saved for it; the ones that have a tab elsewhere stay out
  function all(view, boxes, show, marks, row) {
    if (row) row.remove();
    marks.add(view); cls(view, "ct-page", true);
    for (const b of boxes) {
      if (show.includes(b)) { cls(b, "ct-off", false); if (b.tagName === "DETAILS" && !b.open) b.open = true; continue; }
      let top = b;
      while (top.parentElement && top.parentElement !== view && !show.some(s => top.parentElement.contains(s))) top = top.parentElement;
      cls(top, "ct-off", true); marks.add(top);
    }
    window.Layout.together(view, show);
    show.forEach(shape);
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
  const visible = e => [...e.children].filter(c => !c.matches(".sh, .ct-tabs, [hidden], script, style") && getComputedStyle(c).display !== "none");
  function groupsOf(box, least) {
    let el = box;
    for (let depth = 0; depth < 6; depth++) {
      const kids = visible(el);
      if (kids.length !== 1) return kids.length >= least ? el : null;
      el = kids[0];
    }
    return null;
  }

  // the names of the blocks of a container, the same after the page has drawn them again: their id, else their title or label, else what they are
  function namesOf(kids) {
    const count = new Map();
    return kids.map(k => {
      const h = k.id && !k.id.startsWith("ct-box-") ? null : k.querySelector("label, legend, summary, h2, h3, h4, h5, b");
      const base = k.id && !k.id.startsWith("ct-box-") ? "#" + k.id : k.tagName + "|" + ((h || (/^(H\d|LEGEND|LABEL)$/.test(k.tagName) ? k : null) || { textContent: "" }).textContent || "").replace(/\s+/g, " ").replace(/\s*\(\d+\)\s*$/, "").trim().slice(0, 60);   // a count in the title is not part of the name
      count.set(base, (count.get(base) || 0) + 1);
      return base + "|" + count.get(base);
    });
  }

  // How a container is laid out at this width. It is decided from its content once: again only while the page is still filling itself and the person has not
  // touched it, or when most of its blocks are others. From then on a choice, a message or a longer block never changes it.
  function layoutOf(box) {
    const view = box.closest(".view"), sub = box.closest("[data-sub]"), width = Math.round(box.getBoundingClientRect().width);
    const key = [(view || {}).id, (sub && sub.dataset.sub) || box.dataset.ctSub || "", box.id && !box.id.startsWith("ct-box-") ? box.id : (box.matches("[data-ct-group]") ? "group " : "") + titleOf(box)].join("|");
    let l = layouts.get(key);
    if (!l || Math.abs(l.width - width) > 20) { l = { width, born: performance.now(), touched: false, cols: null, stacked: false, where: new Map() }; layouts.set(key, l); }
    box.dataset.ctLayout = key;
    return l;
  }
  const settled = l => l.cols !== null && (l.touched || performance.now() - l.born > SETTLE);

  function shape(box) {
    // a long container flows its groups into as many columns as the width holds (each at least COL wide), top to bottom so a heading stays
    // with what follows it; tables, charts and boxes that already lay out their own columns are left alone. A long list scrolls in its box.
    if (window.Layout && window.Layout.box(box)) {                                       // its columns are saved: layout.js has placed its blocks
      cls(box, "ct-stack", false);
      for (const old of [box, ...box.querySelectorAll(".ct-cols")]) if (old.classList.contains("ct-cols")) unplace(old);
      scrollLists(box);
      return;
    }
    const l = layoutOf(box);
    let target = groupsOf(box, settled(l) && l.cols ? 2 : 3);
    const kids = target ? visible(target) : [], names = namesOf(kids);
    const known = names.filter(n => l.where.has(n)).length;
    const keepIt = settled(l) && (!l.cols || known * 2 >= names.length);
    let cols;
    if (keepIt) cols = l.cols && !!target;
    else if (!target || target.querySelector("table, canvas, svg, video, .ct-tabs, iframe")) cols = false;
    else cols = target.getBoundingClientRect().width >= 2 * COL && (target.classList.contains("ct-cols") || !multi(target));
    if (cols) {
      if (!target.classList.contains("ct-cols")) { target.style.setProperty("--ct-gap", (parseFloat(getComputedStyle(target).rowGap) || 0) + "px"); target.classList.add("ct-cols"); }
      place(target, kids, names, l, keepIt);
    } else if (target && target.classList.contains("ct-cols")) unplace(target);
    // a folder of two or more containers side by side that is long as a whole (a long one next to a short one): they go one under the other, each as
    // wide as the page, and each long one flows into columns: the width that was empty beside the long one is used and the page is not scrolled down
    const parts = cols ? [] : [...box.children].filter(c => c.matches(BOX) && !c.hidden && getComputedStyle(c).display !== "none");
    const stacked = keepIt ? l.stacked && parts.length > 0 : !target && parts.length >= 2 && !box.querySelector("table, canvas, svg, video, iframe");
    l.cols = cols; l.stacked = stacked;
    cls(box, "ct-stack", stacked);
    for (const old of box.querySelectorAll(".ct-cols")) if ((old !== target || !cols) && !(stacked && parts.some(p => p.contains(old)))) unplace(old);
    if (stacked) for (const p of parts) shape(p);
    scrollLists(box);
  }

  function unplace(target) {
    cls(target, "ct-cols", false); cls(target, "ct-measure", false);
    for (const k of target.children) { cls(k, "ct-brk", false); cls(k, "ct-same", false); }
  }

  // Each block in its column: the first of a column carries the break. The columns are balanced once by the browser and read from where the blocks landed;
  // a block that was not there then takes the column of the block that stood at its place (a note that replaces a list), else stays with the one before it.
  function place(target, kids, names, l, keepIt) {
    if (!keepIt) {
      cls(target, "ct-measure", true);
      const lefts = kids.map(k => Math.round(k.getBoundingClientRect().left - (parseFloat(getComputedStyle(k).marginLeft) || 0)));
      cls(target, "ct-measure", false);
      l.where.clear();
      let col = 0;
      kids.forEach((k, i) => { if (i && lefts[i] > lefts[i - 1] + COL / 2) col++; l.where.set(names[i], col); });
    }
    let now = 0;
    const first = new Set();
    const was = keepIt && l.byIndex && l.byIndex.length === kids.length ? l.byIndex : null;
    const kind = l.kind || (l.kind = new Map());      // the column the last block of each kind stood in
    kids.forEach((k, i) => {
      const known = l.where.has(names[i]) ? l.where.get(names[i]) : keepIt && kind.has(k.tagName) ? kind.get(k.tagName) : was ? was[i] : undefined;
      const col = Math.max(now, known === undefined ? now : known);
      l.where.set(names[i], col);
      if (col > now && i) first.add(k);
      now = col;
    });
    kids.forEach((k, i) => kind.set(k.tagName, l.where.get(names[i])));
    l.byIndex = kids.map((k, i) => l.where.get(names[i]));
    for (const k of target.children) { cls(k, "ct-brk", first.has(k)); cls(k, "ct-same", !first.has(k)); }
  }

  // the person uses a container, or a control of its page: from now on its layout is the one they see (a filter that redraws a list is not inside the list)
  for (const what of ["pointerdown", "keydown", "change"]) document.addEventListener(what, e => {
    for (let b = e.target && e.target.closest && e.target.closest("[data-ct-layout]"); b; b = b.parentElement && b.parentElement.closest("[data-ct-layout]")) {
      const l = layouts.get(b.dataset.ctLayout);
      if (l) l.touched = true;
    }
    const view = e.target && e.target.closest && e.target.closest(".view");
    if (view && view.id) for (const [key, l] of layouts) if (key.startsWith(view.id + "|")) l.touched = true;
  }, true);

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
      const marks = new Set(), L = window.Layout;
      if (L) L.begin();
      for (const view of document.querySelectorAll(".view")) {
        const row = view.querySelector(".ct-tabs");
        const boxes = view.hidden || view.matches(SKIP) ? [] : tabsOf(view);
        const plan = L && !view.hidden ? L.ears(boxes) : null;
        if (plan && plan.together && plan.show.length) all(view, boxes, plan.show, marks, row);
        else if (boxes.length >= 2 && !(plan && !plan.show.length)) draw(view, boxes, marks, plan);
        else {
          if (row) row.remove();
          if (L && !view.hidden) boxes.forEach(L.box);
        }
        if (!view.hidden && !view.matches(NO_LIST_VIEW)) scrollLists(view);   // the pages with no folders too
      }
      // what is no longer part of a row of tabs (its sub-tab changed, it is alone now) is shown as the page draws it
      for (const e of document.querySelectorAll(".ct-off, .ct-on, .ct-wrap, .ct-flat, .ct-page")) {
        if (marks.has(e)) {
          if (e.classList.contains("ct-off")) for (const c of ["ct-on", "ct-wrap", "ct-flat", "ct-page", "ct-cols", "ct-stack"]) cls(e, c, false);
        } else for (const c of MINE) cls(e, c, false);
      }
      if (L) L.end();
    } finally {
      building = false;
    }
  }

  // A page that brings an element forward (scrolls to it, focuses it: the command palette, a "Change in ..." link) opens the folder tab of
  // the container that holds it, at once, so the element is there to see.
  function reveal(target) {
    const view = target && target.closest && target.closest(".view");
    const row = view && view.querySelector(".ct-tabs");
    if (view && target.closest(".ct-off") && window.Layout) { const box = tabsOf(view).find(b => b.contains(target)); if (box && window.Layout.reveal(box)) return; }
    if (!row || !target.closest(".ct-off")) return;
    for (const tab of row.querySelectorAll(".ct-tab")) {
      const box = document.getElementById(tab.getAttribute("aria-controls"));
      if (box && box.contains(target)) { chosen[row.dataset.ctKey] = tab.dataset.title; keep(); if (window.Layout) window.Layout.picked(tab.dataset.lyNode); build(); return; }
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
  window.CardTabs = { refresh: () => schedule(0), now: () => { clearTimeout(timer); timer = 0; build(); }, reveal, titleOf, groupsOf, tabsOf };
})();

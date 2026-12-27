"use strict";
/* The saved arrangement of the interface (layoutdata.js): where each tab stands in the tree of tabs, in how many columns a page or a container is
   laid out, and the order of what is in them. With nothing saved it does nothing: the strips of app.js, subtabs.js, providers.js and cardtabs.js are used
   as they are. With a tree saved, the strips are drawn here from the tree, and the old ones stay in the page, hidden, so what opens a page by their buttons works.
   A tab never moves the page it opens: it only opens it. The blocks are placed with a grid and never moved in the document, so a page that draws itself
   again finds everything where it left it.

   The names of the nodes:  v:VIEW   s:GROUP/PAGE   e:PAGE#CONTAINER (one container of a page, PAGE being one of the first two)   =NODE (the content of a node
   that has other tabs under it). */
window.Layout = (() => {
  const GAP = 16, COL = 440, SETTLE = 3000;
  const clone = x => JSON.parse(JSON.stringify(x));
  const clean = d => ({ tabs: Array.isArray(d && d.tabs) ? d.tabs : null, blocks: (d && typeof d.blocks === "object" && d.blocks) || {} });
  let data = clean(window.LAYOUT), editing = false, cur = "", going = false, drawn = "";
  const last = {}, live = {};                                        // per node: the child opened last; per page: the containers it has now
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const flat = s => String(s || "").replace(/\s+/g, " ").trim();
  const active = () => editing || !!data.tabs;

  /* ---- names that do not change with the language ---- */
  // what a text of the program can look like on the page: whole, or up to the first value put into it
  const bare = s => flat(s).replace(/\s*[:：]$/, "");
  const saysAll = k => { const whole = (STRINGS[LANG] && STRINGS[LANG][k]) ?? STRINGS.en[k] ?? k, i = whole.indexOf("{"); return i > 3 ? [bare(whole), bare(whole.slice(0, i))] : [bare(whole)]; };
  let texts = null;
  function keysOf(text) {
    if (!texts) {
      texts = new Map();
      for (const k of new Set([...Object.keys(STRINGS.en), ...Object.keys(STRINGS[LANG] || {})])) for (const t of saysAll(k)) { if (!texts.has(t)) texts.set(t, []); texts.get(t).push(k); }
    }
    return (texts.get(bare(text)) || []).slice(0, 8);
  }
  const ownId = e => e.id && !e.id.startsWith("ct-box-") ? e.id : "";
  function textOf(e) {
    const h = /^(H\d|LEGEND|LABEL|BUTTON|SUMMARY)$/.test(e.tagName) ? e : e.querySelector("label, legend, summary, h2, h3, h4, h5, b, button");
    if (!h || h === e || !/^(P|DIV|SPAN|LI)$/.test(e.tagName)) return lead(h || e);
    return e.firstChild && e.firstChild.nodeType === 3 && flat(e.firstChild.data) ? lead(e) : lead(h);        // "Read as: <b>a value</b>" is called by its words, not by the value
  }
  function lead(e) {
    for (const c of e.childNodes) if (c.nodeType === 3 && flat(c.data)) return bare(c.data); else if (c.nodeType === 1 && flat(c.textContent)) return bare(c.textContent);
    return "";
  }
  const nameFor = (id, text, tag) => id ? "#" + id : keysOf(text).length ? "t:" + keysOf(text).join(",") : "x:" + tag + ":" + text.slice(0, 80);
  const says = (name, text) => name.startsWith("t:") && name.slice(2).split(",").some(k => saysAll(k).includes(bare(text)));
  // what each of some siblings is called: a second one of the same name gets "~2"
  function namesOf(list) {
    const seen = new Map();
    return list.map(e => {
      const base = nameFor(ownId(e), textOf(e), e.tagName), n = (seen.get(base) || 0) + 1;
      seen.set(base, n);
      return n > 1 ? base + "~" + n : base;
    });
  }
  // the element of `list` a saved name means, in whatever language the page is
  function indexOfName(list, names, name) {
    const at = names.indexOf(name);
    if (at >= 0) return at;
    const [, base, nth] = /^(.*?)(?:~(\d+))?$/s.exec(name);
    let left = Number(nth || 1);
    for (let i = 0; i < list.length; i++) if (says(base, textOf(list[i])) && --left === 0) return i;
    return -1;
  }
  const titleOf = b => window.CardTabs ? window.CardTabs.titleOf(b) : textOf(b);
  const boxName = b => nameFor(ownId(b) || (b.getAttribute("aria-labelledby") || "").split(/\s+/)[0], titleOf(b), b.tagName);
  const isBox = (b, name) => boxName(b) === name || says(name, titleOf(b));

  /* ---- the tree of the tabs ---- */
  const nav = () => document.querySelector(".bar .tabs");
  const order0 = [...nav().querySelectorAll(".tab[data-view]")];                                  // the first level as the page came
  const strip = () => document.querySelector("#view-loader > .subtabs");
  function base() {
    return order0.map(b => {
      const v = b.dataset.view, n = { id: "v:" + v };
      if (v === "loader") n.kids = [...strip().querySelectorAll(".subtab[role=tab]")].map(s => ({ id: "s:loader/" + s.id.slice(4) }));
      else if (window.SUBTABS && window.SUBTABS[v]) n.kids = window.SUBTABS[v].map(i => ({ id: `s:${v}/${i.id}` }));
      return n;
    });
  }
  const walk = (list, f, parent = null) => list.forEach((n, i) => { f(n, parent, i, list); if (n.kids) walk(n.kids, f, n); });
  const pageOf = id => id.startsWith("=") ? pageOf(id.slice(1)) : id.startsWith("e:") ? id.slice(2, id.indexOf("#")) : id;
  const earOf = id => { while (id.startsWith("=")) id = id.slice(1); return id.startsWith("e:") ? id.slice(id.indexOf("#") + 1) : ""; };

  // the saved tree with what this version has now: a tab that is gone is left out, a new one comes in where the program puts it
  function tree() {
    const own = base(), known = new Set(), placed = new Map();
    walk(own, n => known.add(n.id));
    if (!data.tabs) return { roots: own, at: placed, groups: groupsIn(own) };
    const keep = list => list.filter(n => n.id.startsWith("=") || known.has(pageOf(n.id))).map(n => ({ ...n, ...(n.kids ? { kids: keep(n.kids) } : {}) }));
    const roots = keep(data.tabs);
    walk(roots, (n, p) => placed.set(n.id, p));
    walk(own, (n, p, i, list) => {
      if (placed.has(n.id)) return;
      const there = p ? find(roots, p.id) : null, to = p ? (there.kids = there.kids || []) : roots;
      let at = to.length;
      for (let k = i - 1; k >= 0; k--) { const j = to.findIndex(x => x.id === list[k].id); if (j >= 0) { at = j + 1; break; } }
      const fresh = { id: n.id };
      to.splice(at, 0, fresh); placed.set(n.id, there);
    });
    return { roots, at: placed, groups: groupsIn(own) };
  }
  const groupsIn = own => new Set(own.filter(n => n.kids && n.kids.length).map(n => n.id));      // the tabs that hold pages and have none of their own
  function find(list, id) { let hit = null; walk(list, n => { if (n.id === id) hit = n; }); return hit; }
  function pathTo(list, id, before = []) {
    for (const n of list) {
      if (n.id === id) return [...before, n];
      const p = n.kids && pathTo(n.kids, id, [...before, n]);
      if (p) return p;
    }
    return null;
  }

  // the same for the tab that is open, which may be one that nobody has placed
  function pathOf(list, id) {
    const p = pathTo(list, id);
    if (p || !id) return p || [];
    const page = pageOf(id), up = page !== id && pathTo(list, page);
    return up ? [...up, { id }] : [];
  }

  function label(n) {
    const id = n.id.replace(/^=+/, "");
    if (id.startsWith("v:")) { const b = nav().querySelector(`.tab[data-view="${id.slice(2)}"]`); return b ? flat(b.textContent) : id; }
    if (id.startsWith("s:loader/")) { const b = document.getElementById("sub-" + id.slice(9)); return b ? flat(b.textContent) : id; }
    if (id.startsWith("s:")) { const [g, i] = id.slice(2).split("/"), it = ((window.SUBTABS || {})[g] || []).find(x => x.id === i); return it ? it.label() : id; }
    const name = earOf(id), now = (live[pageOf(id)] || []).find(x => x.name === name || says(name, x.title));
    if (now) return now.title;
    if (n.t && n.t.length) return T(n.t[0]);
    if (name.startsWith("t:")) return T(name.slice(2).split(",")[0]);
    return n.text || name;
  }

  // the tabs under a node, as they are shown: for a page, also the containers it has and nobody has placed
  function kidsOf(n, t) {
    if (!n.kids) return [];
    const have = live[n.id], out = [], whole = atOnce(n.id);
    if (whole && !mixed(n)) return [];
    for (const k of n.kids) {
      if (whole && (own(n, k) || k.id === "=" + n.id)) { if (!out.some(x => x.id === "=" + n.id)) out.push({ id: "=" + n.id }); continue; }       // its containers are one tab
      if (k.id.startsWith("e:") && pageOf(k.id) === n.id && have && !have.some(x => x.name === earOf(k.id) || says(earOf(k.id), x.title))) continue;     // not on the page now
      if (t.groups.has(k.id) && !editing && !kidsOf(k, t).length) continue;                       // nothing left in it
      out.push(k);
    }
    if (whole && !out.some(x => x.id === "=" + n.id)) out.unshift({ id: "=" + n.id });
    for (const x of (!whole && have) || []) if (!placeOf(n.id, x, t)) out.push({ id: `e:${n.id}#${x.name}` });
    return out;
  }
  const atOnce = page => !!(data.blocks[page] && data.blocks[page].together);                      // the containers of the page show all together
  // the node of a container of a page, when it has been placed
  function placeOf(page, x, t) {
    const id = `e:${page}#${x.name}`;
    if (t.at.has(id)) return id;
    for (const k of t.at.keys()) if (k.startsWith(`e:${page}#`) && says(earOf(k), x.title)) return k;
    return "";
  }
  const own = (n, k) => k.id.startsWith("e:") && pageOf(k.id) === n.id;
  const mixed = n => !!n.kids && n.kids.some(k => !own(n, k));                                    // a page with other tabs beside its containers: its row stands with the strips

  /* ---- opening ---- */
  function pageNow() {
    if (viewOn === "loader") { const b = strip().querySelector('.subtab[role=tab][aria-selected="true"]'); return b ? "s:loader/" + b.id.slice(4) : "v:loader"; }
    const b = document.querySelector('#viewsub:not([hidden]) .subtab[aria-selected="true"]');
    const group = TAB_OF[viewOn] || viewOn;
    return b && window.SUBTABS && window.SUBTABS[group] ? `s:${group}/${b.id.slice(4)}` : "v:" + viewOn;
  }
  function open(id) {
    const t = tree();
    let n = find(t.roots, id) || { id };
    for (let kids = kidsOf(n, t); kids.length; kids = kidsOf(n, t)) n = kids.find(k => k.id === last[n.id]) || kids[0];
    cur = n.id;
    const page = pageOf(cur);
    going = true;
    try {
      if (page !== pageNow()) {
        if (page.startsWith("s:loader/")) { if (viewOn !== "loader") view("loader"); const b = document.getElementById("sub-" + page.slice(9)); if (b) b.click(); }
        else if (page.startsWith("s:")) { const [g, i] = page.slice(2).split("/"); window.openPage(g, i); }
        else if (page !== "v:" + viewOn) view(page.slice(2));
      }
    } finally { going = false; }
    remember(t); draw();
    if (window.CardTabs) window.CardTabs.now();
  }
  function remember(t) {
    const path = pathOf(t.roots, cur);
    path.forEach((n, i) => { if (i) last[path[i - 1].id] = n.id; });
  }
  // a page was opened by something else (a link, a shortcut, the address): the tabs follow it
  function follow() {
    if (going || !active()) return;
    const page = pageNow();
    if (!cur || pageOf(cur) !== page) {
      const t = tree(), n = find(t.roots, page), kids = n ? kidsOf(n, t).filter(k => pageOf(k.id) === page) : [];
      const pick = kids.find(k => k.id === last[page]) || kids[0];
      cur = pick ? pick.id : page;
      remember(t);
    }
    draw();
  }

  /* ---- the strips ---- */
  let rows = null;
  function button(n, cls, on) {
    const b = el("button", cls, label(n));
    b.type = "button"; b.dataset.lyNode = n.id; b.title = b.textContent;
    b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1;
    return b;
  }
  function draw() {
    const on = active();
    document.body.classList.toggle("ly-on", on);
    if (!on) { if (drawn) undraw(); return; }
    const t = tree(), path = pathOf(t.roots, cur), top = nav();
    // the first level: the page's own buttons, in the saved order; a tab that came up from below gets a new one
    const want = t.roots.filter(n => editing || !t.groups.has(n.id) || kidsOf(n, t).length);
    const sig = JSON.stringify([LANG, editing, cur, want.map(n => [n.id, label(n)]), path.map(n => kidsOf(n, t).map(k => [k.id, label(k)]))]);
    if (sig === drawn) return;
    drawn = sig;
    top.dataset.lyParent = "";
    top.querySelectorAll(".tab:not([data-view])").forEach(b => b.remove());
    const views = new Map([...top.querySelectorAll(".tab[data-view]")].map(b => ["v:" + b.dataset.view, b]));
    const line = want.map(n => {
      const sel = path[0] === n, b = views.get(n.id) || button(n, "tab", sel);
      b.dataset.lyNode = n.id; b.classList.remove("ly-hide"); b.setAttribute("aria-selected", String(sel)); b.tabIndex = sel ? 0 : -1;
      views.delete(n.id);
      return b;
    });
    line.forEach((b, i) => { if (top.children[i] !== b) top.insertBefore(b, top.children[i] || null); });
    views.forEach(b => { b.classList.add("ly-hide"); delete b.dataset.lyNode; });
    // the levels under it
    if (!rows) { rows = el("div"); rows.id = "ly-rows"; document.getElementById("viewsub").after(rows); listen(rows); }
    const focused = rows.contains(document.activeElement) ? document.activeElement.dataset.lyNode : "";
    rows.replaceChildren();
    path.forEach((n, i) => {
      const kids = kidsOf(n, t);
      if (!kids.length || (!t.groups.has(n.id) && !mixed(n))) return;                              // a page with its own containers only: cardtabs.js draws their row, on the page
      const deep = i > 0, row = el("nav", deep ? "ct-tabs ly-deep" : "subtabs viewsub");
      row.setAttribute("role", "tablist"); row.dataset.lyParent = n.id;
      row.append(...kids.map(k => button(k, deep ? "ct-tab" : "btn subtab", path[i + 1] && path[i + 1].id === k.id)));
      const all = n.id === "v:loader" && strip().querySelector(".eng-all");
      if (all) { const b = el("button", "btn subtab eng-all", all.textContent); b.type = "button"; b.onclick = () => { all.click(); drawn = ""; draw(); }; row.append(b); }
      rows.append(row);
    });
    if (focused) { const b = [...rows.querySelectorAll("[data-ly-node]")].find(x => x.dataset.lyNode === focused); if (b) b.focus({ preventScroll: true }); }
    document.dispatchEvent(new CustomEvent("tadamoo:layout"));
  }
  function undraw() {
    drawn = "";
    if (rows) rows.replaceChildren();
    const top = nav();
    top.querySelectorAll(".tab:not([data-view])").forEach(b => b.remove());
    top.querySelectorAll(".tab").forEach(b => { b.classList.remove("ly-hide"); delete b.dataset.lyNode; });
    order0.forEach(b => top.append(b));
    delete top.dataset.lyParent;
    view(viewOn);
  }
  function listen(box) {
    box.addEventListener("click", e => {
      const b = e.target.closest("[data-ly-node], .tab[data-view]");
      if (!active() || !b || !box.contains(b)) return;
      e.preventDefault(); e.stopPropagation();
      open(b.dataset.lyNode || "v:" + b.dataset.view);
    }, true);
    box.addEventListener("keydown", e => {
      const b = e.target.closest("[data-ly-node]");
      if (!active() || !b) return;
      const line = [...b.parentElement.querySelectorAll("[data-ly-node]")], i = line.indexOf(b);
      const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: line.length - 1 }[e.key];
      if (to === undefined) return;
      e.preventDefault(); e.stopPropagation();
      const id = line[(to + line.length) % line.length].dataset.lyNode;
      open(id);
      const again = [...document.querySelectorAll("[data-ly-node]")].find(x => x.dataset.lyNode === id);
      if (again) again.focus();
    }, true);
  }

  /* ---- the containers of a page (called by cardtabs.js each time it lays a page out) ---- */
  // which containers show and whether they have a row of their own; null: as always
  function ears(boxes) {
    const page = pageNow(), now = boxes.map(b => ({ name: boxName(b), title: titleOf(b) }));
    const fresh = JSON.stringify(live[page]) !== JSON.stringify(now);
    live[page] = now;
    const together = atOnce(page);
    if (!active()) return together ? { show: boxes, together } : null;
    if (fresh) { follow(); drawn = ""; draw(); }
    const t = tree(), n = find(t.roots, page) || { id: page }, places = now.map(x => placeOf(page, x, t));
    const mine = boxes.filter((b, i) => !places[i] || t.at.get(places[i]) === n);
    const rank = b => { const p = places[boxes.indexOf(b)], i = p && n.kids ? n.kids.findIndex(k => k.id === p) : -1; return i < 0 ? 1e6 : i; };
    mine.sort((a, b) => rank(a) - rank(b) || boxes.indexOf(a) - boxes.indexOf(b));
    const ids = b => { const i = boxes.indexOf(b); return places[i] || `e:${page}#${now[i].name}`; };
    const name = pageOf(cur) === page ? earOf(cur) : "", at = name ? now.findIndex(x => x.name === name || says(name, x.title)) : -1;
    if (at >= 0 && !mine.includes(boxes[at])) return { show: [boxes[at]], pick: boxes[at], row: false, parent: page, ids };
    return { show: mine, pick: at >= 0 ? boxes[at] : null, row: !mixed(n), parent: page, ids, together: together && !name };
  }
  // the person chose a container on the row of the page
  function picked(id) { if (active() && id) { cur = id; remember(tree()); draw(); } }
  // something inside a container is brought forward: the tab that holds that container opens
  function reveal(box) {
    if (!active()) return false;
    const page = pageNow(), id = placeOf(page, { name: boxName(box), title: titleOf(box) }, tree());
    if (!id || id === cur) return false;
    open(id);
    return true;
  }

  /* ---- columns and places ---- */
  const placed = new Map();                                          // the containers laid out here -> what is in them
  const seen = new Map();                                            // per container and number of columns: the column of each block, once decided
  let pass = new Set();
  const watch = new ResizeObserver(list => { for (const at of new Set(list.map(e => holder(e.target)))) if (at) rowsOf(at); });
  const holder = e => { for (const [at, p] of placed) if (at === e || p.items.includes(e) || p.full.includes(e)) return at; return null; };

  function columns(plan, width) {
    let n = 1;
    if (plan.mode === "fixed") n = plan.n || 1;
    else if (plan.mode === "steps") n = 1 + (plan.from || []).filter(px => px > 0 && width >= px).length;
    else n = Math.min(plan.max || 4, Math.floor((width + GAP) / ((plan.min || COL) + GAP)));
    return Math.max(1, Math.min(8, n));
  }

  const inner = e => { const c = getComputedStyle(e); return e.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); };

  /* `items` in the columns of `plan` inside `at`; `full` are what goes across all of them: [element, before or after] */
  function arrange(at, items, plan, key, full = [], wraps = []) {
    const n = columns(plan, inner(at)), names = namesOf(items), cols = Array.from({ length: n }, () => []);
    const saved = plan.at && plan.at[n], left = new Set(items);
    if (saved) saved.slice(0, n).forEach((list, c) => list.forEach(name => { const i = indexOfName(items, names, name); if (i >= 0 && left.delete(items[i])) cols[c].push(items[i]); }));
    if (left.size) {
      if (!saved || left.size === items.length) balance(items, names, cols, `${key}|${n}`, at);
      else for (const e of items) if (left.has(e)) {                 // a block that was not there: after the one before it
        const before = items[items.indexOf(e) - 1], c = before ? cols.find(l => l.includes(before)) : cols[0];
        c.splice(before ? c.indexOf(before) + 1 : 0, 0, e);
      }
    }
    const old = placed.get(at);
    if (old) for (const e of [...old.items, ...old.full]) if (!items.includes(e) && !full.some(f => f[0] === e)) free(e);
    at.classList.add("ly-grid"); at.style.setProperty("--ly-n", n);
    wraps.forEach(w => w.classList.add("ly-wrap"));
    items.forEach(e => e.classList.add("ly-item")); full.forEach(([e]) => e.classList.add("ly-item"));
    placed.set(at, { cols, items, full: full.map(f => f[0]), top: full.filter(f => f[1] === "before").map(f => f[0]), end: full.filter(f => f[1] !== "before").map(f => f[0]), wraps, key, n, names });
    pass.add(at);
    [...items, ...full.map(f => f[0])].forEach(e => watch.observe(e));
    watch.observe(at);
    rowsOf(at);
  }
  // each block under the one before it in its column: the rows are one pixel tall, so a column never waits for the one beside it
  function rowsOf(at) {
    const p = placed.get(at);
    if (!p) return;
    if (at.clientWidth && p.width && p.width !== at.clientWidth) { p.width = at.clientWidth; if (window.CardTabs) window.CardTabs.refresh(); return; }
    p.width = at.clientWidth;
    const put = (e, col, row) => {                                   // col 0: across all the columns
      const h = e.hidden || !e.getClientRects().length ? 0 : Math.ceil(e.getBoundingClientRect().height / zoom(at)) + GAP, area = `${row} / ${col || 1} / span ${Math.max(1, h)} / ${col ? "auto" : "-1"}`;
      if (e.style.gridArea !== area && e.dataset.lyArea !== area) { e.style.gridArea = area; e.dataset.lyArea = area; }
      return row + h;
    };
    let row = 1;
    for (const e of p.top) row = put(e, 0, row);
    let low = row;
    p.cols.forEach((list, c) => { let r = row; for (const e of list) r = put(e, c + 1, r); low = Math.max(low, r); });
    for (const e of p.end) low = put(e, 0, low);
  }
  const zoom = e => { const w = e.offsetWidth, r = e.getBoundingClientRect().width; return w && r ? r / w : 1; };

  // blocks nobody has placed: in reading order, the columns about as tall as each other; decided once, so a choice on the page never moves them
  function balance(items, names, cols, key, at) {
    let l = seen.get(key);
    if (!l) { l = { born: performance.now(), touched: false, where: new Map() }; seen.set(key, l); at.dataset.lyKey = key; }
    at.dataset.lyKey = key;
    const known = names.filter(x => l.where.has(x)).length;
    if (!l.where.size || known * 2 < names.length || (!l.touched && performance.now() - l.born < SETTLE)) {
      const tall = items.map(e => e.getBoundingClientRect().height + GAP), whole = tall.reduce((a, b) => a + b, 0) / cols.length;
      l.where.clear();
      let sum = 0;
      items.forEach((e, i) => { l.where.set(names[i], Math.min(cols.length - 1, Math.floor((sum + tall[i] / 2) / (whole || 1)))); sum += tall[i]; });
    }
    let c = 0;
    items.forEach((e, i) => { c = l.where.has(names[i]) ? l.where.get(names[i]) : c; l.where.set(names[i], c); cols[c].push(e); });
  }
  for (const what of ["pointerdown", "keydown", "change"]) document.addEventListener(what, e => {
    for (let b = e.target && e.target.closest && e.target.closest("[data-ly-key]"); b; b = b.parentElement && b.parentElement.closest("[data-ly-key]")) { const l = seen.get(b.dataset.lyKey); if (l) l.touched = true; }
  }, true);

  function free(e) { e.classList.remove("ly-item"); e.style.gridArea = ""; delete e.dataset.lyArea; watch.unobserve(e); }
  function release(at) {
    const p = placed.get(at);
    if (!p) return;
    placed.delete(at);
    [...p.items, ...p.full].forEach(free);
    p.wraps.forEach(w => w.classList.remove("ly-wrap"));
    at.classList.remove("ly-grid"); at.style.removeProperty("--ly-n"); watch.unobserve(at);
  }

  const shows = e => !e.hidden && !e.matches("script, style, dialog") && getComputedStyle(e).display !== "none";
  // all the containers of a page at once, in columns
  function together(view, boxes) {
    const page = pageNow(), plan = data.blocks[page];
    if (!plan || !boxes.length) return false;
    let at = boxes[0].parentElement;
    while (at !== view && !boxes.every(b => at.contains(b))) at = at.parentElement;
    const full = [], wraps = [];
    let met = false;
    (function down(e) {
      for (const c of e.children) {
        if (boxes.includes(c)) met = true;
        else if (boxes.some(b => c.contains(b))) { wraps.push(c); down(c); }
        else if (shows(c)) full.push([c, met ? "after" : "before"]);
      }
    })(at);
    arrange(at, boxes, plan, page, full, wraps);
    return true;
  }
  const keyOf = (box, path) => `${pageNow()}#${boxName(box)}${path && path.length ? "/" + JSON.stringify(path) : ""}`;
  function plansOf(box) {
    const page = pageNow() + "#", out = [];
    for (const k of Object.keys(data.blocks)) {
      if (!k.startsWith(page)) continue;
      const cut = k.indexOf("/["), name = cut < 0 ? k.slice(page.length) : k.slice(page.length, cut);
      if (isBox(box, name)) out.push({ path: cut < 0 ? [] : JSON.parse(k.slice(cut + 1)), plan: data.blocks[k], key: k });
    }
    return out;
  }
  const blocksOf = box => window.CardTabs.groupsOf(box, 2);
  const visible = e => [...e.children].filter(c => !c.matches(".sh, .ct-tabs, script, style, legend") && shows(c));
  // the blocks of a container, and the pieces inside them; true when its columns are decided here
  function box(b) {
    let done = false;
    for (const { path, plan, key } of plansOf(b)) {
      if (!path.length) {
        const at = blocksOf(b);
        if (!at) continue;
        const items = visible(at);
        arrange(at, items, plan, key, [...at.children].filter(c => !items.includes(c) && c.tagName !== "LEGEND" && shows(c)).map(c => [c, "before"]));
        done = true;
      } else {
        let at = b;
        for (const name of path) { const kids = at ? [...at.children] : [], i = indexOfName(kids, namesOf(kids), name); at = i < 0 ? null : kids[i]; }
        if (at && plan.order) sort(at, plan.order);
      }
    }
    return done;
  }
  // the order of the pieces of one block, left where the page lays them out
  const sorted = new Set();
  function unsort(at) { sorted.delete(at); at.classList.remove("ly-pile"); for (const k of at.children) k.style.order = ""; }
  function sort(at, order) {
    sorted.add(at); pass.add(at);
    const kids = [...at.children], names = namesOf(kids), rank = new Map();
    order.forEach((name, i) => { const k = indexOfName(kids, names, name); if (k >= 0) rank.set(kids[k], i + 1); });
    if (!/flex|grid/.test(getComputedStyle(at).display)) at.classList.add("ly-pile");
    let n = 0;
    for (const k of kids) { n = rank.get(k) || n; k.style.order = n; }
  }
  // one laying out of every page has begun and ended: what is no longer laid out here goes back to how the page draws it
  function begin() { pass = new Set(); }
  function end() {
    for (const at of [...placed.keys()]) if (!pass.has(at) && (!at.isConnected || at.closest(".view:not([hidden])"))) release(at);
    for (const at of [...sorted]) if (!pass.has(at) && (!at.isConnected || at.closest(".view:not([hidden])"))) unsort(at);
  }

  /* ---- for the editor, which is no part of what is distributed ---- */
  function store() { const t = tree(); data.tabs = t.roots; return t; }
  const text = n => { const l = label(n), keys = n.id.startsWith("e:") ? keysOf(l) : []; return n.id.startsWith("e:") ? { id: n.id, ...(keys.length ? { t: keys } : { text: l }) } : { id: n.id }; };
  // moves a tab, with everything under it, under `parent` ("" is the first level) before the tab `before` ("": at the end)
  function move(id, parent, before) {
    if (id === parent || id === before) return false;
    const page = pageOf(id), t0 = store();
    let node = find(data.tabs, id);
    if (id.startsWith("=")) return false;
    if (node && node.kids && parent && find(node.kids, parent)) return false;                      // never into itself
    if (!node && !id.startsWith("e:")) return false;
    const expand = p => {                                                                          // the containers of a page become tabs of the tree
      if (p.kids || t0.groups.has(p.id)) { p.kids = p.kids || []; for (const x of live[p.id] || []) if (!placeOf(p.id, x, tree())) p.kids.push(text({ id: `e:${p.id}#${x.name}` })); return; }
      const now = !p.id.startsWith("e:") && live[p.id] || [];
      p.kids = now.filter(x => !placeOf(p.id, x, tree())).map(x => text({ id: `e:${p.id}#${x.name}` }));
      if (now.length < 2) p.kids = [{ id: "=" + p.id }];
    };
    if (id.startsWith("e:")) { const p = find(data.tabs, page); if (p && !node) { expand(p); node = find(data.tabs, id); } }
    if (!node) return false;
    const to = parent ? find(data.tabs, parent) : null;
    if (parent && !to) { const p = find(data.tabs, pageOf(parent)); if (!parent.startsWith("e:") || !p) return false; expand(p); return move(id, parent, before); }
    if (to) expand(to);
    let from = null;
    walk(data.tabs, (n, p, i, list) => { if (n.id === id) from = { p, list, i }; });
    if (!from) return false;
    from.list.splice(from.i, 1);
    if (from.p && from.p.kids.length === 1 && from.p.kids[0].id.startsWith("=")) delete from.p.kids;
    const list = to ? (to.kids = to.kids || [{ id: "=" + to.id }]) : data.tabs, at = before ? list.findIndex(n => n.id === before) : -1;
    list.splice(at < 0 ? list.length : at, 0, node);
    drawn = ""; open(id);
    return true;
  }

  listen(nav());
  for (const what of ["tadamoo:view", "tadamoo:sub", "tadamoo:lang", "basalt:models-sub"]) document.addEventListener(what, follow);
  if (strip()) new MutationObserver(() => { if (active() && viewOn === "loader") follow(); }).observe(strip(), { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-selected"] });
  follow();
  return {
    active, ears, picked, reveal, together, box, begin, end, open,
    edit: {
      on(yes) { editing = yes; if (yes) cur = ""; drawn = " "; if (active()) { follow(); } else draw(); if (window.CardTabs) window.CardTabs.now(); },
      get: () => clone(data.tabs ? data : { blocks: data.blocks }),
      set(d) { data = clean(clone(d)); seen.clear(); drawn = " "; if (active()) { if (cur && (!pathOf(tree().roots, cur).length || atOnce(pageOf(cur)))) cur = ""; follow(); } else draw(); if (window.CardTabs) window.CardTabs.now(); },
      move, page: pageNow, boxName, titleOf, keyOf, blocksOf, namesOf, visible, shows, current: () => cur, placed: at => placed.get(at), holder, label: id => label(find(tree().roots, id) || { id }),
      inside: (id, other) => { const n = find(tree().roots, id); return id === other || !!(n && n.kids && find(n.kids, other)); },
    },
  };
})();

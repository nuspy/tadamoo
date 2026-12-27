"use strict";
/* The owner's editor of the interface: tabs, containers and columns, single elements, styles. Nothing is kept before Save. It changes only the two things layout.js
   and the page read: the arrangement (Layout.edit) and the text of custom.css. */
(() => {
  const L = window.Layout.edit, clone = x => JSON.parse(JSON.stringify(x));
  const h = (tag, props = {}, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) if (k.startsWith("on")) e[k] = v; else if (k in e && k !== "list") e[k] = v; else e.setAttribute(k, v);
    kids.flat().forEach(k => { if (k != null) e.append(k); });
    return e;
  };
  const sheet = document.querySelector('link[href="web/custom.css"]'), live = h("style", { id: "ge-css" });
  let on = false, mode = "tabs", css = "", steps = [], at = 0, saved = 0, lost = false, picked = null, piece = false, drag = null, message = "", asking = false, scope = "all";

  /* ---- what is being edited, and the steps back ---- */
  const state = () => ({ layout: L.get(), css });
  function step() {                                                    // a change has been made: it can be taken back
    if (at < saved) lost = true;
    steps.length = at + 1; steps.push(JSON.stringify(state())); at++; asking = false;
    bar(); panel();
  }
  function go(to) {
    if (to < 0 || to >= steps.length) return;
    at = to;
    const s = JSON.parse(steps[at]);
    css = s.css; live.textContent = css; L.set(s.layout);
    bar(); panel(); outline();
  }
  const changes = () => lost ? Math.max(1, at) : Math.abs(at - saved);

  async function start() {
    const r = await fetch("web/custom.css", { cache: "no-store" });
    css = r.ok ? await r.text() : "";
    on = true; live.textContent = css; document.head.append(live); if (sheet) sheet.disabled = true;
    document.body.classList.add("ge-on");
    document.querySelectorAll("dialog[open]").forEach(d => d.close());
    L.on(true);
    steps = [JSON.stringify(state())]; at = saved = 0; lost = false; message = "";
    if (JSON.parse(steps[0]).layout.tabs === undefined) steps[0] = JSON.stringify(state());
    bar(); panel();
  }
  async function save() {
    message = "Salvo…"; bar();
    let r, data = {};
    try {
      r = await fetch("api/gui-editor/save", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(state()) });
      data = await r.json();
    } catch (e) { /* said below */ }
    const ok = !!(r && r.ok && data.saved);
    if (ok) { saved = at; lost = false; }
    message = ok ? "Salvato." : "Non salvato: " + ((data.error && data.error.message) || "il server non risponde") + ".";
    bar();
    return ok;
  }
  function leave(drop) {
    if (changes() && !drop) { asking = true; bar(); return; }
    if (drop) go(lost ? 0 : saved);
    if (drop && lost) { location.reload(); return; }
    on = false; asking = false; picked = null; message = "";
    document.body.classList.remove("ge-on"); L.on(false);
    outline(); bar(); panel();
    sheet && fetch("web/custom.css", { cache: "reload" }).then(() => { sheet.disabled = false; sheet.href = "web/custom.css?" + Date.now(); sheet.onload = () => { if (!on) live.remove(); }; });
  }
  window.addEventListener("beforeunload", e => { if (on && changes()) e.preventDefault(); });

  /* ---- the bar ---- */
  const ui = h("div", { id: "ge-bar", className: "ge-ui" }), side = h("div", { id: "ge-panel", className: "ge-ui", hidden: true });
  const line = h("div", { id: "ge-line", className: "ge-ui", hidden: true }), ghost = h("div", { id: "ge-ghost", className: "ge-ui", hidden: true }), frame = h("div", { id: "ge-frame", className: "ge-ui", hidden: true });
  document.body.append(frame, line, ghost, side, ui);
  const button = (text, onclick, cls = "", disabled = false, id = "") => h("button", { type: "button", className: "ge-b " + cls, onclick, disabled, ...(id ? { id } : {}) }, text);
  const MODES = [["tabs", "Schede"], ["boxes", "Contenitori"], ["parts", "Elementi"], ["style", "Stile"]];
  function bar() {
    if (!on) { ui.replaceChildren(button("✎ Inizia a modificare", start, "ge-main", false, "ge-start")); ui.dataset.on = "0"; return; }
    ui.dataset.on = "1";
    const n = changes();
    if (asking) {
      ui.replaceChildren(h("span", { className: "ge-note" }, n === 1 ? "C'è 1 modifica non salvata." : `Ci sono ${n} modifiche non salvate.`),
        button("Salva ed esci", async () => { if (await save()) leave(); }, "ge-main"), button("Butta le modifiche ed esci", () => leave(true), "", false, "ge-drop"), button("Continua a modificare", () => { asking = false; bar(); }));
      return;
    }
    ui.replaceChildren(
      h("div", { className: "ge-modes" }, MODES.map(([id, text]) => { const b = button(text, () => { mode = id; picked = null; outline(); bar(); panel(); }, mode === id ? "ge-on" : "", false, "ge-mode-" + id); b.setAttribute("aria-pressed", String(mode === id)); return b; })),
      button("↶ Annulla", () => go(at - 1), "", at === 0, "ge-undo"), button("↷ Ripeti", () => go(at + 1), "", at >= steps.length - 1, "ge-redo"),
      button(n ? `Salva (${n})` : "Salva", save, "ge-main ge-save", !n, "ge-save"), button("Esci", () => leave(), "", false, "ge-exit"),
      h("span", { className: "ge-note", role: "status", hidden: !message }, message));
  }

  /* ---- the panel at the side ---- */
  const HELP = {
    tabs: "Trascina una scheda dove vuoi: le sue sottoschede vengono con lei. Fermati mezzo secondo su una scheda e si apre, così puoi lasciarla tra le sue sottoschede. Sul bordo di una scheda la metti prima o dopo, al centro la metti dentro.",
    boxes: "Clicca un contenitore per scegliere le sue colonne, poi trascina i suoi blocchi. Qui sotto decidi anche se i contenitori di questa pagina stanno uno per scheda o tutti insieme.",
    parts: "Trascina ogni elemento dentro il suo contenitore, su e giù o da una colonna all'altra.",
    style: "Clicca un elemento della pagina e cambia il suo aspetto. Le schede restano cliccabili per cambiare pagina.",
  };
  const field = (text, input) => h("label", { className: "ge-f" }, h("span", {}, text), input);
  const num = (value, min, max, onset) => { const i = h("input", { type: "number", min, max, value }); i.onchange = () => { const v = Math.max(min, Math.min(max, Number(i.value) || min)); i.value = v; onset(v); }; return i; };
  function setPlan(key, change) {
    const d = L.get(), p = { ...(d.blocks[key] || {}) };
    change(p);
    if (!Object.keys(p).length) delete d.blocks[key]; else d.blocks[key] = p;
    L.set(d); step(); outline();
  }
  function columns(key, title) {
    const plan = L.get().blocks[key] || {}, kind = plan.mode || "none";
    const choose = v => setPlan(key, p => {
      delete p.n; delete p.min; delete p.max; delete p.from; p.mode = v;
      if (v === "none") { delete p.mode; delete p.at; } else if (v === "fixed") p.n = 2; else if (v === "auto") { p.min = 440; p.max = 3; } else p.from = [900, 1400, 0];
    });
    const radio = (v, text) => h("label", { className: "ge-r" }, h("input", { type: "radio", name: "ge-cols", value: v, checked: kind === v, onchange: () => choose(v) }), text);
    const more = [];
    if (kind === "fixed") more.push(field("Quante colonne", num(plan.n || 2, 1, 8, v => setPlan(key, p => { p.n = v; }))));
    if (kind === "auto") more.push(field("Larghezza minima di una colonna (px)", num(plan.min || 440, 120, 2000, v => setPlan(key, p => { p.min = v; }))), field("Al massimo quante colonne", num(plan.max || 3, 1, 8, v => setPlan(key, p => { p.max = v; }))));
    if (kind === "steps") [0, 1, 2].forEach(i => more.push(field(`${i + 2} colonne da (px, 0 = mai)`, num((plan.from || [])[i] || 0, 0, 6000, v => setPlan(key, p => { p.from = [0, 1, 2].map(k => k === i ? v : (p.from || [])[k] || 0); })))));
    return h("fieldset", { className: "ge-set" }, h("legend", {}, title), radio("none", "Come le disegna TaDaMoo"), radio("fixed", "Numero fisso"), radio("auto", "Dinamiche: si dividono quando c'è spazio"), radio("steps", "Dinamiche: decido io da quale larghezza"), ...more,
      plan.at ? button("Rimetti i blocchi al loro posto", () => setPlan(key, p => { delete p.at; })) : null);
  }
  function panel() {
    side.hidden = !on;
    if (!on) return;
    const page = L.page(), kids = [h("p", { className: "ge-help" }, HELP[mode])];
    if (mode === "boxes") {
      const plan = L.get().blocks[page] || {}, name = L.label(page);
      if (boxesNow().length > 1 || plan.together) {
        const r = (v, text) => h("label", { className: "ge-r" }, h("input", { type: "radio", name: "ge-together", checked: !!plan.together === v, onchange: () => setPlan(page, p => { if (v) { p.together = true; p.mode = p.mode || "auto"; p.min = p.min || 440; p.max = p.max || 3; } else for (const k of Object.keys(p)) delete p[k]; }) }), text);
        kids.push(h("fieldset", { className: "ge-set" }, h("legend", {}, `Contenitori di «${name}»`), r(false, "Uno per scheda"), r(true, "Tutti insieme, in colonne")));
      }
      if (plan.together) kids.push(columns(page, "Colonne della pagina"));
      if (picked && picked.isConnected) kids.push(columns(L.keyOf(picked), `Colonne di «${L.titleOf(picked) || "questo contenitore"}»`));
    }
    if (mode === "parts") {
      const r = (v, text) => h("label", { className: "ge-r" }, h("input", { type: "radio", name: "ge-piece", checked: piece === v, onchange: () => { piece = v; picked = null; outline(); panel(); } }), text);
      kids.push(h("fieldset", { className: "ge-set" }, h("legend", {}, "Che cosa sposti"), r(false, "I blocchi interi"), r(true, "I pezzi dentro un blocco")));
    }
    if (mode === "style") kids.push(...stylePanel());
    if (mode !== "style") kids.push(button("Rimetti tutto come l'originale", () => { L.set({ blocks: {} }); step(); }, "ge-reset", false, "ge-reset"));
    side.replaceChildren(h("div", { className: "ge-ph" }, h("b", {}, MODES.find(m => m[0] === mode)[1]), button("⇆", () => side.classList.toggle("ge-left"), "ge-flip")), ...kids);
    side.querySelector(".ge-flip").title = "Sposta il pannello dall'altra parte";
  }

  /* ---- what is on the page ---- */
  const viewNow = () => document.querySelector(".view:not([hidden])");
  const BOX = "section.sec, section.vt-card, section.vl-card, section.rg-box, div.me-block, [data-ct-group], .ldform fieldset.ldgroup, .ldform details.ldgroup, details.ldsafe";
  const seen = e => e.getClientRects().length > 0;
  const boxesNow = () => { const v = viewNow(); return v ? CardTabs.tabsOf(v) : []; };
  const boxAt = e => {                                                 // the container the page's columns are about: the one with a tab, else the outermost
    const v = viewNow(), tabs = v ? CardTabs.tabsOf(v) : [];
    const hit = tabs.find(b => b.contains(e));
    if (hit) return hit;
    let out = null;
    for (let b = e.closest(BOX); b && v && v.contains(b); b = b.parentElement && b.parentElement.closest(BOX)) out = b;
    return out;
  };
  const inline = e => /^(inline|contents|none)$/.test(getComputedStyle(e).display) && !/flex|grid/.test(getComputedStyle(e.parentElement).display);
  // what a press on `e` takes: [the element, what holds it, how it is kept]
  function taking(e) {
    const page = L.page(), plan = L.get().blocks[page], box = boxAt(e);
    if (!box) return null;
    if (mode === "boxes" && plan && plan.together && !(picked && picked.contains(e) && !e.closest(".sh, legend, summary, h2"))) return { what: box, key: page, box };
    const target = L.blocksOf(box) || (L.placed(box) ? box : null);
    if (!target || !target.contains(e) || target === e) return null;
    let item = e;
    while (item.parentElement !== target) item = item.parentElement;
    if (!L.visible(target).includes(item)) return null;
    if (mode === "parts" && piece) {
      let one = e;
      while (one !== item && (inline(one) || [...one.parentElement.children].filter(seen).length < 2 || one.closest("svg, select, table"))) one = one.parentElement;
      if (one === item) return null;
      const path = [];
      for (let p = one.parentElement; p !== box; p = p.parentElement) { const kids = [...p.parentElement.children]; path.unshift(L.namesOf(kids)[kids.indexOf(p)]); }
      return { what: one, key: L.keyOf(box, path), box, inner: one.parentElement };
    }
    return { what: item, key: L.keyOf(box), box, target };
  }
  function outline(e = picked) {
    const ok = on && e && e.isConnected && seen(e);
    frame.hidden = !ok;
    if (ok) placeOn(frame, e.getBoundingClientRect());
  }
  function placeOn(x, r) { Object.assign(x.style, { left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px" }); }

  /* ---- dragging ---- */
  const nodeAt = e => e && e.closest && e.closest("[data-ly-node]");
  function down(e) {
    if (!on || e.target.closest(".ge-ui")) return;
    if (e.button) return;
    const tab = nodeAt(e.target);
    if (tab) { if (mode === "tabs") { drag = { kind: "tab", id: tab.dataset.lyNode, x: e.clientX, y: e.clientY, text: tab.textContent }; e.preventDefault(); } return; }
    if (mode === "boxes" || mode === "parts") { const t = taking(e.target); if (t) drag = { kind: "block", ...t, x: e.clientX, y: e.clientY, text: L.titleOf(t.what) || t.what.textContent.trim().slice(0, 40) || "blocco" }; }
    e.preventDefault(); e.stopPropagation();
  }
  function over(e) {
    if (!on) return;
    if (!drag) { if (mode !== "tabs" && !e.target.closest(".ge-ui") && !nodeAt(e.target)) { const t = mode === "style" ? { what: e.target } : taking(e.target); outline(t ? t.what : picked); } return; }
    if (!drag.going) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
      drag.going = true; document.body.classList.add("ge-drag"); ghost.textContent = drag.text; ghost.hidden = false;
      if (drag.kind === "block") outline(drag.what);
    }
    e.preventDefault(); e.stopPropagation();
    drag.px = e.clientX; drag.py = e.clientY;
    ghost.style.left = e.clientX + 14 + "px"; ghost.style.top = e.clientY + 14 + "px";
    aim();
  }
  function aim() { if (drag.kind === "tab") aimTab(); else if (drag.inner) aimPiece(); else aimBlock(); }
  const stop = () => { clearTimeout(drag && drag.timer); if (drag) drag.over = ""; };
  function aimTab() {
    const hit = document.elementFromPoint(drag.px, drag.py), tab = nodeAt(hit), row = hit && hit.closest("[data-ly-parent]");
    drag.drop = null; line.hidden = true; line.className = "ge-ui";
    if (tab && !L.inside(drag.id, tab.dataset.lyNode)) {
      const id = tab.dataset.lyNode, r = tab.getBoundingClientRect(), where = (drag.px - r.left) / r.width, parent = tab.parentElement.dataset.lyParent || "";
      if (where > 0.3 && where < 0.7 && !id.startsWith("=")) { drag.drop = { parent: id, before: "" }; line.className = "ge-ui ge-into"; line.hidden = false; placeOn(line, r); }
      else {
        const after = where >= 0.5, line1 = [...tab.parentElement.querySelectorAll("[data-ly-node]:not(.ly-hide)")].map(b => b.dataset.lyNode), i = line1.indexOf(id);
        let next = after ? line1[i + 1] || "" : id;
        if (next === drag.id) next = line1[line1.indexOf(next) + 1] || "";
        drag.drop = { parent, before: next };
        line.hidden = false; placeOn(line, { left: (after ? r.right : r.left) - 2, top: r.top - 3, width: 4, height: r.height + 6 });
      }
      if (drag.over !== id) { stop(); drag.over = id; drag.timer = setTimeout(() => { if (drag && drag.over === id) { window.Layout.open(id); aim(); } }, 500); }
      return;
    }
    stop();
    if (row && !tab) {                                                 // the empty end of a row
      const parent = row.dataset.lyParent || "", all = [...row.querySelectorAll("[data-ly-node]:not(.ly-hide)")], last = all[all.length - 1];
      if (last && !L.inside(drag.id, parent)) { const r = last.getBoundingClientRect(); drag.drop = { parent, before: "" }; line.hidden = false; placeOn(line, { left: r.right + 2, top: r.top - 3, width: 4, height: r.height + 6 }); }
    }
  }
  // the columns as they stand on the page now, whoever laid them out
  function colsNow(t) {
    const target = t.target || holderOf(t), p = target && L.placed(target);
    if (p) return { at: target, cols: p.cols.map(c => [...c]), items: p.items };
    const items = t.target ? L.visible(t.target) : [], cols = [];
    for (const e of [...items].filter(seen).sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)) {
      const x = e.getBoundingClientRect().left, c = cols.find(k => Math.abs(k.x - x) < 120);
      if (c) c.list.push(e); else cols.push({ x, list: [e] });
    }
    cols.forEach(c => c.list.sort((a, b) => items.indexOf(a) - items.indexOf(b)));
    return { at: t.target, cols: cols.map(c => c.list), items };
  }
  const holderOf = t => L.holder(t.what);
  function aimBlock() {
    const now = colsNow(drag);
    drag.drop = null; line.hidden = true; line.className = "ge-ui";
    if (!now.at) return;
    const r = now.at.getBoundingClientRect(), n = Math.max(1, now.cols.length), w = r.width / n;
    if (drag.px < r.left - 40 || drag.px > r.right + 40 || drag.py < r.top - 60 || drag.py > r.bottom + 60) return;
    const c = Math.max(0, Math.min(n - 1, Math.floor((drag.px - r.left) / w))), list = now.cols[c].filter(e => e !== drag.what && seen(e));
    const i = list.findIndex(e => { const b = e.getBoundingClientRect(); return drag.py < b.top + b.height / 2; });
    const before = i < 0 ? null : list[i], last = list[list.length - 1];
    const y = before ? before.getBoundingClientRect().top - 9 : last ? last.getBoundingClientRect().bottom + 5 : r.top;
    drag.drop = { cols: now.cols, items: now.items, c, before, n };
    line.hidden = false; placeOn(line, { left: r.left + c * w, top: y, width: w - 10, height: 4 });
    scroll();
  }
  function aimPiece() {
    const at = drag.inner, kids = [...at.children].filter(k => k !== drag.what && seen(k)), cs = getComputedStyle(at), side1 = cs.display.includes("flex") && !cs.flexDirection.startsWith("column") || cs.display.includes("grid") && cs.gridTemplateColumns.split(" ").length > 1;
    drag.drop = null; line.hidden = true; line.className = "ge-ui";
    let best = null, far = 1e9;
    for (const k of kids) { const r = k.getBoundingClientRect(), d = Math.hypot(Math.max(r.left - drag.px, 0, drag.px - r.right), Math.max(r.top - drag.py, 0, drag.py - r.bottom)); if (d < far) { far = d; best = k; } }
    if (!best || far > 120) return;
    const r = best.getBoundingClientRect(), after = side1 ? drag.px > r.left + r.width / 2 : drag.py > r.top + r.height / 2;
    drag.drop = { near: best, after };
    line.hidden = false; placeOn(line, side1 ? { left: (after ? r.right : r.left) - 2, top: r.top, width: 4, height: r.height } : { left: r.left, top: (after ? r.bottom : r.top) - 2, width: r.width, height: 4 });
    scroll();
  }
  function scroll() {                                                  // near an edge of the window the page scrolls by itself
    const by = drag.py < 90 ? -14 : drag.py > innerHeight - 110 ? 14 : 0;
    if (!by || drag.rolling) return;
    drag.rolling = true;
    let box = drag.what.parentElement;
    while (box && !(box.scrollHeight > box.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
    (box || document.scrollingElement).scrollTop += by;
    const mine = drag;
    setTimeout(() => { mine.rolling = false; if (drag === mine && drag.going) aim(); }, 30);
  }
  function up(e) {
    if (!on || !drag) return;
    const d = drag;
    stop(); drag = null; line.hidden = true; ghost.hidden = true; document.body.classList.remove("ge-drag");
    if (!d.going) return;
    e.preventDefault(); e.stopPropagation(); quiet = performance.now();
    if (!d.drop) { outline(); return; }
    if (d.kind === "tab") { if (L.move(d.id, d.drop.parent, d.drop.before)) step(); return; }
    if (d.inner) {
      const kids = [...d.inner.children], names = L.namesOf(kids), order = kids.map((k, i) => ({ k, i, o: Number(getComputedStyle(k).order) || 0 })).sort((a, b) => a.o - b.o || a.i - b.i).map(x => x.k).filter(k => k !== d.what);
      order.splice(order.indexOf(d.drop.near) + (d.drop.after ? 1 : 0), 0, d.what);
      setPlan(d.key, p => { p.order = order.map(k => names[kids.indexOf(k)]); });
      return;
    }
    const { cols, items, c, before, n } = d.drop, names = L.namesOf(items);
    const next = cols.map(list => list.filter(x => x !== d.what));
    next[c].splice(before ? next[c].indexOf(before) : next[c].length, 0, d.what);
    setPlan(d.key, p => { if (!p.mode) { p.mode = "auto"; p.min = 440; p.max = Math.max(3, n); } p.at = { ...(p.at || {}), [n]: next.map(list => list.map(x => names[items.indexOf(x)])) }; });
  }
  let quiet = 0;
  function click(e) {                                                  // while editing, the controls of the pages do nothing: only the tabs open
    if (!on || !e.isTrusted || e.target.closest(".ge-ui")) return;      // a click made by the program opens a page: it passes
    if (nodeAt(e.target) || e.target.closest(".eng-all")) { if (performance.now() - quiet < 300) { e.preventDefault(); e.stopPropagation(); } return; }
    e.preventDefault(); e.stopPropagation();
    if (performance.now() - quiet < 300) return;
    if (mode === "boxes") picked = boxAt(e.target); else if (mode === "style") picked = e.target; else return;
    outline(); panel();
  }
  const hush = e => { if (on && e.isTrusted && !e.target.closest(".ge-ui") && !nodeAt(e.target)) { e.preventDefault(); e.stopPropagation(); } };
  window.addEventListener("pointerdown", down, true); window.addEventListener("pointermove", over, true); window.addEventListener("pointerup", up, true);
  window.addEventListener("pointercancel", () => { stop(); drag = null; line.hidden = ghost.hidden = true; document.body.classList.remove("ge-drag"); }, true);
  window.addEventListener("click", click, true);
  for (const k of ["mousedown", "mouseup", "dblclick", "submit", "dragstart", "contextmenu"]) window.addEventListener(k, hush, true);
  window.addEventListener("keydown", e => {
    if (!on || e.target.closest(".ge-ui textarea, .ge-ui input")) return;
    const k = e.key.toLowerCase();
    if (k === "escape" && drag) { stop(); drag = null; line.hidden = ghost.hidden = true; document.body.classList.remove("ge-drag"); e.preventDefault(); return; }
    if (e.ctrlKey && k === "s") { e.preventDefault(); e.stopPropagation(); if (changes()) save(); return; }
    if (e.ctrlKey && k === "z") { e.preventDefault(); e.stopPropagation(); go(at + (e.shiftKey ? 1 : -1)); return; }
    if (e.ctrlKey && k === "y") { e.preventDefault(); e.stopPropagation(); go(at + 1); return; }
    if (!e.target.closest(".ge-ui, [data-ly-node]") && k !== "tab" && !e.ctrlKey && !e.altKey) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  for (const k of ["scroll", "resize"]) window.addEventListener(k, () => outline(), { capture: true, passive: true });
  let shownPage = "";
  document.addEventListener("tadamoo:layout", () => { if (on && L.page() !== shownPage) { shownPage = L.page(); picked = null; outline(); setTimeout(panel, 0); } });

  /* ---- styles ---- */
  const PROPS = [["color", "Colore del testo", "color"], ["background-color", "Colore dello sfondo", "color"], ["border-color", "Colore del bordo", "color"], ["border-width", "Spessore del bordo", "px"], ["border-radius", "Angoli arrotondati", "px"],
    ["font-size", "Grandezza del testo", "px"], ["font-weight", "Spessore del testo", "text"], ["padding", "Spazio dentro", "text"], ["margin", "Spazio fuori", "text"], ["gap", "Spazio tra i pezzi", "text"], ["width", "Larghezza", "text"], ["min-height", "Altezza minima", "text"]];
  const STATE = /^(ct-|ly-|ge-|on$|active|open|unfolded|over|is-)/;
  const classes = e => [...e.classList].filter(c => !STATE.test(c)).map(c => "." + CSS.escape(c)).join("");
  function selectorOf(e, all) {
    if (all) return e.tagName.toLowerCase() + classes(e);
    const parts = [];
    for (let x = e; x && x !== document.body; x = x.parentElement) {
      if (x.id && !x.id.startsWith("ct-box-")) { parts.unshift("#" + CSS.escape(x.id)); break; }
      parts.unshift(`${x.tagName.toLowerCase()}:nth-child(${[...x.parentElement.children].indexOf(x) + 1})`);
    }
    return parts.join(" > ");
  }
  const hex = v => { const m = /rgba?\((\d+), (\d+), (\d+)/.exec(v); return m ? "#" + m.slice(1, 4).map(n => (+n).toString(16).padStart(2, "0")).join("") : /^#[0-9a-f]{6}$/i.test(v) ? v : "#000000"; };
  // one property of one selector in the text of the sheet; an empty value takes it away
  function put(selector, prop, value) {
    const head = selector + " {", i = ("\n" + css).indexOf("\n" + head), decl = value ? `  ${prop}: ${value}${selector === ":root" ? "" : " !important"};` : "";
    if (i < 0) { if (value) css = css.trimEnd() + `\n\n${head}\n${decl}\n}\n`; }
    else {
      const end = css.indexOf("}", i), body = css.slice(i + head.length, end).split("\n").filter(l => l.trim() && !l.trim().startsWith(prop + ":"));
      if (decl) body.push(decl);
      css = css.slice(0, i) + (body.length ? `${head}\n${body.join("\n")}\n}` : "") + css.slice(end + 1);
    }
    live.textContent = css; step(); outline();
  }
  const given = (selector, prop) => { const m = ("\n" + css).split("\n" + selector + " {")[1]; const l = m && m.split("}")[0].split("\n").find(x => x.trim().startsWith(prop + ":")); return l ? l.trim().slice(prop.length + 1).replace(/( !important)?;$/, "").trim() : ""; };
  function vars() {
    const names = new Set();
    for (const s of document.styleSheets) { let rules = []; try { rules = s.cssRules; } catch (e) { continue; } for (const r of rules) if (r.selectorText && /(^|,)\s*:root/.test(r.selectorText)) for (const p of r.style) if (p.startsWith("--")) names.add(p); }
    return [...names].sort();
  }
  function control(kind, now, set, onset) {
    if (kind === "color") {
      const c = h("input", { type: "color", value: hex(now) }), clear = button("×", () => onset(""), "ge-x", !set);
      clear.title = "Togli questa modifica"; c.onchange = () => onset(c.value);
      return h("span", { className: "ge-c" }, c, h("small", {}, set || ""), clear);
    }
    const i = h("input", { type: "text", value: set, placeholder: now });
    i.onchange = () => { const v = i.value.trim().replace(/[{};]/g, ""); onset(v && kind === "px" && /^\d+(\.\d+)?$/.test(v) ? v + "px" : v); };
    return i;
  }
  function stylePanel() {
    const r = (v, text) => h("label", { className: "ge-r" }, h("input", { type: "radio", name: "ge-scope", value: v, checked: scope === v, onchange: () => { scope = v; panel(); } }), text);
    const out = [h("fieldset", { className: "ge-set" }, h("legend", {}, "Che cosa cambi"), r("all", "Tutti gli elementi uguali a questo"), r("one", "Solo questo elemento"), r("vars", "Colori e misure di tutta l'interfaccia"))];
    if (scope === "vars") {
      const cs = getComputedStyle(document.documentElement);
      out.push(h("div", { className: "ge-list" }, vars().map(v => { const now = cs.getPropertyValue(v).trim(); return field(v, control(/^(#|rgb)/.test(now) ? "color" : "text", now, given(":root", v), x => put(":root", v, x))); })));
    } else if (picked && picked.isConnected) {
      const sel = selectorOf(picked, scope === "all"), cs = getComputedStyle(picked);
      out.push(h("code", { className: "ge-sel" }, sel), h("div", { className: "ge-list" }, PROPS.map(([p, text, kind]) => field(text, control(kind, cs.getPropertyValue(p), given(sel, p), x => put(sel, p, x))))));
    } else out.push(h("p", { className: "ge-help" }, "Nessun elemento scelto."));
    const area = h("textarea", { value: css, spellcheck: false, rows: 9, id: "ge-text" });
    area.oninput = () => { live.textContent = area.value; };
    area.onchange = () => { css = area.value; step(); };
    out.push(h("label", { className: "ge-f ge-wide" }, h("span", {}, "Il foglio di stile completo"), area));
    return out;
  }
  // a page's own window would cover what is being edited, and its buttons are real: none opens while editing
  const showModal = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () { if (!on) showModal.call(this); };
  bar();
})();

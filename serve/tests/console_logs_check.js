"use strict";
// The console's log pane, run from the page's own files in a stand-in browser: node console_logs_check.js app.js i18n.js
// It polls api/logs?after=<id>; the answers are queued here, and each poll the page schedules is fired by hand.
const fs = require("fs"), vm = require("vm");

function makeEl(tag = "div") {
  const classes = new Set();
  return {
    tagName: tag.toUpperCase(), children: [], dataset: {}, style: {}, textContent: "", innerHTML: "", title: "", hidden: false,
    scrollTop: 0, scrollHeight: 0, clientHeight: 0, value: "",
    get className() { return [...classes].join(" "); },
    set className(v) { classes.clear(); String(v || "").split(/\s+/).filter(Boolean).forEach(c => classes.add(c)); },
    classList: {
      add: (...cs) => cs.forEach(c => classes.add(c)), remove: (...cs) => cs.forEach(c => classes.delete(c)),
      contains: c => classes.has(c),
      toggle: (c, f) => { const on = f === undefined ? !classes.has(c) : !!f; on ? classes.add(c) : classes.delete(c); return on; },
    },
    get childElementCount() { return this.children.length; },
    get firstChild() { return this.children[0] || null; },
    append(...xs) { xs.forEach(x => { if (typeof x === "object") x.parentElement = this; this.children.push(x); }); },
    replaceChildren(...xs) { this.children = []; this.append(...xs); },
    remove() { if (this.parentElement) this.parentElement.children = this.parentElement.children.filter(x => x !== this); },
    querySelector(sel) {
      for (const c of this.children) {
        if (typeof c !== "object") continue;
        if (sel.startsWith(".") && c.classList.contains(sel.slice(1))) return c;
        const hit = c.querySelector(sel);
        if (hit) return hit;
      }
      return null;
    },
    querySelectorAll() { return []; }, closest() { return null; },
    addEventListener() {}, setAttribute() {}, removeAttribute() {}, hasAttribute: () => false, getAttribute: () => null,
    focus() {}, blur() {}, getBoundingClientRect: () => ({ width: 100, height: 20, top: 0, left: 0 }),
  };
}

const els = new Map();
const getEl = sel => { if (!els.has(sel)) els.set(sel, makeEl()); return els.get(sel); };
const timers = [], paths = [], answers = [];
const ctx = {
  document: { getElementById: id => getEl("#" + id), getElementsByTagName: () => [], querySelector: getEl, querySelectorAll: () => [],
              addEventListener() {}, createElement: makeEl, hidden: false, body: makeEl(), documentElement: makeEl(), dispatchEvent() {} },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} }, localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  location: { hash: "", host: "localhost", search: "" }, history: { replaceState() {}, pushState() {} },
  fetch: path => {
    paths.push(path);
    const body = path.startsWith("api/logs") ? (answers.shift() || { last: 0, lines: [] }) : {};
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body), text: () => Promise.resolve("") });
  },
  ResizeObserver: class { observe() {} }, matchMedia: () => ({ matches: true, addEventListener() {} }), requestAnimationFrame() {},
  setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout() {}, setInterval() { return 0; }, clearInterval() {},
  performance: { now: () => 0 }, devicePixelRatio: 1, window: { addEventListener() {}, chrome: null }, console,
  CustomEvent: class {}, URLSearchParams, AbortController, TextDecoder, Intl,
};
Object.assign(ctx.window, { document: ctx.document, fetch: ctx.fetch, setTimeout: ctx.setTimeout, location: ctx.location });
vm.createContext(ctx);
const [appJs, i18nJs] = process.argv.slice(2);
vm.runInContext(fs.readFileSync(i18nJs, "utf8"), ctx);
vm.runInContext(fs.readFileSync(appJs, "utf8"), ctx);

const flush = async () => { for (let i = 0; i < 30; i++) await null; };
const logEl = () => getEl("#log");
const shape = () => ({ classes: logEl().children.map(c => c.className), text: logEl().children.map(c => c.textContent),
                       levels: logEl().children.map(c => (c.children[2] || {}).textContent || ""), count: getEl("#log-count").textContent });
// the next poll is the last timer the page scheduled
const poll = async answer => { answers.push(answer); timers[timers.length - 1].fn(); await flush(); };

(async () => {
  const out = {};
  await flush();
  out.empty = shape();
  out.firstPath = paths.filter(p => p.startsWith("api/logs"))[0];
  await poll({ last: 3, lines: [
    { id: 1, t: 1, src: "srv", lvl: "info", msg: "ready" },
    { id: 2, t: 2, src: "eng", lvl: "warn", msg: "low vram" },
    { id: 3, t: 3, src: "eng", lvl: "err", msg: "boom" }] });
  out.lines = shape();
  await poll({ last: 3, lines: [] });
  out.sameAgain = { ...shape(), path: paths.filter(p => p.startsWith("api/logs")).slice(-1)[0] };
  await poll({ last: 0, lines: [] });                       // the server restarted: its ids start again
  out.restarted = { ...shape(), path: paths.filter(p => p.startsWith("api/logs")).slice(-1)[0] };
  process.stdout.write(JSON.stringify(out));
})();

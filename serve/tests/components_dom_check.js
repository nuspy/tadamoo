"use strict";
/* The Install button (web/components.js) on a stand-in DOM: two presses, the job followed, onDone called once; then a job that fails. */
const fs = require("fs"), path = require("path");
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.isConnected = true; this._t = ""; }
  append(...k) { this.children.push(...k); } replaceChildren(...k) { this.children = k; } contains() { return false; } setAttribute() {} focus() {}
  set textContent(v) { this._t = String(v); } get textContent() { return this._t + this.children.map(c => (typeof c === "string" ? c : c.textContent)).join(" "); }
  button() { return this.children.find(c => c.tag === "button"); }
}
global.window = global; global.LANG = "en"; global.T = (k, ...a) => [k, ...a].join(" "); global.authHeaders = () => ({});
global.document = { createElement: t => new El(t), getElementById: () => null, activeElement: null };
const later = []; global.setTimeout = f => { later.push(f); return later.length; }; global.clearTimeout = () => {};
const settle = () => new Promise(r => setImmediate(() => setImmediate(() => setImmediate(r))));
let there = false, running = false, output = "";
const posted = [], part = () => ({ id: "darkweb", name: { en: "Dark web" }, what: { en: "x" }, installed: there, installable: true, steps: [{ en: "step" }], size_mb: 1, link: "https://e" });
global.fetch = async (url, o) => {
  if (o.method === "POST") { posted.push(JSON.parse(o.body).id); running = true; }
  return { ok: true, status: 200, json: async () => ({ components: [part()], job: { running, id: "darkweb", output } }) };
};
eval(fs.readFileSync(path.join(__dirname, "..", "web", "components.js"), "utf8"));
(async () => {
  let done = 0;
  const run = async root => { root.button().onclick(); await settle(); root.button().onclick(); await settle(); };
  const root = window.Components.box("darkweb", () => done++);
  await settle();
  root.button().onclick(); await settle();
  if (posted.length) throw new Error("one press must not install");
  root.button().onclick(); await settle();
  if (!root.button().disabled) throw new Error("the button must wait for the job");
  running = false; output = "bad network"; await later.pop()(); await settle();
  const failed = root.textContent.includes("bad network") && !done;
  await run(root); posted.pop();
  running = false; there = true; await later.pop()(); await settle();
  if (!root.textContent.includes("ic.here")) throw new Error("installed is not shown");
  console.log(JSON.stringify({ posted, done, failed }));
})().catch(e => { console.error(e); process.exit(1); });

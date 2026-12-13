"use strict";
// Runs serve/web/phone.js on a tiny stand-in for the DOM and prints [{name, ok, error}] as JSON (read by test_phone_page.py): the list of calls (who, when, subject, summary),
// the button that opens a transcript through the voice service's route, and that what the other side said stays text.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class Text { constructor(t) { this.text = String(t); this.nodeType = 3; } }
class El {
  constructor(tag) { this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.dataset = {}; this.className = ""; this.onclick = null; }
  set textContent(v) { this.children = v === "" ? [] : [new Text(v)]; }
  get textContent() { return this.children.map(c => (c instanceof Text ? c.text : c.textContent)).join(""); }
  append(...nodes) { nodes.forEach(n => this.children.push(typeof n === "string" ? new Text(n) : n)); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  all() { return this.children.filter(c => c instanceof El).flatMap(c => [c, ...c.all()]); }
}
const root = new El("div");
const body = new El("body");
body.dataset.view = "phone";
const doc = { createElement: t => new El(t), createTextNode: t => new Text(t), getElementById: id => (id === "ph-root" ? root : null), body, hidden: false };
const calls = [];
let rows = [], enabled = true, transcript = [], status = 200;
const fetchStub = async (url, opt) => {
  const req = opt.body ? JSON.parse(opt.body) : null;
  calls.push([url, req]);
  if (status !== 200) return { ok: false, status, json: async () => ({ error: { message: "down" } }) };
  if (req && req.path === "/call/log") return { ok: true, status: 200, json: async () => ({ rows, enabled }) };
  if (req && req.path === "/call/log/open") return { ok: true, status: 200, json: async () => ({ id: req.body.id, transcript }) };
  return { ok: false, status: 404, json: async () => ({}) };
};
const T = (k, ...a) => k + (a.length ? ":" + a.join(",") : "");
const ctx = { document: doc, fetch: fetchStub, T, LANG: "en", authHeaders: () => ({}), setInterval: () => 0, console, Date };
vm.createContext(ctx);
const load = () => vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", "phone.js"), "utf8"), ctx);

const results = [];
const test = async (name, fn) => { try { await fn(); results.push({ name, ok: true, error: "" }); } catch (e) { results.push({ name, ok: false, error: String(e && e.message || e) }); } };
const eq = (a, b, what) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${what}: ${JSON.stringify(a)} != ${JSON.stringify(b)}`); };
const tick = () => new Promise(r => setImmediate(r));
const settle = async () => { for (let i = 0; i < 5; i++) await tick(); };
const buttons = () => root.all().filter(e => e.tagName === "BUTTON");

(async () => {
  const row = { id: "c1", direction: "incoming", number: "+36301234567", contact: "Mario Rossi", started: 1800000000, duration_s: 95, outcome: "completed",
                subject: "A table for two", summary: "He asked for a table at eight.", summary_state: "done" };
  rows = [row, { id: "c2", direction: "outgoing", number: "+3912345", contact: "", started: 1800000100, duration_s: 12, outcome: "no_conversation", subject: "", summary: "", summary_state: "pending" }];
  load();
  await settle();

  await test("each call shows who, the direction, how long, the subject and the summary", async () => {
    const text = root.textContent;
    for (const part of ["Mario Rossi", "+36301234567", "ph.incoming", "ph.min:1,35", "A table for two", "He asked for a table at eight.", "+3912345", "ph.outgoing", "ph.sec:12"]) {
      if (!text.includes(part)) throw new Error("missing: " + part);
    }
    eq(root.all().filter(e => e.tagName === "LI").length, 2, "calls listed");
  });

  await test("a call nobody spoke in and a summary being written say so", async () => {
    const text = root.textContent;
    if (!text.includes("ph.nobody") || !text.includes("ph.summary.pending")) throw new Error("states not shown");
  });

  await test("the log is asked of the voice service through the page's one route", async () => {
    eq(calls[0], ["api/voice/service/call", { method: "GET", path: "/call/log" }], "first request");
  });

  await test("opening the transcript asks for that call and shows the words as text, never as markup", async () => {
    transcript = [{ who: "assistant", text: "Hello, I am an AI assistant.", at: 0 }, { who: "them", text: "<img src=x onerror=alert(1)> ciao", at: 2.5 }];
    buttons().find(b => b.textContent === "ph.open").onclick();
    await settle();
    eq(calls[calls.length - 1], ["api/voice/service/call", { method: "POST", path: "/call/log/open", body: { id: "c1" } }], "request");
    const turns = root.all().filter(e => e.className === "ph-turn");
    eq(turns.map(t => t.dataset.who), ["assistant", "them"], "turns");
    if (!turns[1].textContent.includes("<img src=x onerror=alert(1)> ciao")) throw new Error("the words were changed");
    if (root.all().some(e => e.tagName === "IMG")) throw new Error("markup entered the page");
  });

  await test("the button then closes the transcript", async () => {
    buttons().find(b => b.textContent === "ph.close").onclick();
    await settle();
    eq(root.all().filter(e => e.className === "ph-turn").length, 0, "turns");
  });

  await test("an empty log says there are no calls, and a service that is down says so", async () => {
    rows = [];
    buttons()[0].onclick();
    await settle();
    if (!root.textContent.includes("ph.empty")) throw new Error("no empty text");
    status = 503;
    buttons()[0].onclick();
    await settle();
    const alert = root.all().find(e => e.attrs.role === "alert");
    if (!alert) throw new Error("no alert");
  });

  console.log(JSON.stringify(results));
})();

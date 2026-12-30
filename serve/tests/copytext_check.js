"use strict";
// Runs chat.js's copyText on a stand-in browser: the clipboard API present, refused, absent (a page served over plain http from another host),
// and the textarea way refused or failing. Prints a JSON list of {name, ok, error}.
const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "web", "chat.js"), "utf8").replace(/\r\n/g, "\n");
const a = src.indexOf("async function copyText");
const b = src.indexOf("window.TadamooCopy = copyText;");
if (a < 0 || b < 0) { console.log(JSON.stringify([{ name: "copyText is in chat.js", ok: false, error: "not found" }])); process.exit(0); }
const body = src.slice(a, b);

function stand({ clipboard, exec }) {
  const log = { written: [], areas: [], removed: 0, focused: 0, selected: 0 };
  const active = { focus() { log.focused++; } };
  const document = {
    activeElement: active,
    body: { append(el) { log.areas.push(el); } },
    createElement() { return { style: {}, value: "", select() { log.selected++; }, remove() { log.removed++; } }; },
    execCommand(cmd) { if (cmd !== "copy") throw new Error("only copy"); if (exec === "throw") throw new Error("refused"); return exec; },
  };
  const navigator = clipboard === "absent" ? {} : { clipboard: { async writeText(t) { if (clipboard === "refuse") throw new Error("not focused"); log.written.push(t); } } };
  const run = new Function("document", "navigator", `${body}; return copyText;`);
  return { copyText: run(document, navigator), log };
}

const cases = [
  ["the clipboard API takes the text", async () => {
    const s = stand({ clipboard: "ok", exec: true });
    const ok = await s.copyText("hello");
    if (!ok || s.log.written[0] !== "hello" || s.log.areas.length) throw new Error(JSON.stringify(s.log));
  }],
  ["a refused clipboard API falls back to the textarea", async () => {
    const s = stand({ clipboard: "refuse", exec: true });
    const ok = await s.copyText("hello");
    if (!ok || s.log.areas.length !== 1 || s.log.areas[0].value !== "hello" || s.log.selected !== 1 || s.log.removed !== 1) throw new Error(JSON.stringify(s.log));
  }],
  ["a page with no clipboard API copies with the textarea", async () => {
    const s = stand({ clipboard: "absent", exec: true });
    const ok = await s.copyText("héllo\nsecond line");
    if (!ok || s.log.areas[0].value !== "héllo\nsecond line" || s.log.removed !== 1) throw new Error(JSON.stringify(s.log));
  }],
  ["a long text goes through the textarea whole", async () => {
    const s = stand({ clipboard: "absent", exec: true });
    const text = "x".repeat(470000);
    const ok = await s.copyText(text);
    if (!ok || s.log.areas[0].value.length !== text.length) throw new Error("length " + (s.log.areas[0] && s.log.areas[0].value.length));
  }],
  ["the textarea way refusing is reported as failed, and the textarea is removed", async () => {
    const s = stand({ clipboard: "absent", exec: false });
    const ok = await s.copyText("hello");
    if (ok !== false || s.log.removed !== 1) throw new Error(JSON.stringify(s.log));
  }],
  ["execCommand throwing is reported as failed, and the textarea is removed", async () => {
    const s = stand({ clipboard: "refuse", exec: "throw" });
    const ok = await s.copyText("hello");
    if (ok !== false || s.log.removed !== 1) throw new Error(JSON.stringify(s.log));
  }],
  ["the focus goes back to where it was after the textarea way", async () => {
    const s = stand({ clipboard: "absent", exec: true });
    await s.copyText("hello");
    if (s.log.focused !== 1) throw new Error("focus restored " + s.log.focused + " times");
  }],
];

(async () => {
  const out = [];
  for (const [name, fn] of cases) {
    try { await fn(); out.push({ name, ok: true }); } catch (e) { out.push({ name, ok: false, error: String(e && e.message || e) }); }
  }
  console.log(JSON.stringify(out));
})();

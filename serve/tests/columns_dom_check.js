"use strict";
// The columns of every page in a real headless browser: node columns_dom_check.js <url> <browser exe> [widths, comma separated].
// For each top tab and each of its sub-tabs, at several window widths and interface zooms, every drop-down is set to each of its options and every
// engine button is pressed; the left edge and the width of every block of the page must be the same before and after. Prints [{name, ok, error}].
const { spawn } = require("child_process"), fs = require("fs"), os = require("os"), path = require("path");
const { closeEdge, freePort } = require("./edge_profile");
const [URL, EXE] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const ONLY = process.argv[5] || "";                       // only the tabs whose id contains this (by hand)
const SKIP_CONTROLS = ["chatmode", "st-lang"];            // the Chat's own panes, and the language of the whole interface
const TOLERANCE = 3;                                      // CSS pixels: borders and rounding
const WIDTHS = (process.argv[4] ? process.argv[4].split(",").map(Number) : [800, 1024, 1280, 1536, 1920, 2560]);       // CSS pixels: 1280 at 125 % is 1024, at 150 % about 853 (800 stands for it)
const BLOCKS = ".ct-cols > *, .ldmodelsec .field, section.sec, section.vt-card, section.vl-card, section.rg-box, div.me-block, [data-ct-group], .ldform fieldset.ldgroup, .ldform details.ldgroup, details.ldsafe";

async function main() {
  const port = await freePort(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "cols-"));
  const proc = spawn(EXE, ["--headless=new", "--lang=en-US", "--disable-gpu", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
    `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, "--window-size=1440,900", "about:blank"], { stdio: "ignore" });
  const out = [];
  let ws = null;
  try {
    let targets = [];
    for (let i = 0; i < 40 && !targets.some(t => t.type === "page"); i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch (e) { /* not up yet */ } if (!targets.some(t => t.type === "page")) await sleep(250); }
    ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
    await new Promise(r => { ws.onopen = r; });
    let id = 0; const waits = new Map();
    ws.onmessage = ev => { const m = JSON.parse(ev.data); if (m.id && waits.has(m.id)) { waits.get(m.id)(m.result || m.error); waits.delete(m.id); } };
    const send = (method, params = {}) => new Promise((r, rej) => { const n = ++id; const t = setTimeout(() => rej(new Error(`${method} did not answer`)), 60000); waits.set(n, v => { clearTimeout(t); r(v); }); ws.send(JSON.stringify({ id: n, method, params })); });
    const ev = async expr => {
      const r = await send("Runtime.evaluate", { expression: `(async () => { const q = (s, r) => (r || document).querySelector(s), qa = (s, r) => [...(r || document).querySelectorAll(s)]; ${expr} })()`, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception && r.exceptionDetails.exception.description));
      return r.result.value;
    };
    await send("Page.enable"); await send("Runtime.enable");
    await send("Page.addScriptToEvaluateOnNewDocument", { source: `Object.defineProperty(document, "hidden", { get: () => false }); Object.defineProperty(document, "visibilityState", { get: () => "visible" });` });
    const signature = () => ev(`const out = {}, seen = {};
      for (const b of qa(${JSON.stringify(BLOCKS)})) {
        const r = b.getBoundingClientRect(); if (!r.width || !r.height || getComputedStyle(b).visibility === "hidden") continue;
        const h = b.querySelector("h2, h3, h4, legend, summary, .vt-h, .sh, label"), title = ((h && h.textContent) || "").replace(/\s+/g, " ").trim().slice(0, 40);
        if (!title) continue;
        const kind = b.tagName + "." + [...b.classList].filter(c => !c.startsWith("ct-")).join(".") + (b.id && !b.id.startsWith("ct-box-") ? "#" + b.id : "");
        const key = kind + "|" + title; seen[key] = (seen[key] || 0) + 1; out[key + "|" + seen[key]] = [Math.round(r.left), Math.round(r.width)];
      }
      return JSON.stringify(out);`);
    const settle = async () => { await sleep(900); };

    for (const width of WIDTHS) {
      await send("Emulation.setDeviceMetricsOverride", { width, height: 900, deviceScaleFactor: 1, mobile: false });
      await send("Page.navigate", { url: URL + "?lang=en" });
      for (let i = 0; i < 60; i++) { try { if (await ev(`return !!q("nav, .tabs, #tabs, [id^='tab-']")`)) break; } catch (e) { /* loading */ } await sleep(250); }
      await sleep(1500);
      const tabs = JSON.parse(await ev(`return JSON.stringify(qa("[id^='tab-']").filter(b => b.offsetParent !== null && b.id !== "tab-chat" && b.id.includes(${JSON.stringify(ONLY)})).map(b => b.id))`));      // the Chat lays its own panes out
      for (const tab of tabs) {
        await ev(`const b = document.getElementById(${JSON.stringify(tab)}); if (b) b.click(); return 1;`); await settle();
        const subs = JSON.parse(await ev(`const v = q(".view:not([hidden])") || document, out = [];
          qa("button[id^='sub-']", v).filter(b => b.offsetParent !== null).forEach(b => out.push("#" + b.id));
          for (const box of ["#viewsub", "#cx-subtabs"]) qa(box + " > button", document).forEach((b, k) => { if (b.offsetParent !== null) out.push(box + " > :nth-child(" + (k + 1) + ")"); });
          return JSON.stringify(out)`));
        for (const sub of [""].concat(subs)) {
          if (sub) { await ev(`const b = q(${JSON.stringify(sub)}); if (b) b.click(); return 1;`); await settle(); }
          // the controls that make a choice: drop-downs and the buttons that switch an engine
          const controls = JSON.parse(await ev(`const v = q(".view:not([hidden])") || document;
            return JSON.stringify(qa("select:not([disabled])", v).filter(s => s.offsetParent !== null && s.options.length > 1).filter(s => !${JSON.stringify(SKIP_CONTROLS)}.includes(s.id)).slice(0, 8).map(s => ({ kind: "select", id: s.id, name: s.name || "", n: s.options.length }))
              .concat(qa("[id^='vl-engine-'], [id^='vs-use-'], [data-ct-test]", v).filter(b => b.offsetParent !== null).map(b => ({ kind: "button", id: b.id }))))`));
          const name = `${width}px ${tab}${sub ? " > " + sub : ""}`;
          let bad = [];
          for (const c of controls) {
            const find = c.kind === "select" ? (c.id ? `document.getElementById(${JSON.stringify(c.id)})` : `qa("select[name='${c.name}']").find(s => s.offsetParent !== null)`) : `document.getElementById(${JSON.stringify(c.id)})`;
            const steps = c.kind === "select" ? [...Array(Math.min(c.n, 4)).keys()] : [0];
            const before = await signature();
            for (const i of steps) {
              await ev(`const e = ${find}; if (!e) return 0; e.focus({ preventScroll: true }); e.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })); if (e.tagName === "SELECT") { e.selectedIndex = ${i}; e.dispatchEvent(new Event("change", { bubbles: true })); } else e.click(); return 1;`);
              await settle();
              const after = await signature();
              const a = JSON.parse(before), b = JSON.parse(after);
              if (process.env.COLS_DEBUG && c.id === "vl-model-stt") console.error(i, await ev(`return JSON.stringify(qa(".vl-card").map(c => c.id + " " + [...c.classList].filter(x => x.startsWith("ct-")).join(".") + " x=" + Math.round(c.getBoundingClientRect().left) + " w=" + Math.round(c.getBoundingClientRect().width))) + " ears=" + qa("#view-loader .ct-tabs").length + " list=" + [...(q(".vl-list") || { classList: [] }).classList].join(".") + " box=" + JSON.stringify(qa(".vl-card").map(c => c.parentElement.className))`));
              for (const k of Object.keys(a)) if (b[k] && (Math.abs(a[k][0] - b[k][0]) > TOLERANCE || Math.abs(a[k][1] - b[k][1]) > TOLERANCE)) bad.push(`${c.id || c.name} -> ${i}: ${k} ${a[k]} -> ${b[k]}`);
            }
          }
          out.push({ name, ok: bad.length === 0, error: bad.slice(0, 6).join("; "), controls: controls.length });
        }
      }
    }
  } catch (e) {
    out.push({ name: "the check itself", ok: false, error: String(e && e.message || e) });
  } finally {
    try { ws && ws.close(); } catch (e) { /* closed */ }
    await closeEdge(proc, dir);
  }
  console.log(JSON.stringify(out));
}
main().catch(e => { console.log(JSON.stringify([{ name: "the check itself", ok: false, error: String(e && e.message || e) }])); });

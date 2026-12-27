"use strict";
// Models > Providers on a server that wants a key, in a real headless browser with no key kept: the panel says the key is missing, takes the key itself, says
// it again for a wrong one and loads the providers for the right one, with no reload of the page.
// node providers_key_dom_check.js <url> <right key> <browser exe>. Prints [{name, ok, error}] as JSON (read by test_providers_key_prompt.py).
const { spawn } = require("child_process"), fs = require("fs"), os = require("os");
const { closeEdge, freePort } = require("./edge_profile");
const [URL, KEY, EXE] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const VIEWPORTS = [["phone 360x640", 360, 640, true], ["desktop 1280x800", 1280, 800, false]];

async function main() {
  const port = await freePort(), dir = fs.mkdtempSync(os.tmpdir() + "/pkd-");
  const proc = spawn(EXE, ["--headless=new", "--lang=en-US", "--disable-gpu", `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, "--window-size=1440,900", "about:blank"], { stdio: "ignore" });
  const out = [];
  try {
    let targets = [];
    for (let i = 0; i < 40 && !targets.some(t => t.type === "page"); i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch (e) { /* not up yet */ } if (!targets.some(t => t.type === "page")) await sleep(250); }
    const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
    await new Promise(r => { ws.onopen = r; });
    let id = 0; const waits = new Map(); const pageErrors = [];
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && waits.has(m.id)) { waits.get(m.id)(m.result || m.error); waits.delete(m.id); }
      else if (m.method === "Runtime.exceptionThrown") pageErrors.push(((m.params.exceptionDetails.exception || {}).description || m.params.exceptionDetails.text || "").slice(0, 300));
    };
    const send = (method, params = {}) => new Promise((r, rej) => { const n = ++id; const t = setTimeout(() => rej(new Error(`${method} did not answer`)), 60000); waits.set(n, v => { clearTimeout(t); r(v); }); ws.send(JSON.stringify({ id: n, method, params })); });
    const ev = async expr => {
      const r = await send("Runtime.evaluate", { expression: `(async () => { const q = s => document.querySelector(s), qa = s => [...document.querySelectorAll(s)]; ${expr} })()`, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception && r.exceptionDetails.exception.description));
      return r.result.value;
    };
    await send("Page.enable"); await send("Runtime.enable"); await send("Emulation.setFocusEmulationEnabled", { enabled: true }); await send("Page.bringToFront");
    const waitFor = async (expr, what, tries = 120) => { for (let i = 0; i < tries; i++) { if (await ev(`return (${expr});`)) return true; await sleep(250); } throw new Error(`never: ${what}`); };
    const check = async (name, fn) => { try { await fn(); out.push({ name, ok: true, error: "" }); } catch (e) { out.push({ name, ok: false, error: e.message + (pageErrors.length ? " | page errors: " + pageErrors.splice(0).join(" ;; ") : "") }); } };
    const submitKey = key => ev(`const i = q("#pv-key-input"); i.value = ${JSON.stringify(key)}; i.closest("form").requestSubmit(); return 1;`);

    for (const [vname, w, h, mobile] of VIEWPORTS) {
      await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile });
      await ev(`try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} return 1;`).catch(() => 0);
      await send("Page.navigate", { url: URL + "?lang=en" });
      await sleep(1500);
      await ev(`try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} return 1;`);
      await send("Page.navigate", { url: URL + "?lang=en" });
      await sleep(1500);
      await check(`${vname}: with no key the Providers panel says so and offers the key box, and fits the screen`, async () => {
        await waitFor(`!!q("#tab-loader")`, "the page");
        await ev(`q("#tab-loader").click(); return 1;`);
        await waitFor(`!!q("#sub-providers")`, "the models tab");
        await ev(`q("#sub-providers").click(); return 1;`);
        await waitFor(`!!q("#pv-key-input")`, "the key box in the panel");
        const info = JSON.parse(await ev(`const f = q("#pv-key-input").closest("form"); const r = f.getBoundingClientRect();
          return JSON.stringify({ text: f.textContent, wide: document.documentElement.scrollWidth > innerWidth + 1, inside: r.right <= innerWidth + 1 && r.left >= -1, button: !!f.querySelector("button[type=submit]") });`));
        if (!/missing or wrong API key/.test(info.text)) throw new Error("the panel does not say why: " + info.text);
        if (!info.button) throw new Error("no Connect button");
        if (info.wide) throw new Error("the page scrolls sideways");
        if (!info.inside) throw new Error("the key box goes out of the screen");
      });
      await check(`${vname}: a wrong key leaves the key box and the message in place`, async () => {
        await submitKey("not-the-key");
        await sleep(2500);
        await waitFor(`!!q("#pv-key-input") && q("#pv-key-input").value === ""`, "the key box again, empty");
        if (!(await ev(`return /missing or wrong API key/.test(q("#pv-key-input").closest("form").textContent);`))) throw new Error("the message is gone after a wrong key");
      });
      await check(`${vname}: the right key loads the providers in the same panel, with no reload`, async () => {
        await submitKey(KEY);
        await waitFor(`!q("#pv-key-input") && !!q(".pv-external")`, "the providers panel");
        if (await ev(`return !!q("#pv-key-input");`)) throw new Error("the key box is still there");
      });
    }
    if (pageErrors.length) out.push({ name: "page errors", ok: false, error: pageErrors.join(" ;; ") });
    ws.close();
  } finally { await closeEdge(proc, dir); }
  console.log(JSON.stringify(out));
}
main().catch(e => { console.log(JSON.stringify([{ name: "driver", ok: false, error: String(e && e.stack || e) }])); });

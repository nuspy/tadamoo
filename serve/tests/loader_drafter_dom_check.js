"use strict";
// The drafter field of the Loader in a real headless browser: node loader_drafter_dom_check.js <url> <browser exe> <screen name> <language>.
// The world: three small model files in the models folder. Prints [{name, ok, error}] as JSON (read by test_loader_drafter_page.py).
const { spawn } = require("child_process"), fs = require("fs"), os = require("os"), path = require("path");
const { closeEdge, freePort } = require("./edge_profile");
const [URL, EXE, SCREEN, LANG] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const SCREENS = { "desktop 1280x800": [1280, 800, false], "phone 360x640": [360, 640, true], "phone 390x844": [390, 844, true] };

async function main() {
  const [vw, vh, mobile] = SCREENS[SCREEN];
  const port = await freePort(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "ldd-"));
  const proc = spawn(EXE, ["--headless=new", "--lang=en-US", "--disable-gpu", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--disable-features=CalculateNativeWinOcclusion",
    `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, "--window-size=1440,900", "about:blank"], { stdio: "ignore" });
  const out = [];
  try {
    let targets = [];
    for (let i = 0; i < 40 && !targets.some(t => t.type === "page"); i++) { try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch (e) { /* not up yet */ } if (!targets.some(t => t.type === "page")) await sleep(250); }
    const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
    await new Promise(r => { ws.onopen = r; });
    let id = 0; const waits = new Map(), pageErrors = [];
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && waits.has(m.id)) { waits.get(m.id)(m.result || m.error); waits.delete(m.id); }
      else if (m.method === "Runtime.exceptionThrown") pageErrors.push(((m.params.exceptionDetails.exception || {}).description || m.params.exceptionDetails.text || "").slice(0, 300));
    };
    const send = (method, params = {}) => new Promise((r, rej) => { const n = ++id; const t = setTimeout(() => rej(new Error(`${method} did not answer`)), 60000); waits.set(n, v => { clearTimeout(t); r(v); }); ws.send(JSON.stringify({ id: n, method, params })); });
    const ev = async expr => {
      const r = await send("Runtime.evaluate", { expression: `(async () => { const q = (s, r) => (r || document).querySelector(s), qa = (s, r) => [...(r || document).querySelectorAll(s)]; const wait = ms => new Promise(r => setTimeout(r, ms)); ${expr} })()`, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception && r.exceptionDetails.exception.description));
      return r.result.value;
    };
    await send("Page.enable"); await send("Runtime.enable");
    const waitFor = async (expr, what, tries = 100) => { for (let i = 0; i < tries; i++) { try { if (await ev(`return (${expr});`)) return true; } catch (e) { /* not yet */ } await sleep(250); } throw new Error(`never: ${what}`); };
    const check = async (name, fn) => { try { await fn(); out.push({ name, ok: true, error: "" }); } catch (e) { out.push({ name, ok: false, error: e.message + (pageErrors.length ? " | page errors: " + pageErrors.splice(0).join(" ;; ") : "") }); } process.stderr.write(`${out[out.length - 1].ok ? "ok  " : "FAIL"} ${name} ${out[out.length - 1].error.slice(0, 600)}\n`); };
    const tag = `${SCREEN}, ${LANG}`;
    const jget = p => ev(`const r = await fetch(${JSON.stringify(p)}, { headers: authHeaders() }); return JSON.stringify(await r.json());`).then(JSON.parse);
    const jpost = (p, b) => ev(`const r = await fetch(${JSON.stringify(p)}, { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(${JSON.stringify(b)}) }); return JSON.stringify({ status: r.status, body: await r.json() });`).then(JSON.parse);

    // a headless page reports that it is hidden: for these checks it is the page in front
    await send("Page.addScriptToEvaluateOnNewDocument", { source: `Object.defineProperty(document, "hidden", { get: () => false }); Object.defineProperty(document, "visibilityState", { get: () => "visible" }); document.hasFocus = () => true;` });
    await send("Emulation.setDeviceMetricsOverride", { width: vw, height: vh, deviceScaleFactor: 1, mobile });
    await send("Emulation.setTouchEmulationEnabled", { enabled: mobile, maxTouchPoints: 5 });
    await send("Page.navigate", { url: URL + `?lang=${LANG}#loader` });
    await waitFor(`!!q("#ld-models")`, "the page");
    await sleep(600);

    await sleep(800);
    const packs = (await jget("api/models")).models.filter(m => m.kind === "basalt");
    const byName = n => (packs.find(m => m.path.includes(n)) || {}).path;
    const pick = async n => {
      const p = byName(n);
      if (!p) throw new Error("no model file named " + n + " in the list: " + JSON.stringify(packs.map(m => m.path)));
      await ev(`const s = q("#ld-mdl-sel"); s.value = ${JSON.stringify(p)}; s.dispatchEvent(new Event("change", { bubbles: true })); return 1;`);
      await sleep(1800);
    };
    const field = `q('.field[data-name="engine.drafter"]')`;
    const opts = () => ev(`const s = q("#lf-engine-drafter"); return JSON.stringify([...s.options].filter(o => o.value && !o.disabled && !o.hidden).map(o => o.value))`).then(JSON.parse);
    const box = `q("#lf-mtp")`;

    await waitFor(`!!q("#ld-mdl-sel") && !!${field}`, "the Loader and its drafter field", 80);
    await check(`${tag}: a model with an MTP and a block drafter offers the three, and the field sits with the MTP box and the verify window`, async () => {
      await pick("Both-Drafters");
      await waitFor(`!${field}.hidden && !${field}.classList.contains("gone")`, "the field is shown");
      const o = await opts();
      if (JSON.stringify(o) !== JSON.stringify(["mtp", "dflash2", "dmtp"])) throw new Error("the choices: " + JSON.stringify(o));
      const same = await ev(`return ${field}.parentElement === q('.field[data-name="engine.spec"]').parentElement`);
      if (!same) throw new Error("the field is not in the speed group with the verify window");
    });
    await check(`${tag}: the field follows the MTP box`, async () => {
      await ev(`if (${box}.checked) ${box}.click(); return 1;`);
      await waitFor(`q("#lf-engine-drafter").disabled`, "the field is off with the MTP box off");
      await ev(`if (!${box}.checked) ${box}.click(); return 1;`);
      await waitFor(`!q("#lf-engine-drafter").disabled`, "the field is on again");
    });
    await check(`${tag}: a model with only an MTP has no choice to make, and a model of another family has the field gone`, async () => {
      await pick("Mtp-Only");
      await waitFor(`${field}.hidden`, "the field is hidden for a single drafter");
      await pick("Other-Family");
      await waitFor(`${field}.hidden || ${field}.classList.contains("gone")`, "the field is gone for another family");
    });
    await check(`${tag}: the choice can be made for the model that has it and the list comes back whole`, async () => {
      await pick("Both-Drafters");
      await ev(`const s = q("#lf-engine-drafter"); s.value = "dflash2"; s.dispatchEvent(new Event("change", { bubbles: true })); return 1;`);
      const v = await ev(`return q("#lf-engine-drafter").value`);
      if (v !== "dflash2") throw new Error("the select did not take the value: " + v);
      await pick("Mtp-Only");
      await pick("Both-Drafters");
      const again = await opts();
      if (again.length !== 3) throw new Error("the choices came back wrong: " + JSON.stringify(again));
    });

    if (pageErrors.length) out.push({ name: `${tag}: no script error`, ok: false, error: pageErrors.splice(0).join(" ;; ") });
  } finally {
    await closeEdge(proc, dir);
  }
  console.log(JSON.stringify(out));
}
main().catch(e => { console.log(JSON.stringify([{ name: "script", ok: false, error: String(e && e.stack || e) }])); });


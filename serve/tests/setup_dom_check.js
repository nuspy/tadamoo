"use strict";
// The setup wizard in a real headless browser: node setup_dom_check.js <url> <browser exe> <screen name> <models folder> [screenshots folder].
// Desktop: the whole wizard through its own controls, Save, and the request Save sent. Phones: every step with its defaults, the layout of each.
// Prints [{name, ok, error}] as JSON (read by test_setup_wizard_page.py, which also reads the files the server wrote).
const { spawn } = require("child_process"), fs = require("fs"), os = require("os"), path = require("path");
const { closeEdge, freePort } = require("./edge_profile");
const [URL, EXE, SCREEN, MODELS, SHOTS] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const SCREENS = { "desktop 1280x800": [1280, 800, false], "phone 360x640": [360, 640, true], "phone 390x844": [390, 844, true] };

async function main() {
  const [vw, vh, mobile] = SCREENS[SCREEN];
  const port = await freePort(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "sud-"));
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
      const r = await send("Runtime.evaluate", { expression: `(async () => { const q = (s, r) => (r || document).querySelector(s), qa = (s, r) => [...(r || document).querySelectorAll(s)]; ${expr} })()`, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails.exception && r.exceptionDetails.exception.description));
      return r.result.value;
    };
    await send("Page.enable"); await send("Runtime.enable");
    const waitFor = async (expr, what, tries = 100) => { for (let i = 0; i < tries; i++) { try { if (await ev(`return (${expr});`)) return true; } catch (e) { /* not yet */ } await sleep(250); } throw new Error(`never: ${what}`); };
    const check = async (name, fn) => { try { await fn(); out.push({ name, ok: true, error: "" }); } catch (e) { out.push({ name, ok: false, error: e.message + (pageErrors.length ? " | page errors: " + pageErrors.splice(0).join(" ;; ") : "") }); } process.stderr.write(`${out[out.length - 1].ok ? "ok  " : "FAIL"} ${name} ${out[out.length - 1].error.slice(0, 600)}\n`); };
    const step = () => ev(`return q("#su-stepno").textContent`);
    const heading = () => ev(`return (q("#su-body h3") || {}).textContent || ""`);
    const next = async () => { const before = await heading(); await ev(`q('#su [data-su="next"]').click(); return 1;`); await waitFor(`(q("#su-body h3") || {}).textContent !== ${JSON.stringify(before)}`, "the next step after " + before); };
    const click = sel => ev(`const e = q(${JSON.stringify(sel)}); if (!e) throw new Error("missing ${sel.replace(/"/g, "'")}"); e.click(); return 1;`);
    const setValue = (sel, v) => ev(`const e = q(${JSON.stringify(sel)}); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); return 1;`);
    const layout = async name => {
      const r = JSON.parse(await ev(`const small = qa("#su button:not([hidden]), #su input, #su select, #su summary, #su label.su-opt, #su label.su-copt").filter(e => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && e.type !== "radio" && e.type !== "checkbox" && b.height < 43.5; })
        .map(e => (e.textContent || e.id || e.tagName).trim().slice(0, 24) + ":" + Math.round(e.getBoundingClientRect().height));
        const d = q("#su").getBoundingClientRect(), wide = qa("#su-body *").filter(e => e.getBoundingClientRect().right > innerWidth + 1).map(e => e.tagName + "." + e.className).slice(0, 4);
        return JSON.stringify({ small, wide, sw: document.documentElement.scrollWidth, iw: innerWidth, dw: Math.round(d.width) })`));
      if (mobile && r.small.length) throw new Error(`${name}: controls under 44 px: ${r.small.join(", ")}`);
      if (r.wide.length || r.dw > r.iw + 1) throw new Error(`${name}: wider than the screen: ${r.wide.join(", ")} (dialog ${r.dw} of ${r.iw})`);
      if (SHOTS) {
        const shot = await send("Page.captureScreenshot", { format: "png" });
        fs.writeFileSync(path.join(SHOTS, `${SCREEN.replace(/\W+/g, "-")}-${name.replace(/\W+/g, "-")}.png`), Buffer.from(shot.data, "base64"));
      }
    };
    const tag = SCREEN;

    await send("Page.addScriptToEvaluateOnNewDocument", { source: `Object.defineProperty(document, "hidden", { get: () => false }); Object.defineProperty(document, "visibilityState", { get: () => "visible" }); document.hasFocus = () => true;` });
    await send("Emulation.setDeviceMetricsOverride", { width: vw, height: vh, deviceScaleFactor: 1, mobile });
    await send("Emulation.setTouchEmulationEnabled", { enabled: mobile, maxTouchPoints: 5 });
    await send("Page.navigate", { url: URL + "?lang=en#chat" });
    await waitFor(`!!q("#setup-open") && !!window.TadamooSetup`, "the page");
    await sleep(500);

    await check(`${tag}: the Setup button in the bar opens the wizard on its first step`, async () => {
      const b = JSON.parse(await ev(`const b = q("#setup-open").getBoundingClientRect(); return JSON.stringify({ h: b.height, w: b.width, top: b.top })`));
      if (b.w === 0) throw new Error("the Setup button is not visible");
      if (mobile && (b.h < 43.5 || b.w < 43.5)) throw new Error("the Setup button is smaller than 44 px: " + JSON.stringify(b));
      await click("#setup-open");
      await waitFor(`q("#su") && q("#su").open && /This PC/.test(q("#su-body").textContent)`, "the first step");
      if (!/^Step 1 of /.test(await step())) throw new Error("step label " + await step());
      await layout("welcome");
    });

    if (mobile) {
      await check(`${tag}: every step with its defaults fits the screen`, async () => {
        for (let i = 0; i < 12; i++) {
          if (await ev(`return q('#su [data-su="next"]').hidden`)) break;
          if (/Choose a model/.test(await heading())) await click('#su input[name="model"][value=""]');
          if (/Who answers/.test(await heading())) await click('#su input[name="primary"][value="local"]');
          if (/Talk with TaDaMoo/.test(await heading()) && await ev(`return q('#su input[data-k="voice_dl"]').checked`)) await click('#su input[data-k="voice_dl"]');   // nothing is downloaded by the check
          await next();
          await layout((await heading()).slice(0, 20));
        }
        if (!/Check and save/.test(await heading())) throw new Error("the last step is " + await heading());
      });
    } else {
      await check(`${tag}: the path, the folder and the model can be chosen, and the model skipped`, async () => {
        await next();
        if (!/Where should TaDaMoo think/.test(await heading())) throw new Error(await heading());
        await click('#su input[name="path"][value="engine"]');
        await next();
        await setValue("#su-mdir", MODELS);
        await waitFor(`q("#su-vdir").value.endsWith("voice")`, "the voice folder follows the models folder");
        await next();
        if (!/Choose a model/.test(await heading())) throw new Error(await heading());
        await waitFor(`!!q('#su input[name="model"][value=""]')`, "the skip choice");
        await click('#su input[name="model"][value=""]');
        await next();
      });

      await check(`${tag}: a cloud service without a key is refused with a message, the local engine passes`, async () => {
        if (!/Who answers/.test(await heading())) throw new Error(await heading());
        await click('#su input[name="primary"][value="cloud"]');
        await waitFor(`!!q("#su-cloud-key")`, "the key field");
        const kind = await ev(`return q("#su-cloud-kind").value`), model = await ev(`return q("#su-cloud-model").value`);
        if (kind !== "orcarouter" || model !== "orcarouter/free") throw new Error(`the default service is ${kind} ${model}`);
        if (await ev(`return !!q('#su input[data-k="consent"]')`)) throw new Error("the wizard still asks for a consent for a cloud service");
        await ev(`q('#su [data-su="next"]').click(); return 1;`);
        await waitFor(`/Paste the API key/.test(q("#su-msg").textContent)`, "the message about the key");
        const asked = [], shop = require("http").createServer((q0, a0) => { asked.push([q0.url, q0.headers.authorization]); a0.setHeader("content-type", "application/json"); a0.end('{"data":[{"id":"m-one"},{"id":"m-two"}]}'); });
        await new Promise(ok => shop.listen(0, "127.0.0.1", ok));
        try {                                                                                         // the subscription is offered with its address; another address and its models work too
          await setValue("#su-cloud-kind", "qwen_plan");
          await waitFor(`/token-plan/.test(q("#su-cloud-url").value)`, "the address of the Qwen subscription");
          await setValue("#su-cloud-kind", "openai_compat");
          await waitFor(`q("#su-cloud-url").value === ""`, "a service with no address of its own");
          await setValue("#su-cloud-url", `http://127.0.0.1:${shop.address().port}/v1`);
          await setValue("#su-cloud-key", "k-test");
          await click('#su [data-su="models"][data-which="cloud"]');
          await waitFor(`!!q("#su-cloud-pick")`, "the list of the models");
          await setValue("#su-cloud-pick", "m-two");
          await waitFor(`q("#su-cloud-model").value === "m-two"`, "the chosen model");
          if (!asked.some(x => /\/models$/.test(x[0]) && x[1] === "Bearer k-test")) throw new Error("asked: " + JSON.stringify(asked));
          await setValue("#su-cloud-key", "");
        } finally { shop.close(); }
        await click('#su input[name="primary"][value="keep"]');                                       // leaving it as it is asks for no key and passes
        await waitFor(`!q("#su-cloud-key")`, "the key field goes away");
        await next();
        if (!/Talk with TaDaMoo/.test(await heading())) throw new Error("leaving the main model as it is did not pass: " + await heading());
        await ev(`q('#su [data-su="back"]').click(); return 1;`);
        await waitFor(`/Who answers/.test(q("#su-body").textContent)`, "back to the main model");
        await click('#su input[name="primary"][value="local"]');
        await next();
      });

      await check(`${tag}: the voice choices and the download box`, async () => {
        if (!/Talk with TaDaMoo/.test(await heading())) throw new Error(await heading());
        await setValue("#su-lang", "hu");
        await setValue("#su-tts", "kokoro");
        await click('#su input[data-k="voice_dl"]');
        if (await ev(`return q('#su input[data-k="voice_dl"]').checked`)) throw new Error("the download box is still ticked");
        await next();
        if (!/A face for TaDaMoo/.test(await heading())) throw new Error(await heading());
        if (await ev(`return q('#su input[data-k="avatar_download"]').checked`)) throw new Error("the avatar download is ticked by default");
        await next();
        await waitFor(`qa("#su .in-card").length > 3`, "the functions that can be installed");
        if (await ev(`return qa('#su .in-tick input:checked:not(:disabled)').length`)) throw new Error("a function is ticked by default");
        await layout("functions");
        await next();
      });

      await check(`${tag}: no connector is ticked, two are chosen, Google's steps open`, async () => {
        if (!/Connect your apps/.test(await heading())) throw new Error(await heading());
        const n = await ev(`return qa('#su input[data-c]').length`), ticked = await ev(`return qa('#su input[data-c]:checked').length`);
        if (n !== 19 || ticked !== 0) throw new Error(`${n} boxes, ${ticked} ticked`);
        await click('#su input[data-c="google"]'); await click('#su input[data-c="weather"]');
        await click("#su .su-google summary");
        await waitFor(`q("#su .su-google").open && qa("#su .su-google li").length === 4`, "Google's four steps");
        await layout("connectors");
        await next();
      });

      await check(`${tag}: the permission level, the summary, Save and the request it sent`, async () => {
        await click('#su input[name="level"][value="read_only"]');
        await next();
        if (!/Check and save/.test(await heading())) throw new Error(await heading());
        await layout("summary");
        await ev(`window.__sent = []; const f = window.fetch; window.fetch = (u, o) => { if (String(u).includes("api/setup/apply")) window.__sent.push(o.body); return f(u, o); }; return 1;`);
        await click('#su [data-su="save"]');
        await waitFor(`/Saved/.test(q("#su-body h3").textContent)`, "the saved list");
        const sent = JSON.parse(await ev(`return window.__sent[0]`)), a = sent.answers;
        const want = { path: "engine", models_dir: MODELS, primary: "local", language: "hu", tts: "kokoro", voice_dl: false, level: "read_only" };
        for (const [k, v] of Object.entries(want)) if (a[k] !== v) throw new Error(`Save sent ${k}=${JSON.stringify(a[k])}, the page showed ${JSON.stringify(v)}`);
        if (a.connectors.sort().join() !== "google,weather") throw new Error("connectors " + a.connectors);
        if (a.model !== "") throw new Error("model " + a.model);
        const bad = await ev(`return qa("#su .su-res li[data-ok=false]").map(e => e.textContent).join(" | ")`);
        if (bad) throw new Error("parts not saved: " + bad);
        await layout("saved");
      });

      await check(`${tag}: Google is one button that asks its client once, the others open Connectors with the search written`, async () => {
        await waitFor(`qa("#su .ac-row").length === 1 && qa('#su [data-su="connect"]').length === 1`, "one row for Google, one button for the weather");
        await click("#su .ac-row button");
        await waitFor(`!!q("#ac-google-text") && !!q("#ac-google-password")`, "the two values of Google's client");
        await layout("google");
        await click('#su [data-su="connect"]');
        await waitFor(`!q("#su").open && viewOn === "connectors" && !!q("#cx-filter").value`, "Connectors searched");
      });

      await check(`${tag}: opened again, the wizard brings the answers back`, async () => {
        await click("#setup-open");
        await waitFor(`q("#su").open && /answers from last time/.test(q("#su-body").textContent)`, "the note about the earlier answers");
        await next();
        if (!(await ev(`return q('#su input[name="path"][value="engine"]').checked`))) throw new Error("the path is not the one saved");
        await click('#su-x');
      });
    }
    if (pageErrors.length) out.push({ name: `${tag}: no script error`, ok: false, error: pageErrors.splice(0).join(" ;; ") });
  } finally {
    await closeEdge(proc, dir);
  }
  console.log(JSON.stringify(out));
}
main().catch(e => { console.log(JSON.stringify([{ name: "script", ok: false, error: String(e && e.stack || e) }])); });

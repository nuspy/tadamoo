"use strict";
// Opens pages of Settings in a real headless browser, at a phone's and a desktop's size and in both languages: node pages_look.js <url> <browser exe> <folder for the pictures> <sub:section id> ...
// Each page must be shown with its content, must not scroll sideways, and on a phone every control must be at least 44 px high. Prints [{name, ok, error}] as JSON and leaves one picture for each.
const { spawn } = require("child_process"), fs = require("fs"), os = require("os"), path = require("path");
const { closeEdge, freePort } = require("./edge_profile");
const [URL_, EXE, SHOTS, ...PAGES] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const SIZES = [["360", 360, 640, true], ["390", 390, 844, true], ["1280", 1280, 800, false]];

(async () => {
  const port = await freePort(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "look-")), out = [];
  const proc = spawn(EXE, ["--headless=new", "--disable-gpu", `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, "about:blank"], { stdio: "ignore" });
  try {
    let page;
    for (let i = 0; i < 60 && !page; i++) { await sleep(250); try { page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === "page"); } catch (e) { /* not up yet */ } }
    const ws = new WebSocket(page.webSocketDebuggerUrl), waits = new Map();
    await new Promise(r => { ws.onopen = r; });
    let id = 0, errors = [];
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && waits.has(m.id)) { waits.get(m.id)(m.result || m.error); waits.delete(m.id); }
      else if (m.method === "Runtime.exceptionThrown") errors.push(((m.params.exceptionDetails.exception || {}).description || m.params.exceptionDetails.text || "").slice(0, 200));
    };
    const send = (method, params = {}) => new Promise(r => { waits.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
    const ev = async expression => { const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception.description); return r.result.value; };
    await send("Page.enable"); await send("Runtime.enable");
    for (const lang of ["it", "en"]) for (const [size, width, height, mobile] of SIZES) {
      await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
      await send("Page.navigate", { url: `${URL_}?lang=${lang}` });
      for (let i = 0; i < 60; i++) { await sleep(250); if (await ev(`typeof view === "function" && !!window.SUBTABS && document.readyState === "complete"`)) break; }
      for (const target of PAGES) {
        const [sub, section] = target.split(":"), name = `${section} ${size} ${lang}`;
        errors = [];
        try {
          await ev(`view("settings"); document.getElementById("sub-${sub}").click(); 1`);
          await sleep(400);
          for (let i = 0; i < 40 && !(await ev(`!!document.getElementById("${section}")`)); i++) await sleep(250);      // a block the page draws once its data came
          await ev(`window.Layout && Layout.reveal(document.getElementById("${section}")); 1`);      // the card tab it is behind
          for (let i = 0, last = "", same = 0; i < 40 && same < 4; i++) {        // until what it shows stays the same for a second
            await sleep(250);
            const now = await ev(`document.getElementById("${section}").innerText`);
            same = now === last && now.length > 40 && !/(Caricamento|Loading)/.test(now) ? same + 1 : 0; last = now;
          }
          const seen = await ev(`(() => { const s = document.getElementById("${section}"); s.scrollIntoView({ block: "start" });
            const small = [...s.querySelectorAll("button, select, textarea, input:not([type=checkbox]):not([type=radio])")].filter(e => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && b.height < 43.5; }).map(e => (e.id || e.textContent.trim()).slice(0, 24) + " " + Math.round(e.getBoundingClientRect().height));
            const wide = [...s.querySelectorAll("*")].filter(e => e.getBoundingClientRect().right > innerWidth + 1).length;
            return { shown: s.offsetParent !== null && s.innerText.length > 40 && !/(Caricamento|Loading)/.test(s.innerText), side: document.documentElement.scrollWidth > innerWidth + 1, wide, small, keys: (s.textContent.match(/\\b(ob|di|ls|me|us)\\.[a-z]+(\\.[a-z]+)*\\b|undefined|\\bNaN\\b/g) || []).slice(0, 4) }; })()`);
          const box = await ev(`(() => { const b = document.getElementById("${section}").getBoundingClientRect(); return { x: 0, y: Math.max(0, b.top + scrollY), width: innerWidth, height: Math.min(b.height + 10, 1700), scale: 1 }; })()`);
          const shot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip: box });
          if (shot.data) fs.writeFileSync(path.join(SHOTS, `${section}-${size}-${lang}.png`), Buffer.from(shot.data, "base64"));
          const bad = [!seen.shown && "not shown", (seen.side || seen.wide) && `goes past the side (${seen.wide})`, mobile && seen.small.length && "small: " + seen.small.join(", "), seen.keys.length && "raw text: " + seen.keys, errors.length && "errors: " + errors].filter(Boolean);
          out.push({ name, ok: !bad.length, error: bad.join("; ") });
        } catch (e) { out.push({ name, ok: false, error: e.message }); }
      }
    }
  } finally { await closeEdge(proc, dir); }
  console.log(JSON.stringify(out));
})();

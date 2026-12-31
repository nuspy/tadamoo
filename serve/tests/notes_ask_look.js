"use strict";
// The question about the notes of a deleted conversation, in a real headless browser at a phone's size and a desktop's: node notes_ask_look.js <url> <browser exe> <picture folder> <conversation id> ...
// For each conversation: the cross is pressed, the question must appear in the list, whole and inside the window; then "keep", "delete" and "nothing" are pressed in turn. Prints [{answer, size, text, heights, side, gone}].
const { spawn } = require("child_process"), fs = require("fs"), os = require("os"), path = require("path");
const { closeEdge, freePort } = require("./edge_profile");
const [URL_, EXE, SHOTS, ...IDS] = process.argv.slice(2), sleep = ms => new Promise(r => setTimeout(r, ms));
const RUNS = [[2, 360, 640, true], [0, 360, 640, true], [1, 1280, 800, false]];      // which button of the question, and the window

(async () => {
  const port = await freePort(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "notes-")), out = [];
  const proc = spawn(EXE, ["--headless=new", "--disable-gpu", `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, "about:blank"], { stdio: "ignore" });
  try {
    let page;
    for (let i = 0; i < 60 && !page; i++) { await sleep(250); try { page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === "page"); } catch (e) { /* not up yet */ } }
    const ws = new WebSocket(page.webSocketDebuggerUrl), waits = new Map();
    await new Promise(r => { ws.onopen = r; });
    let id = 0;
    ws.onmessage = ev => { const m = JSON.parse(ev.data); if (m.id && waits.has(m.id)) { waits.get(m.id)(m.result || m.error); waits.delete(m.id); } };
    const send = (method, params = {}) => new Promise(r => { waits.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
    const ev = async expression => { const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception.description); return r.result.value; };
    const until = async expression => { for (let i = 0; i < 60; i++) { if (await ev(expression)) return true; await sleep(250); } return false; };
    await send("Page.enable"); await send("Runtime.enable");
    for (const [n, [button, width, height, mobile]] of RUNS.entries()) {
      const row = `[...document.querySelectorAll(".cv")].find(li => li.textContent.includes("${IDS[n]}"))`;
      await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
      await send("Page.navigate", { url: `${URL_}?lang=it&n=${n}#chat` });
      const listed = await until(`typeof view === "function" && document.readyState === "complete" && !!(${row})`);
      if (!listed) { out.push({ answer: button, error: "not in the list" }); continue; }
      if (await ev(`document.getElementById("convs").classList.contains("shut")`)) await ev(`document.getElementById("cv-toggle").click(); 1`);      // on a phone the column starts closed
      await ev(`(${row}).querySelector(".cv-del").click(); 1`);
      const asked = await until(`!!document.querySelector(".cv-ask")`);
      const seen = asked ? await ev(`(() => { const b = document.querySelector(".cv-ask");
        b.scrollIntoView({ block: "center" }); return { text: b.innerText, heights: [...b.querySelectorAll("button")].map(x => Math.round(x.getBoundingClientRect().height)),
        side: document.documentElement.scrollWidth > innerWidth + 1 }; })()`) : {};
      const shot = await send("Page.captureScreenshot", { format: "png" });
      if (shot.data) fs.writeFileSync(path.join(SHOTS, `notes-${n}.png`), Buffer.from(shot.data, "base64"));
      if (asked) await ev(`document.querySelectorAll(".cv-ask button")[${button}].click(); 1`);
      await sleep(1200);
      out.push({ answer: button, size: width, ...seen, gone: !(await ev(`!!(${row})`)) });
    }
  } finally { await closeEdge(proc, dir); }
  console.log(JSON.stringify(out));
})();

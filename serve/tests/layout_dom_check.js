"use strict";
// The saved arrangement (layout.js) on the real pages: prints one JSON object of facts. argv: browser, url
const { spawn } = require("child_process"), fs = require("fs"), os = require("os"), path = require("path");
const { closeEdge } = require("./edge_profile");
const wait = t => new Promise(r => setTimeout(r, t));
(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "layout-")), browser = spawn(process.argv[2], ["--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + dir, "--no-first-run", "about:blank"]);
  let ws;
  try {
    const f = path.join(dir, "DevToolsActivePort");
    for (let i = 0; i < 100 && !fs.existsSync(f); i++) await wait(100);
    await wait(200);
    const page = (await (await fetch(`http://127.0.0.1:${fs.readFileSync(f, "utf8").split("\n")[0]}/json`)).json()).find(t => t.type === "page");
    ws = new WebSocket(page.webSocketDebuggerUrl); await new Promise(r => { ws.onopen = r; });
    let id = 0; const pending = {}, errors = [];
    ws.onmessage = e => { const m = JSON.parse(e.data); if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text); if (pending[m.id]) { pending[m.id](m.result); delete pending[m.id]; } };
    const send = (method, params = {}) => new Promise(r => { pending[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
    const js = async x => { const r = await send("Runtime.evaluate", { expression: `(async()=>{const wait=t=>new Promise(r=>setTimeout(r,t));const seen=e=>e.getClientRects().length>0;const rows=()=>[...document.querySelectorAll("[data-ly-parent]")].map(r=>[...r.querySelectorAll("[data-ly-node]")].filter(seen).map(b=>b.dataset.lyNode));${x}})()`, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description); return r.result.value; };
    const width = w => send("Emulation.setDeviceMetricsOverride", { width: w, height: 1000, deviceScaleFactor: 1, mobile: false });
    await send("Runtime.enable"); await send("Page.enable"); await width(1500);
    await send("Page.navigate", { url: process.argv[3] + "?lang=it" }); await wait(3500);
    const out = {};
    out.empty = await js(`return [Layout.active(),document.querySelectorAll(".ly-grid,.ly-item,[data-ly-node]").length,document.body.classList.contains("ly-on")]`);
    out.moved = await js(`const E=Layout.edit;E.on(true);E.move("v:phone","v:settings","s:settings/voice");E.move("v:settings","v:rag","");window.SAVED=E.get();E.on(false);await wait(300);return rows()`);
    out.itself = await js(`return [Layout.edit.move("v:settings","v:phone",""),Layout.edit.inside("v:settings","v:phone")]`);
    out.link = await js(`openPage("settings","system");await wait(500);return [Layout.edit.current(),document.querySelector("#view-settings").hidden]`);
    const cols = `const g=[...document.querySelectorAll(".view:not([hidden]).ly-grid")][0];return g?getComputedStyle(g).gridTemplateColumns.split(" ").length:0`;
    await js(`openPage("settings","network");await wait(300);Layout.edit.set({blocks:{"s:settings/network":{together:true,mode:"steps",from:[900,1400,0]}}});await wait(500)`);
    out.steps = [];
    for (const w of [1500, 1000, 700]) { await width(w); await wait(600); out.steps.push(await js(cols)); }
    await width(1500); await wait(600);
    out.overlaps = await js(`const b=[...document.querySelectorAll(".view:not([hidden]) > .ly-item, .view:not([hidden]) .ly-wrap > .ly-item")].filter(seen).map(e=>e.getBoundingClientRect());let n=0;b.forEach((x,i)=>b.slice(i+1).forEach(y=>{if(x.left<y.right-1&&y.left<x.right-1&&x.top<y.bottom-1&&y.top<x.bottom-1)n++}));return [b.length>2,n]`);
    out.other = await js(`openPage("stats","hardware");await wait(500);return [...document.querySelectorAll(".view")].filter(seen).map(v=>v.id)`);       // a laid out page that is closed is not seen beside the open one
    out.back = await js(`openPage("settings","network");Layout.edit.set({blocks:{}});await wait(500);return [Layout.active(),document.querySelectorAll(".view:not([hidden]) .ly-item, .view:not([hidden]).ly-grid").length,[...document.querySelectorAll(".bar .tabs .tab")].filter(seen).map(b=>b.dataset.view)]`);
    out.errors = errors;
    console.log(JSON.stringify(out));
  } catch (e) { console.log(JSON.stringify({ failed: e.stack })); } finally { try { ws && ws.close(); } catch (e) { /* closed */ } await closeEdge(browser, dir); }
})();

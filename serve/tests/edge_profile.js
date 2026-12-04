"use strict";
// The headless Edge of the page checks keeps its profile (about 1 GB) in the temp folder: it is removed only after Edge has exited, and again
// while Edge's helper processes still hold its files, so no check leaves one behind.
const fs = require("fs");

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function closeEdge(proc, dir) {
  if (proc && proc.exitCode === null && proc.signalCode === null) {
    const exited = new Promise(r => proc.once("exit", r));
    try { proc.kill(); } catch (e) { /* gone */ }
    await Promise.race([exited, sleep(10000)]);
  }
  for (let i = 0; i < 30 && dir && fs.existsSync(dir); i++) {
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) { /* a helper process still holds a file */ }
    if (fs.existsSync(dir)) await sleep(500);
  }
}

module.exports = { closeEdge };

"use strict";
/* The KV cache in RAM: the automatic switch and the cell count are one setting, and this is the rule between them. With the
   switch on the Loader decides the split and the count is locked and empty; a format the engine cannot stream (k8v4) keeps
   the whole KV cache in VRAM, so the switch and the count are both locked. Pure functions; loader.js reads and writes the form. */
(function (root) {
  const NO_STREAM = ["k8v4"];

  /* What the two controls look like for the chosen format and the switch: {auto, autoLocked, numberLocked, clearNumber, note}. */
  /* `byHost`: a model whose engine moves the cells whole (Mistral 5, Muse Glimmer): a switch of its own takes the count's place. */
  const state = (kv, auto, byHost, host) => {
    if (byHost) {
      const on = !!auto;
      return { auto: on, autoLocked: false, numberLocked: true, clearNumber: true, hostShown: true, hostLocked: on, host: !on && !!host,
               note: on ? "auto" : host ? "host" : "manual" };
    }
    const stream = !NO_STREAM.includes(kv || "fp16");
    const on = !!auto && stream;
    return { auto: on, autoLocked: !stream, numberLocked: on || !stream, clearNumber: on || !stream, note: !stream ? "k8v4" : on ? "auto" : "manual" };
  };

  /* The word the server reads for "the Loader decides", and whether a stored value is it. */
  const isAuto = value => typeof value === "string" && value.trim().toLowerCase() === "auto";
  const isHost = value => typeof value === "string" && value.trim().toLowerCase() === "host";
  const toValue = (auto, number, host) => (auto ? "auto" : host ? "host" : number);

  const api = { state, isAuto, isHost, toValue };
  root.TadamooKvRam = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);

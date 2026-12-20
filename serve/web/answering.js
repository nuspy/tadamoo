"use strict";
/* The top bar says which model answers now: "Provider: model" when the Chat is on a provider (its own choice or the Primary model). With the
   local engine answering, the bar keeps showing the loaded model as it always did. That is the route chosen; when the person picked another
   model because that one did not answer, and it answered the last call of a conversation, the bar says that too.
   Asked again every few seconds, and at once when Providers changes something. What the server says is put in as text. */
(() => {
  const el = document.getElementById("model-now");
  if (!el) return;
  let timer = 0;
  async function ask() {
    clearTimeout(timer);
    try {
      const r = await fetch("api/llm/answering", { cache: "no-store", headers: authHeaders() });
      const d = r.ok ? await r.json() : null;
      const chat = d && d.chat;
      const onProvider = !!(chat && chat.provider);
      const last = d && d.last && d.last.label ? d.last.label : "";      // another route than this one answered the last call of a conversation
      el.hidden = !last && (!chat || !chat.label || chat.label === "—");
      if (!el.hidden) {
        el.dataset.local = onProvider || last ? "" : "1";              // the loaded model is already in the bar on a wide screen; on a narrow one it is not
        el.dataset.fell = last ? "1" : "";
        el.textContent = `${T("hd.answers")}: ${chat && chat.label ? chat.label : "—"}` + (last ? ` · ${T("hd.answers.last", last)}` : "");
      }
    } catch (e) { el.hidden = true; }
    timer = setTimeout(ask, 8000);
  }
  document.addEventListener("basalt:llm-changed", ask);
  ask();
})();

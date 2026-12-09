"use strict";
/* Settings > Shortcuts: the keys of the program in one place (the page's own, the voice's global ones, the clipboard history), the dictation's
   settings, and the command line (terminal.js fills its own section). The keys are the program's defaults; where one can be changed the row says where. */
(function () {
  const keysRoot = document.getElementById("sc-keys-root"), dictRoot = document.getElementById("sc-dict-root");
  if (!keysRoot || !dictRoot) return;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }

  // [keys, what they do, where they can be changed (empty: fixed)]
  const GROUPS = [
    ["sc.g.page", [["Ctrl+K", "sc.k.palette", ""], ["Alt+1 … Alt+9", "sc.k.tabs", ""], ["Shift+Tab", "sc.k.mode", ""]]],
    ["sc.g.voice", [["Ctrl+Shift+F1", "sc.k.f1", "sc.w.hotkeys"], ["Ctrl+Shift+F2", "sc.k.f2", "sc.w.hotkeys"], ["Ctrl+Shift+F4", "sc.k.f4", "sc.w.hotkeys"],
                    ["Ctrl+Shift+F5", "sc.k.f5", "sc.w.hotkeys"], ["Shift+F4", "sc.k.copilot", "sc.w.hotkeys"]]],
    ["sc.g.dictation", [["Alt+Space", "sc.k.dictation", "sc.w.dictation"]]],
    ["sc.g.clipboard", [["Ctrl+Alt+↑", "sc.k.clip.copy", ""], ["Ctrl+Alt+← / →", "sc.k.clip.move", ""], ["Ctrl+Alt+↓", "sc.k.clip.paste", ""]]],
  ];

  function paintKeys() {
    const parts = [el("p", "setnote", T("sc.keys.intro"))];
    for (const [title, rows] of GROUPS) {
      const box = el("div", "sc-group");
      box.append(el("h3", "sc-h", T(title)));
      const dl = el("dl", "sc-list");
      for (const [keys, what, where] of rows) {
        const dt = el("dt"), dd = el("dd");
        dt.append(el("kbd", "", keys));
        dd.append(el("span", "", T(what)));
        if (where) dd.append(el("span", "sc-where", T(where)));
        dl.append(dt, dd);
      }
      box.append(dl);
      parts.push(box);
    }
    keysRoot.replaceChildren(...parts);
  }

  function paintDictation() {
    if (window.VoiceDictation && !dictRoot.querySelector(".vt-card, section")) dictRoot.replaceChildren(window.VoiceDictation.settingsCard(api));
  }

  const shown = () => document.body.dataset.view === "settings" && !document.getElementById("sc-keys").hidden;
  document.addEventListener("tadamoo:sub", e => { if (e.detail === "shortcuts") { paintKeys(); paintDictation(); } });
  document.addEventListener("tadamoo:lang", () => { if (shown()) { paintKeys(); dictRoot.replaceChildren(); paintDictation(); } });
  if (shown()) { paintKeys(); paintDictation(); }
})();

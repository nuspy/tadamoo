/* What the mods of a conversation show: a status line, a toast, the lines they have for the person, a band above the prompt and panes. The mods send trees of elements
   ({component, props, children}); this draws them with the page's own elements, as text (never as markup), and sends back what the person presses or changes. */
const modsUi = (() => {
  const $ = id => document.getElementById(id);
  const T = (k, ...a) => (window.t ? window.t(k, ...a) : k);
  let send = () => {};
  const SAFE_URL = /^https?:\/\//i;
  const slots = new Map();

  function mk(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }

  function handlerOf(v) { return v && typeof v === "object" && typeof v.$handler === "string" ? v.$handler : ""; }

  function style(el, p) {
    if (p.bold) el.style.fontWeight = "700";
    if (p.italic) el.style.fontStyle = "italic";
    if (p.dimColor) el.classList.add("mod-dim");
    if (p.underline) el.style.textDecoration = "underline";
  }

  // an element of the tree as a node of the page; unknown ones show their children, so a mod drawn for another page still reads
  function draw(node) {
    if (node === null || node === undefined) return document.createTextNode("");
    if (typeof node === "string" || typeof node === "number") return document.createTextNode(String(node));
    const p = node.props || {}, kids = node.children || [];
    const fill = el => { kids.forEach(k => el.append(draw(k))); return el; };
    switch (node.component) {
      case "Box": {
        const el = mk("div", "mod-box");
        el.style.display = "flex";
        el.style.flexDirection = p.flexDirection === "row" ? "row" : "column";
        if (Number.isFinite(p.gap)) el.style.gap = `${Math.min(24, Math.max(0, p.gap)) * 4}px`;
        if (Number.isFinite(p.padding)) el.style.padding = `${Math.min(8, Math.max(0, p.padding)) * 4}px`;
        if (p.flexWrap === "wrap") el.style.flexWrap = "wrap";
        return fill(el);
      }
      case "Text": { const el = mk("span", "mod-text"); style(el, p); return fill(el); }
      case "Code": return fill(mk("pre", "mod-code"));
      case "Markdown": { const el = mk("div", "mod-md"); el.style.whiteSpace = "pre-wrap"; return fill(el); }
      case "Link": {
        const url = String(p.href || p.url || "");
        const el = SAFE_URL.test(url) ? mk("a", "mod-link") : mk("span", "mod-link");
        if (el.tagName === "A") { el.href = url; el.target = "_blank"; el.rel = "noopener noreferrer"; }
        return fill(el);
      }
      case "Button": {
        const el = mk("button", "btn ghost mod-button");
        el.type = "button";
        const key = handlerOf(p.onPress);
        if (key) el.onclick = () => send(key, undefined);
        else el.disabled = true;
        return fill(el);
      }
      case "Input": {
        const el = mk("input", "mod-input");
        el.type = "text"; el.value = p.value === undefined ? "" : String(p.value); el.placeholder = p.placeholder ? String(p.placeholder) : "";
        const change = handlerOf(p.onInput), submit = handlerOf(p.onSubmit);
        if (change) el.oninput = () => send(change, el.value);
        if (submit) el.onkeydown = ev => { if (ev.key === "Enter") send(submit, el.value); };
        return el;
      }
      case "Select": {
        const el = mk("select", "mod-select");
        (Array.isArray(p.options) ? p.options : []).forEach(o => { const opt = mk("option", "", String(o && o.label !== undefined ? o.label : o)); opt.value = String(o && o.value !== undefined ? o.value : o); el.append(opt); });
        if (p.value !== undefined) el.value = String(p.value);
        const change = handlerOf(p.onSelect) || handlerOf(p.onChange);
        if (change) el.onchange = () => send(change, el.value);
        return el;
      }
      default: return fill(mk("div", "mod-box"));
    }
  }

  function host(slot) {
    if (slot === "band") return $("mod-band");
    const id = "mod-pane-" + slot.slice(5).replace(/[^A-Za-z0-9_-]/g, "_");
    let pane = $(id);
    if (!pane) {
      pane = mk("section", "mod-pane"); pane.id = id; pane.setAttribute("role", "region");
      pane.append(mk("h3", "mod-pane-title"), mk("div", "mod-pane-body"));
      ($("mod-panes") || document.body).append(pane);
    }
    return pane;
  }

  function show(slot, title, tree) {
    const el = host(slot);
    if (!el) return;
    if (tree === null || tree === undefined) { el.hidden = true; if (slot !== "band") el.remove(); return; }
    el.hidden = false;
    const body = slot === "band" ? el : el.querySelector(".mod-pane-body");
    if (slot !== "band") el.querySelector(".mod-pane-title").textContent = title || "";
    body.replaceChildren(draw(tree));
    slots.set(slot, true);
  }

  let toastTimer = 0;
  function toast(text) {
    const el = $("mod-toast");
    if (!el || !text) return;
    el.textContent = text; el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
  }

  /* an event of the conversation that is the mods' */
  function event(e, note) {
    switch (e.event) {
      case "mod_ui": {
        const st = $("mod-status");
        if (e.kind === "status") { if (st) { st.textContent = e.text || ""; st.hidden = !e.text; } }
        else if (e.kind === "toast") toast(e.text);
        else if (note && e.text) note(`${e.plugin ? e.plugin + ": " : ""}${e.text}`);
        return true;
      }
      case "mod_line": if (note) note(`${e.plugin ? e.plugin + ": " : ""}${e.line}`); return true;
      case "mod_tree": show(String(e.slot || ""), e.title, e.tree); return true;
      case "mod_dropped": if (note) note(String(e.reason || "")); return true;
      default: return false;
    }
  }

  /* a page that opens a conversation draws what its mods draw now */
  function restore(rec) {
    slots.forEach((_, slot) => show(slot, "", null));
    slots.clear();
    const trees = (rec && rec.mod_trees) || {};
    Object.keys(trees).forEach(slot => show(slot, trees[slot].title, trees[slot].tree));
  }

  return { event, restore, setSender: fn => { send = fn; } };
})();

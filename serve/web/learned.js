"use strict";
/* Settings > Memories > Learned capabilities: the switch of the whole feature, its options, and the kinds of request the harness has
   seen: what each cost the model, whether a recipe for it would be worth having and why. The person can set the verdict of one, forget
   one, or clear everything. Everything shown enters the page as text. */
(function () {
  const host = document.getElementById("lrn-root");
  if (!host) return;

  const ARM_MS = 4000;
  const VERDICTS = ["", "no", "offer", "direct"];
  const NUMBERS = ["traces_needed", "min_saved_turns", "max_params", "max_open_params"];
  let S = null, note = "", armed = "", armTimer = 0, open = false;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };
  const errText = r => (r.data && r.data.error && r.data.error.message) || `HTTP ${r.status}`;
  const verdictText = v => T("lrn.verdict." + (v || "none"));
  const num = v => (typeof v === "number" ? String(Math.round(v * 10) / 10) : "0");

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  function took(r) {
    note = r.ok ? "" : errText(r);
    if (r.ok) S = r.data;
    paint();
  }
  async function refresh() { took(await api("GET", "api/learned")); }
  async function act(action, body) { took(await api("POST", "api/learned/" + action, body)); }
  function arm(key) {
    armed = key; clearTimeout(armTimer);
    armTimer = setTimeout(() => { armed = ""; paint(); }, ARM_MS);
    paint();
  }

  /* ---- the switch and the options ---- */
  function mainSwitch() {
    const box = el("div", "ls-block"), row = el("label", "ls-check"), cb = el("input");
    cb.type = "checkbox"; cb.id = "lrn-on"; cb.checked = !!S.settings.enabled; cb.onchange = () => act("settings", { enabled: cb.checked });
    const text = el("span", "");
    text.append(el("b", "", T("lrn.on.title")), el("span", "help", T(S.settings.enabled ? "lrn.on.help" : "lrn.off.help")));
    row.append(cb, text);
    box.append(row);
    return box;
  }
  function options() {
    const box = el("details", "ls-block lrn-options"), form = el("form", "lrn-form");
    box.open = open; box.ontoggle = () => { open = box.open; };
    box.append(el("summary", "", T("lrn.opt.title")));
    const inputs = {};
    NUMBERS.forEach(name => {
      const wrap = el("div", "lrn-field"), lab = el("label", "", T("lrn.opt." + name)), input = el("input"), range = S.ranges[name] || [0, 99];
      input.type = "number"; input.id = "lrn-o-" + name; lab.htmlFor = input.id; input.inputMode = "numeric";
      input.min = range[0]; input.max = range[1]; input.step = 1; input.value = S.settings[name];
      wrap.append(lab, input, el("span", "help", T("lrn.opt." + name + ".help", range[0], range[1])));
      inputs[name] = input; form.append(wrap);
    });
    form.onsubmit = e => {
      e.preventDefault();
      const changes = {};
      NUMBERS.forEach(name => { changes[name] = Number(inputs[name].value); });
      act("settings", changes);
    };
    form.append(btn(T("lrn.opt.save"), "primary", () => form.requestSubmit()));
    box.append(form);
    return box;
  }

  /* ---- what the tasks left ---- */
  function summary() {
    const box = el("div", "ls-block"), list = el("ul", "ls-sum"), missed = Object.entries(S.not_taught).sort((a, b) => b[1] - a[1]);
    box.append(el("h3", "", T("lrn.sum.title")));
    if (!S.taught && !missed.length) { box.append(el("p", "dim", T("lrn.sum.none"))); return box; }
    list.append(el("li", "", T("lrn.sum.taught", S.taught)));
    missed.forEach(([why, n]) => list.append(el("li", "", T("lrn.sum.missed", n, T("lrn.missed." + why)))));
    box.append(list);
    return box;
  }

  /* ---- one kind of request ---- */
  function verdictPicker(k) {
    const wrap = el("div", "lrn-field"), sel = el("select"), lab = el("label", "", T("lrn.verdict.choose"));
    sel.id = "lrn-pick-" + k.signature; lab.htmlFor = sel.id;
    VERDICTS.forEach(v => {
      const o = el("option", "", v ? verdictText(v) : T("lrn.verdict.auto", verdictText(k.forced ? k.computed : k.verdict)));
      o.value = v; o.selected = k.forced ? v === k.verdict : v === ""; sel.append(o);
    });
    sel.onchange = () => act("verdict", { signature: k.signature, verdict: sel.value });
    wrap.append(lab, sel);
    return wrap;
  }
  function card(k) {
    const li = el("li", "ls-card"), head = el("div", "ls-head"), m = k.measures;
    head.append(el("span", "ls-tag lrn-v-" + (k.verdict || "none"), verdictText(k.verdict)));
    if (k.forced) head.append(el("span", "ls-meta", T("lrn.forced")));
    head.append(el("span", "ls-meta", T("lrn.seen", k.count)), el("span", "ls-meta", T("lrn.kept", k.traces)));
    li.append(head, el("p", "ls-situation", k.request));
    if (k.reason && !k.forced) li.append(el("p", "ls-line", T("lrn.reason." + k.reason)));
    const facts = [T("lrn.fact.turns", num(m.turns), num(Math.max(0, m.saved_direct)))];
    if (m.tools && m.tools.length) facts.push(T("lrn.fact.tools", m.tools.join(" → ")));
    facts.push(T("lrn.fact.params", m.params || 0, m.open_params || 0));
    if (m.irreversible) facts.push(T("lrn.fact.irreversible"));
    const list = el("ul", "ls-sum");
    facts.forEach(f => list.append(el("li", "", f)));
    li.append(list, verdictPicker(k));
    const bar = el("div", "ls-bar2"), sure = armed === "f" + k.signature;
    bar.append(btn(sure ? T("lrn.forget.sure") : T("lrn.forget"), sure ? "ls-warn" : "ghost", () => {
      if (!sure) { arm("f" + k.signature); return; }
      armed = ""; act("forget", { signature: k.signature });
    }));
    li.append(bar);
    return li;
  }
  function kinds() {
    const box = el("div", "ls-block");
    box.append(el("h3", "", T("lrn.kinds.title", S.kinds.length)), el("p", "help", T("lrn.kinds.help")));
    if (!S.kinds.length) { box.append(el("p", "dim", T("lrn.kinds.none"))); return box; }
    const list = el("ul", "ls-list");
    S.kinds.forEach(k => list.append(card(k)));
    box.append(list);
    return box;
  }
  function shared() {
    if (!S.pieces.length) return null;
    const box = el("div", "ls-block"), list = el("ul", "ls-sum");
    box.append(el("h3", "", T("lrn.pieces.title")), el("p", "help", T("lrn.pieces.help")));
    S.pieces.forEach(p => list.append(el("li", "", T("lrn.pieces.line", p.tools.join(" → "), p.kinds, p.times))));
    box.append(list);
    return box;
  }
  function clearAll() {
    const box = el("div", "ls-block"), sure = armed === "clear";
    box.append(el("p", "help", T("lrn.clear.help")), btn(sure ? T("lrn.clear.sure") : T("lrn.clear"), sure ? "ls-warn" : "ghost", () => {
      if (!sure) { arm("clear"); return; }
      armed = ""; act("clear", { confirm: true });
    }));
    return box;
  }

  function paint() {
    if (!S) { host.replaceChildren(el("p", "dim", note || T("lrn.loading"))); return; }
    const focus = document.activeElement && document.activeElement.id, pieces = shared();
    host.replaceChildren(el("p", "ls-intro", T("lrn.intro")), ...(note ? [el("p", "ls-bad", note)] : []), mainSwitch(), options(), summary(), kinds(),
      ...(pieces ? [pieces] : []), clearAll());
    const again = focus && document.getElementById(focus);
    if (again && again !== document.activeElement) again.focus({ preventScroll: true });
  }

  document.addEventListener("tadamoo:sub", e => { if (e.detail === "memories") refresh(); });
  document.addEventListener("tadamoo:lang", () => { if (S) paint(); });
})();

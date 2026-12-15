"use strict";
/* Settings > Network > Agents (A2A). Four cards. "Agents that call TaDaMoo": whether TaDaMoo accepts tasks from other agents and from which networks (this PC, the home or
   office network, Tailscale, any address, a list of addresses or ranges). "Keys": one key for each program that calls, with its Agent Card address, and for each key what it may
   do: a set of the list below, or a set of its own. "Sets of authorizations": the capabilities a key may name, the level the agent works at for it and whether a question goes back to
   the caller. "Agents TaDaMoo calls": the networks TaDaMoo may reach agents at. Everything is kept at once on the server (GET and POST api/a2a) and applies on the next request.
   A key is shown once, when it is made. Everything the server says is put in the page as text. */
(() => {
  const root = document.getElementById("a2a-root");
  if (!root) return;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  async function call(method, path, payload) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(payload ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: payload ? JSON.stringify(payload) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const why = r => (r.status === 0 ? T("a2a.e.offline") : ((r.data.error || {}).message || `HTTP ${r.status}`));
  const lines = text => String(text || "").split(/[\n,;]+/).map(s => s.trim()).filter(Boolean);
  const OWN = "\u0000own";
  const S = { data: null, note: {}, bad: {}, made: null, busy: false, edit: null };

  function say(where, text, bad) { S.note[where] = text; S.bad[where] = !!bad; }
  const noteOf = where => { const p = el("p", "a2a-note", S.note[where] || ""); p.setAttribute("role", S.bad[where] ? "alert" : "status"); p.dataset.bad = S.bad[where] ? "1" : "0"; return p; };

  async function load() {
    const r = await call("GET", "api/a2a");
    if (r.ok) S.data = r.data; else say("server", why(r), true);
    paint();
  }
  async function post(path, payload, where, done) {
    S.busy = true; paint();
    const r = await call("POST", path, payload);
    S.busy = false;
    if (r.ok) { S.data = r.data; if (r.data.made) S.made = r.data.made; say(where, done, false); } else say(where, why(r), true);
    paint();
    return r.ok;
  }
  const field = (id, labelText, control, helpText) => {
    const f = el("div", "a2a-field"), lab = el("label", "", labelText);
    control.id = id; lab.htmlFor = id;
    f.append(lab, control);
    if (helpText) { const h = el("p", "a2a-help", helpText); h.id = id + "-h"; control.setAttribute("aria-describedby", h.id); f.append(h); }
    return f;
  };
  const select = (options, value) => { const s = el("select"); for (const [v, t] of options) { const o = el("option", "", t); o.value = v; s.append(o); } s.value = value; return s; };

  /* a set of authorizations as a form: the capabilities, the level, the question rule */
  function setForm(id, set) {
    const box = el("div", "a2a-setform"), fs = el("fieldset", "a2a-scopes"), lg = el("legend", "", T("a2a.set.skills"));
    fs.append(lg);
    const boxes = {};
    for (const s of S.data.skills) {
      const row = el("div", "a2a-check"), c = el("input"), l = el("label", "", T("a2a.skill." + s));
      c.type = "checkbox"; c.id = `${id}-sk-${s}`; c.checked = (set.skills || []).includes(s); c.disabled = S.busy; l.htmlFor = c.id;
      row.append(c, l); fs.append(row); boxes[s] = c;
    }
    const level = select(S.data.levels.map(v => [v, T("a2a.level." + v)]), set.level || "auto"), q = select(S.data.questions.map(v => [v, T("a2a.q." + v)]), set.questions || "return");
    level.disabled = q.disabled = S.busy;
    box.append(fs, field(id + "-level", T("a2a.set.level"), level, T("a2a.level.help")), field(id + "-q", T("a2a.set.questions"), q, T("a2a.q.help")));
    return { node: box, value: () => ({ skills: S.data.skills.filter(s => boxes[s].checked), level: level.value, questions: q.value }) };
  }

  /* who may call / where TaDaMoo may call: the five choices */
  function policyCard(side) {
    const pol = S.data[side], id = `a2a-${side}`, box = el("section", "a2a-card"), h = el("h3", "a2a-h", T(`a2a.${side}.title`));
    h.id = id + "-h"; box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "a2a-help", T(`a2a.${side}.intro`)));
    const checks = {};
    const check = (key, label, help, into) => {
      const row = el("div", "a2a-check"), c = el("input"), l = el("label", "", label);
      c.type = "checkbox"; c.id = `${id}-${key}`; c.checked = !!pol[key]; l.htmlFor = c.id; c.disabled = S.busy;
      row.append(c, l);
      if (help) { const p = el("p", "a2a-help a2a-sub", help); p.id = c.id + "-h"; c.setAttribute("aria-describedby", p.id); row.append(p); }
      checks[key] = c;
      (into || box).append(row);
    };
    check("enabled", T(`a2a.${side}.enabled`), T(`a2a.${side}.enabled.help`));
    let anonymous = null;
    if (side === "server") {
      check("require_key", T("a2a.require"), T("a2a.require.help"));
      const names = Object.keys(S.data.sets), cur = pol.anonymous && pol.anonymous.set ? pol.anonymous.set : "Full";
      anonymous = select(names.map(n => [n, n]), names.includes(cur) ? cur : (names[0] || ""));
      anonymous.disabled = S.busy || !names.length;
      box.append(field(`${id}-anonymous`, T("a2a.anonymous"), anonymous, T("a2a.anonymous.help")));
    }
    const fs = el("fieldset", "a2a-scopes"), lg = el("legend", "", T(`a2a.${side}.who`));
    fs.append(lg);
    box.append(fs);
    check("same_machine", T("a2a.same_machine"), T("a2a.same_machine.help"), fs);
    check("internal", T("a2a.internal"), T("a2a.internal.help"), fs);
    check("tailscale", T("a2a.tailscale"), T("a2a.tailscale.help"), fs);
    const ta = el("textarea");
    ta.rows = 3; ta.value = (pol.allowed || []).join("\n"); ta.spellcheck = false; ta.autocomplete = "off"; ta.disabled = S.busy; ta.placeholder = "192.168.1.20\n10.0.0.0/24";
    fs.append(field(id + "-allowed", T("a2a.allowed"), ta, T("a2a.allowed.help")));
    check("everyone", T("a2a.everyone"), T(`a2a.${side}.everyone.help`), fs);
    const save = el("button", "btn primary", T("a2a.save"));
    save.type = "button"; save.disabled = S.busy;
    save.onclick = () => post("api/a2a", { side, enabled: checks.enabled.checked, same_machine: checks.same_machine.checked, internal: checks.internal.checked,
      tailscale: checks.tailscale.checked, everyone: checks.everyone.checked, allowed: lines(ta.value),
      ...(side === "server" ? { require_key: checks.require_key.checked, ...(anonymous && anonymous.value ? { anonymous: { set: anonymous.value } } : {}) } : {}) }, side, T("a2a.saved"));
    box.append(save, noteOf(side));
    return box;
  }

  /* the card's address, the keys and what each may do */
  function copyRow(label, text) {
    const row = el("div", "a2a-copy"), l = el("span", "a2a-label", label), code = el("code", "a2a-code", text), b = el("button", "btn", T("a2a.copy"));
    b.type = "button";
    b.setAttribute("aria-label", T("a2a.copy.of", label));
    b.onclick = async () => { try { await navigator.clipboard.writeText(text); b.textContent = T("a2a.copied"); setTimeout(() => { b.textContent = T("a2a.copy"); }, 1500); } catch (e) { /* the text can be selected by hand */ } };
    row.append(l, code, b);
    return row;
  }
  const authLabel = a => (a ? (a.name || T("a2a.keys.own.short")) + " · " + T("a2a.level." + a.level) : T("a2a.keys.gone"));
  const choices = () => [...Object.keys(S.data.sets).map(n => [n, n]), [OWN, T("a2a.keys.own")]];

  function keyRow(c) {
    const li = el("li", "a2a-client"), top = el("div", "a2a-clientline");
    top.append(el("span", "a2a-name", c.name), el("span", "a2a-help", c.created ? T("a2a.keys.made", c.created.slice(0, 10)) : ""));
    const id = "a2a-k-" + c.name.replace(/[^A-Za-z0-9]/g, "_");
    const sel = select(choices(), c.inline ? OWN : (c.set || "Full"));
    sel.disabled = S.busy;
    const own = setForm(id + "-own", (c.inline || (c.auth && !c.auth.name ? c.auth : null)) || { skills: S.data.skills, level: "auto", questions: "return" });
    own.node.hidden = sel.value !== OWN;
    sel.onchange = () => { own.node.hidden = sel.value !== OWN; };
    const apply = el("button", "btn", T("a2a.keys.apply")), del = el("button", "btn", T("a2a.keys.revoke"));
    apply.type = del.type = "button"; apply.disabled = del.disabled = S.busy;
    apply.setAttribute("aria-label", T("a2a.keys.apply.of", c.name)); del.setAttribute("aria-label", T("a2a.keys.revoke.of", c.name));
    apply.onclick = () => post("api/a2a/keys/auth", sel.value === OWN ? { name: c.name, inline: own.value() } : { name: c.name, set: sel.value }, "keys", T("a2a.keys.applied", c.name));
    del.onclick = () => post("api/a2a/keys/delete", { name: c.name }, "keys", T("a2a.keys.revoked", c.name));
    const row = el("div", "a2a-actions");
    row.append(apply, del);
    li.append(top, field(id + "-set", T("a2a.keys.auth"), sel, authLabel(c.auth)), own.node, row);
    return li;
  }

  function keysCard() {
    const d = S.data, box = el("section", "a2a-card"), h = el("h3", "a2a-h", T("a2a.keys.title"));
    h.id = "a2a-keys-h"; box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "a2a-help", T("a2a.keys.intro")), copyRow(T("a2a.card"), d.card), copyRow(T("a2a.interface"), d.interface));
    const ul = el("ul", "a2a-clients");
    ul.setAttribute("aria-label", T("a2a.keys.title"));
    if (!d.clients.length) ul.append(el("li", "a2a-help", T("a2a.keys.none")));
    for (const c of d.clients) ul.append(keyRow(c));
    box.append(ul);
    const mk = el("div", "a2a-make"), mh = el("h4", "a2a-sub", T("a2a.keys.new"));
    const input = el("input"), sel = select(choices(), Object.keys(d.sets).includes("Full") ? "Full" : Object.keys(d.sets)[0] || OWN);
    input.type = "text"; input.maxLength = 40; input.autocomplete = "off"; input.placeholder = T("a2a.keys.name.ph"); input.disabled = sel.disabled = S.busy;
    const own = setForm("a2a-new-own", { skills: d.skills, level: "auto", questions: "return" });
    own.node.hidden = sel.value !== OWN;
    sel.onchange = () => { own.node.hidden = sel.value !== OWN; };
    const make = el("button", "btn primary", T("a2a.keys.make"));
    make.type = "button"; make.disabled = S.busy;
    make.onclick = () => {
      if (!input.value.trim()) { say("keys", T("a2a.keys.need"), true); paint(); return; }
      post("api/a2a/keys", sel.value === OWN ? { name: input.value.trim(), inline: own.value() } : { name: input.value.trim(), set: sel.value }, "keys", "");
    };
    input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); make.click(); } };
    mk.append(mh, field("a2a-key-name", T("a2a.keys.name"), input), field("a2a-key-set", T("a2a.keys.auth"), sel), own.node, make);
    box.append(mk);
    if (S.made) {
      const once = el("div", "a2a-once");
      once.setAttribute("role", "status");
      once.append(el("p", "a2a-strong", T("a2a.keys.once", S.made.name)), copyRow(T("a2a.keys.key"), S.made.key));
      const done = el("button", "btn", T("a2a.keys.hide"));
      done.type = "button"; done.onclick = () => { S.made = null; paint(); };
      once.append(done);
      box.append(once);
    }
    box.append(noteOf("keys"));
    if (d.you) box.append(el("p", "a2a-help", T("a2a.you", d.you.address, d.you.scopes.map(s => T("a2a." + s)).join(", ") || T("a2a.outside"))));
    return box;
  }

  /* the list of sets: made once, used by many keys */
  function setsCard() {
    const d = S.data, box = el("section", "a2a-card"), h = el("h3", "a2a-h", T("a2a.sets.title"));
    h.id = "a2a-sets-h"; box.setAttribute("aria-labelledby", h.id);
    box.append(h, el("p", "a2a-help", T("a2a.sets.intro")));
    const names = Object.keys(d.sets), users = n => d.clients.filter(c => c.set === n).map(c => c.name);
    const ul = el("ul", "a2a-clients");
    ul.setAttribute("aria-label", T("a2a.sets.title"));
    for (const n of names) {
      const s = d.sets[n], li = el("li", "a2a-client"), top = el("div", "a2a-clientline");
      top.append(el("span", "a2a-name", n), el("span", "a2a-help", T("a2a.sets.summary", s.skills.length, T("a2a.level." + s.level), users(n).join(", ") || T("a2a.sets.unused"))));
      const edit = el("button", "btn", T("a2a.sets.edit")), del = el("button", "btn", T("a2a.sets.delete"));
      edit.type = del.type = "button"; edit.disabled = del.disabled = S.busy || (S.edit === n);
      edit.setAttribute("aria-label", T("a2a.sets.edit.of", n)); del.setAttribute("aria-label", T("a2a.sets.delete.of", n));
      edit.onclick = () => { S.edit = n; paint(); };
      del.onclick = () => post("api/a2a/sets/delete", { name: n }, "sets", T("a2a.sets.deleted", n));
      const row = el("div", "a2a-actions");
      row.append(edit, del);
      li.append(top, row);
      ul.append(li);
    }
    if (!names.length) ul.append(el("li", "a2a-help", T("a2a.sets.none")));
    box.append(ul);
    const editing = S.edit && d.sets[S.edit] ? S.edit : "", cur = editing ? d.sets[editing] : { skills: d.skills, level: "auto", questions: "return" };
    const form = el("div", "a2a-make"), fh = el("h4", "a2a-sub", editing ? T("a2a.sets.editing", editing) : T("a2a.sets.new"));
    const name = el("input");
    name.type = "text"; name.maxLength = 40; name.autocomplete = "off"; name.value = editing; name.disabled = S.busy; name.placeholder = T("a2a.sets.name.ph");
    const sf = setForm("a2a-set-form", cur);
    const save = el("button", "btn primary", T("a2a.sets.save")), cancel = el("button", "btn", T("a2a.sets.cancel"));
    save.type = cancel.type = "button"; save.disabled = S.busy; cancel.hidden = !editing;
    save.onclick = async () => {
      if (!name.value.trim()) { say("sets", T("a2a.sets.need"), true); paint(); return; }
      const ok = await post("api/a2a/sets", { name: name.value.trim(), ...sf.value() }, "sets", T("a2a.sets.saved", name.value.trim()));
      if (ok) { S.edit = null; paint(); }
    };
    cancel.onclick = () => { S.edit = null; paint(); };
    const row = el("div", "a2a-actions");
    row.append(save, cancel);
    form.append(fh, field("a2a-set-name", T("a2a.sets.name"), name, editing ? T("a2a.sets.rename") : ""), sf.node, row);
    box.append(form, noteOf("sets"));
    return box;
  }

  function paint() {
    root.replaceChildren();
    if (!S.data) { const p = el("p", "a2a-help", S.note.server || T("a2a.loading")); p.dataset.bad = S.note.server ? "1" : "0"; root.append(p); return; }
    root.append(policyCard("server"), keysCard(), setsCard(), policyCard("client"));
  }
  paint();
  load();
  window.A2ASettings = { load, lines };
})();

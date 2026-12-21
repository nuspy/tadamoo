"use strict";
/* Learn a skill, the review: the steps of a recording in plain words, what changes from one time to the next, where each value comes from, and the questions still open.
   The server answers POST api/voice/learn/draft {id} with {draft, blockers, questions, published}; every change is one POST api/voice/learn/draft/edit {id, op} or
   draft/answer {id, question, choice|text}; draft/publish makes the skill. Everything the server or the recording says enters the page as text. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };
  const S = { id: "", view: null, note: { text: "", bad: false }, busy: false, sure: false };
  const SOURCES = ["ask", "photo", "file", "clipboard", "rule", "fixed"];
  const root = () => document.getElementById("learn-review");

  async function post(path, body) {
    try {
      const r = await fetch("api/voice/learn/" + path, { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(body) });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const fail = r => (r.data && r.data.error && r.data.error.message) || (r.status === 0 ? T("learn.offline") : `HTTP ${r.status}`);

  async function load(id, rebuild) {
    S.id = id;
    const r = await post("draft", { id, rebuild: !!rebuild });
    if (r.ok) { S.view = r.data; S.note = { text: "", bad: false }; } else { S.view = null; S.note = { text: fail(r), bad: true }; }
    paint();
  }
  async function change(path, body) {
    if (S.busy) return;
    S.busy = true;
    const r = await post(path, { id: S.id, ...body });
    S.busy = false;
    if (r.ok) { S.view = r.data; S.note = { text: "", bad: false }; } else S.note = { text: fail(r), bad: true };
    paint();
  }
  const op = o => change("draft/edit", { op: o });

  function field(label, input) {
    const l = el("label", "lr-field"); l.append(el("span", "", label), input); return l;
  }
  function text(value, onSave, opts) {
    const i = el(opts && opts.area ? "textarea" : "input"); if (!(opts && opts.area)) i.type = "text";
    i.value = value || ""; i.maxLength = (opts && opts.max) || 300;
    i.onchange = () => onSave(i.value);
    return i;
  }

  function stepRow(s, depth) {
    const li = el("li", "lr-step"); li.dataset.kind = s.kind; li.style.marginLeft = depth ? "16px" : "0";
    if (s.kind === "loop") {
      li.append(el("p", "lr-loop", s.text));
      const ul = el("ol", "lr-steps"); s.body.forEach(b => ul.append(stepRow(b, 1))); li.append(ul);
      return li;
    }
    const head = el("div", "lr-line");
    const tx = text(s.text, v => op({ op: "set_step", id: s.id, text: v }), { max: 300 }); tx.setAttribute("aria-label", T("lr.step"));
    head.append(tx);
    const row = el("div", "lr-actions");
    if (s.kind === "type") {
      row.append(s.var ? btn(T("lr.fixed"), "", () => op({ op: "make_fixed", id: s.id })) : btn(T("lr.changes"), "", () => op({ op: "make_variable", id: s.id })));
    }
    if (["click", "key", "type", "secret"].includes(s.kind)) {
      const c = el("label", "lr-check"); const cb = el("input"); cb.type = "checkbox"; cb.checked = !!s.confirm; cb.onchange = () => op({ op: "set_step", id: s.id, confirm: cb.checked });
      c.append(cb, el("span", "", T("lr.confirm"))); row.append(c);
    }
    row.append(btn(T("lr.delete"), "", () => op({ op: "delete_step", id: s.id })));
    li.append(head, row);
    if (s.frame) {
      const img = el("img", "lr-frame"); img.alt = T("lr.frame"); img.loading = "lazy";
      li.insertBefore(img, head);
      post("frame", { id: S.id, file: s.frame }).then(r => { if (r.ok && r.data.png) img.src = "data:image/png;base64," + r.data.png; else img.remove(); });
    }
    if (s.kind === "secret") {
      const vault = text((s.secret && s.secret.vault) || "", v => op({ op: "set_secret", id: s.id, vault: v }), { max: 120 });
      vault.placeholder = T("lr.vault.ph");
      const r2 = el("div", "lr-actions"); r2.append(field(T("lr.vault"), vault), btn(T("lr.vault.ask"), "", () => op({ op: "set_secret", id: s.id, vault: "ask" })));
      li.append(r2, el("p", "vt-help", T("lr.vault.help")));
    }
    if (s.warn === "unnamed") li.append(el("p", "vt-note", T("lr.unnamed")));
    if (s.said && s.said.length) li.append(el("p", "vt-help lr-said", "“" + s.said.join(" ") + "”"));
    return li;
  }

  function varRow(v) {
    const box = el("div", "lr-var");
    box.append(el("h5", "lr-vname", v.label + (v.loop ? " · " + T("lr.inloop") : "")), el("p", "vt-help", T("lr.examples", (v.examples || [v.example]).slice(0, 4).join(", "))));
    const sel = el("select"); sel.setAttribute("aria-label", T("lr.source"));
    ["unset"].concat(SOURCES).forEach(k => { const o = el("option", "", T("lr.src." + k)); o.value = k; if (k === v.source) o.selected = true; if (k === "unset") o.disabled = true; sel.append(o); });
    sel.onchange = () => op({ op: "set_var", name: v.name, source: sel.value });
    box.append(field(T("lr.source"), sel));
    if (v.source === "rule" || v.rule) box.append(field(T("lr.rule"), text(v.rule, x => op({ op: "set_var", name: v.name, rule: x }), { area: true, max: 300 })));
    return box;
  }

  function paint() {
    const box = root();
    if (!box) return;
    const v = S.view;
    if (!v) { box.replaceChildren(...(S.note.text ? [el("p", "vt-note", S.note.text)] : [])); return; }
    const d = v.draft, kids = [];
    const top = el("div", "lr-top");
    top.append(el("h4", "vt-h", T("lr.title")), btn(T("lr.close"), "", () => { S.view = null; paint(); }));
    kids.push(top);
    if (S.note.text) { const n = el("p", "vt-note", S.note.text); n.setAttribute("role", "alert"); kids.push(n); }
    kids.push(field(T("lr.name"), text(d.name, x => op({ op: "set_meta", name: x }), { max: 60 })), field(T("lr.desc"), text(d.description, x => op({ op: "set_meta", description: x }), { area: true, max: 600 })));
    if (v.questions.length) {
      const q = el("section", "lr-questions"); q.append(el("h5", "vt-h", T("lr.questions", v.questions.length)));
      v.questions.slice(0, 3).forEach(item => {
        const c = el("div", "lr-q"); c.append(el("p", "", item.text));
        const a = el("div", "lr-actions");
        item.answers.forEach((x, i) => a.append(btn(x.label, "", () => change("draft/answer", { question: item.id, choice: i }))));
        if (item.free) {
          const i = el("input"); i.type = "text"; i.maxLength = 300; i.setAttribute("aria-label", item.text);
          const send = () => { if (i.value.trim()) change("draft/answer", { question: item.id, text: i.value }); };
          i.onkeydown = e => { if (e.key === "Enter") send(); };
          a.append(i, btn(T("lr.answer"), "primary", send));
        }
        c.append(a); q.append(c);
      });
      kids.push(q);
    }
    kids.push(el("h5", "vt-h", T("lr.steps")));
    const ol = el("ol", "lr-steps"); d.steps.forEach(s => ol.append(stepRow(s, 0))); kids.push(ol);
    if (d.variables.length) { kids.push(el("h5", "vt-h", T("lr.values"))); d.variables.forEach(x => kids.push(varRow(x))); }
    (d.notes || []).forEach(n => { const k = n.split(":")[0]; if (k === "blind" || k === "secrets") kids.push(el("p", "vt-help", T("lr.note." + k, n.split(":")[1] || ""))); });
    const foot = el("div", "lr-actions");
    const pub = btn(v.published ? T("lr.publish.again") : T("lr.publish"), "primary", async () => {
      if (S.busy) return;
      S.busy = true;
      const r = await post("draft/publish", { id: S.id });
      S.busy = false;
      S.note = r.ok ? { text: T("lr.published", r.data.name), bad: false } : { text: fail(r), bad: true };
      if (r.ok) { await load(S.id); S.note = { text: T("lr.published", r.data.name), bad: false }; }
      paint();
    });
    pub.disabled = v.blockers.length > 0; pub.id = "lr-publish";
    const again = btn(T("lr.rebuild"), "", () => {
      if (!S.sure) { S.sure = true; again.textContent = T("lr.rebuild.ask"); return; }
      S.sure = false; load(S.id, true);
    });
    foot.append(pub, again);
    kids.push(foot);
    if (v.blockers.length) kids.push(el("p", "vt-help", T("lr.blocked", v.blockers.length)));
    if (v.published) kids.push(el("p", "vt-help", T("lr.published.as", v.published.slug)));
    box.replaceChildren(...kids);
  }

  window.LearnReview = { open: id => { load(id); const b = root(); if (b) b.scrollIntoView({ block: "start" }); } };
})();

"use strict";
/* Settings > Memories > Lessons: what went wrong or worked in earlier tasks, found by the harness and kept in readable files (the project's own
   and the global ones). Each lesson can be corrected, pinned, deleted or promoted into the project's AGENTS.md (a preview first, then a
   confirmation). Everything shown enters the page as text. */
(function () {
  const host = document.getElementById("ls-root");
  if (!host) return;

  const ARM_MS = 4000;
  const RESULTS = ["done", "stalled", "abandoned", "stopped", "failed"];
  let S = null, folder = "", note = "", info = "", editing = "", armed = "", promo = null, armTimer = 0, stepsOn = true, limitsOn = false, limits = [];
  let copyReady = false;                                    // the self-development copy is set up: an accepted change can be put in its chain
  let sync = {}, picks = {}, syncNote = "";                 // where bringing master into the copy stands, the person's choices for the places a model was not sure of
  const SYNC_BUSY = ["syncing", "joining", "finishing"];
  const setSync = s => { if ((s.at || 0) !== (sync.at || 0)) picks = {}; sync = s; };      // the choices belong to the places that were read: a new reading starts with none
  let shown = "", proposals = {}, limitsEl = null, studyTimer = 0;      // the limit whose proposal is open, the proposals read so far, the block of the limits, the watch on a running study
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick) => { const b = el("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };
  const errText = r => (r.data && r.data.error && r.data.error.message) || `HTTP ${r.status}`;

  async function api(method, path, body) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let data = {};
      try { data = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  async function refresh() {
    const r = await api("GET", "api/lessons?" + new URLSearchParams(folder ? { folder } : {}));
    if (!r.ok) { note = errText(r); paint(); return; }
    S = r.data; folder = S.folder;
    const n = await api("GET", "api/next-steps");
    if (n.ok) stepsOn = !!n.data.on;
    const m = await api("GET", "api/self-limits");
    if (m.ok) { limitsOn = !!m.data.on; limits = m.data.limits || []; copyReady = !!m.data.copy; setSync(m.data.sync || {}); }
    paint();
  }
  async function setLimits(on) {
    const r = await api("POST", "api/self-limits", { on });
    note = r.ok ? "" : errText(r);
    if (r.ok) limitsOn = !!r.data.on;
    paint();
  }
  async function decideLimit(key, state) {
    const r = await api("POST", "api/self-limits/decide", { key, state });
    note = r.ok ? "" : errText(r);
    if (r.ok) limits = r.data.limits || [];
    paint();
  }
  /* the study of a limit (an author model writes the proposed change, a judge model checks it) and the person's answer to its proposal */
  async function studyLimit(key, stop, notes) {
    const r = await api("POST", "api/self-limits/study", stop ? { key, stop: true } : notes ? { key, notes } : { key });
    if (r.ok && notes) { shown = ""; delete proposals[key]; }      // the proposal that was read is being reworked: the new one is read when it is ready
    note = r.ok ? "" : errText(r);
    if (r.ok) limits = r.data.limits || [];
    paintLimits();
  }
  async function answerProposal(key, decision) {
    const r = await api("POST", "api/self-limits/proposal", { key, decision });
    note = r.ok ? "" : errText(r);
    if (r.ok) { limits = r.data.limits || []; if (decision === "refuse") shown = ""; }
    paint();
  }
  async function openProposal(key) {
    if (shown === key) { shown = ""; paintLimits(); return; }
    shown = key;
    if (!proposals[key]) {
      const r = await api("GET", "api/self-limits/proposal?" + new URLSearchParams({ key }));
      if (r.ok) proposals[key] = r.data; else note = errText(r);
    }
    paintLimits();
  }
  /* while a study runs the list is read again every few seconds; only the block of the limits is drawn again, so what the person is writing below stays */
  async function watchStudies() {
    clearTimeout(studyTimer);
    if (!(limits.some(l => (l.study && l.study.state === "running") || (l.install && (l.install.state === "installing" || ["waiting", "started"].includes((l.install.release || {}).state)))) || SYNC_BUSY.includes(sync.state)) || !host.isConnected) return;
    studyTimer = setTimeout(async () => {
      const m = await api("GET", "api/self-limits");
      if (m.ok) { setSync(m.data.sync || {}); limits = m.data.limits || []; limits.forEach(l => { if (l.proposal && proposals[l.key] && proposals[l.key].at !== l.proposal.at) delete proposals[l.key]; }); }
      paintLimits();
    }, 4000);
  }
  function paintLimits() {
    const old = limitsEl;                                   // limitsBlock() makes the new block the current one
    if (!old || !old.isConnected) { paint(); return; }
    old.replaceWith(limitsBlock());
  }
  async function setSteps(on) {
    const r = await api("POST", "api/next-steps", { on });
    note = r.ok ? "" : errText(r);
    if (r.ok) stepsOn = !!r.data.on;
    paint();
  }
  async function act(action, body) {
    const r = await api("POST", "api/lessons/" + action, { folder, ...body });
    note = r.ok ? "" : errText(r);
    if (r.ok) info = "";
    await refresh();
    return r;
  }
  function arm(key) {
    armed = key; clearTimeout(armTimer);
    armTimer = setTimeout(() => { armed = ""; paint(); }, ARM_MS);
    paint();
  }

  /* ---- the folder and the summary ---- */
  function folderBar() {
    const bar = el("div", "ls-bar"), sel = el("select"), lab = el("label", "", T("ls.folder"));
    sel.id = "ls-folder"; lab.htmlFor = "ls-folder";
    S.folders.forEach(f => { const o = el("option", "", f.name); o.value = f.path; o.selected = f.path === S.folder; o.title = f.path; sel.append(o); });
    sel.onchange = () => { folder = sel.value; editing = ""; promo = null; refresh(); };
    bar.append(lab, sel, btn(T("ls.refresh"), "ghost", () => refresh()));
    return bar;
  }
  function summary() {
    const box = el("div", "ls-block"), o = S.outcomes;
    box.append(el("h3", "", T("ls.out.title")));
    if (!o.count) { box.append(el("p", "dim", T("ls.out.none"))); return box; }
    const counts = RESULTS.filter(k => o.by_result[k]).map(k => `${T("ls.result." + k)} ${o.by_result[k]}`).join(" · ");
    const lines = [T("ls.out.line", o.count, counts), T("ls.out.steps", o.avg_steps)];
    if (o.top_error_tools.length) lines.push(T("ls.out.errors", o.top_error_tools.map(([t, n]) => `${t} (${n})`).join(", ")));
    if (o.corrected) lines.push(T("ls.out.corrected", o.corrected));
    const u = S.uses || {};
    if (u.with && u.with[1]) lines.push(T("ls.uses.with", u.with[0], u.with[1]));
    if (u.without && u.without[1]) lines.push(T("ls.uses.without", u.without[0], u.without[1]));
    const list = el("ul", "ls-sum");
    lines.forEach(l => list.append(el("li", "", l)));
    box.append(list);
    return box;
  }

  /* ---- the card after a task, and the work that repeats ---- */
  function stepsSwitch() {
    const box = el("div", "ls-block"), row = el("label", "ls-check"), cb = el("input");
    cb.type = "checkbox"; cb.checked = stepsOn; cb.onchange = () => setSteps(cb.checked);
    const text = el("span", "");
    text.append(el("b", "", T("ls.steps.title")), el("span", "help", T("ls.steps.help")));
    row.append(cb, text);
    box.append(row);
    return box;
  }
  /* ---- the limits of TaDaMoo itself that the model reports: the switch, and the list of what the person chose in the Chat, with what they can take off it ---- */
  /* a diff as text, one line each: what is added and what is removed also carry their sign, so the colour is not the only mark */
  function diffView(diff) {
    const pre = el("pre", "ls-diff");
    String(diff || "").split("\n").forEach(line => pre.append(el("span", line.startsWith("+") && !line.startsWith("+++") ? "ls-d-add" : line.startsWith("-") && !line.startsWith("---") ? "ls-d-del" : line.startsWith("@@") ? "ls-d-hunk" : "", line + "\n")));
    return pre;
  }
  const bullets = (title, items) => { const box = el("div", "ls-prop-part"); box.append(el("b", "", title)); const ul = el("ul", "ls-sum"); items.forEach(x => ul.append(el("li", "", x))); box.append(ul); return box; };
  /* the whole proposal, in the page: the analysis and the plan, what a program checked, the judge's reading, every changed file with its explanation and its diff */
  function proposalView(l, p) {
    const box = el("div", "ls-prop"), pr = p.proposal || {}, c = p.checks || {}, j = p.judge || {}, t = c.tests || {};
    box.append(el("h4", "", pr.title || ""));
    if (p.models) box.append(el("p", "help", T("ls.prop.models", p.models.author || "—", p.models.judge || "—")));
    box.append(labelled(T("ls.prop.analysis"), pr.analysis || ""), labelled(T("ls.prop.plan"), pr.plan || ""));
    const cap = pr.capability;                              // what the harness will list among its own capabilities once the change is installed
    if (cap) box.append(labelled(T("ls.prop.capability"), T("ls.prop.capability.text", cap.id, cap.what, cap.when, (cap.tools || []).join(", "))));
    box.append(labelled(T("ls.prop.checked"), [T("ls.prop.applies"), T(c.compiles ? "ls.prop.compiles" : "ls.prop.compiles.no"), T("ls.prop.size", c.files || 0, c.added || 0, c.removed || 0),
      T("ls.prop.class." + (c.risk_class === 2 ? 2 : 1)), t.ran ? T(t.passed ? "ls.prop.tests.ok" : "ls.prop.tests.bad", t.summary || "") : T("ls.prop.tests.none")].join(" ")));
    box.append(labelled(T("ls.prop.judge"), T("ls.prop.verdict." + (["approve", "revise", "reject"].includes(j.verdict) ? j.verdict : "unread")) + (j.summary ? " " + j.summary : "")));
    if ((p.rounds || []).some(r => r.kept === false)) box.append(el("p", "help", T("ls.prop.kept.first")));      // the author's correction broke its own tests: this is the version before it
    if ((j.problems || []).length) box.append(bullets(T("ls.prop.problems"), j.problems));
    if ((j.risks || []).length) box.append(bullets(T("ls.prop.judge.risks"), j.risks));
    if ((pr.risks || []).length) box.append(bullets(T("ls.prop.risks"), pr.risks));
    if ((pr.tests || []).length) box.append(bullets(T("ls.prop.tests"), pr.tests));
    if (t.ran && !t.passed && t.output) { const out = el("details", "ls-prop-part"); out.append(el("summary", "", T("ls.prop.tests.output")), el("pre", "ls-diff", t.output)); box.append(out); }
    if (!(pr.changes || []).length) box.append(el("p", "dim", T("ls.prop.nochange")));
    (pr.changes || []).forEach(ch => {
      const part = el("div", "ls-prop-part");
      part.append(el("b", "", T(ch.kind === "new" ? "ls.prop.file.new" : "ls.prop.file.edit", ch.path, ch.added || 0, ch.removed || 0)), el("p", "ls-situation", ch.explanation || ""), diffView(ch.diff));
      box.append(part);
    });
    const bar = el("div", "ls-bar2");
    if (p.reworked) box.insertBefore(labelled(T("ls.prop.reworked"), p.reworked), box.children[1] || null);      // the person's own words this proposal answers
    if (l.state === "proposed") bar.append(btn(T("ls.prop.accept"), "primary", () => answerProposal(l.key, "accept")), btn(T("ls.prop.refuse"), "", () => answerProposal(l.key, "refuse")));
    const inst = l.install;                                 // where the accepted change stands in the self-development copy
    if (inst && inst.state === "installing") { const w = el("p", "ls-study", T("ls.inst.installing")); w.setAttribute("role", "status"); box.append(w); }
    else if (inst && inst.state === "installed") {
      box.append(labelled(T("ls.inst.title"), T("ls.inst.installed", inst.branch || "", inst.commit || "", inst.tests || "")));
      if (inst.revert_failed) box.append(el("p", "ls-study bad", T("ls.inst.revert.failed", inst.revert_failed)));
      bar.append(btn(T("ls.inst.revert"), "", () => answerProposal(l.key, "revert")));
    } else if (inst && inst.state === "failed") {
      box.append(el("p", "ls-study bad", T("ls.inst.failed", inst.reason || "")));
      bar.append(btn(T("ls.inst.again"), "primary", () => answerProposal(l.key, "accept")));
    } else if (inst && inst.state === "reverted") box.append(labelled(T("ls.inst.title"), T("ls.inst.reverted", inst.branch || "", inst.commit || "")));
    else if (!inst && l.state === "accepted" && copyReady) bar.append(btn(T("ls.inst.put"), "primary", () => answerProposal(l.key, "accept")));      // accepted before the copy existed
    const rel = inst && inst.release && inst.state !== "failed" ? inst.release.state : "";      // whether the program runs with it
    if (["waiting", "started", "done", "failed"].includes(rel)) {
      const said = el("p", "ls-study" + (rel === "failed" ? " bad" : ""), T("ls.rel." + rel, inst.release.reason || ""));
      said.setAttribute("role", "status"); box.append(said);
    }
    box.append(el("p", "help", T(inst || copyReady ? "ls.inst.where" : l.state === "accepted" ? "ls.prop.accepted" : "ls.prop.nothing")), bar);
    if (l.state === "proposed") {                           // the third answer: rework it, and how
      const how = el("textarea", "ls-rework"), lab = el("label", "ls-line", T("ls.prop.rework.how")), go = btn(T("ls.prop.rework"), "", () => { if (how.value.trim()) studyLimit(l.key, false, how.value.trim()); else how.focus(); });
      how.id = "ls-rework-" + l.key.replace(/[^a-z0-9]+/gi, "-"); how.rows = 3; how.maxLength = 2000; lab.htmlFor = how.id;
      const again = el("div", "ls-prop-part");
      again.append(lab, how, go);
      box.append(again);
    }
    return box;
  }
  /* ---- the self-development copy follows the person's master: a model joins what git cannot, and asks where it is not sure ---- */
  async function syncCopy(body) {
    const r = await api("POST", "api/self-limits/copy", body);
    syncNote = r.ok ? "" : errText(r);
    if (r.ok) setSync(r.data.sync || {});
    paintLimits();
  }
  function codeBox(title, text) {
    const part = el("div", "ls-prop-part");
    part.append(el("b", "", title), el("pre", "ls-diff", text == null ? T("ls.sync.nofile") : text));
    return part;
  }
  function placeCard(f, p) {
    const card = el("div", "ls-place"), choose = el("div", "ls-bar2"), mine = (picks[f.path] || {})[p.n] || "";
    card.append(el("p", "ls-situation", f.whole ? T(p.gone === "chain" ? "ls.sync.gone.chain" : p.gone === "master" ? "ls.sync.gone.master" : "ls.sync.whole") : p.question || T("ls.sync.noquestion")));
    if (p.why) card.append(el("p", "help", p.why));
    card.append(codeBox(T("ls.sync.chain"), p.chain), codeBox(T("ls.sync.master"), p.master));
    if (p.text != null) card.append(codeBox(T("ls.sync.joined"), p.text));
    [...(p.text != null ? ["joined"] : []), "chain", "master"].forEach(side => {
      const b = btn((mine === side ? "✓ " : "") + T("ls.sync.keep." + side), mine === side ? "primary" : "", () => { (picks[f.path] = picks[f.path] || {})[p.n] = side; paintLimits(); });
      b.setAttribute("aria-pressed", mine === side ? "true" : "false");
      choose.append(b);
    });
    card.append(choose);
    return card;
  }
  function copyBlock() {
    const box = el("div", "ls-copy"), bar = el("div", "ls-bar2"), st = sync.state || "", busy = SYNC_BUSY.includes(st);
    box.append(el("b", "", T("ls.sync.title")), el("p", "help", T("ls.sync.help")));
    if (busy) { const line = el("p", "ls-study", T("ls.sync." + st)); line.setAttribute("role", "status"); box.append(line); }
    else if (st === "current" || st === "merged") box.append(el("p", "ls-study", T("ls.sync." + st, sync.master || "") + (sync.resolved && sync.resolved.length ? " " + T("ls.sync.resolved", sync.resolved.join(", "), sync.tests || "") : "")));
    else if (st === "failed") box.append(el("p", "ls-study bad", T("ls.sync.failed", sync.reason || "")), ...(sync.tests_failed ? [el("p", "help", T("ls.sync.tests.hint"))] : []));
    if (syncNote) box.append(el("p", "ls-study bad", syncNote));
    if (st === "asking") {
      let open = 0, answered = 0;
      box.append(el("p", "ls-study", T("ls.sync.asking", sync.master || "")));
      (sync.files || []).forEach(f => {
        const part = el("div", "ls-prop-part"), sure = f.places.filter(p => p.sure).length;
        part.append(el("b", "", f.path));
        if (sure) part.append(el("p", "help", T("ls.sync.sure", sure)));
        f.places.filter(p => !p.sure).forEach(p => { open++; if ((picks[f.path] || {})[p.n]) answered++; part.append(placeCard(f, p)); });
        box.append(part);
      });
      const go = btn(T("ls.sync.finish"), "primary", () => syncCopy({ action: "answer", choices: picks }));
      go.disabled = answered < open;
      bar.append(go);
    }
    if (!busy) bar.append(btn(T(st === "asking" ? "ls.sync.again" : "ls.sync.start"), st === "asking" ? "" : "primary", () => syncCopy({ action: "sync", language: LANG })));
    box.append(bar);
    return box;
  }
  function limitsBlock() {
    const box = el("div", "ls-block" + ((shown && proposals[shown]) || sync.state === "asking" ? " ls-wide" : "")), row = el("label", "ls-check"), cb = el("input");      // an open proposal takes the whole width: code is read in long lines
    limitsEl = box;
    cb.type = "checkbox"; cb.id = "ls-limits-on"; cb.checked = limitsOn; cb.onchange = () => setLimits(cb.checked);
    const text = el("span", "");
    text.append(el("b", "", T("ls.limits.title")), el("span", "help", T("ls.limits.help")));
    row.append(cb, text);
    box.append(row);
    const listed = limits.filter(l => l.state !== "dismissed");
    if (!listed.length) { box.append(el("p", "dim", T("ls.limits.none"))); if (copyReady) { box.append(copyBlock()); watchStudies(); } return box; }
    const list = el("ul", "ls-list ls-limits");
    listed.forEach(l => {
      const li = el("li", "ls-card"), head = el("div", "ls-head"), bar = el("div", "ls-bar2");
      head.append(el("span", "ls-tag", T("ls.limits.kind." + l.kind)), ...(l.tool ? [el("span", "ls-meta", l.tool)] : []), el("span", "ls-meta", T(l.kind === "idea" && l.state === "other" ? "ls.limits.state.idea.no" : "ls.limits.state." + l.state)), el("span", "ls-meta", T("ls.limits.times", l.times)));
      li.append(head, el("p", "ls-situation", l.what));
      if (l.alternative) li.append(labelled(T("ls.limits.alternative"), l.alternative));
      if (l.why) li.append(labelled(T("ls.limits.why"), l.why));                                     // proposed by the model itself: why
      (l.waiting || []).forEach(w => li.append(labelled(T("ls.limits.waiting"), w.request)));       // the requests left for the new tool
      const st = l.study || {}, developing = ["study", "proposed", "accepted"].includes(l.state);
      if (st.state === "running") {
        const line = el("p", "ls-study", T("ls.study.running", st.step || 0, st.note ? T("ls.study.tool." + (["list_dir", "read_file", "search", "propose", "tests", "judge"].includes(st.note) ? st.note : "other")) : ""));
        line.setAttribute("role", "status");
        li.append(line);
        bar.append(btn(T("ls.study.stop"), "", () => studyLimit(l.key, true)));
      } else if (developing && (st.state === "failed" || st.state === "stopped")) {
        li.append(el("p", "ls-study bad", T(st.state === "stopped" ? "ls.study.stopped" : "ls.study.failed", st.error || "")));
        bar.append(btn(T("ls.study.again"), "primary", () => studyLimit(l.key)));
      } else if (l.state === "study" || l.state === "open" || (l.kind === "idea" && l.state === "other")) bar.append(btn(T("ls.study.start"), "primary", () => studyLimit(l.key)));      // open: nobody could be asked in the conversation, the yes is given here; a proposal answered "not now" can still be studied
      if (l.proposal) {
        const p = l.proposal;
        li.append(labelled(T("ls.prop.short"), [p.title, T("ls.prop.size", p.files.length, p.added, p.removed), T("ls.prop.class." + (p.risk_class === 2 ? 2 : 1)),
          T("ls.prop.verdict." + (["approve", "revise", "reject"].includes(p.verdict) ? p.verdict : "unread")), p.tests ? T(p.tests_passed ? "ls.prop.tests.ok" : "ls.prop.tests.bad", p.tests) : ""].filter(Boolean).join(" ")));
        const open = btn(T(shown === l.key ? "ls.prop.hide" : "ls.prop.show"), shown === l.key ? "" : "primary", () => openProposal(l.key));
        open.setAttribute("aria-expanded", shown === l.key ? "true" : "false");
        bar.append(open);
        if (l.state !== "study" && st.state !== "running") bar.append(btn(T("ls.study.again"), "", () => studyLimit(l.key)));
      }
      bar.append(btn(T("ls.limits.remove"), "ghost", () => decideLimit(l.key, "dismissed")));
      li.append(bar);
      if (shown === l.key && proposals[l.key]) li.append(proposalView(l, proposals[l.key]));
      list.append(li);
    });
    box.append(list);
    if (copyReady) box.append(copyBlock());
    watchStudies();
    return box;
  }
  function repeatsBlock() {
    if (!S.repeats.length) return null;
    const box = el("div", "ls-block"), list = el("ul", "ls-sum");
    box.append(el("h3", "", T("ls.repeat.title")), el("p", "help", T("ls.repeat.help")));
    S.repeats.forEach(g => list.append(el("li", "", T("ls.repeat.line", g.request, g.count, g.steps_avg))));
    box.append(list);
    return box;
  }

  /* ---- one lesson ---- */
  function field(label, id, value, rows) {
    const wrap = el("div", "ls-field"), lab = el("label", "", label), area = el("textarea");
    area.id = id; lab.htmlFor = id; area.value = value; area.rows = rows; area.maxLength = 500;
    wrap.append(lab, area);
    return [wrap, area];
  }
  function editForm(l) {
    const form = el("form", "ls-edit");
    const [w1, a1] = field(T("ls.situation"), "ls-es-" + l.id, l.situation, 2);
    const [w2, a2] = field(T("ls.went"), "ls-ew-" + l.id, l.went_wrong, 3);
    const [w3, a3] = field(T("ls.fix"), "ls-ef-" + l.id, l.fix, 3);
    form.onsubmit = async e => {
      e.preventDefault();
      const r = await act("edit", { id: l.id, situation: a1.value, went_wrong: a2.value, fix: a3.value });
      if (r.ok) editing = "";
      paint();
    };
    const bar = el("div", "ls-bar2");
    bar.append(btn(T("ls.save"), "primary", () => form.requestSubmit()), btn(T("ls.cancel"), "ghost", () => { editing = ""; paint(); }));
    form.append(w1, w2, w3, bar);
    return form;
  }
  function promotion(l) {
    const box = el("div", "ls-promo");
    box.append(el("p", "help", T("ls.promote.help", promo.file)), el("pre", "ls-promo-text", promo.text));
    const bar = el("div", "ls-bar2");
    bar.append(btn(T("ls.promote.go"), "primary", async () => {
      const r = await api("POST", "api/lessons/append_agents", { folder, id: l.id, confirm: true });
      note = r.ok ? "" : errText(r);
      if (r.ok) info = T(r.data.already ? "ls.promote.already" : r.data.created ? "ls.promote.created" : "ls.promote.done", r.data.file);
      promo = null;
      await refresh();
    }), btn(T("ls.cancel"), "ghost", () => { promo = null; paint(); }));
    box.append(bar);
    return box;
  }
  /* what came after the lesson was shown: the next call of its tool went well, or failed again */
  function usesText(u) {
    const tried = u.worked + u.failed;
    return T("ls.uses.shown", u.shown) + ", " + (tried ? T("ls.uses.worked", u.worked, tried) : T("ls.uses.unknown"));
  }
  function card(l) {
    const li = el("li", "ls-card" + (l.pinned ? " pinned" : ""));
    if (editing === l.id) { li.append(editForm(l)); return li; }
    const head = el("div", "ls-head");
    if (l.pinned) head.append(el("span", "ls-tag", T("ls.pinned")));
    head.append(el("span", "ls-meta", T("ls.confirmed", l.confirmed)), el("span", "ls-meta", l.date || ""));
    if (l.uses) head.append(el("span", "ls-meta", usesText(l.uses)));
    li.append(head, el("p", "ls-situation", l.situation));
    if (l.went_wrong) li.append(labelled(T("ls.went"), l.went_wrong));
    if (l.fix) li.append(labelled(T("ls.fix"), l.fix));
    const bar = el("div", "ls-bar2");
    bar.append(btn(T("ls.edit"), "ghost", () => { editing = l.id; promo = null; paint(); }));
    const pin = btn(l.pinned ? T("ls.unpin") : T("ls.pin"), "ghost", () => act("pin", { id: l.id, pinned: !l.pinned }));
    pin.setAttribute("aria-pressed", String(l.pinned));
    bar.append(pin);
    if (l.scope === "project") {
      bar.append(btn(T("ls.promote"), "ghost", async () => {
        const r = await api("POST", "api/lessons/promote", { folder, id: l.id });
        note = r.ok ? "" : errText(r);
        promo = r.ok ? { id: l.id, text: r.data.text, file: r.data.file } : null;
        paint();
      }));
    }
    const sure = armed === "d" + l.id;
    bar.append(btn(sure ? T("ls.delete.sure") : T("ls.delete"), sure ? "ls-warn" : "ghost", async () => {
      if (!sure) { arm("d" + l.id); return; }
      armed = ""; await act("delete", { id: l.id });
    }));
    li.append(bar);
    if (promo && promo.id === l.id) li.append(promotion(l));
    return li;
  }
  function labelled(label, text) {
    const p = el("p", "ls-line");
    p.append(el("b", "", label + ": "), document.createTextNode(text));
    return p;
  }

  /* ---- the two lists and the form to write one by hand ---- */
  function group(title, items, emptyKey) {
    const box = el("div", "ls-block");
    box.append(el("h3", "", title));
    if (!items.length) { box.append(el("p", "dim", T(emptyKey))); return box; }
    const list = el("ul", "ls-list");
    items.forEach(l => list.append(card(l)));
    box.append(list);
    return box;
  }
  function addForm() {
    const form = el("form", "ls-add"), scope = el("select"), sl = el("label", "", T("ls.add.scope"));
    scope.id = "ls-as"; sl.htmlFor = "ls-as";
    [["project", T("ls.add.project")], ["global", T("ls.add.global")]].forEach(([v, t]) => { const o = el("option", "", t); o.value = v; scope.append(o); });
    const [w1, a1] = field(T("ls.situation"), "ls-as-s", "", 2);
    const [w2, a2] = field(T("ls.went"), "ls-as-w", "", 2);
    const [w3, a3] = field(T("ls.fix"), "ls-as-f", "", 2);
    form.onsubmit = async e => {
      e.preventDefault();
      if (!a1.value.trim() || !(a2.value.trim() || a3.value.trim())) { note = T("ls.add.need"); paint(); return; }
      await act("add", { scope: scope.value, situation: a1.value, went_wrong: a2.value, fix: a3.value });
    };
    const row = el("div", "ls-field");
    row.append(sl, scope);
    form.append(row, w1, w2, w3, btn(T("ls.add.go"), "primary", () => form.requestSubmit()));
    const box = el("div", "ls-block");
    box.append(el("h3", "", T("ls.add.title")), form);
    return box;
  }

  function paint() {
    if (!S) { host.replaceChildren(el("p", "dim", note || T("ls.loading"))); return; }
    const focus = document.activeElement && document.activeElement.id, repeated = repeatsBlock();
    host.replaceChildren(el("p", "ls-intro", T("ls.intro")), ...(note ? [el("p", "ls-bad", note)] : []), ...(info ? [el("p", "ls-ok", info)] : []),
      stepsSwitch(), limitsBlock(), folderBar(), summary(), ...(repeated ? [repeated] : []), group(T("ls.project.title", S.project.length), S.project, "ls.empty"), group(T("ls.global.title", S.global.length), S.global, "ls.empty.global"), addForm());
    const again = focus && document.getElementById(focus);
    if (again && again !== document.activeElement) again.focus({ preventScroll: true });
  }

  document.addEventListener("tadamoo:sub", e => { if (e.detail === "memories") refresh(); });
  document.addEventListener("tadamoo:lang", () => { if (S) paint(); });
})();

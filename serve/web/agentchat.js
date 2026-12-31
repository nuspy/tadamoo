"use strict";
/* Chat on conversations: each conversation is a long-lived agent process on this server (api/agent/sessions). The page
   follows what happens by polling the conversation's events and shows, in order, what the agent wrote, thought and did
   (tools with their result, plans touched), the questions it puts with their buttons, and what it needs from the person.
   Everything the agent or a tool wrote enters the page through text nodes; the Markdown of its answers goes through the
   same safe renderer as the model-only chat. */
(() => {
  const MODE_KEY = "tadamoo.chatmode", LAST_KEYS = { chat: "tadamoo.chat.session", agent: "tadamoo.agent.session", voice: "tadamoo.voice.session" }, PROJECT_KEY = "tadamoo.agent.project";
  const FOLDER_KEY = "tadamoo.chat.folder";
  const MODES = ["agent", "ask", "direct"];
  const FAST_MS = 350, SLOW_MS = 3000, SHOWN_OUTPUT = 1500, EXPLAIN_MAX = 300;
  /* what an action is called when the model gave no sentence for it: a phrase by tool name (ch.act.*), else a generic one */
  const ACTIONS = new Set(["shell_command", "write_file", "edit_file", "read_file", "list_directory", "search_code", "tree", "search_web", "browse_url", "run_code", "spawn_subagent",
    "browser_open", "read_attachment", "write_output_file", "find_online_capability", "ask_council"]);
  const explainOf = v => (typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, EXPLAIN_MAX) : "");   // the model's words: text only, cut short
  function actionText(b) {
    const said = explainOf(b.description), name = String(b.name || "");
    if (said) return said;
    if (name === "ask_council" && b.status !== "running" && b.output) return String(b.output).split("\n")[0].slice(0, 160);      // the first line of what the council wrote: who spoke, how long, how it ended
    const key = ACTIONS.has(name) ? name : name.startsWith("plan_") ? "plan" : name.startsWith("browser_") ? "browser" : name.startsWith("computer_") ? "computer" : "";
    return key ? T("ch.act." + key) : T("ch.act.generic", name);
  }
  /* the harness notes the person chose to see in the chat (Settings > Checks before an answer ends); all off until turned on */
  let chatNotes = {};
  const readNotes = d => { chatNotes = (d && d.chat_notes) || {}; };
  fetch("api/gate", { cache: "no-store", headers: authHeaders() }).then(r => (r.ok ? r.json() : null)).then(readNotes).catch(() => { /* no notes shown */ });
  document.addEventListener("tadamoo:gate", e => readNotes(e.detail));
  const noteOn = k => chatNotes[k] === true;
  const load = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } };
  const keep = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* this page only */ } };
  const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const btn = (text, cls, onclick) => { const b = mk("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = onclick; return b; };

  /* a small icon button that copies a text; the icon turns into a tick for a moment */
  const SVGNS = "http://www.w3.org/2000/svg";
  function icon(paths) {
    const s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false"); s.classList.add("aicon-svg");
    paths.forEach(d => { const p = document.createElementNS(SVGNS, "path"); p.setAttribute("d", d); s.append(p); });
    return s;
  }
  const COPY_ICON = ["M9 9h10v11H9z", "M5 15V4h10"], TICK_ICON = ["M5 12l5 5 9-10"], BRANCH_ICON = ["M6 4v10", "M6 14a4 4 0 0 0 4 4h4", "M18 4v6", "M6 4h0", "M18 10h0"];
  const CLOSE_ICON = ["M6 6l12 12", "M18 6l-12 12"];
  const NEW_IN_FOLDER_ICON = ["M6 3h8l4 4v14H6z", "M14 3v4h4", "M9.5 13.5h5", "M12 11v5"];   // a page with a "+": a new conversation inside this folder
  const clipboardCopy = text => window.TadamooCopy(text);               // defined in chat.js
  function copyButton(textOf) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "aicon"; b.title = T("ch.copy"); b.setAttribute("aria-label", T("ch.copy"));
    b.append(icon(COPY_ICON));
    let timer = 0;
    b.onclick = async ev => {
      ev.stopPropagation();
      const text = textOf();
      if (!text) return;
      const ok = await clipboardCopy(text);
      status(T(ok ? "ch.copied" : "ch.copy.fail"));
      if (!ok) return;
      b.replaceChildren(icon(TICK_ICON)); b.classList.add("done");
      clearTimeout(timer);
      timer = setTimeout(() => { b.replaceChildren(icon(COPY_ICON)); b.classList.remove("done"); }, 1500);
    };
    return b;
  }
  function groupActBtn(paths, title, label) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "aicon cv-act"; b.title = title; b.setAttribute("aria-label", label || title);
    b.append(icon(paths));
    return b;
  }

  let mode = load(MODE_KEY, "agent");
  if (!MODES.includes(mode)) mode = "agent";
  const inAgent = () => document.body.dataset.view === "agent";           // the Agentic coding tab is this page, working in a folder
  const inVoice = () => document.body.dataset.view === "voicechat";       // Voice and avatar > Voice chats is this page too, with the voice conversations only
  const ctxName = () => (inVoice() ? "voice" : inAgent() ? "agent" : "chat");
  const lastKey = () => LAST_KEYS[ctxName()];
  let projects = [], curProject = load(PROJECT_KEY, ""), defaultWs = "", lastCtx = null;
  let folders = [], curFolder = load(FOLDER_KEY, "");
  let renaming = null;                                 // {kind: "project"|"folder"|"session", id}: which row shows an inline rename field instead of its name
  const sameDir = (a, b) => String(a || "").replace(/[\\/]+$/, "").toLowerCase() === String(b || "").replace(/[\\/]+$/, "").toLowerCase();
  const isChatSession = x => !x.workspace || (defaultWs && sameDir(x.workspace, defaultWs));
  const isVoiceSession = x => x.channel === "voice";
  const inContext = x => (inVoice() ? isVoiceSession(x) : !isVoiceSession(x) && (inAgent() ? !isChatSession(x) : isChatSession(x)));
  const viewOf = x => (isVoiceSession(x) ? "voicechat" : isChatSession(x) ? "chat" : "agent");         // the tab a conversation belongs to
  const curPath = () => (projects.some(x => sameDir(x.path, curProject)) ? curProject : "");
  const setFolder = id => { curFolder = id; keep(FOLDER_KEY, id); };
  const curFolderId = () => (folders.some(f => f.id === curFolder) ? curFolder : "");
  let supported = null;                               // whether this server offers conversations
  let sid = "", after = 0, state = "dormant", rec = null, timer = 0, items = [], current = null, busyNow = false, replaying = false, routeTold = false;
  const status = t => { $("#chat-status").textContent = t; };
  const scroller = () => (box.scrollHeight > box.clientHeight + 1 && getComputedStyle(box).overflowY !== "visible") ? box : document.scrollingElement;
  // the page follows a growing reply until the reader scrolls up by any amount; close to the end again, it follows again
  let atEnd = true, wasTop = 0, wasOn = null;
  const leftBelow = s => s.scrollHeight - s.scrollTop - s.clientHeight;
  function followed() {
    const s = scroller(), left = leftBelow(s), up = s === wasOn && s.scrollTop < wasTop;
    wasOn = s; wasTop = s.scrollTop;
    atEnd = left <= 1 || (!up && (atEnd || left < 60));
  }
  function scrollDown(force) { const s = scroller(); if (force || leftBelow(s) <= 1) atEnd = true; if (atEnd) s.scrollTop = s.scrollHeight; }

  const box = $("#amsgs"), empty = $("#achat-empty"), modeSel = $("#chatmode");
  box.addEventListener("scroll", followed, { passive: true });
  document.addEventListener("scroll", followed, { passive: true });
  let pick = null, learn = null;                                // making a skill: the requests being chosen, and where a recording began
  const bar = $("#pskill-bar"), badge = $("#learn-badge");

  async function api(method, path, body) {
    try {
      const r = await fetch("api/agent/sessions" + path, { method, cache: "no-store",
        headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let j = {};
      try { j = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, json: j };
    } catch (e) { return { ok: false, status: 0, json: {} }; }
  }
  const errText = r => (r.json && r.json.error && r.json.error.message) || `HTTP ${r.status}`;

  /* Volatile conversations: asked when a conversation is made, kept while this window is open (a beat every 20 s, the same window id after a reload), deleted by the server after it */
  const WIN = (() => {
    try {
      let w = sessionStorage.getItem("tdm-window");
      if (!w) { w = (window.crypto && crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2)); sessionStorage.setItem("tdm-window", w); }
      return w;
    } catch (e) { return "w" + Date.now(); }
  })();
  let volatileNext = null;                                       // the choice for the conversation about to be made: true volatile, false permanent, null not asked yet
  function askKeep() {
    return new Promise(resolve => {
      const d = document.createElement("dialog"), mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
      d.className = "keep-dialog"; d.setAttribute("aria-labelledby", "keep-h");
      const h = mk("h3", "", T("ch.keep.title")), help = mk("p", "keep-help", T("ch.keep.help")), bar = mk("div", "keep-bar");
      h.id = "keep-h";
      const perm = mk("button", "btn primary", T("ch.keep.permanent")), vol = mk("button", "btn", T("ch.keep.volatile")), no = mk("button", "btn ghost", T("ch.keep.cancel"));
      [perm, vol, no].forEach(b => { b.type = "button"; });
      let done = false;
      const finish = v => { if (done) return; done = true; d.close(); d.remove(); resolve(v); };
      perm.onclick = () => finish(false); vol.onclick = () => finish(true); no.onclick = () => finish(null);
      d.addEventListener("cancel", e => { e.preventDefault(); finish(null); });                 // Escape
      bar.append(perm, vol, no); d.append(h, help, bar); document.body.append(d); d.showModal(); perm.focus();
    });
  }
  setInterval(() => { if (!document.hidden) api("POST", "/volatile/ping", { window: WIN }); }, 20000);
  api("POST", "/volatile/ping", { window: WIN });

  /* ---- the mode: conversations (with tools or question only) or the model-only chat of chat.js ---- */
  const active = () => mode !== "direct" && supported !== false;
  function applyMode() {
    const on = active();
    $("#msgs").hidden = on;
    box.hidden = !on;
    $("#convs").hidden = !on;
    $("#ctx-meter").hidden = on;
    $("#attach").hidden = on ? false : $("#attach").dataset.can !== "1";
    const attachName = T(on ? "ch.att.btn" : "ch.att.img");
    $("#attach").setAttribute("aria-label", attachName); $("#attach").title = attachName;
    $("#attach-dir").hidden = !on;                                            // a directory is attached only to a conversation of the Agent
    $("#knowledge-attach").hidden = !on;                                      // knowledge archives attach only to a conversation with tools
    $("#branches-open").hidden = !on;
    $("#pskills-open").hidden = !on;
    $("#ps-chat").hidden = !on;                                               // the model-only chat has no look at a request
    $("#po-chat").hidden = !on;                                               // and no rewrite of it
    if (!on) $("#ps-chat-panel").hidden = true;
    $("#chatmode-label").hidden = inAgent();
    modeSel.title = T("ch.mode." + mode + ".d");                              // what the kind of conversation is, as a tooltip
    drawPend();
    if (on) { $("#chat-hint").textContent = T("ch.hint"); poll(true); } else { clearTimeout(timer); $("#chat-hint").textContent = T("ch.hint.direct"); }
    setControls();
  }
  function paintFolder() {
    const agent = inAgent(), chipEl = $("#folder-chip");
    const p = projects.find(x => sameDir(x.path, rec && rec.workspace ? rec.workspace : curProject));
    chipEl.hidden = !(agent && p);
    if (!chipEl.hidden) { chipEl.textContent = T("ag.folder.chip", p.name); chipEl.title = p.path; }
    $("#chg-open").hidden = !agent;
    $("#tasks-open").hidden = !active();
  }
  function setControls() {
    paintFolder();
    paintChip();
    document.dispatchEvent(new Event("tadamoo:chat-state"));                    // the privacy buttons follow the open conversation
    if (window.codingUi) window.codingUi.refresh();
    const on = active();
    if (!on) return;
    const asking = state === "asking";
    const bp = chatSettings.patterns().branches;
    $("#branch-chat").hidden = !(sid && bp && bp.on);
    $("#stop").hidden = !(busyNow || state === "busy" || state === "starting" || asking);
    $("#send").disabled = false;
    $("#prompt").placeholder = asking ? T("ch.hint.asking") : busyNow ? T("ch.ph.busy") : T("ch.ph");
    paintVisNow();
    paintCopy();
  }
  /* what the open conversation was started with: the boxes change only the next one, so a mismatch is said, not left to be guessed */
  function paintVisNow() {
    const el = $("#cs-vis-now"); if (!el) return;
    const level = v => (v ? T("vis.level." + v) : T("vis.off"));
    el.hidden = !(sid && rec);
    if (sid && rec) el.textContent = T("vis.now", level(rec.images), level(rec.charts));
  }
  modeSel.value = mode;
  modeSel.onchange = () => { mode = modeSel.value; keep(MODE_KEY, mode); if (sid) forget(); applyMode(); };

  /* ---- the column of conversations: the earlier ones to open again or delete, the favourites kept apart and above the rest ---- */
  const convs = $("#convs"), CV_KEY = "tadamoo.chat.convs";
  let known = [];                                                              // what the server lists, newest first
  const when = ts => (ts ? new Date(ts * 1000).toLocaleString(LANG === "it" ? "it-IT" : "en-GB", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "");
  function setColumn(open) {
    convs.classList.toggle("shut", !open);
    const t = $("#cv-toggle");
    t.setAttribute("aria-expanded", String(open));
    t.textContent = open ? "\u2039" : "\u203A";                                 // an arrow to the left closes it, one to the right opens it
    t.title = T(open ? "cv.shut" : "cv.open");
    t.setAttribute("aria-label", t.title);
  }
  /* on a narrow screen the column is a panel above the chat: it starts shut, is not remembered and closes once a conversation is chosen */
  const narrow = window.matchMedia("(max-width: 860px)");
  const wanted = () => !narrow.matches && load(CV_KEY, "1") !== "0";
  const dismiss = () => { if (narrow.matches) setColumn(false); };
  setColumn(wanted());
  narrow.addEventListener("change", () => setColumn(wanted()));
  $("#cv-toggle").onclick = () => { const open = convs.classList.contains("shut"); setColumn(open); if (!narrow.matches) keep(CV_KEY, open ? "1" : "0"); };
  convs.addEventListener("keydown", e => {
    if (e.key !== "Escape" || e.defaultPrevented || !narrow.matches || convs.classList.contains("shut")) return;
    e.preventDefault(); dismiss(); $("#cv-toggle").focus();
  });
  /* ---- renaming a conversation, a Chat folder or an Agentic coding project in place, with the keyboard or the right-click menu ---- */
  function startRename(kind, id) { renaming = { kind, id }; paintList(); }
  function cancelRename() { renaming = null; paintList(); }
  function renameField(value, onCommit) {
    const input = mk("input", "cv-rename");
    input.type = "text"; input.value = value; input.maxLength = 80;
    input.setAttribute("aria-label", T("cv.rename"));
    input.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); input.blur(); }
      if (e.key === "Escape") { e.preventDefault(); cancelRename(); }
    });
    let settled = false;
    input.addEventListener("blur", () => {
      if (settled) return;
      settled = true;
      const v = input.value.trim();
      renaming = null;
      if (v && v !== value) onCommit(v); else paintList();
    });
    setTimeout(() => { input.focus(); input.select(); }, 0);
    return input;
  }
  function renameMenu(x, y, kind, id) {
    openContextMenu(x, y, [{ label: T("cv.rename"), onClick: () => startRename(kind, id) }]);
  }

  /* the setting "ask" (Settings > Memories): the server deleted nothing and says how many notes were learned only there; the question stays in the list */
  let notesAsk = null;                                                          // { key, n, go }: what is being deleted, how many notes, and the deletion with the answer
  function askNotes(key, r, go) {
    const e = (r.json && r.json.error) || {};
    if (e.code !== "ask_notes") return false;
    notesAsk = { key, n: e.notes, go };
    paintList();
    return true;
  }
  function notesBox(key) {
    if (!notesAsk || notesAsk.key !== key) return null;
    const { n, go } = notesAsk, box = mk("div", "cv-ask"), row = mk("div", "cv-ask-b"), end = f => () => { notesAsk = null; paintList(); if (f) f(); };
    box.setAttribute("role", "group"); box.setAttribute("aria-label", T("cv.notes.ask", n));
    row.append(btn(T("cv.notes.keep"), "", end(() => go(false))), btn(T("cv.notes.del"), "", end(() => go(true))), btn(T("cv.notes.cancel"), "", end()));
    box.append(mk("p", "", T("cv.notes.ask", n)), row);
    return box;
  }

  function convRow(s) {
    const name = s.title || s.id, li = mk("li", "cv");
    if (s.id === sid) li.setAttribute("aria-current", "true");
    li.oncontextmenu = e => { e.preventDefault(); renameMenu(e.clientX, e.clientY, "session", s.id); };
    if (renaming && renaming.kind === "session" && renaming.id === s.id) {
      li.append(renameField(name, async v => {
        const r = await api("POST", `/${s.id}/rename`, { title: v });
        if (!r.ok) status(errText(r));
        await refreshList();
      }));
      return li;
    }
    const open = mk("button", "cv-open");
    open.type = "button";
    open.append(mk("span", "cv-t", name), mk("span", "cv-s", `${T("ch.state." + s.state)} \u00B7 ${when(s.updated)}`));
    if (s.telegram_chat) open.append(mk("span", "cv-tgm", T("tgm.badge")));
    open.onclick = () => { dismiss(); if (s.id !== sid) openSession(s.id); };
    const star = mk("button", "cv-fav", s.favorite ? "\u2605" : "\u2606");
    star.type = "button";
    star.setAttribute("aria-pressed", String(!!s.favorite));
    star.title = T(s.favorite ? "cv.unstar" : "cv.star");
    star.setAttribute("aria-label", `${star.title}: ${name}`);
    star.onclick = async () => {
      const r = await api("POST", `/${s.id}/favorite`, { favorite: !s.favorite });
      if (!r.ok) status(errText(r));
      await refreshList();
    };
    const del = mk("button", "cv-del", "\u2715");
    del.type = "button";
    del.title = T("cv.del");
    del.setAttribute("aria-label", `${T("cv.del")}: ${name}`);
    const drop = async notes => {
      const r = await api("POST", `/${s.id}/delete`, notes === undefined ? undefined : { notes });
      if (askNotes(s.id, r, drop)) return;
      if (!r.ok) { status(errText(r)); await refreshList(); return; }
      if (s.id === sid) { forget(); setControls(); }
      await refreshList();
      status(T("cv.deleted"));
    };
    del.onclick = () => drop();
    li.append(open, star, del);
    const ask = notesBox(s.id);
    if (ask) { li.classList.add("asks"); li.append(ask); }
    return li;
  }
  /* the Agentic coding tab's column: the folders added, each with the conversations held in it. Its name is the code workspace
     itself: removing it now also takes its own conversations and their files with it (never the code), so it asks first. */
  function setProject(path) { curProject = path; keep(PROJECT_KEY, path); }
  async function addFolder() {
    const p = await window.agentProjects.open();
    if (!p) return null;
    projects = window.agentProjects.list();
    setProject(p.path);
    paintList(); setControls();
    return p;
  }
  function projectGroup(p) {
    const group = mk("div", "cv-group cv-proj"), head = mk("div", "cv-projhead" + (sameDir(p.path, curProject) ? " here" : ""));
    let nameEl;
    if (renaming && renaming.kind === "project" && renaming.id === p.path) {
      nameEl = renameField(p.name, async v => {
        const r = await window.agentProjects.rename(p.path, v);
        if (!r.ok) status(r.message);
        projects = window.agentProjects.list(); paintList();
      });
    } else {
      nameEl = mk("button", "cv-projname", p.name);
      nameEl.type = "button"; nameEl.title = p.path;
      nameEl.onclick = () => { setProject(p.path); paintList(); setControls(); };
      nameEl.oncontextmenu = e => { e.preventDefault(); renameMenu(e.clientX, e.clientY, "project", p.path); };
    }
    const plus = groupActBtn(NEW_IN_FOLDER_ICON, T("ag.proj.new"), `${T("ag.proj.new")}: ${p.name}`);
    const gone = groupActBtn(CLOSE_ICON, T("ag.proj.remove"), `${T("ag.proj.remove")}: ${p.name}`);
    plus.onclick = () => { setProject(p.path); dismiss(); newChat(); $("#prompt").focus(); };
    gone.onclick = async () => {
      if (!confirm(T("ag.proj.remove.confirm", p.name))) return;
      drop();
    };
    const drop = async notes => {
      const r = await window.agentProjects.remove(p.path, notes);
      if (askNotes(p.path, r, drop)) return;
      if (!r.ok) { status(r.message); return; }
      projects = window.agentProjects.list(); if (sameDir(p.path, curProject)) setProject("");
      paintList(); setControls();
    };
    head.append(nameEl, plus, gone);
    const mine = known.filter(x => x.state !== "closed" && inContext(x) && sameDir(x.workspace, p.path));
    const ul = mk("ul", "cv-list"), ask = notesBox(p.path);
    ul.replaceChildren(...[...mine.filter(x => x.favorite), ...mine.filter(x => !x.favorite)].map(convRow));
    group.append(head, ...(ask ? [ask] : []), ul);
    if (!p.exists) group.append(mk("p", "cv-empty", T("ag.proj.missing")));
    else if (!mine.length) group.append(mk("p", "cv-empty", T("cv.empty")));
    return group;
  }

  /* the Chat column's own folders: a pure name, no code workspace - removing one also takes its own conversations with it. */
  async function addChatFolder() {
    const input = $("#cv-folder-name");
    const name = input.value.trim();
    if (!name) return;
    const r = await window.chatFolders.add(name);
    if (!r.ok) { status(r.message); return; }
    folders = window.chatFolders.list();
    input.value = "";
    paintList();
  }
  function folderGroup(f) {
    const group = mk("div", "cv-group cv-proj"), head = mk("div", "cv-projhead" + (f.id === curFolder ? " here" : ""));
    let nameEl;
    if (renaming && renaming.kind === "folder" && renaming.id === f.id) {
      nameEl = renameField(f.name, async v => {
        const r = await window.chatFolders.rename(f.id, v);
        if (!r.ok) status(r.message);
        folders = window.chatFolders.list(); paintList();
      });
    } else {
      nameEl = mk("button", "cv-projname", f.name);
      nameEl.type = "button";
      nameEl.onclick = () => { setFolder(f.id); paintList(); };
      nameEl.oncontextmenu = e => { e.preventDefault(); renameMenu(e.clientX, e.clientY, "folder", f.id); };
    }
    const plus = groupActBtn(NEW_IN_FOLDER_ICON, T("cv.folder.new"), `${T("cv.folder.new")}: ${f.name}`);
    const gone = groupActBtn(CLOSE_ICON, T("cv.folder.remove"), `${T("cv.folder.remove")}: ${f.name}`);
    plus.onclick = () => { setFolder(f.id); dismiss(); newChat({ keepFolder: true }); $("#prompt").focus(); };
    gone.onclick = async () => {
      if (!confirm(T("cv.folder.remove.confirm", f.name))) return;
      drop();
    };
    const drop = async notes => {
      const r = await window.chatFolders.remove(f.id, notes);
      if (askNotes(f.id, r, drop)) return;
      if (!r.ok) { status(r.message); return; }
      folders = window.chatFolders.list();
      if (f.id === curFolder) setFolder("");
      if (r.deleted_sessions.includes(sid)) { forget(); setControls(); }
      await refreshList();
    };
    head.append(nameEl, plus, gone);
    const mine = known.filter(x => x.state !== "closed" && !inAgent() && x.folder_id === f.id);
    const ul = mk("ul", "cv-list"), ask = notesBox(f.id);
    ul.replaceChildren(...[...mine.filter(x => x.favorite), ...mine.filter(x => !x.favorite)].map(convRow));
    group.append(head, ...(ask ? [ask] : []), ul);
    if (!mine.length) group.append(mk("p", "cv-empty", T("cv.empty")));
    return group;
  }

  function paintList() {
    const agent = inAgent();
    $("#cv-projects").hidden = !agent;
    $("#cv-chatlists").hidden = agent;
    $("#cv-title").textContent = T(agent ? "ag.projects.title" : "cv.title");
    if (agent) {
      $("#cv-proj-empty").hidden = projects.length > 0;
      $("#cv-proj-list").replaceChildren(...projects.map(projectGroup));
      return;
    }
    $("#cv-title").textContent = T(inVoice() ? "sub.v.chats.title" : "cv.title");
    $("#cv-folders").hidden = inVoice();
    $("#cv-folders-list").replaceChildren(...(inVoice() ? [] : folders.map(folderGroup)));      // the voice conversations are not kept in folders
    const shown = known.filter(s => s.state !== "closed" && inContext(s) && !s.folder_id);
    const fav = shown.filter(s => s.favorite), rest = shown.filter(s => !s.favorite);
    $("#cv-fav-group").hidden = !fav.length;
    $("#cv-fav").replaceChildren(...fav.map(convRow));
    $("#cv-recent").replaceChildren(...rest.map(convRow));
    $("#cv-empty").hidden = shown.length > 0;
  }
  async function refreshList() {
    const r = await api("GET", "?window=" + encodeURIComponent(WIN));
    if (!r.ok) { supported = r.status === 404 || r.status === 0 ? false : supported; return; }
    supported = true;
    known = r.json.sessions || [];
    defaultWs = r.json.default_workspace || "";
    paintList();
  }
  async function branch(at) {
    const h = await api("GET", `/${sid}/history`);
    const turn = Number.isInteger(at) ? at : (h.ok ? h.json.messages.filter(m => m.role === "user").length : 0);
    if (!turn) { status(T("ch.branch.none")); return; }
    const r = await api("POST", `/${sid}/branch`, { turn });
    if (!r.ok) { status(errText(r)); return; }
    await refreshList();
    await openSession(r.json.session.id);
    status(T("ch.branch.done"));
  }
  $("#branch-chat").onclick = () => branch();
  document.addEventListener("tadamoo:chatset", () => setControls());
  /* the panel holds the settings of the open conversation: it shows them when one is opened, saves them with it when they are changed, and a new
     conversation takes what the panel holds when it is made (the machine default, or what was changed for it) */
  const saveInference = id => async settings => {
    const r = await api("POST", `/${id}/inference`, { settings });
    if (!r.ok) return errText(r);
    if (id === sid) rec = r.json.session;
    return true;
  };
  function syncPanel() {
    if (chatSettings.editing()) return;                                          // the panel is shown for a plan or the machine default
    if (active() && sid && rec) chatSettings.useSession({ id: sid, settings: rec.inference || null, save: saveInference(sid) });
    else chatSettings.fresh(!sid);
  }
  document.addEventListener("tadamoo:chatset-released", () => syncPanel());

  function forget() { pick = null; learn = null; paintPick(); paintLearn(); pend = []; sid = ""; after = 0; state = "dormant"; rec = null; items = []; current = null; Object.keys(byTurn).forEach(k => delete byTurn[k]); box.querySelectorAll(".cmsg, .anote, .ablocked, .asuggest").forEach(e => e.remove()); chipsEl = null; chipTexts = []; empty.hidden = false; keep(lastKey(), ""); copyShown = false; conversationChanged(); }
  function conversationChanged(created) { syncPanel(); document.dispatchEvent(new CustomEvent("tadamoo:conversation", { detail: { created: !!created } })); }
  function newChat(opts) {
    if (inAgent() && !curPath()) { addFolder(); return; }                      // a conversation in the Agentic coding tab needs a folder to work in
    if (!inAgent() && !(opts && opts.keepFolder)) setFolder("");               // "New conversation" always starts outside any folder; a folder's own "+" keeps it
    forget(); volatileNext = null; status(T("ch.new")); setControls(); paintList();
  }
  async function openSession(id) {
    forget();
    const h = await api("GET", `/${id}/history`);
    if (!h.ok) { status(errText(h)); return; }
    sid = id; keep(lastKey(), id); rec = h.json.session; state = rec.state; conversationChanged(); visFromConversation();
    if (inAgent() && rec.workspace && projects.some(x => sameDir(x.path, rec.workspace))) setProject(rec.workspace);
    if (typeof rec.effort === "string") effortSel.value = rec.effort;
    fromHistory(h.json.messages || []);
    if (state === "busy" || state === "starting" || state === "asking") {      // mid-turn: rebuild what is going on from its events
      forget(); sid = id; conversationChanged();
      const e = await api("GET", `/${id}/events?after=0`);
      if (e.ok) { replaying = true; try { e.json.events.forEach(apply); } finally { replaying = false; } after = e.json.next; state = e.json.state; }
    } else {
      const e = await api("GET", `/${id}/events?after=0`);
      if (e.ok) after = e.json.next;
    }
    showPending(); showQuestion(); if (rec && rec.suggestions && state === "idle") showChips(rec.suggestions);
    if (window.modsUi) { modsUi.setSender((key, value) => { if (sid) api("POST", `/${sid}/mod-press`, { key, value }); }); modsUi.restore(rec); }
    syncRecord(); render(); startOfLastAnswer(); paintList(); poll(true);
  }
  /* a conversation opens at the beginning of its last answer, so a long one is read from its first line and not from its last */
  function startOfLastAnswer() {
    const last = [...items].reverse().find(i => i.kind === "assistant" && i.el);
    if (last) last.el.scrollIntoView({ block: "start" });
  }

  /* ---- the view model: the person's messages and, for each answer, blocks in the order things happened ---- */
  const byTurn = {};                                  // the answer of each task: tasks can take turns, and come back
  /* the time of what is being added, in seconds: the event's or the saved message's while those are applied (null when not known), else now */
  let stampAt;
  const stampOf = () => (stampAt === undefined ? Date.now() / 1000 : stampAt);
  function userItem(text, files, mentions) { const it = { kind: "user", text, files: files || [], mentions: mentions || [], ts: stampOf() }; items.push(it); return it; }
  function assistant(turn) {
    if (turn && byTurn[turn]) { current = byTurn[turn]; return current; }
    if (!turn && current && !current.done) return current;
    current = { kind: "assistant", blocks: [], done: false, meta: "", turn, live: !replaying };
    if (turn) byTurn[turn] = current;
    items.push(current);
    return current;
  }
  function noteItem(it) { items.push({ kind: "note", ts: stampOf(), ...it }); }
  /* Messages between conversations (docs/session-messaging.md): what this conversation sent to another (`out`), what came from another (`in`), and what stopped one (`stop`),
     each a bubble of its own that says whom it is with, which kind it is and when; they are in the saved history too (a message's `peer`, the session_send calls). */
  function peerItem(p) { const it = { ts: p.at || stampOf(), ...p, sort: p.kind, kind: "peer" }; items.push(it); return it; }
  /* Optimize prompt (tadamoo/optimize.py): under the person's message, what the model read in its place, or why the rewrite was not used */
  const OPT_WHY = ["lost", "ratio", "answer", "leak", "cut", "empty"];
  function optimizedNote(state, reason, detail, text, original, turn) {
    const waiting = (byTurn[turn] ? byTurn[turn].blocks : []).find(b => b.wait && !b.gone);
    if (waiting) { waiting.gone = true; waiting.dirty = true; }                  // the line "rewriting the prompt" ends with the call
    if (state === "skipped" && reason === "stopped") addBlock({ t: "note", s: T("ch.opt.stopped") }, turn);
    if (state === "sent") addBlock({ t: "opt", text: String(text || ""), original: String(original || "") }, turn);
    else if (state === "rejected") addBlock({ t: "note", s: T("ch.opt.rejected." + (OPT_WHY.includes(reason) ? reason : "empty"), String(detail || "")) }, turn);
  }
  /* a reply the output limit cut is asked to go on (tadamoo/agent_loop.py): its words join the text already shown, with no doubled space and
     none of the words the model wrote again. They are held back for a moment so the start can be compared with the end of the text. */
  function joinPending(a, force) {
    if (!a.joinTo || (!force && a.joinBuf.length < 160)) return;
    a.joinTo.s = cutText.joinCut(a.joinHead, a.joinBuf); a.joinTo.dirty = true;
    if (force) { a.joinTo = null; a.joinBuf = ""; }
  }
  function textBlock(kind, text, turn) {
    const a = assistant(turn), last = a.blocks[a.blocks.length - 1];
    if (kind === "text" && a.joinTo) { a.joinBuf += text; joinPending(a, false); return; }
    if (last && last.t === kind) { last.s += text; last.dirty = true; return; }
    if (last && last.t === "reasoning") last.over = true;
    a.blocks.push({ t: kind, s: text, dirty: true, ts: stampOf() });
  }
  function addBlock(b, turn) { const a = assistant(turn); const last = a.blocks[a.blocks.length - 1]; if (last && last.t === "reasoning") last.over = true; a.blocks.push({ ...b, dirty: true, ts: stampOf() }); return a.blocks[a.blocks.length - 1]; }
  const JOB_COLOURS = 6;
  function jobBlock(e) {
    for (const it of items) { const found = (it.blocks || []).find(x => x.t === "job" && x.id === e.job); if (found) return found; }
    const n = parseInt(String(e.job).replace(/\D+/g, ""), 10) || 0;
    return addBlock({ t: "job", id: e.job, n, command: e.command || "", state: "running", segs: [] }, e.turn);
  }
  const toolBlock = id => { for (const it of items) { const b = (it.blocks || []).find(x => x.t === "tool" && x.id === id); if (b) return b; } return null; };

  function apply(e) {
    stampAt = typeof e.t === "number" ? e.t : undefined;
    try { applyEvent(e); } finally { stampAt = undefined; }
  }
  function applyEvent(e) {
    switch (e.event) {
      case "user": closeQuestions(); clearChips(); userItem(e.text, e.attachments, e.mentions); break;
      case "mcp_app": {                                                  // a tool returned an app: the placeholder in its bubble, and the app itself, shown at once while the tool runs
        const b = toolBlock(e.call_id);
        if (b) { b.app = e; b.dirty = true; if (window.mcpApps) window.mcpApps.attach(sid, e, !replaying); }
        break;
      }
      case "mcp_app_result": { const b = toolBlock(e.call_id); if (b && b.app) { b.app.state = "done"; b.app.result = e.result; } if (window.mcpApps) window.mcpApps.result(e.app, e.result); break; }
      case "mcp_app_cancelled": { const b = toolBlock(e.call_id); if (b && b.app) { b.app.state = "cancelled"; b.app.reason = e.reason; } if (window.mcpApps) window.mcpApps.cancelled(e.app, e.reason); break; }
      case "mcp_app_call": if (window.mcpApps) window.mcpApps.called(e); break;                // a tool call the app itself made, shown under the app
      case "mcp_app_stop": if (window.mcpApps) window.mcpApps.serverStopped(e.server); break;
      case "peer_in": peerItem({ dir: "in", who: e.from, kind: e.kind, text: e.text, at: e.at }); break;
      case "peer_out": peerItem({ dir: "out", who: e.to, kind: e.kind, text: e.text }); break;
      case "peer_brake": peerItem({ dir: "stop", who: e.to, reason: e.reason, kind: e.kind }); break;
      case "peer_expired": peerItem({ dir: "stop", who: e.to, reason: "expired", text: e.text }); break;
      case "accepted": clearChips(); assistant(e.turn); started(e.turn); break;
      case "intake": {                                                         // what the harness assumed or split before the agent began (tadamoo/intake.py)
        const lines = [];
        if ((e.assumptions || []).length) lines.push(T("ch.intake.assumed", e.assumptions.join("; ")));
        if ((e.subtasks || []).length) lines.push(T("ch.intake.parts", e.subtasks.length, e.subtasks.join("; ")));
        if ((e.parked || []).length) lines.push(T("ch.intake.parked", e.parked.join("; ")));
        if (lines.length) addBlock({ t: "note", s: lines.join(" ") }, e.turn);
        break;
      }
      case "optimizing": addBlock({ t: "note", s: T("ch.opt.working"), wait: true }, e.turn); break;
      case "optimized": optimizedNote(e.state, e.reason, e.detail, e.text, e.original, e.turn); break;
      case "suggestions": if (!replaying) showChips(e.items); break;
      case "started": assistant(e.turn); started(e.turn); break;
      case "woke": noteItem({ s: T("ch.woke", String(e.text || "").replace(/^\[planner\]\s*/, "").slice(0, 200)), route: e.turn }); assistant(e.turn); started(e.turn); break;
      case "delta": textBlock(e.kind === "reasoning" ? "reasoning" : "text", e.text || "", e.turn); break;
      case "queued": break;                                                    // the person's own bubble is already there
      case "routed": noteItem({ s: T("ch.routed." + e.how, e.position || 0), route: e.turn, how: e.how }); break;
      case "payment": addBlock({ t: "note", s: T("ch.payment." + (e.mode === "confirmed" ? "confirmed" : "waiver"), e.amount, e.recipient, e.site || "-", e.remaining || "-") }, e.turn); break;
      case "job": { const b = jobBlock(e); b.state = e.state; if (e.exit_code !== undefined) b.code = e.exit_code; b.dirty = true; break; }               // a background command: its own block, in its own colour
      case "job_output": { const b = jobBlock(e); b.segs.push({ err: e.stream === "err", text: String(e.text || "") }); if (b.segs.length > 400) b.segs.splice(0, b.segs.length - 400); b.dirty = true; break; }
      case "auto_approved": addBlock({ t: "note", s: T("ch.autoapproved", e.tool, String(e.arguments || "").slice(0, 160)) }, e.turn); break;
      case "suspended": noteItem({ s: T("ch.suspended") }); break;
      case "resumed": noteItem({ s: T("ch.resumed") }); assistant(e.turn); break;
      case "cleared": noteItem({ s: T("ch.cleared", e.count) }); break;
      case "mode": if (rec) rec.mode = e.mode; paintChip(); noteItem({ s: T("ch.mode.now", T("ag.mode." + e.mode)) }); break;
      case "role": if (rec) rec.role = e.role; noteItem({ s: T("cd.role.now", T("cd.role." + e.role)) }); setControls(); break;
      case "checks": noteItem({ s: T("cd.checks.now", e.safe) }); break;
      case "council":
        if (e.state) noteItem({ s: T("co.state." + e.state), route: e.turn });
        else { if (rec) rec.council = e.on === true; noteItem({ s: T(e.on ? "co.now.on" : "co.now.off") }); }
        if (window.councilUi) window.councilUi.paint();
        break;
      case "persona":
        if (rec) rec.persona = e.slug;
        noteItem({ s: T("pe.now", e.slug && window.personaUi ? window.personaUi.name(e.slug) : T("pe.none")) });
        if (window.personaUi) window.personaUi.paint();
        break;
      case "knowledge":                                                  // the archives attached besides the project's own; `change` is set when the model did it
        if (rec) rec.knowledge = e.ids || [];
        if (e.change) noteItem({ s: T(e.change === "attached" ? "sl.rag.attached" : e.change === "dropped" ? "sl.rag.detached" : "sl.rag.cleared", e.name || "") });
        break;
      case "telegram":
        if (rec) rec.telegram_chat = e.chat;
        noteItem({ s: T(e.chat ? "tgm.now" : "tgm.now.off") });
        if (window.telegramUi) window.telegramUi.paint();
        break;
      case "effort": if (rec) rec.effort = e.level; noteItem({ s: T("ch.effort.now", effortName(e.level)) }); break;
      case "visuals":
        if (rec) { rec.images = e.images; rec.charts = e.charts; }
        noteItem({ s: T("ch.vis.now", e.images ? T("vis.level." + e.images) : T("vis.off"), e.charts ? T("vis.level." + e.charts) : T("vis.off")) });
        paintVisNow();
        break;
      case "settings":
        if (rec && "max_turns" in e) rec.max_turns = e.max_turns;
        if (rec && "end_turn_bias" in e) rec.end_turn_bias = e.end_turn_bias;
        if (rec && "temperature" in e) rec.temperature = e.temperature;
        if (rec && "max_tokens" in e) rec.max_tokens = e.max_tokens;
        if ("max_turns" in e) noteItem({ s: T("ch.settings.steps", e.max_turns > 0 ? e.max_turns : T("cs.live.none")) });
        if ("end_turn_bias" in e) noteItem({ s: T("ch.settings.bias", e.end_turn_bias || 0) });
        if ("temperature" in e) noteItem({ s: T("ch.settings.temp", e.temperature == null ? T("ch.settings.model") : e.temperature) });
        if ("max_tokens" in e) noteItem({ s: T("ch.settings.room", e.max_tokens == null ? T("ch.settings.model") : e.max_tokens) });
        break;
      case "command": document.dispatchEvent(new CustomEvent("tadamoo:command", { detail: e })); break;
      case "target": {                                                         // the Target Loop (target.js) tells how it goes
        const n = e.what, args = { planned: [e.criteria, e.tasks], task: [e.n, e.of, e.title], pass: [e.n, e.achieved, e.total], fix: [e.tasks], approach: [e.tasks],
          achieved: [e.achieved], blocked: [e.achieved, e.total], stopped: [e.achieved, e.total] }[n];
        if (args) noteItem({ s: T("tg.note." + n, ...args) });
        document.dispatchEvent(new CustomEvent("tadamoo:target", { detail: e }));
        break;
      }
      case "dropped": started(e.turn); noteItem({ s: T("ch.dropped") }); break;
      case "route":                                                            // another model than the chosen one answered, or the chosen one is back
        addBlock({ t: "note", s: upFirst(e.back ? T("ch.route.back", e.label || T("ch.route.local")) : T("ch.route.other", e.label || T("ch.route.local"), e.chosen || T("ch.route.local"), routeWhy(e))) }, e.turn);
        routeTold = true;
        break;
      case "agent": {
        const d = e.data || {};
        if (d.type === "answer_truncated") {                                    // the output limit cut the reply: it is asked to go on, or delivered as it is
          const a = assistant(e.turn);
          a.contNote = d.final ? null : { n: d.continuation, of: d.of };
          const last = a.blocks.filter(b => b.t === "text").pop();
          if (last && !d.final) { a.joinTo = last; a.joinHead = last.s; a.joinBuf = ""; }
        } else if (d.type === "assistant") {                                    // the whole message; the pieces came before it
          const a = assistant(e.turn);
          if (a.joinTo) {
            if (!a.joinBuf && d.content) a.joinBuf = d.content;
            joinPending(a, true);
          } else if (!a.blocks.some(b => b.t === "text" || b.t === "reasoning") && (d.content || d.reasoning)) {
            if (d.reasoning) textBlock("reasoning", d.reasoning, e.turn);
            if (d.content) textBlock("text", d.content, e.turn);
          }
        } else if (d.type === "tool_start") {
          if (d.name === "ask_user" || d.name === "session_send") break;      // its question is shown by the question itself; a message to another session by its own bubble
          addBlock({ t: "tool", id: d.call_id, name: d.name, args: d.arguments || {}, status: "running", output: "", description: explainOf(d.description) }, e.turn);
        } else if (d.type === "server_unreachable") {                              // the model server cannot be reached: the agent waits and asks again, and says so
          addBlock({ t: "note", s: T("ch.retrying", d.attempt, Math.round(d.wait_s || 0)) }, e.turn);
        } else if (d.type === "todo_open") {                                       // the agent goes back to a checklist with open items
          if (noteOn("todo_open")) addBlock({ t: "note", s: T("ch.todo.open", d.count || 0) }, e.turn);
        } else if (d.type === "course_check") {                                   // the watch on the course: a note to the agent, or a card for the person
          if (noteOn("course")) addBlock({ t: "note", s: T("ch.course." + (d.stage === "card" ? "card" : d.kind === "fold" ? "fold" : d.kind === "diagnosis" ? "diagnosis" : "note"), String(d.problem || "")) }, e.turn);
        } else if (d.type === "question_settled") {                                // a question of the agent that did not need the person: said always, with its source
          addBlock({ t: "note", s: T("ch.settled." + (d.source === "person_words" ? "person_words" : "own_work"), String(d.question || ""), String(d.answer || ""), String(d.quote || "")) }, e.turn);
        } else if (d.type === "script_hint") {                                      // the same long work again and again: a skill could do it
          noteItem({ build: () => scriptHint(d) });
        } else if (d.type === "completion_check") {                                // the final check found something: the agent was told, once
          if (noteOn("completion_check")) addBlock({ t: "note", s: T("ch.completion", String(d.note || "").replace(/^\[harness\]\s*/, "").slice(0, 260)) }, e.turn);
        } else if (d.type === "completion_open") {                                 // still found after the agent answered the note: said to the person, always
          addBlock({ t: "note", s: T("ch.completion.open", String(d.found || "").slice(0, 300)) }, e.turn);
        } else if (d.type === "completion_skipped") {                              // the final check could not be made: said to the person, always
          addBlock({ t: "note", s: T("ch.completion.skipped", T("ch.completion.skipped." + (/^[a-z_]+$/.test(d.reason || "") ? d.reason : "failed"))) }, e.turn);
        } else if (d.type === "objective") {                                       // what the request asks to be reached, written when it starts and read again at its end
          if (noteOn("completion_check")) addBlock({ t: "note", s: T("ch.objective", (d.outcomes || []).map((o, i) => `${i + 1}. ${o}`).join(" ")) }, e.turn);
        } else if (d.type === "batch_interrupted") {                               // the person wrote something that changes the work: the rest of the commands was not run
          addBlock({ t: "note", s: T("ch.batch.interrupted", d.skipped || 0) }, e.turn);
        } else if (d.type === "calls_skipped") {                                 // repeats and calls over the limit are not run: said once, not once for each
          addBlock({ t: "note", s: T("ch.calls.skipped", (d.repeated || 0) + (d.surplus || 0)) }, e.turn);
        } else if (d.type === "verify") {                                        // the answer measured against what was asked
          const list = (d.violations || []).join(" ");
          addBlock({ t: "note", s: d.ok ? T("ch.verify.ok", (d.constraints || []).length) : d.retry ? T("ch.verify.retry", list) : T("ch.verify.unmet", list) }, e.turn);
        } else if (d.type === "compaction") {                                            // the older steps were summarised: what the server reads again
          addBlock({ t: "note", s: T("ch.ev.compaction", d.tokens_before, d.tokens_after, d.prefix.reread_tokens) }, e.turn);
        } else if (d.type === "compaction_cache") {
          addBlock({ t: "note", s: T("ch.ev.compaction_cache", d.prompt_tokens, d.cached_tokens) }, e.turn);
        } else if (d.type === "gate" || d.type === "budget_warning" || d.type === "budget_grace" || d.type === "stop_denied") {      // the checks before the end, and the limits: one line each
          addBlock({ t: "note", s: T(d.type === "gate" ? "ch.gate." + d.decision : "ch.ev." + d.type, d.round, d.of) }, e.turn);
        } else if (d.type === "long_answer") {                                    // the long answer the harness writes: one line that follows it (serve/longflow.py)
          longNote(e.turn, d);
        } else if (d.type === "tool_end") {
          if (d.name === "session_send") { if (/^(Not sent|Not delivered|Error)/.test(String(d.output || ""))) peerItem({ dir: "stop", reason: "failed", text: String(d.output).slice(0, 400) }); break; }
          if (d.name === "ask_user") break;
          const b = toolBlock(d.call_id) || addBlock({ t: "tool", id: d.call_id, name: d.name, args: {}, status: "running", output: "" }, e.turn);
          b.status = d.status === "completed" ? "ok" : "failed"; b.decision = d.decision; b.output = String(d.output || "").slice(0, SHOWN_OUTPUT); b.dirty = true;
        }
        break;
      }
      case "ask": addBlock({ t: "ask", id: e.id, mode: e.mode, kind: e.kind || (e.facts || {}).kind, instructions: e.instructions, own_code: e.own_code, hook: e.hook, question: e.question, options: e.options || [], facts: e.facts || {}, tool: e.tool, args: e.arguments, explain: explainOf(e.explain),
        intro: e.intro || "", questions: e.questions || [], fresh: !replaying, answered: null }, e.turn); break;
      case "answered": { for (const it of items) { const b = (it.blocks || []).find(x => x.t === "ask" && x.id === e.ask); if (b) { b.answered = e.value; b.dirty = true; } } break; }
      case "retrying": addBlock({ t: "note", s: T("ch.retrying", e.attempt, Math.round(e.wait_s)) }, e.turn); break;
      case "restarting": addBlock({ t: "note", s: T("ch.restarting", e.attempt, Math.round(e.wait_s || 0)) }); break;
      case "pending": addPending(e); break;
      case "pending_done": { for (const it of items) { const b = (it.blocks || []).find(x => x.t === "ask" && x.id === e.id); if (b && b.answered === null) { b.answered = e.value || "-"; b.dirty = true; } } break; }
      case "stalled": addBlock({ t: "note", s: T("ch.stalled") }); break;
      case "blocked": addBlock({ t: "blocked", reason: e.reason, detail: e.detail, options: e.options || [] }, e.turn); break;
      case "done": {
        if (routeTold && !replaying) { routeTold = false; document.dispatchEvent(new CustomEvent("basalt:llm-changed")); }      // the top bar asks again who answered, now that the call is recorded
        const a = assistant(e.turn); a.done = true; a.stop = e.stop_reason; a.steps = e.max_turns; a.cut = !!e.cut;
        if (a.joinTo) joinPending(a, true);
        a.contNote = null;
        a.meta = e.stop_reason === "cancelled" ? T("ch.cancelled") : e.stop_reason === "asked" ? "" : e.error ? e.error : e.stop_reason === "error" ? T("ch.stop.error") : "";
        a.blocks.forEach(b => { if (b.t === "reasoning") b.over = true; });
        const job = e.job || {};                                                // how the request's job ended (tadamoo/job/record.py); an error already shown says the rest
        if (job.result === "verified" || job.result === "unverified" || (job.result === "incomplete" && !e.error)) addBlock({ t: "note", s: T("ch.job." + job.result, job.reason) }, e.turn);
        if (copyShown) loadCopy();
        break;
      }
      case "job_record": if (e.result === "interrupted") addBlock({ t: "note", s: T("ch.job.interrupted") }, e.turn); break;
      default: if (window.modsUi) modsUi.event(e, s => { if (!replaying) { noteItem({ s, route: e.turn }); render(); } }); break;
    }
  }
  function longNote(turn, d) {
    const a = assistant(turn);
    if (d.event === "revised") {                                                // the corrected text replaces the text shown while the parts were written
      const t = a.blocks.filter(x => x.t === "text").pop();
      if (t) { t.s = d.text; t.dirty = true; }
      return;
    }
    const why = r => T(["not_found", "ambiguous", "too_short", "spans_blocks", "protected", "heading", "table", "limit"].includes(r) ? "la.r." + r
      : r === "rejected_length" ? "la.r.length" : String(r).startsWith("rejected") ? "la.r.rejected" : "la.r.invalid");
    const text = d.event === "estimate" ? T(d.long ? "la.p.estimate" : "la.p.short", d.words) : d.event === "plan" ? T("la.p.plan", d.segments.length)
      : d.event === "segment_start" ? T("la.p.part", d.index, d.of) : d.event === "segment_progress" ? T("la.p.words", d.index, d.words)
      : d.event === "segment_done" ? T("la.p.done", d.index, d.of, d.words) : d.event === "review" ? T("la.p.review", d.round, d.of)
      : d.event === "fix" ? (d.status === "applied" ? T("la.p.fix.ok", d.n, d.of, d.chunk) : T("la.p.fix.no", d.n, d.of, d.chunk, why(d.reason)))
      : d.event === "done" ? T("la.summary", d.words, d.target_words, d.segments, d.of)
        + (d.applied || (d.unapplied || []).length ? " " + T("la.fixes", d.applied || 0, (d.unapplied || []).length) : "")
        + ((d.warnings || []).length ? " " + T("la.warn", d.warnings.length, d.warnings.slice(0, 6).map(w => `${w.segment}: ${w.code}`).join("; ")) : "") : "";
    if (!text) return;
    const b = a.blocks.find(x => x.t === "note" && x.long);
    if (b) { b.s = text; b.dirty = true; } else addBlock({ t: "note", s: text, long: true }, turn);
  }
  function started(turn) {                                                      // a waiting request has begun (or was taken out): no more buttons
    items.forEach(it => { if (it.kind === "note" && it.route === turn && !it.over) { it.over = true; it.dirty = true; } });
  }
  /* a question the agent left for the person while it went on with other work: shown like any confirmation, answerable whenever */
  function addPending(e) {
    if (items.some(it => (it.blocks || []).some(x => x.t === "ask" && x.id === e.id))) return;
    const b = addBlock({ t: "ask", id: e.id, mode: "confirm", pending: true, own_code: e.own_code, source: e.source || {}, kind: e.kind || (e.facts || {}).kind, question: e.question, options: e.options || [], facts: e.facts || {}, tool: e.tool, args: e.arguments, explain: explainOf(e.explain), answered: null }, e.turn);
    if (current) current.done = true;
    return b;
  }
  function showPending() { ((rec && rec.pending) || []).forEach(p => addPending({ ...p, arguments: p.arguments })); }
  /* a card the agent put before the page was opened: still waiting for the person's answer */
  function showQuestion() {
    const q = rec && rec.question;
    if (!q || q.kind !== "questions" || !(q.questions || []).length || items.some(it => (it.blocks || []).some(x => x.t === "ask" && x.id === q.id))) return;
    addBlock({ t: "ask", id: q.id, mode: "question", kind: "questions", question: q.question, options: [], facts: {}, intro: q.intro || "", questions: q.questions, fresh: false, answered: null });
    if (current) current.done = true;
  }

  /* ---- the next-message chips: they put a text in the message box and never send ---- */
  let chipsEl = null, chipTexts = [];
  function clearChips() { if (chipsEl) chipsEl.remove(); chipsEl = null; chipTexts = []; }
  function showChips(list) {
    clearChips();
    const chips = (Array.isArray(list) ? list : []).filter(c => c && typeof c.prompt === "string" && c.prompt.trim()).slice(0, 4);
    if (!chips.length) return;
    const rows = chips.every(c => c.kind === "next");                        // the next steps after a task: plain lines to pick, not chips
    chipsEl = mk("div", rows ? "asuggest anext" : "asuggest");
    chipsEl.setAttribute("role", "group"); chipsEl.setAttribute("aria-label", T("ch.suggest.label"));
    chipTexts = chips.map(c => c.prompt);
    chips.forEach(c => {
      const b = btn(c.prompt, rows ? "ghost anext-row" : "ghost achip-s", () => { window.chatUi.setPrompt(c.prompt); });
      b.title = T("ch.suggest.tip", c.prompt); b.setAttribute("aria-label", T("ch.suggest.use", c.prompt));
      chipsEl.append(b);
    });
    const hide = btn("\u00d7", "ghost achip-x", clearChips);
    hide.title = T("ch.suggest.dismiss"); hide.setAttribute("aria-label", T("ch.suggest.dismiss"));
    chipsEl.append(hide);
    box.append(chipsEl);
    scrollDown();
  }
  document.addEventListener("input", ev => {                                       // typing something unrelated takes the chips away
    if (!chipsEl || !ev.target || ev.target.id !== "prompt") return;
    const t = ev.target.value.trim();
    if (t && !chipTexts.some(c => c.startsWith(t) || t.startsWith(c.slice(0, 20)))) clearChips();
  });
  function closeQuestions() { items.forEach(it => (it.blocks || []).forEach(b => { if (b.t === "ask" && b.mode === "question" && !b.answered) { b.answered = ""; b.dirty = true; } })); }

  function fromHistory(messages) {
    for (const m of messages) {
      stampAt = typeof m.ts === "number" ? m.ts : null;
      if (m.role === "user") {
        const text = typeof m.content === "string" ? m.content : "";
        if (text.startsWith("[harness]")) { assistant(); addBlock({ t: "note", s: text.replace(/^\[harness\]\s*/, "") }); } else {
          if (m.peer && m.peer.from) { peerItem({ dir: "in", who: m.peer.from, kind: m.peer.kind, text: m.peer.body, at: m.peer.at }); continue; }
          userItem(typeof m.raw === "string" ? m.raw : text, (m.attachments || []).map(n => ({ name: n })), m.mentions);
          if (m.opt && typeof m.opt === "object") { assistant(); optimizedNote(m.opt.state, m.opt.reason, m.opt.detail, text, m.raw); }
        }
      } else if (m.role === "assistant") {
        if (m.content) textBlock("text", m.content);
        (m.tool_calls || []).forEach(tc => {
          let args = {}; try { args = JSON.parse((tc.function || {}).arguments || "{}"); } catch (e) { /* shown as is */ }
          if ((tc.function || {}).name === "ask_user") return;
          if ((tc.function || {}).name === "session_send") { peerItem({ dir: "out", who: { name: String(args.to || "") }, kind: args.kind || "info", text: String(args.text || ""), callId: tc.id, at: typeof m.ts === "number" ? m.ts : undefined }); return; }
          addBlock({ t: "tool", id: tc.id, name: (tc.function || {}).name, args, status: "ok", output: "" });
        });
        if (current) current.done = true;
      } else if (m.role === "tool") {
        const sent = items.find(i => i.kind === "peer" && i.callId === m.tool_call_id);
        if (sent) { if (/^(Not sent|Not delivered|Error)/.test(String(m.content || ""))) peerItem({ dir: "stop", reason: "failed", text: String(m.content).slice(0, 400) }); continue; }
        const b = toolBlock(m.tool_call_id) || (items.length ? items.flatMap(i => i.blocks || []).find(x => x.t === "tool" && x.id === m.tool_call_id) : null);
        if (b && m.skipped) {                                                   // a call that was not run: not a card of its own, but counted in one note
          items.forEach(it => { const at = (it.blocks || []).indexOf(b); if (at >= 0) { it.blocks.splice(at, 1); it.skipped = (it.skipped || 0) + 1; } });
        } else if (b) {
          b.output = String(m.content || "").slice(0, SHOWN_OUTPUT); b.description = explainOf(m.explain); b.dirty = true;
          if (m.app && typeof m.app === "object") b.app = m.app.state === "running" ? { ...m.app, state: "cancelled", reason: "interrupted" } : m.app;      // an app of the saved history: its placeholder, opened by its button
          if (b.description && b.args) ["description", "explain"].forEach(k => { if (b.args[k] === m.explain) delete b.args[k]; });   // shown above, not as an argument
        }
      }
    }
    items.forEach(it => { if (it.skipped) { it.blocks.push({ t: "note", s: T("ch.calls.skipped", it.skipped), dirty: true, ts: stampOf() }); it.skipped = 0; } });
    stampAt = undefined;
    current = null;
  }

  /* ---- drawing ---- */
  const planIdOf = b => (b.args && b.args.plan_id) || ((b.output.match(/Plan ([A-Za-z0-9_-]+):/) || [])[1]) || "";
  function openPlan(id) {
    try { sessionStorage.setItem("tadamoo.openplan", id); } catch (e) { /* the view opens anyway */ }
    location.hash = "plans";
  }
  function askQuestion(b) {                                                    // the harness's question, in the language of the page
    const f = b.facts || {}, key = "ch.q." + b.kind;
    if (b.kind === "plan_create") return T(key, f.title, (f.steps || []).length);
    if (b.kind === "plan_mark") return T(key, f.plan, f.step, f.to);
    if (b.kind === "plan_change") return T(key, f.plan, f.title);
    if (b.kind === "plan_archive") return T(key, f.plan);
    if (b.kind === "permission" && b.own_code) return T(b.own_code === "install" ? "ch.q.own.install" : "ch.q.own.change", b.tool, JSON.stringify(b.args || {}).slice(0, 200));
    if (b.kind === "permission" && (b.instructions || b.hook || b.rule_of_two)) return b.question;                    // orders found in outside text, or a hook of the person's: the harness's own sentence
    if (b.kind === "permission") return T(key, b.tool, JSON.stringify(b.args || {}).slice(0, 200));
    if (b.kind === "code") return T(key, f.who);
    if (b.kind === "browser_person") return T(key, f.site, f.what);
    if (b.kind === "plan_approval") return T(key, f.mode, f.plan) + (f.outside_content ? "\n\n" + T("ch.q.plan_outside") : "");
    if (b.kind === "payment") return T(key, f.amount, f.recipient, f.reason, f.system);
    if (b.kind === "capability_choice") return T(key, f.need);
    if (b.kind === "mcp_elicitation") return T(key, f.server);
    if (b.kind === "self_limit") return limitQuestion(f);
    if (b.kind === "llm_handover") return handoverQuestion(f);
    return b.question;
  }
  /* the chosen model did not answer: another provider takes the call only with the person's yes */
  const upFirst = s => s.charAt(0).toUpperCase() + s.slice(1);
  const routeWhy = f => (f.why_code === "unreachable" ? T("ch.route.why.unreachable") : f.why_code === "no_model" ? T("ch.route.why.no_model") : String(f.why || "").replace(/\.+$/, ""));
  const handoverQuestion = f => upFirst(T("ch.q.llm_handover", f.from || T("ch.route.local"), routeWhy(f)));
  // "use:<model>": the button names the model, from the question's facts (a list of answers may reach the page without the names)
  const handoverName = (o, f) => o.name || ((((f || {}).routes || []).find(r => r.value === o.value) || {}).name) || T("ch.route.local");
  const handoverLabel = (o, f) => (String(o.value).startsWith("use:") ? T("ch.handover.use", handoverName(o, f)) : T("ch.handover." + (o.value === "retry" ? "retry" : o.value === "later" ? "later" : o.value === "stop" ? "stop" : "manual")));
  window.TadamooHandover = { question: f => handoverQuestion(f || {}), label: handoverLabel };                         // the Required actions tab draws it too
  /* a limit of TaDaMoo the model met: the limit, the other way when there is one, and the choice; each answer has its own words */
  function limitQuestion(f) {
    const bare = s => String(s || "").replace(/\.+$/, ""), what = bare(f.what) + (f.tool ? " (" + f.tool + ")" : "");
    if (f.step === "meanwhile") return T("ch.limit.meanwhile", what, bare(f.alternative));          // its development is asked for: this request, until the tool is there
    if (f.step === "idea") return [T("ch.limit.idea", what), ...(f.why ? [T("ch.limit.idea.why", bare(f.why))] : []), T("ch.limit.idea.ask")].join(" ");      // proposed by the model itself: studied only with a yes
    return [...(f.step === "again" ? [T("ch.limit.again", f.since_choice || 0)] : []), T("ch.q.self_limit", T("ls.limits.kind." + f.limit), what), ...(f.alternative ? [T("ch.limit.alt", bare(f.alternative))] : []), T("ch.limit.ask")].join(" ");      // "again": it kept coming back after "the other way"
  }
  const limitLabel = (o, f) => ((f || {}).step === "idea" ? T(o.value === "develop" ? "ch.limit.idea.yes" : "ch.limit.idea.no") :
    o.value === "develop" ? T("ch.limit.develop") : o.value === "other" ? T("ch.limit.other") : o.value === "confirm" ? T("ch.limit.yes") : T("ch.limit.wait"));
  window.TadamooLimit = { question: f => limitQuestion(f || {}), label: limitLabel };                                   // the Required actions tab draws it too
  // "install:2" or "install:2:scripts": the button names the candidate (from the question's facts) and says when its scripts may run
  const capLabel = (o, f) => {
    if (!o.value.startsWith("install:")) return o.value === "cancel" ? T("ch.cap.no") : o.value.startsWith("other:") ? T("ch.cap.said", o.value.slice(6)) : T("ch.cap.other");
    const [n, how] = o.value.slice(8).split(":"), c = ((f && f.candidates) || [])[Number(n) - 1];
    return T("ch.cap.install", c ? `${n} · ${c.name}` : n) + (how === "scripts" ? T("ch.cap.scripts") : "");
  };
  const capNote = (pre, n) => { const t = T(pre + n.code, ...(n.args || [])); return t === pre + n.code ? n.text : t; };
  function capCandidates(f) {                                                  // the facts of each candidate, as text lines: the source's words are never markup
    const ul = mk("ul", "acap-list");
    (f.candidates || []).forEach((c, i) => {
      const li = mk("li", "acap");
      li.append(mk("b", "", T("ch.cap.line", i + 1, c.name, T("cp.kind." + c.kind), c.source, c.version, c.score)));
      if (c.below_min) li.append(mk("span", "acap-low", " " + T("ch.cap.below", f.min_score)));
      if (c.facts.length) li.append(mk("div", "", c.facts.map(x => capNote("ch.cap.f.", x)).join(" \u00b7 ")));
      if (c.description) li.append(mk("div", "aask-h", c.description));
      c.warnings.forEach(w => li.append(mk("div", "acap-warn", T("ch.cap.warn", capNote("ch.cap.w.", w)))));
      li.append(mk("div", "aask-h", T("ch.cap.runs", c.command)));
      if (c.keys.length) li.append(mk("div", "aask-h", T("ch.cap.keys", c.keys.join(", "))));
      ul.append(li);
    });
    (f.notes || []).forEach(n => ul.append(mk("li", "aask-h", n)));
    return ul;
  }
  window.TadamooCap = { candidates: capCandidates, label: capLabel, question: f => T("ch.q.capability_choice", (f || {}).need || "") };   // the Required actions tab draws them too
  const optLabel = (b, o) => (b.kind === "capability_choice" ? capLabel(o, b.facts) : b.kind === "self_limit" ? limitLabel(o, b.facts) : b.kind === "llm_handover" ? handoverLabel(o, b.facts) : b.kind === "browser_person" ? T(o.value === "done" ? "ch.person.done" : "ch.person.cannot") : b.kind === "parked_question" ? (o.label || String(o.value || "").replace(/^other:/, "")) : b.mode === "confirm" && (b.instructions || b.hook) && o.label ? o.label : b.mode === "confirm" ? (o.value === "always" ? T("ch.always", o.rule || "") : o.value === "chat" ? T("ch.chat", o.rule || "") : o.value === "two_off" ? T("ch.twooff") : T(o.value === "confirm" ? (b.kind === "permission" && !b.own_code ? "ch.once" : "ch.yes") : "ch.no")) : o.label);

  /* the sentence of their own for a question left for the person: sent after "other:" */
  function parkedOther(b) {
    const say = mk("div", "aask-b"), input = mk("input"), go = btn(T("ch.cap.send"), "primary", () => { if (input.value.trim()) answer(b, "other:" + input.value.trim().slice(0, 500)); });
    input.type = "text"; input.maxLength = 500; input.placeholder = T("ch.ask.other.ph"); input.setAttribute("aria-label", T("ch.ask.other.ph"));
    input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go.click(); } };
    say.append(input, go);
    return say;
  }

  function makeBlock(b) {
    if (b.t === "reasoning") {
      const d = mk("details", "think"); d.hidden = true;
      d.append(Object.assign(mk("summary"), {}), mk("div", "think-b"));
      d.querySelector("summary").append(mk("span", "think-t"));
      d.querySelector(".think-b").tabIndex = 0; d.querySelector(".think-b").setAttribute("role", "region"); d.querySelector(".think-b").setAttribute("aria-label", T("ch.reasoning"));
      d.append(mk("div", "think-end", "")); d.querySelector(".think-end").append(copyButton(() => b.s || ""));
      const wrap = mk("div", "ablock"); wrap.append(d); window.chatUi.watchThink(wrap); return wrap;
    }
    if (b.t === "text") return mk("div", "answer");
    if (b.t === "tool") {
      const d = mk("details", "atool"), s = mk("summary"), a = mk("pre", "atool-a"), o = mk("pre", "atool-o");
      s.append(mk("span", "atool-d"), mk("span", "atool-n"), mk("span", "atool-s"));
      d.append(s, a, o); return d;
    }
    if (b.t === "job") {
      const d = mk("details", "atool ajob"), s = mk("summary"), o = mk("pre", "atool-o ajob-o");
      s.append(mk("span", "ajob-dot"), mk("span", "atool-n"), mk("span", "atool-d"), mk("span", "atool-s"));
      d.append(s, o); d.open = true; return d;
    }
    if (b.t === "opt") {
      const d = mk("details", "atool aopt"), sum = mk("summary"), body = mk("pre", "atool-o");
      sum.append(mk("span", "atool-d")); d.append(sum, body); return d;
    }
    if (b.t === "ask") return mk("div", "aask");
    if (b.t === "blocked") return mk("div", "ablocked");
    return mk("div", "anote");
  }
  /* where a web tool got its information, for the buttons that open it: the page a tool read, and the addresses of a search's results */
  function sourcesOf(b) {
    if (b.name !== "search_web" && b.name !== "browse_url") return [];
    const found = [], add = u => {
      try {
        const x = new URL(u);
        if ((x.protocol === "https:" || x.protocol === "http:") && !x.username && !x.password && !found.some(f => f.url === x.href)) found.push({ url: x.href, host: x.hostname.replace(/^www\./, "") });
      } catch (e) { /* not an address */ }
    };
    if (b.args && typeof b.args.url === "string") add(b.args.url);
    if (b.name === "search_web") (String(b.output || "").match(/https?:\/\/[^\s"'<>\\)\]]+/g) || []).forEach(u => add(u.replace(/[.,;:!?]+$/, "")));
    return found.slice(0, 6);
  }
  function paintBlock(b, el, item) {
    if (b.t === "reasoning") { window.chatUi.paintThink(el, { reasoning: b.s, text: b.over || item.done ? "x" : "" }, !(b.over || item.done)); el.hidden = !b.s; return; }
    if (b.t === "text") { window.chatUi.renderMarkdown(el, b.s); return; }
    if (b.t === "note") { el.textContent = b.s; el.hidden = !!b.gone; if (b.wait) el.setAttribute("role", "status"); return; }
    if (b.t === "opt") {                                                        // what the model read instead of the person's message, closed until asked for
      el.querySelector(".atool-d").textContent = T("ch.opt.title");
      el.title = T("ch.opt.tip");
      el.querySelector("pre").textContent = b.text;
      let act = el.querySelector(".aopt-act");
      if (!act && b.original) {
        act = btn(T("ch.opt.original"), "ghost aopt-act", () => sendOriginal(b.original, act));
        act.title = T("ch.opt.original.tip");
        el.append(act);
      }
      return;
    }
    if (b.t === "job") {                                                          // the output of a background command as it is written; each command has a colour of its own
      el.dataset.c = String(b.n % JOB_COLOURS);
      el.dataset.s = b.state === "running" ? "running" : b.state === "finished" && !b.code ? "ok" : "failed";
      el.querySelector(".atool-n").textContent = b.id;
      el.querySelector(".atool-d").textContent = b.command;
      el.querySelector(".atool-s").textContent = " · " + T("ch.job." + b.state) + (b.code !== undefined && b.state !== "running" ? ` (${b.code})` : "");
      const out = el.querySelector(".ajob-o"), stick = out.scrollTop + out.clientHeight >= out.scrollHeight - 8;
      out.replaceChildren(...b.segs.map(g => { const sp = mk("span", g.err ? "ajob-err" : ""); sp.textContent = g.text; return sp; }));
      out.hidden = !b.segs.length;
      if (stick) out.scrollTop = out.scrollHeight;
      return;
    }
    if (b.t === "tool") {
      el.dataset.s = b.status;
      const said = explainOf(b.description), head = el.querySelector(".atool-d");
      head.textContent = actionText(b); head.title = said ? T("ch.explain.said", said) : "";
      el.querySelector(".atool-n").textContent = b.name;
      el.querySelector(".atool-s").textContent = " · " + T("ch.tool." + b.status);
      el.querySelector(".atool-a").textContent = JSON.stringify(b.args, null, 1);
      el.querySelector(".atool-o").textContent = b.output;
      el.querySelector(".atool-o").hidden = !b.output;
      const made = /^\[file:([a-f0-9]{12}):([^\]]{1,120})\]/.exec(b.output || "");          // written by the tool, never by the model's own text
      let save = el.querySelector(".asave");
      const wrote = ["write_file", "edit_file"].includes(b.name) && b.status === "ok" && b.args && typeof b.args.path === "string" ? b.args.path : "";   // a file it wrote or edited can be saved too
      if (wrote && !save) { const leaf = wrote.split(/[\\/]/).pop(); save = btn(T("ch.out.save", leaf), "ghost asave", () => saveWorkspace(wrote, leaf, save)); el.querySelector("summary").after(save); }
      if (made && !save) { save = btn(T("ch.out.save", made[2]), "primary asave", () => saveOutput(made[1], made[2], save)); el.querySelector("summary").after(save); }
      let chip = el.querySelector(".chip");
      const pid = b.name.startsWith("plan_") ? planIdOf(b) : "";
      if (pid && !chip) { chip = btn(T("ch.plan.open"), "ghost chip", () => openPlan(pid)); el.querySelector("summary").after(chip); }
      const sources = sourcesOf(b);
      let row = el.querySelector(".asrc");
      if (sources.length && !row) { row = mk("div", "asrc"); el.querySelector("summary").after(row); }
      if (row) row.replaceChildren(...sources.map(s => window.chatUi.sourceLink(s.url, s.host)));
      if (b.app && window.mcpApps) window.mcpApps.paint(el, b, sid);
      return;
    }
    if (b.t === "ask" && b.kind === "questions") {                            // the card of questions: choices, a row of their own, free text, yes/no
      const prompt = $("#prompt"), free = !prompt || !prompt.value.trim() || document.activeElement === prompt;
      window.AskCard.draw(el, b, { T, answered: b.answered !== null, focusFirst: b.fresh && free && !document.hidden, send: (value, how) => answerCard(b, value, how),
        chat: quoted => { if (prompt && !prompt.value.trim()) window.chatUi.setPrompt(quoted); else if (prompt) prompt.focus(); } });
      b.fresh = false;
      return;
    }
    if (b.t === "ask" && b.kind === "code") {                                  // a second-factor code: typed here, it goes to the tool and nowhere else
      el.dataset.mode = b.mode;
      const done = b.answered !== null;
      const input = mk("input"); input.type = "password"; input.autocomplete = "one-time-code"; input.inputMode = "numeric"; input.maxLength = 32;
      input.setAttribute("aria-label", T("ch.code.label")); input.disabled = done;
      const go = btn(T("ch.code.send"), "primary", () => { if (input.value.trim()) answer(b, input.value.trim()); }); go.disabled = done;
      input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go.click(); } };
      const row = mk("div", "aask-b"); row.append(input, go);
      el.replaceChildren(mk("p", "aask-q", askQuestion(b)), row);
      if (done) el.append(mk("p", "aask-h", T("ch.code.sent")));
      return;
    }
    if (b.t === "ask" && b.kind === "mcp_elicitation") {                      // a tool server stops to ask for a few values: typed here, sent to that server only
      el.dataset.mode = b.mode;
      const done = b.answered !== null;
      if (el.dataset.built && !done) return;                                  // the person is typing: the form is not drawn again
      el.dataset.built = "1";
      const f = b.facts || {}, form = mk("div", "aask-f"), fields = [], row = mk("div", "aask-b"), note = mk("p", "aask-h"), prefix = "elicit:";
      (f.fields || []).forEach((fd, i) => {
        const id = `mcpf-${b.id}-${i}`, wrap = mk("div", "aask-field"), label = mk("label", "", fd.title + (fd.required ? " *" : ""));
        let input;
        label.htmlFor = id;
        if (fd.type === "choice") {
          input = mk("select");
          if (!fd.required) input.append(mk("option", "", ""));
          (fd.options || []).forEach(o => { const op = mk("option", "", String(o)); op.value = String(o); input.append(op); });
        } else {
          input = mk("input");
          input.type = fd.type === "boolean" ? "checkbox" : fd.type === "string" ? "text" : "number";
          if (fd.type === "number") input.step = "any";
          if (fd.type === "boolean") input.checked = fd.default === true;
          else if (fd.default !== undefined) input.value = String(fd.default);
        }
        input.id = id; input.disabled = done; input.required = !!fd.required;
        wrap.append(label, input);
        if (fd.description) wrap.append(mk("div", "aask-h", fd.description));
        form.append(wrap);
        fields.push([fd, input]);
      });
      const valueOf = ([fd, input]) => {
        if (fd.type === "boolean") return input.checked;
        if (input.value === "") return undefined;
        if (fd.type === "integer" || fd.type === "number") return Number(input.value);
        if (fd.type === "choice") return (fd.options || []).find(o => String(o) === input.value);
        return input.value;
      };
      const send = btn(T("ch.mcp.send"), "primary", () => {
        const content = {};
        for (const pair of fields) {
          const v = valueOf(pair);
          if (v !== undefined) content[pair[0].name] = v;
          else if (pair[0].required) { note.textContent = T("ch.mcp.need", pair[0].title); pair[1].focus(); return; }
        }
        const text = prefix + JSON.stringify(content);
        if (text.length > prefix.length + 500) { note.textContent = T("ch.mcp.toolong"); return; }
        answer(b, text);
      });
      send.disabled = done;
      row.setAttribute("role", "group"); row.setAttribute("aria-label", T("ch.answers"));
      row.append(send);
      (b.options || []).forEach(o => {
        const x = btn(T(o.value === "decline" ? "ch.mcp.decline" : "ch.mcp.cancel"), "", () => answer(b, o.value));
        x.disabled = done;
        if (done && b.answered === o.value) x.classList.add("picked");
        row.append(x);
      });
      el.replaceChildren(mk("p", "aask-q", askQuestion(b)), mk("blockquote", "aask-quote", f.message || ""), mk("p", "aask-h", T("ch.mcp.warn")), form, row, note);
      if (done) {
        const sent = String(b.answered).startsWith(prefix);
        el.append(mk("p", "aask-h", sent ? T("ch.mcp.sent") : T("ch.answered", T(b.answered === "decline" ? "ch.mcp.decline" : "ch.mcp.cancel"))));
      }
      return;
    }
    if (b.t === "ask" && b.kind === "capability_choice") {                    // the candidates found online: one button each, or a sentence after Other
      el.dataset.mode = b.mode;
      const done = b.answered !== null, row = mk("div", "aask-b"), say = mk("div", "aask-b"), input = mk("input");
      const go = btn(T("ch.cap.send"), "primary", () => { if (input.value.trim()) answer(b, "other:" + input.value.trim().slice(0, 500)); });
      row.setAttribute("role", "group"); row.setAttribute("aria-label", T("ch.answers"));
      input.type = "text"; input.maxLength = 500; input.placeholder = T("ch.cap.say"); input.setAttribute("aria-label", T("ch.cap.say"));
      input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go.click(); } };
      say.append(input, go); say.hidden = true;
      (b.options || []).forEach(o => {
        const x = btn(capLabel(o, b.facts), o.value.startsWith("install:") ? "primary" : "", () => { if (o.value === "other") { say.hidden = false; input.focus(); } else answer(b, o.value); });
        x.disabled = input.disabled = go.disabled = done;
        if (done && (b.answered === o.value || (o.value === "other" && String(b.answered).startsWith("other:")))) x.classList.add("picked");
        row.append(x);
      });
      el.replaceChildren(mk("p", "aask-q", askQuestion(b)), capCandidates(b.facts || {}), row, say);
      if (done) el.append(mk("p", "aask-h", T("ch.answered", capLabel({ value: String(b.answered) }, b.facts))));
      return;
    }
    if (b.t === "ask") {
      el.dataset.mode = b.mode;
      const q = mk("p", "aask-q", askQuestion(b)), row = mk("div", "aask-b");
      row.setAttribute("role", "group"); row.setAttribute("aria-label", T("ch.answers"));
      const done = b.answered !== null;
      (b.options || []).forEach(o => {
        const x = btn(optLabel(b, o), o.value === "confirm" ? "primary" : "", () => answer(b, o.value));
        x.disabled = done;
        if (done && b.answered === o.value) x.classList.add("picked");
        row.append(x);
      });
      el.replaceChildren(q, ...(b.explain ? [mk("p", "aask-h", T("ch.explain.said", b.explain))] : []), row);
      if (b.pending && !done) el.append(mk("p", "aask-h", T("ch.pending.h", b.source && b.source.named ? T("ch.pending.src." + b.source.named) : "")));
      if (b.kind === "parked_question" && !done) el.append(parkedOther(b));
      if (done) el.append(mk("p", "aask-h", T("ch.answered", optLabel(b, (b.options || []).find(o => o.value === b.answered) || { label: b.answered, value: b.answered }))));
      return;
    }
    if (b.t === "blocked") {
      const t = T("ch.blocked." + b.reason); const known = t !== "ch.blocked." + b.reason;
      el.replaceChildren(mk("b", "", known ? t : T("ch.blocked.other")), mk("p", "", b.detail || ""));
      const row = mk("div", "aask-b");
      row.append(btn(T("ch.resume"), "primary", () => control("resume")), btn(T("ch.close"), "", () => control("close")));
      if (!b.options.length) row.hidden = true;
      el.append(row);
    }
  }
  const answerText = it => it.blocks.filter(x => x.t === "text").map(x => x.s).join("\n\n");
  /* the line under an answer that the output limit cut and the model is being asked to go on: "(1 of 2)" */
  function paintCont(it) {
    const on = !it.done && !!it.contNote;
    if (!it.contEl && !on) return;
    if (!it.contEl) { it.contEl = mk("div", "astop"); it.contEl.setAttribute("role", "status"); it.body.after(it.contEl); }
    it.contEl.hidden = !on;
    if (on) it.contEl.textContent = T("ch.ev.answer_truncated", it.contNote.n, it.contNote.of);
  }
  /* why an answer ended when it did not simply finish: out of steps (with a button to go on), out of budget, or repeating itself */
  function paintStop(it) {
    const kind = it.done ? (it.cut && !["max_turns", "budget", "loop"].includes(it.stop) ? "length" : it.stop) : "";   // an answer the output limit ended is cut, whatever else ended the run
    if (!["max_turns", "budget", "loop", "length"].includes(kind)) return;
    if (!it.stopEl) {
      const steps = it.steps > 0 ? it.steps : (rec && rec.max_turns > 0 ? rec.max_turns : "?");
      it.stopEl = mk("div", "astop"); it.stopEl.setAttribute("role", "status");
      it.stopEl.append(mk("span", "", kind === "max_turns" ? T("ch.stop.max_turns", steps) : T("ch.stop." + kind)));
      if (kind === "max_turns") {
        it.goEl = btn(T("ch.continue"), "primary", () => send(T("ch.continue.text")));
        it.stopEl.append(it.goEl, mk("span", "aask-h", T("ch.stop.max_turns.h")));
      } else if (kind === "length") {
        it.goEl = btn(T("ch.continue"), "primary", () => send(T("ch.continue.cut.text")));
        it.stopEl.append(it.goEl, mk("span", "aask-h", T("ch.stop.length.h")));
      }
      it.body.after(it.stopEl);
    }
    if (it.goEl) it.goEl.hidden = busyNow || items.slice(items.indexOf(it) + 1).some(x => x.kind === "user");    // only the latest answer can be continued
  }
  function confirmDrop(turn) {
    const dlg = mk("dialog", "rg-dlg");
    const go = btn(T("ch.drop.go"), "rg-warn", () => { dlg.close(); tell("drop", turn); });
    dlg.append(mk("h3", "rg-h2", T("ch.drop.confirm.title")), mk("p", "rg-help", T("ch.drop.confirm.help")),
      go, btn(T("rg.cancel"), "", () => dlg.close()));
    dlg.addEventListener("close", () => dlg.remove());
    document.body.append(dlg);
    dlg.showModal();
  }
  function paintNote(it) {
    const row = mk("div", "arow"), body = mk("span");
    row.append(window.chatUi.stamp(it.ts), body);
    it.el.replaceChildren(row);
    if (it.build) { body.append(it.build()); return; }
    body.append(mk("span", "", it.s));
    if (it.route && it.how === "queue" && !it.over) {                         // a request that waits: it can be made urgent, or taken out of the queue (asked first: there is no undo)
      const drop = btn("", "ghost", () => confirmDrop(it.route));
      drop.append(icon(CLOSE_ICON));
      drop.title = T("ch.drop");
      drop.setAttribute("aria-label", T("ch.drop"));
      body.append(btn(T("ch.promote"), "ghost", () => tell("promote", it.route)), drop);
    }
  }
  async function tell(what, turn) {
    const r = await api("POST", `/${sid}/${what}`, { turn });
    if (!r.ok) status(errText(r));
  }
  function paintPeer(it) {
    const name = (it.who && it.who.name) || "", folder = (it.who && it.who.folder) || "";
    const label = it.dir === "in" ? T("pr.from", name) : it.dir === "out" ? T("pr.to", name) : T("pr.stop");
    const el = mk("article", `cmsg peer peer-${it.dir}`), head = mk("div", "peer-head"), when = it.ts ? new Date(it.ts * 1000).toLocaleString(LANG, { dateStyle: "short", timeStyle: "short" }) : "";
    el.setAttribute("role", "group"); el.setAttribute("aria-label", label);
    head.append(mk("b", "peer-who", label));
    if (it.dir !== "stop" && it.sort) head.append(mk("span", "peer-kind", T("pr.kind." + it.sort)));
    if (folder) head.append(mk("span", "peer-folder", folder));
    if (when) head.append(mk("span", "peer-when", when));
    el.append(head);
    const body = it.dir === "stop" ? (it.reason === "expired" ? T("pr.expired", name, String(it.text || "").slice(0, 120)) : it.reason === "failed" ? it.text : T("pr.brake." + it.reason, name)) : it.text;
    el.append(mk("div", "peer-body", body));
    return el;
  }
  document.addEventListener('tadamoo:display', () => {
    if (rec && rec.inference) { const r = chatSettings.read(); rec.inference = { ...rec.inference, show_reasoning: r.show_reasoning, show_tooling: r.show_tooling }; }
    window.chatDisplay.reset(); render();
  });
  function render() {
    empty.hidden = items.length > 0;
    items.forEach(it => {
      if (it.kind === "peer") {
        if (!it.el) { it.el = paintPeer(it); box.insertBefore(it.el, null); }
        return;
      }
      if (it.kind === "note") {
        if (!it.el) { it.el = mk("div", "anote cmsg"); box.insertBefore(it.el, null); it.dirty = true; }
        if (it.dirty) { paintNote(it); it.dirty = false; }
        return;
      }
      if (!it.el) {
        it.el = mk("article", `cmsg ${it.kind}`);
        if (it.kind === "user") {
          const bubble = mk("div", "bubble"), row = mk("div", "arow");
          if (it.files && it.files.length) bubble.append(mk("div", "achips", it.files.map(f => f.name).join(" · ")));
          bubble.append(mk("div", "", it.text));
          if (it.mentions && it.mentions.length) bubble.append(mk("div", "achips", it.mentions.map(m => "@" + m.name).join(" · ")));          // the conversations it names
          row.append(window.chatUi.stamp(it.ts), bubble);
          it.el.append(row);
          it.row = row;
          const acts = mk("div", "aacts");
          acts.append(copyButton(() => it.text || ""), backButton(it), skillButton(it));
          it.el.append(acts);
        }
        else { it.body = mk("div", "ablocks"); it.metaEl = mk("div", "meta"); it.el.append(it.body, it.metaEl); }
        box.insertBefore(it.el, null);
      }
      if (it.kind !== "assistant") return;
      if (it.done && !it.actsEl) {                                              // at the end of an answer: copy it, or go on from there in a conversation of its own
        it.actsEl = mk("div", "aacts aend");
        const branchBtn = btn(T("ch.branch.from"), "ghost abranch", async () => {
          if (busyNow || state === "busy" || state === "asking") { status(T("ch.back.busy")); return; }
          const turn = items.slice(0, items.indexOf(it)).filter(x => x.kind === "user").length;
          if (turn) await branch(turn);
        });
        branchBtn.title = T("ch.branch.from.tip");
        branchBtn.prepend(icon(BRANCH_ICON));
        const save = btn(T("sf.btn"), "ghost savefile", () => {
          const text = answerText(it);
          if (text && window.TadamooSave) window.TadamooSave.message(save, { text, time: it.ts || 0, turn: items.indexOf(it) + 1 });     // only on the person's click
        });
        save.title = T("sf.tip");
        it.actsEl.append(copyButton(() => answerText(it)), save, branchBtn);
        it.el.append(it.actsEl);
        document.dispatchEvent(new CustomEvent("tadamoo:answer", { detail: { text: answerText(it), live: !!it.live, session: sid } }));       // the voice reads it when it is asked to
        if (window.langCheck) {                                                 // check the grammar of the answer in a language with a model; offered after a translation
          const requestOf = () => { for (let k = items.indexOf(it) - 1; k >= 0; k--) if (items[k].kind === "user") return items[k].text || ""; return ""; };
          window.langCheck.mount(it.actsEl, { answer: () => answerText(it), request: requestOf, offer: !!it.live });
        }
      }
      it.blocks.forEach(b => {
        if (!b.el) { b.el = makeBlock(b); b.row = mk("div", "arow"); b.row.append(window.chatUi.stamp(b.ts), b.el); window.chatDisplay.place(it, b); b.dirty = true; }
        if (b.dirty || b.t === "reasoning" || b.t === "text") { paintBlock(b, b.el, it); b.dirty = false; }
        b.row.hidden = b.el.hidden;                                           // a reasoning box with nothing in it shows no time either
      });
      window.chatDisplay.paint(it, T, rec && rec.inference ? { reasoning: window.chatDisplay.modeFor(rec.inference.show_reasoning), tooling: window.chatDisplay.modeFor(rec.inference.show_tooling) } : undefined);
      it.metaEl.textContent = it.meta;
      paintCont(it);
      paintStop(it);
    });
    if (chipsEl) box.append(chipsEl);                                          // the chips stay below the last answer
    scrollDown();
    setControls();
  }

  /* ---- going back: the conversation returns to just after one of the person's requests (what came later is taken off, a copy is kept) ---- */
  function backButton(it) {
    let step = 0, timer = 0, note = null;                  // 0 at rest, 1 asked once, 2 the actions that stay done were shown
    const reset = () => { step = 0; clearTimeout(timer); b.textContent = T("ch.back"); if (note) { note.remove(); note = null; } };
    const arm = (text, ms) => { clearTimeout(timer); b.textContent = text; timer = setTimeout(reset, ms); };
    const b = btn(T("ch.back"), "ghost aback", async () => {
      if (busyNow || state === "busy" || state === "asking") { status(T("ch.back.busy")); return; }
      const turn = items.filter(x => x.kind === "user").indexOf(it) + 1;
      if (step === 0) { step = 1; arm(T("ch.back.sure"), 5000); return; }
      if (step === 1) {                                     // what came after is looked at first: an action that cannot be undone is named
        const seen = await api("GET", `/${sid}/back-impact?turn=${turn}`);
        if (seen.ok && seen.json.needs_yes) {
          const stays = seen.json.not_undone, ul = mk("ul", "astays-l");
          stays.forEach(a => ul.append(mk("li", "", a.effect === "unknown" ? `${a.what} (${T("ch.back.unknown")})` : a.what)));
          note = mk("div", "astays"); note.setAttribute("role", "alert");
          note.append(mk("b", "", T("ch.back.stays", stays.length)), ul);
          b.after(note); step = 2; arm(T("ch.back.stays.go", stays.length), 20000);
          return;
        }
      }
      const accept = step === 2;
      reset();
      const r = await api("POST", `/${sid}/back`, { turn, ...(accept ? { accept_irreversible: true } : {}) });
      if (!r.ok) { status(errText(r)); return; }
      const keep = sid; await openSession(keep); status(T("ch.back.done"));
    });
    b.setAttribute("aria-label", T("ch.back.n", it.text.slice(0, 60)));
    return b;
  }

  /* ---- making a skill from requests: "Make a skill" on a request puts a box beside each request up to it, the person checks the ones that
     belong to the task, and pskills.js goes on from there; /start-learn-skill and /stop-learn-skill mark the first and the last request ---- */
  function requestsOf() { return items.filter(x => x.kind === "user"); }
  const GAP_S = 30 * 60;
  function suggested(end) {                                     // back from the request pressed, while the requests follow each other closely
    const users = requestsOf(), out = [end];
    for (let n = end - 1; n >= 1 && out.length < 10; n--) {
      const before = users[n - 1], after = users[n];
      if (before.ts && after.ts && after.ts - before.ts > GAP_S) break;
      out.push(n);
    }
    return out;
  }
  function paintPick() {
    requestsOf().forEach((it, i) => {
      const n = i + 1, want = !!pick && n <= pick.end && !!it.row;
      if (want && !it.box) {
        const cb = mk("input", "askill-box"); cb.type = "checkbox";
        cb.setAttribute("aria-label", T("psk.sel.check", n));
        cb.onchange = () => { if (!pick) return; if (cb.checked) pick.picked.add(n); else pick.picked.delete(n); paintPick(); };
        it.row.prepend(cb); it.box = cb;
      }
      if (!want && it.box) { it.box.remove(); it.box = null; }
      if (it.box) it.box.checked = pick.picked.has(n);
    });
    bar.hidden = !pick;
    if (pick) $("#pskill-bar-text").textContent = T("psk.sel.bar", [...pick.picked].sort((a, b) => a - b).join(", ") || "-", pick.end);
  }
  function startPick(end, picked) {
    if (!sid || !window.pskills) return;
    pick = { end, picked: new Set(picked || suggested(end)) };
    paintPick();
    bar.scrollIntoView({ block: "nearest" });
  }
  $("#pskill-cancel").onclick = () => { pick = null; paintPick(); };
  $("#pskill-go").onclick = () => {
    if (!pick || !pick.picked.size) { status(T("psk.sel.none")); return; }
    const turns = [...pick.picked].sort((a, b) => a - b);
    pick = null; paintPick();
    window.pskills.make(sid, turns);
  };
  function scriptHint(d) {                                                       // a note with the button that opens "Make a skill" on the request just done
    const span = mk("span", "", T("ch.hint.script", d.count, d.steps_avg));
    const b = btn(T("psk.make.btn"), "ghost askill", () => startPick(requestsOf().length));
    b.title = T("psk.make.btn.title");
    const wrap = mk("span");
    wrap.append(span, " ", b);
    return wrap;
  }
  function skillButton(it) {
    const b = btn(T("psk.make.btn"), "ghost aback askill", () => startPick(requestsOf().indexOf(it) + 1));
    b.title = T("psk.make.btn.title");
    b.setAttribute("aria-label", `${T("psk.make.btn")}: ${it.text.slice(0, 60)}`);
    return b;
  }
  function paintLearn() {
    badge.hidden = !learn;
    if (learn) badge.textContent = T("psk.learn.on", learn.from);
  }
  const skills = {
    startLearn() { learn = { from: requestsOf().length + 1 }; paintLearn(); note(T("psk.learn.started")); },
    stopLearn() {
      if (!learn) { note(T("psk.learn.none")); return; }
      const end = requestsOf().length, from = learn.from;
      learn = null; paintLearn();
      if (end < from || !sid) { note(T("psk.learn.empty")); return; }
      startPick(end, Array.from({ length: end - from + 1 }, (_, k) => from + k));
    },
    learning: () => !!learn,
  };

  /* ---- files to attach: uploaded to this conversation as they are picked ---- */
  let pend = [];                                      // [{id, name, family, size} | {name, uploading, pct}]
  const sizeText = n => n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1e3)) + " kB";
  function drawPend() {
    const row = $("#aatt");
    row.hidden = !pend.length || !active();
    row.replaceChildren(...pend.map((f, k) => {
      const d = mk("div", "aatt-i"); d.setAttribute("role", "listitem");
      d.append(mk("span", "aatt-n", f.name), mk("span", "dim", f.uploading ? `${f.pct || 0}%` : f.error ? f.error : `${T("ch.fam." + f.family)} · ${sizeText(f.size)}`));
      const rm = btn(T("ch.att.remove"), "ghost", async () => {
        if (f.id) await api2("POST", `${sid}/${f.id}/remove`);
        pend.splice(pend.indexOf(f), 1); drawPend(); $("#prompt").focus();
      });
      rm.setAttribute("aria-label", T("ch.att.remove.n", f.name));
      d.append(rm); return d;
    }));
    setControls();
  }
  const api2 = async (method, path) => { try { const r = await fetch("api/attachments/" + path, { method, headers: { ...authHeaders(), "Content-Type": "application/json" }, body: method === "POST" ? "{}" : undefined }); return r.ok; } catch (e) { return false; } };
  function upload(file) {
    return new Promise(resolve => {
      const f = { name: file.name || T("ch.att.pasted"), uploading: true, pct: 0 };
      pend.push(f); drawPend();
      const x = new XMLHttpRequest();
      x.open("POST", `api/attachments?session=${encodeURIComponent(sid)}&name=${encodeURIComponent(f.name)}`);
      const h = authHeaders(); Object.keys(h).forEach(k => x.setRequestHeader(k, h[k]));
      x.upload.onprogress = e => { if (e.lengthComputable) { f.pct = Math.round(100 * e.loaded / e.total); drawPend(); } };
      x.onload = () => {
        let j = {}; try { j = JSON.parse(x.responseText); } catch (e) { /* no body */ }
        if (x.status === 200 && j.attachment) Object.assign(f, j.attachment, { uploading: false });
        else { f.uploading = false; f.error = (j.error && j.error.message) || `HTTP ${x.status}`; setTimeout(() => { pend = pend.filter(p => p !== f); drawPend(); }, 4000); }
        drawPend(); resolve();
      };
      x.onerror = () => { f.uploading = false; f.error = T("ch.att.fail"); drawPend(); setTimeout(() => { pend = pend.filter(p => p !== f); drawPend(); }, 4000); resolve(); };
      x.send(file);
    });
  }
  async function attachFiles(files) {
    if (!files.length || !(await ensure())) return;
    for (const f of files) await upload(f);
  }
  document.getElementById("attach").addEventListener("click", e => { if (active()) { e.preventDefault(); e.stopImmediatePropagation(); $("#afile").click(); } }, true);
  $("#afile").onchange = e => { attachFiles([...e.target.files]); e.target.value = ""; };
  /* a directory: its files are attached one by one, named by their path inside it; the folders of tools and history are left out, and so is what is past the limit */
  const DIR_SKIP = /(^|\/)(\.git|node_modules|__pycache__|\.venv|venv)\//, DIR_MAX = 100;
  async function attachDir(files) {
    const all = files.filter(f => !DIR_SKIP.test(f.webkitRelativePath || f.name)), use = all.slice(0, DIR_MAX);
    if (!use.length) { status(T("ch.attdir.none")); return; }
    if (!(await ensure())) return;
    for (const f of use) await upload(new File([f], (f.webkitRelativePath || f.name), { type: f.type }));
    const left = files.length - use.length;
    if (left > 0) status(T("ch.attdir.cut", use.length, left, DIR_MAX));
  }
  $("#attach-dir").addEventListener("click", () => { if (active()) $("#adir").click(); });
  $("#knowledge-attach").addEventListener("click", () => { if (active() && window.KnowledgeAttach) window.KnowledgeAttach.open(window.agentChat); });
  $("#adir").onchange = e => { attachDir([...e.target.files]); e.target.value = ""; };
  // what is dropped on the prompt (dropfiles.js) comes here: the files, and the files of a folder named by their path inside it
  window.agentAttach = { files: attachFiles, dir: attachDir };

  /* ---- a file the agent made: a button to save it where the person chooses ---- */
  async function saveOutput(id, name, button) {
    button.disabled = true;
    try {
      const r = await fetch(`api/outputs/${encodeURIComponent(sid)}/${encodeURIComponent(id)}`, { headers: authHeaders() });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      await saveBlob(await r.blob(), name);
    } catch (e) { if (!(e && e.name === "AbortError")) status(T("ch.out.fail", name)); }
    button.disabled = false;
  }
  /* a file of the conversation's folder: the button of a link the agent wrote, or of a file it wrote or edited */
  async function saveWorkspace(path, name, button) {
    if (button) button.disabled = true;
    try {
      const r = await fetch(`api/agent/sessions/${encodeURIComponent(sid)}/file?path=${encodeURIComponent(path)}`, { headers: authHeaders() });
      if (!r.ok) {
        let why = ""; try { why = ((await r.json()).error || {}).message || ""; } catch (e) { /* no body */ }
        throw new Error(why || `HTTP ${r.status}`);
      }
      await saveBlob(await r.blob(), name || path.split(/[\\/]/).pop());
    } catch (e) { if (!(e && e.name === "AbortError")) status(T("ch.out.fail", name || path) + (e && e.message ? ` (${e.message})` : "")); }
    if (button) button.disabled = false;
  }
  /* every button a link to a file became, in any answer, saves through the same two functions */
  box.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest("button.afile");
    if (!b || !sid) return;
    const save = () => (b.dataset.kind === "file" ? saveOutput(b.dataset.id, b.dataset.name, b) : saveWorkspace(b.dataset.path, b.dataset.name, b));
    const name = b.dataset.name || (b.dataset.path || "").split(/[\/]/).pop();
    if (window.mdExport && window.mdExport.isMarkdown(name)) {                // a Markdown file: only it, only the converted one, or both
      window.mdExport.ask({ name, original: save, converted: (mode, format) => saveConverted(b, name, mode, format), fail: () => status(T("ch.out.fail", name)) });
      return;
    }
    save();
  });
  /* the Markdown file as Word, PDF ... (and with it, in a zip), made by the server with no model */
  async function saveConverted(b, name, mode, format) {
    const q = `format=${encodeURIComponent(format)}&mode=${encodeURIComponent(mode)}&lang=${encodeURIComponent(LANG)}`;
    const url = b.dataset.kind === "file" ? `api/outputs/${encodeURIComponent(sid)}/${encodeURIComponent(b.dataset.id)}/convert?${q}`
      : `api/agent/sessions/${encodeURIComponent(sid)}/file-convert?path=${encodeURIComponent(b.dataset.path)}&${q}`;
    b.disabled = true;
    try {
      const r = await fetch(url, { headers: authHeaders() });
      if (!r.ok) {
        let why = ""; try { why = ((await r.json()).error || {}).message || ""; } catch (e) { /* no body */ }
        throw new Error(why || `HTTP ${r.status}`);
      }
      const given = r.headers.get("X-Tadamoo-Filename");
      await saveBlob(await r.blob(), given ? decodeURIComponent(given) : name);
    } catch (e) { if (!(e && e.name === "AbortError")) status(T("ch.out.fail", name) + (e && e.message ? ` (${e.message})` : "")); }
    b.disabled = false;
  }
  async function saveBlob(blob, name) {
    try {
      const app = window.chrome && window.chrome.webview;
      if (app) {                                              // the desktop app opens "Save as" itself and says how it ended
        const ended = new Promise(done => {
          const timer = setTimeout(() => { app.removeEventListener("message", on); done("failed"); }, 600000);
          const on = e => {
            const m = e.data || {};
            if (m.type !== "download" || m.name !== name) return;
            clearTimeout(timer); app.removeEventListener("message", on); done(m.state);
          };
          app.addEventListener("message", on);
        });
        const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click(); a.remove();
        const state = await ended;
        setTimeout(() => URL.revokeObjectURL(a.href), 30000);
        if (state === "completed") status(T("ch.out.saved", name)); else if (state !== "cancelled") status(T("ch.out.fail", name));
      } else if (window.showSaveFilePicker) {                 // the system's "Save as" window, with the file's own name
        const h = await window.showSaveFilePicker({ suggestedName: name });
        const w = await h.createWritable(); await w.write(blob); await w.close();
        status(T("ch.out.saved", name));
      } else {
        const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 30000);
        status(T("ch.out.saved", name));
      }
    } catch (e) { if (!(e && e.name === "AbortError")) status(T("ch.out.fail", name)); }
  }

  /* ---- what a new conversation may do without asking: the Chat's level, kept by the server (api/permission-level), and the rules that let
     a kind of command run. The browser keeps the level only to paint it before the server answers; a conversation may be lowered, never raised
     above it. ---- */
  const PERM_KEY = "tadamoo.chat.perm", ALLOW_KEY = "tadamoo.chat.allow";
  const permRadios = [...document.querySelectorAll('input[name="cs-perm"]')], allowBox = $("#cs-allow"), autoRisk = $("#cs-auto-risk");
  const LEVELS = ["plan", "read_only", "default", "auto"];                     // from the least to the most the agent does without asking
  let chatLevel = LEVELS.includes(load(PERM_KEY, "")) ? load(PERM_KEY, "") : "default";
  const permMode = () => chatLevel;
  const withinChat = m => LEVELS.indexOf(m) <= LEVELS.indexOf(chatLevel);
  const PERM_CYCLE = ["default", "plan", "read_only", "auto"];                // the order Shift+Tab goes through
  const permNow = () => (active() && sid && rec && rec.mode) ? rec.mode : chatLevel;
  async function levelCall(method, body) {
    try {
      const r = await fetch("api/permission-level", { method, cache: "no-store",
        headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
      let j = {};
      try { j = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, json: j };
    } catch (e) { return { ok: false, status: 0, json: {} }; }
  }
  const permNote = text => { const n = $("#cs-perm-note"); if (n) { n.textContent = text; n.hidden = !text; } };
  function tookLevel(level) { chatLevel = level; keep(PERM_KEY, level); paintPerm(); paintChip(); }
  async function loadLevel() {
    const r = await levelCall("GET");
    if (!r.ok) { permNote(T("lvl.e.load", errText(r))); return; }
    const cached = load(PERM_KEY, "");
    if (!r.json.set.chat && LEVELS.includes(cached) && cached !== r.json.levels.chat) {     // a level this browser kept before the server had one
      const w = await levelCall("POST", { channel: "chat", level: cached });
      if (w.ok) return tookLevel(w.json.level);
    }
    tookLevel(r.json.levels.chat);
  }
  document.addEventListener("tadamoo:permission-level", loadLevel);            // changed in Settings > Permissions
  async function setChatLevel(m) {
    const r = await levelCall("POST", { channel: "chat", level: m });
    if (!r.ok) { permNote(T("lvl.e.save", errText(r))); paintPerm(); return false; }
    permNote("");
    tookLevel(r.json.level);
    return true;
  }
  const chip = $("#mode-chip");
  function paintChip() {
    const on = active() && mode !== "ask";                                    // a conversation without tools has no mode to show
    chip.hidden = !on;
    if (!on) return;
    const m = permNow();
    chip.dataset.mode = m;
    chip.replaceChildren(mk("span", "mc-hint", T("ch.chip.hint")), mk("b", "mc-mode", T("ag.mode." + m)));
    chip.setAttribute("aria-label", T("ch.chip", T("ag.mode." + m)));
    chip.title = T("ag.mode." + m + ".d");
  }
  window.tadamooAutoMode = () => permNow() === "auto";                         // the risk questions of other settings answer yes by themselves while this is on
  async function setPerm(m) {                                                // false when the server did not take it
    if (sid) {
      if (!withinChat(m)) { status(T("lvl.above", T("ag.mode." + chatLevel))); return false; }
      const r = await api("POST", `/${sid}/mode`, { mode: m });
      if (!r.ok) { status(errText(r)); return false; }
      rec = r.json.session;
    } else if (!(await setChatLevel(m))) return false;
    paintChip();
    return true;
  }
  async function cyclePerm() {
    const cycle = sid ? PERM_CYCLE.filter(withinChat) : PERM_CYCLE;           // in a conversation: only the levels at or below the Chat's
    const at = cycle.indexOf(permNow());
    const next = cycle[(at + 1) % cycle.length];
    if (await setPerm(next)) status(T("ch.mode.now", T("ag.mode." + next)));
  }
  chip.onclick = () => { cyclePerm(); $("#prompt").focus(); };
  const effortSel = $("#effort");
  const effortName = level => { const o = [...effortSel.options].find(x => x.value === (level || "")); return o ? o.text : String(level); };
  effortSel.addEventListener("change", () => { if (active() && sid) api("POST", `/${sid}/effort`, { level: effortSel.value }); });
  function paintPerm() {
    const m = chatLevel;
    permRadios.forEach(r => { r.checked = r.value === m; });
    autoRisk.replaceChildren(...(m === "auto" ? [riskLabel(T("ag.auto.risk"))] : []));
  }
  allowBox.value = load(ALLOW_KEY, "");
  allowBox.oninput = () => keep(ALLOW_KEY, allowBox.value);
  permRadios.forEach(r => r.addEventListener("change", () => { if (r.checked) setChatLevel(r.value); }));
  paintPerm();
  loadLevel();
  const allowRules = () => allowBox.value.split("\n").map(s => s.trim()).filter(Boolean);

  /* ---- the conversation's own copy of the folder: what it changed waits here until the person applies it ---- */
  const copyBar = $("#acopy"), copyText = $("#acopy-text"), copyOpen = $("#acopy-open"), copyPanel = $("#acopy-panel");
  /* pictures and charts: each is switched on by its own box and asked for at a level; they apply to the next new conversation */
  const VIS_KEY = "tadamoo.visuals";
  const vis = { imgOn: $("#cs-img-on"), imgLevel: $("#cs-img-level"), chartOn: $("#cs-chart-on"), chartLevel: $("#cs-chart-level") };
  (() => {
    let saved = {};
    try { saved = JSON.parse(load(VIS_KEY, "{}")) || {}; } catch (e) { saved = {}; }
    vis.imgOn.checked = !!saved.imgOn; vis.chartOn.checked = !!saved.chartOn;
    if (saved.imgLevel) vis.imgLevel.value = saved.imgLevel;
    if (saved.chartLevel) vis.chartLevel.value = saved.chartLevel;
    const store = () => keep(VIS_KEY, JSON.stringify({ imgOn: vis.imgOn.checked, imgLevel: vis.imgLevel.value, chartOn: vis.chartOn.checked, chartLevel: vis.chartLevel.value }));
    const sync = () => { vis.imgLevel.disabled = !vis.imgOn.checked; vis.chartLevel.disabled = !vis.chartOn.checked; store(); };
    Object.values(vis).forEach(e => e.addEventListener("change", sync));
    sync();
  })();
  const visuals = () => ({ images: vis.imgOn.checked ? vis.imgLevel.value : "", charts: vis.chartOn.checked ? vis.chartLevel.value : "" });
  /* a change of the boxes reaches the open conversation at once; one that is not open takes them when it starts */
  let visTimer = 0;
  function visFromConversation() {                                     // the boxes show what the open conversation has, so one change never overwrites the other kind
    if (!rec) return;
    vis.imgOn.checked = !!rec.images; vis.chartOn.checked = !!rec.charts;
    if (rec.images) vis.imgLevel.value = rec.images;
    if (rec.charts) vis.chartLevel.value = rec.charts;
    vis.imgLevel.disabled = !vis.imgOn.checked; vis.chartLevel.disabled = !vis.chartOn.checked;
  }
  Object.values(vis).forEach(e => e.addEventListener("change", () => {
    clearTimeout(visTimer);
    visTimer = setTimeout(async () => {
      if (!active() || !sid || !rec) return;
      const now = visuals();
      if (now.images === (rec.images || "") && now.charts === (rec.charts || "")) return;
      const r = await api("POST", `/${sid}/visuals`, now);
      if (r.ok) { rec = r.json.session; paintVisNow(); } else status(errText(r));
    }, 400);
  }));
  const copyMode = () => "auto";                              // the page does not offer a choice: a copy is made only when the server finds another conversation in the same git folder
  let copyShown = false;
  const kindText = s => T("wc." + (["added", "deleted"].includes(s) ? s : "modified"));
  function paintCopy() {
    const on = active() && !!(rec && rec.worktree);
    copyBar.hidden = !on;
    copyText.textContent = on ? T("wc.in.copy") : "";
    copyOpen.hidden = !on;
    if (!on) { copyPanel.hidden = true; copyShown = false; return; }
    copyOpen.textContent = T(copyShown ? "wc.hide" : "wc.review");
    copyOpen.setAttribute("aria-expanded", String(copyShown));
    copyPanel.hidden = !copyShown;
  }
  async function loadCopy(message) {
    if (!sid || !rec || !rec.worktree) return;
    const r = await api("GET", `/${sid}/copy`);
    copyPanel.replaceChildren();
    if (!r.ok) { copyPanel.append(mk("p", "acopy-msg", T("wc.fail", errText(r)))); return; }
    const changes = r.json.changes || [];
    copyOpen.textContent = T(copyShown ? "wc.hide" : "wc.review.n", changes.length);
    if (!changes.length) copyPanel.append(mk("p", "acopy-msg", T("wc.none")));
    const ul = mk("ul", "acopy-files");
    for (const c of changes) {
      const li = mk("li", "acopy-file"), label = mk("label"), cb = mk("input");
      cb.type = "checkbox"; cb.checked = true; cb.value = c.path;
      label.append(cb, mk("span", "", c.path));
      const shown = mk("pre", "acopy-diff"); shown.hidden = true;
      const more = btn(T("wc.show"), "ghost", async () => {
        if (shown.hidden && !shown.textContent) {
          const d = await api("GET", `/${sid}/copy/diff?path=${encodeURIComponent(c.path)}`);
          shown.textContent = d.ok ? (d.json.diff || "") : T("wc.fail", errText(d));
        }
        shown.hidden = !shown.hidden;
        more.textContent = T(shown.hidden ? "wc.show" : "wc.hide.one");
      });
      li.append(label, mk("span", "acopy-kind", kindText(c.status)), more, shown);
      ul.append(li);
    }
    copyPanel.append(ul);
    if (changes.length) {
      const acts = mk("div", "acopy-actions");
      acts.append(btn(T("wc.apply.sel"), "primary", () => applyCopy(false)), btn(T("wc.apply.all"), "", () => applyCopy(true)));
      copyPanel.append(acts);
    }
    const drop = btn(T("wc.discard"), "ghost", () => discardCopy(drop));
    copyPanel.append(drop);
    copyPanel.append(mk("p", "acopy-msg", message || (changes.length ? T("wc.kept") : "")));
    copyPanel.lastChild.setAttribute("role", "status");
  }
  async function applyCopy(all) {
    const paths = all ? null : [...copyPanel.querySelectorAll('.acopy-file input[type="checkbox"]:checked')].map(i => i.value);
    if (!all && !paths.length) { loadCopy(T("wc.pick")); return; }
    const r = await api("POST", `/${sid}/copy/apply`, paths ? { paths } : {});
    if (!r.ok) { loadCopy(r.status === 409 && r.json.error && r.json.error.code === "busy" ? T("wc.busy") : T("wc.fail", errText(r))); return; }
    rec = r.json.session || rec;
    loadCopy(T("wc.applied", (r.json.applied || []).join(", ") || "-"));
  }
  let armed = 0;
  async function discardCopy(button) {
    if (!armed) {                                              // a second press within a few seconds: no dialog to answer, nothing lost by a stray tap
      button.textContent = T("wc.discard.again"); status(T("wc.discard.sure"));
      armed = setTimeout(() => { armed = 0; if (button.isConnected) button.textContent = T("wc.discard"); }, 6000);
      return;
    }
    clearTimeout(armed); armed = 0;
    const r = await api("POST", `/${sid}/copy/discard`, {});
    if (!r.ok) { loadCopy(r.status === 409 ? T("wc.busy") : T("wc.fail", errText(r))); return; }
    rec = r.json.session; copyShown = false; paintCopy(); status(T("wc.discarded")); await refreshList();
  }
  copyOpen.onclick = () => { copyShown = !copyShown; paintCopy(); if (copyShown) loadCopy(); };

  /* ---- talking to the conversation ---- */
  async function ensure() {
    if (sid) return true;
    if (inAgent() && !curPath() && !(await addFolder())) { status(T("ag.noproject")); return false; }
    if (volatileNext === null) { const v = await askKeep(); if (v === null) return false; volatileNext = v; }      // permanent or volatile: asked for every new conversation
    const r = await api("POST", "", { ...(volatileNext ? { volatile: true, window: WIN } : {}), ...(inAgent() ? { workspace: curPath(), ...(window.codingUi ? { role: window.codingUi.role() } : {}) } : { folder_id: curFolderId() }), mode: permMode(), allow: allowRules(), ask_only: mode === "ask", inference: chatSettings.read(), worktree: copyMode(), ...visuals(), ...(window.personaUi && window.personaUi.pending() ? { persona: window.personaUi.pending() } : {}), ...(window.councilUi && window.councilUi.pending() ? { council: true } : {}), ...(window.privacy && window.privacy.pending() ? { private: true } : {}) });
    if (!r.ok) { status(errText(r)); if (r.json.error && r.json.error.code === "level_above_channel") loadLevel(); return false; }
    sid = r.json.session.id; rec = r.json.session; keep(lastKey(), sid); after = 0; conversationChanged(true);
    await refreshList();
    if (volatileNext) status(T("ch.keep.now"));
    return true;
  }
  async function send(text) {
    if (!text) return;
    if (!(await ensure())) { window.chatUi.setPrompt(text); return; }
    if (pend.some(f => f.uploading)) { status(T("ch.att.wait")); window.chatUi.setPrompt(text); return; }
    const files = pend.filter(f => f.id);
    const mentions = window.mentionUi ? window.mentionUi.collect(text) : [];                 // the conversations the message names (the "@" picker); only carried along
    const r = await api("POST", `/${sid}/send`, { text, ...(files.length ? { attachments: files.map(f => f.id) } : {}), ...(mentions.length ? { mentions } : {}) });
    if (!r.ok) { status(errText(r)); window.chatUi.setPrompt(text); return; }
    if (window.mentionUi) window.mentionUi.clear();
    document.dispatchEvent(new CustomEvent("tadamoo:sent", { detail: { text } }));
    clearChips();
    pend = []; drawPend();
    state = "busy"; busyNow = true; status(T("ch.working")); setControls(); poll(true);
  }
  /* "Send my original instead": the person's own text goes as a new message that is not rewritten */
  /* a message an MCP app asks the page to add to the conversation (ui/message): it is the person's own conversation, so it is sent as theirs, to the conversation the app belongs to */
  async function sendFromApp(text, owner) {
    if (!text || !sid || owner !== sid) return false;
    const r = await api("POST", `/${sid}/send`, { text });
    if (!r.ok) { status(errText(r)); return false; }
    document.dispatchEvent(new CustomEvent("tadamoo:sent", { detail: { text } }));
    clearChips();
    state = "busy"; busyNow = true; status(T("ch.working")); setControls(); poll(true);
    return true;
  }
  async function sendOriginal(text, button) {
    if (!text || !sid || busyNow || state === "busy" || state === "asking") { status(T("ch.back.busy")); return; }
    const r = await api("POST", `/${sid}/send`, { text, optimize: false });
    if (!r.ok) { status(errText(r)); return; }
    if (button) button.disabled = true;
    document.dispatchEvent(new CustomEvent("tadamoo:sent", { detail: { text } }));
    clearChips();
    state = "busy"; busyNow = true; status(T("ch.working")); setControls(); poll(true);
  }
  /* a card of questions: the answer goes to the server as ids and typed text; the server checks it and puts it in words for the agent */
  async function answerCard(b, value, how) {
    const r = await api("POST", `/${sid}/answer`, { ask: b.id, value });
    if (!r.ok) { status(errText(r)); return; }
    b.answered = how; b.status = how; b.dirty = true;
    state = "busy"; busyNow = true;
    render(); poll(true);
  }
  async function answer(b, value) {
    const r = await api("POST", `/${sid}/answer`, { ask: b.id, value });
    if (!r.ok) { status(errText(r)); return; }
    b.answered = b.kind === "code" ? "-" : value; b.dirty = true; if (!b.pending) state = "busy"; render(); poll(true);
  }
  async function control(what) {
    const r = await api("POST", `/${sid}/${what}`, {});
    if (!r.ok) { status(errText(r)); return; }
    if (what === "close") { newChat(); refreshList(); } else { state = "busy"; busyNow = true; poll(true); }
  }
  async function stop() {
    if (!sid) return;
    const r = await api("POST", `/${sid}/cancel`, {});
    if (!r.ok) status(errText(r)); else status(T("ch.stopping"));
  }

  /* ---- following the conversation ---- */
  function syncRecord() {
    busyNow = state === "busy" || state === "starting" || state === "asking";
    setControls();
  }
  let pollRun = null;
  function poll(now) { pollRun = pollRun || window.singleFlight(pollOnce); return pollRun(now); }          // two reads from the same point would show an event twice
  async function pollOnce(now) {
    clearTimeout(timer);
    if (!active() || !sid || document.hidden || !document.getElementById("view-chat") || document.getElementById("view-chat").hidden) {
      if (active()) timer = setTimeout(() => poll(), SLOW_MS);
      return;
    }
    const mine = sid;
    const r = await api("GET", `/${sid}/events?after=${after}`);
    if (mine !== sid) { timer = setTimeout(() => poll(), FAST_MS); return; }
    if (r.ok) {
      const before = state;
      r.json.events.forEach(apply);
      after = r.json.next; state = r.json.state;
      syncRecord();
      if (r.json.events.length || before !== state) render();
      if (before !== state && (state === "idle" || state === "dormant")) { status(T("ch.done")); refreshList(); }
    } else if (r.status === 404) { newChat(); }
    timer = setTimeout(() => poll(), busyNow ? FAST_MS : SLOW_MS);
  }
  /* the same page serves two tabs: the conversation held with no folder, and the conversations of the folders added */
  $("#tasks-open").addEventListener("click", () => { if (sid && window.tasksUi) window.tasksUi.showSession(sid); });                // only the tasks this conversation carries
  const chgSide = $("#chg-side"), chgOpen = $("#chg-open");
  function showChanges(on) { chgSide.hidden = !on; chgOpen.setAttribute("aria-expanded", String(on)); }
  chgOpen.onclick = () => showChanges(chgSide.hidden);
  $("#chg-close").onclick = () => showChanges(false);
  $("#cv-addfolder").onclick = () => { addFolder(); };
  $("#cv-folder-add").onclick = () => { addChatFolder(); };
  $("#cv-folder-name").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); addChatFolder(); } });
  function paintContext() {
    const agent = inAgent();
    $("#achat-empty").querySelector("b").textContent = T(agent ? "ag.empty.t" : "ch.empty.t");
    $("#achat-empty").querySelector("span").textContent = T(agent ? "ag.empty.b" : "ch.empty.b");
    if (!agent) showChanges(false);
  }
  async function enterContext() {
    const agent = inAgent(), ctx = ctxName();
    if (ctx === lastCtx) return;
    lastCtx = ctx;
    const kept = Object.fromEntries(Object.entries(LAST_KEYS).map(([k, key]) => [k, load(key, "")]));
    forget();                                                                    // what is open belongs to the tab it was opened in
    Object.entries(kept).forEach(([k, v]) => keep(LAST_KEYS[k], v));           // each tab goes back to its own last conversation
    if (agent || inVoice()) mode = "agent";
    else { mode = load(MODE_KEY, "agent"); if (!MODES.includes(mode)) mode = "agent"; }
    modeSel.value = mode;
    paintContext();
    await window.agentProjects.load();
    projects = window.agentProjects.list();
    await window.chatFolders.load();
    folders = window.chatFolders.list();
    await refreshList();
    applyMode();
    const last = load(lastKey(), "");
    if (active() && last && known.some(x => x.id === last && inContext(x))) openSession(last);
  }
  window.agentProjects.onChange(list => { projects = list; paintList(); setControls(); });
  window.chatFolders.onChange(list => { folders = list; paintList(); setControls(); });
  document.addEventListener("tadamoo:view", e => { if (e.detail === "chat" || e.detail === "agent" || e.detail === "voicechat") { enterContext().then(() => { refreshList(); poll(true); }); } });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(true); });

  /* ---- what the slash commands (slash.js) use ---- */
  const answersOf = () => items.filter(it => it.kind === "assistant").map(it => it.blocks.filter(b => b.t === "text").map(b => b.s).join("\n\n")).filter(Boolean);
  function note(plain, build) {                                              // in the conversation; in the model-only chat, on the status line
    if (!active()) { status(plain); return; }
    noteItem({ s: plain, ...(build ? { build } : {}) }); render();
  }
  async function transcript() {
    if (!sid) return "";
    const h = await api("GET", `/${sid}/history`);
    if (!h.ok) { status(errText(h)); return ""; }
    return (h.json.messages || []).map(m => {
      if (m.role === "user") return `${T("ch.you")}: ${typeof m.content === "string" ? m.content : ""}`;
      if (m.role === "assistant") return [m.content ? `${T("ch.agent")}: ${m.content}` : "", ...(m.tool_calls || []).map(tc => `[${(tc.function || {}).name}] ${(tc.function || {}).arguments || ""}`)].filter(Boolean).join("\n");
      return m.role === "tool" ? `  -> ${String(m.content || "").slice(0, SHOWN_OUTPUT)}` : "";
    }).filter(Boolean).join("\n\n");
  }
  async function runOnServer(name, args) {                                  // the process answers with a `command` event, which slash.js draws
    if (!(await ensure())) return false;
    const r = await api("POST", `/${sid}/command`, { name, args });
    if (!r.ok) { status(errText(r)); return false; }
    poll(true);
    return true;
  }
  async function setKnowledge(action, name) {                               // attach | detach | clear an archive of this conversation; what the server decided
    if (!(await ensure())) return null;
    const r = await api("POST", `/${sid}/knowledge`, { [action]: action === "clear" ? true : name });
    if (!r.ok) { status(errText(r)); return null; }
    rec = r.json.session;
    return { ...r.json.result, ids: rec.knowledge || [] };
  }
  async function rename(title) {
    if (!sid) return false;
    const r = await api("POST", `/${sid}/rename`, { title });
    if (!r.ok) { status(errText(r)); return false; }
    rec = r.json.session; await refreshList();
    return true;
  }
  /* the conversation as plain data for export.js: each request, and for each answer its reasoning, actions and text, in the order they happened */
  function snapshot() {
    const out = [];
    items.forEach((it, n) => {
      if (it.kind === "user") { out.push({ kind: "prompt", text: it.text || "", time: it.ts || 0, attachments: (it.files || []).map(f => f.name) }); return; }
      if (it.kind !== "assistant") return;
      it.blocks.forEach(b => {
        const time = b.ts || 0;
        if (b.t === "reasoning" && b.s) out.push({ kind: "reasoning", turn: n, text: b.s, time });
        else if (b.t === "text" && b.s) out.push({ kind: "answer", turn: n, text: b.s, time });
        else if (b.t === "tool") out.push({ kind: "action", turn: n, name: b.name, description: b.description || b.desc || "", arguments: b.args, result: b.output || "", status: b.status, sources: sourcesOf(b), time });
      });
    });
    const listed = known.find(s => s.id === sid) || {};
    return { title: (rec && rec.title) || listed.title || "", session: sid, items: out };
  }
  /* a new conversation in a folder, started with this message (the Tasks tab's "Resume in chat"): the Agentic coding tab for a project's folder, the Chat tab for the Chat's own */
  async function startWith(workspace, text) {
    const known = projects.some(x => sameDir(x.path, workspace)), here = defaultWs && sameDir(workspace, defaultWs);
    if (!known && !here) return false;
    keep(LAST_KEYS[known ? "agent" : "chat"], "");                              // the page then opens no earlier conversation of its own
    if (mode !== "agent") { mode = "agent"; keep(MODE_KEY, mode); modeSel.value = "agent"; }
    view(known ? "agent" : "chat");
    await new Promise(r => setTimeout(r, 350));
    if (known) setProject(workspace);
    forget(); status(T("ch.new")); setControls(); paintList();
    await send(text);
    return true;
  }
  window.agentChat = { apply: e => { apply(e); render(); }, sendFromApp, startWith, record: () => rec, folder: curPath, busy: () => busyNow, skills, snapshot, refresh: () => poll(true), active, send, stop, newChat, current: () => sid, ensure, note, runOnServer, knowledge: setKnowledge, knowledgeIds: () => (rec && rec.knowledge) || [], rename, transcript, saveBlob, answers: answersOf,
    perm: { now: permNow, set: setPerm, cycle: cyclePerm, available: () => active() && mode !== "ask", modes: PERM_CYCLE },
    sessions: () => {                                      // /resume: the conversations of the folder open in Agentic coding (newest use first), or every one when it has none
      const open = known.filter(s => s.state !== "closed" && inContext(s)), here = inAgent() && curPath() ? open.filter(s => sameDir(s.workspace, curPath())) : [];
      return (here.length ? here : open).map(s => ({ id: s.id, label: `${s.title || s.id} \u00B7 ${T("ch.state." + s.state)}` }));
    }, open: openSession, branch, hasCopy: () => !!(rec && rec.worktree),
    toggleCopy: () => copyOpen.click() };
  document.addEventListener("tadamoo:open-session", async e => {      // the tree of branches opens a conversation here
    const id = e.detail && e.detail.id;
    if (!id) return;
    await refreshList();
    const there = known.find(x => x.id === id);
    const target = there ? viewOf(there) : viewOn === "voicechat" || viewOn === "agent" ? viewOn : "chat";   // its own tab, also when asked from another one (Required actions)
    if (viewOn !== target) { view(target); await enterContext(); }
    if (mode === "direct") { mode = "agent"; modeSel.value = mode; keep(MODE_KEY, mode); applyMode(); }
    await openSession(id);
  });
  window.chatUi.agentActive = active;
  window.chatUi.sessionId = () => sid;

  [box, $("#acopy"), convs].forEach(root => applyT(root));
  convs.setAttribute("aria-label", T("cv.title"));   // the static texts, in the page's language
  (async () => {
    await window.agentProjects.load();
    projects = window.agentProjects.list();
    await window.chatFolders.load();
    folders = window.chatFolders.list();
    await refreshList();
    $("#attach").dataset.can = $("#attach").hidden ? "" : "1";
    if (supported === false) { modeSel.querySelectorAll("option").forEach(o => { if (o.value !== "direct") o.disabled = true; }); modeSel.value = "direct"; }
    lastCtx = ctxName();
    if (lastCtx !== "chat") { mode = "agent"; modeSel.value = mode; }
    paintContext();
    applyMode();
    const last = load(lastKey(), "");
    if (active() && last && known.some(s => s.id === last && inContext(s))) openSession(last);
  })();
})();

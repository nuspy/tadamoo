"use strict";
/* Chat: streams from this server's /v1/chat/completions. Replies are rendered from escaped text, so the model's
   output can never inject markup. The conversation is kept in this browser's localStorage when it allows it, and its words are handed to the server's
   index of earlier conversations (POST /api/past/chat) so that other conversations can find them. */
(() => {
  const STORE = "tadamoo.chat", EFFORT = "tadamoo.effort", IMAGE_MAX = 12 << 20, VIDEO_MAX = 64 << 20;
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const load = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } };
  const keep = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } };

  /* Copy to the clipboard. A page served over plain http from another host (the phone's browser, a remote PC) has no navigator.clipboard,
     and a browser may refuse it: the hidden-textarea way then copies the text from the click. Shared with the Agent chat. */
  async function copyText(text) {
    try { if (navigator.clipboard) { await navigator.clipboard.writeText(text); return true; } } catch (e) { /* refused here: the old way */ }
    const t = document.createElement("textarea"), was = document.activeElement;
    t.value = text; t.style.position = "fixed"; t.style.opacity = "0"; document.body.append(t); t.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    t.remove();
    if (was && was.focus) try { was.focus(); } catch (e) { /* the element is gone */ }
    return ok;
  }
  window.TadamooCopy = copyText;

  let messages = load(STORE, []);
  if (!Array.isArray(messages)) messages = [];
  let attachments = [];                        // [{name, url, kind: "image" | "video"}]
  let busy = null;                             // {controller, msg, el}
  let images = false, videos = false, model = "";

  const msgs = $("#msgs"), prompt = $("#prompt"), effort = $("#effort");
  effort.value = load(EFFORT, "") || "";
  effort.onchange = () => keep(EFFORT, effort.value);

  /* ---- Markdown: escape first, then format a small, safe subset ---- */
  /* a small button after a source: the page opens in the system's browser (the app hands a new window to it), never in the app */
  const sourceButton = url => {
    const t = esc(T("src.open"));
    return `<a class="srcbtn" href="${url}" target="_blank" rel="noopener noreferrer" title="${t}" aria-label="${t}">${esc(T("src.btn"))} ↗</a>`;
  };
  function sourceLink(url, label) {                     // the same button, built as elements
    const a = document.createElement("a");
    a.className = "srcbtn"; a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    a.title = T("src.open"); a.setAttribute("aria-label", `${T("src.open")}: ${label || url}`);
    a.textContent = `${label || T("src.btn")} ↗`;
    return a;
  }
  function addressButtons(s) {                          // an address written in the text gets one too; a link already made does not get two
    let inLink = false;
    return s.split(/(<[^>]+>)/).map(part => {
      if (part.startsWith("<")) { if (/^<a[\s>]/i.test(part)) inLink = true; else if (/^<\/a>/i.test(part)) inLink = false; return part; }
      if (inLink) return part;
      return part.replace(/https?:\/\/[^\s<>"]+/g, m => {
        const tail = (m.match(/(?:[.,;:!?)\]]|&quot;|&#39;|&gt;|&lt;)+$/) || [""])[0], url = m.slice(0, m.length - tail.length);
        return url.length > 8 ? url + sourceButton(url) + tail : m;
      });
    }).join("");
  }
  function inline(s) {
    const codes = [];
    s = s.replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
    if (window.NetAddr) s = window.NetAddr.fix(s);                       // for a person on another device: an address of this machine in the text becomes the address they reach it at
    s = esc(s)
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\n]+)\*(?![*\w])/g, "$1<em>$2</em>")
      // a picture is made before a link is: `![caption](...)` holds a link inside it
      .replace(/!\[([^\]\n]*)\]\(tadamoo-file:([a-f0-9]{12})\)/g, (_, alt, id) =>
        `<span class="afig"><img class="aimg" data-fid="${id}" alt="${alt}" hidden><span class="afigc">${alt}</span></span>`)
      .replace(/!\[([^\]\n]*)\]\(tadamoo-path:([^)\s<>]{1,400})\)/g, (_, alt, path) =>
        `<span class="afig"><img class="aimg" data-path="${path}" alt="${alt}" hidden><span class="afigc">${alt}</span></span>`)
      .replace(/!\[([^\]\n]*)\]\((data:image\/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+\/=]{16,3000000})\)/g, (_, alt, url) =>
        `<span class="afig"><img class="aimg" src="${url}" alt="${alt}"><span class="afigc">${alt}</span></span>`)
      .replace(/\[([^\]\n]+)\]\(tadamoo-path:([^)\s<>]{1,400}\.(?:png|jpe?g|gif|webp|svg))\)/gi, (_, name, path) =>   // a link to a picture shows it and keeps the button that saves it
        `<span class="afig"><img class="aimg" data-path="${path}" alt="${name}" hidden></span>`
        + `<button type="button" class="afile" data-kind="path" data-path="${path}" data-name="${name}" title="${esc(T("ch.out.save", name))}">\u2193 ${name}</button>`)
      .replace(/\[([^\]\n]+)\]\((?:tadamoo-)?file:([a-f0-9]{12})(?::[^)\s]*)?\)/g, (_, name, id) =>      // also the form of the [file:ID:name] label, which a model sometimes copies
        `<button type="button" class="afile" data-kind="file" data-id="${id}" data-name="${name}" title="${esc(T("ch.out.save", name))}">\u2193 ${name}</button>`)
      .replace(/\[([^\]\n]+)\]\(tadamoo-path:([^)\s<>]{1,400})\)/g, (_, name, path) =>
        `<button type="button" class="afile" data-kind="path" data-path="${path}" data-name="${name}" title="${esc(T("ch.out.save", name))}">\u2193 ${name}</button>`)
      .replace(/!(\[[^\]\n]*\]\(https?:)/g, "$1")                      // a picture at an address is not hotlinked: it stays a link
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^)\s"'<>]+)\)/g, (_, text, url) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>${sourceButton(url)}`);
    s = addressButtons(s);
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${esc(codes[+i])}</code>`);
  }
  function blocks(text) {
    const out = [], lines = text.split("\n");
    let para = [], list = null;
    const flushPara = () => { if (para.length) out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; };
    const flushList = () => { if (list) out.push(`<${list.tag}>${list.items.map(i => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`); list = null; };
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      let m;
      if (!l.trim()) { flushPara(); flushList(); continue; }
      if ((m = l.match(/^(#{1,6})\s+(.*)$/))) { flushPara(); flushList(); const h = m[1].length <= 2 ? "h3" : "h4"; out.push(`<${h}>${inline(m[2])}</${h}>`); continue; }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flushPara(); flushList(); out.push("<hr>"); continue; }
      if ((m = l.match(/^>\s?(.*)$/))) { flushPara(); flushList(); out.push(`<blockquote>${inline(m[1])}</blockquote>`); continue; }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
        flushPara(); flushList();
        const cells = row => row.trim().replace(/^\||\|$/g, "").split("|").map(c => inline(c.trim()));
        let html = `<div class="mdt"><table><thead><tr>${cells(l).map(c => `<th>${c}</th>`).join("")}</tr></thead><tbody>`;
        i += 2;
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) html += `<tr>${cells(lines[i++]).map(c => `<td>${c}</td>`).join("")}</tr>`;
        i--;
        out.push(html + "</tbody></table></div>");
        continue;
      }
      if ((m = l.match(/^\s*(?:[-*+]|(\d+)[.)])\s+(.*)$/))) {
        flushPara();
        const tag = m[1] ? "ol" : "ul";
        if (!list || list.tag !== tag) { flushList(); list = { tag, items: [] }; }
        list.items.push(m[2]);
        continue;
      }
      if (list && /^\s{2,}\S/.test(l)) { list.items[list.items.length - 1] += " " + l.trim(); continue; }
      flushList();
      para.push(l);
    }
    flushPara(); flushList();
    return out.join("");
  }
  function markdown(text) {
    let html = "", rest = text;
    for (;;) {
      const m = rest.match(/(^|\n)```([^\n`]*)\n/);
      if (!m) { html += blocks(rest); break; }
      html += blocks(rest.slice(0, m.index));
      rest = rest.slice(m.index + m[0].length);
      const end = rest.match(/(^|\n)```[ \t]*(\n|$)/);
      const code = end ? rest.slice(0, end.index) : rest;              // no closing fence yet: still streaming
      const lang = m[2].trim();
      const shown = `<div class="code"><span class="lang">${esc(lang || "code")}</span><pre tabindex="0"><code>${esc(code)}</code></pre></div>`;
      // a diagram is drawn once its block is closed; until then (and if it cannot be drawn) its source is what shows
      html += lang.toLowerCase() === "mermaid" ? `<div class="diagram" data-src="${esc(code)}" data-ready="${end ? 1 : 0}">${shown}</div>` : shown;
      if (!end) break;
      rest = rest.slice(end.index + end[0].length);
    }
    return html;
  }

  /* ---- messages ---- */
  /* the time of a message, in a small column on its left: the hour in bold and the date under it (empty when it is not known) */
  function stamp(seconds) {
    const el = document.createElement("span"); el.className = "cts";
    if (!(seconds > 0)) return el;
    const d = new Date(seconds * 1000), loc = LANG === "it" ? "it-IT" : "en-GB";
    const hour = document.createElement("b"); hour.textContent = d.toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" });
    const day = document.createElement("span"); day.textContent = d.toLocaleDateString(loc, { day: "2-digit", month: "2-digit", year: "numeric" });
    el.title = d.toLocaleString(loc, { weekday: "long", year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", timeZoneName: "short" });
    el.append(hour, day);
    return el;
  }
  function msgEl(m, i) {
    const el = document.createElement("article");
    el.className = `cmsg ${m.role}${m.outside ? " outside" : ""}`;
    el.dataset.i = i;
    if (m.outside) {
      const o = document.createElement("div"); o.className = "outside-l"; o.textContent = T("outside"); el.append(o);
    }
    if (m.role === "summary") {
      const d = document.createElement("details"); d.className = "compacted";
      const s = document.createElement("summary"); s.textContent = T("compact.title", (m.originals || []).length);
      const body = document.createElement("div"); body.className = "answer"; body.innerHTML = markdown(m.text || "");
      const orig = document.createElement("details"); orig.className = "orig";
      const os = document.createElement("summary"); os.textContent = T("compact.show");
      const list = document.createElement("div"); list.className = "orig-list";
      (m.originals || []).forEach(o => {
        const p = document.createElement("div"); p.className = `orig-m ${o.role}`;
        const who = document.createElement("b"); who.textContent = o.role === "user" ? "You" : o.role === "summary" ? "Summary" : "Model";
        const t = document.createElement("div"); t.textContent = o.text || "";
        p.append(who, t); list.append(p);
      });
      orig.append(os, list);
      const undo = document.createElement("button"); undo.type = "button"; undo.className = "btn ghost undo"; undo.textContent = T("compact.undo");
      d.append(s, body, orig, undo);
      el.append(d);
      return el;
    }
    if (m.role === "user") {
      if (m.images && m.images.length) {
        const wrap = document.createElement("div"); wrap.className = "imgs";
        m.images.forEach(im => {
          if (im.url && im.kind === "video") { const v = document.createElement("video"); v.src = im.url; v.controls = true; v.preload = "metadata"; v.setAttribute("aria-label", im.name || "Attached video"); wrap.append(v); }
          else if (im.url) { const img = document.createElement("img"); img.src = im.url; img.alt = im.name || "Attached image"; wrap.append(img); }
          else { const c = document.createElement("span"); c.className = "chip"; c.textContent = `${im.kind === "video" ? "Video" : "Image"}: ${im.name || "attached"}`; wrap.append(c); }
        });
        el.append(wrap);
      }
      const row = document.createElement("div"); row.className = "arow";
      const b = document.createElement("div"); b.className = "bubble"; b.textContent = m.text; row.append(stamp(m.time / 1000), b); el.append(row);
      const meta = document.createElement("div"); meta.className = "meta"; meta.textContent = "You"; el.append(meta);
    } else {
      el.innerHTML = `<details class="think" hidden><summary><span class="think-t"></span></summary><div class="think-b" tabindex="0" role="region" aria-label="Reasoning"></div></details>` +
        `<div class="answer"></div><div class="meta"><span class="meta-t"></span>` +
        `<button type="button" class="btn ghost copy" hidden>Copy</button>` +
        `<button type="button" class="btn ghost savefile" hidden></button>` +
        `<button type="button" class="btn ghost retry" hidden></button>` +
        `<button type="button" class="btn ghost goon" hidden></button></div>`;
      const row = document.createElement("div"), body = document.createElement("div");
      row.className = "arow"; body.className = "abody";
      while (el.firstChild) body.append(el.firstChild);
      row.append(stamp(m.time / 1000), body); el.append(row);
      watchThink(el);
      paint(el, m, false);
    }
    return el;
  }
  /* the reasoning box: open while the model thinks and closed once it is done, unless the reader took over by
     opening or closing it or by scrolling inside it; it shows 20 lines and scrolls for the rest */
  function watchThink(el) {
    const det = el.querySelector(".think"), body = el.querySelector(".think-b");
    const touch = () => { det.dataset.touched = "1"; };
    det.querySelector("summary").addEventListener("click", touch);
    const scrolled = () => { if (body.scrollHeight > body.clientHeight) touch(); };
    for (const ev of ["wheel", "touchmove", "pointerdown"]) body.addEventListener(ev, scrolled, { passive: true });
    body.addEventListener("keydown", e => { if (/^(Arrow|Page|Home|End)/.test(e.key)) scrolled(); });
  }
  function paintThink(el, m, streaming) {
    const det = el.querySelector(".think");
    const mode = chatSettings.shows("reasoning");
    if (!m.reasoning || mode === "absent") { det.hidden = true; return; }
    det.hidden = false;
    const now = streaming && !m.text;
    el.querySelector(".think-t").textContent = now ? "Thinking…" : m.thinkSecs != null ? `Thought for ${m.thinkSecs.toFixed(1)} s` : "Thinking";
    const body = el.querySelector(".think-b"), shown = body.firstChild ? body.firstChild.length : 0;
    if (!shown || shown > m.reasoning.length) {
      body.textContent = m.reasoning;
      body.scrollTop = body.scrollHeight;
    } else if (shown < m.reasoning.length) {
      const atEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 8;      // only a reader at the end is followed
      body.firstChild.appendData(m.reasoning.slice(shown));
      if (atEnd) body.scrollTop = body.scrollHeight;
    }
    if (now && !det.dataset.auto) { det.dataset.auto = "1"; det.open = mode === "full"; }
    else if (!now && det.dataset.auto === "1") { det.dataset.auto = "done"; if (!det.dataset.touched) det.open = false; }
  }
  document.addEventListener("tadamoo:display", () => {
    msgs.querySelectorAll(".cmsg.assistant").forEach(e => { const m = messages[+e.dataset.i]; if (m) paintThink(e, m, !!busy && busy.el === e); });
  });
  function paint(el, m, streaming) {
    paintThink(el, m, streaming);
    const a = el.querySelector(".answer");
    if (m.error) {
      a.replaceChildren(Object.assign(document.createElement("p"), { className: "err", textContent: `Error: ${m.error}` }));
    } else if (!m.text && streaming) {
      a.innerHTML = `<p class="wait">${m.progress ? esc(m.progress) : m.reasoning ? "Thinking" : "Waiting for the model"}<span class="dots" aria-hidden="true"></span></p>`;
    } else {
      a.innerHTML = markdown(m.text || "");
    }
    if (m.notice) a.insertBefore(Object.assign(document.createElement("p"), { className: "ctx-notice", textContent: m.notice }), a.firstChild);
    if (m.text && streaming && m.progress) a.append(Object.assign(document.createElement("p"), { className: "ctx-notice", textContent: m.progress }));
    if (!streaming && m.long && m.long.warnings && m.long.warnings.length) {
      a.append(Object.assign(document.createElement("p"), { className: "ctx-notice", textContent: T("la.warn", m.long.warnings.length, m.long.warnings.slice(0, 6).map(w => `${w.segment}: ${w.code}`).join("; ")) }));
    }
    el.querySelector(".meta-t").textContent = m.meta || (streaming ? "" : m.stopped ? "Stopped" : "");
    el.querySelector(".copy").hidden = streaming || !m.text;
    const save = el.querySelector(".savefile");
    save.hidden = streaming || !m.text;
    save.textContent = T("sf.btn"); save.title = T("sf.tip");
    const retry = el.querySelector(".retry"), goon = el.querySelector(".goon");
    retry.hidden = streaming || !(m.cut || m.repeated);
    const limit = !streaming && lengthCut(m);
    goon.hidden = !limit;
    if (!streaming && (m.cut || m.repeated || limit || m.long)) {
      const why = m.long ? T("la.summary", m.long.words, m.long.target_words, m.long.segments, m.long.of)
        + (m.long.applied || (m.long.unapplied || []).length ? " " + T("la.fixes", m.long.applied || 0, (m.long.unapplied || []).length) : "") : m.repeated ? T("chat.repeated") : limit ? T("chat.length") : T("chat.cut");
      el.querySelector(".meta-t").textContent = `${m.meta ? m.meta + " · " : ""}${why}`;
    }
    retry.textContent = T("chat.retry");
    goon.textContent = T("chat.continue");
  }
  /* a reply the output limit ended: the text is whole up to there and the model can go on from it */
  const lengthCut = m => m.role === "assistant" && m.finish === "length" && !m.error && !m.stopped && !m.repeated && !m.long;
  const CONTINUE_NOTE = "Continue exactly where you stopped. Do not repeat anything already written.";
  /* a reply the model ended in the middle of a word: no stop, no length limit, no error. Sent back with the
     conversation it teaches the model to end the next replies the same way, so it is kept on the page but not sent;
     the reader can ask again with it removed */
  const looksCut = m => m.finish === "stop" && !m.error && !m.stopped && /[\p{L}\p{N}]$/u.test((m.text || "").trimEnd());
  function render() {
    msgs.querySelectorAll(".cmsg").forEach(e => e.remove());
    $("#chat-empty").hidden = messages.length > 0;
    messages.forEach((m, i) => msgs.append(msgEl(m, i)));
    scrollDown(true);
  }
  // the messages scroll inside their panel on a wide screen and with the page on a phone
  const scroller = () => (msgs.scrollHeight > msgs.clientHeight + 1 && getComputedStyle(msgs).overflowY !== "visible") ? msgs : document.scrollingElement;
  // the page follows a growing reply until the reader scrolls up by any amount; close to the end again, it follows again
  let atEnd = true, wasTop = 0, wasOn = null;
  const leftBelow = s => s.scrollHeight - s.scrollTop - s.clientHeight;
  function followed() {
    const s = scroller(), left = leftBelow(s), up = s === wasOn && s.scrollTop < wasTop;
    wasOn = s; wasTop = s.scrollTop;
    atEnd = left <= 1 || (!up && (atEnd || left < 60));
  }
  msgs.addEventListener("scroll", followed, { passive: true });
  document.addEventListener("scroll", followed, { passive: true });
  function scrollDown(force) {
    const s = scroller();
    if (force || leftBelow(s) <= 1) atEnd = true;
    if (atEnd) s.scrollTop = s.scrollHeight;
  }
  function save() {
    // images make the store large: if it is full, keep the text and the image names only
    const slim = messages.map(m => (m.images || []).some(i => i.kind === "video") ? { ...m, images: m.images.map(i => i.kind === "video" ? { name: i.name, kind: "video" } : i) } : m);
    if (!keep(STORE, slim)) keep(STORE, messages.map(m => ({ ...m, images: (m.images || []).map(i => ({ name: i.name, kind: i.kind })) })));
    indexSoon();
  }
  // the words of the conversation go to the server once the page is quiet; nothing here depends on the answer
  const ID_KEY = "tadamoo.chat.id";
  const chatId = () => { let v = load(ID_KEY, ""); if (!/^[A-Za-z0-9_-]{6,64}$/.test(v || "")) { v = Date.now().toString(36) + Math.random().toString(36).slice(2, 10); keep(ID_KEY, v); } return v; };
  const wordsOf = c => typeof c === "string" ? c : Array.isArray(c) ? c.filter(p => p && p.type === "text").map(p => p.text).join("\n") : "";
  const PRIV_KEY = "tadamoo.chat.private";
  const isPrivate = () => load(PRIV_KEY, "0") === "1";                              // a private conversation is never sent to the index
  let indexTimer = null;
  function indexSoon() {
    clearTimeout(indexTimer);
    if (isPrivate()) return;
    indexTimer = setTimeout(() => {
      if (busy) return indexSoon();
      const turns = messages.filter(m => m && (m.role === "user" || m.role === "assistant")).map(m => ({ role: m.role, content: wordsOf(m.text != null ? m.text : m.content) })).filter(m => m.content);
      if (!turns.length) return;
      const first = turns.find(m => m.role === "user");
      fetch("api/past/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: chatId(), title: first ? first.content.replace(/\s+/g, " ").slice(0, 80) : "", messages: turns }) }).catch(() => {});
    }, 1500);
  }
  msgs.addEventListener("click", e => {
    const u = e.target.closest(".undo");
    if (u && !busy) {                                   // put the original messages back in place of the summary
      const i = +u.closest(".cmsg").dataset.i, s = messages[i];
      if (s && s.role === "summary") {
        messages.splice(i, 1, ...(s.originals || []));
        save(); render(); status(T("compact.undone")); meter();
      }
      return;
    }
    const go = e.target.closest(".goon");
    if (go && !busy) {                                  // the limit ended the reply: ask the model to go on, in the same message
      const m = messages[+go.closest(".cmsg").dataset.i];
      if (m && lengthCut(m)) send(m);
      return;
    }
    const rt = e.target.closest(".retry");
    if (rt && !busy) {
      const i = +rt.closest(".cmsg").dataset.i, u = messages[i - 1];
      if (u && u.role === "user") {
        messages.splice(i - 1, 2);
        attachments = u.images || [];
        drawAttachments();
        prompt.value = u.text || "";
        render(); save(); send();
      }
      return;
    }
    const sv = e.target.closest(".savefile");
    if (sv && !busy) {                                  // only on the person's click: the message is saved as a file through the export route
      const m = messages[+sv.closest(".cmsg").dataset.i];
      if (m && window.TadamooSave) window.TadamooSave.message(sv, { text: m.text, time: (m.time || 0) / 1000, turn: +sv.closest(".cmsg").dataset.i + 1 });
      return;
    }
    const b = e.target.closest(".copy");
    if (!b) return;
    const m = messages[+b.closest(".cmsg").dataset.i];
    const done = ok => { b.textContent = ok ? "Copied" : "Copy failed"; setTimeout(() => { b.textContent = "Copy"; }, 1500); };
    copyText(m.text).then(done);
  });

  /* ---- sending ---- */
  // the conversation as API messages, with the system prompt first; `at[k]` is the conversation index of message k
  // (-1 for the system prompt). A compaction summary goes as the user message the server wrote for it.
  /* Old replies as a short record: the conversation keeps every reply, but from the turn after the newest few the model reads the abstract of
     each long one (written in the technical session when the reply ends, with the same compaction mark as every other record). Chat only. */
  const ABS_KEY = "tadamoo.abstract", ABS_MIN = 400, ABS_KEEP = 6;     // the server decides from 400 characters up (Settings > Technical session)
  const absPrefs = () => {
    try { const v = JSON.parse(localStorage.getItem(ABS_KEY) || "{}"); return { on: v.on !== false, keep: Math.max(1, Math.min(20, Math.round(Number(v.keep)) || ABS_KEEP)), codeKeep: Math.max(3, Math.min(5, Math.round(Number(v.codeKeep)) || CODE_KEEP)) }; } catch (e) { return { on: true, keep: ABS_KEEP, codeKeep: CODE_KEEP }; }
  };
  const absSave = () => { try { localStorage.setItem(ABS_KEY, JSON.stringify({ on: $("#cs-abs-on").checked, keep: Number($("#cs-abs-keep").value) || ABS_KEEP, codeKeep: Number($("#cs-code-keep").value) || CODE_KEEP })); } catch (e) { /* kept for this session */ } };
  /* Old code as a description, for the model only: from the Nth message back, a message that holds code is sent with each block replaced by a short plain
     description and the name of the file where the server saved the original (the technical session writes it, a fixed outline when it cannot). The message on
     screen and in the saved copy is not touched. Chat only; the Agent keeps its code whole. */
  const CODE_KEEP = 4;
  const codeLike = t => /```/.test(t) || (t.split("\n").length >= 6 && (t.match(/^\s*(def |class |import |from \S+ import |function[ (]|const |let |var |#include|public |private |return\b)|;\s*$|^\s*[{}]\s*$/gm) || []).length >= 0.4 * t.split("\n").length);
  const sentCount = () => { const l = messages[messages.length - 1]; return messages.length - (l && l.role === "assistant" && !(l.text || "") ? 1 : 0); };      // the reply being written is not a message of the request
  async function codeAbstracts() {
    if (agent()) return;
    const keep = absPrefs().codeKeep;
    for (let i = 0; i < sentCount() - keep; i++) {
      const m = messages[i], len = (m.text || "").length;
      if ((m.role !== "user" && m.role !== "assistant") || m.error || !len || m.codeOf === len || m.codeNone === len || !codeLike(m.text)) continue;
      try {
        const r = await fetch("api/chat/code-abstract", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify({ text: m.text }) });
        if (!r.ok) continue;
        const j = await r.json();
        if ((m.text || "").length !== len) continue;
        if (j.text) { m.codeAbstract = j.text; m.codeOf = len; } else m.codeNone = len;
        save();
      } catch (e) { /* the message goes whole */ }
    }
  }
  async function abstractLater(m) {
    if (!absPrefs().on || m.role !== "assistant" || m.error || m.stopped || m.cut || m.long || (m.text || "").length < ABS_MIN || agent()) return;
    const len = m.text.length;
    try {
      const r = await fetch("api/chat/abstract", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify({ text: m.text }) });
      if (!r.ok) return;
      const j = await r.json();
      if (j.text && (m.text || "").length === len) { m.abstract = j.text; m.abstractOf = len; save(); meter(); }
    } catch (e) { /* the reply stays whole */ }
  }
  let personaText = "";                                   // the personality's text and the notes for the request in hand: put in the system message
  document.addEventListener("tadamoo:persona", () => { personaText = ""; });
  function apiMessages(full) {
    const out = [], at = [];
    const usersAfter = [], prefs = absPrefs();
    const codeSaid = (m, i, text) => !agent() && m.codeAbstract && m.codeOf === (m.text || "").length && sentCount() - 1 - i >= prefs.codeKeep ? m.codeAbstract : text;      // old code as its description
    for (let k = messages.length - 1, u = 0; k >= 0; k--) { usersAfter[k] = u; if (messages[k].role === "user") u++; }
    const sys = [chatSettings.system(), personaText].filter(Boolean).join("\n\n");
    if (sys) { out.push({ role: "system", content: sys }); at.push(-1); }
    messages.forEach((m, i) => {
      if (busy && busy.msg === m) return;
      if (m.role === "user") {
        const imgs = (m.images || []).filter(i => i.url);
        out.push({ role: "user", content: imgs.length ? [{ type: "text", text: codeSaid(m, i, m.text) }, ...imgs.map(i => i.kind === "video" ? ({ type: "video_url", video_url: { url: i.url } }) : ({ type: "image_url", image_url: { url: i.url } }))] : codeSaid(m, i, m.text) });
      } else if (m.role === "summary") {
        const o = full && m.originals ? m.originals.filter(x => x.text).map(x => ({ role: x.role === "user" ? "user" : "assistant", content: x.text })) : [];
        out.push({ role: "user", content: m.content || m.text || "", ...(o.length ? { originals: o } : {}) });   // sent along only when the context is being fitted: a stretch is compacted again from its own text
      } else {
        if (m.error && !m.text) return;                 // a failed reply is not part of the conversation
        if (m.cut) return;                              // nor is one the model ended mid-word: it would teach the next ones to stop short
        const aged = prefs.on && m.abstract && m.abstractOf === (m.text || "").length && usersAfter[i] >= prefs.keep;
        out.push({ role: "assistant", content: aged ? m.abstract : busy && busy.cont === m ? (m.text || "").slice(0, cutText.cutPoint(m.text || "")) : codeSaid(m, i, m.text || "") });   // a cut reply goes back up to its last whitespace
      }
      at.push(i);
    });
    return { out, at };
  }

  /* ---- the context: counted by the server, the meter under the prompt, the overflow policy before a send ---- */
  let meterTimer = 0, meterSeq = 0;
  function showMeter(used, limit) {
    const box = $("#ctx-meter");
    if (!(limit > 0)) { $("#ctx-text").textContent = T("ctx.unknown"); box.setAttribute("aria-valuenow", "0"); $("#ctx-bar").style.width = "0"; return; }
    const pctv = Math.min(100, used / limit * 100);
    $("#ctx-text").textContent = T("ctx.value", nfmt(used), nfmt(limit));
    box.setAttribute("aria-valuenow", pctv.toFixed(0));
    box.setAttribute("aria-valuetext", T("ctx.value", nfmt(used), nfmt(limit)));
    $("#ctx-bar").style.width = pctv.toFixed(1) + "%";
    box.dataset.level = pctv >= 90 ? "full" : pctv >= 70 ? "high" : "";
  }
  async function context(policy, extra, full) {
    const { out, at } = apiMessages(full);
    if (!out.length) return { out, at, r: null };
    const sampling = chatSettings.body();
    const body = { messages: out, policy, max_tokens: sampling.max_tokens || 0, threshold: chatSettings.threshold(), ...extra };
    if (effort.value) body.reasoning_effort = effort.value;
    const r = await fetch("api/chat/context", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(body) });
    if (!r.ok) {
      let err = `HTTP ${r.status}`;
      try { err = (await r.json()).error.message || err; } catch (e) { /* not JSON */ }
      return { out, at, r: null, err };
    }
    return { out, at, r: await r.json() };
  }
  function meter() {
    clearTimeout(meterTimer);
    meterTimer = setTimeout(async () => {
      const seq = ++meterSeq;
      if (!messages.length && !chatSettings.system()) { showMeter(0, limitKnown); return; }
      try {
        const { r } = await context("stop");
        if (seq === meterSeq && r) { limitKnown = r.limit; showMeter(r.used, r.limit); }
      } catch (e) { /* the meter waits for the next change */ }
    }, 250);
  }
  let limitKnown = 0;
  document.addEventListener("tadamoo:chatset", meter);
  effort.addEventListener("change", meter);

  // apply the policy before a send: true to go on, false when the conversation cannot be sent
  async function fitContext(m) {
    const policy = chatSettings.policy();
    let res = null, why = "";
    try { res = await context(policy, undefined, policy === "compact"); why = res.err || ""; } catch (e) { why = e.message; }
    if ((!res || !res.r) && policy === "compact") {          // the summary failed: drop the oldest messages instead
      try { const again = await context("rolling"); if (again.r) { res = again; m.notice = T("ctx.fallback", why); } } catch (e) { /* sent as it is below */ }
    }
    const r = res && res.r;
    if (!r) {                                               // the send goes on; the server clamps the answer cap
      if (why) { m.notice = T("ctx.failed", why); status(m.notice); }
      return true;
    }
    if (r.notice) m.notice = r.notice;
    limitKnown = r.limit;
    messages.forEach(x => { delete x.outside; });
    if (r.action === "over") {
      m.error = T("ctx.over", nfmt(r.used + r.reserve), nfmt(r.limit));
      showMeter(r.used, r.limit);
      return false;
    }
    if (r.action === "dropped") {
      const kept = new Set(r.keep.map(k => res.at[k]));
      let n = 0;
      messages.forEach((x, i) => { if (x !== m && !kept.has(i)) { x.outside = true; n++; } });
      status(T("ctx.dropped", n));
    } else if (r.action === "compacted") {
      const idx = r.summary.replaces.map(k => res.at[k]).filter(i => i >= 0).sort((a, b) => a - b);
      const originals = idx.map(i => messages[i]).flatMap(x => x.role === "summary" ? (x.originals || [x]) : [x]);
      const entry = { role: "summary", text: r.summary.text, content: r.summary.message.content, mark: r.summary.mark, originals, time: Date.now() };
      for (let k = idx.length - 1; k >= 0; k--) messages.splice(idx[k], 1);
      messages.splice(idx[0], 0, entry);
    }
    showMeter(r.used, r.limit);
    return true;
  }
  function setBusy(on) {
    $("#stop").hidden = !on;
    $("#send").disabled = on;
    msgs.setAttribute("aria-busy", String(on));
  }
  const status = t => { $("#chat-status").textContent = t; };

  // the conversations mode (agentchat.js) takes the composer when it is on; this file keeps the model-only chat
  const agent = () => (window.agentChat && window.agentChat.active() ? window.agentChat : null);

  /* `cont`: an assistant message the output limit ended; the model is asked to go on and its words join that message. `auto`: the
     continuation is the page's own (the setting "Automatic continuations"), not a press of the Continue button */
  async function send(cont, auto) {
    let m, long = null, text = "", head = null, fresh = "";
    if (cont) {
      if (busy) return;
      m = cont;
      delete m.finish; m.stopped = false; m.cut = false; m.error = ""; m.capped = false;
      head = m.text || "";                                              // the cut text; what comes now is joined to it
      m.chain = auto ? (m.chain || 0) + 1 : 0;
      m.progress = auto ? T("chat.auto", m.chain, chatSettings.autoContinue()) : "";
    } else {
      if (prompt.value.startsWith("/") && window.slash) {              // a command is run, not sent; an unknown one stays to be edited
        const done = window.slash.run(prompt.value.trim());
        if (done === "keep") return;
        if (done) { prompt.value = ""; autosize(); return; }
      }
      const a = agent();
      if (a) { const t = prompt.value.trim(); if (t) { prompt.value = ""; autosize(); a.send(window.longAnswer ? window.longAnswer.decorate(t) : t); } return; }
      text = prompt.value.trim();
      if ((!text && !attachments.length) || busy) return;
      long = window.longAnswer ? window.longAnswer.request() : null;      // the person asked for a long answer: written in parts by the server
      messages.push({ role: "user", text, images: attachments, time: Date.now() });
      attachments = []; drawAttachments();
      prompt.value = ""; autosize();
      m = { role: "assistant", text: "", reasoning: "", time: Date.now() };
      messages.push(m);
    }
    render();
    let el = cont ? msgs.querySelector(`.cmsg[data-i="${messages.indexOf(m)}"]`) : msgs.lastElementChild;
    const controller = new AbortController();
    busy = { controller, msg: cont ? null : m, el, cont: cont || null };
    setBusy(true);
    let first = null, thinkStart = null, usage = null, frame = 0;
    const draw = () => { frame = 0; paint(el, m, true); scrollDown(); };
    if (!cont && chatSettings.policy() === "compact") status(T("ctx.compacting"));
    if (!cont) await codeAbstracts();                                  // old code goes to the model as its description
    if (!cont) {
      try { personaText = window.personaUi ? await window.personaUi.system(text) : ""; } catch (e) { personaText = ""; m.error = e.message || String(e); }
    }
    const fits = cont ? true : (m.error ? false : await fitContext(m));
    if (!cont && busy && busy.msg === m) { render(); el = busy.el = msgs.lastElementChild; paint(el, m, true); }
    if (!fits || controller.signal.aborted) {
      if (controller.signal.aborted) m.stopped = true;
      busy = null; setBusy(false); paint(el, m, false);
      status(m.error || "Stopped"); save(); scrollDown();
      return;
    }
    status("The model is answering");
    // a server started with --listen-first may still be loading the model: the request waits for it
    fetch("v1/status", { cache: "no-store", headers: authHeaders() }).then(r => r.ok ? r.json() : null)
      .then(s => { if (s && s.loading && busy && busy.msg === m && !first) status("The model is still loading; the answer starts when it is ready"); })
      .catch(() => {});
    const body = { model: model || undefined, ...chatSettings.body(), stream: true };
    const api = apiMessages();                          // the sliding window leaves out what is marked outside
    body.messages = api.out.filter((x, k) => api.at[k] < 0 || !messages[api.at[k]].outside);
    if (cont) body.messages.push({ role: "user", content: CONTINUE_NOTE });
    if (effort.value) body.reasoning_effort = effort.value;
    if (!long) delete body.words_per_token;                                       // only the parts of a long text use it
    if (long) { body.long_answer = long; for (const k of ["max_tokens", "max_answer_tokens", "response_format", "structured_retries"]) delete body[k]; }
    try {
      const r = await fetch("v1/chat/completions", { method: "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json", "X-Tadamoo-Function": "chat", "X-Session-Id": chatId(), ...(long ? {} : { "X-Tadamoo-Compress": "1" }), ...authHeaders() }, body: JSON.stringify(body) });
      if (!r.ok) {
        let msg = `HTTP ${r.status}`;
        try { msg = (await r.json()).error.message || msg; } catch (e) { /* not JSON */ }
        if (r.status === 401) { msg = "this server needs an API key: enter it above, then send again"; askKey(); }
        throw new Error(msg);
      }
      const reader = r.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim();
          buf = buf.slice(nl + 1);
          if (!line.startsWith("data:")) continue;              // ": keep-alive" while a long prompt is read
          const data = line.slice(5).trim();
          if (data === "[DONE]") continue;
          let j;
          try { j = JSON.parse(data); } catch (e) { continue; }
          if (j.error) throw new Error(j.error.message || "the engine reported an error");
          if (j.usage) usage = j.usage;
          if (j.long_answer) longEvent(m, j.long_answer);
          if (j.repeated) m.repeated = true;
          if (j.answer_capped) m.capped = true;
          if (j.structured_output) m.structured = j.structured_output;
          if (j.choices && j.choices[0] && j.choices[0].finish_reason) m.finish = j.choices[0].finish_reason;
          const d = (j.choices && j.choices[0] && j.choices[0].delta) || {};
          if (d.reasoning_content) { first = first || performance.now(); thinkStart = thinkStart || performance.now(); m.reasoning += d.reasoning_content; }
          if (d.content) {
            first = first || performance.now();
            if (thinkStart && m.thinkSecs == null) m.thinkSecs = (performance.now() - thinkStart) / 1000;
            if (head != null) { fresh += d.content; m.text = cutText.joinCut(head, fresh); }       // no doubled space, no repeated words at the seam
            else m.text += d.content;
          }
          if (!frame) frame = requestAnimationFrame(draw);
        }
      }
    } catch (e) {
      if (e.name === "AbortError") m.stopped = true;
      else m.error = e.message || String(e);
    }
    if (frame) cancelAnimationFrame(frame);
    if (thinkStart && m.thinkSecs == null) m.thinkSecs = (performance.now() - thinkStart) / 1000;
    const n = usage && usage.completion_tokens;
    m.tokens = (cont ? m.tokens || 0 : 0) + (n || 0);
    if (n && first) {
      const secs = (performance.now() - first) / 1000;
      m.meta = `${m.tokens.toLocaleString("en-US")} tokens${secs > 0.25 ? ` · ${(n / secs).toFixed(1)} tok/s` : ""}${m.stopped ? " · stopped" : ""}`;
    } else if (m.stopped) m.meta = "Stopped";
    if (body.response_format) {                         // JSON held to its schema by the engine: shown as a code block
      if (m.structured) m.meta = `${m.meta ? m.meta + " · " : ""}${T("cs.validated", m.structured.attempts)}`;
      try { m.text = "```json\n" + JSON.stringify(JSON.parse(m.text), null, 2) + "\n```"; } catch (e) { /* left as sent */ }
    }
    m.cut = looksCut(m);
    delete m.progress;
    busy = null;
    setBusy(false);
    paint(el, m, false);
    status(m.error ? `Error: ${m.error}` : m.stopped ? "Stopped" : "Answer complete");
    save();
    scrollDown();
    meter();
    abstractLater(m);
    // a reply the output limit cut goes on by itself, up to the setting; not a loop, not the answer cap, not a stop, and only while words keep coming
    if (lengthCut(m) && !m.capped && (head == null || fresh.trim()) && (m.chain || 0) < chatSettings.autoContinue()) send(m, true);
  }

  /* the events of a long answer (tadamoo/longform.py) as one line under the text, and the totals at the end */
  function longEvent(m, ev) {
    if (ev.event === "plan") m.progress = T("la.p.plan", ev.segments.length);
    else if (ev.event === "segment_start") m.progress = T("la.p.part", ev.index, ev.of);
    else if (ev.event === "segment_progress") m.progress = T("la.p.words", ev.index, ev.words);
    else if (ev.event === "segment_done") m.progress = T("la.p.done", ev.index, ev.of, ev.words);
    else if (ev.event === "estimate") m.progress = T(ev.long ? "la.p.estimate" : "la.p.short", ev.words);
    else if (ev.event === "review") m.progress = T("la.p.review", ev.round, ev.of);
    else if (ev.event === "fix") {
      const r = ev.reason, known = ["not_found", "ambiguous", "too_short", "spans_blocks", "protected", "heading", "table", "limit"];
      const why = T(known.includes(r) ? "la.r." + r : r === "rejected_length" ? "la.r.length" : String(r).startsWith("rejected") ? "la.r.rejected" : "la.r.invalid");
      m.progress = ev.status === "applied" ? T("la.p.fix.ok", ev.n, ev.of, ev.chunk) : T("la.p.fix.no", ev.n, ev.of, ev.chunk, why);
    }
    else if (ev.event === "revised") m.text = ev.text;      // the check corrected the text: the corrected whole replaces what was shown while the parts were written
    else if (ev.event === "done") { m.long = ev; m.progress = ""; }
  }
  { const p = absPrefs(); $("#cs-abs-on").checked = p.on; $("#cs-abs-keep").value = p.keep; $("#cs-code-keep").value = p.codeKeep;
    for (const id of ["#cs-abs-on", "#cs-abs-keep", "#cs-code-keep"]) $(id).addEventListener("change", () => { absSave(); meter(); }); }
  $("#composer").onsubmit = e => { e.preventDefault(); send(); };
  $("#stop").onclick = () => { const a = agent(); if (a) a.stop(); else if (busy) busy.controller.abort(); };
  prompt.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    else if (e.key === "Escape" && busy) busy.controller.abort();
  });
  function autosize() { prompt.style.height = "auto"; prompt.style.height = `${Math.min(prompt.scrollHeight + 2, innerHeight * 0.4)}px`; }
  prompt.addEventListener("input", autosize);
  $("#new-chat").onclick = () => {
    const a = agent();
    if (a) { a.newChat(); prompt.focus(); return; }
    if (busy) busy.controller.abort();
    if (window.personaUi && !isPrivate()) window.personaUi.learn(messages.filter(m => m && (m.role === "user" || m.role === "assistant")).map(m => ({ role: m.role, text: wordsOf(m.text != null ? m.text : m.content) })).filter(m => m.text), chatId());
    clearTimeout(indexTimer); keep(ID_KEY, ""); keep(PRIV_KEY, "0"); personaText = ""; if (window.personaUi) window.personaUi.reset(); messages = []; save(); render(); chatSettings.fresh(true); status(T("ch.new")); prompt.focus(); meter();     // a new conversation starts from the machine default
  };

  /* ---- images (only when the server reads them) ---- */
  function drawAttachments() {
    const box = $("#attachments");
    box.hidden = !attachments.length;
    box.replaceChildren(...attachments.map((a, k) => {
      const d = document.createElement("div"); d.className = "att";
      let img;
      if (a.kind === "video") { img = document.createElement("video"); img.src = a.url; img.muted = true; img.preload = "metadata"; img.setAttribute("aria-hidden", "true"); }
      else { img = document.createElement("img"); img.src = a.url; img.alt = ""; }
      const b = document.createElement("button"); b.type = "button"; b.className = "btn ghost"; b.textContent = "Remove";
      b.setAttribute("aria-label", `Remove ${a.name}`);
      b.onclick = () => { attachments.splice(k, 1); drawAttachments(); prompt.focus(); };
      const n = document.createElement("span"); n.textContent = a.name;
      d.append(img, n, b); return d;
    }));
  }
  function addFiles(files) {
    for (const f of files) {
      const video = f.type.startsWith("video/");
      if (!video && !f.type.startsWith("image/")) { status(T(videos ? "ch.att.notmedia" : "ch.att.notimage", f.name)); continue; }
      if (video && !videos) { status(T("ch.att.novideo", f.name)); continue; }
      if (f.size > (video ? VIDEO_MAX : IMAGE_MAX)) { status(T("ch.att.toobig", f.name, video ? 64 : 12)); continue; }
      const r = new FileReader();
      r.onload = () => { attachments.push({ name: f.name || (video ? "pasted video" : "pasted image"), url: r.result, kind: video ? "video" : "image" }); drawAttachments(); };
      r.readAsDataURL(f);
    }
  }
  $("#attach").onclick = () => $("#file").click();
  $("#file").onchange = e => { addFiles([...e.target.files]); e.target.value = ""; };
  prompt.addEventListener("paste", e => {
    if (!images) return;
    const files = [...((e.clipboardData || {}).files || [])].filter(f => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); addFiles(files); }
  });

  async function capabilities() {
    const h = await healthReady;
    if (h) { images = !!h.images; model = h.model || ""; }
    try {                                               // the model list says it too, when this client may read it
      const r = await fetch("v1/models", { cache: "no-store", headers: authHeaders() });
      if (r.ok) {
        // the served model: the list holds the folders' other models too ("unloaded")
        const all = (await r.json()).data || [];
        const d = all.find(x => x.id === model) || all.find(x => (x.status || {}).value === "loaded");
        if (d) { const mods = (d.architecture || {}).input_modalities || []; model = d.id || model; images = mods.includes("image"); videos = mods.includes("video"); }
      }
    } catch (e) { /* /health is enough */ }
    $("#attach").hidden = !images && !(window.chatUi && window.chatUi.agentActive && window.chatUi.agentActive());
    $("#chat-model").textContent = model;
    prompt.placeholder = videos ? T("ch.ph.media") : images ? "Message the model, or attach an image" : "Message the model";
    $("#file").accept = videos ? "image/*,video/*" : "image/*";
  }
  document.addEventListener("tadamoo:key", () => { capabilities(); meter(); });
  document.addEventListener("tadamoo:view", e => { if (e.detail === "chat" || e.detail === "agent" || e.detail === "voicechat") { scrollDown(true); meter(); } });

  // what the conversations mode shares: the safe Markdown and the reasoning box, so both chats look and behave alike
  /* ---- pictures the agent fetched, and diagrams it wrote ---- */
  const pictures = new Map();                           // file id -> blob address, so a redrawn answer shows its pictures at once
  async function loadPictures(root) {
    const sid = (window.chatUi.sessionId && window.chatUi.sessionId()) || "";
    for (const img of root.querySelectorAll("img.aimg[data-fid], img.aimg[data-path]")) {
      const id = img.dataset.fid, path = img.dataset.path, key = `${sid}/${id || path}`;
      const show = url => { img.src = url; img.hidden = false; };
      if (pictures.has(key)) { show(pictures.get(key)); continue; }
      if (!sid) continue;
      try {
        const r = await fetch(id ? `api/outputs/${encodeURIComponent(sid)}/${id}/file` : `api/agent/sessions/${encodeURIComponent(sid)}/file?inline=1&path=${encodeURIComponent(path)}`, { headers: authHeaders() });
        if (!r.ok) continue;
        const url = URL.createObjectURL(await r.blob());
        pictures.set(key, url);
        if (img.isConnected) show(url);
      } catch (e) { /* the alt text stays */ }
    }
  }
  const drawn = new Map();                              // diagram source -> its SVG, so tokens that come after do not draw it again
  let mermaidReady = null, drawCount = 0;
  function loadMermaid() {
    if (window.mermaid) return Promise.resolve(window.mermaid);
    if (!mermaidReady) mermaidReady = new Promise((ok, no) => {
      const s = document.createElement("script");
      s.src = "web/vendor/mermaid.min.js";
      s.onload = () => {
        window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "dark", fontFamily: "inherit",
          themeVariables: { background: "transparent", primaryColor: "#1b2a3a", primaryTextColor: "#e8eef5", lineColor: "#8aa0b5", primaryBorderColor: "#5b7a99" },
          flowchart: { htmlLabels: false }, sequence: { useMaxWidth: true } });
        ok(window.mermaid);
      };
      s.onerror = () => { mermaidReady = null; no(new Error("mermaid")); };
      document.head.append(s);
    });
    return mermaidReady;
  }
  function showDiagram(node, svg) {
    const fig = document.createElement("div"); fig.className = "diagram-svg"; fig.innerHTML = svg;   // mermaid's own sanitiser (strict) has cleaned it
    const src = document.createElement("details"); src.className = "diagram-src";
    const sum = document.createElement("summary"); sum.textContent = T("mmd.source");
    const pre = document.createElement("pre"); pre.tabIndex = 0; pre.textContent = node.dataset.src;
    src.append(sum, pre);
    node.replaceChildren(fig, src);
  }
  /* a diagram the drawing library refuses is sent to the server with the library's message; the corrected source is drawn where the first one was, and the person
     sees the error only when the tries run out. A correction is kept in this browser, so the same diagram is not repaired again. */
  const FIXES_KEY = "tadamoo.diagram.fixes", MAX_FIXES = 60, TRIES = 2;
  const fixing = new Map();                             // original source -> its repair in progress, shared by every place that shows it
  const gaveUp = new Set();                             // sources the server could not repair
  const hashOf = text => { let h = 5381; for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0; return h.toString(36) + text.length.toString(36); };
  function savedFixes() { try { const v = JSON.parse(localStorage.getItem(FIXES_KEY) || "{}"); return v && typeof v === "object" ? v : {}; } catch (e) { return {}; } }
  function keepFix(original, fixed) {
    try {
      const all = savedFixes(); all[hashOf(original)] = fixed;
      const keys = Object.keys(all); keys.slice(0, Math.max(0, keys.length - MAX_FIXES)).forEach(k => delete all[k]);
      localStorage.setItem(FIXES_KEY, JSON.stringify(all));
    } catch (e) { /* no storage: the repair is made again next time */ }
  }
  function cleanup() { document.querySelectorAll('[id^="dmmd-"]').forEach(x => x.remove()); }            // what mermaid leaves behind when it fails
  const reasonOf = e => String((e && e.message) || e).split("\n").map(x => x.trim()).filter(Boolean).slice(0, 3).join(" ").slice(0, 240);
  function repair(source, why) {
    if (!fixing.has(source)) {
      fixing.set(source, fetch("api/diagram/fix", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify({ source, error: why }) })
        .then(r => (r.ok ? r.json() : {})).then(j => (j && typeof j.source === "string" ? j.source : "")).catch(() => "")
        .finally(() => fixing.delete(source)));
    }
    return fixing.get(source);
  }
  function showError(node, why) {
    node.dataset.state = "error";
    if (!node.isConnected) return;
    const p = document.createElement("p"); p.className = "diagram-err"; p.textContent = T("mmd.error");
    const reason = document.createElement("code"); reason.className = "diagram-why"; reason.textContent = why;
    const fix = document.createElement("button"); fix.type = "button"; fix.className = "btn ghost"; fix.textContent = T("mmd.fix");
    fix.onclick = () => window.chatUi.setPrompt(T("mmd.fixask", why));       // the person reads it and sends it: the model gets the reason, not a guess
    node.replaceChildren(p, reason, fix);
  }
  async function drawDiagrams(root) {
    for (const node of root.querySelectorAll('.diagram[data-ready="1"]:not([data-state])')) {
      const original = node.dataset.src;
      if (drawn.has(original)) { showDiagram(node, drawn.get(original)); node.dataset.state = "ok"; continue; }
      node.dataset.state = "busy";
      let code = savedFixes()[hashOf(original)] || original, why = "", ruled = false;
      const draw = async source => {
        const mermaid = await loadMermaid();
        const { svg } = await mermaid.render(`mmd-${++drawCount}`, source);
        drawn.set(original, svg);
        if (source !== original) keepFix(original, source);
        if (node.isConnected) { node.dataset.src = source; showDiagram(node, svg); node.dataset.state = "ok"; }
      };
      for (let attempt = 0; attempt <= TRIES; attempt++) {
        try {
          await draw(code);
          why = "";
          break;
        } catch (e) {
          cleanup();
          why = reasonOf(e);
          if (!ruled && window.diagramFix) {                                // what a rule can put right is put right here, before the model is asked
            ruled = true;
            let done = false;
            for (const candidate of window.diagramFix.candidates(code)) {
              try { await draw(candidate); done = true; break; } catch (e2) { cleanup(); }
            }
            if (done) { why = ""; break; }
          }
          if (attempt === TRIES || gaveUp.has(original) || !node.isConnected) break;
          if (!node.querySelector(".diagram-fixing")) { const s = document.createElement("p"); s.className = "diagram-fixing"; s.setAttribute("role", "status"); s.textContent = T("mmd.fixing"); node.replaceChildren(s); }
          const next = await repair(code, why);
          if (!next || next === code) { gaveUp.add(original); break; }
          code = next;
        }
      }
      if (why) showError(node, why);
    }
  }
  /* the model-only conversation as plain data, and the SVG a diagram was drawn as (empty when it was not): both read by export.js */
  function snapshot() {
    const items = [];
    messages.forEach((m, n) => {
      const time = (m.time || 0) / 1000;
      if (m.role === "user") items.push({ kind: "prompt", text: m.text || "", time, images: (m.images || []).filter(i => i.url).map(i => ({ name: i.name || "", url: i.url })) });
      else if (m.role === "assistant") {
        if (m.reasoning) items.push({ kind: "reasoning", turn: n, text: m.reasoning, time });
        if (m.text) items.push({ kind: "answer", turn: n, text: m.text, time });
      }
    });
    return { title: "", session: "", items };
  }
  window.chatUi = {
    addMedia: files => { if (images) addFiles(files); else status(T("ch.att.noimages")); },
    mediaOk: () => images,
    renderMarkdown: (el, text) => { el.innerHTML = markdown(text || ""); loadPictures(el); drawDiagrams(el); },
    snapshot, diagram: code => drawn.get(code) || "",
    sessionId: () => "",
    privacy: {
      get: isPrivate,
      set: on => { keep(PRIV_KEY, on ? "1" : "0"); if (on) clearTimeout(indexTimer); else indexSoon(); },
      forget: async () => {                                                        // everything the server took from this conversation
        clearTimeout(indexTimer);
        try {
          const r = await fetch("api/past/forget", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify({ id: chatId() }) });
          const j = await r.json().catch(() => ({}));
          return { ok: r.ok, json: j };
        } catch (e) { return { ok: false, json: {} }; }
      },
    },
    watchThink, paintThink, scrollDown, autosize, stamp, sourceLink,
    setPrompt: t => { prompt.value = t; autosize(); prompt.focus(); },
  };

  render();
  capabilities().then(meter);
})();

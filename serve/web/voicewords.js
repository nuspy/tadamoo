"use strict";
/* The "Your words" card of Voice and avatar > Voice conversation: names and terms the speech recognition should write the way the person does (Shan,
   TaDaMoo, a colleague's surname). The list is voice.json `custom_words` (GET and POST api/voice/custom-words, this PC only; a POST replaces the
   whole list). The voice service gives the words to whisper with every transcription (conversation, dictation, push to talk) as its initial
   prompt, like Handy does: a change reaches it within a moment, no restart. voicetab.js puts the card under the language card. */
(function () {
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const msgOf = r => {
    const e = r.data && r.data.error;
    if (typeof e === "string") return e;
    return (e && ((LANG === "it" && e.message_it) || e.message)) || (r.status === 0 ? T("cw.e.offline") : `HTTP ${r.status}`);
  };
  const MAX = 50;                                          // serve/voice_settings.py CUSTOM_WORD_MAX
  const clean = v => String(v || "").trim().replace(/[<>"'&]/g, "");

  let words = null, note = { text: "", bad: false }, busy = false;
  const ui = {};

  function paint() {
    const typed = clean(ui.input.value);
    ui.add.disabled = busy || !words || !typed || /\s/.test(typed) || typed.length > MAX;
    ui.input.disabled = busy || !words;
    ui.list.replaceChildren();
    if (words && !words.length) ui.list.append(el("p", "vt-help", T("cw.empty")));
    for (const w of words || []) {
      const chip = el("button", "cw-chip");
      chip.type = "button"; chip.disabled = busy;
      chip.setAttribute("aria-label", T("cw.remove", w));
      chip.append(el("span", "", w), el("span", "cw-x", "×"));
      chip.onclick = () => save(words.filter(x => x !== w));
      ui.list.append(chip);
    }
    ui.note.textContent = note.text; ui.note.hidden = !note.text; ui.note.dataset.bad = note.bad ? "1" : "0";
    ui.note.setAttribute("role", note.bad ? "alert" : "status");
  }

  async function save(next) {
    busy = true; note = { text: "", bad: false }; paint();
    const r = await ui.api("POST", "api/voice/custom-words", { words: next });
    busy = false;
    if (r.ok) { words = r.data.words; note = { text: T("cw.saved"), bad: false }; } else note = { text: msgOf(r), bad: true };
    paint();
    return r.ok;
  }

  async function addTyped() {
    const w = clean(ui.input.value);
    if (!w || /\s/.test(w) || w.length > MAX || !words) return;
    if (words.includes(w)) { note = { text: T("cw.duplicate", w), bad: true }; paint(); return; }
    if (await save([...words, w])) { ui.input.value = ""; paint(); ui.input.focus(); }
  }

  function build(api) {
    const box = el("section", "vt-card"), h = el("h3", "vt-h", T("cw.title"));
    h.id = "cw-h"; box.setAttribute("aria-labelledby", h.id);
    const field = el("div", "cw-field"), label = el("label", "", T("cw.word")), row = el("div", "cw-row");
    const input = el("input"), add = el("button", "primary", T("cw.add"));
    label.htmlFor = "cw-input"; input.id = "cw-input"; input.type = "text"; input.autocomplete = "off"; input.spellcheck = false; input.maxLength = MAX;
    input.placeholder = T("cw.placeholder");
    input.oninput = paint;
    input.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); addTyped(); } };
    add.type = "button"; add.onclick = addTyped;
    row.append(input, add);
    field.append(label, row, el("p", "vt-help", T("cw.word.help")));
    const list = el("div", "cw-list"); list.setAttribute("aria-label", T("cw.list"));
    const status = el("p", "vt-note"); status.id = "cw-note"; status.hidden = true;
    box.append(h, el("p", "vt-help", T("cw.intro")), field, list, status);
    Object.assign(ui, { api, input, add, list, note: status });
    return box;
  }

  function settingsCard(api) {
    const box = build(api);
    paint();
    api("GET", "api/voice/custom-words").then(r => { if (r.ok) words = r.data.words; else note = { text: msgOf(r), bad: true }; paint(); });
    return box;
  }

  window.VoiceWords = { settingsCard };
})();

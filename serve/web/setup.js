"use strict";
/* The setup wizard: TaDaMoo's settings one after the other, each with a default, on two paths (the local engine or a cloud service).
   Opened by the Setup button in the bar and by ?setup=1 (the installer's last page starts the app with it).
   Every step can be passed with Next as it is; the model, the voice and the avatar can be skipped. The answers are kept as a draft on the
   server at every step (GET/POST api/setup, serve/setup_api.py), so a person who starts again finds them; the API keys stay in this page
   only. The downloads start during the wizard (POST api/setup/queue) and run one after the other; the settings are written only by Save,
   at the end (POST api/setup/apply). The page is built from elements: everything the server says enters it as text. */
(() => {
  const STEPS = ["welcome", "path", "folders", "model", "primary", "voice", "avatar", "connectors", "assistant", "summary"];
  const ENGINE_ONLY = new Set(["folders", "model"]);
  const LANGS = { it: "Italian", en: "English", fr: "French", de: "German", es: "Spanish", pt: "Portuguese", ja: "Japanese", zh: "Chinese", hi: "Hindi",
    hu: "Hungarian", ru: "Russian", nl: "Dutch", pl: "Polish", tr: "Turkish", ko: "Korean", ar: "Arabic", cs: "Czech" };
  const LEVELS = { plan: ["Plan only", "It plans and explains, but does nothing."], read_only: ["Read only", "It may read files and pages, never change them."],
    default: ["Ask first", "It asks you before it changes anything."], auto: ["Do it alone", "It does what is needed without asking. Fastest, but trust it first."] };
  const FAMILIES = [["all", "All"], ["qwen3.8", "Qwen3.8"], ["qwen4", "Qwen4"], ["deepseek", "DeepSeek"]];
  const VAD = "silero-vad-v4", AVATAR = "musetalk-v15";
  const GOOGLE_STEPS = [
    "Open console.cloud.google.com and create a project (any name).",
    "In “APIs & Services → Library”, turn on the APIs you want: Gmail, Calendar, Drive, Docs, Sheets, Slides, People (contacts), Tasks.",
    "In “OAuth consent screen”, choose External, fill in the app name and your email, and add your own Google address under Test users.",
    "In “Credentials → Create credentials → OAuth client ID”, choose Desktop app. Copy the client ID and the client secret.",
    "In TaDaMoo, open Connectors, install “google-services”, and paste the two values when it asks.",
    "Press “Add account”: a Google page opens, you sign in and allow access. Done.",
    "While the app stays in Testing mode, Google asks you to sign in again every 7 days. Publishing the app (even unverified) removes this.",
  ];
  const GB = n => n == null ? "?" : nfmt(n / 2 ** 30, n >= 10 * 2 ** 30 ? 0 : 1) + " GB";
  const count = n => n >= 1e6 ? nfmt(n / 1e6, 1) + "M" : n >= 1e3 ? nfmt(n / 1e3, 0) + "k" : String(n);
  let S = null;            // {info, step, a (answers), keys, hf, filter, uncensored, test, applied, poll}

  // an element: `text` is its text, `class` its class, any other key an attribute (true: present, false or null: left out); children are nodes or text
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === "text") e.textContent = v;
      else if (k === "class") e.className = v;
      else e.setAttribute(k, v === true ? "" : String(v));
    }
    for (const c of kids.flat(Infinity)) if (c != null && c !== false && c !== "") e.append(c instanceof Node ? c : String(c));
    return e;
  }
  const btn = (text, act, cls = "", extra = {}) => h("button", { type: "button", class: "btn " + cls, "data-su": act, text, ...extra });
  const help = text => h("p", { class: "help", text });
  const link = (text, href) => h("a", { href, target: "_blank", rel: "noopener", text });

  async function api(path, body) {
    const r = await fetch(path, body === undefined ? { cache: "no-store", headers: authHeaders() } :
      { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    return { r, j };
  }
  const errOf = (r, j) => (j && j.error && (j.error.message || j.error.text)) || `HTTP ${r.status}`;

  function dialog() {
    let d = document.getElementById("su");
    if (d) return d;
    d = h("dialog", { id: "su", class: "wz su", "aria-labelledby": "su-h" },
      h("form", { method: "dialog", novalidate: true, class: "wz-form" },
        h("header", { class: "wz-head" },
          h("div", {}, h("h2", { id: "su-h", text: "Set up TaDaMoo" }), h("p", { class: "wz-stepno", id: "su-stepno" }), h("div", { class: "su-dots", id: "su-dots", "aria-hidden": "true" })),
          h("button", { value: "cancel", class: "btn ghost wz-x", id: "su-x", "aria-label": "Close the setup wizard", text: "Close" })),
        h("div", { class: "wz-body", id: "su-body", tabindex: "-1" }),
        h("p", { class: "su-dl", id: "su-dl", role: "status", "aria-live": "polite", hidden: true }),
        h("footer", { class: "wz-foot" }, h("p", { class: "setstatus wz-msg", id: "su-msg", role: "status", "aria-live": "polite" }),
          btn("Back", "back", "ghost"), btn("Next", "next", "primary"))));
    document.body.append(d);
    d.addEventListener("click", e => {
      const b = e.target.closest("[data-su]");
      if (!b || b.disabled) return;
      const act = b.dataset.su;
      if (act === "back") go(S.step - 1);
      else if (act === "next") next();
      else if (act === "fresh") fresh();
      else if (act === "test") testKey(b.dataset.which);
      else if (act === "refresh") loadModels(true);
      else if (act === "save") save();
      else if (act === "cancel-dl") api("api/setup/queue/cancel", {}).then(({ j }) => paintQueue(j));
      else if (act === "connect") connect(b.dataset.q);
      else if (act === "avatar") openAvatarMaker();
      else if (act === "family") { S.filter = b.dataset.f; paint(); }
      else if (act === "drive") { S.a.models_dir = b.dataset.dir; S.a.voice_dir = b.dataset.dir + sep() + "voice"; paint(); }
      else if (act === "close") d.close();
    });
    d.addEventListener("change", onInput);
    d.addEventListener("input", onInput);
    d.addEventListener("close", () => { if (S) { clearInterval(S.poll); if (!S.applied) keep(); } });
    return d;
  }
  const sep = () => (S.a.models_dir || "").includes("/") && !(S.a.models_dir || "").includes("\\") ? "/" : "\\";
  const msg = (text, kind) => { const m = document.getElementById("su-msg"); m.textContent = text || ""; m.dataset.kind = kind || ""; };

  /* ---- opening: the facts, the defaults, the draft of an earlier run ---- */
  async function open() {
    const d = dialog();
    if (!d.open) d.showModal();
    msg("Loading…");
    const { r, j } = await api("api/setup");
    if (!r.ok) { msg(errOf(r, j), "err"); return; }
    const def = j.defaults, draft = j.draft && j.draft.answers ? j.draft : null;
    S = { info: j, step: draft ? Math.max(0, Math.min(STEPS.length - 1, draft.step || 0)) : 0, keys: { cloud: "", backup: "" }, hf: null,
          filter: "all", uncensored: false, test: {}, applied: null, resumed: !!draft, poll: 0,
          a: { path: def.path, models_dir: def.models_dir, voice_dir: def.path === "engine" ? def.voice_dir : def.voice_dir_cloud, model: null, model_ack: true,
               primary: def.primary, cloud: def.cloud, cloud_model: def.cloud_model, backup_on: false,
               backup: def.backup, backup_model: def.backup_model, voice: def.voice, language: def.language, stt: def.stt, tts: def.tts,
               voice_dl: true, avatar_download: def.avatar_download, avatar_make: false,
               connectors: [], persona: def.persona, level: def.level, ...(draft ? draft.answers : {}) } };
    msg("");
    loadModels(false);
    S.poll = setInterval(tick, 3000);
    paintQueue(j.queue);
    go(S.step, true);
  }
  async function fresh() {
    await api("api/setup/forget", {});
    clearInterval(S.poll);
    S = null;
    open();
  }
  function keep() { api("api/setup/draft", { draft: { step: S.step, answers: S.a } }); }

  /* ---- moving between steps ---- */
  const shown = step => !(ENGINE_ONLY.has(STEPS[step]) && S.a.path !== "engine");
  const visible = () => STEPS.map((_, i) => i).filter(shown);
  function go(step, first) {
    const dir = step < S.step ? -1 : 1;
    while (step > 0 && step < STEPS.length - 1 && !shown(step)) step += dir;
    S.step = Math.max(0, Math.min(STEPS.length - 1, step));
    if (!first) keep();
    paint();
    if (!first) document.getElementById("su-body").focus();
  }
  async function next() {
    const name = STEPS[S.step], a = S.a;
    msg("");
    if (name === "model" && a.model === null) a.model = "";
    if (name === "model" && a.model) {
      if (!a.model_ack) { msg("Tick the box to download it, or choose “Do not download a model now”.", "err"); return; }
      const m = (S.hf && S.hf.models || []).find(x => x.id === a.model);
      if (!m) { msg("That model is no longer in the list: choose it again.", "err"); return; }
      if (!await queue([{ id: m.id, name: m.name, dest: a.models_dir }])) return;
    }
    if (name === "primary" && a.primary === "cloud" && !S.keys.cloud && !hasKey(a.cloud)) {
      msg("Paste the API key of " + kindLabel(a.cloud) + ", or choose another way to answer.", "err"); return;
    }
    if (name === "voice" && a.voice && a.voice_dl) {
      const items = voiceItems();
      if (items.length && !await queue(items)) return;
    }
    if (name === "avatar" && a.avatar_download && !installed("avatar", AVATAR)) {
      if (!await queue([{ id: AVATAR, name: "MuseTalk", dest: a.voice_dir, noncommercial: true }])) return;
    }
    go(S.step + 1);
  }
  async function queue(items) {
    const { r, j } = await api("api/setup/queue", { items });
    if (!r.ok) { msg(errOf(r, j), "err"); return false; }
    paintQueue(j);
    return true;
  }
  const installed = (service, id) => ((S.info.voice[service] || []).find(m => m.id === id) || {}).installed;
  function voiceItems() {
    const a = S.a, out = [];
    for (const [service, id] of [["stt", a.stt], ["tts", a.tts]]) {
      const m = (S.info.voice[service] || []).find(x => x.id === id);
      if (m && !m.installed) out.push({ id, name: m.name, dest: a.voice_dir, noncommercial: !!m.noncommercial });
    }
    out.push({ id: VAD, name: "Voice activity detector", dest: a.voice_dir });
    return out;
  }
  const kindLabel = k => ((S.info.llm.kinds.find(x => x.type === k)) || {}).label || k;
  const hasKey = k => S.info.llm.providers.some(p => p.type === k && p.has_key);

  /* ---- painting ---- */
  function paint() {
    const name = STEPS[S.step], vis = visible(), pos = vis.indexOf(S.step) + 1;
    document.getElementById("su-stepno").textContent = `Step ${pos} of ${vis.length}`;
    document.getElementById("su-dots").replaceChildren(...vis.map(i => h("span", { "data-on": String(i === S.step), "data-done": String(i < S.step) })));
    document.getElementById("su-body").replaceChildren(...[({ welcome, path, folders, model, primary, voice, avatar, connectors, assistant, summary })[name]()].flat(Infinity).filter(Boolean));
    const back = document.querySelector("#su [data-su=back]"), nx = document.querySelector("#su [data-su=next]");
    back.hidden = S.step === 0 || !!S.applied;
    nx.hidden = name === "summary";
    nx.textContent = S.step === 0 ? "Start" : "Next";
  }
  const radio = (name, value, cur, label, sub, disabled = false) =>
    h("label", { class: "su-opt" }, h("input", { type: "radio", name, value, checked: String(cur) === String(value), disabled }),
      h("span", {}, h("b", { text: label }), sub ? h("small", { text: sub }) : null));
  const check = (key, label, sub = "", on = S.a[key]) =>
    h("label", { class: "wz-check su-check" }, h("input", { type: "checkbox", "data-k": key, checked: !!on }),
      h("span", {}, label, sub ? h("small", { text: sub }) : null));
  const field = (id, label, control, sub) => h("div", { class: "field" }, h("label", { for: id, text: label }), control, sub ? help(sub) : null);
  const select = (id, key, options, cur) => h("select", { id, "data-k": key }, options.map(([v, l]) => h("option", { value: v, selected: v === cur, text: l })));
  const kv = rows => h("dl", { class: "kv wz-kv" }, rows.map(([k, v]) => [h("dt", { text: k }), h("dd", { text: v })]));

  function welcome() {
    const hw = S.info.hardware;
    const gpu = hw.gpu ? `${hw.gpu}, ${GB(hw.vram)} of video memory` : "no NVIDIA graphics card found";
    return [h("p", { class: "su-lead", text: "This wizard sets up TaDaMoo in a few short steps. Every choice already has a value that suits this PC: you can just press Next." }),
      h("p", {}, "Nothing is changed until you press ", h("b", { text: "Save" }), " on the last step. Large downloads start along the way and keep going in the background."),
      h("h3", { text: "This PC" }),
      kv([["Graphics card", gpu], ["Memory", GB(hw.ram)], ["Local engine", hw.engine_installed ? "installed" : "not installed (cloud only)"]]),
      S.resumed ? h("p", { class: "setnote" }, "Your answers from last time are back. ", btn("Start over with the defaults", "fresh", "ghost su-inline")) : null];
  }

  function path() {
    const hw = S.info.hardware, a = S.a;
    const engineHelp = !hw.engine_installed ? "Not installed in this copy of TaDaMoo." : !hw.blackwell ?
      "This PC has no NVIDIA RTX 50-series card: the engine will not start here." : "Private: your conversations never leave this PC. Needs a big download (20 to 400 GB).";
    return [h("h3", { text: "Where should TaDaMoo think?" }),
      help("The “brain” is a language model. It can run on this PC or on an online service."),
      h("fieldset", { class: "su-group" }, radio("path", "engine", a.path, "On this PC, with the local engine", engineHelp, !hw.engine_installed),
        radio("path", "cloud", a.path, "Online, with a cloud service", "Quick to start, no big download. A free service answers; your messages travel to it.")),
      help("You can change this later in Models.")];
  }

  function folders() {
    const best = S.info.drives.slice().sort((x, y) => y.free - x.free);
    return [h("h3", { text: "Where to keep the models" }),
      help("Model files are big. Pick a disk with plenty of free space; the folder is created if it is missing."),
      field("su-mdir", "Models folder", h("input", { id: "su-mdir", "data-k": "models_dir", value: S.a.models_dir, spellcheck: "false" })),
      h("div", { class: "su-drives" }, best.map(d => h("button", { type: "button", class: "btn su-drive", "data-su": "drive", "data-dir": d.root.replace(/[\\/]$/, "") + sep() + "TaDaMoo" + sep() + "models" },
        h("b", { text: d.root }), h("small", { text: GB(d.free) + " free" })))),
      field("su-vdir", "Voice models folder", h("input", { id: "su-vdir", "data-k": "voice_dir", value: S.a.voice_dir, spellcheck: "false" }))];
  }

  /* ---- the model: ready .basalt files on Hugging Face ---- */
  async function loadModels(refresh) {
    const { r, j } = await api("api/setup/models" + (refresh ? "?refresh=1" : ""));
    if (!S) return;
    S.hf = r.ok ? j : { loading: false, models: [], error: errOf(r, j) };
    if (!S.hf.loading && S.a.model === null) S.a.model = pickDefault();
    if (STEPS[S.step] === "model") paint();
  }
  const budget = () => (S.info.hardware.vram || 0) + 0.8 * (S.info.hardware.ram || 0);
  const fits = m => m.size <= budget();
  function pickDefault() {
    const list = (S.hf.models || []).filter(m => !m.uncensored);
    if (!list.length) return "";
    const repo = list[0].repo;                                   // the most downloaded repository: its biggest file that fits
    const same = list.filter(m => m.repo === repo && fits(m)).sort((x, y) => y.size - x.size);
    return (same[0] || list.find(fits) || { id: "" }).id;
  }
  function model() {
    const hf = S.hf;
    const skip = radio("model", "", S.a.model || "", "Do not download a model now", "You can download one later in Models, or use models you already have.");
    if (!hf || (hf.loading && !(hf.models || []).length)) return [h("h3", { text: "Choose a model" }), h("fieldset", { class: "su-group" }, skip),
      h("p", { class: "su-wait", role: "status", text: "Looking for ready models on Hugging Face… this takes about a minute the first time." })];
    const rows = (hf.models || []).filter(m => (S.filter === "all" || m.family === S.filter) && (S.uncensored || !m.uncensored || m.id === S.a.model));
    const pick = (hf.models || []).find(m => m.id === S.a.model);
    return [h("h3", { text: "Choose a model" }),
      help(`These models are ready to use, nothing to convert. The most downloaded come first. “Fits” means it should fit in this PC's memory (${GB(budget())}).`),
      hf.error ? h("p", { class: "setnote warnnote", text: hf.error }) : null,
      h("div", { class: "su-chips", role: "group", "aria-label": "Model family" },
        FAMILIES.map(([f, l]) => btn(l, "family", "su-chip", { "data-f": f, "aria-pressed": String(S.filter === f) })), btn("Refresh", "refresh", "ghost su-chip")),
      check("_unc", "Show uncensored models", "", S.uncensored),
      h("fieldset", { class: "su-group su-models" }, skip,
        rows.map(m => radio("model", m.id, S.a.model, m.name, `${m.family_label} · ${GB(m.size)} · ${fits(m) ? "fits" : "too big for this PC"} · ${count(m.downloads)} downloads · ${m.repo}${m.uncensored ? " · uncensored: answers harmful requests too" : ""}`))),
      pick ? [h("p", { class: "help" }, "Licence: ", link(pick.license || "see the model page", pick.url), `. The download (${GB(pick.size)}) starts when you press Next and goes on in the background.`),
        check("model_ack", "Download it now and accept its licence")] : null];
  }

  /* ---- who answers ---- */
  function primary() {
    const a = S.a, engine = a.path === "engine", cloud = a.primary === "cloud";
    return [h("h3", { text: "Who answers you" }),
      help("This is the main model: Chat, voice and the agent use it. You can leave it as it is and choose later in Models > Providers."),
      h("fieldset", { class: "su-group" }, radio("primary", "keep", a.primary, "Leave it as it is", "Nothing is changed: the provider already set in TaDaMoo, or none yet."),
        engine ? radio("primary", "local", a.primary, "The local engine", "The model on this PC. Private and free; it must be loaded first.") : null,
        radio("primary", "cloud", cloud ? "cloud" : "", "A cloud service", "OrcaRouter is preset: free models (DeepSeek, GLM and others) with a speed limit.")),
      cloud ? keyBlock("cloud") : null,
      check("backup_on", "Add a backup service", "If the main model does not answer, TaDaMoo asks this one."),
      a.backup_on ? keyBlock("backup") : null,
      help("Keys are saved only when you press Save, and never leave this PC except to their own service.")];
  }
  function keyBlock(which) {
    const a = S.a, kind = a[which], k = S.info.llm.kinds.find(x => x.type === kind) || {}, t = S.test[which];
    return h("div", { class: "su-key" },
      field(`su-${which}-kind`, "Service", select(`su-${which}-kind`, which, S.info.llm.kinds.map(x => [x.type, x.label]), kind)),
      field(`su-${which}-model`, "Model", h("input", { id: `su-${which}-model`, "data-k": which + "_model", value: a[which + "_model"], spellcheck: "false" })),
      field(`su-${which}-key`, "API key", h("input", { id: `su-${which}-key`, type: "password", autocomplete: "off", "data-key": which, value: S.keys[which],
        placeholder: hasKey(kind) ? "already saved: leave empty to keep it" : "paste the key here" })),
      k.console ? h("p", { class: "help" }, "No key yet? ", link("Create a free account and a key", k.console), ", then paste it here.") : null,
      h("div", { class: "setactions" }, btn("Try it", "test", "", { "data-which": which }), h("span", { class: "su-test", "data-kind": t ? (t.ok ? "ok" : "err") : "", text: t ? t.text : "" })));
  }
  async function testKey(which) {
    const a = S.a, kind = a[which], body = { type: kind, model: a[which + "_model"], api_key: S.keys[which] };
    const saved = S.info.llm.providers.find(p => p.type === kind);
    if (!body.api_key && saved) body.id = saved.id;
    S.test[which] = { ok: false, text: "Trying…" }; paint();
    const { r, j } = await api("api/llm/try", body);
    S.test[which] = r.ok && j.ok ? { ok: true, text: `It answers (${nfmt(j.ms || 0, 0)} ms).` } : { ok: false, text: "It does not answer: " + (j.error ? (j.error.message || j.error) : errOf(r, j)) };
    paint();
  }

  /* ---- voice, avatar ---- */
  function voice() {
    const a = S.a, V = S.info.voice;
    const opts = list => list.map(m => [m.id, `${m.name} · ${GB(m.size)}${m.installed ? " · installed" : ""}${m.noncommercial ? " · non-commercial" : ""}`]);
    const tts = (V.tts || []).find(m => m.id === a.tts) || {};
    if (!a.voice) return [h("h3", { text: "Talk with TaDaMoo" }), check("voice", "Use the voice", "Speak to TaDaMoo and hear its answers."),
      help("You can turn the voice on later in Models › Voice services.")];
    return [h("h3", { text: "Talk with TaDaMoo" }), check("voice", "Use the voice", "Speak to TaDaMoo and hear its answers."),
      field("su-lang", "Your language", select("su-lang", "language", S.info.languages.map(c => [c, LANGS[c] || c]), a.language)),
      field("su-stt", "Listening (speech to text)", select("su-stt", "stt", opts(V.stt || []), a.stt), "Small is a good balance. Bigger understands better but is slower."),
      field("su-tts", "Speaking (text to speech)", select("su-tts", "tts", opts(V.tts || []), a.tts),
        S.info.hardware.nvidia ? "XTTS v2 sounds natural and can copy a voice. It uses the graphics card." : "Kokoro is light and runs well without an NVIDIA card."),
      check("voice_dl", "Download the voice models now and accept their licences",
        `Listening: MIT. Speaking: ${tts.license || "see Models"}${tts.noncommercial ? ", for non-commercial use only" : ""}. They download in the background while you go on.`)];
  }
  function avatar() {
    const m = (S.info.voice.avatar || []).find(x => x.id === AVATAR) || {};
    return [h("h3", { text: "A face for TaDaMoo (optional)" }),
      help("The avatar is an animated face that speaks with TaDaMoo's voice, on the PC, the web page and the phone."),
      check("avatar_download", `Download the avatar model (MuseTalk, ${GB(m.size)}) and accept its licence`,
        m.installed ? "Already installed." : "Needs an NVIDIA graphics card. Its licence allows non-commercial use only."),
      check("avatar_make", "Open the avatar maker when setup ends", "You give a photo; a voice sample and a short video are optional.")];
  }

  /* ---- connectors, assistant ---- */
  function connectors() {
    const on = new Set(S.a.connectors);
    return [h("h3", { text: "Connect your apps (optional)" }),
      help("Tick what you use. After Save, each one gets a button that opens it in Connectors, where you install it and sign in."),
      h("div", { class: "su-conn" }, S.info.connectors.map(c => c.builtin ?
        h("div", { class: "su-copt" }, h("span", { class: "su-built", text: "✓" }), h("span", {}, h("b", { text: c.name }), h("small", { text: c.what }))) :
        h("label", { class: "su-copt" }, h("input", { type: "checkbox", "data-c": c.id, checked: on.has(c.id) }), h("span", {}, h("b", { text: c.name }), h("small", { text: c.what }))))),
      h("details", { class: "su-google" }, h("summary", { text: "How to connect Google" }), h("ol", {}, GOOGLE_STEPS.map(s => h("li", { text: s }))))];
  }
  function assistant() {
    const a = S.a, names = S.personas || [];
    if (!S.personas) loadPersonas();
    return [h("h3", { text: "How TaDaMoo behaves" }),
      field("su-persona", "Personality for the voice", select("su-persona", "persona", [["", "None (plain assistant)"], ...names.map(p => [p.slug, p.name])], a.persona || ""),
        "A personality has its own name, character and voice. You can make more in Settings."),
      h("fieldset", { class: "su-group" }, h("legend", { text: "How much may it do alone?" }), S.info.levels.map(l => radio("level", l, a.level, LEVELS[l][0], LEVELS[l][1])))];
  }
  async function loadPersonas() {
    const { r, j } = await api("api/persona-names");
    S.personas = r.ok ? j.personas || [] : [];
    if (STEPS[S.step] === "assistant") paint();
  }

  /* ---- summary and save ---- */
  function summary() {
    const a = S.a, m = (S.hf && S.hf.models || []).find(x => x.id === a.model);
    const rows = [
      ["Where it thinks", a.path === "engine" ? "On this PC" : "Online"],
      ...(a.path === "engine" ? [["Models folder", a.models_dir], ["Model", m ? `${m.name} (${GB(m.size)})` : "none for now"]] : []),
      ["Main model", a.primary === "keep" ? "As it is now" : a.primary === "local" ? "The local engine" : `${kindLabel(a.cloud)}, ${a.cloud_model}`],
      ["Backup", a.backup_on ? `${kindLabel(a.backup)}, ${a.backup_model}` : "none"],
      ["Voice", a.voice ? `${LANGS[a.language] || a.language}; ${a.stt}, ${a.tts}` : "off"],
      ["Avatar", a.avatar_download ? "MuseTalk" : "off"],
      ["Apps to connect", a.connectors.length ? S.info.connectors.filter(c => a.connectors.includes(c.id)).map(c => c.name.split(" (")[0]).join(", ") : "none"],
      ["Personality", a.persona || "none"], ["Permission", LEVELS[a.level] ? LEVELS[a.level][0] : a.level],
    ];
    const done = S.applied;
    const sum = kv(rows);
    sum.classList.add("su-sum");
    return [h("h3", { text: done ? "Saved" : "Check and save" }), sum,
      done ? results(done) : [h("div", { class: "setactions" }, btn("Save settings", "save", "primary")),
        help("Downloads keep going after you close this window. You can run this wizard again from the Setup button at the top.")]];
  }
  function results(done) {
    const conn = done.connectors || [];
    return [h("ul", { class: "su-res" }, done.results.map(x => h("li", { "data-ok": String(x.ok), text: `${x.ok ? "✓" : "✕"} ${x.text}` }))),
      conn.length ? [h("h3", { text: "Connect your apps" }), help("Each button opens Connectors with the app already searched."),
        h("div", { class: "su-drives" }, conn.map(c => btn(c.name.split(" (")[0], "connect", "", { "data-q": c.query })))] : null,
      S.a.path === "engine" ? help("When the model has downloaded, open Models and press “Configuration wizard”: it finds the best memory settings for this PC.") : null,
      h("div", { class: "setactions" }, S.a.avatar_make ? btn("Make an avatar", "avatar") : null, btn("Finish", "close", "primary"))];
  }
  async function save() {
    const b = document.querySelector("#su [data-su=save]");
    if (b) b.disabled = true;
    msg("Saving…");
    const { r, j } = await api("api/setup/apply", { answers: S.a, keys: S.keys });
    if (!r.ok) { msg(errOf(r, j), "err"); if (b) b.disabled = false; return; }
    S.applied = j;
    S.keys = { cloud: "", backup: "" };
    const bad = j.results.filter(x => !x.ok).length;
    msg(bad ? `${bad} part(s) could not be saved: see the list.` : "All saved.", bad ? "err" : "ok");
    paint();
    document.dispatchEvent(new CustomEvent("tadamoo:setup-saved"));
  }
  function connect(q) {
    document.getElementById("su").close();
    if (window.connectorsUi) connectorsUi.open("mcp_server", q);
  }
  function openAvatarMaker() {
    document.getElementById("su").close();
    view("voice");
    let tries = 0;
    const t = setInterval(() => {
      const b = document.getElementById("va-new");
      if (b || ++tries > 40) { clearInterval(t); if (b) { b.scrollIntoView({ block: "center" }); b.click(); } }
    }, 250);
  }

  /* ---- the downloads line ---- */
  async function tick() {
    if (!S) return;
    const { r, j } = await api("api/setup/queue");
    if (r.ok) paintQueue(j);
    if (S && S.hf && S.hf.loading) loadModels(false);
  }
  function paintQueue(q) {
    const line = document.getElementById("su-dl");
    if (!line || !q) return;
    const items = q.items || [], cur = q.current, wait = items.filter(i => i.state === "waiting").length;
    const failed = items.filter(i => i.state === "failed"), done = items.filter(i => i.state === "done").length;
    if (!items.length) { line.hidden = true; return; }
    const pct = cur && cur.bytes_total ? Math.floor(100 * cur.bytes_done / cur.bytes_total) : null;
    const parts = [];
    if (cur) parts.push(`Downloading ${cur.name}${pct != null ? `: ${pct}%` : ""}${cur.speed_bps ? ` · ${nfmt(cur.speed_bps / 2 ** 20, 0)} MB/s` : ""}`);
    if (wait) parts.push(`${wait} waiting`);
    if (done) parts.push(`${done} done`);
    for (const f of failed) parts.push(`${f.name} failed: ${f.error}`);
    line.hidden = false;
    const bar = pct != null ? h("span", { class: "su-bar" }, h("span", {})) : null;
    if (bar) bar.firstChild.style.width = pct + "%";
    line.replaceChildren(h("span", { text: parts.join(" · ") }), cur || wait ? btn("Stop downloads", "cancel-dl", "ghost su-inline") : null, bar || "");
  }

  function onInput(e) {
    const el = e.target, a = S.a;
    if (el.name === "path") { a.path = el.value; if (a.path === "cloud" && a.primary === "local") { a.primary = "cloud"; } if (a.path === "engine" && a.primary !== "keep") a.primary = "local";
      a.voice_dir = a.path === "engine" ? S.info.defaults.voice_dir : S.info.defaults.voice_dir_cloud; paint(); }
    else if (el.name === "model") { a.model = el.value; paint(); }
    else if (el.name === "primary") { a.primary = el.value; paint(); }
    else if (el.name === "level") a.level = el.value;
    else if (el.dataset.k === "_unc") { S.uncensored = el.checked; paint(); }
    else if (el.dataset.key) S.keys[el.dataset.key] = el.value.trim();
    else if (el.dataset.c) { const set = new Set(a.connectors); el.checked ? set.add(el.dataset.c) : set.delete(el.dataset.c); a.connectors = [...set]; }
    else if (el.dataset.k) {
      const k = el.dataset.k;
      a[k] = el.type === "checkbox" ? el.checked : el.value;
      if (k === "cloud" || k === "backup") { a[k + "_model"] = (S.info.llm.kinds.find(x => x.type === el.value) || {}).model || ""; S.test[k] = null; }
      if (k === "models_dir" && e.type === "change") a.voice_dir = el.value.replace(/[\\/]+$/, "") + sep() + "voice";
      if (el.type === "checkbox" || el.tagName === "SELECT" || k === "models_dir" && e.type === "change") paint();
    }
  }

  window.TadamooSetup = { open };
  function start() {
    const b = document.getElementById("setup-open");
    if (b) b.addEventListener("click", open);
    if (new URLSearchParams(location.search).get("setup") === "1") open();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

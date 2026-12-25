"use strict";
/* Wallet: what the agent may use for purchases and bookings (cards, personal data, logins, secrets in the vault) and how much it may spend
   on its own (the payment systems and their limits). A value goes in and never comes out: the server shows which fields are set and the
   last four digits of a card. Turning on automatic payments is the three dialogs of the design, in order, and the server checks the
   declaration again. Everything the server says is put in the page as text. */
(() => {
  const root = document.getElementById("wl-root"), dlg = document.getElementById("wl-wizard");
  if (!root || !dlg) return;
  const live = document.getElementById("wl-live");              // the one place a screen reader is told of a result; the page itself is not a live region
  let data = null, authn = null, authnCam = null, authnPoll = 0, editing = null, sysForm = null, note = "", noteBad = false, wizard = null, vaultFilter = "all", vaultSearch = "", shown = "";
  const again = new Map();                                    // press-again buttons: key -> timer

  const h = (tag, cls, ...kids) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    kids.flat().forEach(k => { if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k))); });
    return e;
  };
  const btn = (text, cls, fn) => { const b = h("button", "btn " + (cls || ""), text); b.type = "button"; b.onclick = fn; return b; };
  const label = (key, prefix) => { const t = T(prefix + key); return t === prefix + key ? key : t; };
  const when = ts => new Date(ts * 1000).toLocaleDateString(LANG === "it" ? "it-IT" : "en-GB", { day: "numeric", month: "short", year: "numeric" });
  const ends = w => w.expires_at ? T("wl.until", when(w.expires_at)) : T("wl.until.none");
  const stopLine = (name, w) => w.no_cumulative_cap ? T("wl.stop.line.nocap", name, w.per_payment, w.spent, ends(w)) : T("wl.stop.line", name, w.per_payment, w.cumulative, w.spent, w.remaining, ends(w));

  async function call(method, path, payload) {
    try {
      const r = await fetch(path, { method, cache: "no-store", headers: { ...(payload ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: payload ? JSON.stringify(payload) : undefined });
      let body = {};
      try { body = await r.json(); } catch (e) { /* no body */ }
      return { ok: r.ok, status: r.status, data: body };
    } catch (e) { return { ok: false, status: 0, data: {} }; }
  }
  const why = r => (r.status === 0 ? T("wl.e.offline") : ((r.data.error || {}).message || `HTTP ${r.status}`));
  function say(text, bad) {
    note = text; noteBad = !!bad;
    const n = root.querySelector(".wl-note"); if (n) { n.textContent = note; n.dataset.bad = noteBad ? "1" : ""; n.hidden = !note; }
    if (live) { live.textContent = ""; setTimeout(() => { live.textContent = note; }, 50); }
  }
  const field = (labelText, input, help) => {
    const id = input.id || (input.id = "wl-f-" + Math.random().toString(36).slice(2, 8));
    const l = h("label", "", labelText); l.htmlFor = id;
    return h("div", "field", l, input, help ? h("p", "help", help) : null);
  };
  const textInput = (value, opts = {}) => {
    const i = h("input"); i.type = opts.type || "text"; i.value = value || ""; i.autocomplete = "off"; i.spellcheck = false;
    if (opts.mode) i.inputMode = opts.mode;
    if (opts.placeholder) i.placeholder = opts.placeholder;
    if (opts.disabled) i.disabled = true;
    return i;
  };
  const select = (options, value, disabled) => {
    const s = h("select", "", options.map(([v, t]) => Object.assign(h("option", "", t), { value: v })));
    s.value = value; s.disabled = !!disabled; return s;
  };
  function pressAgain(key, button, text, again_text, run) {
    button.onclick = () => {
      if (again.has(key)) { clearTimeout(again.get(key)); again.delete(key); run(); return; }
      button.textContent = again_text;
      again.set(key, setTimeout(() => { again.delete(key); button.textContent = text; }, 4000));
    };
    return button;
  }

  /* ---- the banner: automatic payments are on, and the kill switch ---- */
  function banner() {
    const on = (data.systems || []).filter(s => s.waiver);
    if (!on.length) return null;
    const box = h("section", "sec wl-sec wl-on", h("div", "sh", h("b", "", T("wl.stop.t"))));
    const body = h("div", "wl-body", on.map(s => h("p", "", stopLine(s.name, s.waiver))));
    body.append(btn(T("wl.stop.btn"), "primary", async () => {
      const r = await call("POST", "api/wallet/revoke", {});
      if (r.ok) { say(T("wl.stopped")); await load(); } else say(why(r), true);
    }));
    box.append(body);
    return box;
  }

  /* ---- the vault ---- */
  async function revealed(id, field) {
    const r = await call("POST", "api/wallet/reveal", { id, field });
    if (!r.ok) { say(why(r), true); return null; }
    return r.data.value;
  }
  async function copy(id, field) {
    const v = await revealed(id, field);
    if (v === null) return;
    try { await navigator.clipboard.writeText(v); say(T("wl.copied")); } catch (e) { say(T("wl.copy.fail"), true); }
  }
  function generated(length = 20) {                                  // random from the browser's own source, with every kind of character
    const sets = ["abcdefghijkmnopqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "!@#$%^&*-_=+?"];
    const all = sets.join("");
    const pick = s => s[crypto.getRandomValues(new Uint32Array(1))[0] % s.length];
    const out = sets.map(pick);
    while (out.length < length) out.push(pick(all));
    for (let i = out.length - 1; i > 0; i--) { const j = crypto.getRandomValues(new Uint32Array(1))[0] % (i + 1); [out[i], out[j]] = [out[j], out[i]]; }
    return out.join("");
  }
  function entryCard(en) {
    const lines = [];
    const order = data.kinds[en.kind] || [], rank = n => (order.includes(n) ? order.indexOf(n) : order.length);
    lines.push(h("ul", "wl-chips", Object.entries(en.fields).sort((a, b) => rank(a[0]) - rank(b[0])).map(([n, hint]) => h("li", "", label(n, "wl.field."), hint === "set" ? "" : ` ${hint}`))));
    const sites = en.hosts.includes("*") || !en.hosts.length ? T("wl.anywhere") : en.hosts.join(", ");
    const facts = [`${T("wl.hosts")}: ${sites}`];
    if (en.kind === "login") facts.push(`${T("wl.sf")}: ${T("wl.sf." + (en.second_factor || "none"))}`);
    if (en.kind === "card") facts.push(`${T("wl.cardkind." + en.card_kind)}${en.currency ? " · " + en.currency : ""}`, T(en.guard ? "wl.guard.on" : "wl.guard.off"));
    const del = pressAgain("del:" + en.id, btn(T("wl.delete"), "ghost", () => {}), T("wl.delete"), T("wl.delete.again"), async () => {
      const r = await call("POST", "api/wallet/entry/delete", { id: en.id });
      if (r.ok) { say(T("wl.deleted")); await load(); } else say(why(r), true);
    });
    return h("li", "wl-card",
      h("div", "wl-head", h("b", "", en.label), h("span", "wl-tag", T("wl.kind." + en.kind)), h("code", "wl-id", en.id)),
      lines, h("p", "wl-facts", facts.join(" · ")), ...entryRisks(en).map(([, text]) => riskLabel(text)),
      h("div", "wl-actions", btn(T("wl.edit"), "", () => { editing = { id: en.id, kind: en.kind, isNew: false, en }; draw(); }),
        ...(en.kind === "login" ? [btn(T("wl.copy.user"), "ghost", () => copy(en.id, "username")), btn(T("wl.copy.pw"), "ghost", () => copy(en.id, "password"))] : []), del));
  }
  /* the settings of an entry that raise a risk: each is a label wherever it is on, and is asked about twice when it is set */
  const entryRisks = e => {
    const out = [];
    if (e.kind === "card" && e.guard === false) out.push(["guard", T("wl.risk.guard")]);
    if ((e.hosts || []).includes("*")) out.push(["anysite", T("wl.risk.anysite")]);
    if (e.kind === "login" && e.second_factor === "automatic") out.push(["totp", T("wl.risk.totp")]);
    return out;
  };
  const SECRET_FIELDS = new Set(["cvc", "password", "totp_secret", "value", "client_secret"]);
  function editor() {
    const e = editing, en = e.en || { fields: {}, hosts: [] };
    const form = h("form", "wl-form"); form.noValidate = true;
    const id = textInput(e.id || "", { disabled: !e.isNew }), lab = textInput(e.label !== undefined ? e.label : (en.label || ""));
    const kind = select(Object.keys(data.kinds).map(k => [k, T("wl.kind." + k)]), e.kind, !e.isNew);
    kind.onchange = () => { e.id = id.value; e.label = lab.value; e.kind = kind.value; draw(); };
    form.append(field(T("wl.f.id"), id), field(T("wl.f.label"), lab), field(T("wl.f.kind"), kind));

    const names = [...new Set([...(data.kinds[e.kind] || []), ...Object.keys(en.fields)])];
    const inputs = {}, removes = {};
    const addField = (name) => {
      const set = name in en.fields;
      const input = textInput("", { type: SECRET_FIELDS.has(name) ? "password" : "text", mode: name === "number" ? "numeric" : undefined, placeholder: set ? T("wl.f.keep") : "" });
      inputs[name] = input;
      const row = field(label(name, "wl.field.") + (set && en.fields[name] !== "set" ? ` (${en.fields[name]})` : ""), input);
      if (set) {
        const rm = h("input"); rm.type = "checkbox"; rm.id = "wl-rm-" + name; removes[name] = rm;
        const l = h("label", "wl-rm", rm, h("span", "", T("wl.f.remove"))); l.htmlFor = rm.id;
        const show = btn(T("wl.show"), "ghost", async () => {
          if (input.dataset.shown) { input.value = ""; input.type = SECRET_FIELDS.has(name) ? "password" : "text"; delete input.dataset.shown; show.textContent = T("wl.show"); return; }
          const v = await revealed(e.id, name);
          if (v === null) return;
          input.value = v; input.type = "text"; input.dataset.shown = "1"; show.textContent = T("wl.hide");
        });
        row.append(h("div", "wl-actions", show, btn(T("wl.copy"), "ghost", () => copy(e.id, name))), l);
      }
      if (name === "password") row.append(btn(T("wl.gen"), "ghost", () => { input.value = generated(); input.type = "text"; input.dataset.shown = "1"; }));
      form.append(row);
    };
    names.forEach(addField);
    let extra = null;
    if (e.kind === "identity") {                                 // personal data takes any field the person names
      const n = textInput("", { placeholder: T("wl.custom.name") }), v = textInput("", { placeholder: T("wl.custom.value") });
      extra = [n, v];
      form.append(h("div", "wl-extra", h("b", "", T("wl.custom")), n, v));
    }
    let cardKind, currency, guard, second, hosts;
    if (e.kind === "card") {
      cardKind = select(data.card_kinds.map(k => [k, T("wl.cardkind." + k)]), en.card_kind || "virtual");
      currency = textInput(en.currency || "", { placeholder: "EUR" });
      guard = h("input"); guard.type = "checkbox"; guard.id = "wl-guard"; guard.checked = en.guard !== false;
      const gl = h("label", "wl-rm", guard, h("span", "", T("wl.guard"))); gl.htmlFor = "wl-guard";
      form.append(field(T("wl.cardkind"), cardKind), field(T("wl.currency"), currency), h("div", "field", gl, h("p", "help", T("wl.guard.help"))));
    }
    if (e.kind === "login") {
      const fs = h("fieldset", "wl-sf", h("legend", "", T("wl.sf")));
      second = en.second_factor || "none";
      data.second_factors.forEach(level => {
        const r = h("input"); r.type = "radio"; r.name = "wl-sf"; r.value = level; r.checked = level === second; r.onchange = () => { second = level; };
        fs.append(h("label", "radio", r, h("span", "", h("b", "", T("wl.sf." + level)), h("small", "", T("wl.sf." + level + ".d")))));
      });
      form.append(fs);
    }
    hosts = h("textarea"); hosts.rows = 3; hosts.spellcheck = false; hosts.value = e.hosts !== undefined ? e.hosts : (en.hosts || []).join("\n");
    const anywhere = h("input"); anywhere.type = "checkbox"; anywhere.checked = String(hosts.value).split(/[\s,]+/).includes("*") || !String(hosts.value).trim();
    const lock = () => { hosts.disabled = anywhere.checked; };
    anywhere.onchange = lock; lock();
    form.append(h("label", "check", anywhere, h("span", "", T("wl.anywhere.use"))), field(T("wl.hosts"), hosts, T("wl.hosts.help")));
    const out = h("p", "wl-msg", ""); out.setAttribute("role", "alert");
    const save = h("button", "btn primary", T("wl.save")); save.type = "submit";
    form.append(out, h("div", "wl-actions", save, btn(T("wl.cancel"), "ghost", () => { editing = null; draw(); })));
    form.onsubmit = async ev => {
      ev.preventDefault();
      const fields = {};
      Object.entries(inputs).forEach(([n, i]) => { if (removes[n] && removes[n].checked) fields[n] = ""; else if (i.value) fields[n] = i.value; });
      if (extra && extra[0].value.trim()) fields[extra[0].value.trim()] = extra[1].value;
      const body = { id: id.value.trim(), kind: e.kind, label: lab.value.trim(), fields, hosts: anywhere.checked ? "*" : hosts.value };
      if (e.kind === "card") Object.assign(body, { card_kind: cardKind.value, currency: currency.value.trim(), guard: guard.checked });
      if (e.kind === "login") body.second_factor = second;
      const was = new Set(entryRisks(en).map(r => r[0]));
      const now = entryRisks({ kind: e.kind, guard: body.guard, hosts: body.hosts.replace(/,/g, " ").split(/\s+/), second_factor: body.second_factor });
      const added = now.filter(r => !was.has(r[0])).map(r => r[1]);
      if (added.length && !(await riskConfirm(added))) return;
      save.disabled = true;
      const r = await call("POST", "api/wallet/entry", body);
      save.disabled = false;
      if (r.ok) { editing = null; say(T("wl.saved")); await load(); } else out.textContent = why(r);
    };
    return form;
  }
  async function importLogins(file) {
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) { say(T("wl.import.big"), true); return; }
    const r = await call("POST", "api/wallet/import", { csv: await file.text() });
    if (!r.ok) { say(T("wl.import.bad", why(r)), true); return; }
    const skipped = Object.values(r.data.skipped || {}).reduce((a, b) => a + b, 0);
    say(T("wl.import.done", r.data.added, (r.data.skipped || {}).duplicate || 0, skipped - ((r.data.skipped || {}).duplicate || 0) + (r.data.refused || []).length));
    await load();
  }
  const readPictures = files => Promise.all([...files].map(f => f.arrayBuffer().then(b => { let s = ""; new Uint8Array(b).forEach(c => { s += String.fromCharCode(c); }); return btoa(s); })));
  function authnOpen() {
    authn = { text: "", images: [], rows: null, logins: [], out: "", busy: false, phone: false, waiting: 0, links: [], scanning: false, status: "" };
    clearInterval(authnPoll);
    authnPoll = setInterval(async () => {
      if (!authn || authn.rows) return;
      const r = await call("POST", "api/wallet/authenticator/waiting", {});
      if (r.ok && authn && authn.waiting !== r.data.count) { authn.waiting = r.data.count; authn.phoneProgress = r.data.progress; draw(); }
    }, 2500);
    draw();
  }
  function authnClose() { authnStop(); clearInterval(authnPoll); authn = null; draw(); }
  function authnStop() {
    if (authnCam) { clearInterval(authnCam.timer); authnCam.stream.getTracks().forEach(t => t.stop()); authnCam = null; }
    if (authn) authn.scanning = false;
  }
  const partsLine = p => p.parts ? T("wl.authn.parts", p.have.length, p.parts) : T("wl.authn.found", p.accounts);
  async function authnCamera() {
    const a = authn;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { a.out = T("wl.authn.nocam"); draw(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1280 } } }); }
    catch (e) { a.out = T("wl.authn.camdenied"); draw(); return; }
    const video = h("video"); video.srcObject = stream; video.muted = true; video.playsInline = true; await video.play().catch(() => {});
    const canvas = document.createElement("canvas");
    authnCam = { stream, video, timer: 0, busy: false };
    a.scanning = true; a.links = []; a.status = T("wl.authn.aim"); a.out = ""; draw();
    authnCam.timer = setInterval(async () => {
      const c = authnCam;
      if (!c || c.busy || !video.videoWidth) return;
      c.busy = true;
      const w = Math.min(1024, video.videoWidth); canvas.width = w; canvas.height = Math.round(video.videoHeight * w / video.videoWidth);
      canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
      const jpg = canvas.toDataURL("image/jpeg", 0.8).split(",")[1];
      const r = await call("POST", "api/wallet/authenticator/scan", { image: jpg, have: a.links });
      c.busy = false;
      if (!authnCam || !r.ok) return;
      a.links = r.data.links; a.status = r.data.progress.mixed ? T("wl.authn.mixed") : (a.links.length ? partsLine(r.data.progress) : T("wl.authn.aim"));
      const note = document.getElementById("wl-authn-status"); if (note) note.textContent = a.status;
      if (r.data.progress.complete) { authnStop(); a.text = a.links.join("\n"); await authnPreview(); }
    }, 450);
  }
  async function authnPreview() {
    const a = authn;
    if (!a.text.trim() && !a.images.length && !a.phone) { a.out = T("wl.authn.need"); draw(); return; }
    authnStop(); a.busy = true; a.out = ""; draw();
    const r = await call("POST", "api/wallet/authenticator/preview", { text: a.text, images: a.images, phone: a.phone });
    a.busy = false;
    if (!r.ok) { a.out = why(r); draw(); return; }
    a.rows = r.data.accounts.map(x => ({ ...x, on: x.usable, hosts: x.hosts.join(" "), into: "" }));
    a.logins = r.data.logins; draw();
  }
  async function authnImport() {
    const a = authn, picked = a.rows.filter(x => x.on);
    if (!picked.length) { a.out = T("wl.authn.none"); draw(); return; }
    a.busy = true; draw();
    const choices = picked.map(x => ({ index: x.index, hosts: x.hosts.split(/[\s,]+/).filter(Boolean), merge_into: x.into || undefined }));
    const r = await call("POST", "api/wallet/authenticator/import", { text: a.text, images: a.images, phone: a.phone, choices });
    a.busy = false;
    if (!r.ok) { a.out = why(r); draw(); return; }
    const refused = (r.data.refused || []).map(x => x.label + ": " + x.why);
    if (refused.length) { a.out = T("wl.authn.done.some", r.data.created + r.data.merged, refused.join("; ")); draw(); await load(true); return; }
    authnClose(); say(T("wl.authn.done", r.data.created + r.data.merged)); await load();
  }
  function authnPanel() {
    const a = authn;
    const body = h("div", "wl-body", h("b", "", T("wl.authn")), h("p", "help", T("wl.authn.help")));
    if (!a.rows) {
      const text = h("textarea"); text.rows = 4; text.value = a.text; text.placeholder = "otpauth-migration://offline?data=…"; text.setAttribute("aria-label", T("wl.authn.text"));
      text.oninput = () => { a.text = text.value; };
      const pics = h("input"); pics.type = "file"; pics.accept = "image/*"; pics.multiple = true; pics.hidden = true;
      const cam = h("input"); cam.type = "file"; cam.accept = "image/*"; cam.setAttribute("capture", "environment"); cam.hidden = true;
      const take = async el => { const got = await readPictures(el.files); el.value = ""; a.images = a.images.concat(got).slice(0, 12); draw(); };
      pics.onchange = () => take(pics); cam.onchange = () => take(cam);
      if (a.scanning && authnCam) {
        authnCam.video.className = "wl-cam";
        const status = h("p", "dim", a.status); status.id = "wl-authn-status"; status.setAttribute("aria-live", "polite");
        body.append(authnCam.video, status, h("div", "wl-actions", btn(T("wl.authn.stopcam"), "", () => { authnStop(); draw(); })));
      }
      body.append(field(T("wl.authn.text"), text), h("p", "dim", T("wl.authn.pictures", a.images.length)),
        h("div", "wl-actions", btn(T("wl.authn.pcam"), "", authnCamera), btn(T("wl.authn.pick"), "", () => pics.click()), btn(T("wl.authn.camera"), "", () => cam.click()), pics, cam));
      if (a.waiting) body.append(h("div", "wl-actions", h("span", "dim", T("wl.authn.phone", partsLine(a.phoneProgress || { parts: 0, accounts: 0, have: [] }))),
        btn(T("wl.authn.usephone"), "primary", () => { a.phone = true; authnPreview(); })));
      body.append(h("div", "wl-actions", Object.assign(btn(T("wl.authn.read"), "primary", authnPreview), { disabled: a.busy }),
        btn(T("wl.cancel"), "", authnClose)));
    } else {
      const list = h("ul", "wl-list");
      a.rows.forEach(x => {
        const on = h("input"); on.type = "checkbox"; on.checked = x.on; on.disabled = !x.usable; on.onchange = () => { x.on = on.checked; };
        const sites = textInput(x.hosts, { placeholder: "example.com shop.example.com" }); sites.oninput = () => { x.hosts = sites.value; };
        const into = select([["", T("wl.authn.new")], ...a.logins.map(l => [l.id, l.label])], x.into); into.onchange = () => { x.into = into.value; };
        const title = h("label", "", on, " ", x.label || x.name, x.usable ? "" : " — " + T("wl.authn.hotp"));
        list.append(h("li", "wl-card", h("div", "", title), field(T("wl.authn.sites"), sites, x.hosts.trim() ? "" : T("wl.authn.sites.help")), field(T("wl.authn.into"), into)));
      });
      body.append(list, h("div", "wl-actions", Object.assign(btn(T("wl.authn.import"), "primary", authnImport), { disabled: a.busy }),
        btn(T("wl.cancel"), "", authnClose)));
    }
    if (a.out) body.append(h("p", "dim", a.out));
    return body;
  }
  function backupBox() {
    const pass = textInput("", { placeholder: T("wl.backup.pass") }); pass.type = "password"; pass.autocomplete = "off"; pass.setAttribute("aria-label", T("wl.backup.pass"));
    const file = h("input"); file.type = "file"; file.accept = ".bvb"; file.hidden = true;
    const out = h("p", "dim", "");
    const need = () => { if (pass.value) return true; out.textContent = T("wl.backup.need"); pass.focus(); return false; };
    const make = btn(T("wl.backup.make"), "", async () => {
      if (!need()) return;
      const r = await call("POST", "api/wallet/backup", { passphrase: pass.value });
      if (!r.ok) { out.textContent = why(r); return; }
      const bin = Uint8Array.from(atob(r.data.file), c => c.charCodeAt(0));
      const a = h("a"); a.href = URL.createObjectURL(new Blob([bin], { type: "application/octet-stream" })); a.download = r.data.name;
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      out.textContent = T("wl.backup.done", r.data.name);
    });
    const restore = btn(T("wl.backup.restore"), "", () => { if (need()) file.click(); });
    file.onchange = async () => {
      const f = file.files[0]; file.value = "";
      if (!f) return;
      if (f.size > 8 * 1024 * 1024) { out.textContent = T("wl.import.big"); return; }
      const buf = new Uint8Array(await f.arrayBuffer()); let bin = ""; buf.forEach(b => { bin += String.fromCharCode(b); });
      const r = await call("POST", "api/wallet/restore", { file: btoa(bin), passphrase: pass.value });
      out.textContent = r.ok ? T("wl.backup.restored", r.data.added, (r.data.refused || []).length) : why(r);
      if (r.ok) await load();
    };
    return h("div", "wl-body", h("b", "", T("wl.backup")), h("p", "help", T("wl.backup.help")), field(T("wl.backup.pass"), pass), h("div", "wl-actions", make, restore, file), out);
  }
  function vaultSection() {
    const pick = h("input"); pick.type = "file"; pick.accept = ".csv,text/csv"; pick.hidden = true; pick.onchange = () => { importLogins(pick.files[0]); pick.value = ""; };
    const sec = h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.vault")), h("span", "grow"),
      btn(T("wl.import"), "", () => pick.click()), btn(T("wl.authn"), "", authnOpen), btn(T("wl.add"), "primary", () => { editing = { id: "", kind: "card", isNew: true }; draw(); }), pick));
    const body = h("div", "wl-body", h("p", "help", T("wl.vault.help")), h("p", "help", T("wl.import.help")));
    if (editing) body.append(editor());
    if (authn) body.append(authnPanel());
    const entries = data.entries || [];
    if (!entries.length) { body.append(h("p", "dim", T("wl.vault.none")), backupBox()); sec.append(body); return sec; }
    const kinds = select([["all", T("wl.filter.all")], ...Object.keys(data.kinds).map(k => [k, T("wl.kind." + k)])], vaultFilter);
    const find = textInput(vaultSearch, { placeholder: T("wl.search") }); find.type = "search"; find.setAttribute("aria-label", T("wl.search"));
    const list = h("ul", "wl-list"), none = h("p", "dim", T("wl.nomatch"));
    const paint = () => {
      const q = vaultSearch.trim().toLowerCase();
      const shown = entries.filter(en => (vaultFilter === "all" || en.kind === vaultFilter)
        && (!q || [en.label, en.id, en.kind, ...(en.hosts || [])].some(t => String(t).toLowerCase().includes(q))));
      list.replaceChildren(...shown.map(entryCard));
      none.hidden = shown.length > 0;
    };
    kinds.setAttribute("aria-label", T("wl.filter"));
    kinds.onchange = () => { vaultFilter = kinds.value; paint(); };
    find.oninput = () => { vaultSearch = find.value; paint(); };
    paint();
    body.append(h("div", "wl-tools", kinds, find), list, none, backupBox());
    sec.append(body);
    return sec;
  }

  /* ---- the payment systems ---- */
  function systemCard(s) {
    const w = s.waiver;
    const status = w ? (w.no_cumulative_cap ? T("wl.sys.auto.nocap", w.per_payment, w.spent, ends(w)) : T("wl.sys.auto", w.per_payment, w.cumulative, w.spent, w.remaining, ends(w))) : T("wl.sys.manual");
    const actions = h("div", "wl-actions");
    actions.append(btn(T("wl.sys.go"), w ? "ghost" : "primary", () => openWizard(s)));
    if (w) actions.append(btn(T("wl.sys.stop"), "", async () => {
      const r = await call("POST", "api/wallet/revoke", { id: s.id });
      if (r.ok) { say(T("wl.stopped")); await load(); } else say(why(r), true);
    }));
    actions.append(pressAgain("sys:" + s.id, btn(T("wl.sys.remove"), "ghost", () => {}), T("wl.sys.remove"), T("wl.sys.remove.again"), async () => {
      const r = await call("POST", "api/wallet/system/remove", { id: s.id });
      if (r.ok) { await load(); } else say(why(r), true);
    }));
    const pays = s.vault_entry ? T("wl.sys.with", s.vault_entry) : label(s.credential, "wl.credkind.");
    return h("li", "wl-card", h("div", "wl-head", h("b", "", s.name), h("span", "wl-tag", s.currency), h("code", "wl-id", s.id)),
      h("p", "wl-facts", pays), h("p", "wl-status", status), actions);
  }
  function systemForm() {
    const f = sysForm, form = h("form", "wl-form"); form.noValidate = true;
    const kinds = data.credential_kinds;
    const credential = select(kinds.map(k => [k, label(k, "wl.credkind.")]), f.credential_kind);
    credential.onchange = () => { Object.assign(f, read()); f.credential_kind = credential.value; draw(); };
    const id = textInput(f.id), name = textInput(f.name), currency = textInput(f.currency, { placeholder: "EUR" });
    const terms = textInput(f.terms_url, { placeholder: "https://" }), checked = textInput(f.terms_checked_on); checked.type = "date";
    const revoke = textInput(f.how_to_revoke);
    const wantKind = f.credential_kind === "vault_card" ? "card" : f.credential_kind === "vault_login" ? "login" : "";
    const entries = (data.entries || []).filter(e => e.kind === wantKind);
    const entry = wantKind ? select(entries.map(e => [e.id, `${e.label} (${e.id})`]), f.vault_entry || (entries[0] || {}).id || "", !entries.length) : null;
    const read = () => ({ id: id.value.trim(), name: name.value.trim(), currency: currency.value.trim(), terms_url: terms.value.trim(), terms_checked_on: checked.value,
      how_to_revoke: revoke.value.trim(), vault_entry: entry ? entry.value : "" });
    form.append(field(T("wl.sys.name"), name), field(T("wl.sys.id"), id), field(T("wl.sys.pays"), credential));
    if (entry) form.append(field(T("wl.sys.entry"), entry, entries.length ? "" : T("wl.sys.noentry")));
    form.append(field(T("wl.currency"), currency), field(T("wl.sys.terms"), terms), field(T("wl.sys.checked"), checked), field(T("wl.sys.revoke"), revoke));
    const out = h("p", "wl-msg", ""); out.setAttribute("role", "alert");
    const save = h("button", "btn primary", T("wl.save")); save.type = "submit";
    form.append(out, h("div", "wl-actions", save, btn(T("wl.cancel"), "ghost", () => { sysForm = null; draw(); })));
    form.onsubmit = async ev => {
      ev.preventDefault();
      save.disabled = true;
      const r = await call("POST", "api/wallet/system", { ...read(), credential_kind: credential.value, kind: "payment system" });
      save.disabled = false;
      if (r.ok) { sysForm = null; say(T("wl.saved")); await load(); } else out.textContent = why(r);
    };
    return form;
  }
  function paySection() {
    const sec = h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.pay")), h("span", "grow"),
      btn(T("wl.sys.add"), "primary", () => { sysForm = { id: "", name: "", currency: "EUR", terms_url: "", terms_checked_on: new Date().toISOString().slice(0, 10), how_to_revoke: "", vault_entry: "", credential_kind: "vault_card" }; draw(); })));
    const body = h("div", "wl-body", h("p", "help", T("wl.pay.help")));
    if (sysForm) body.append(systemForm());
    const list = h("ul", "wl-list");
    (data.systems || []).forEach(s => list.append(systemCard(s)));
    body.append((data.systems || []).length ? list : h("p", "dim", T("wl.pay.none")));
    sec.append(body);
    return sec;
  }

  /* ---- the browser the agent uses ---- */
  function browserSection() {
    const b = data.browser || { found: false, enabled: false, window: "minimized" };
    const on = h("input"); on.type = "checkbox"; on.id = "wl-br-on"; on.checked = b.enabled; on.disabled = !b.found;
    const save = async () => {
      const r = await call("POST", "api/wallet/browser", { enabled: on.checked, window: win.value, private: priv.checked, persistent: keep.checked, consent: consent.value, permissions: perms.value, backend: engine.value });
      if (r.ok) { data.browser = r.data.browser; say(T("wl.saved")); draw(); } else say(why(r), true);
    };
    const priv = h("input"); priv.type = "checkbox"; priv.id = "wl-br-priv"; priv.checked = !!b.private; priv.disabled = !b.found;
    const keep = h("input"); keep.type = "checkbox"; keep.id = "wl-br-keep"; keep.checked = !!b.persistent; keep.disabled = !b.found;
    const pick = (id, key, values, current) => { const s = select(values.map(v => [v, T("wl.br." + key + "." + v)]), current, !b.found); s.id = id; s.onchange = save; return s; };
    const win = pick("wl-br-window", "window", ["minimized", "shown", "hidden"], b.window || "minimized"), alone = win.value === "hidden";
    const consent = pick("wl-br-consent", "consent", ["follow", "necessary", "accept", "reject", "off"], b.consent || "follow");
    const perms = pick("wl-br-perm", "perm", ["follow", "ask", "grant", "grant-safe", "deny"], b.permissions || "follow");
    const engine = select(["agent-browser", "tadamoo"].map(v => [v, T("wl.br.backend." + v)]), b.backend || "agent-browser", !b.found); engine.id = "wl-br-backend"; engine.onchange = save;
    const abOn = !!(b.agent_browser || {}).found;
    const policy = (input, key) => { const l = h("label", "", T("wl.br." + key)); l.htmlFor = input.id; return h("div", "wl-pick", l, input, h("p", "help", T("wl.br." + key + ".help"))); };
    keep.onchange = async () => { if (keep.checked && !(await riskConfirm([T("wl.risk.persist")]))) { keep.checked = false; return; } save(); };
    on.onchange = save;
    priv.onchange = async () => { if (priv.checked && !(await riskConfirm([T("wl.risk.private")]))) { priv.checked = false; return; } save(); };
    const row = (input, text) => { const l = h("label", "wl-rm", input, h("span", "", text)); l.htmlFor = input.id; return l; };
    return h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.br"))), h("div", "wl-body", h("p", "help", T("wl.br.help")),
      b.found ? null : h("p", "wl-note", T("wl.br.none")), row(on, T("wl.br.on")), policy(win, "window"),
      h("div", "wl-pick", (() => { const l = h("label", "", T("wl.br.backend")); l.htmlFor = engine.id; return l; })(), engine, h("p", "help", T("wl.br.backend." + (b.backend || "agent-browser") + ".help")),
        b.found && (b.backend || "agent-browser") === "agent-browser" && !abOn ? h("p", "wl-note", T("wl.br.backend.missing")) : null,
        abOn ? h("p", "help", T("wl.br.backend.where." + b.agent_browser.where)) : null),
      row(priv, T("wl.br.private")),
      ...(b.private ? [riskLabel(T("wl.risk.private"))] : []), alone ? row(keep, T("wl.br.keep")) : null, policy(consent, "consent"), policy(perms, "perm"), ...(alone && b.persistent ? [riskLabel(T("wl.risk.persist"))] : []),
      ...(!alone || b.persistent ? [h("p", "help", T(alone ? "wl.br.signin.help" : "wl.br.signin.shared")), h("div", "wl-actions", btn(T("wl.br.signin"), "", async () => {
        const r = await call("POST", "api/wallet/browser/signin", {});
        say(r.ok ? T("wl.br.opened") : why(r), !r.ok);
      }), pressAgain("forget", btn(T("wl.br.forget"), "ghost", () => {}), T("wl.br.forget"), T("wl.br.forget.again"), async () => {
        const r = await call("POST", "api/wallet/browser/forget", {});
        say(r.ok ? T("wl.br.forgot") : why(r), !r.ok);
      }))] : []), h("p", "help", T("wl.br.next"))));
  }

  /* ---- the agent controlling this computer: screen, mouse, keyboard ---- */
  function computerSection() {
    const c = data.computer;
    if (!c) return null;
    const on = h("input"); on.type = "checkbox"; on.id = "wl-cc-on"; on.checked = !!c.enabled; on.disabled = !c.supported;
    const screens = [[0, T("wl.cc.all")], ...(c.monitors || []).map(m => [m.index, T("wl.cc.screen", m.index, m.width, m.height) + (m.primary ? " " + T("wl.cc.main") : "")])];
    const pick = select(screens.map(([v, text]) => [String(v), text]), String(c.monitor || 0), !c.supported); pick.id = "wl-cc-screen";
    const backends = ["auto", "agent-desktop", "native"];
    const engine = select(backends.map(v => [v, T("wl.cc.backend." + v)]), c.backend || "auto", !c.supported && !(c.agent_desktop || {}).found); engine.id = "wl-cc-backend";
    const save = async () => {
      const r = await call("POST", "api/computer", { enabled: on.checked, monitor: parseInt(pick.value, 10) || 0, backend: engine.value });
      if (r.ok) { data.computer = r.data; say(T("wl.saved")); draw(); } else { say(why(r), true); load(); }
    };
    const ad = c.agent_desktop || {};
    const perm = (((ad.status || {}).status || {}).permissions || {}).accessibility;
    const install = h("button", "btn", ad.found ? T("wl.cc.ad.update") : T("wl.cc.ad.install")); install.type = "button"; install.id = "wl-cc-ad-install";
    install.onclick = async () => {
      install.disabled = true; install.textContent = T("wl.cc.ad.installing");
      const r = await call("POST", "api/computer/install", {});
      if (r.ok) { data.computer = r.data; say(T("wl.cc.ad.done", r.data.installed.version) + (r.data.installed.note ? " " + r.data.installed.note : "")); draw(); }
      else { install.disabled = false; install.textContent = ad.found ? T("wl.cc.ad.update") : T("wl.cc.ad.install"); say(why(r), true); }
    };
    const adBox = h("div", "wl-pick", h("b", "", T("wl.cc.ad")), h("p", "help", T("wl.cc.ad.help")),
      h("p", "", ad.found ? T("wl.cc.ad.have", ((ad.status || {}).version || {}).version || ad.version || "?", T("wl.cc.ad." + (ad.where === "path" ? "onpath" : ad.where === "bundled" ? "bundled" : "installed")), (perm || {}).state || "?")
                          : T("wl.cc.ad.none")),
      ad.status && ad.status.error ? h("p", "wl-note", ad.status.error) : null, ad.found && ad.where === "path" ? null : h("div", "wl-actions", install));
    on.onchange = async () => { if (on.checked && !(await riskConfirm([T("wl.risk.computer")]))) { on.checked = false; return; } save(); };
    pick.onchange = save; engine.onchange = save;
    const lbl = h("label", "", T("wl.cc.screen.label")); lbl.htmlFor = pick.id;
    const row = h("label", "wl-rm", on, h("span", "", T("wl.cc.on"))); row.htmlFor = on.id;
    return h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.cc"))), h("div", "wl-body", h("p", "help", T("wl.cc.help")),
      c.supported ? null : h("p", "wl-note", T("wl.cc.none", c.reason || "")), row, ...(c.enabled ? [riskLabel(T("wl.risk.computer"))] : []),
      h("div", "wl-pick", lbl, pick, h("p", "help", T("wl.cc.screen.help"))),
      h("div", "wl-pick", (() => { const l = h("label", "", T("wl.cc.backend")); l.htmlFor = engine.id; return l; })(), engine, h("p", "help", T("wl.cc.backend." + (c.backend || "auto") + ".help"))),
      adBox, h("p", "help", T("wl.br.next"))));
  }

  /* ---- how strict the Rule of Two is ---- */
  function twoSection() {
    const cur = data.rule_of_two;
    if (!cur) return null;
    const order = ["strict", "ask", "off"];
    const s = select(order.map(v => [v, T("wl.two." + v)]), cur.level, false);
    s.id = "wl-two";
    s.onchange = async () => {
      const lower = order.indexOf(s.value) > order.indexOf(cur.level);
      if (lower && !(await riskConfirm([T("wl.two.risk." + s.value)]))) { s.value = cur.level; return; }
      const r = await call("POST", "api/wallet/rule-of-two", { level: s.value });
      if (r.ok) { data.rule_of_two = r.data.rule_of_two; say(T("wl.saved")); draw(); } else { say(why(r), true); s.value = cur.level; }
    };
    const l = h("label", "", T("wl.two.label")); l.htmlFor = "wl-two";
    return h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.two"))), h("div", "wl-body", h("p", "help", T("wl.two.help")),
      h("div", "wl-pick", l, s, h("p", "help", T("wl.two." + cur.level + ".help"))), ...(cur.level === "off" ? [riskLabel(T("wl.two.risk.off"))] : []),
      h("p", "help", T("wl.two.next"))));
  }

  /* ---- how freely the code the model writes runs ---- */
  function execSection() {
    const cur = data.exec_level;
    if (!cur) return null;
    const order = ["contained", "free", "admin"];
    const s = select(order.map(v => [v, T("wl.ex." + v)]), cur.level, false);
    s.id = "wl-exec";
    s.onchange = async () => {
      const wider = order.indexOf(s.value) > order.indexOf(cur.level);
      if (wider && !(await riskConfirm([T("wl.ex.risk." + s.value)]))) { s.value = cur.level; return; }
      const r = await call("POST", "api/wallet/exec-level", { level: s.value });
      if (r.ok) { data.exec_level = r.data.exec_level; say(T("wl.saved")); draw(); } else { say(why(r), true); s.value = cur.level; }
    };
    const l = h("label", "", T("wl.ex.label")); l.htmlFor = "wl-exec";
    return h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.ex"))), h("div", "wl-body", h("p", "help", T("wl.ex.help")),
      h("div", "wl-pick", l, s, h("p", "help", T("wl.ex." + cur.level + ".help"))), ...(cur.level !== "contained" ? [riskLabel(T("wl.ex.risk." + cur.level))] : []),
      ...(cur.level === "admin" ? [h("p", cur.elevated ? "help" : "wl-note", T(cur.elevated ? "wl.ex.elevated" : "wl.ex.notelevated"))] : []),
      h("p", "help", T("wl.ex.next"))));
  }

  /* ---- what is allowed for every conversation ---- */
  function allowSection() {
    const rules = data.allow_rules;
    if (!rules) return null;
    const input = h("input"); input.type = "text"; input.id = "wl-allow-new"; input.spellcheck = false; input.placeholder = "shell_command:pytest *";
    const l = h("label", "", T("wl.allow.add")); l.htmlFor = input.id;
    const send = async (action, rule) => {
      const r = await call("POST", "api/wallet/allow-rules", { action, rule });
      if (r.ok) { data.allow_rules = r.data.allow_rules; say(T("wl.saved")); draw(); } else say(why(r), true);
    };
    const rows = rules.map(rule => h("li", "wl-rule", h("code", "", rule), btn(T("wl.allow.remove"), "ghost", () => send("remove", rule))));
    return h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.allow"))), h("div", "wl-body", h("p", "help", T("wl.allow.help")),
      rows.length ? h("ul", "wl-rules", rows) : h("p", "help", T("wl.allow.none")),
      h("div", "wl-pick", l, input, btn(T("wl.allow.addbtn"), "primary", () => { if (input.value.trim()) send("add", input.value); })),
      h("p", "help", T("wl.allow.next"))));
  }

  /* ---- the history ---- */
  function histSection() {
    const rows = (data.ledger || []).map(r => {
      const d = r.details || {};
      const text = d.amount ? `${d.amount} → ${d.recipient || ""} (${d.reason || ""}) · ${d.system || ""}` + (d.why ? ` · ${d.why}` : "")
        : d.per_payment_cents !== undefined ? `${d.system} · ${(d.per_payment_cents / 100).toFixed(2)} / ${(d.cumulative_cents / 100).toFixed(2)} ${d.currency || ""}` : (d.system || "");
      return h("li", "wl-row", h("span", "wl-when", new Date(r.at * 1000).toLocaleString(LANG === "it" ? "it-IT" : "en-GB")), h("b", "", label(r.action, "wl.act.")), h("span", "dim", text));
    });
    return h("section", "sec wl-sec", h("div", "sh", h("b", "", T("wl.hist"))), h("div", "wl-body", rows.length ? h("ul", "wl-hist", rows) : h("p", "dim", T("wl.hist.none"))));
  }

  /* ---- automatic payments: the three dialogs, in order ---- */
  const norm = t => t.replace(/[’‘]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, " ").trim().toLowerCase();
  function openWizard(system) {
    wizard = { step: 1, system, name: "", per: "", cum: "", days: "", sites: "", typed: "", pasted: false, intervals: [], last: 0, phrase: "", seen2: false, seen3: false, ack2: false, ack3: false, n2: "", n3: "", error: "", timer: 0 };
    drawWizard();
    if (!dlg.open) dlg.showModal();
  }
  async function refreshPhrase() {
    const w = wizard;
    if (!w.name.trim() || !w.per.trim()) { w.phrase = ""; return paintPhrase(); }
    const r = await call("POST", "api/wallet/phrase", { name: w.name, amount: w.per, lang: LANG });
    w.phrase = r.ok ? r.data.phrase : "";
    w.phraseError = r.ok ? "" : why(r);
    paintPhrase();
  }
  function paintPhrase() {
    const w = wizard, box = dlg.querySelector(".wl-phrase"), next = dlg.querySelector("[data-next]"), miss = dlg.querySelector(".wl-mismatch");
    if (!box) return;
    box.textContent = w.phrase || T("wl.w.fill");
    const ok = !!w.phrase && norm(w.typed) === norm(w.phrase);
    miss.textContent = w.typed && w.phrase && !ok ? T("wl.w.mismatch") : (w.phraseError || "");
    next.disabled = !(ok && w.cum.trim());
  }
  function reader(text, onEnd) {                              // a box to read to the end before the next button works
    const box = h("div", "wl-read", h("p", "", text)); box.tabIndex = 0; box.setAttribute("role", "region");
    const check = () => { if (box.scrollTop + box.clientHeight >= box.scrollHeight - 4) onEnd(); };
    box.addEventListener("scroll", check); setTimeout(check, 0);
    return box;
  }
  function drawWizard() {
    const w = wizard, texts = (data.texts || {})[LANG] || (data.texts || {}).en || {};
    const body = h("div", "wl-wbody");
    body.append(h("h2", "", T("wl.w.title")), h("p", "dim", T("wl.w." + w.step)), h("p", "dim", w.system.name));
    const back = btn(T("wl.w.back"), "ghost", () => { w.step -= 1; w.error = ""; drawWizard(); });
    const close = btn(T("wl.cancel"), "ghost", () => { dlg.close(); wizard = null; });
    const next = h("button", "btn primary", T("wl.w.next")); next.type = "button"; next.dataset.next = "1";
    const msg = h("p", "wl-msg", w.error); msg.setAttribute("role", "alert");
    if (w.step === 1) {
      body.append(h("p", "", texts.waiver || ""));
      const name = textInput(w.name), per = textInput(w.per, { mode: "decimal" }), cum = textInput(w.cum, { mode: "decimal" }), days = textInput(w.days, { mode: "numeric" });
      const typed = h("textarea"); typed.rows = 4; typed.spellcheck = false; typed.value = w.typed; typed.autocomplete = "off";
      name.oninput = () => { w.name = name.value; clearTimeout(w.timer); w.timer = setTimeout(refreshPhrase, 250); };
      per.oninput = () => { w.per = per.value; clearTimeout(w.timer); w.timer = setTimeout(refreshPhrase, 250); };
      cum.oninput = () => { w.cum = cum.value; paintPhrase(); };
      days.oninput = () => { w.days = days.value; };
      const sites = textInput(w.sites, { placeholder: "shop.example, hotel.example" }); sites.oninput = () => { w.sites = sites.value; };
      typed.oninput = () => { w.typed = typed.value; paintPhrase(); };
      typed.addEventListener("paste", () => { w.pasted = true; });
      typed.addEventListener("keydown", e => { const t = performance.now(); if (w.last && w.intervals.length < 2000) w.intervals.push(Math.round(t - w.last)); w.last = t; });
      const copy = btn(T("wl.w.copy"), "ghost", async () => {
        try { await navigator.clipboard.writeText(w.phrase); copy.textContent = T("wl.w.copied"); } catch (e) { const r = document.createRange(); r.selectNodeContents(dlg.querySelector(".wl-phrase")); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }
      });
      body.append(field(T("wl.w.name"), name), field(T("wl.w.per") + (w.system.currency ? ` (${w.system.currency})` : ""), per), field(T("wl.w.cum") + (w.system.currency ? ` (${w.system.currency})` : ""), cum, T("wl.w.cum.help")),
        field(T("wl.w.days"), days, T("wl.w.days.help")), field(T("wl.w.sites"), sites, T("wl.w.sites.help")), h("div", "field", h("b", "", T("wl.w.phrase")), h("p", "wl-phrase", T("wl.w.fill")), copy), field(T("wl.w.typed"), typed), h("p", "wl-mismatch dim", ""));
      next.onclick = () => { w.step = 2; drawWizard(); };
    } else {
      const two = w.step === 2, key = two ? "2" : "3";
      body.append(reader(texts[two ? "release" : "acceptance"] || "", () => { if (!w["seen" + key]) { w["seen" + key] = true; const c = dlg.querySelector("[data-ack]"); if (c) c.disabled = false; sync(); } }));
      const ack = h("input"); ack.type = "checkbox"; ack.id = "wl-ack"; ack.dataset.ack = "1"; ack.checked = w["ack" + key]; ack.disabled = !w["seen" + key];
      const al = h("label", "wl-rm", ack, h("span", "", T("wl.w.read"))); al.htmlFor = "wl-ack";
      const again2 = textInput(w["n" + key]);
      function sync() { next.disabled = !(w["seen" + key] && ack.checked && norm(again2.value) === norm(w.name)); }
      ack.onchange = () => { w["ack" + key] = ack.checked; sync(); };
      again2.oninput = () => { w["n" + key] = again2.value; sync(); };
      body.append(h("p", "dim", T("wl.w.scroll")), al, field(T("wl.w.retype"), again2));
      if (two) next.onclick = () => { w.step = 3; w.error = ""; drawWizard(); };
      else {
        next.textContent = T("wl.w.give");
        next.onclick = async () => {
          next.disabled = true;
          const r = await call("POST", "api/wallet/grant", { system_id: w.system.id, user_name: w.name, typed_text: w.typed, per_payment: w.per, cumulative: w.cum,
            read_to_end: w.seen2 && w.seen3, release_ack: w.ack2, retyped_names: { release: w.n2, acceptance: w.n3 }, pasted: w.pasted, ttl_days: Number(w.days) || 0,
            lang: LANG, typing_intervals_ms: w.intervals, sites: w.sites.split(/[\s,;]+/).filter(Boolean) });
          if (r.ok) { dlg.close(); say(T("wl.w.done", w.system.name)); wizard = null; await load(); }
          else { w.error = why(r); next.disabled = false; msg.textContent = w.error; }
        };
      }
      next.disabled = true; setTimeout(sync, 0);
    }
    const row = h("div", "wl-actions", close);
    if (w.step > 1) row.prepend(back);
    row.append(next);
    body.append(msg, row);
    dlg.replaceChildren(body);
    if (w.step === 1) { next.disabled = true; refreshPhrase(); }
  }
  dlg.addEventListener("cancel", () => { wizard = null; });

  /* ---- the page ---- */
  const pill = document.getElementById("wl-pill"), wrap = document.getElementById("wl-pillwrap"), pop = document.getElementById("wl-pop");
  function closePop(focus) {
    if (!pop || pop.hidden) return;
    pop.hidden = true; pill.setAttribute("aria-expanded", "false");
    if (focus) pill.focus();
  }
  function paintPop(on) {                                          // the detail behind the pill: the limits and the expiry of each system, as text
    pop.setAttribute("aria-label", T("wl.pill.panel"));
    pop.replaceChildren(...on.map(s => h("p", "", stopLine(s.name, s.waiver))),
      h("div", "wl-actions", btn(T("wl.pill.open"), "primary", () => { closePop(false); view("wallet", true); }), btn(T("wl.pill.close"), "ghost", () => closePop(true))));
  }
  function paintPill() {                                          // while automatic payments are on, every screen says so; the pill opens the detail
    if (!pill || !data) return;
    const on = (data.systems || []).filter(s => s.waiver);
    wrap.hidden = !on.length;
    if (!on.length) { closePop(false); return; }
    const short = on.length === 1 ? `${on[0].waiver.per_payment} / ${on[0].waiver.cumulative}` : T("wl.pill.many", on.length);
    pill.textContent = `${T("wl.pill")} · ${short}`;
    if (!pop.hidden) paintPop(on);
  }
  if (pill) {
    pill.onclick = () => {
      if (!pop.hidden) { closePop(false); return; }
      paintPop((data.systems || []).filter(s => s.waiver));
      pop.hidden = false; pill.setAttribute("aria-expanded", "true");
    };
    wrap.addEventListener("keydown", e => { if (e.key === "Escape" && !pop.hidden) { e.stopPropagation(); closePop(true); } });
    wrap.addEventListener("focusout", e => { if (!pop.hidden && e.relatedTarget && !wrap.contains(e.relatedTarget)) closePop(false); });
    document.addEventListener("pointerdown", e => { if (!pop.hidden && !wrap.contains(e.target)) closePop(false); });
  }
  function draw() {
    paintPill();
    if (!data) return;
    const n = h("p", "wl-note", note); n.hidden = !note; n.dataset.bad = noteBad ? "1" : "";
    const problems = (data.problems || []).map(p => h("p", "wl-note", p));
    problems.forEach(p => { p.dataset.bad = "1"; });
    root.replaceChildren(...[banner(), h("div", "wl-top", h("p", "wl-lead", T("wl.lead")), n, ...problems), vaultSection(), paySection(), browserSection(), computerSection(), twoSection(), execSection(), allowSection(), histSection()].filter(Boolean));
  }
  const inField = () => { const a = document.activeElement; return !!a && root.contains(a) && a.matches("input, select, textarea"); };
  /* quiet: a periodic or view refresh. It redraws only when the data changed, and never while a field of the page has the focus (the next one does),
     so what is being typed, and the cursor, stay where they are. A load after an action always redraws. */
  async function load(quiet) {
    const r = await call("GET", "api/wallet");
    if (!r.ok) { if (!document.getElementById("view-wallet").hidden) root.replaceChildren(h("p", "wl-note", why(r))); shown = ""; return; }
    data = r.data;
    const cc = await call("GET", "api/computer");
    data.computer = cc.ok ? cc.data : null;
    const sig = LANG + JSON.stringify(data);
    if (editing || sysForm || wizard) { if (document.getElementById("view-wallet").hidden) { draw(); shown = sig; } else paintPill(); return; }
    if (quiet && (sig === shown || inField())) { paintPill(); return; }
    draw(); shown = sig;
  }
  load();
  setInterval(() => { if (!document.hidden) load(true); }, 30000);
  document.addEventListener("tadamoo:view", e => { if (e.detail === "wallet") load(true); });
  document.addEventListener("tadamoo:key", () => { if (!document.getElementById("view-wallet").hidden) load(true); });
  applyT(document.getElementById("view-wallet"));
})();

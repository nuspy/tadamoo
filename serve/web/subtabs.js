"use strict";
/* The strip of pages under a tab: Monitor (Server LLM, Hardware, LOGS, Security, VRAM Explorer), Settings (General, Assistant, Permissions,
   Personalities, Voice, Memories, Web search, Network and access, System, Shortcuts, Wallet, Smart Home), Voice and avatar (Try it, Links, Avatar, Meetings,
   Phone calls, Voice chats), Plans (the plans, the cloud filter), Knowledge (the archives, the general settings) and Message channels (Telegram). Hardware, LOGS, Wallet and Smart Home are still views of their own, so the scripts that
   serve them keep working; the strip only chooses which one shows. The other pages of a group are sections of one view, picked by data-sub. */
(function () {
  const GROUPS = {
    stats: [
      { id: "stats", view: "stats", label: () => T("sub.server") },
      { id: "hardware", view: "hardware", label: () => T("tab.hardware") },
      { id: "logs", view: "logs", label: () => T("tab.logs") },
      { id: "security", view: "security", label: () => T("tab.security") },
      { id: "vram", view: "vram", label: () => T("tab.vram") }],
    canary: [
      { id: "results", view: "canary", label: () => T("sub.cn.results") },
      { id: "sessions", view: "canary", label: () => T("sub.cn.sessions") },
      { id: "catalog", view: "canary", label: () => T("sub.cn.catalog") },
      { id: "settings", view: "canary", label: () => T("sub.cn.settings") },
      { id: "run", view: "canary", label: () => T("sub.cn.run") }],
    settings: [
      { id: "general", view: "settings", label: () => T("sub.general") },
      { id: "assistant", view: "settings", label: () => T("sub.assistant") },
      { id: "permissions", view: "settings", label: () => T("sub.permissions") },
      { id: "personas", view: "settings", label: () => T("sub.personas") },
      { id: "voice", view: "settings", label: () => T("sub.voice") },
      { id: "memories", view: "settings", label: () => T("sub.memories") },
      { id: "websearch", view: "settings", label: () => T("sub.websearch") },
      { id: "network", view: "settings", label: () => T("sub.network") },
      { id: "installs", view: "settings", label: () => T("in.title") },
      { id: "system", view: "settings", label: () => T("sub.system") },
      { id: "shortcuts", view: "settings", label: () => T("sub.shortcuts") },
      { id: "wallet", view: "wallet", label: () => T("tab.wallet") },
      { id: "smarthome", view: "smarthome", label: () => T("tab.smarthome") }],
    voice: [
      { id: "try", view: "voice", label: () => T("sub.v.try") },
      { id: "conversation", view: "voice", label: () => T("sub.v.conversation") },
      { id: "avatar", view: "voice", label: () => T("sub.v.avatar") },
      { id: "meetings", view: "voice", label: () => T("sub.v.meetings") },
      { id: "calls", view: "voice", label: () => T("sub.v.calls") },
      { id: "voicechat", view: "voicechat", label: () => T("sub.v.chats") }],
    plans: [
      { id: "board", view: "plans", label: () => T("sub.pl.board") },
      { id: "cloud", view: "plans", label: () => T("sub.pl.cloud") }],
    rag: [
      { id: "archives", view: "rag", label: () => T("sub.rg.archives") },
      { id: "ragset", view: "rag", label: () => T("sub.rg.settings") }],
    channels: [
      { id: "telegram", view: "channels", label: () => T("sub.ch.telegram") }],
  };
  window.SUBTABS = GROUPS;                            // layout.js draws the tabs from them when they have been moved
  // the views whose pages are sections of the view itself, and the page each one shows now
  const SUB_OF = { settings: "general", canary: "results", voice: "try", channels: "telegram", plans: "board", rag: "archives" };
  const strip = document.getElementById("viewsub");

  const groupOf = v => TAB_OF[v] || (GROUPS[v] ? v : "");
  const activeId = (group, v) => SUB_OF[v] !== undefined && group === v ? SUB_OF[v] : v;

  function showSub(v) {
    const page = document.getElementById("view-" + v), first = GROUPS[v][0].id;
    if (!page) return;
    page.querySelectorAll(":scope > [data-sub]").forEach(sec => { sec.hidden = (sec.dataset.sub || first) !== SUB_OF[v]; });
  }

  function choose(item) {
    if (SUB_OF[item.view] !== undefined && GROUPS[item.view]) SUB_OF[item.view] = item.id;
    if (viewOn !== item.view) view(item.view);
    else paint();
  }

  function paint() {
    const group = groupOf(viewOn), items = GROUPS[group];
    strip.hidden = !items;
    if (!items) return;
    const on = activeId(group, viewOn);
    strip.replaceChildren(...items.map(item => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn subtab";
      b.setAttribute("role", "tab");
      b.id = "sub-" + item.id;
      b.setAttribute("aria-controls", "view-" + item.view);
      b.setAttribute("aria-selected", String(item.id === on));
      b.tabIndex = item.id === on ? 0 : -1;
      b.textContent = item.label();
      b.addEventListener("click", () => choose(item));
      return b;
    }));
    if (group === viewOn && viewOn !== "canary" && SUB_OF[viewOn] !== undefined) showSub(viewOn);
    const sub = SUB_OF[viewOn];
    document.dispatchEvent(new CustomEvent("tadamoo:sub", { detail: viewOn === "settings" ? sub : sub !== undefined && group === viewOn ? viewOn + ":" + sub : viewOn }));
  }

  // arrow keys move along the strip, Home and End go to the ends
  strip.addEventListener("keydown", e => {
    const tabs = [...strip.querySelectorAll(".subtab")], i = tabs.indexOf(document.activeElement);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (i < 0 || to === undefined) return;
    e.preventDefault();
    const next = tabs[(to + tabs.length) % tabs.length];
    next.click();
    document.getElementById(next.id).focus();
  });

  // opens a page of a group from anywhere: the read-only values elsewhere point here with their «Change» button
  window.openPage = (v, id) => {
    const item = (GROUPS[v] || []).find(x => x.id === id);
    if (item) choose(item); else view(v);
  };

  document.addEventListener("tadamoo:view", paint);
  document.addEventListener("tadamoo:lang", paint);
  paint();
})();

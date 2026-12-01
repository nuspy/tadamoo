"""The commands that start with a slash, as the terminal has them: the ones the Chat's message box has (serve/web/slash.js), with what each does and how it is
written, and the words that show what the conversation's process answers.

A command is of a kind, which says who carries it out (serve/cli_commands.py):

    help, settings, model, effort, mode, plan, rename, branch, branches, rewind, checkpoints, diff, wallet,
    stop, council, rag, plans, skills, installskill, skilluse                                       the server, from the conversation's record
    learnstart, learnstop                                                                           the terminal's own count of the requests, then a request the model is given
    slash                                                                                           the conversation's process (tadamoo/commands.py)
    ask                                                                                             a request the model is given, worded here
    new_session, copy, export, resume                                                               the terminal itself
    skill                                                                                           a skill found on this PC, written as `/name`
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

LANGS = ("it", "en")

#: name -> (aliases, how the argument is written, kind, description in Italian, description in English)
COMMANDS: Dict[str, tuple] = {
    "help": (("?",), "", "help", "Elenca i comandi e le skill", "List the commands and the skills"),
    "clear": (("new", "reset"), "", "new_session", "Avvia una nuova conversazione", "Start a new conversation"),
    "model": ((), "", "model", "Dice quale modello è caricato", "Say which model is loaded"),
    "effort": ((), "[none|low|medium|high|xhigh|max|auto]", "effort", "Quanto ragiona il modello", "How long the model thinks"),
    "mode": ((), "[plan|read|ask|auto]", "mode", "Cosa può fare l'agente senza chiedere, adesso", "What the agent may do without asking, now"),
    "plan": ((), "[cosa pianificare]", "plan", "Solo un piano, poi lo scrive; aggiungi cosa pianificare", "Plan only, then write the plan; add what to plan"),
    "permissions": (("allowed",), "", "slash", "Le regole su cosa parte senza chiedere", "The rules for what runs without asking"),
    "settings": (("config",), "", "settings", "Le impostazioni di inferenza di questa conversazione", "The inference settings of this conversation"),
    "status": ((), "", "slash", "Modalità, ragionamento, contesto, strumenti e memoria di questa conversazione", "Mode, thinking, context, tools and memory of this conversation"),
    "context": ((), "", "slash", "Quanto è pieno il contesto", "How full the context is"),
    "compact": ((), "", "slash", "Accorcia la conversazione: i passi più vecchi diventano un riassunto", "Shorten the conversation: the older steps become a summary"),
    "audit": ((), "", "slash", "Controlla che il registro di ciò che l'agente ha fatto non sia stato modificato", "Check that the record of what the agent did has not been changed"),
    "tools": ((), "", "slash", "Gli strumenti che ha l'agente", "The tools the agent has"),
    "hooks": ((), "", "slash", "Gli hook che girano attorno ai suoi strumenti", "The hooks that run around its tools"),
    "mcp": ((), "", "slash", "I server MCP collegati", "The MCP servers connected"),
    "reload-mcp": ((), "", "slash", "Rilegge i server MCP senza riavviare", "Read the MCP servers again without restarting"),
    "reload-skills": ((), "", "slash", "Rilegge le skill da ogni cartella senza riavviare", "Read the skills again from every folder without restarting"),
    "reload-plugins": ((), "", "slash", "Cerca di nuovo i plugin senza riavviare", "Look for plugins again without restarting"),
    "memory": ((), "[parole da cercare]", "slash", "Cosa ricorda; aggiungi parole per cercare", "What it remembers; add words to search"),
    "tasks": ((), "[add <titolo> | resume <id>]", "slash", "I compiti aperti di questa conversazione e del progetto", "The open tasks of this conversation and of the project"),
    "rag": (("knowledge",), "[nome | off [nome]]", "rag", "Archivi di conoscenza di questa conversazione", "Knowledge archives of this conversation"),
    "copy": ((), "[n]", "copy", "Copia l'ultima risposta (o l'ennesima dalla fine) negli appunti", "Copy the last answer (or the nth from the end) to the clipboard"),
    "export": ((), "", "export", "Salva la conversazione come file di testo nella cartella corrente", "Save the conversation as a text file in the current folder"),
    "rename": ((), "<nome>", "rename", "Rinomina la conversazione", "Rename the conversation"),
    "branch": (("fork",), "", "branch", "Crea un ramo della conversazione da qui e passa a quello", "Make a branch of the conversation from here and move to it"),
    "branches": ((), "", "branches", "L'albero dei rami: da quale conversazione e da quale richiesta nasce ciascuna", "The tree of branches: which conversation each one comes from, and at which request"),
    "rewind": (("undo", "checkpoint"), "[numero [yes]]", "rewind", "Elenca le tue richieste; con un numero la conversazione torna a quella richiesta (yes se qualcosa non si può disfare)", "List your requests; with a number the conversation goes back to that request (yes if something cannot be undone)"),
    "checkpoints": ((), "[on|soft|off|default | restore <numero>]", "checkpoints", "I punti di ripristino dei file: l'elenco, come si fanno, o rimette i file a uno", "The file checkpoints: the list, how they are made, or put the files back to one"),
    "diff": (("changes",), "[numero | percorso]", "diff", "Le modifiche di questa conversazione nella sua copia della cartella; con un numero o un percorso, le righe di quel file", "What this conversation changed in its copy of the folder; with a number or a path, the lines of that file"),
    "wallet": ((), "", "wallet", "Cosa c'è nel portafoglio: voci, sistemi di pagamento e permessi (mai i valori)", "What the wallet holds: entries, payment systems and permissions (never the values)"),
    "resume": (("sessions",), "[numero | all]", "resume", "Elenca le conversazioni di questa cartella (all: di tutte), o passa a una (il numero dell'elenco) e ne mostra la storia", "List the conversations of this folder (all: of every folder), or move to one (its number in the list) and show its history"),
    "install-skill": ((), "[lista | on|off nome | remove nome yes | indirizzo | nome | yes]", "installskill", "Le skill installabili: l'elenco, accendi o spegni, togli, o un indirizzo o un nome da installare (poi yes)", "The installable skills: the list, on or off, remove, or an address or a name to install (then yes)"),
    "skilluse": ((), "[nome [campo=valore ...]]", "skilluse", "Esegue una skill personale in questa conversazione con i valori dati; senza nome le elenca", "Run a personal skill in this conversation with the values given; with no name it lists them"),
    "start-learn-skill": ((), "", "learnstart", "Da ora le tue richieste serviranno a fare una skill personale", "From now your requests are the ones a personal skill is made from"),
    "stop-learn-skill": ((), "", "learnstop", "Chiede di fare una skill personale dalle richieste fatte da /start-learn-skill", "Ask for a personal skill made from the requests since /start-learn-skill"),
    "stop": ((), "", "stop", "Ferma il lavoro in corso", "Stop the work in progress"),
    "plans": ((), "", "plans", "I piani", "The plans"),
    "skills": (("personal-skills",), "", "skills", "L'elenco delle skill personali", "The list of personal skills"),
    "council": ((), "<domanda>", "council", "Fa discutere una domanda al consiglio, poi risponde avendone letto il verdetto", "Have the council discuss a question, then answer having read the verdict"),
    "init": ((), "", "ask", "Fa scrivere all'agente AGENTS.md per questa cartella", "Have the agent write AGENTS.md for this folder"),
    "review": ((), "[cosa guardare]", "ask", "Rivede le modifiche nella cartella in cerca di errori", "Review the changes in the folder for bugs"),
    "security-review": ((), "", "ask", "Rivede le modifiche nella cartella in cerca di problemi di sicurezza", "Review the changes in the folder for security problems"),
    "research": (("search",), "<domanda>", "ask", "Ricerca una domanda leggendo le fonti stesse", "Research a question by reading the sources themselves"),
}

#: What the model is asked to do by the commands that are requests (the same words as the Chat's, serve/web/slash.js).
ASK = {
    "init": lambda rest: "Look through this folder and write AGENTS.md at its root: what the project is, how to build, test and run it, how the code is laid out and the conventions to follow. "
                         "State only what you checked in the files, and keep it short. If AGENTS.md exists, improve it instead." + (" " + rest if rest else ""),
    "review": lambda rest: "Review the changes in this folder (git diff, staged changes included) for bugs, regressions and missing tests. Report by file and line, the most serious first, "
                           "and say what you did not check. Do not change any file unless I ask." + (" " + rest if rest else ""),
    "security-review": lambda rest: "Review the changes in this folder (git diff, staged changes included) for security problems: injection, unsafe file or network access, secrets, missing checks. "
                                    "Report by file and line, the most serious first, and say what you did not check. Do not change any file unless I ask." + (" " + rest if rest else ""),
    "research": lambda rest: "Research this by reading the sources themselves: search the web, open the most relevant pages (not only headlines or a feed), and compare what they say. "
                             "Answer with what each source says, name the pages you opened and the ones you could not open. Question: " + rest,
}

EFFORT_NAMES = {"none": "none", "off": "none", "low": "low", "medium": "medium", "high": "", "auto": "", "default": "", "xhigh": "xhigh", "max": "max"}
MODE_NAMES = {"plan": "plan", "read": "read_only", "read_only": "read_only", "readonly": "read_only", "ask": "default", "default": "default", "auto": "auto", "automatic": "auto"}


def lang_of(value: Any) -> str:
    return value if value in LANGS else "it"


def commands(lang: str = "it") -> List[Dict[str, Any]]:
    """The commands in the order the Chat lists them, each with its names, argument, kind and description."""
    lang = lang_of(lang)
    pos = 3 if lang == "it" else 4
    return [{"name": name, "alias": list(spec[0]), "args": spec[1], "kind": spec[2], "text": spec[pos]} for name, spec in COMMANDS.items()]


def find(word: str) -> Optional[str]:
    """The name a word stands for (a name or an alias), or None."""
    word = word.lower()
    for name, spec in COMMANDS.items():
        if word == name or word in spec[0]:
            return name
    return None


def skill_prompt(skill_id: str, rest: str) -> str:
    return f"Load the skill {skill_id} with load_capability and follow it. " + ("What I need: " + rest if rest else "Ask me what I need if the skill requires input.")


# -- what the conversation's process answers, as text ---------------------------------------------------------------------------------------------

_T: Dict[str, Dict[str, str]] = {
    "it": {
        "status": "Stato", "mode": "Modalità", "effort": "Ragionamento", "steps": "Passi per risposta", "nolimit": "senza limite", "bias": "Bias di fine turno", "context": "Contesto",
        "messages": "Messaggi", "tools": "Strumenti", "memories": "Memorie", "mcp": "Server MCP", "spent": "Token usati", "role": "Ruolo",
        "ctx": "{0} token su {1} ({2}%)", "summary": "Una parte della storia è un riassunto", "nomcp": "Nessun server MCP.", "tools_n": "Strumenti ({0})",
        "hooks": "Hook", "hooks_none": "Nessun file di hook.", "hooks_files": "File: {0}", "hooks_counts": "Prima degli strumenti: {0}, dopo: {1}", "mem_n": "Memorie ({0})",
        "mem_none": "Nessuna nota.", "mem_nomatch": "Nessuna nota con «{0}».", "perm": "Permessi", "perm_none": "Nessuna regola.", "perm_denied": "Rifiutati finora: {0}",
        "audit_ok": "Il registro è integro ({0} voci).", "audit_bad": "Il registro NON torna: {1} ({0} voci).", "compact_done": "Compattata: da {0} a {1} token.",
        "compact_busy": "Non ora: la conversazione sta lavorando.", "compact_short": "È già corta ({0} token).", "compact_unsupported": "Non disponibile qui.", "compact_moved": "La conversazione è cambiata: riprova.",
        "reload_busy": "Non ora: la conversazione sta lavorando.", "reload_off": "Non disponibile in questa conversazione.", "now": "Adesso", "added": "Nuovi", "removed": "Tolti",
        "mcp_reloaded": "Server MCP riletti (fermati: {0})", "skills_reloaded": "Skill rilette ({0})", "plugins_reloaded": "Plugin riletti ({0})", "warning": "Attenzione",
        "tasks": "Compiti", "tasks_none": "Nessun compito aperto.", "tasks_added": "Compito aggiunto: {0}", "tasks_na": "I compiti non sono disponibili qui.", "error": "Errore: {0}",
        "answered": "Fatto.", "unknown": "Comando sconosciuto: /{0}. Scrivi /help per l'elenco.",
    },
    "en": {
        "status": "Status", "mode": "Mode", "effort": "Thinking", "steps": "Steps per answer", "nolimit": "no limit", "bias": "End-of-turn bias", "context": "Context",
        "messages": "Messages", "tools": "Tools", "memories": "Memories", "mcp": "MCP servers", "spent": "Tokens spent", "role": "Role",
        "ctx": "{0} tokens of {1} ({2}%)", "summary": "Part of the history is a summary", "nomcp": "No MCP server.", "tools_n": "Tools ({0})",
        "hooks": "Hooks", "hooks_none": "No hook file.", "hooks_files": "Files: {0}", "hooks_counts": "Before tools: {0}, after: {1}", "mem_n": "Memories ({0})",
        "mem_none": "No notes.", "mem_nomatch": "No note with \"{0}\".", "perm": "Permissions", "perm_none": "No rules.", "perm_denied": "Refused so far: {0}",
        "audit_ok": "The record is intact ({0} entries).", "audit_bad": "The record does NOT match: {1} ({0} entries).", "compact_done": "Compacted: from {0} to {1} tokens.",
        "compact_busy": "Not now: the conversation is working.", "compact_short": "It is already short ({0} tokens).", "compact_unsupported": "Not available here.", "compact_moved": "The conversation changed: try again.",
        "reload_busy": "Not now: the conversation is working.", "reload_off": "Not available in this conversation.", "now": "Now", "added": "New", "removed": "Removed",
        "mcp_reloaded": "MCP servers read again (stopped: {0})", "skills_reloaded": "Skills read again ({0})", "plugins_reloaded": "Plugins read again ({0})", "warning": "Warning",
        "tasks": "Tasks", "tasks_none": "No open task.", "tasks_added": "Task added: {0}", "tasks_na": "Tasks are not available here.", "error": "Error: {0}",
        "answered": "Done.", "unknown": "Unknown command: /{0}. Write /help for the list.",
    },
}


def words(lang: str, key: str, *args: Any) -> str:
    return _T[lang_of(lang)][key].format(*args)


def _pct(x: Any) -> int:
    return round((x or 0) * 100)


def render(name: str, data: Dict[str, Any], lang: str = "it") -> List[str]:
    """The answer of a command of the conversation's process, as lines of plain text."""
    t = lambda key, *a: words(lang, key, *a)           # noqa: E731
    d = data or {}
    if name == "status":
        rows = [f"{t('mode')}: {d.get('mode')}"]
        if d.get("role") and d["role"] != "general":
            rows.append(f"{t('role')}: {d['role']}")
        rows += [f"{t('effort')}: {d.get('effort') or '-'}", f"{t('steps')}: {d['max_turns'] if (d.get('max_turns') or 0) > 0 else t('nolimit')}", f"{t('bias')}: {d.get('end_turn_bias') or 0}",
                 f"{t('context')}: " + t("ctx", d.get("tokens"), d.get("window"), _pct(d.get("share"))), f"{t('messages')}: {d.get('messages')}", f"{t('tools')}: {d.get('tools')}",
                 f"{t('memories')}: {d.get('memories')}", f"{t('mcp')}: {d.get('mcp_servers')}", f"{t('spent')}: {d.get('model_tokens')}"]
        return [t("status")] + ["  " + r for r in rows]
    if name == "context":
        rows = [t("ctx", d.get("tokens"), d.get("window"), _pct(d.get("share"))), f"{t('messages')}: {d.get('messages')}"]
        if d.get("summarised"):
            rows.append(t("summary"))
        return rows
    if name == "tools":
        return [t("tools_n", len(d.get("tools") or []))] + ["  " + f"{x.get('name')} - {x.get('effect')}" for x in d.get("tools") or []]
    if name == "hooks":
        rows = [t("hooks_files", ", ".join(d["sources"])) if d.get("sources") else t("hooks_none"), t("hooks_counts", d.get("pre_tool"), d.get("post_tool"))]
        rows += [f"{k}: {v}" for k, v in (d.get("events") or {}).items()] + [str(e) for e in d.get("errors") or []]
        return rows
    if name == "mcp":
        servers = d.get("servers") or []
        return [f"{s.get('name')}: " + (str(s["error"]) if s.get("error") else f"{s.get('tools')} " + t("tools").lower()) for s in servers] or [t("nomcp")]
    if name == "memory":
        items = d.get("items") or []
        head = t("mem_n", d.get("count"))
        return [head] + (["  " + f"{m.get('category')} - {m.get('content')}" for m in items] if items else ["  " + (t("mem_nomatch", d["query"]) if d.get("query") else t("mem_none"))])
    if name == "permissions":
        rows = [f"{t('mode')}: {d.get('mode')}"] + ([f"{r.get('action')} {r.get('pattern')}" for r in d.get("rules") or []] or [t("perm_none")]) + [t("perm_denied", d.get("denied"))]
        return [t("perm")] + ["  " + r for r in rows]
    if name == "audit":
        return [t("audit_ok", d.get("records")) if d.get("valid") else t("audit_bad", d.get("records"), d.get("problem"))]
    if name == "compact":
        if d.get("done"):
            return [t("compact_done", d.get("before"), d.get("after"))]
        reason = d.get("reason")
        return [t("compact_short", d.get("tokens")) if reason == "short" else t("compact_" + str(reason)) if ("compact_" + str(reason)) in _T[lang_of(lang)] else str(reason)]
    if name in ("reload-mcp", "reload-skills", "reload-plugins"):
        if not d.get("done"):
            return [t("reload_" + str(d.get("reason"))) if ("reload_" + str(d.get("reason"))) in _T[lang_of(lang)] else str(d.get("reason"))]
        listed = d.get("servers") if name == "reload-mcp" else d.get("skills") if name == "reload-skills" else d.get("plugins")
        head = t("mcp_reloaded", d.get("stopped")) if name == "reload-mcp" else t("skills_reloaded", len(listed or [])) if name == "reload-skills" else t("plugins_reloaded", len(listed or []))
        rows = [head, f"  {t('now')}: {', '.join(listed or []) or '-'}", f"  {t('added')}: {', '.join(d.get('added') or []) or '-'}", f"  {t('removed')}: {', '.join(d.get('removed') or []) or '-'}"]
        return rows + [f"  {t('warning')}: {w}" for w in d.get("warnings") or []]
    if name == "tasks":
        if not d.get("available"):
            return [t("tasks_na")]
        if d.get("added"):
            return [t("tasks_added", d["added"])]
        rows = [("  " * int(x.get("depth") or 0)) + f"{x.get('id')} [{x.get('state')}] {x.get('title')}" for x in d.get("tasks") or []]
        return [t("tasks")] + (["  " + r for r in rows] if rows else ["  " + t("tasks_none")])
    return [str(d)] if d else [t("answered")]

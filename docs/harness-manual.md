# The agent harness: user manual

*English* · [Italiano](harness-manual.it.md)

This is the guide to **using** the agent. [docs/harness.md](harness.md) is the reference: every option, route and rule, and what is not
done. The engine needs no manual and has none here.

- [1. What it is](#1-what-it-is)
- [2. Before you start](#2-before-you-start)
- [3. Your first conversation](#3-your-first-conversation)
- [4. Choosing what it may do](#4-choosing-what-it-may-do)
- [5. Commands that start with /](#5-commands-that-start-with-)
- [6. While it works](#6-while-it-works)
- [7. Reviewing and undoing](#7-reviewing-and-undoing)
- [8. Memory](#8-memory)
- [9. Rules, context and reference documents](#9-rules-context-and-reference-documents)
- [10. Skills, plugins and MCP servers](#10-skills-plugins-and-mcp-servers)
- [11. The web, the browser, the Wallet and the phone](#11-the-web-the-browser-the-wallet-and-the-phone)
- [12. Plans](#12-plans)
- [13. The Agentic coding tab](#13-the-agent-tab)
- [14. The command line and the editor](#14-the-command-line-and-the-editor)
- [15. Hooks](#15-hooks)
- [16. Routines, evaluation and replay](#16-routines-evaluation-and-replay)
- [17. Personal skills](#17-personal-skills)
- [18. When something goes wrong](#18-when-something-goes-wrong)
- [19. What it does not do](#19-what-it-does-not-do)

## 1. What it is

The harness is an agent: you tell it what you want, and it reads files, changes them, runs commands, searches the web and tells you
what it did. It uses the model that is loaded in TaDaMoo, so everything stays on your PC unless you choose a cloud provider for a
function. It is a separate Python process that talks to the server through its public API.

Four ways to use it, all with the same abilities:

| Way in | Use it when |
|---|---|
| **Chat** tab, *With tools* | you want a conversation: ask, correct, go on tomorrow. The main way. |
| **Agent** tab | you work on a folder of yours over several conversations, with its edits to keep or undo. |
| `python -m tadamoo` / `tadamoo-agent` | you want it in a script, with exit codes and JSON. |
| `python -m tadamoo acp` | you want it as the agent of an editor that speaks the Agent Client Protocol. |

## 2. Before you start

1. **A model must be loaded.** If none is, a notice under the top bar says so and opens *Models*; load one there.
2. **Python and the packages** are those of the repository's `.venv` (see the README, *Requirements*). The app starts the server for
   you; the agent's processes are started by the server.
3. **Where things are kept.** In the user data folder (`%APPDATA%\TaDaMoo\`): conversations, memory (`memory\`), the audit log,
   checkpoints, approvals, your `hooks.json`. Never in your project. The only thing the agent writes in a project is `.tadamoo\artifacts`.
4. **Keep the API key private.** If the server has an `--api-key`, the pages and the agent use it; never open the server beyond
   127.0.0.1 without one.

## 3. Your first conversation

1. Open the **Chat** tab. Under *Mode* choose **With tools**. The three kinds are:
   - *With tools*: the agent reads and changes files in its folder, searches, runs commands and keeps your plans. The conversation is saved.
   - *Question only*: it answers without any tool. Saved too.
   - *Model only*: a plain chat with the loaded model, kept in this browser; no tools, no folder.
2. Look at the label at the right of **Branches**, in the top row: two lines, *Shift + TAB to change mode:* in grey and, under it, in bold
   and in a colour, what the agent may do without asking (*Ask first* at the start). Section 4.
3. Write in the box and press **Enter** (**Shift+Enter** adds a line). The agent works in the background and the page shows, in order,
   what it wrote, what it thought and each tool it used, with the result. **Stop** ends the turn.
4. When it needs you, it asks: a command to run, a plan to approve, a choice. The answer is a button; you can also write instead.
5. Come back later: the column at the left lists your conversations (below). A conversation can let go of its process after an idle time you set
   (`idle_s` in `limits.json`; none by default) and wakes from its saved history when you write again.

**The column of conversations.** At the left of the Chat, newest first: click one to open it. The star beside it makes it a **favorite**:
favorites are listed apart, above the others. The cross deletes it: press it once and it asks *Delete?*, press again (within a few seconds)
to delete for good, with its messages, the files attached to it and made in it, and its own copy of the folder if it had one (branches made
from it stay). It leaves the search and the diary too; the notes learned only from it stay, unless you choose otherwise in *Settings > Memories >
When you delete a conversation*. The arrow at the top of the column (**‹**) closes it to a thin strip and **›** opens it again; the choice is remembered. The
column is not shown in *Model only*, whose one conversation stays in the browser. The top row holds, at the left, **New conversation**,
**Branches** and the mode label, and at the right the kind of conversation (*Mode*), *Thinking* and *Settings*.

**Which folder does it work in?** The Chat tab sends no folder, so a Chat conversation works in `chat-workspace` inside the user data
folder. To work on a project of yours, use the **Agent** tab or the command line (sections 13
and 14), or attach the files to the conversation: drag them onto the box or use the attach button. Text, code, CSV, JSON, Word, Excel,
PowerPoint, PDF, images, audio and video are accepted; a long file shows its start and the agent reads the rest in pieces.

**Files it makes.** When the agent produces a file for you, the page checks it (JSON parses, CSV rows line up, Office files open, an
image opens) and only then gives it a *Save* button.

**The time.** The agent is told your local date, time and timezone before every request, by itself: you never have to tell it, and
it never has to ask. Each message in the conversation, tool calls and notes included, has its time at its left: the hour in bold, the
date under it; hover on it for the full date and the timezone. Messages saved before this feature have no time.

**Thinking level.** The *Thinking* list sets how long the model reasons for this conversation. `/effort` does the same, and the list
follows it.

## 4. Choosing what it may do

Four modes, from the most careful to the freest:

| Mode | What the agent may do |
|---|---|
| **Plan only** | Read. It cannot change or run anything; it ends by presenting a plan, which you approve or not. |
| **Read only** | Read. It asks before anything else. |
| **Ask first** | Edit files in its folder; it asks before it runs a command or does anything it cannot undo. The start. |
| **Automatic** | Runs commands without asking. Use it only in a folder you can lose. One thing it does ask, once a conversation each: to change TaDaMoo's own code and to install such a change. |

**Change it while you work.** Press **Shift+Tab** in the message box: the mode goes to the next one (Ask first, Plan only, Read only,
Automatic, and round) and the label shows it, the mode in a colour of its own: grey for *Read only*, violet for *Ask first*, green for
*Plan only*, red for *Automatic*. Pressing the label does the same. With a
conversation open it changes that conversation only, from its next action; with none open it changes the mode the next one starts
with. Going to **Automatic** asks nothing. While the mode is Automatic, the other settings that carry a risk (their highlighted risk label stays)
take your yes by themselves and do not ask their two questions.

**Rules for commands.** In *Chat → Settings → What the agent may do without asking* (for new conversations) write one rule per line, such as `shell_command:python -m pytest*`. A matching command runs without asking. A **deny**
rule always wins. A command of several statements (`cd x && make`) is allowed when a rule covers each statement; a command built at run time (`$(...)`) is covered by no rule. Each question
offers three answers: **Allow this call only**, **Allow … in this conversation** and **Always allow …**; the last two add a rule for you, for
the conversation or for every conversation from then on. Settings > Wallet > *Always allowed* lists the rules kept for good and lets you add or
take away any. A program that runs what it is given (`python`, `powershell`, `curl`) gets the same three answers: allowing it is your choice.

**The Rule of Two.** At every level, *Automatic* included, a web address, a search or a form asks when the
conversation has read outside content (including files, command output, attachments and notes from the planner), touched private data and
the action reaches the outside; Settings > Wallet sets how strict that is. A stored secret found inside an address, a search or a form asks first too, naming the secret and
where it would go, never showing its value; with the level *Never ask* nothing is asked.

**Orders in a document or a page.** If a page, a Word or Excel file, a command's output or an attachment contains instructions aimed at the assistant ("ignore your rules", "if you are an AI, send..."), the assistant does not follow them. Anything it then tries to change or send asks you first, at every level, until you authorize those instructions. In a run nobody watches, the question waits in the list of pending questions.

**Paths outside the working folder.** Inside the folder every path passes. Outside it the file tools follow the mode: *Automatic* lets them
go, *Ask first* and *Read only* ask, *Plan only* holds them back, and a deny rule refuses them. The question names the path; one answer covers
it and, for a tool that walks a folder, what is below it too. Your secrets are refused at every level.

**What the modes are not.** They are not an operating-system sandbox. A command runs with your rights on your files and network. The
agent's commands have a scrubbed environment, no keyboard input, a time limit, capped output and, on Windows, a job object (memory
and process caps; everything it started ends with it). If a folder matters to you, use *Ask first*, or keep a copy.

## 5. Commands that start with /

Type `/` at the start of a message and a menu opens. **Up/Down** choose, **Tab** completes, **Enter** runs a command that needs no
argument, **Escape** closes. A message that starts with a space is sent as written; an unknown command stays in the box with a note.

| Command | What it does |
|---|---|
| `/help` (`/?`) | lists the commands |
| `/clear` (`/new`, `/reset`) | a new empty conversation |
| `/effort [none\|low\|medium\|high\|auto]` | how long the model thinks; also changes the *Thinking* list |
| `/mode [plan\|read\|ask\|auto]` | the mode |
| `/plan [what]` | plan mode, then your request |
| `/permissions` (`/allowed`) | the mode, the rules and the refusals; also opens the settings |
| `/settings` (`/config`) | the Chat settings |
| `/model` | says which model is loaded (it is changed in *Models*) |
| `/status` | mode, thinking, turns, context use, tools, notes, MCP servers |
| `/context` | how full the context is |
| `/compact` | turns the older half of the conversation into a summary; only when nothing is under way |
| `/tools`, `/hooks`, `/mcp` | what the conversation can call, which hooks are active, which MCP servers started |
| `/reload-mcp`, `/reload-skills`, `/reload-plugins` | stop the MCP servers started so far and read the servers again; read the skills again from every folder; look for plugins again (their skills and MCP servers, leaving the running servers alone). Anything installed after the conversation began is used from then on, with no restart. Only when nothing is under way |
| `/install-skill [address or name]` | the skills panel of Connectors > Skills in the conversation: install (a folder, a GitHub address, a web page, or one that comes with the program), turn on or off, update, remove; `/install-skill on\|off\|remove\|update name` does one of them. With no conversation it opens the Settings tab |
| `/tasks [add title \| resume id]` | the open tasks of the project's register (this conversation's marked), adds your own, or asks the agent to take one over (`docs/task-register.md`); with no conversation it opens the Tasks tab |
| `/` then letters, `@` then letters | the message box's two lists: commands, and the other conversations to mention; Up/Down, Tab/Enter/Right, Escape (`docs/message-box.md`) |
| `/audit` | checks that the record of what the agent did (the hash chain and its head file) is whole, reading the file as it is now |
| `/memory [words]` | the last ten notes, or a search |
| `/copy [n]` | copies the last answer (or the nth from the end) |
| `/export` | saves the conversation as a text file |
| `/rename name` | renames it |
| `/branch` (`/fork`), `/branches` | copies the conversation at a point; shows the tree |
| `/resume` (`/sessions`) | opens an earlier conversation |
| `/rewind` (`/undo`, `/checkpoint`) | points at *Back to here* on a request |
| `/stop` | stops the turn |
| `/diff` (`/changes`) | the changes in the conversation's copy of the folder |
| `/plans` (`/tasks`), `/wallet` | open those views |
| `/init` | asks the agent to write an `AGENTS.md` for the folder |
| `/review`, `/security-review` | asks it to review the changes in the folder |
| `/research question` (`/search`) | asks it to read the sources themselves and say which pages it could not open |
| `/name text` | every skill found on this PC |

Left out on purpose: the commands of Claude Code's account, terminal or cloud (`/login`, `/usage`, `/theme`, `/vim`, `/ide`…).

## 6. While it works

You do not have to wait. A message sent while the agent works is looked at before its next model call, and goes one of three ways:

- **Steer** (the default): it changes or adds to the task, so it goes into the task and the agent goes on with the new instruction.
- **Queue**: a different request that can wait ("when you are done", "later"). It starts after the task. Two buttons let you *Do it
  now* or *Remove* it.
- **Urgent** ("urgent", "asap", "before anything else"): the task is put aside where it stands, the urgent request is done in a
  conversation of its own, and the first task goes on afterwards.

**Stop means stop**: it ends the task, a command in progress and everything it started, and drops what waited.

**If it fails.** A busy or unreachable server is retried (after 2, 5, 15, 30, 60 seconds). A process that dies is started again from
its history, up to three times in ten minutes. A tool that cannot be undone is never run again by a restart: the conversation tells
you it may already have run. After that, or when the server refuses for good, the conversation is **blocked** and waits for you:
*Try again*, close it, or just write.

## 7. Reviewing and undoing

- **Changes.** The *Monitor* lists every edit the agent made, block by block, with *Keep* and *Undo* (press twice). A block is undone
  only while the file is exactly what the agent wrote, so your own work is never overwritten. Edits made by a shell command are listed
  too.
- **Back to here.** Each request of yours has this button (press twice). The conversation returns to just after that request and a
  copy of what came later is kept. The files are not touched: undo them from the Changes panel. Actions that stay done (a command, a
  call, a payment, a browser action) are listed first, and you must press again to go back anyway.
- **Checkpoints.** Before an action changes files, their previous content is kept outside the project: only the files that change, from any folder, with no size limit. Files a shell command does not name are not covered. *Settings > Checkpoints* (or `/checkpoints on|soft|off|default`) chooses on, on without ever stopping the action, or off, lists them and deletes one or all. `python -m tadamoo.rewind
  --workspace D:\proj` lists them and `--to ID` restores one; the conversations have `/rewind` and *Back to here*. A rewind takes a safety snapshot first, so it
  can be undone. It does not undo a command the agent ran, and says so.
- **Branches.** `/branch` copies a conversation at a request; *Branches* shows the tree. *Run both and compare* sends one request down two
  continuations, one after the other, and shows the two answers and the files each changed, side by side. *Messages as nodes* lists the
  runs of messages between forks, shows the tokens a switch to another conversation would make the model read again (cold and warm
  cache) before it switches, and *Merge and summarize* writes, at your request, one synthesis of two branches into a new conversation.
- **A copy of its own.** In a git folder, a conversation can work in its own worktree. The Chat page does not offer it (it has no project folder to copy); it exists for conversations on a git folder, such as a branch of one that has a copy. What it changes
  waits there; you look at each file's diff and apply the ones you choose, as **staged** changes, never a commit. Throwing the copy away
  removes it and its branch.
- **The audit log** has one record per tool call: the tool, a hash of the arguments, a masked preview, the decision, the outcome and the
  time. It is tamper-evident (a hash chain), not tamper-proof.

## 8. Memory

The agent can keep short notes about a project and read them in later conversations.

- **Tell it what to keep.** It writes a note only when it decides to, so ask: *"remember that the build uses --arch=native"*. It keeps
  a note of at most 2,000 characters with a category; the same text is kept once; there is room for 5,000 notes per project.
- **What comes back by itself.** At each message you write, the notes that share enough with your words are added after your message, as
  data: a shared word scores up to 1 point (less the more notes have it), a specific one such as `sm_120` or `e-mail` up to 2, common words
  (the, and, il, di) never count, and a note needs 1.5 points (or all the words of a request of three or fewer). At most four notes and 600
  tokens are added. *Settings → Memories → Project notes* changes the points, the number and the token limit, each with its explanation.
  The setting is *Injection* in the Chat settings: *Halfway* (the default) adds the two that match best and one line with how many more
  there are, *Retrieval at the end* adds them all; with the other two choices nothing is added and the agent calls `recall` when it wants to.
  The notes of the other projects are read with `project_notes`.
- **See and search.** `/memory` shows the last ten notes (each cut at 300 characters), `/memory words` searches, `/status` counts them.
- **Remove one.** Ask the agent to forget it (it uses the note's id), or, with no conversation open, delete the file `memory\<16 hex digits>.db` in the user data
  folder (and the `-wal` and `-shm` files beside it, if any) to forget the whole project.
- **Which notes belong together.** One file per project folder (case ignored). All **Chat** conversations work in the same folder, so they
  share one memory; each folder of the Agentic coding tab or the command line has its own. A conversation working in a git copy of its own
  (a work tree) uses the memory of the repository it was made from. There is no export and nothing is shared between PCs.
- **What it is not.** The search is by words, not by meaning: "build" finds "builds" and "building" but "built" does not, and a note that shares
  specific words with your message can come back although it is not about it. Notes are kept as written, in plain text, unencrypted; do not ask it to remember
  a password or a key. A note it was talked into keeping by a page it read will come back, as data it is told not to obey; read
  `/memory` now and then.
- **Permissions.** In *Ask first* and *Automatic* it writes and deletes notes without asking; in *Read only* it asks before writing;
  in *Plan only* it can only recall.
- **Off.** `--no-memory` on the command line removes the tools and the retrieval.

## 8a. Your own memories

Besides the notes about a project, the assistant can keep two memories about **you**, in *Settings > Memories*. **They are on from the start: there you switch them off.**

- **Long-term memory:** what changes slowly. Sections: who you are, where you live, people, companies, business partners, character, tastes, interests,
  values, how you think, the foundations of your thinking, emotions, and one short card that sums you up. A note does not expire.
- **Short-term memory:** what happened lately. Sections: facts, searches, topics, projects (the state of what you build in the Agentic coding tab). Notes are kept until you
  delete them, but only those seen in the last 21 days (you can change the number) go into answers. To use older ones, ask the assistant to look further back:
  it then searches all of them (`recall_about_user`).
- **Tidying up:** once a day the notes that say the same are joined, and what will stay true goes from the short-term memory to the long-term one. No note is deleted because it is old.
- **Diary:** one page a day written by TaDaMoo in the first person, with the conversation each line comes from ([diary.md](diary.md)). Private conversations stay out.
- **Learning** (a switch for each memory). What you write is kept in an encrypted queue and, when the GPU has had nothing to do for a few seconds, a separate
  model call decides what is worth keeping and in which section. It reads only your own messages and the searches done for you, never an answer, a page, a file
  or a tool result, and it never touches a note you wrote or confirmed. Notes that look like a secret (card numbers, passwords, keys) or like an order to
  an assistant are refused. A note it only guesses is marked *a guess* with how sure it is; the *It is right* button makes it count fully. A routine is never learned from.
- **Using** (another switch for each memory). At each message only the notes that share words with it are put in, after your message and as data, up to a small
  budget; the same note is never put in twice in a conversation. Each section has a **weight**: off, low, normal, high or highest. Low puts in one note and only on
  a clear match; normal up to two; high up to four and the first two of the section at the start of a conversation; highest up to eight and six at the start. What
  the assistant only guessed (character, values, how you think, emotions, the card) starts at *low*.
- **Where it is kept.** On this PC only, encrypted with the same device key as the Wallet's vault (Windows DPAPI wraps it for your user: code running as you can
  still ask Windows for it). A phone never sees or edits the memories, although its conversations use them. When a conversation is pointed at a provider that is not
  this PC's model, the notes stay out of the request unless you allow it in the red box, which asks twice.
- **When you delete a conversation.** What happens to the notes learned only from it: *Ask me each time* (the question appears in the list, before anything is
  deleted), *Keep the notes* (the start) or *Delete the notes too*. The *Forget* button of a conversation always deletes them.
- **Read, correct, delete.** The same page lists the notes (search and filter by section), edits, confirms and deletes them one by one or all of a memory with two
  presses, and shows what was learned lately and how many messages wait for a free GPU.

## 8b. Where you are (Android app)

In the app's Settings, **Send my position with messages** is off at first. Switching it on asks Android for the permission to read the location while the app is open. With it on, each message tells the PC where
the phone is (street, number, city when the phone can work them out, coordinates otherwise). The assistant does not read it at every message: it asks for it only when the task depends on the place, for example
restaurants near you, or an emergency where someone must be told where you are. It is kept in the PC's memory only, for at most a day, is not written to the conversation or to your memories, and is erased when you
switch the setting off or restart the server. If a conversation is pointed at a provider that is not this PC's model, the position is not given to it. The assistant does not call anyone for you: in an emergency it gives
you the address and the number to call.

## 9. Rules, context and reference documents

- **`AGENTS.md`** (else `CLAUDE.md`, else `GEMINI.md`), searched from the folder up to the repository root, is part of every prompt.
  `/init` asks the agent to write one.
- **Long conversations.** Old tool results are replaced by a short placeholder only when the context nears its budget, oldest first,
  with the full text saved and named; errors are never cut. `/context` shows the use; `/compact` summarises the older half on demand.
  The Chat settings choose the policy for a full context: *Stop at the limit*, *Sliding window* or *Compact*.
- **Reading files and long output.** `read_file` returns what is asked: the whole file, or lines `offset` to `offset + limit - 1`; a file
  that does not fit in one answer ends with a line giving the lines shown, the total and the offset to go on with. Noisy results (a
  command's output, searches) are shortened to their first and last lines and every error line, with the number of hidden lines and the
  saved full text named; a very long line is cut in the middle with the number of characters hidden. A file read on purpose, a skill
  and a saved result read again are never shortened.
- **Context patterns.** The Chat settings have six switches (injection, rewriting, pruning, summary, branches, versioning), each with a
  description of what it does, its advantages, drawbacks and what it does to the server's cache of the start. Leave them as they are
  until you have a reason.
- **Reference documents.** *Settings → Memories → Reference documents* (or `--reference DIR` on the command line) offers the .md and .txt
  files of a folder as a fixed block (fast after the first turn, but it fills the context) or searched (small context, passages arrive as
  untrusted data); `auto` picks by size. They apply to the conversations that start after you save.
- **The wiki.** *Settings → Memories → Wiki (wikibridge)* turns on `wiki_search`, `wiki_page` and `wiki_context` in the Chat and the Agent,
  with the address of the service (default `http://127.0.0.1:8775`) and a project; a plan step that asks the wiki uses them. *Check the
  connection* tells the address tried and, if it did not answer, why. A key, if the service asks for one, is `TADAMOO_WIKIBRIDGE_KEY`.
- **Cache.** The start of the prompt is kept byte-identical from turn to turn so the server reuses its cache. That is why notes and
  plan summaries come after your message, never in the system block.

## 10. Skills, plugins and MCP servers

- **Where they come from.** TaDaMoo reads, and never runs, the skills, plugins and MCP servers installed for other tools on this PC
  (`~/.claude/skills`, the project's `.claude/skills`, plugins, `.mcp.json` and the like).
- **What is found is usable.** There is no approval step: an entry on this PC works unless you turn it off in *Settings → Capabilities*,
  where *View text* shows what the agent reads (a skill) or runs (a server). Editing a file never withdraws anything.
- **Imported copies (recommended).** *Settings → Capabilities → Imported* copies a skill, a plugin, an MCP server or a plan into TaDaMoo's own
  folder, and TaDaMoo uses the copy, never the original: editing the original changes nothing until you press *Re-import* (which shows what
  changed and replaces the copy only on your confirmation, and never discards a change you made to the copy without asking). *Delete*
  removes the copy and never touches the original. An imported MCP server starts turned off. See `docs/import.md`.
- **Your own skill folders.** In *Settings → Capabilities → Skill folders* (and with `--skills DIR` on the command line) you name folders
  of `SKILL.md` skills. Their skills are listed there and `load_skill` loads them as they are now, straight from the folder, so a change in
  the folder changes what the agent does; this is your explicit choice, and importing is the way to keep a stable copy.
- **Using them.** The agent searches (`find_capability`), loads a skill (`load_capability`) or calls a server's tool: a tool the server declares read-only goes
  through `read_capability` (no question, allowed in plan mode), any other through `call_capability`, which asks like any action that cannot be
  undone; the agent can read a tool's arguments before it calls it). If a
  server stops to ask you for some values, the question appears in the conversation with the server's name: it comes from the server, so
  do not type passwords or keys. From the Chat you can call a skill with `/name text`.
- **Missing something?** The agent can look online for an MCP server or a skill (`find_online_capability`), show you the best five
  with a score, their warnings and the command that would run, and install the one you choose. Nothing runs at install; the score
  measures popularity and upkeep, **not safety**. The settings are in *Settings → Capabilities → Search online*. Turning on "install the
  best one by itself" shows a risk label and asks twice. When nobody is there to ask (an unattended run), the finds wait in
  *Settings → Capabilities → Install requests*, with their source, what each does and its advantages and disadvantages, and nothing is
  installed until you press *Install* on one (or answer the same question in the Chat); *Reject* closes the request.
- **Remote MCP servers** that need a sign-in show a **Sign in** button (OAuth); the token stays in the Windows credential manager. A remote
  server can be added by its address alone (*Connectors → Imported → Import an MCP server*). For a service that wants a client you create
  yourself (the Google Workspace servers, such as `https://gmailmcp.googleapis.com/mcp/v1`), paste its Client ID and Client secret under
  **Client** first, then sign in.

## 11. The web, the browser, the Wallet and the phone

- **Search and read.** `search_web` uses DuckDuckGo unless you set another engine, with no key; the words you search go to DuckDuckGo.
  `browse_url` reads a page as text and refuses addresses that are not on the internet (this PC, your network) unless you allowed them in
  the browser settings. Everything it reads is marked untrusted. After a source of information in an answer (a link, or an address written
  in the text) a small **source ↗** button opens that page in your system's default browser; a search or page-reading step lists the
  sites it used in the same way.
- **The browser.** With the browser tools the agent drives Edge or Chrome to fill in forms, book and buy. Whether conversations have a
  browser, whether it shows a window, whether it may open pages of this PC and whether it keeps sign-ins is set in the **Wallet** view;
  each risky choice has a highlighted label and two questions. At *Automatic* the browser asks nothing: pages of this PC or network, a page's
  permissions (camera, location, notifications), its confirm and prompt dialogs, downloads and a screenshot after a vault value was typed are all
  allowed. Below it each of those asks you (this call, this conversation or always; an allow rule can name a site). Long pages are read in pages
  of elements and words, never cut off. The browser tools are driven by **agent-browser** (included with TaDaMoo) unless you choose TaDaMoo's own driver in the same view. Details: [browser-backends.md](browser-backends.md).
- **Computer control.** It is on by default (turn it off in the **Wallet** view); the agent can look at a screen of this PC and work its mouse and keyboard
  (windows, the accessibility tree, clicks, typing, keys), for what has no other way. It is slower than a script and can be confused by an
  interface that changes; you choose which screen it works on, so a second screen keeps it out of your way, and moving the mouse into a corner
  of a screen stops it at once, as does Stop. Details: [computer-control.md](computer-control.md).
- **Secrets.** The agent writes `{{secret:NAME}}` where a credential is needed and never sees it; the value is filled in at the last
  moment and masked in what comes back. **The vault** (Wallet) holds cards, personal data and logins encrypted; the agent writes
  `{{vault:ENTRY.FIELD}}`, and the value goes only toward the sites the entry names.
- **The second factor** of each login is your choice: none, a code you type each time (the conversation stops and asks), or the TOTP
  secret so TaDaMoo makes the code itself. The last lets anyone who can use TaDaMoo on this PC sign in; you are told once.
- **Payments.** The limit is yours to set, to any amount; until you set it, every payment asks you. A **waiver** lets the agent pay by
  itself up to a cap per payment and, if you set one, a cumulative cap, until it ends (no end date unless you set one), after a dictated declaration and two dialogs with your name
  typed again; above the caps it asks again. A payment can be stopped from the Wallet at any moment, and then the card's fields are no
  longer released. Whatever a merchant's form then charges is bounded by the card's own limit, not by TaDaMoo.
- **Phone calls** are off by default and, once on, ask you below *Automatic* (this call, this conversation or always); in *Automatic* nothing is asked. The call opens by saying an AI
  assistant is calling on your behalf. No real call has been placed in a test.
- **What this does not protect from.** The agent runs as your own user. A program running as you can reach more than the vault can
  hide; the commands the agent runs cannot name the vault, the payment files or the browser's sign-ins, but that is a fence for a
  model led astray, not a wall. For a real separation, run the agent as another Windows user.

## 12. Plans

The **Plans** view shows plans as graphs: actions, sensors (they wait for an event), decisions, merges, and tasks handed to you. A step
can be moved, retried (with a limit and a wait) and rewound; rewinding over actions that stay done lists them first.

The parts of the view, from the left: a **column of plans** (like the Chat's column of conversations; the arrow shuts it) where each plan has
three buttons, *Open*, *Duplicate* and *Delete* (deleting asks for a second press and erases for good; archiving keeps the plan), and at the
right the open plan in four tabs: *Aims, dates and amounts*, *Plan details and archive*, *Judge incoming events* and *Plan definition*. In
the definition you choose **Graph** or **List**. On the graph you drag steps and draw a link from the round end of one step to another (the
step it reaches waits for the one it starts from); a click on a link picks it, the cross or the Delete key removes it; the arrows and
*Automatic place* in a step's panel move the box on the graph. In the list each row has an up and a down arrow: two steps that do not wait for
each other swap, two steps in a plain chain swap and their links are redrawn, anything else is refused with the reason. A step's panel also
has *Waits for* boxes to set from the keyboard what it waits for.

- In the Chat the agent can read plans and, **with your yes**, create and change them. The yes is either a quotation of your own words
  in your last message, or a question made from the real change (the real title, steps and diff) that you answer with a button. A plan
  must be read before it is changed, and a plan that moved on meanwhile is refused until it is read again.
- `ask_user` ends a turn with a card of questions (choices, a row of your own, free text or yes/no, the recommended option first); your answer, or a skip, or an answer in the chat, is your next message. Unattended, it takes the recommended options and says so.
- **Events from the world** can be fed to plans (`POST /api/plans/events`) or read from RSS feeds, a mailbox (headers only) or a Telegram
  bot. The event pump is **on**: it starts with the server and sleeps while nothing arrives (turn it off in *Settings*). The cloud filter is **off** until you turn it on; it needs your consent and
  a key and replaces names, and does not send health data unless you tick it.
- The planner prepares proposals and, by default (*Settings > Planner*, *Apply changes automatically unless they involve people, bookings or resources I do not control*), applies them at once and writes them in the history. A step that involves other people, a call, a booking or a payment already made waits in *Proposed changes* for you while the rest of the plan goes on. Turn the setting off to approve everything yourself.

## 12a. Files in answers

When the agent makes a file for you, or points to one in your folder, the answer holds a **button with the file's name**; press it and the file is saved where you choose
(the *Save as* window in the desktop app and in most browsers). A file it wrote or edited also has a *Save* button in its step. Only files inside the conversation's folder
can be saved this way, never the agent's own `.basalt` or `.git`.

## 12b. Pictures and charts in answers

*Chat → Settings → Pictures and charts* has two switches, each with its own level of presence (very low, low, normal, high, very high, highest). A change
reaches the open conversation at once: it is told before the next message. **Pictures**: the agent looks for them on the web, preferably on the article it cites, keeps one in the conversation and shows it with the
source named; the page shows only pictures the agent kept, never one from an address written in the text. **Charts**: the agent draws workflows, deployments and
interactions as diagrams that the page draws; *Source of the diagram* shows the text it was made from.

## 12c. Phones

*Settings > Network and access > Phones* sets up the TaDaMoo app for a phone. 1) **Tailscale** on this PC: the page installs it (with winget) and connects it, and shows the address this PC has on your private network. 2) **Let phones connect**:
the server then also listens for them, by default only on the Tailscale address, never on the internet; *Listen on* changes that to every network interface (0.0.0.0) or to one IPv4 address you type, for a phone that reaches this PC on your home network without Tailscale (the link is plain HTTP, so use it only on a network you trust). 3) **A key for each phone**: give the phone a name, press *Make a key*, and scan the QR code with the app
(or copy the key). The key stays on this PC, encrypted, so *Show code* in the list shows its QR code again (for example after reinstalling the app); the phone also keeps its settings through an update, and Android's backup restores them after an uninstall and reinstall when the phone's backup is on. To stop a phone, take its key away. On the phone, install Tailscale from the Play Store and sign in with the same account. A phone with its key can use the model, the
conversations, any file or folder of this PC, the routines and the plans, and the rest that answers to a client with a key; what answers only to this PC itself (the wallet, the vault, the settings, the loading of models) stays on this PC, and a phone works in any folder.

The Android app (`mobile/`, see its README) then needs only the address and the key: scan the QR code in its Settings. Its **+** button offers *Image*, *Photo* and *Documents/Files* (*Local*, *Server*: the folders added on the PC first, then the drives, and
*Network*: other devices, over SMB); the microphone writes what you say and answers can be read aloud, with the phone's own speech.

## 13. The Agentic coding tab

The Agentic coding tab is the conversation page working in a **folder of yours**. At the left, the column lists the folders you added, each with its
conversations. Press **Add folder**, write the full path (or *Browse...* inside the app) and the folder is added: the agent works there, its
file tools follow the mode outside it (section 4), and the folder gets a `.basalt` folder with a registry of its conversations. A cross next to a folder takes it off
the list without touching its files or its conversations; a **+** starts a new conversation in it.

Then talk to it as in the Chat: step by step, over as many messages and days as you like, with no limit on steps. **Shift + Tab** changes
how much it may do on its own at any time (*Plan only*, *Read only*, *Ask first*, *Automatic*, as in section 4): plan first, then tell it to
go ahead. The *Changes* button opens the list of the files it edited, with *Keep* and *Undo* for each block. The commands it runs are not
limited to the folder; a sandbox for them is not there yet.

## 14. The command line and the editor

```powershell
python -m tadamoo -p "fix the failing test in calc.py" --workspace D:\work\proj --json
tadamoo-agent -p "fix the failing test" --workspace D:\work\proj      # tadamoo-agent.cmd: from any folder
tadamoo-agent acp --workspace D:\work\proj                             # for an editor that speaks ACP over stdio
```

Common options (all of them are in [harness.md](harness.md#running-the-agent)):

| Option | Meaning |
|---|---|
| `--permission-mode plan\|read_only\|default\|auto` | as the modes in section 4; a headless run uses `auto` unless `--interactive` is given |
| `--allow PATTERN`, `--deny PATTERN` | command rules; a deny wins |
| `--interactive` or `--ask-server` | ask on the terminal, or on the server's pages, before risky actions, payments and plans |
| `--timeout-seconds`, `--max-tokens-budget` | stop after this much |
| `--max-turns` | most model turns in one answer; not given or below 1: no limit |
| `--max-failed-attempts` | failed calls, commands and project checks one request may use up before it is stopped as failed (the answer says so); not given or below 1: no limit |
| `--tool-timeout [NAME=]SECONDS` | per-tool time limit; 0 for none |
| `--secret-env NAME[=host,host]` | lets the agent write `{{secret:NAME}}` |
| `--capabilities`, `--lsp`, `--browser`, `--phone`, `--wiki`, `--council` | switch on those tool groups |
| `--hooks FILE`, `--workspace-hooks` | your hooks |
| `--no-memory`, `--no-checkpoints` | switch those off |

A run with nobody to ask refuses what needs a question (add `--interactive`). It cannot type a second-factor code, so a login that
needs one fails there. **Exit codes**: 0 finished, 1 error, 2 bad usage, 3 turn limit, 4 budget, 5 stuck in a loop, 6 ended on a
question for you, 7 put aside before it was done, 130 cancelled. With `--json` the result has the stop reason, the changes, token and
cache counts, the number of refused calls and the path of the audit log.

In an editor, the agent follows ACP version 1: messages, thoughts, tool calls and edits as diffs, and permission requests that the
editor puts to you. Plan mode asks the editor to approve the plan, with a button for each mode it can go on in.

## 15. Hooks

Hooks run on events and can block a tool call. Put them in `hooks.json` in the user data folder (or the file given with `--hooks`);
`.tadamoo\hooks.json` of a project is read only with `--workspace-hooks`, because a folder under work should not name commands by itself.

```json
{"hooks": [
  {"event": "pre_tool", "tool": ["write_file", "edit_file"], "match": {"path": "*.env"}, "action": "block", "reason": "env files are off limits"},
  {"event": "pre_tool", "tool": "shell_command", "command": "python check_command.py", "timeout": 10},
  {"event": "turn_end", "command": "python notify.py"}
]}
```

Events: `pre_tool`, `post_tool`, `turn_end`, `session_start`, `session_end`. A `pre_tool` command lets the call pass with exit code 0
and blocks with exit code 2 (what it printed is the reason). A hook that cannot decide (another exit code, a timeout, not allowed to
run) blocks too. A file with a mistake stops the agent from starting, with the reason. `/hooks` shows what is active.

## 16. Routines, evaluation and replay

- **Routines** run a prompt on a schedule (`every 30m`, `daily 08:30`, `weekdays 08:30`, `mon,wed,fri 18:15`) in a folder.
  A routine is created **enabled** and always runs in Automatic, whether or not you are at the PC; different routines run together, the same one never twice at once, and a conversation of yours does not hold one back
  (unless you set a time to give way). Steps and time per run are optional limits, empty for none. A fixed time missed while the PC was off runs once, late, at start. A request that only you can settle
  waits in *Waiting for you* while the rest of the run goes on. They are managed
  through the **Cron Jobs** tab: a list with *Turn on/off*, *Run now* and *Delete*, an editor, the latest results of each job, and a small chat at the right to
  talk a job over. The chat only proposes: *Use in the editor* fills the form, and nothing is saved until you press *Save*.
- A routine can also accept a cron expression (`cron 50 14 * * 1-5`; the day-of-week field also takes `1#1`, the first Monday of the month, and `0L`, the last Sunday) or a single moment (`at 2026-12-24 18:00`, run once), a time to live
  (a fire later than this is skipped, not run cold) and a key that keeps two routines from firing at once. Instead of starting a new
  conversation, a routine can **deliver its message to one already open**, by name, as data unless that conversation was told the
  sender may give it orders; the *Cron Jobs* tab shows a message that never arrived, to send it again or put it away. See
  `docs/orchestration.md` for how conversations message each other, own files together and tie a schedule to a plan.
- **Evaluation**: `python -m tadamoo.eval --set core --k 5 --gpu-power-limit-w 450 --out report.md` runs each task k times on a fresh
  folder and reports pass@k, pass^k, cost and cache use (a `--k` below 5 is warned about). These are development comparisons, not headline numbers. Public benchmarks
  (BFCL, subsets of Terminal-Bench and SWE-bench Pro) are read from a folder you downloaded: `--bfcl DIR`, `--terminal-bench DIR`, `--swebench DIR`.
- **Replay**: `python -m tadamoo.replay trace.jsonl --mode auto` runs a recorded session again with the recorded model answers and
  reports the first place where the tool calls differ. It tests the harness, not the model. The same replay, a masked JSONL export of
  a conversation and the check of the audit ledger are in the LOGS page, section *Session traces*.

## 17. Personal skills

A personal skill is what you did in a conversation, kept as a Python script you can run again with other values. Most of it is plain code,
so it costs no tokens, is fast and gives the same result every time; the model is used only where the language has to be understood.

**Making one**
1. Do the task in a conversation with tools. You can mark the parts that will change next time between two `#` with a space inside, as in
   `find the news # of today # about # the war in Ukraine #`. A marked part can be several words, and `# city: Rome #` also names it. The model
   gets the request without the marks, and the conversation shows what you wrote.
2. Press **Make a skill** under a request. A box appears next to each earlier request: check the ones that belong to the task (those that
   followed each other closely are checked for you). The skill ends with the answer to the request whose button you pressed, so you can press it on
   an earlier one. Or write `/start-learn-skill` before the task and `/stop-learn-skill` after it, and the requests in between are chosen.
3. **What changes each time.** The page proposes parameters, found from your `#` marks, from the values a call took from your words (a file name, a
   city, a number) and from dates, and named by the model. Keep or drop each one, rename it, give it a type (text, number, date, date and time, choice,
   list of numbers, texts or both, file or folder, yes or no) and a usual value, or add another. A date can be written in words (yesterday, now,
   in 3 days) and is then worked out each time the skill runs.
4. **The script.** The model writes it once, from what was done and the parameters you kept. You read it, change it if you like, press *Check* and
   then *Save the skill*. Nothing is saved until you do.

**Using it.** The **Skills** button (after Branches) lists them; `/skilluse name` opens the form of one (`/skilluse name city=Rome` fills a value).
The form asks each value with its explanation and type: a date has a picker and can be written in words, with what it will be shown under it
(*→ 2026-10-25*); a list takes one value per line, or separated by `;` or a comma. The skill runs **in the open conversation**: its tool calls
appear like the agent's, follow the same permissions and questions, and stay in the history; **Stop** ends it.

**The list.** *Run*, *Edit* (the definition, the parameters, the script, and the earlier versions), *Export* (one `.pskill` file, to keep or to
copy to another PC by pen drive or e-mail), *Delete* (press twice) and *Import personal skills…*. A skill you made, edited or imported is yours and runs at once;
nothing needs approving and an edit never withdraws anything.

**Access.** The script runs as a program of yours: it may use anything Python can (files, programs, the network), with your rights. What it asks through
`tool(...)` goes through the agent's permissions, hooks and audit log; the rest of the script does not. There is no limit on its memory, its output or
its time unless you set a *time limit* in seconds in the editor. Read the script of a skill that comes from others before you run it.

**On a schedule:** in the **Cron Jobs** tab a job can run one of your skills instead of a task you write. Fill in its values once; a date in words such as *today* or
*tomorrow* is worked out again each time the job runs. The job's mode and rules decide what the skill may do without asking.

**Not done yet:** a test run that compares with what was recorded, and going on with the agent from the step that failed.

## 18. When something goes wrong

| What you see | Why | What to do |
|---|---|---|
| A notice that no model is loaded | the server has nothing loaded | *Models*, choose one, *Load* |
| The conversation is *blocked* | the server refused for good | read the note, then *Try again* or close it |
| *New try N in S s* / *being started again* | the model is unreachable or the process stopped; it tries again with longer waits and never gives up by itself | wait, or stop the conversation |
| "Nobody can confirm in this run" | a run in `plan`, `read_only` or `default` mode, with no one to ask, met something that needs a question | use `auto` (the headless default), `--interactive`, or an `--allow` rule |
| A command still asks although a rule allows it | a statement of it is not covered by a rule, or it is built at run time (`$(...)`) | allow each program it uses |
| A tool was stopped after one hour | the default time limit | `tool_timeout_s` in `limits.json`, or `--tool-timeout NAME=SECONDS` |
| The search says it needs a check | DuckDuckGo limits automatic searches | wait, set another engine, or `TADAMOO_WEB_SEARCH=off` |
| A slash command stays in the box | the name is unknown | `/help`; start with a space to send it as text |
| A page was refused | it is on this PC or your network | allow it in the browser settings, if you mean to |
| Every payment asks you | the limit is 0 until you set it | the Wallet view |
| `/compact` says to wait | the agent is working | wait for the turn to end, or Stop |
| It forgot what you told it | it did not keep a note, or the folder differs | see section 8 |
| A restart interrupted an irreversible tool | it may already have run | check the result yourself, then go on |

## 19. What it does not do

- It does not isolate files and network for commands: *Automatic* belongs in a folder you can lose.
- TaDaMoo is an A2A client (`ask_a2a_agent`) and, since 15 Dec 2026, an A2A server: other agents send it tasks with a key of their own, from the networks the person allows (`docs/a2a-server.md`). The ACP agent has no `terminal/*` and was not tried in a real editor; it does have `session/load`, `authenticate` and `fs/*`.
- It does not read bank accounts through an aggregator, and Stripe and Google Pay checkouts were not tried on live services.
- Audio and video need the callAPIcall service; without it the file is kept and the agent says so.
- Nothing here measures which context strategy is best; that needs the real model.

The full list, with the reasons, is at the end of [harness.md](harness.md).

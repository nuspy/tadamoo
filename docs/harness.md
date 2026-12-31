# The agent harness, the planner and the interface shell

This page describes `harness/` (the agent), the planner, the changes to the web pages and how to check all of it. The
harness is a separate process: it talks to a running TaDaMoo server over the public OpenAI-compatible API and imports
nothing from the engine. `python -m pytest tests` runs its tests without a GPU, against the server with the scripted mock engine.

- [Running the agent](#running-the-agent)
- [How a tool call is decided](#how-a-tool-call-is-decided)
- [Secrets, payments and phone calls](#secrets-payments-and-phone-calls)
- [Context, memory, skills and reference documents](#context-memory-skills-and-reference-documents)
- [MCP and ACP](#mcp-and-acp)
- [The planner](#the-planner)
- [The web pages](#the-web-pages)
- [Personal skills](#personal-skills)
- [Where the person is](#where-the-person-is)
- [The person's own memories](#the-persons-own-memories)
- [Evaluation](#evaluation)
- [Tests and what is not done](#tests-and-what-is-not-done)

## Running the agent

```powershell
python -m tadamoo -p "fix the failing test in calc.py" --workspace D:\work\proj --json
python -m tadamoo.acp_agent --workspace D:\work\proj          # the same agent for an editor that speaks ACP over stdio
tadamoo-agent -p "fix the failing test" --workspace D:\work\proj   # tadamoo-agent.cmd: python -m tadamoo from any folder
tadamoo-agent acp --workspace D:\work\proj                          # = python -m tadamoo acp = python -m tadamoo.acp_agent
```

`tadamoo-agent.cmd` (next to `Avvia-TaDaMoo.ps1`) uses this folder's `.venv` and packages, so it works from the project you are in. There is
no `pyproject.toml`, so nothing is installed and no command is added to the PATH; put the folder on the PATH, or call the file by its path.

The command line (`python -m tadamoo`), the Chat's process (`python -m tadamoo session`) and the editor's agent (`acp`) take the same
options and build the agent in the same place (`tadamoo/stack.py`: `add_agent_arguments`, `agent_settings`, `build_agent`), so what
the Chat can reach, the others can reach:

| option | meaning |
|---|---|
| `--permission-mode plan\|read_only\|default\|auto` | `plan` changes and runs nothing until you approve a plan (see below); `default` allows edits in the workspace and asks for the rest; headless defaults to `auto`, and to `default` with `--interactive` |
| `--after-plan default\|auto` | the mode the run goes on in when you approve a plan |
| `--allow PATTERN`, `--deny PATTERN` | rules such as `shell_command:pytest*`; a deny always wins |
| `--secret-env NAME[=host,host]` | lets the agent write `{{secret:NAME}}`; with hosts, the value can only be sent to them |
| `--rule-of-two {off,ask,strict}` | when an action that reaches the outside asks (default `ask`; see the Rule of Two below) |
| `--vault-dir`, `--payments-dir` | the Wallet's vault and payment systems (`{{vault:ENTRY.FIELD}}`, `request_payment`) |
| `--browser`, `--browser-headless`, `--browser-private`, `--browser-profile DIR`, `--browser-cdp-url URL` | the browser tools and how they run; with a URL the tools drive a browser that is already running (its debugging port) and never start or close one |
| `--browser-backend {agent-browser,tadamoo}` | what drives the browser tools, for everything the vault, sign-ins and payments included (default agent-browser, from `third_party/agent-browser`, when it is found; else TaDaMoo's own driver). The tools and their names are the same ([browser-backends.md](browser-backends.md)) |
| `--computer`, `--computer-prefs FILE` | the computer tools (screen, mouse, keyboard of this PC): off unless asked; the file (computer.json) says which screen the agent works on and is read at each call ([computer-control.md](computer-control.md)) |
| `--browser-consent {follow,necessary,accept,reject,off}`, `--browser-permissions {follow,ask,grant,grant-safe,deny}` | what the browser does about cookie banners and permission requests; `follow` (default) is accept / grant at the Auto level and necessary / ask otherwise |
| `--capabilities` | `find_capability`, `load_capability`, `read_capability`, `call_capability`, `analyze_image`: the skills, plugins and MCP servers found on this PC |
| `--lsp` | `diagnostics`, `go_to_definition`, `find_references` when a language server is found |
| `--council` | `ask_council` (needs two enabled advisers; the Chat always offers it) |
| `--wiki`, `--wiki-project` | wikibridge tools (`TADAMOO_WIKIBRIDGE_URL`, `TADAMOO_WIKIBRIDGE_KEY`) |
| `--skills DIR` | folders with `SKILL.md` skills |
| `--phone`, `--on-behalf-of NAME` | phone tools (`CALLAPICALL_URL`, `CALLAPICALL_TOKEN`); every call asks you |
| `--hooks FILE`, `--workspace-hooks` | your hooks (see "Hooks you write") |
| `--tool-timeout [NAME=]SECONDS` | how long a tool may run before it is stopped; `0` for no limit (see "Time limits") |
| `--context-patterns JSON`, `--context-threshold`, `--end-turn-bias`, `--attachments-dir`, `--outputs-dir`, `--no-memory`, `--no-checkpoints` | as in the Chat |
| `--reference DIR`, `--reference-strategy auto\|cag\|rag\|none` | (headless) reference documents: fixed block, searched passages, or by size |
| `--interactive`, `--ask-server` | (headless) ask on the terminal, or on the server's pages, before risky actions, payments and plans |
| `--max-tokens-budget`, `--timeout-seconds` | (headless) stop after this much |
| `--max-turns` | the model turns one answer may take; below 1 or not given: no limit |
| `--max-failed-attempts` | the failed calls, commands and project checks one request may use up before it is stopped as failed and the person is told; below 1 or not given: no limit |
| `--temperature T` | the sampling temperature of every model call; not given, none is sent and the model file's own sampling applies (see "How a reply ends") |
| `--max-tokens N` | the most one reply may write; not given, the server's own limit applies |
| `--instruction-blocks` | six short working rules in the system prompt (see "Working rules"); off unless asked for |
| `--verify-command CMD`, `--verify-gate {off,unattended,always}`, `--verify-rounds N` | the project's own checks, run before a turn that changed files ends; off by default (see [harness-gates.md](harness-gates.md)) |
| `--role ROLE`, `--safe-command CMD`, `--project-check CMD` | what the agent is for (build, plan, ask, debug, orchestrate, general), the exact commands that run without a question, and the folder's accepted checks for the verify gate (see [coding-mode.md](coding-mode.md)) |
| `--no-compaction`, `--compaction-threshold SHARE` | off, or the share of the prompt budget (0.5 to 0.98, default 0.95) at which the older steps of a long turn are summarised (see [compaction.md](compaction.md)) |
| `--no-budget-grace` | a budget that runs out ends the answer at once, without the warning and the last report |
| `--no-error-classifier` | retry every model error without end; by default a model error that waiting cannot cure ends the turn and shows the error (see [harness-gates.md](harness-gates.md)) |
| `--unattended` | (conversations) nobody answers: a question is approved at once, or says the data is not available, or, if it is for another person, the user, a resource that is not the PC's own or a booking, is parked in the `pending` list while the model goes on |

A headless run has nobody to type a second-factor code; a login that needs one fails there. Payments and plans go through the same question as
a risky action (`--interactive`, `--ask-server`); with neither, a payment above the person's waiver is refused and a plan stays a plan.

The run and its file edits appear in the Agentic coding tab (the edits under Changes) while it works, unless `--no-report`; the reporting
never changes the run, and stops after two failed attempts. An edit made by a shell command (`sed -i`, a script that rewrites
a file) is recorded too: the workspace's text files are compared before and after each command, so it can be reviewed block
by block like the file tools' edits. Binary files, files over 200 000 characters, `.git`, `node_modules` and similar folders
are left out, as are the changes of a command that writes more than 50 files; a workspace of more than 5 000 files or
30 MB of text is not watched.

Exit codes: 0 finished, 1 error, 2 bad usage, 3 turn limit, 4 budget, 5 stuck in a loop, 6 ended on a question for the person
(the answer would be the next message), 7 put aside before it was done, 8 the project's checks still failed or could not be run (`verify_failed`), 130 cancelled. With `--json` the result has the stop reason
(`status` is `success` only for a finished run), the changes, token and cache counts, how many calls the permission layer refused
(`permission_denials`, in all and by tool) and the path of the audit log. The Chat's process reports the same count in each
`heartbeat` and `done` (`denied`) and in `closed` (`permission_denials`); the `session_end` hook is given it too.

Data (audit log, checkpoints, memory, approvals) lives in the user data folder, one folder per workspace, never in the
repository; the only thing written in the workspace is `.tadamoo/artifacts` (full outputs that were shortened).

## Conversations (the Chat's agent)

A conversation is one long-lived process, `python -m tadamoo session`, so a message does not pay for the start (tools,
skills, connections) and the history is kept between messages. The server starts and watches these processes
(`serve/agent_sessions.py`, routes under `/api/agent/sessions`, from this PC and from a phone with a key):

| route | what it does |
|---|---|
| `GET /api/agent/sessions` | the conversations, newest first, with their state: `dormant`, `starting`, `idle`, `busy`, `blocked`, `closed`. A volatile one is listed only with `?window=<its window>` |
| `POST /api/agent/sessions/volatile/ping`, `.../volatile/end` | `{window}`: the window that made volatile conversations (`volatile: true` and `window` on create) says it is still open, or is closed. Ending deletes them for good, with their folder, files and messages (`delete`); a window not heard from for 10 minutes (`VOLATILE_TTL_S`) is swept the same way. The page asks permanent or volatile for every new conversation and beats every 20 s; the phone asks the same and ends them when the person leaves the conversation |
| `POST /api/agent/sessions` | creates one: `workspace`, `mode`, `allow`, `ask_only` (answers without tools), `title`, `inference` (the settings panel's values; without it the machine default, see [inference-settings.md](inference-settings.md)), `max_turns` (the steps one answer may take: `-1`, the default, for no limit, or 1 and more) |
| `POST .../<id>/send` | `{"text"}`; a dormant conversation wakes from its saved history; 409 while it is still answering |
| `GET .../<id>/events?after=N` | what happened since event N: `user`, `ready`, `accepted`, `agent` (assistant text, tool start and end), `retrying`, `restarting`, `stalled`, `ask`, `answered`, `auto_answered`, `pending`, `pending_done`, `done`, `blocked` |
| `GET .../<id>/history` | the saved messages |
| `POST .../<id>/answer` | `{"ask", "value"}`: the person's answer to a confirmation the conversation is waiting for (`asking`); the value must be one of the buttons |
| `POST .../<id>/cancel`, `/resume`, `/close` | stop the turn; go on after a block; end the conversation |
| `POST .../<id>/mode` | `{"mode"}`: what the conversation may do without asking, from its next action on; `auto` asks for nothing |
| `POST .../<id>/effort` | `{"level"}`: `none`, `low`, `medium`, `high` or empty (the model's own); also a field of the create call |
| `POST .../<id>/settings` | `{"max_turns"?, "end_turn_bias"?}`: changes them for the conversation from its next run |
| `POST .../<id>/inference` | `{"settings": {...}}`: the whole settings panel of the conversation, saved with it; the process hears what changed ([inference-settings.md](inference-settings.md)) |
| `POST .../<id>/favorite`, `/delete` | `{"favorite": true\|false}`: the page lists favorites apart, above the rest (the conversation's place in time does not change); `delete` takes the conversation away for good: its process, saved messages, attached and made files and its own copy of the folder (branches made from it stay). `{"notes": true\|false}` on `delete`, `projects/remove` and `chat-folders/remove` says whether the notes learned only there go too; without it the setting `on_delete` decides, and with `ask` the answer is a 409 `ask_notes` with their number and nothing is deleted |
| `GET .../nodes`, `GET .../<id>/switch-cost?current=<id>`, `POST .../merge` | the messages of every conversation as shared immutable nodes (`serve/conv_nodes.py`, one `nodes.jsonl` beside the conversations; a branch is a pointer to a node and writes no history file until it runs): runs between forks; the tokens to read again on switching (`if_cache_cold`, `if_cache_warm`, system prompt and tool list not counted); `{"a","b","instruction"?}`: the model writes one synthesis of two idle conversations into a new one that continues `a` |
| `POST .../<id>/rename`, `/command` | `{"title"}`; `{"name", "args"}`: a slash command the process answers (below), whose answer comes as a `command` event |

The history is saved after every model turn, and a message is on disk before the model sees it. Failures are handled in
two places and never hidden:

* **in the process**: a model call that fails, whatever the error (busy, unreachable, model not loaded, refused), is
  tried again with waits of 2, 5, 15, 30, 60, 120, 180 and then 300 seconds, for as long as it takes, and never ends the
  turn as `blocked`. `retrying` carries the attempt, the wait and `waiting_for` (what is waited for). When the model is not
  loaded and the server does not load it by itself, the conversation asks the Loader to load it (`load_error` when the Loader
  refuses);
* **in the server**: a process that dies or stops answering its heartbeat is started again from its history, after a wait
  that grows with the restarts of the last 10 minutes (0, 2, 5, 15, 30, 60, 120, 180, then 300 seconds, `restarting`
  carries `attempt` and `wait_s`), and the turn goes on (a message it never confirmed is sent again). It never gives up
  by itself; stopping the conversation (`cancel`) or closing it ends the restarts.

A `blocked` conversation waits: `resume` goes on, `close` ends it, a new message also goes on. If the process dies while
a tool that cannot be undone runs, the next start does not block: the model gets a note that the previous call may have
run and must be checked before it is repeated.

**Questions nobody answers.** In a conversation with the person present a question (permission, code, plan, connection
choice, skill question) waits for as long as the person takes. In an `unattended` conversation (routine, plan step, task:
the starter passes `unattended: true` to the create call, or `--unattended`) a question never blocks. One that is not a
named exception is answered at once: approved ("confirm", or the option that says yes), or, for data only the person or a
service can give (a code, a connection's input, a capability choice), answered as not available, and the model is told to
go on with what it has (`auto_answered`: `kind`, `value`, `available`, `source`). A question that involves another person
(a phone call), the user, a resource that is not the PC's own (a payment) or a booking is parked: `pending` carries it with
`source.named` (`people`, `resource` or `booking`), the conversation lists it in `pending`, the model is told the answer is
pending and to go on with other work, and `POST .../<id>/answer` with its id applies the answer later, from the page or a
phone (`pending_done`; a permission the person approves lets the model's repeated call through, and the model reads the
answer as a note at its next turn). Facts about the source are given; the model decides what to do. A conversation's process is closed after a set idle time (`idle_s`; no limit unless you set one; it is then `dormant` and the
history stays). A process silent for `beat_timeout_s` is stopped and started again (no limit unless you set one: a long call without
output is never killed). Both are in `limits.json` (see "Time limits"). The processes end with the server. Secrets are masked before the history reaches the disk.

### The mode, the thinking level and the slash commands

The permission mode (*Plan only*, *Read only*, *Ask first*, *Automatic*) can be changed while the conversation lives: a label by the
*New conversation* button says which one is on (*Shift + TAB to change mode: actual …*), **Shift+Tab** in the message box goes to the
next (Ask first, Plan only, Read only, Automatic, and round), and so does pressing the label. Going to Automatic asks nothing; while
the mode is Automatic, the risk questions of the page's other settings are answered yes by themselves, and show nothing. With no conversation yet, it changes the mode the next one starts
with (the Chat settings' choice); with one, it changes that one only, and the process tells the page (`mode` event). The *Thinking* list
is the conversation's too: a new one starts with its value, a change reaches the process (`effort`), and an opened one sets the list.

A message that begins with `/` and a word is a command (a message that begins with a space is sent as it is; an unknown command stays in
the box). Typing `/` opens a menu: arrows or Tab choose, Enter runs a command that takes no argument. They are the commands of Claude
Code that make sense here, plus TaDaMoo's own:

* **on the page**: `/help`, `/clear` (`/new`, `/reset`), `/model`, `/effort [none|low|medium|high|auto]`, `/mode [plan|read|ask|auto]`, `/plan [what]`
  (plan mode, then the request), `/permissions` and `/settings` (open the Chat settings), `/copy [n]`, `/export` (a text file), `/rename name`,
  `/branch`, `/branches`, `/resume`, `/rewind` (points at the *Back* button), `/stop`, `/diff` (the conversation's copy of the folder),
  `/plans` and `/wallet`;
* **answered by the conversation's process** (`tadamoo/commands.py`, data the page words in its language): `/status`, `/context`,
  `/compact` (the older steps become a summary and the newest stay as written, only when nothing is under way), `/tools`, `/hooks`, `/mcp`,
  `/memory [search]`, `/permissions` (the mode, the rules, the refusals), `/audit` (whether the audit log is whole);
* **knowledge archives**: `/rag` lists them, `/rag name` attaches one to this conversation, `/rag off [name]` drops one or all (`docs/rag.md`); the
  agent also attaches one by itself, from the person's words in any language, with the `knowledge_*` tools (told in its "About yourself" block);
* **requests worded for the model**: `/init` (write AGENTS.md), `/review` and `/security-review` (the changes in the folder), and
  `/research question` (also `/search`), which asks to read the sources themselves and to name the pages it could not open;
* **skills** found on this PC (Settings, Capabilities): `/name text` asks the agent to load the skill with `load_capability` and follow it;
  a skill turned off is not offered.

Not carried over from Claude Code, on purpose: the ones that belong to its account, terminal or cloud (`/login`, `/usage`, `/theme`,
`/vim`, `/ide`, `/remote-*`, `/install-*`, `/voice`, `/mobile`…), and `/model`'s switching, because the model is the one loaded in
Models.

### The time

The agent always knows the person's local date, time and timezone, and is never asked to look them up: before each request (and each
note that wakes it) the loop puts a line of its own in the conversation, `[harness] The person's local date and time: Monday 2026-10-26
00:52 (UTC+01:00, CET).`, taken from the clock of the PC the harness runs on, and the system prompt says to use it. It is a note
(`note: true`), so the page and the history do not show it and a request still counts as one; it comes after everything already in the
conversation, so the start of the prompt is the same from turn to turn and the server's cache is kept. It costs one short line a request.
With the clock on, each message the loop makes also carries `ts`, its time in seconds, which is saved in the history and never sent to the
model (`INTERNAL_KEYS`); the page draws it at the left of the message: the hour in bold, the date under it, in small type (the tooltip has
the full date and the timezone). A message saved before this has no time, and its column stays empty. `AgentLoop(clock=...)` turns it on
(`build_agent` always does; a loop built by hand has none, as before).

### A message written while the agent works

A conversation is never closed while the agent works. A message that comes meanwhile is looked at before the agent's next model
call (never in the middle of a tool: an action that has begun is finished), and `tadamoo/router.py` sends it one of three ways:

| how | when | what happens |
|---|---|---|
| **steer** | it changes, corrects, adds to or asks about the task in hand; also the default when nothing says otherwise | it goes into that task's conversation and the agent goes on with the new instruction |
| **queue** | a different request that can wait ("when you are done", "later", "not urgent", or the judge says so) | it starts when the task is done, on the same conversation; where the model answers several requests at once (`parallel` in `/v1/status`, a cloud provider) it starts at once, beside the task |
| **urgent** | a different request that cannot wait ("urgent", "asap", "before anything else", or the judge says so) | the task is put aside where it stands; the urgent one is done in a conversation of its own; the first one then goes on, told that it was set aside |

The person's words decide first. A weak word of hurry ("subito", "right now") does not make a request unrelated (it may be part of
the task: "write it right now"): it counts only when the judge says the request is a different one. A strong one ("urgente",
"asap") also stops the model call that is being written, so the message is looked at now; what was half written is dropped, nothing
was done yet. The judge (`--router model`, the default) asks the loaded model for one word and gives up quietly; with `--router rules`
only the words decide. Without a verdict the message is **steered**: the person is talking to the agent, so the likeliest thing is
that they talk about what it is doing, and a steered urgent request is still seen by the agent at once.

The page shows what was decided ("Added to what the agent is doing", "It can wait", "Urgent: the task is put aside") and, for a
request that waits, two buttons: *Do it now* and *Remove*. **Stop means stop**: it ends the task in hand and drops what was put aside
and what was waiting. Requests that waited are kept on disk and, if the process dies, are held for the person to release (`resume`).
An urgent request is not put aside for another urgent one: they go in order.

### The Chat and the planner

A conversation has the planner's tools (`tadamoo/planner_tools.py`), unless it is started `ask_only`: `plan_list`,
`plan_get`, `plan_proposals` (what each pending proposal would do: steps added, changed, removed, links; the text is data, so the tool is untrusted) and `plan_step_requests` (the call and the wiki question a step prepared) read; `plan_create`, `plan_set_card`, `plan_decide_proposal` (approve or reject a pending proposal, with the user's yes to that real change), `plan_propose_change`, `plan_mark`, `plan_step_start`, `plan_prepare_call` and `plan_archive` change (`plan_step_start` starts a ready step for the agent: the step is marked in progress and shows in the Tasks panel with its plan, and is marked done or failed after the result is read); `ask_user` asks a question with
buttons. The plans live in the server, in the one store the Plans view uses, and every change made from the Chat names the
Chat as its author in the plan's history.

`plan_get(plan_id, view="compact")` gives a few lines (state, ready steps, values) instead of the full reading, for a conversation that
only needs to check on a plan. `plan_pause` and `plan_resume` stop or restart a plan's schedule without touching the plan; a fire
of a paused plan is recorded `skipped_paused`, not lost. `plan_set_schedule(plan_id, session_ref, schedule, instruction)` makes (or
replaces) a schedule for the plan through `cron_create`: at its time, the conversation named by `session_ref` is sent `instruction`
(or a default note) with the plan's provenance (`tadamoo/scheduler.py`, `tadamoo/cron_tools.py`); `plan_remove_schedule` removes it.
These four, like the others, need the person's yes below `auto`, except that the session that created the plan (`created_by`,
set from the session id when the plan is made) needs none, the same way `auto` does not ask for a change that touches nobody else.

**Every change to a plan has the person's yes, in every permission mode below `auto`; at `auto` it is asked only for the step it touches that involves other people, a call to prepare or effects that cannot be undone (bookings, payments)**, and it is one of two things:

* *their own words*: the call carries a literal quotation (`quote`) of what they asked for. It counts only when it is
  at least 6 characters, is in their latest message, and nothing from outside (a page, a file, a memory, a plan read in this
  turn) came in after that message. It is a brake for the common case, not a proof;
* *a question from the harness*: the question is made from the call's real data (the plan's real title, the real steps, the
  real diff), never from the model's words, and the person answers with a button. The turn waits.

A plan must be read (`plan_get`) before it is changed; the change carries the revision that was read, and a plan that changed
meanwhile is refused until it is read again. A proposed change to a plan's structure is shown to the person as what it adds,
removes and changes, and a no rejects the proposal. With nobody to ask (a headless run) the tool says so plainly and changes
nothing.

At `auto` the decision is made step by step (`tadamoo/planner/involvement.py`: `step_facts`, `split_diff`). A step is an exception by
its data: assignee `third_party`, a `call_request`, or a recorded effect that is a booking, a payment or a resource the software does
not control (`kind` on the effect, or `request_payment`); an effect that is only not reversible does not hold a step back. A step for
the user is a to-do and is not. A change that touches no such step is applied without a question. A change that mixes both is applied for the part that
touches none (`plan:approve` with `safe_only`) and the rest stays a pending proposal, with the steps that hold it back named in
`involves`; a step that depends on a held step is held too. The plan goes on and the tool says what was applied and what waits. A
plan made at `auto` is created without its steps for other people, which wait as a proposal; the person's own quoted words
still cover them. Below `auto` nothing changes: the whole change is asked.

`ask_user` puts a card of one to four questions (single choice, multiple choice, free text, yes/no) with a recommended option first. With "work until done" on, a card whose questions the person's own words already answer, or that ask a fact the agent can read by itself, is settled without them ([job.md](job.md), "A question that does not need the person"). Otherwise it ends the
turn when the person is there; their answer is put in words by the server and is their next message, and they can always answer in the chat
instead. In an unattended run it does not end the turn: each question is answered at once with what the model recommended and every such
choice is reported as an assumption; what involves another person, a booking or a resource is parked. Permission questions (a risky shell
command, a phone call) are put in the conversation the same way. Details, the look at each request before the model works, and the
next-message chips: [intake.md](intake.md).

The conversation is told about the plans in a short note placed *before* the person's message and only when the plans changed
since the last note (the most recently touched plans first, at most 8), so the server's cache is not disturbed and a claim
about plans never follows a message from outside.

## How a tool call is decided

Every call goes through the same gate, in this order: a tool name or arguments that are nearly right are mended (see "Mended calls");
the arguments are checked against the tool's schema (the model gets a message saying what to change); pre-tool hooks (dangerous commands are refused even when everything is allowed, and a hook
that fails refuses too); the permission manager; a checkpoint of the files the call changes (one per turn, filled as calls come); the
tool; secrets masked in the result; results of untrusted tools fenced as data; an audit record.

Permissions: a rule can name a group of tools, `group:read`, `group:write`, `group:shell`, `group:web`, `group:browser`, `group:computer`, `group:phone`, `group:plan`, `group:agents` or `group:mcp` (`GROUPS` in `tadamoo/permissions.py`), and `/permissions` says which deny rule refuses which tool. Plan mode refuses anything that is not read-only; then **deny rules** (matched against every segment of a
shell command and the words inside `cmd /c`, `powershell -c`); then, **at the `auto` level everything passes and nothing is asked, except the Rule of Two and orders found in outside text (below)**: the
person chose that. Below it: tools that always ask (`phone_call`, `meeting_join`); **allow rules**, which cover a command of several statements when each
statement is covered (`cd x && make` needs `cd *` and `make *`; a command built at run time with `$(...)`, a backtick or `%VAR%` is covered
by none); then **safe verification** (a command the person listed or accepted for the folder, written exactly, passes; see [coding-mode.md](coding-mode.md)); then the level: read-only asks for anything, `default` allows reversible workspace edits and asks for irreversible actions.
The Rule of Two asks at every level, `auto` included, and only for an outward action. Text from outside that speaks to the AI (see `inject_screen` below) makes every call that changes or sends something ask, at every level and also where an allow rule covers it, until the person authorizes those instructions; in a run nobody watches the question is parked. `request_payment` carries an allow rule because the payment broker
is its only gate (the person's limit, the waiver, and a question to the person above them). `write_file` and `edit_file` are reversible,
also inside a `.git` folder: no special question, they follow the rules of any workspace write, and the checkpoint before it holds the hooks and
the config. Every question below `auto` offers three levels (this call, this conversation, for good); the last two add an allow rule made from the
tool name (`write_file:.git/config`, `acp_permission:...`, `request_payment:<system>`, `phone_call`) or from the command, and an allow rule also
covers the Rule of Two and a tool that asks every time.
When the technical session's `auto_approve` use is on (off by default), it reads a call the person would be asked about at the read-only and default levels, with their request, and may approve it; it can only say yes, a doubt asks the person, and the Rule of Two, orders found in outside text and tools that always ask never go to it. An approval is reported as an `auto_approved` event.
**Work until done** (`tadamoo/persistence.py`, `tadamoo/completion.py`): one switch for every conversation, in the *Automatic* tab of the window that the button beside Send opens (the same window has *Point by point*, the [Target Loop](target-loop.md), and *Long text*, the [long answers](longform.md)), on by default and kept in `work-until-done.json` in the user data folder (`GET`/`POST /api/persistence`, this PC only; off where nothing configures it, as in a library call). While it is on, when a request starts the technical session's `completion_check` use writes its objective beside the work: up to six outcomes the request asks for, each one checkable, with the request's own limits inside (event `objective`; kept in the mission card, so it survives a fold; what the person adds while the agent works adds its outcomes). When the agent gives a final answer the harness verifies that the request is met: the same use reads the request, that objective, the calls this request made, each with the start and the end of what it was given and of what it returned (the evidence: a result that contradicts the answer counts more than the answer; measured with `tests/live/completion_cases.py`), a line that counts them and the answer (each whole, or its start and end with a line saying the checker left the middle out), and answers in two lines: what the answer openly leaves to the person (that part is settled and is not asked again), then the verdict, yes or `no: ...` with the one thing still missing. It is the only check of an answer against the request: there is no second reading after it. A message the writer of the objective says asks for nothing (thanks, a greeting) is not checked, unless the person adds a request while the agent works. An answer that stops to ask the person something, or says honestly that a thing cannot be done, is met; how the work was done is not judged. A no reaches the agent as a note that names what looks missing and tells it not to do again what is done: to say where the result is if it is there, to do only that part if it is not (`completion_check` event; the limits, the stall guards and the person's stop stay in force). After the first note the agent is sent back again only while facts show new work since the last one (a call that ran, did not fail and was not made before in the request, or a file change), and not when the check finds the same thing twice in a row after such work; there is no fixed number of notes. What the check still finds when the agent is not sent back is told to the person in a line under the answer (`completion_open` event), always shown. What the person added while the agent worked is read with the request. A task or a check sent by the Target Loop gets no objective and no final check of its own: the loop's judge reads its evidence. How a request ended is one result with its reason ([job.md](job.md)). An answer the output limit cut after its continuations is checked like any other, and an order of a schedule or a plan is a request of its own, checked with its own words (they still authorise nothing). A check that could not be made (no session, no time, a reply without a verdict) is not a yes: a line under the answer says why (`completion_skipped` event; a missing session is said once for each conversation). The words of the answer alone send nobody back. **Outcomes and lessons** (`tadamoo/lessons.py`): every request of the person is recorded by code (`Recorder`) and ends as one line in `<project>/.tadamoo/outcomes.jsonl` plus, when something was learned (an error that a later call fixed, a gate failure that was cleared, a loop that ended, a refusal that was worked around, a budget that ran out, a re-read after a fold), lessons in `<project>/.tadamoo/lessons.md` and the global `lessons.md` in the user data folder; the technical session's `lessons` use writes their sentences, and without it the code's drafts stay. The lessons that match a new request are added after it as a note of advice. Entries that read like orders or hold a secret are refused, and the files are plain Markdown the person can edit. **Do the lessons help** (`tadamoo/lesson_uses.py`): each time a lesson is shown, the next call of the tool it is about says whether it worked; the failures for which no lesson was shown are counted beside it. The counts are in `lesson-uses.json` next to the lessons, and Settings > Memories > Lessons shows them for each lesson and in all.
**Course watch** (`tadamoo/course.py`): before each model call of a request, deterministic signals are looked at: the same tool failing the same way, the project's checks failing again, the loop guards striking, a checklist that does not move while half the steps are used, a context close to the masking threshold. The first time a signal appears the agent gets a note with the facts and the matching lessons (`course_check` event); if a failure comes back after the note (the same tool failing the same way, or a run of failed calls), it first gets, once, an explicit look from outside the conversation ([job.md](job.md), "A failure that keeps coming back"), whose answer goes to the agent as a second note; when a signal comes back after its notes, the same card as `ask_user` is put to the person with three options, the first recommended, and the turn ends to wait for the answer (where nobody watches, the recommended option answers). **Lessons view**: Settings > Memories lists the project's and the global lessons with a summary of recent outcomes, and edits, pins, deletes or promotes them to `AGENTS.md` after a preview and a confirmation (`serve/lessons_api.py`, `GET /api/lessons`, `POST /api/lessons/<action>`, this PC only).
**Next steps after a task** (`tadamoo/nextsteps.py`, `Session._next_steps`): after a final answer, where the person is (never in an unattended run, never for a side task, a skill, a plan, or the answer to a card), the harness builds by code, from the facts of the work, up to four plain rows: fix the checks that failed (the gate gave up), finish the items still open on the checklist, go back over the tool calls that failed along the way, run the checks the folder seems to have (named once per project, `--offer-checks`, `tadamoo/project_profile.py`; the server remembers it) or the project's tests when none is set up, and go over the changes made for anything doubtful. They appear only after a task of at least 6 steps or with an open item, once per task, as rows under the answer (event `suggestions` with `kind: next`; the web page and the Android app draw them as plain lines, not chips) that fill the message box when picked: not a question, nothing waits for a reply, and nothing enters the list of what waits for the person (`GET /api/actions`, the Actions tab of the app). With real next steps the model's own suggestions are not made. A real question the agent has to put to the person stays a card (`ask_user`, `tadamoo/questions.py`: single, multi, free, confirm and secret questions, a recommended option, an answer in the chat, answers picked by themselves when nobody is there). The switch is `next-steps.json` in the user data folder (`GET`/`POST /api/next-steps`, this PC only; on by default, off where nothing configures it), shown in Settings > Memories > Lessons.
**Connectors before code** (`tadamoo/integrations/connector_tools.py`): `connectors_list`, `connector_info`, `connector_install`, `connector_uninstall`,
`connector_enable` and `connector_updates` act on the inventory of the Connectors tab through the server's routes. The block "what you are" tells the model
to look for a connector first (installed, offered by the providers, then online with `find_online_capability`), to compare the candidates for the person and
to install the one they choose; a limit of TaDaMoo is reported only when no connector fits or the need is inside TaDaMoo. The author of a study has
`find_connector` and may propose a connector with no change of code.

**Its own settings** (`tadamoo/integrations/settings_tools.py`, `tadamoo/settings_book.py`): `docs/setting-dictionary.md` holds every setting (what it is for,
limits, default, the file and key that keep it, its route), in blocks that are searched by words or tags and never read whole. `settings_find` searches it,
`settings_read` gives an entry with the value now, `settings_change` changes it through the page's own route and reads it back; after content from outside was
read it asks the person. `settings_change_confirmed` is for what widens the agent's reach, calls, spends or sends data out: it asks every time. Keys,
passwords, network access and payments are only the person's. The dictionary is made by `tools/settings/gen.py`: after a setting is added or changed, edit
`tools/settings/table.py` and run it with `measure`, which changes every setting on a server of its own and sees which file changed; a test fails when the
dictionary is not current.

**Tools for the person's own data** (chosen from `docs/plans/tool_coverage_table.md`): `contacts_add`, `contacts_update`, `contacts_remove` and `contact_find`
(`tadamoo/contact_tools.py`, the Contacts tab's file); `lessons_list` and `lesson_add` (`tadamoo/lesson_tools.py`); `outbox_leave` and `outbox_read`
(`tadamoo/integrations/outbox_tools.py`, the mailbox for other agents); `telegram_send`, only to the home channel
(`tadamoo/integrations/telegram_tools.py`); `export_conversation` (`tadamoo/attachment_tools.py`); `cron_runs` (`tadamoo/cron_tools.py`).

**Capabilities the model proposes by itself** (`self_propose_capability`, same module and switch as the limits below): after the person's request is
done, a capability that follows from what TaDaMoo already does, or that is useful in general. The person answers in the chat ("Yes, study it", "Not now");
nothing is studied without their yes, and a refused proposal is not made again.

**Limits of TaDaMoo the model reports** (`tadamoo/selflimits.py`): with the switch on, a conversation has the tool `self_report_limit` and lines in the block "what you are": when a tool it needs is missing, does not fit the job or could clearly be better, the model reports the limit before it works around it (`kind`: missing, unfit or better; `what` it needs; a short name for the `tool`; the `alternative` it can use now). It studies nothing and changes nothing of TaDaMoo. The harness puts the choice to the person in the conversation, a question of kind `self_limit` with two answers: develop it, or use the other way. The other way goes on the person's list (state `other`) and is not put to them again while it is there: the block "what you are" of the conversations started afterwards names it, with the other way. A development asked for is state `study`, and its study starts on the server (`POST /api/self-limits/study`, called by the conversation; `serve/self_study.py`, `tadamoo/selfstudy.py`): the model of the function `self_author` reads the sources with four read-only tools (list a folder, read a file, search, propose) within a stated number of reading calls and hands in an analysis, a plan and the changes as exact text to find and replace or whole new files; a program turns them into diffs, checks that they apply and that the Python compiles, says whether they touch only leaves or the core, and runs the tests the proposal brings with the changed files loaded in place of the real ones for that run only; the model of `self_judge` reads the proposal, the diffs and the tests' outcome and says approve, revise or reject. Failing tests or a `revise` go back to the author once. A proposal that changes code also declares the capability it gives (`capability`: a name, what TaDaMoo can do now, when to use it, the agent's tools that give it), and the program adds that entry to the register of the sources as one more change of the proposal (`tadamoo/selfmade_register.py`, never written by the author; a proposal without it, or one that names a tool no source registers, goes back). No file of TaDaMoo is written at any point: the proposal, its diff and the changed files are kept in `self/proposals/<limit>/` of the user data. The limit becomes `proposed` and the person reads the whole proposal in Settings > Memories > Lessons, in the page, with *Accept* and *Refuse* (`GET /api/self-limits/proposal?key=`, `POST /api/self-limits/proposal`): a refusal puts the limit on their list as the other way; an acceptance is recorded (`accepted`) and, where the self-development copy is set up (`self/copy.json`, `tadamoo/selfgit.py`), the change is put in the copy's chain: a branch from the tip, the proposal's diff applied, its tests run inside the copy, a commit whose last lines (`Self-*`) are read by code; the view says the branch, the commit and the tests, or why it was not put there, and takes it back with a revert commit (`decision: revert`). The sources the server runs from are never written; the change is in use once the program is built and started from the copy. The same view starts a study again or stops one, and takes the person's third answer to a proposal: rework it, with their own words on what to change (`POST /api/self-limits/study` with `notes`; the author gets those words and the proposal they read, and the new proposal says what it answers). The harness then asks a second question (`facts.step` `meanwhile`): whether this request is done the other way until the tool is there. A request the person leaves for the tool is kept with the limit (`waiting`: the conversation and the person's words), to be tried again with it; a limit in `study`, `proposed` or `accepted` met again asks only the second question. A limit the person answered with the other way and that is met more than three times after that is put to them once more, with the count (`facts.step` `again`); the count then starts again. When a capability the conversation can use has removed a limit, the requests that waited for it come back once: a note with the person's own words tells the model to say the tool is there and to ask before doing the request (`selflimits.waiting_note`). Where nobody can be asked (an unattended run) the limit waits on the list (`open`) and is put to them the next time a conversation meets it. The tool's result tells the model what the person chose and what to do next. A report is one line added to `self/limits.jsonl` in the user data folder; reports with the same kind and tool name (what follows in brackets is left out; the first words of the sentence when no tool is named) are one limit and add up. The switch is `self/limits-switch.json` (`GET`/`POST /api/self-limits`, this PC only; off by default and where nothing configures it), read when a conversation starts and shown with the list in Settings > Memories > Lessons; `POST /api/self-limits/decide` takes a limit off the list, so it is asked again, or puts it back. What follows the choice is in `docs/architecture/self-evolution/self-programming.md`. **Frequent tools whole, the others as a list** (`tadamoo/tool_list.py`, `--frequent-tools`; on for the conversations the server starts unless the person turns it off, off in a library call; Chat settings > Rare tools): a conversation's tool definitions stay in its prompt for as long as it lasts, compactions included. With the option on, only the starting set is defined: the 25 tools the person's own use shows as most called (`tools/usage.json` in the user data, counted at every call that runs and started from the audit ledgers of the last 45 days), and `tool_help`, `use_tool`, `find_capability`, `ask_user`. Every other registered tool is one line of the block "Your other tools". The model asks `tool_help` for a definition and calls `use_tool` with the name and the arguments as JSON text; the agent loop reads that call as a call of the tool it names, so its permission, record, time limit and result are the tool's own. A listed tool called by its own name runs too. The definitions never change during a conversation. **What TaDaMoo developed for itself** (`tadamoo/selfmade.py`): a capability that is in the code and is not listed is not used, so the register travels with the code and the harness reads it when a conversation starts. The block "what you are" gets one line naming the capabilities whose tools are registered in that conversation (never one that is not there); each capability is an entry `selfmade:<name>` of the capability index, so `find_capability` gives its tools and when to use it at the moment the model looks for a way, and `load_capability` gives the whole description; `self_status` lists them (`self_developed`); and a limit a usable capability has removed is no longer written in the prompt as "not there yet".
**The folder's own checks, offered once** (`serve/coding_prefs.py`, same card): the first time a conversation in a folder has changed files, and only if the folder still has no accepted or typed checks and was never asked, the card asks "Run these checks before finishing?" with the checks detected from the project files (`tadamoo/project_profile.py`: pyproject/pytest.ini/setup.cfg/tox.ini, package.json scripts, Makefile, Cargo.toml, go.mod, CMake) as a multiple choice (a yes or no for a single one). The server marks the folder as offered when the card is shown, saves the ticked commands as accepted checks (they become safe commands and, with the check gate on, run before an answer ends) and tells the running conversations; ticking nothing is a remembered no. Nothing runs without the person's tick. With the gate off the card says so.
**Shell failures as lessons** (`tadamoo/shell_lessons.py`): a shell or code call that failed and a later call of the same intent that worked count as an `error_fix` only after a real change in between: another program, other flags or arguments, or a file edit. A plain red test run, a failed look around (grep with no match, ls of a missing folder, git status) and the same command run again unchanged are never lessons, unless the command could not run at all (not found, a module missing).
**Troubles** (`tadamoo/resolver.py`, `docs/architecture/self-evolution/troubles.md`): a tool that refuses the same kind of call again and again, or a loop the guard stopped that nothing got out of, is put on the list of limits as found by the harness (the switch is on unless the person turned it off) and taken by a thread of its own after the task: a side model names the cause, the solution is tried, and it is kept as a global lesson (the tool was used wrongly) or one of the conversation (this target only), always with how to solve it; a fault of TaDaMoo starts the study of the fix, which waits for the person's yes and, once installed in the self-development copy, is released. A failing tool brings the lessons about it with its result (`LessonStore.for_tool`).
**Work that repeats** (`tadamoo/repeats.py`): a request signature is its meaningful words, first ten, sorted. When the project's `outcomes.jsonl` holds the same signature at least 3 times, each finished in at least 8 steps, the conversation tells the page once (`script_hint` event, marked in `.tadamoo/repeats.json`): a note in the chat with the "Make a skill" button, which opens the existing request picker on the request just done, and a line in the Lessons view. Nothing is made without the person.
The agent is told about itself by code (`tadamoo/awareness.py`): a fixed block "About yourself" in the system prompt (room for the conversation, when old results are masked and the conversation folded and that the originals are on disk, the limits, what is not available here), and the `self_status` tool, which reads the live numbers (context filled and the next thresholds, steps and tokens used and left, folds so far, loop strikes, gate rounds, refused calls, instructions waiting for authorization). Study and plan: [harness-study/awareness.md](harness-study/awareness.md).
`shell_command` with `background: true` starts a job in a thread of its own and returns its id; `job_status`, `job_log` and `job_kill` follow it (the output is whole once the job ends or is killed), and the next tool result tells the model when a job ended (`tadamoo/tools/background.py`). While a job runs its output is kept and `job_log` reads what is there; the chat shows each job as a block of its own with a colour of its own, filled as the output is written (the `job` and `job_output` events). When the person writes a message that changes or cancels the work while a message's batch of calls is running, the calls not yet made are recorded as "Not run" and the message is read next (`batch_interrupt`, the `batch_interrupted` event); a message that would wait or is a different request does not stop it. The job goes through the same checks as any shell command; it is not kept after the conversation's process ends.

The Rule of Two is kept as three facts about the conversation (`tadamoo/rule_of_two.py`). **Untrusted**: it read content from outside the
person's control: a page, a search result, an MCP or A2A answer, a file, a command's output, an attachment, a recalled note, a note the
planner made from an event. **Private**: it touched a stored credential (`{{secret:}}`, `{{vault:}}`), a file that holds keys (`.env`,
`id_rsa`, `*.pem`, `.aws/credentials`...) or a command or answer that showed a key, an attachment, or the person's own memories.
**Outward**: the tool sends what the model wrote out of this PC (`outward=True` on `browse_url`, `search_web`, `browser_open`, the
browser's click, type, select and key, the computer's click, drag, type and key, `page_images`, `show_image`, `find_online_capability`, `call_capability`, MCP and A2A/ACP calls).
When all three are true the call asks, before an allow rule can pass it, and the question lists the first sources of the first two facts.
With `--rule-of-two strict` it asks after the first fact alone, with `off` never; at `auto` the same level also decides whether an
irreversible action asks once the first fact and a stored secret (or the second fact) are there. The Wallet page sets the level for
the conversations started afterwards. Whatever the level, the arguments of an outward call are searched for the value of a stored
secret, a vault secret field, or a secret read from a file during the conversation (as written, URL-decoded, reversed, in another case,
hex or base64; a value under eight characters only as a whole word); a match asks the person before anything is sent (the question names the
secret and the sites it would reach, never the value; it can be answered for the call, the conversation or for good), and with `off` nothing is asked.

**How freely code runs (`tadamoo/exec_level.py`).** The person chooses, in the Wallet page ("Code the agent writes and runs"), one of three levels for every conversation. It is one file (`exec-level.json` in the user data folder) that a running conversation reads again at its next command. The default is `free`; a process nobody configured (a library caller, a test) is `contained`. What follows describes `contained`. With `free` a command or a `run_code` program runs with the person's own rights: no memory or process cap, no time limit unless the model sets one, the whole environment of TaDaMoo plus the vault's values and the broker's secrets as `TADAMOO_VAULT_<entry>_<field>` and `TADAMOO_SECRET_<name>`, no deny list, no refusal for the person's secret places, no audit hook. The permission level in front of the tool is the only gate, and output is still masked of the values it holds. A time limit of the person's own (`tool_timeout_s`) still applies. `admin` is `free` for a TaDaMoo that runs as administrator: the page says whether it does, and the programs inherit the rights of the process; nothing here elevates by itself.

What this is **not**: an OS sandbox. A command runs with your files and network rights, with a scrubbed environment, no
stdin, a time limit and capped output. On Windows each command also runs in its own job object, created before the command
executes anything: 4 GiB of memory and 64 processes for all of it together, and everything it started is killed when it ends
or times out (a server a command leaves running does not survive it). The deny list stops the obvious system-changing tools
wherever they appear as a command word. File and network isolation (a dedicated Windows user, firewall rules, a VM for
untrusted code) is not provided; until it is, `auto` should only be used in a folder you can lose. Hooks, rules and
the secrets check read what a command *says* and the text of the workspace scripts it names (`tadamoo/secret_scan.py`): a secret limited to some sites
is not given to a command that uses the network without naming one (an address built at run time), and a script that names another site refuses it. A
program that hides its address better than that still needs a firewall.

Checkpoints are stored outside the workspace and keep only what an action is about to change: before a file tool or a shell command
changes a file, the checkpoint stores that file's previous content (or that it did not exist), from any folder, whatever its size. There
is no size limit, no total limit and no rotation; a checkpoint goes only when its owner deletes it (the Checkpoints list in the chat
settings deletes one or all, or `python -m tadamoo.rewind --delete ID|all`). A shell command cannot be known beforehand, so the files its
text names are kept (quoted paths, `*` patterns that match, redirect targets); a folder named is not, and a change the text does not name
(a script that rewrites a tree) is not covered. The setting has three positions: on (a checkpoint that cannot be taken stops the action),
on but never stopping the action (the failure is written in the audit log as `checkpoint_failed` and told to the model), and off. Unset, it
follows the permission level: on, and the second one in Automatic. It is global (`checkpoints.json` in the user data folder), read at
every action, set in the chat settings or with `/checkpoints on|soft|off|default`. Old whole-folder checkpoints are still listed and
restored. Going back to a checkpoint also undoes the later ones (each file returns to its earliest kept state), skips files that already
hold that content, and takes a safety checkpoint of the same files first. To go back:
`python -m tadamoo.rewind --workspace D:\proj` lists the checkpoints with what the agent did after each, and `--to ID`
restores the files (`--keep-new` leaves files created since). Restoring files does not undo a command the agent ran, a call
it placed or an MCP tool, so a rewind over any of those lists them and needs `--yes`; the rewind is written in the audit log
and its safety snapshot can be rewound to as well. The audit log
(`audit.jsonl`) is tamper-evident (a hash chain, a head file, secrets masked), not tamper-proof. Conversations of one folder share it: each
record is appended under a file lock after reading what the others added, so the chain does not fork, and `/audit` verifies the file as it is now.

**The audit log keeps no file contents.** A tool call leaves one record with the tool, `args_sha256` (the SHA-256 of its arguments after
secrets are masked), `arguments` (a masked preview with every value cut at 60 characters), `permission` (`allowed`, `denied`,
`not_required` with no permission manager, or `not_reached` when something earlier refused it), `outcome` (`ok`, `error`, `refused`, `cancelled`)
and `duration_ms` (how long the tool ran), with the reason for a refusal or an error. Actions: `permission_granted` (written before the tool runs, with
outcome `started`, so a crash leaves a trace), then `tool_executed`, `tool_error` or `tool_cancelled`; `permission_denied`, `tool_blocked`
(a hook or a failed checkpoint), `tool_invalid` and `tool_loop` for calls that were not run; `plan_approved`, `plan_rejected`. A call that was mended
before it was checked carries `"repaired": true`. Other actions of the loop: `answer_truncated`, `tool_call_cut`, `answer_empty`, `output_degenerate`
(see "How a reply ends"). Records
written earlier, with the arguments in full, stay in the file and still verify (the chain covers whatever the details hold).
`AuditLedger.verify_integrity()` never raises: a line that cannot be read, a record with a missing field, a broken link, a tampered
record, a damaged head file or a shortened ledger each come back as a reason, and `problems()` lists every one instead of stopping at
the first.

### Plan mode

In plan mode the tools that read work and nothing else does. The model has one more tool, `present_plan(plan)`: the plan is put to the
person like any question the harness asks (a button in the Chat, a prompt in the terminal, the editor's permission dialog in ACP, a page in
the server's approvals), with a note when the agent read content from outside before writing it. A yes ends plan mode and the run goes on, in the
same turn, in the mode the person chose (`--after-plan default|auto`; ACP offers one button for each). `present_plan` is in the tool list in every
mode, so a change of mode never rewrites the cached start of the prompt; outside plan mode it answers that there is nothing to approve. A no, a Stop, or a run with nobody to ask leaves plan mode on and tells the model so. The approval
and the rejection are in the audit log.

### Stopping and time limits

When the steps, tokens or time of an answer reach nine tenths the model is told in a note at the tail; when they run out it gets one more reply, with no tools, to say what is done and what is not (`--no-budget-grace` turns both off; [harness-gates.md](harness-gates.md)).

Stop ends a command that is running: a shell command and everything it started (on Windows the whole job) end within a fraction of a second
after the run is cancelled, instead of when the command finishes. Every tool also has a time limit, one hour unless set otherwise
(`tool_timeout_s` in `limits.json`, which is never unlimited; or `--tool-timeout SECONDS`, or `NAME=SECONDS` for one tool; `0` for none; `ToolRegistry.set_timeout` in code).
`limits.json` lives in the user data folder (`serve/limits.py`): `{"beat_timeout_s": null, "idle_s": null, "compare_wait_s": null, "tool_timeout_s": 3600}`;
`null` or `0` is no limit (default for all but the tool's), `TADAMOO_LIMIT_<NAME>` sets one from the environment, and the file is read again whenever it changes. A tool that runs past it is
stopped and the model is told which tool and how long. The stop is an exception raised in the tool's own thread, so no thread is left running
behind; a tool that is inside one blocking system call stops when that call returns. The clock does not run while the person is being asked
something inside the tool (a plan change, a payment, a code). A shell command keeps its own `timeout` (up to 10 minutes); `transcribe_attachment`,
`run_code`, `spawn_subagent`, `delegate_to_acp_agent` and `ask_a2a_agent` have no default limit, as they wait with a limit of their own or for as long as their task takes.

### Loops

Besides the same call three times in a row, the same error from the same tool twice in a row (the same message, whatever the arguments) adds a
note to the second result telling the model to change what it asks or to take another way; from the third time in a row each one also counts
as a strike, the same strikes that refused identical calls give, and a run with more than two strikes ends as a loop. A model message that is only calls that are cut off or not valid
JSON is sent back with the reason, never taken as the final answer. A strike for calls that could not be read (the same error three times in a row)
counts only when none of the calls of that turn was valid; the valid calls of a mixed batch run, and only the invalid ones get an error.
The loop guard also looks at what calls bring back (cycles of two to four calls, one result for many different calls, long results that repeat),
and a change to the files clears what it counted: see [harness-gates.md](harness-gates.md).

### How a reply ends

The loop reads `finish_reason` of every reply (`tadamoo/agent_loop.py`, `_complete`):

- **Cut by the output limit, with text and no tool call.** The text is kept as an assistant message and a `[harness]` note (`note: true`, at the
  tail, so the cached start is untouched) asks the model to go on exactly where it stopped, at most 2 times per request. After that the answer
  is delivered as it is, flagged cut (`AgentLoop.cut`, `cut` in the `done` event, `turn.cut`). The pieces are joined by `answer_text(turns)`.
  Every cut gives an `answer_truncated` event (`final`, `continuation`, `of`, `degenerate`) and audit record; the Agentic coding tab shows "the model is
  asked to go on (1 of 2)" under the answer while it goes on. A text that is a repetition loop is never continued.
  The cut text goes back to the model only up to its last whitespace (`tadamoo/continuation.py`, `cut_point`): the model starts its new reply
  with the unfinished word, which a new reply could not otherwise do without a space. `join_continuation` puts the pieces together with no
  doubled or missing space, one paragraph break at most, and none of the words (6 characters or more, whole words) the model began a little early
  with. The Agent page does the same on the streamed text (`serve/web/cuttext.js`, the Chat's copy of the two functions); one table of cases
  runs through both (`tests/test_continuation.py`).
- **A tool call cut inside its arguments** is never run. The reply is dropped from the conversation and, when it was asked with a limit (the
  setting), asked again once with none, kept for the rest of the request; when no limit of ours was sent there is no room to give. A call that is
  still cut ends the run as `length` with a notice in `error`. Events and records: `tool_call_cut`.
- **No text after thinking** (an empty reply with reasoning, or one the limit ended). Asked once per request, at a lower thinking level
  (`high` and `medium` to `low`, `low` to `none`) and with a note to answer shortly. A second empty reply ends the run as `empty` with a notice in `error`
  ("The model produced no answer: its thinking used up the whole output..."), never as a silent empty final. Records: `answer_empty`.
- **A repetition loop** (`tadamoo/output_guard.py`). A stream is watched while it is written: the end of the text (answer and reasoning apart) is looked
  at when it first passes 16,384 characters and each time its length doubles; a 60-character unit that comes back 5 or more times and covers at least half
  of a fragment of 400 characters or more is a loop, unless the lines of the fragment mostly differ (tables, logs). The stream is closed, the partial
  answer and any partial tool call are dropped, and the request is made once more with `repetition_penalty` a step higher (1.1 more than the session's,
  at most 1.5; only this server receives it). A reply that the limit ended and that is a loop gets the same treatment. A second loop in the request ends
  the run as `degenerate`. Records: `output_degenerate`. A run without streaming only judges a reply the limit ended.
- `length_stops` (replies the limit ended, per run) is in every trial of `python -m tadamoo.eval` and in its report; so is the number of calls that were mended.
- **A reply still cut after the continuations** shows "The output limit ended this answer" and a Continue button in the Agentic coding tab (the Chat has its own). A text too long for one turn is written in parts by the harness itself (it estimates the length, plans the parts, writes them and checks the whole), after a card offers it when a request asks for over 3000 tokens (about 2000 words); there is no tool for it, so a conversation saved before `plan_long_answer` was removed has a different tool list in its cached prefix once; see [longform.md](longform.md).

The loop passes no temperature and no `max_tokens` unless the session sets them (`--temperature`, `--max-tokens`, the `settings` command of the
conversation's process, `/status`): without a temperature the model file's own sampling applies. **A temperature above 0 makes tool calls less
repeatable**, which is why a session that needs repeatable calls (and every test) sets it. Whether the model file's sampling is as good as 0 for tool calls
is measured with `python -m tadamoo.eval --set core --k 5` (and `--set toolcalls`), once with `--temperature model` (none sent) and once with
`--temperature 0`; the A/B is in `tests/QUEUE_daytime.md`.

### Mended calls

Before the checks and the permission layer see a tool call, `tadamoo/tools/repair.py` mends what is not in doubt and leaves the rest:

- **JSON** by passes: raw control characters inside strings, trailing commas, brackets left open (closed in the order they were opened, not inside a
  string), closing brackets after the end. Text that ends inside a string or after a colon is never completed; a JSON string that holds the JSON of an object
  is read as the object.
- **Value types** against the tool's schema: `"42"` to 42, `"3.5"` to 3.5, `"true"` to true, a JSON text to an array or an object, a single value to a
  one-element array. Anything in doubt stays as it was and fails the check: a property with an `enum` is never changed, `"00123"` stays a string, `"007"`
  is not an integer, `"yes"` is not a boolean.
- **Tool names**: case, separators, CamelCase, a `_tool` suffix, a namespace prefix (`functions.read_file`), text after a quote or bracket, then a spelling at least
  0.7 alike and at most two characters apart (`write_files` is `write_file`; `read_file` is never taken for `write_file`), and only when one tool fits clearly. An unknown name gets up to three near matches, not the list of all tools.

The call that ran is the mended one (it is also what the conversation keeps), with `repaired` in its audit record and on its result.

### Working rules

`--instruction-blocks` adds six lines under `# Working rules` right after the core of the system prompt (`tadamoo/prompt_blocks.py`): act on a request now, change
the query, path or command once before concluding that nothing is there, check what can change, say that something is done only with a tool result or a named blocker,
never invent a result, never end a turn on a promise. A line that names tools names only those the conversation has and is left out when it has none. It is
off by default until `python -m tadamoo.eval --set core --k 5 --instruction-blocks` shows a gain against the same run without the flag (the A/B is in
`tests/QUEUE_daytime.md`).

### Hooks you write

Hooks are commands (or fixed blocks) that run on events. They are read from `hooks.json` in the user data folder (or the file given with
`--hooks`) and, only if you pass `--workspace-hooks`, from `.tadamoo/hooks.json` in the workspace: a folder under work can name commands, so it
does not get to without your say. A file that cannot be read, or has a mistake (an unknown key, an event that does not exist), stops the agent
from starting with the reason: a policy that is silently dropped protects nothing.

```json
{"hooks": [
  {"event": "pre_tool", "tool": ["write_file", "edit_file"], "match": {"path": "*.env"}, "action": "block", "reason": "env files are off limits"},
  {"event": "pre_tool", "tool": "shell_command", "command": "python check_command.py", "timeout": 10, "name": "command policy"},
  {"event": "post_tool", "tool": "write_file", "command": "python format_changed.py"},
  {"event": "turn_end", "command": "python notify.py"},
  {"event": "session_start", "command": "echo started"}
]}
```

| key | meaning |
|---|---|
| `event` | `pre_tool`, `post_tool`, `stop`, `turn_end`, `session_start`, `session_end`, `pre_compact`, `post_compact`, `subagent_start` or `subagent_stop` (what a `post_tool` and a `stop` hook can say back: [harness-gates.md](harness-gates.md)) |
| `command` | what to run (text, or a list of words), in the workspace, with a scrubbed environment and the job limits of any command; the event is given as JSON on its standard input (`event`, `tool`, `arguments`, and for `post_tool` the `result`, masked; for the other events `turn`, `goal`, `stop_reason`, ...) and in `TADAMOO_HOOK_EVENT` and `TADAMOO_HOOK_TOOL` |
| `action` | `block`, instead of a command, only on `pre_tool`: refuses a matching call with `reason`, running nothing; `ask`, also only on `pre_tool`: the person decides the matching call, at every level (a command hook asks by exiting with code 3 or printing `{"decision": "ask", "reason": ...}`; a refusal by another hook wins over a question; where nobody watches the question waits in the pending list); or `plan_event`, on any other event: gives the planner an event whose `text` is the one written here (`{event}` and `{tool}` are filled in, nothing else of the call goes in; only the Chat's conversation has a planner to tell) |
| `text` | what a `plan_event` action tells the planner, up to 300 characters |
| `tool` | a pattern or a list of patterns for the tool's name (`*` and `?`); default every tool; `pre_tool` and `post_tool` only |
| `match` | `{"argument": "pattern"}`: all must match the call's arguments (text, case does not matter); `pre_tool` and `post_tool` only |
| `timeout` | seconds, more than 0 and at most 120; default 10 |
| `name` | what the model and the log call the hook |

A `pre_tool` command lets the call pass with exit code 0; it blocks it with exit code 2 (what it printed is the reason) or by printing
`{"decision": "block", "reason": "..."}`. A hook that cannot decide, because it exited with another code, did not finish in time, could not
start or is not allowed to run, blocks the call too, and says so: a check that cannot run never reads as approval. The built-in refusal of
dangerous commands runs first and cannot be turned off by a file. A `post_tool` hook that exits 2 or prints `{"decision": "block", "reason": ...}`
gives the model feedback beside the result, and a `stop` hook that does so sends it back to work (at most twice per request). Hooks of the other events cannot change the outcome; their failures are
kept and reported, never raised. **What a hook prints is untrusted**: the model sees it cut to 500 characters, with secrets masked, inside an
`<untrusted_data>` block that it cannot close, with the reason for the block outside it. A fixed `reason` you wrote is shown as it is.

## Secrets, payments and phone calls

- **Secrets**: the model writes `{{secret:NAME}}`; the shell tool fills it in at the last moment and masks the value in
  everything that comes back. A secret without hosts, or with `*`, goes anywhere; one with hosts is refused if the command
  names any other host. When a command runs a network tool but names no site the check cannot be made: the command runs and the audit
  records `secret_destination_unchecked`. The sites of a command are read from its addresses (every reading of a
  backslash or an `@`, since parsers disagree on them) and, when it runs a network tool, from bare names (`curl evil.example/x`) and
  `user@host`; file names such as `out.txt` are not taken for sites.
- **The vault** (`vault.py`, the **Wallet** view): cards, personal data for bookings, logins, secrets and OAuth clients (Client ID and Client secret), in one file encrypted
  with AES-256-GCM under the device key (Windows DPAPI wraps the key for this user; code running as the same user can still ask
  Windows for it). The model writes `{{vault:ENTRY.FIELD}}`; the value is put in only where a tool uses it, only toward the
  sites the entry names (none or a star: any site; the entry form has a *Use anywhere* box), and masked again in what comes back, one-time codes included.
  The list shows which fields are set and the last four digits of a card; the owner can show or copy a value when editing an entry (the page asks the server on that press, nothing the model can call does), generate a password, search and filter, and import the logins exported by Edge, Chrome, Firefox or a password manager as CSV, each one sent only to its own site. `browser_sign_in` fills a login's user name and password into the page's sign-in fields. A conversation that holds a vault
  entry counts as holding a secret for the Rule of Two, decided at each tool call, so an entry added in the page reaches a running conversation.
  The agent asks the person for a secret with an `ask_user` question of kind `secret` (`vault_entry`, `field`, optionally `vault_kind`): the card
  has a hidden field, the server writes the value into the vault before the answer goes on (`SessionManager._save_secrets`), and the model reads
  only the placeholder. Questions naming one entry fill it in one write; a new entry takes the kind named, or the one its fields belong to
  (`kind_for_fields`: client_id and client_secret make an OAuth client, username and password a login, anything else a secret). Unattended, a secret
  is never answered nor parked. A remote MCP server's Client form can take its client from an OAuth entry (copied when it is saved). A connector
  installed as a program that reads a variable named like a client id or secret (`...CLIENT_ID`, `...CLIENT_SECRET`) gets it, when its own entry
  is not set, from the OAuth entry chosen in its Configure form (per account), or from the vault's only one (`discovery/installed.py`).
  What comes back is masked of a value in its forms: as it is, reversed, in the other case, base64, hex, percent-encoded, and a card number
  however its digits are spaced. **A cipher, or a value cut in pieces, cannot be recognised in text**: what keeps the model from deriving
  a value is that it never has one, and a model that can run commands as this same user on this PC can reach more than the vault can
  hide. For that reason a command cannot name the vault, the payment files, the control token or the browser's profile (a fence for a model
  led astray; programs the agent runs are held back by the hook described under Running code, and the file tools never open these places), and the real separation is to run the agent as another user. On Linux and macOS there is no DPAPI: the device key
  sits beside the vault, readable only by its owner, so the file is protected from a copy of itself and from other users, not from this user.
  A **backup** (Wallet view) is the entries under a key made from a passphrase the person chooses (scrypt, AES-GCM), to keep or to open on
  another PC; making one and reading a value (`vault_revealed`, by name) are written to the payment ledger.
- **The second factor** is the person's choice for each login: none; a code typed each time (the conversation stops and asks in
  a box whose answer reaches the tool and is kept in neither the conversation nor the history); or the TOTP secret, so that
  TaDaMoo makes the code (RFC 6238) with nobody asked. The last one lets anyone who can use TaDaMoo on this PC sign in: it is
  offered, with that said once, and not refused.
- **Payments**: a payment system is held by a card or a login of the vault (or by a provider's own virtual card, token or
  mandate). The broker (`payments_broker.py`) keeps a state file signed with the device key and a hash-chained ledger under a
  file lock, re-read on every request, so a revocation made in the page applies at once, the server and the conversations'
  processes keep one chain, and a payments file that fails verification is set aside (renamed `.damaged-<time>`), the rows that still read are kept in a new chain, the amounts spent are worked out again from them and payments go on with a `ledger_recovered` row and a warning event (the state file `payments_state.json` still stops payments when its signature fails). Amounts are exact cents, with every digit kept
  (up to 60, only so that a number cannot fill the memory). The limit is the person's to set, to any amount; until it is set it is 0 and
  every payment asks the person. A waiver (the design's level 4, §4.8.4) lets the agent pay by itself up to a cap per payment
  and, if the person set one, a cumulative cap, until it ends (it has no end date unless one is set); above them it asks again. Granting one is the dictated declaration (checked in Italian
  and English against the chosen amount), the release and acceptance dialogs with the name typed again, and an AES-256-GCM
  evidence dossier (needs the `cryptography` package, see `tadamoo/requirements.txt`). The agent can only *ask*
  (`request_payment`, offered when a payment system exists, with the `site` that will take the payment); nothing it can call grants or
  widens a waiver. A waiver may name the only sites it covers. An approved payment has an id and lets the fields of the system's card out
  of the vault, as placeholders, to the site it named, nine times at most and for ten minutes at most, **and only while it still
  stands**: each time a field is released the vault asks the broker, from the signed state and the ledger on disk, whether the waiver is in
  force and nothing was revoked or removed since, so "Stop" in the page closes a card already released, from another process, and also a
  payment the person confirmed by hand. The question to the person is asked with no lock held, so Stop works while it is open. Changing a
  system's currency, credential or card ends its waiver. The person can turn the guard off for a card. **No payment connector moves money by
  itself**: what is paid is paid when the form is sent through the browser tools; the amount is checked when the payment is asked for, and
  what a merchant's form then charges is bounded by the card's own limit, not by this check. The dossier holds the hash of each source
  file of the agent and the server with the version, and the clock's offset from a network time server (one UDP packet; null if none answers);
  it does not hold screenshots of the dialogs, which a page cannot take of itself. Stripe and Google Pay are paid as any web checkout is, in the page, when the person asks the agent to do it: there
  is no connector for them. A Stripe form, hosted by Stripe or embedded in the shop's page, is reached; a Google Pay button needs a browser signed in
  to Google, which is the kept profile above, and its sheet is a window the browser follows. None of these was tried against the real services. Decisions still yours: the default 30-day expiry and a lawyer's review of the three dialogs.
- **The browser** (`browser.py`, `--browser`): Edge or Chrome on this PC, driven over the DevTools protocol, for forms, purchases and
  bookings (`browser_open`, `browser_read`, `browser_click`, `browser_fill`, `browser_type`, `browser_select`, `browser_upload`, `browser_wait`, `browser_rows`, `browser_scroll`, `browser_person`, `browser_press`, `browser_back`).
  An action answers with what changed on the page, not with the page again, and element numbers stay each element's own ([computer-control.md](computer-control.md), «One way of working»).
  Where the conversation has a place for files (the Chat), `browser_screenshot` keeps a PNG of the page as a file of the conversation, and `browser_open`, `browser_click`,
  `browser_select`, `browser_press` and `browser_back` take `screenshot: true` to keep one of the page they lead to. The result names the file (its path, `output:<id>` for
  `analyze_image`, and the `tadamoo-file:` link to show it); the call is in the audit log. In a browser where a vault value was typed a picture could show it (it cannot be masked like text): at the Auto level it is taken, otherwise the person is asked.
  A page is read as numbered elements and text, fenced as untrusted. Nothing is cut off: `browser_read` takes `offset` and `limit` (the list is read in pages of 150
  elements), `contains` and `role` (only the matching elements, numbered as on the whole page), and `words_from` and `words` (the text, 1000 words at a time); a cut says how to read on. A vault value is typed only if the page's site is one the
  entry names, and a field that holds one is listed as set. Each conversation has its own browser, and the
  browser ends with it, however it ends. By default its profile is thrown away with it; the person can choose to keep one profile, so that
  the sign-ins they make in it (Google, a bank, a shop: **Open the browser to sign in** in the Wallet view) are there in every conversation.
  Only one browser at a time can use that profile; another conversation starts with a fresh one and is told so. Pages on this PC or its
  network (private, loopback, link-local, shared-carrier ranges such as a tailnet) are reached at the Auto level and when the person allowed them in the Wallet view; otherwise opening one asks the person (`browser_private_page`, this
  call, this conversation or for good, per host). Without that, every request of
  a page and of its frames goes through a check before it leaves, so a link, a redirect, a script or an image cannot reach them, and a refused
  one is reported to the model. A name that resolves to another address between the check and the request (DNS rebinding) is not stopped.
  A value from the vault is typed on a plain `http` page of the internet only when the person allows it (`browser_insecure_typing`; at Auto it is allowed). The browser's debugging port listens on 127.0.0.1 without a
  password, so a command run as this user can reach the browser and its cookies; this is the same limit as above. It reaches the page, the frames of its own site, the frames of other sites the page
  holds (an embedded Stripe card form: each is a session of its own, and a value typed there goes only to a site the vault entry names), and
  the windows the page opens (a payment sheet), which become the page it works on until they close. Whether the conversations have a
  browser, whether it shows a window, whether it may open pages of this PC and whether it keeps sign-ins is set in the Wallet view, each risky
  choice with a highlighted label and two questions.
  What would hide a page is dealt with by the harness itself, by fixed rules (`browser_consent.py`) and the person's two policies (Wallet view, or
  `--browser-consent`, `--browser-permissions`), never by the page's words. At the Auto level the browser asks nothing; below it each question
  (`browser_private_page`, `browser_permission`, `browser_dialog`, `browser_download`, `browser_screenshot`, `browser_insecure_typing`) goes through the
  conversation's confirmation with the three answers, and an allow rule can name a site: `browser_permission:https://shop.example:camera`, `browser_dialog:*`. *Cookie banners*: after a page loads (and for a few seconds if the banner
  comes late) the browser looks for a known consent manager's container (OneTrust, Cookiebot, Didomi, Quantcast, TrustArc, Usercentrics, Iubenda,
  CookieYes, Complianz, Osano, Sourcepoint, Google's consent page) or a dialog or pinned banner that speaks of cookies or privacy, and only inside
  it clicks a plain button whose label matches a fixed phrase in English, Italian, French, German or Spanish. `follow` (default) is `accept` at the Auto level and `necessary` below it; `necessary` rejects, or keeps
  only the necessary, or opens the settings to reach one of those, and accepts only if none can be used; `accept` accepts; `reject` never accepts;
  `off` leaves banners to the model. It never clicks a link that goes elsewhere, a button that sends a form, or a label that asks for a payment, a
  sign-in or a download; a newsletter pop-up is closed by its close mark, never subscribed to. Each click is recorded in the audit ledger and put at
  the top of the page the model reads (`consent banner: clicked "Reject all" (policy necessary)`). A page can still imitate a banner in a dialog; the
  worst a click there does is what the page's own plain button does. *Permissions*: before any page loads every permission that reveals the person
  or reaches a device (notifications, location, camera, microphone, screen, clipboard, MIDI, sensors, payment handlers...) is set to refused in the
  browser's profile and through the DevTools `Browser.setPermission`, and the browser starts with `--deny-permission-prompts`; no flag that answers a
  prompt is ever passed. `ask` puts the question to the person (site and permission, through the conversation's own confirmation) when a page asks, and
  grants for that site only on a yes; `grant-safe` also allows only writing to the clipboard. USB, serial and HID choosers are never granted. JavaScript
  dialogs never send anything: an alert is accepted, a question or a prompt dismissed, a warning on leaving accepted only when `browser_open` or
  `browser_back` asked to go; each is reported to the model.
- **Phone calls** (`--phone`): below the `auto` level `phone_call` asks (this call, this conversation or for good); the call opens by
  saying it is an AI assistant calling for you; what the other person says is untrusted. Tests of real calls are skipped
  and queued in `tests/QUEUE_live_calls.md` until you authorize them (`TADAMOO_LIVE_CALLS=1`).
- **Voice** (`--voice`, given to every conversation that is not ask-only): the model is told in its prompt what the voice can do, has `voice_status`, `voice_help`, `voice_say` (in the language of
  the text), `voice_transcribe` (says the language it heard), `voice_language`, `meeting_info`, `meeting_join` (asks every time, like `phone_call`) and `meeting_leave`, and gets the voice's live
  state in the `[state]` note. See `docs/voice/harness.md`.
- **Recordings** (audio and video attachments): the same callAPIcall client sends a file to the service's analysis routes in
  chunks, follows the job and reads back the transcript (`start_media_analysis`, `wait_media_analysis`, `media_transcript`,
  `format_transcript`). The service runs one job at a time (the client says `busy`), takes only the sound of a video and needs
  ffmpeg; a file it would refuse, or one over the caller's limit, never leaves the machine. The transcript is untrusted text.
  The Chat does not use this yet: the plan is in `piano_chat_planner_modelli.md` (Fase 4b).

## Context, memory, skills and reference documents

- Old tool results are masked only when the context nears its budget, oldest first, with the full text saved and named in the
  placeholder; long outputs keep their head, tail and **every error line** (a line over 2000 characters is cut in the middle and a whole result is held to 40,000 characters, with the
  full text saved and named at the end); JSON is trimmed and HTML reduced to text. The
  system block is byte-stable so the engine's prefix checkpoint is reused; retrieved memories go after the goal as untrusted data.
- When masking is not enough, the older steps of a long turn become a structured summary and the newest stay as written, with an
  identifier audit and a report of what the server reads again; the settings of a conversation: [compaction.md](compaction.md), [inference-settings.md](inference-settings.md).
- **Code is never masked or summarised in a session with file or shell tools** (the Agent): code the person sent, code the model wrote, source it
  read or searched, and shell output that is source stay whole, up to 60% of the prompt budget; past that the oldest code results are masked
  again with a note, an event `code_masked` and an audit record, and the model is told once. In the Chat (no such tools) code in a message
  older than 4 messages (3 to 5) reaches the model as a plain description with the original saved in a file; see
  [context-layers.md](context-layers.md#code).
- `repo_map` lists the source files of a folder with the classes, functions and methods in each (Python through `ast`; JavaScript,
  TypeScript, C, C++, CUDA, Go, Rust and Java through cautious line patterns, so a miss is a missing line, never an invented one), the
  most relevant files first: changed lately (modified time), used by other files (how many mention the names they define), or named
  in `focus`. It stops at a token budget (default 1500, at most 8000) and says how many files it left out; no one file takes the whole
  map. It reads files only, skips dependency, build and hidden folders, and does not use tree-sitter or git.
- `repo_diagram` (`tadamoo/repodiagram.py`) draws a folder as Mermaid text worked out from the files, with no model, the same on every run: `kind` `imports`
  (which module imports which: Python, JavaScript/TypeScript and C/C++ imports that resolve to a file in the folder, one node per file or, when there are too
  many, per folder with the number of imports on each arrow; the least-connected nodes go first past `max_nodes`) or `folders` (the folder tree with the count of
  source files in each). It reads files only (pure effect), reaches a folder outside the workspace as the level allows, and the result carries a `mermaid` block the model puts in its answer.
- `docx_outline`, `docx_read`, `docx_edit` and `docx_create` change Word files (`.docx`) on the CPU: numbered addresses (`p12`, `t2`, `t2.r3.c1`), several edits in one atomic call, optional tracked changes, a checkpoint and rewind like `edit_file`; described in [docx-tools.md](docx-tools.md). Excel, PowerPoint and PDF files have their own tools (`xlsx_*`, `pptx_*`, `pdf_*`), see [document-editing.md](document-editing.md). Reading a document to understand it is `read_document`, not these.
- The file tools are described in [harness-file-tools.md](harness-file-tools.md): `edit_file` takes several edits per call and finds its target through exact, trailing-whitespace, indentation and Unicode passes (a tolerant pass only when exactly one place matches), errors show the closest text with line numbers; `write_file` refuses to replace a file that was not read in full or changed since, or a summary of it, unless `overwrite`; a syntax check (`--edit-guard` off, warn, block) follows each write; `read_file` can number lines and return the block around a line; `search_code` (a regular expression over the text files, `.gitignore` aware, no ripgrep needed) and `tree` (line counts per file and folder) are pure tools.
- `AGENTS.md` (else `CLAUDE.md`, else `GEMINI.md`), searched from the workspace up to the repository root, is part of the prompt. Only its first 32 KiB are
  read; a longer file ends with the line `[AGENTS.md was cut at 32 KiB; N bytes ignored; read the file directly]` in the prompt, and `/context` and `/status` show it (`notices`).
- The start of every request is the system prompt and then the tool list, and the server reuses it only while it is identical. The tools come in three groups,
  each by name: the fixed ones, those the conversation's setup adds, and those of outside servers last, so adding a server or a mode change moves nothing before it.
  `/context` lists the size in bytes and a short hash of each block of the prompt (`system_core`, `environment`, `project_rules`...) and of each group of tools
  (`tools:stable`, `tools:session`, `tools:external`), then of the whole start (`prefix_sha`): when a hash changes between two requests, everything after that
  part was read again.
- Text from outside is written as `<untrusted_data source="name" id="16 hex digits">...</untrusted_data id="...">` (`tadamoo/untrusted.py`): the id is random for
  each block, so no text can close it; before the text is placed in it, the boundary tag in any form (full-width letters, CJK brackets, zero-width characters,
  spaces) is replaced by `[/untrusted_data]` and the control tokens of chat templates (`<|im_start|>`, `<|endoftext|>`, `[INST]`, `<<SYS>>`, `<start_of_turn>`, any
  `<|...|>`) by `[REMOVED_SPECIAL_TOKEN]`. Code that compares two fenced texts compares `untrusted.normalize(text)`. The working folder in the prompt has its
  control, format and separator characters removed.
- Memory is SQLite full-text search per workspace, kept in the user data folder (never in the repository); identifiers such as
  `sm_120` are searchable, and a question whose words are not all in a note still finds it. The model keeps notes itself with
  `remember` (a note and a category; the same text is kept once, with no limit on its length or on how many are kept), reads them with `recall` and deletes
  one with `forget`. What `recall` returns is untrusted data like the notes that arrive after your message, and none of it goes
  into the system block, so the engine's cached start does not change when a note is added. With `use_memory` off the three tools
  are not offered. Limits, as read in the code: the file is named by the hash of the workspace's full path (case ignored), so a
  conversation working in its own copy of a folder has another memory, and a Chat conversation, which names no folder, works in a folder of its own, `chat-workspace/<id>` of the user data folder (its notes, artifacts and
  audit are its own; the hooks, MCP servers and skills of `chat-workspace` itself still apply, and so does its register of open work and its archives); notes are stored as written (not masked,
  not encrypted); the model alone decides what to keep (the system prompt does not mention the tools); `remember` and `forget` are
  reversible, so they ask nobody at the `default` and `auto` levels; the notes the retrieval adds at the tail stop a quotation from
  confirming a plan change (`untrusted_since_user`) but, like a `recall` result, set the Rule of Two flag; the search is by
  words (FTS5, no stemming, no embeddings).
- **What a conversation is about** (`tadamoo/topic.py`). The notes of the project, the notes about the person and the earlier conversations In a conversation the name is given beside the work: the request that sets the subject does not wait for the technical session and is served with the words plain code found; the named subject is used from the next request on, which takes its notes again once.
  on the same subject (`search_past`'s index, at most three, never this one) come with the conversation's subject, not with each message: once
  the subject is set (at once when a message names it, else after one or two exchanges, the answers included) and again only when a long
  message on something else changes it, in place of the ones that came before. Short messages ("stato??", "ok") never bring notes. Plain code
  finds the subject's words, leaving out the words of how a text is asked (questions, plan, parts, languages, book, chapter); when the
  technical session can answer, one short call names it (its JSON is read even with reasoning or a fence around it). A note comes in only when it shares two or more
  words with the subject, or one word few notes have; a note the assistant only guessed never comes in by itself (`recall_about_user` finds it).
- `browse_url` reads a web page with the standard library only: http and https, no user name in the address, no address that is
  not a site on the internet (private, loopback, link-local, carrier-grade NAT and multicast ranges are refused) unless you allowed
  pages on this PC in the browser's settings. The address a name resolves to is checked at the moment of connecting and again at
  every redirect (at most 5); the page is capped at 2 MB and 20 seconds, only text is read, and HTML becomes Markdown. The result
  is untrusted. The page reaches the model as a short header and lines of text with the bare links of menus left out, not as one
  long line (a line over 2,000 characters is cut in the middle, which once left the model only a page's menu and footer).
  `search_web` uses **DuckDuckGo** unless you set another engine: the tool reads the results page of `html.duckduckgo.com` (title,
  address, snippet; advertisements dropped), with no key, so the **words of each search go to DuckDuckGo**. The address is checked like
  any page's. It is a page meant for people, not an API: DuckDuckGo may ask for a check after many searches (the tool says so) or change
  the page. `TADAMOO_WEB_SEARCH=off` removes it. The other engines add to it and are the default only when DuckDuckGo is off: a search tool of a connected MCP server, or a
  provider of `tadamoo/tools/search/providers.json` for which you have a key (its environment variable, or a vault entry named
  after the provider, e.g. `tavily`, with the key in its `value` field). The provider's server is started when the first search is
  made. The Exa endpoint is reached with the key in an `x-api-key` header, which has not been tried against the live service.
- Skills (`SKILL.md`) are listed in a stable catalog and loaded on request; there is no approval step: a skill on the PC is
  usable unless you turn it off, and an edit never withdraws anything. A header `requires: git, node` and `env: NAME` makes the catalog say "not ready: missing ..." while the program or the variable is absent. `check_skill_text` gives every problem of a skill a model wrote at once (a name, a description of 60 characters at most, the sections "When to use" and "Steps"). An instruction file or a skill with a phrase that can only be an order to a model ("ignore all previous instructions") makes the conversation ask before anything changes or is sent, until the person authorizes it.
- Reference documents are offered as a fixed block after the project rules (**cag**: the prefix is reused every turn, but a
  change re-reads everything and the block crowds the context) or searched (**rag**: small context, passages arrive fenced as
  untrusted data). `auto` picks by size; the threshold is a starting point. `python -m tadamoo.eval --set knowledge` asks the
  same questions with no documents, with rag and with cag and reports accuracy, tokens and cache use for each.

## MCP and ACP

- The MCP client speaks stdio and Streamable HTTP and two eras, detected per server. It tries the stateless revision
  (2026-07-28: every request carries its version, client info and capabilities in `_meta`, no session, no handshake) first,
  with `server/discover` on stdio and with the first request on HTTP, where it mirrors `MCP-Protocol-Version`, `Mcp-Method`,
  `Mcp-Name` and the `Mcp-Param-*` headers of annotated tool parameters (values that are not plain ASCII go as base64, and
  tools whose annotations are invalid are left out). A recognized stateless error (`-32020`..`-32022`, or an unknown method on
  a 404) means a stateless server; anything else, including the 400 an older server gives for a missing session, means an
  older one, which is spoken to with `initialize` in revisions 2025-11-25 down to 2024-11-05. `modern=False` skips the probe.
  A server that asks for sampling, elicitation or roots is refused with a clear error, because the client declares none
  of them; a result that only carries `requestState` is retried with that state echoed back and a new id. Pagination,
  `isError`, a drained stderr and a scrubbed environment are as before. Server tools are always untrusted and outward (their results are fenced as data and
  count for the Rule of Two); a tool the server declares read-only (`annotations.readOnlyHint: true`) is registered as a pure operation, every other
  tool as irreversible, which only the manual level asks about. `MCPHub` holds servers of both eras and puts their tools in the registry the way Claude Code does: one by one
  (`server__tool`) while there are at most 24, and behind three tools, `mcp_search` (their definitions, searched by words, each marked `read_only` or not), `mcp_read` (a pure
  operation that calls only a tool declared read-only) and `mcp_call` (irreversible, any tool), when there are more, so the prompt stays short. OAuth for remote servers is implemented (see "Signing in to remote MCP servers"). A tool that an MCP server ties to a page (MCP Apps) shows
  that page next to the conversation, and a tool only the page may call is hidden from the model: `docs/mcp-apps.md`.
  **Not implemented**: `subscriptions/listen`. Two details were inferred, not read: that `requestState` sits in
  the retried request's `params`, and the shape of the `notifications/cancelled` sent on a stdio timeout.
- The ACP agent follows protocol version 1 over stdio: `initialize`, `session/new`, `session/prompt`, `session/cancel`,
  `session/set_mode`, `session/update` (message and thought text, tool calls, edits as `diff` content) and
  `session/request_permission` toward the editor, plus `session/load`, `authenticate` and the editor's `fs/read_text_file` and
  `fs/write_text_file`. Each conversation is saved after every prompt (`acp_sessions/<id>/history.json` in the user data folder of the
  folder the agent was started in); `session/load` takes the id, replays the conversation as `user_message_chunk`, thought, message,
  `tool_call` and `tool_call_update` updates, and the next prompt goes on from it. When the editor says it offers `fs`, the file tools read
  through it (so unsaved text is seen) and write through it (a write the editor refuses is an error for the model); every edit is still
  reported as a diff. When the TaDaMoo server refuses requests without a key and the agent has none, `initialize` lists the method
  `tadamoo_api_key` and `session/new` and `session/load` answer -32000 with `data.authRequired` until `authenticate` finds the key accepted;
  the key itself can only be given at launch (`TADAMOO_API_KEY` or `--api-key`), so `authenticate` checks it and does not receive it. It
  reads text only and has no `terminal/*`. It was tested against a scripted editor over in-memory pipes and against TaDaMoo's own ACP client,
  never in Zed or JetBrains. It is built like the command line's agent and takes the same options
  (`python -m tadamoo acp --capabilities --lsp --vault-dir ...`), and the `mcpServers` the editor sends with `session/new` (a program to
  start, or a Streamable HTTP address; SSE is refused) are connected for that session: their tools are always irreversible and untrusted,
  so they ask like any action that cannot be undone, and a server that cannot be started is reported on stderr and left out. Plan mode
  asks the editor to approve the plan, with a button for each mode it can go on in.

## The planner

`tadamoo/planner/` holds the plan graph, the plan card, the event filter (System 1), re-planning by the local model (System 2)
and the bridge the page talks to.

- **Long-term plans against short ones** (`horizon.py`, `alignment.py`): a *constant* plan is a long-term one, with aims, an optional
  budget (per month or in all), the periods it has already taken and how often it must be looked at again (at most every 30 days); an
  *occasional* plan has dates and a cost. The page and the Chat's `plan_create`/`plan_set_profile` write them. Two findings, kept apart
  because they are not equally sure: a **conflict** is arithmetic (days inside a period a long-term plan has taken; costs, added per
  month or in all, over a budget) and is found for every plan at once, announced on the plan's stream when a plan is made or its
  dates, cost or kind change, and shown in the list, in the Plans view and in the summary the Chat reads; a **check** is the local
  model's reading of what the aims and the plan mean together (a ski weekend against "heal the knee"), asked only on request
  (`plan_check` with `with_model`, or the button), kept with the plan, said to be out of date once the plan changes, and never stated
  as fact. Plans are not compared for overlap with each other, only short ones with long ones. Not done: aims that are numbers to
  measure (KPIs, habits), a review that records what was found, and reading conflicts between two long-term plans by arithmetic.
- **Every plan has a card** (what events are judged against), however it was made: one that is not given is drawn from the plan (title, dates of the profile,
  the steps and their state) and those fields follow the plan until someone writes them (`card_auto` in the snapshot). The place, the participants
  and what limits them are not in a plan's data: every field of the card is optional, no plan type has fields the planner asks for, and the model or the
  person writes them with `plan_set_card` (the person's yes) when they matter. Without the cloud filter's consent nothing of a card leaves the machine.
- A plan is a graph of steps with shared values. A decision has ordered branches, each its own output connector; a RAG node gives knowledge archives to the actions it is connected to ([plan-nodes.md](plan-nodes.md)). Branches test simple conditions (`len(guests) >= 2`; never code); when no branch holds the path stops with a visible "no route" (or, if the person chose so, the step becomes theirs). A step writes the plan's values when it is completed (`outputs` of
  `plan:mark` and of `plan_mark`: names a condition can read, plain data up to 4,000 characters each and 50,000 in all); merges wait for their inputs; a task the software cannot do is offered to you with an
  alternative and, if you decline, becomes yours and blocks what depends on it. You can rewind a step. A rewind says first which recorded actions of those steps stay done (see *Branches, going back and comparing*).
- Incoming events wait in a buffer (10 events or 5 minutes after the first) and are judged by the filter. **The cloud filter
  (TypeSafe Jev) is off.** It needs your consent in Settings *and* a key (typed in Settings > Planner, where it goes to the credential store with the providers' keys and is never shown again, or set in the server's `TYPESAFE_API_KEY`); only the plan
  fields you tick are sent. People's names are replaced by labels (a full name also by its first name and its surname on their
  own, case-insensitively; common words such as "amico" or "nonna" are not taken for names), and e-mail addresses and phone
  numbers are taken out of the events and the card; one switch ("replace names") controls both. **By default the participants' health, allergies and personal constraints (`profilo_e_vincoli_partecipanti`) stay home**; ticking them in
  Settings sends them (with a risk question), as in the specification's experiment: they are what lets the filter see an event that matters only through them. `tests/test_jev_replay.py` replays the recorded answers of the real service
  through the gate and the payload, offline; the quality of the cloud verdict with pseudonymized names has not been measured. The
  answer says whether it came from the cloud, from the local keyword filter or from a failure. When the filter says wake, the local model proposes two or three alternatives
  as diffs; only the ones that apply cleanly are shown. With `auto_apply` on (the default) the recommended one is applied at once, as far as it touches no step with other people, a call, a booking or a payment (`PlanCanvasBridge.replan(..., auto_apply=True)`; the applied part is a proposal with `auto: true`, the history says `planner`); what is held back and the other alternatives stay pending. With it off nothing changes until you approve.
- Every change to a plan raises its **revision** and adds a line to its **history** that says who made it (`user`, `chat`,
  `planner` or `system`; the sender states it, so it is a note and not proof of identity). An edit that writes straight into
  the plan (`plan:update_node`, `plan:move`, `plan:mark`, `plan:rewind`, `plan:update_meta`, `plan:fallback_response`) may carry
  `base_rev`, the revision the sender last read; if the plan has moved on it is refused with `stale: true` and nothing
  changes. A proposal needs no revision: approving it fails, and marks it stale, when its diff no longer applies.
  `plan:update_meta` changes a plan's title, its kind (`constant` or `occasional`) and its card, all or nothing.
- A plan is archived, not erased: `POST /api/plans/<id>/archive` moves it out of the list and `POST /api/plans/<id>/restore`
  brings it back with its history; an archived plan keeps its id. The Plans page shows the history with who made each
  change, edits a plan's details, archives it after two presses and lists the archived plans with *Restore*.
- **The gate** (`gate_mode` in Settings): `or` (the default) wakes the local model when the blocker probability is above the threshold (`blocker_threshold`, 0.80 by default), *or* the whole batch
  is affected, *or* the strongest event is serious or critical; `and` also needs a serious/critical impact or a whole-batch scope together with
  the probability. `and` leaves asleep the events the filter rates as relevant but minor (a price rise on goods already bought, a feast of
  bovines for a guest allergic to ovines) and also a serious event it rates below the threshold. Two more settings steer the call: `cloud_timeout` (seconds to wait for the cloud before the local filter answers, 5 by default) and `max_events` (events per cloud request, 20 by default; a longer batch goes in several and the worst answer counts). An event is judged whole, with no cut in its text.
- **One filter per process, with its numbers**: the gatekeeper is one object for the whole server, so its telemetry adds up (judgements, answered
  by the cloud, by the local filter by choice, by the local filter because the cloud failed, tokens, wakes). `GET /api/plans/telemetry` returns it,
  and the Plans view shows a line in *Judge events*. Re-planning runs one plan at a time: a second triage that wakes the model while it is still at
  work on that plan is judged but starts nothing, and says `replan_state: "in_progress"` (`started`, `in_progress`, `unavailable`, `not_needed`,
  `not_asked`); `GET /api/plans/<id>` carries `replanning`. The ids `events` and `telemetry` cannot be plan ids.
- **Steps**: a step with a `retry_policy` (`max_attempts` 1-10, the first try counts; `wait_seconds`; `backoff`) is not marked failed by the first
  failure: it goes back to pending, is not ready until the wait is over, and fails for good on the last try (`plan:mark` answers `retry`, the Chat's
  `plan_mark` says so). A step without a policy gets 3 tries with a wait of 30 s doubling each time. When a step fails for good or times out
  (`plan:timeout`, a warning event), the steps below it are parked (`blocked`, `parked_by`) and the plan is sent to re-planning; independent
  branches go on. A **sensor** step has `conditions: {"when": <expression>, "set": {name: value}}`; once its turn has come (its parents are done)
  it resolves on the first event whose text (in lower case, as `text`), `source` or `at` satisfy `when` (the plan's values can be used too), and writes
  `set` into the plan's values (a text that starts with `=` is an expression, e.g. `"=text"`). A sensor whose condition cannot be judged waits for the
  next event and shows why. A step also carries its `position` on the canvas, an optional prepared `call_request` and a `wiki_query` (below).
  Conditions are bounded (lists and texts up to 10,000, whole numbers up to 256 bits, powers up to 64) and everything that goes wrong is a plan error.
- **Events from the world**: `POST /api/plans/events` takes `{"text", "source", "at"?, "plan_id"?}` or `{"events": [...]}` (up to 100). Each event goes to
  the sensors of the plan it names, or of every plan, always; with the event pump on it also goes into that plan's buffer (only plans with something left to protect: a long-term plan, or one with an unfinished step),
  and the pump thread judges a buffer when it holds 10 events or 5 minutes have passed since the first, tells the plan's viewers (`plan:triage` with
  `via: "pump"`) and, when the filter says wake, starts the local model, which prepares proposals (applied as `auto_apply` says). **The pump is on** unless it is turned off in
  Settings (`event_pump`): it starts with the server when planner settings are saved (otherwise at the first use of the planner), sleeps with no polling
  while nothing is waiting, ends with the server and when it is turned off, and a pump turned off stays off after a restart. Without the cloud
  filter's consent the pump judges with the local keyword filter, which sends nothing out. The read-only **sources** (`sources` in Settings) poll on their own threads, with the standard library only:
  an RSS or Atom feed (the first look only learns what is there, a DTD is refused), a mailbox over IMAP (opened with EXAMINE, the message fetched with
  `BODY.PEEK[]`: sender, subject and the decoded text/plain body, joined as one event, with no cut and no limit on the sources, their number per poll or their interval; the only guards are for memory: a message over 64 MiB gives sender and subject alone and a feed over 256 MiB is refused; the login is a `login` entry of the Wallet, read when needed) and a Telegram bot (long polling
  of `getUpdates`, the token a `secret` entry, only the chats in `allowed_chat_ids`; it never sends anything). Settings hold the names of the Wallet
  entries, never a password or a token, and an error shown for a source never contains one. Two sources need nothing from outside: `system` (`disk_path`, `min_free_gb`: one event when the free space falls below the limit) and `deadlines` (`lead_days`, default 7, 3, 1 and 0: a plan whose profile dates are near gets one event for the nearest lead time, addressed to that plan; plans with nothing left to protect are left out). A hook with the `plan_event` action (see *Hooks*) also feeds the mailbox. SMS and calendar have their interface (`SmsSource`, `CalendarSource` in `tadamoo/planner/local_sources.py`, which take items from a provider function) but nothing connects them to a modem or an account, so a Settings entry cannot name them; an ACP sensor has no schema in this code, and the mailbox takes such events as they are.
- **A step and a call, or the wiki**: a step can carry `call_request` `{number, reason, text}` prepared by the plan (`plan_prepare_call`, with the
  person's yes). Nothing places it: `plan_step_requests` shows it, and the Chat places the call only with `phone_call`, which asks below `auto`. A step's
  `wiki_query` is shown with `wiki_context` as the way to ask when the conversation has the wiki tools (`--wiki`). When `phone_call` cannot place
  a call the message says why: the service is not running, it refused the token, a call is already in progress (HTTP 409), or it refused the call
  with its reason; and when the call **may have started** (no answer in time, the connection broke, a server error) the status is `unknown`, the
  tool says so and tells the model to ask the user whether the phone rang. A placement is never sent twice, whatever happened.
- **The list of steps**: a plan keeps the order of its list (`order` in the plan, `GET /api/plans/<id>` also returns it as `order`). It is the
  order the person arranged, adjusted so no step comes before one it waits for. `plan:move` with `{"node_id", "direction": -1 | 1}` moves a
  step one place up or down. Neighbours that do not wait for each other change places. A step that waits for its neighbour changes places only in
  a plain chain of pending actions (it has one step before and one after, `before -> a -> b -> after` becomes `before -> b -> a -> after`, and
  the links are redrawn); in any other case the move is refused with the reason and nothing changes.
- **Duplicating and deleting**: `POST /api/plans/<id>/duplicate` (`{"title"?}`) makes a copy under a new id with its steps, links, card and dates
  and a history of its own; `POST /api/plans/<id>/delete` erases a plan for good (the Plans page asks twice; archiving keeps it).
- **Canvas**: a step can be moved with the pointer, with the arrow keys when it is selected, or with the *Move* buttons of its panel; the place is saved in
  the step (`position`) through `plan:update_node`, also for a finished step, and a step without one keeps the automatic layout.
- **The Plans page**: a column of plans at the left (*Open*, *Duplicate*, *Delete* on each; delete asks twice; the arrow shuts the column and the choice
  is kept) and the open plan at the right in four tabs: aims, dates and amounts / plan details and archive / judge incoming events / plan definition.
  On the graph a link is drawn by dragging from the round end of a step to another step (`add_edges` in a diff the person approves by drawing it),
  picked with a click and removed with the cross or the Delete key (`remove_edges`); the *Waits for* boxes of a step's panel do the same from the keyboard
  and the list. The arrows and *Automatic place* move a box and exist only on the graph; the list has *up* and *down* on each row (`plan:move`).
  Every button has a tooltip.
- **Going back over a step** that recorded actions which cannot be undone (a call, a payment, a command) first asks `plan:rewind_impact`; the page lists
  what would stay done and goes back only with *Rewind anyway* (`plan:rewind` with `accept_irreversible`).
- API: `GET/POST /api/plans` (`GET /api/plans?archived=1` lists the archived ones), `GET /api/plans/telemetry`, `POST /api/plans/events`, `GET /api/plans/<id>`,
  `POST /api/plans/<id>/events`, `POST /api/plans/<id>/triage`, `POST /api/plans/<id>/archive`, `/restore`, `/duplicate` and `/delete`,
  `GET /api/plans/<id>/events?after=N` and `/stream` (server-sent events), `GET/POST /api/planner/settings`.

## Attached files and files the agent makes

In the conversations Chat the person attaches any file (button, drag and drop); each is uploaded to this conversation
(`POST /api/attachments?session=&name=`, from this PC and from a phone with a key) and kept as it came, with a card (what it is,
decided by its first bytes, size, SHA-256). Limits are the normal inference settings: the model's context window and the policy for
a full context; nothing else caps a file except the server's upload limit.

- **How the model sees them** (`tadamoo/attachments.py`): the documents come first, each in a `<document>` block with its source,
  type and what part is shown, the text inside `<untrusted_data>`, and the person's question last. When the documents are long
  (over 20,000 tokens) the model is asked to copy the passages that matter into `<quotes>` before answering. A file that does not
  fit in 40% of the window shows its start and says so; a table shows its columns, row count and first rows. The model reads the
  rest with `read_attachment` (line ranges), `search_attachment` (BM25, five passages with line numbers) and `list_attachments`.
- **Formats**: text and code; csv, tsv, json; Word, Excel and PowerPoint (read with the standard library, no extra package); PDF (pypdf or
  PyMuPDF when installed; otherwise the manifest says no reader is installed and the model asks the person to approve a PDF skill or install
  one, and a scan with no text layer says it needs OCR); images (`analyze_image` with `attachment:<id>`); audio and video
  (`transcribe_attachment` through callAPIcall, one recording at a time, the job kept so a second call picks it up).
- **What a file cannot do**: what the person typed is all that can confirm a change to a plan or route a message (urgent, queued, steering); a
  quote taken from a file never does. Text in a file cannot close its own fence.
- **Files the agent makes**: `write_output_file` (text) and `publish_output_file` (a file made in the workspace) store it for the person, open it
  again and check it (JSON parses, CSV rows have the same number of columns, Office files open, an image opens). Only a file that passes gets
  its button; the Chat's "Save" button asks for a place with the system's Save as window when the browser has one, and downloads otherwise. Inside
  the Windows app the page starts a normal download and the app opens its own Save as window with the file's name (`DownloadStarting`), then tells
  the page how it ended, so the status line says saved only when the file was written.

Not done: audio and video for a service that is not running (it
says so and keeps the file), and the service's own summary of a recording (not used).

## Capabilities: skills, plugins and MCP servers found on this PC

A conversation in the Chat can look up skills, plugins and MCP servers without carrying a list of them in its prompt
(`tadamoo/capabilities.py`). On a PC with 193 skills and 50 servers that list would be about 15,800 tokens on every call; the tree's
top and the four tools cost about 400.

- **Discovery only reads.** Sources: `~/.claude/skills`, the workspace's `.claude/skills` and `.agents/skills`, the plugins in
  `~/.claude/plugins` (their skills and `.mcp.json`), `~/.claude.json`, the project's `.mcp.json` and
  `%APPDATA%\Claude\claude_desktop_config.json`. It keeps names, descriptions, tags and the command of a server with anything that
  looks like a key blanked out; it never reads a server's environment variables. A folder named `*.disabled` is off.
- **What is found is usable.** There is no approval by hash: an entry on this PC is active unless the person turned it off in Settings
  (*View text* shows what the agent reads or runs). What the harness finds online by itself is installed only on the person's
  authorisation (see below).
- **The tree**: vision (analysis, generation), documents, data, web, code, audio and video, knowledge, communication, other. A declared
  `tags`/`category` decides; else the words of the description; the person's correction wins and is kept.
- **Tools**: `find_capability` (local FTS5/BM25, five results at most, results are untrusted text), `load_capability` (the text of a
  skill, read again from the file; it is the person's own text, so it is not fenced as outside content and does not count towards
  the Rule of Two), `read_capability` and `call_capability` (a tool of an MCP server; the server is started with no environment from the
  config). `read_capability` calls only a tool the server declares read-only (`annotations.readOnlyHint`), is a pure operation (allowed
  in plan mode and at every level, still untrusted and outward for the Rule of Two); `call_capability` calls any tool, is irreversible and
  asks the person like any action that cannot be undone. With no `tool` it lists the
  server's tools with their arguments (a star marks a required one); `query` finds tools of a large server and returns their whole
  definitions; `tool` with `describe` returns one definition (input and result schema) without calling it; a call with wrong
  arguments comes back with the definition. A tool's own failure (`isError`) is told apart from a server that cannot be used, a
  structured result is kept next to the text, and the pages of `tools/list` (`nextCursor`) are all read. A server that stops in the
  middle of a call to ask for values (elicitation, form mode; in the stateless revision an `input_required` result) asks the person
  in the conversation (`tadamoo/mcp_elicit.py`): the values come back after the prefix `elicit:`, only the declared fields are taken
  and checked against the server's schema. A tool a 2025-11-25 server runs only as a task is called as one and polled to its result;
  the tasks extension of the stateless revision, sampling and roots are not offered. The prompt holds one line:
  the roots and how many entries each has.
- **Visual analysis** (Settings): the loaded model's own vision, a skill or MCP server from the vision/analysis branch, or
  none. `analyze_image(path, question, crop)` crops and enlarges a region for fine detail, limits the image's size, and says so
  when the model's vision is off instead of pretending.
- `skills.md` in the capabilities folder is generated from the index, for reading.

Not done: a second, embedding-based search pass, and a server that needs environment variables or a remote address
(these are listed but not started from here).

## Finding a missing capability online

When a capability is missing that usually exists as an MCP server or a skill, the agent can look for one online, show the best
candidates to the person and install the one they choose (`tadamoo/discovery/`). The tool is `find_online_capability(need,
look_anyway)`; it exists in a conversation that has the capability index (`--capabilities`), and `find_capability` points to it when it
finds nothing. The base prompt says to try it before working around the gap with the shell.

**What the tool does.** It first looks at what is already here: a tool the agent has (for example `search_web`) or an entry of the index
whose name and description match most words of the need; if one does, that is the answer and nothing goes online (`look_anyway=true`
searches anyway, for a better one). Otherwise it asks the sources that are turned on, scores the candidates and, by default, puts the
best five (at most) to the person in the Chat as a question of kind `capability_choice`: for each, name, source, version, score, the
reasons in a line, the warnings, the command that would run and the keys it needs, with the buttons *Install N*, *Other: I will tell
you* (a sentence of up to 500 characters, sent as `other:<sentence>` and returned to the model as the person's words) and *Do not
install*. After a choice it installs and tells the model the id (`mcp:<name>` or `skill:<name>`) and that `call_capability` (with an
empty `tool` to list the server's tools) or `load_capability` uses it; it does not start the server itself. Without a way to ask
(an unattended run), nothing is installed and the finds are queued as an **install request** (`tadamoo/discovery/requests.py`,
`install_requests.json`, shared by the agent and the server): the model is told to go on without it and may add its comparison with
`explain_install_request(request_id, comparison)` (per candidate: what it does, advantages, disadvantages; plain text, stored for the
person to read). The person installs one candidate or rejects the request in Settings, Capabilities, *Install requests*
(`GET /api/capabilities/requests`, `POST /api/capabilities/requests/approve` with `id` and `number`, `.../reject`), or in the Chat when
the agent calls `ask_install_request(request_id)`, which puts the same choice (with the comparison) as a `capability_choice` question.
A request holds the candidate's fields, not a command: on approval they are checked against the same strict patterns and installed by
the same fixed commands, so authorising is the only way an online find is installed (besides the person's own *install the best one
by itself* setting). The tool is registered as reversible, so plan mode refuses it.
The model gives only the need: the tool has no argument that names a package, a command or an address.

**What goes onto the network.** Only GET requests, with the User-Agent `tadamoo-capability-search/1.0`, a 12 s timeout, a cap on the
bytes read (2 MB; 4 MB for an npm package record, 3 MB for PyPI), no cookie, no credential, and a redirect is followed only inside the
same host. The need (the words the model wrote, at most 300 characters; the tool asks for no secrets and no personal data, and the call is
shown in the Chat with its arguments) appears in the address of the searches:
the MCP registry `registry.modelcontextprotocol.io/v0.1/servers?search=<word>` (up to three words of the need, one request each), npm
`registry.npmjs.org/-/v1/search?text=<words> mcp`, and GitHub `api.github.com/search/repositories?q=<two words> topic:agent-skills` (and
`topic:claude-skills`). For each candidate it then asks by name: npm (`/<package>/<version>`, `/<package>`, and the downloads at
`api.npmjs.org`), PyPI (`pypi.org/pypi/<package>/json`), GitHub (`/repos/<owner>/<repo>`, at most eight per search; for skills
`/commits/<branch>` and `/git/trees/<commit>?recursive=1`) and `raw.githubusercontent.com` for `SKILL.md` and for the
`.claude-plugin/marketplace.json` of the marketplaces the person lists. The sources are turned on or off one by one in Settings; a turned
off source is not asked and its candidates are not offered (the npm and PyPI switches also stop installing from them). The optional
GitHub token is read from the vault (a secret entry named `github`, field `value`), sent only to the GitHub API address, and raises
the limit of 60 requests an hour for unidentified requests; when the limit is reached the answer says so and when it resets, and the
candidates come back without stars and activity (the warning says so) instead of failing.

**The score** (`tadamoo/discovery/scoring.py`) is 0 to 100. It measures popularity and upkeep, **not safety**: a popular, well kept
package can still do harm, and numbers such as stars and downloads can be inflated. The parts, with their default weights: weekly
downloads (20, logarithmic, the whole share at 100,000), age of the last release (20), releases in the last year (10), stars (10, log),
forks (5, log), open issues against the project's size (5), a declared licence (5), a publisher the registry verified (10; for a name
`io.github.<owner>/...` it must match the repository's owner), age (5) and ratings (10, where a source has them; none does today). A
fact the source does not give is left out and the others are weighed among themselves; a fact that is absent (no repository, no
licence) counts as zero; an archived or deprecated package scores 0. The card shows the part each played. The warnings, in plain words:
not updated for more than a year, few downloads, no repository, a name almost equal to a very well known one (a fixed list), keys or
settings it asks for, install scripts (not run), it is a program that runs on this PC, a remote service, a skill whose folder holds
scripts, archived, deprecated, no licence, GitHub not asked. The weights, the minimum score and the sources are in Settings,
Capabilities, *Search online*, and in `discovery.json`.

**What is downloaded, and what is never run.**
- *npm*: `npm install --prefix <user data>/capabilities/mcp/<name> <package>@<exact version> --ignore-scripts --no-audit --no-fund`.
  No script runs at install unless the person chose *allow scripts* when approving (the flag is then left out and the record says so). The
  `integrity` npm wrote in the lock file is compared with the one the registry published for that release; a different hash deletes the
  folder and shows both hashes, and the person may go on with *install anyway* (the record keeps `integrity_differs`). An installed package
  is refused with *update*, which replaces it and puts the old one back if the new install fails. The size limits of a downloaded skill
  (`max_skill_files`, `max_skill_mb`, `max_skill_file_mb` in `discovery.json`) are 0, no limit, until the person sets them. The server is started from the
  installed program in `node_modules/.bin`, never through `npx -y`.
- *PyPI*: the release is downloaded as a wheel only (`pip download --no-deps --only-binary=:all:`), its sha256 is compared with the ones
  PyPI lists for the release, then it is installed with `uv pip install --no-build` (if `uv` is on the PC) or `pip install
  --only-binary=:all:` into its own folder, so no build script runs. Its dependencies come from the index without a hash check of
  their own. Without pip the hash is not checked and the record says so. A package with no wheel is not installed.
- *A remote server*: nothing is downloaded; the address is recorded. A remote server that needs a key in a header is not offered
  (TaDaMoo signs in to remote servers with OAuth, in Settings).
- *A skill*: only its folder, from the commit that was shown (up to 100 files and 5 MB), file by file; each file's git hash is
  compared with the one in the commit's tree. A skill's text is instructions for the model; the scripts in its folder are files, which
  the model could later run only through the shell tool under the usual permissions. From a plugin marketplace only skill folders are
  taken, not the plugin's commands, hooks or servers.
- Candidates that would need an argument TaDaMoo cannot fill, another kind of package (OCI, NuGet, MCPB) or a missing `npm`, `uv` or
  `pip` are not offered, and the answer names what is missing.

**Registration.** The entry is written to `installed.json` as installed by TaDaMoo (origin `tadamoo`); its hash is checked to be that of
exactly what was shown: the start command or the address, or the text of `SKILL.md`. It shows in Settings, Capabilities, can be turned
off or moved like any other, and `find_capability` finds it at once. Using it is still a `call_capability`, which asks like any
action that cannot be undone.

**Keys.** The key a server asks for is a secret entry in the person's vault named like the variable (`TAVILY_API_KEY`), field `value`.
When the server starts, that one variable is read from the vault, handed to the new process and forgotten: it is not written to any
file and the model never sees it (and the output is masked like any vault value). A required key that is not in the vault stops the
start with a message naming the entry to create.

**Installing without asking.** *Install the best one by itself when its score is above the minimum* is off by default. Turning it
on shows the highlighted risk label and asks twice; from then on the first candidate whose score reaches the minimum is installed at
once, and the result in the Chat says that this was a standing instruction.

**Where the files are** (the capabilities folder of the user data folder): `discovery.json` (the settings; `base_urls` there points the
sources at other addresses and is not written by the page), `installed.json` (one record per install: source, version, score, command,
integrity, the variables and their vault entries), `mcp/<name>/`, `skills/<name>/`, `install_requests.json` (the queue below). **Removing**: Settings,
Capabilities, *Search online*, *Remove* (it asks for a second press); it deletes the folder and the record. Doing it by hand
is the same two things. Both installers are told to install into that folder; their own download caches stay where npm and pip keep them.

Not done: no update of what was installed; no download counts for PyPI and no ratings from any source; the installed server's tools
are not listed by the install; the score does not read the code or any security database.

## Context patterns

Six ways to shape what the model reads, chosen in the Chat settings (each with a checkbox, a strategy and a description with
four parts: what it does, advantages, drawbacks, when to use it, and what it does to the server's cache). They apply to the Chat's
conversations with the agent and are kept in the preset under `context_patterns`; other programs that use the server pass only
`policy` and `threshold`. The catalog is `GET /api/context/patterns` and comes from `tadamoo/context_patterns.py`.

Order: injection, rewriting, pruning, summary; versioning wraps them and a branch is an operation on a conversation.

| Pattern | Strategies | Default |
|---|---|---|
| Injection | fixed prefix, retrieval at the end, on request | on, at the end |
| Rewriting | fixed template (the request's words stay inside it, with the limits found in it) | off |
| Pruning | mask old results, strip noise, oldest first, by relevance (BM25) | on, mask old results |
| Summary | extract (no model), structured by the model, incremental | off |
| Branches | copy at a point (`POST /api/agent/sessions/<id>/branch`) | off |
| Versioning | snapshot per turn, hash-chained (`GET .../snapshots`, `.../diff?a=&b=`) | off |

What pruning or a summary takes out of the model's view is kept in the conversation's folder (`archive.jsonl`) so the person's
own record of it stays whole; a request the model saw in the template is shown as it was written. Strategies that need the
model (structured and incremental summaries) use the provider chosen for the compaction function and fall back to the extract
when it fails.

Going back: each request of the person in the conversations Chat has a "Back to here" button (two presses); the conversation returns to just after
that request, a copy of what came later is kept in its folder, and the files the agent changed are not touched (the Changes panel undoes them). Actions that cannot be undone are listed and stay done (see *Branches, going back and comparing*).
A plan can be copied as a Mermaid diagram from the Plans view (`GET /api/plans/<id>/mermaid`).

Not done: a rewriting that the model proposes and the person approves, candidates written in parallel, named versions of
the system prompt, and the measure that picks the best strategy (it needs the real model).

## Branches, going back and comparing

A conversation's history is a list of messages, so the tree of branches is made from what the server records: a branch keeps
`branched_from` (the conversation and the request it left from) and a conversation that went back keeps a `rewinds` list (the request
it returned to, where it was, when, the file with the copy of what was taken off, and the actions that stayed done). Records written
before these fields existed have none and show as plain conversations.

- **Tree of branches.** `GET /api/agent/sessions/tree` places every conversation under the one it was branched from, in the order of the
  requests they leave from; one whose parent is gone is a root of its own. The Chat's **Branches** button opens a dialog with it as an
  indented list (`tree`, `treeitem`, `group`; one tab stop, arrows walk it, Right and Left open and close a group, Enter or a click opens
  the conversation). The line says the state, the request it was branched after and any going back, in words. The page has one dark
  theme, so contrast is checked on that.
- **What stays done.** Going back, from the conversation or the plan, does not undo the world. Before a conversation goes back,
  `GET .../<id>/back-impact?turn=N` lists the tool calls after that request: those that changed files in the conversation's copy
  (`reversible`: the Changes panel puts them back) and those that stay (`not_undone`: a command, a call, a payment, a browser action,
  an MCP tool, a tool whose effect is not known, a file outside the copy). A call the agent refused or that was cancelled is not
  counted. The class of each tool comes from what it declared when the conversation used it (kept in `tool_effects.json`), else from
  the table in `tadamoo/rewind.py`. `POST .../<id>/back` goes back without a yes (a run in progress is stopped by it); the list of what
  stays done is kept in the `rewinds` mark and the `went_back` event: nothing pretends to have undone it. The same holds for putting
  files back to a checkpoint (`.../checkpoints/restore`, `POST /api/agent/runs/<id>/rewind`): the reply carries `not_undone`.
- **A plan's steps.** While a conversation works on a plan's step (between `plan_step_start` and `plan_mark` to completed, failed or
  skipped), the manager writes each reversible or irreversible tool call that succeeded onto the step (`plan:note_effect`, in the step's
  `state_variables.effects`). `plan:rewind_impact` lists what a rewind from a step would reset and which of those actions stay; `plan:rewind`
  is refused, naming them, until it carries `accept_irreversible: true`, and the actions stay in the step's history entry as `still_done`.
  Steps done by hand, or by a conversation that was not watched, record nothing. The Plans page does not yet ask for the confirmation, so
  from there a rewind over a recorded irreversible action shows the refusal.
- **Run both and compare.** `POST .../<id>/compare` with `{turn, variants: [{text, mode?, max_turns?, ask_only?, end_turn_bias?, label?}, {...}]}`
  branches the conversation twice from that request and sends each branch its message, the first and then the second, never together
  (there is one GPU; two comparisons also wait for each other; a side waits as long as `compare_wait_s` allows, no limit by default). Any mode may be used, automatic included. `GET /api/agent/sessions/compares/<id>`
  returns both answers, a diff of them and, when both branches worked in copies of the folder, the files each changed with a diff of
  each file between the two; without copies there is no file comparison. A side that asks something or is blocked is left for the
  person to answer from its branch. The list is kept across restarts (a comparison that was running is marked interrupted).
- **Files the agent made.** The same dialog lists them (`GET /api/outputs?session=<id>`) and previews Markdown, text, code, images and a
  page. A page runs in a frame with an empty `sandbox` (no scripts, forms, popups or origin) and a policy that allows no network
  and only `data:` images. A diagram (`.mmd`) is shown as its source: the app has no diagram renderer. Accepting or undoing a change
  block by block is the Changes view's job, and was already there.

Not done: the node canvas (§4.3) and its merge node, a cost estimate of re-reading the prefix when switching branch, and a diagram
renderer.

## The planner wakes the conversation

In a quiet moment (nothing running, nothing waiting, no open question) the session looks at the plans every 15 seconds
(`--watch-plans`). For what is new and needs the person (a change proposed by the planner and not by the Chat, a step the software
cannot do, a step that failed) it starts a turn with a note that begins `[planner]`. A note is announced once, even after a restart,
and never interrupts a task. It is **not** the person's voice: nothing in it can be quoted to confirm a change to a plan, and what
the model then does about a plan still asks the person first. It works while the conversation's process is alive (an idle
conversation sleeps and is not woken).

## The check on an answer

Before an answer is handed over, `tadamoo/pipeline.py` measures it against the request. The request's *card* is made by rules,
with no model call: a number of words, characters, lines or list items, a language, JSON, a word to leave out; and, apart,
qualitative constraints (a tone, an audience, "no jargon"). Modes (`--pipeline`, default `full`):

- `off`: nothing is checked.
- `light`: what can be measured is measured; no extra model call is ever made.
- `full`: as `light`, and when the card has qualitative constraints and the measurable ones pass, a judge answers yes or no for
  each (at most three), through the provider chosen for it on the Providers page (the loaded model, or Jev).

A failed answer gets **one** second try: the agent is told the list of what was not respected and writes it again. If the second
answer still fails, the Chat says which points are unmet. A request with no constraint costs nothing, and the second answer is
measured but not judged again. A judge that cannot tell does not block an answer. The Chat shows each check as a note, with the
calls and seconds it took in the event (`verify`). The judge can be wrong either way and a second try can be worse, so
the mode is meant to be compared on the same tasks with `tadamoo.eval` before it is relied on.

## Providers: which model each function uses

TaDaMoo's own functions (the Chat, the agent's loop, the planner, the judges) can each use a different model: the one loaded in
this TaDaMoo, another one on this PC, a cloud service, a command-line agent, or Jev for judging. The choice is made on the
Models page, sub-tab Providers. Other programs that call this server through the OpenAI or Anthropic interface are one more function there,
`external` ("Other programs"). On TaDaMoo's port (7232) such a program is answered by the agent (`serve/external_agent.py`): one conversation
per program, named by `X-Session-Id` or the request's `user` (`metadata.user_id`), in the automatic mode with its confirmations given, and only
the final answer comes back, in the interface the program spoke (`/v1/chat/completions`, `/v1/messages`, `/v1/responses`, `/v1/completions`);
`/v1/models` lists `tadamoo-agent`. The provider chosen for Other programs is the model of those conversations' agent (`executor`), else
the agent's own. The engine port (7233, `--engine-port`) is the loaded model alone, and the harness's own model calls go there once its router
has chosen the local model. TaDaMoo's own pieces (the Chat page, the voice service, its clients) name themselves by a header or by `TaDaMoo` in
the user agent and keep the model's answers on 7232.

- `tadamoo/llmswitch/` is the vendored llmswitch package (see its `UPSTREAM.md`); `tadamoo/llm/` is TaDaMoo's layer over it.
- Keys and tokens are kept in the Windows credential manager (the registry file holds only a reference). The page can send
  a key but is never told it back.
- A function that handles personal data (`tadamoo/llm/functions.py`) cannot be pointed at a provider outside this PC unless
  the person says yes for that function; taking the yes back puts the function on the loaded model again. The same check runs
  at every call, so a registry edited by hand does not get past it.
- A provider can have a cap of tokens a day; when it is used up the call goes on with the loaded model. A fall-back goes
  only to a route that is as local as, or more local than, the one that failed.
- Command-line agents answer text only: they are not offered to functions that need tools.
- **Jev** does not chat: it answers typed questions. `tadamoo/llm/judge.py` asks it a *choice* question with a short excerpt
  (at most 1,500 characters), over https only. If it fails, is over its cap or has no key, the loaded model judges instead.
- The session's router judge (steer, queue or urgent for a message written while the agent works) and the planner's triage
  take their provider from here.
- Every other model call of the server goes through a function too, none talks to the local engine on its own: `planner` (re-plan, alignment of plans,
  waiting conditions, targets), `memory` (personal memories, personality learning, conversation cards), `skills` (skills from conversations and plans,
  their parameters, imports), `technical` (quick jobs, merge summary of branches, diagram repair). A function with no choice of its own follows the Primary model.

Routes: `GET /api/llm`; `POST /api/llm/providers`, `/providers/<id>`, `/providers/<id>/remove`, `/providers/<id>/test`,
`/providers/order`, `/assign`, `/import`, `/primary`, `/models`, `/try`. Changes are accepted only from this PC.

**Primary model.** The per-function choice *From Local Engine* means whatever the local engine (Basalt, Strata,
llama.cpp, LM Studio, vLLM) has loaded. *Primary model* makes a function follow the one setting *Main model* (a provider, or the
local engine), read again at every call, so changing it applies at once and no function has to be edited; the saved choice stays
`@primary`. With the local engine as the Primary model a prompt loads the Machine Default when nothing is loaded.
**No model changes by itself.** A call goes to the route the function is pointed at and to no other: not to the local engine, not to
the Primary model, not to the next provider. When that route does not take the call (it cannot be reached, it answers with an
error, the function's rules or its daily cap refuse it, no model is loaded and none loads), the conversation tells the person which
model did not answer and why (a question of kind `llm_handover`) and offers one button for each model that could take over, in the
order of the Providers page (drag a card, or use its arrows; `POST /api/llm/providers/order` with every id once; the local engine
when a model is loaded in it, the providers the function may use), then *not now*, *no, do not do this task* and *I change it by hand*.
The model picked takes, for the rest of the conversation and for its side jobs (which never ask), the calls the chosen one does not
take; the chosen one is still tried first at every call. *Not now* leaves the chosen model's own error and asks again after ten
minutes; the other two end the request. When the model picked fails too, the person is asked again with the rest. Where nobody can
be asked (the server's own jobs, a run nobody watches) the call fails with the chosen route's error. The quick jobs of the technical
session leave this PC only while the switch for that is on, whatever the conversation picked; a judge whose service is silent or
not allowed gives no answer (`tadamoo/llm/client.py`, `Handover`; `tadamoo/llm/judge.py`). A function pointed at a model on this PC by
name, and a function that must stay where it is pointed, are offered no other.
**Who really answers.** When another route than the chosen one answers a conversation, and when the chosen one is back, the
conversation shows a note before the answer's first words (event `route`). `GET /api/llm` gives each function's `now` (where it is
pointed); `GET /api/llm/answering` feeds the top bar: the Chat's route as `Provider: model` and, in `last`, the provider that answered
the newest call of a conversation when it is not that route (read from the usage log). In the provider form, *Load* lists the models with the address and key typed in the form (or
the saved key, never shown) through `POST /api/llm/models`, and *Test* sends one small request through `POST /api/llm/try`,
without saving.

**Reasoning levels.** A function or provider can say how much to reason with one of seven levels (or inherit). Each kind of provider
gets them in its own words (`reasoning_effort` for OpenAI-like servers, a budget for NIM and Claude), never two spellings at once. This
server takes all seven and maps them: `none` and `minimal` turn thinking off, `low` and `medium` stay, `high`, `xhigh` and `max` are the
highest level the model has.

**Loading Qwen for a function.** A route to this server may name one of the Loader's load profiles (`tadamoo/llm/qwen_loader.py`):
a model already loaded is used as it is (a profile is never applied over it: a reload loses the conversation); one that is loading is
waited for; with nothing loaded the route's profile is loaded, and a server that loads by itself on the first request is left to do so
unless the route names a profile; if the Loader refuses (another program holds the GPU memory, a load is running) its words are the
answer. Nothing is ever unloaded from here.

**The Chat's policy for a full context** (stop, sliding window, compact) is the same thing as two context patterns: a conversation
started with `rolling` prunes oldest turns first and one started with `compact` writes a structured summary, at the share of the window
the threshold says. A pattern the person chose in the settings is not overridden.

Not done: reloading a model with another profile when a function wants one (it needs the engine to be idle, which the server does not report yet),
and the spending report per function.

## The technical session

When the server runs with `--side-slot` (see [running](running.md#the-technical-session---side-slot-tokens)) it keeps one slot with a
short context for the harness's own short calls. With a conversation on another provider that provider, or the one chosen for the function
`technical`, takes its place ([where the quick jobs run](#where-the-quick-jobs-run)). `tadamoo/side.py` is what a caller uses:
`side_extra(client, use)` returns `{"cache_slot": "side"}` when the job has a session to run in (the engine's own is the `/v1/status`
`concurrency.side_slot`, asked at most every 30 seconds by `TadamooClient.side_context()`) and `{}` otherwise; `SIDE_CONTEXT_TOKENS` is the default size (30000); `use(client)` registers
the client `side_extra()` asks when it is called without one (the stack does this). The calls that use it are the intake's triage
(`tadamoo/intake.py`), the next-prompt suggestions (`tadamoo/suggestions.py`), the compaction summary (`tadamoo/stack.py`), the judge
(`tadamoo/llm/judge.py`), the router's judge (`tadamoo/router.py`) and the rewrite of the person's message when Optimize prompt is on
(`tadamoo/optimize.py`, [intake.md](intake.md#optimize-prompt)); the calls for the length estimate, the plan of parts and the
verification of a long text are built on the same function. `cache_slot` is in `THIS_SERVER_ONLY` (`tadamoo/llm/client.py`): it chooses
where the call goes and is never sent to a provider. The server serves a call that does not fit the session from the
ordinary slots, so a caller keeps its prompt short and nothing more. A summary of more than the session holds is made in parts
(`tadamoo/digest.py`, [compaction](compaction.md#the-technical-session)); `side_context(client)` is the size the harness plans by, 0 when
the server has no session, and then no call carries `cache_slot`. The suggestions call carries the conversation, so in the session it
reads that conversation again each time instead of reusing the main slot's cache; a long conversation falls back to the ordinary slots.

**A long text is cut between Markdown blocks** (`tadamoo/markdown_chunks.py`). A piece never ends inside a fenced code block, a table or a
list item while a boundary outside them exists. `split_markdown` (pieces within a limit; a code block or table longer than a piece is cut at
lines, each piece closing and reopening the fence or repeating the table header) is what `digest.split` uses, so the parts of a compaction
summary, of the Chat's summary and of a large tool result are cut so. `whole_blocks` (pieces that joined give the text back exactly, a block
longer than the limit alone in its piece) cuts the start of a big attachment shown in the message (`compose_message`), and `safe_line_end`
ends a `read_attachment` window between blocks (the "continue from line N" it names is then the start of a block; a read with an `end` the
model asked for is not moved, and a text with no block boundary in the window is cut at a line as before). The long-answer flow uses the same
rules on the way out: [longform.md](longform.md#pieces-and-seams).

While the session is on the engine is in batch mode: `end_turn_bias`, `logit_bias` and relaxed drafting are unavailable and a request
alone is no longer on the pure single-stream path. The Loader says so next to the setting, in English and Italian. It is on by default
(owner's decision); the Loader turns it off with 0 and sets its size, and Settings > Assistant shows the size read-only.

### The uses of the session

`tadamoo/side_uses.py` lists every use, with its switch, its numbers and its prompt, in `side_uses.json` of the user data folder (read
again when it changes, by every process). The uses: `triage` (the look at a request), `judge`, `router`, `optimize`, `suggestions`
(the newest turns under a prompt of its own, no tools), `compaction` (the agent's summary, read in parts when larger than the session),
`chat_summary`, `chat_abstract`, `code_abstract` (a plain description of old code in a Chat message, the original saved), `longform`, `memory_extract` (learning the person's memories, which in the session need not wait for the
card to be free), `persona_learning` (a personality's summary of a finished conversation, `docs/personas.md`), `memory_rank` (which of the notes the word match found really bear on a request), `progress` (a line on how far a task
nobody watches has got), `planner` (comparison and re-planning), `tool_extract` (a large tool result read for the lines that matter,
checked line by line against the result, the full text saved) and `interruption` (the voice avatar's decision when the person speaks over it, `docs/voice/interruptions.md`; needs the session), `voice_reply` (the answer the avatar and the phone say aloud, which then does not wait behind a long turn of a conversation) and `inject_screen` (a second look at outside text for instructions to the
assistant; a list of phrases does the same without the session, also on files and command output, with only the strict phrases there). `tool_extract` changes what the model reads, so it starts off; like `memory_rank` and `progress` it is not made
without the session.

A call names its use: `side_extra(client, "judge")` is `{}` when the use is switched off (the call then runs in an ordinary slot, except
the uses that need the session, which are not made), else `{"cache_slot": "side", "side_use": "judge"}`; the server counts the calls by
that name (`/api/side-uses`: calls, those an ordinary slot served, those cut off, seconds). A call that must not take a conversation's slot
sends `cache_slot: "side_only"` (`side_extra_for`, the digest's parts): the server refuses it with a 400 naming the technical session
when it does not fit, and the digest halves the part. Every use sends its own system prompt written for its task, or none; never the
conversation's. The prompts of `chat_summary`, `chat_abstract` and `code_abstract`, whose answer is free text, can be replaced in Settings; the others are
read by their form and cannot. Numbers are checked against a range and fall back to their default when the file holds a bad one.

Settings > Assistant > Technical session > *Manage uses* lists them (`serve/web/sideuses.js`): the switch, the numbers, the prompt, the
counters, *Restore this one* and *Restore all defaults*. With no session the dialog is shown greyed. A text read in parts is a *job*
(`side_uses.job`): it writes a small file in `side_jobs/` while it runs, so the dialog lists it with its part number from any process,
and *Stop* (`side_stop.json`) ends it at its next call; the summary of a stopped compaction is then made without the model.

#### Where the quick jobs run

`tadamoo/llm/technical.py` decides it for every call that carries `cache_slot`, whatever function its client belongs to; `RoutedClient`
applies it, and `serve/technical.py` does for the server's own jobs, the long answers and the voice service. In this order:

1. **The forced provider** takes every job, also with the conversation on this PC. The person ticks it beside the function `technical` in
   Models > Cloud & Local, or in the dialog (`POST /api/llm/technical/force`, `technical_forced` in the providers' registry). The tick is of that provider: choosing another one clears it.
2. **A function on the loaded model** uses the engine's own session, when there is one.
3. **The provider of the function `technical`** takes the rest; with no choice of its own that function follows the Primary model. Each job is a
   request of its own, with only the text that job reads; the window is the one set for the provider, at most 30000 tokens.
4. Otherwise there is no session: the uses that need it are not made, the others are ordinary calls.

A provider outside this PC takes a job when the conversation is outside already, when it is forced, or when the switch *Allow the quick
jobs of a conversation on this PC to leave it* (`_external` in `side_uses.json`, off by default) is on. A function with a provider of its own keeps the jobs that do not
need the session, and so do the spoken replies (`voice_reply`), unless the provider is forced. An archive or a personality not cleared for the cloud is not read by a job that leaves this PC
(`RoutedClient.side_leaves_pc`). `/v1/status` reports the session in use as `concurrency.technical`.

A second small model on this PC's own address (llama-server, LM Studio or vLLM on 127.0.0.1) needs
no switch: nothing leaves the PC. It is chosen in one step in the dialog (*Use a
second small model on this PC*, `POST /api/llm/technical`): the provider `technical-<kind>` is made or updated, the function `technical`
assigned to it and, on this PC's address, forced, all in the providers' registry, so it survives a restart; the window is the one stated (default 8192, at most 30000), and a
llama-server started from Models > llama.cpp supplies its address, model and window (`docs/llamacpp.md`). A JSON form (`response_format`)
sent to an Anthropic-dialect provider goes as `output_config.format` (a schema) or as an instruction (a bare JSON object), and the JSON is
taken out of any prose or fence around it.
The conversation's own calls are never affected.

## A conversation's own copy of the folder

Two conversations in one folder can step on each other's files, and an edit is otherwise applied as soon as it is made. In a folder under git
a conversation can work in a copy of its own (`tadamoo/worktrees.py`): a git worktree with its own branch `basalt/<id>`, kept in the user data
folder, started from the folder's last commit plus the changes not yet committed to tracked files. What the conversation changes stays there.

- **When**: `worktree` when a conversation is made is `auto` (the default: a copy when another open conversation already works in that folder),
  `always` (the server accepts it; the Chat page no longer offers it, as it sends no project folder) or `off`. A folder that is not under git cannot be
  copied: with `always` that is an error, with `auto` the conversation works in the folder itself, and two of those may work in it at once.
- **Reviewing**: the Chat shows "Works in its own copy of the folder" and a button that lists the changed files (added, changed, deleted) with
  each file's diff (`GET /api/agent/sessions/<id>/copy` and `/copy/diff?path=`).
- **Applying**: the checked files, or all, go to the person's folder as **staged** changes, never a commit (`POST .../copy/apply`). They are
  checked first: a file the person changed in a way that does not fit stops the whole apply and is named, and nothing is half done. What was
  applied is no longer a change of the copy; the rest stays held. Only while the agent is not working.
- **Throwing away** (`POST .../copy/discard`) closes the conversation and removes the folder and the branch, with what was not applied.
- A branch of a conversation in a copy gets a copy of its own, made from the person's folder as it is.

This is also how an edit is held back until it is approved: the conversation's commands see its own files as they are, and the person's folder
changes only when they apply.

## Signing in to remote MCP servers

A remote MCP server (an address in a `.mcp.json`, not a command, or an address imported on its own in Connectors > Imported) is found like the
others (the person sees its address in Settings; the query part of an address is dropped: a key does not belong there). One that wants a sign-in
answers 401, and Connectors > MCP servers shows **Sign in** next to it (`tadamoo/mcp_oauth.py`, `serve/mcp_auth_api.py`). The flow is the one the
MCP authorization specification asks of a client: the server's resource metadata (RFC 9728) names the authorization server, whose metadata
(RFC 8414 or OpenID discovery) gives the endpoints; the client is the one the person created at that authorization server when they gave it under
**Client** (its id, and its secret, sent on every token request), or else one registered by itself (RFC 7591) when the server allows it (the
Google Workspace MCP servers do not: they take an OAuth client of type Desktop app made in the Google Cloud console); the scopes asked are the
challenge's, or else the ones the resource metadata lists; the person approves in their browser (authorization code, PKCE with S256, a `state`
that must come back, the server's address as `resource`, RFC 8707); the code becomes tokens. The answer comes back to
`/api/mcp/auth/callback` on this server, only from this PC, and only for a sign-in this server started.

- Tokens and the client secret are in the credential store (the Windows credential manager), in pieces when long, never in a file in clear. A file
  keeps only where the endpoints are and the client id. A refresh token that the server refuses means signing in again; the client is kept.
  Saving or removing the person's client forgets the sign-in, whose tokens belong to the old client.
- Every address the discovery documents name must be https (plain http only when the MCP server itself is on this PC), and for a server that is not
  on this PC it must not be on a private network; metadata for another resource or issuer, or without S256, is refused.
- The agent calls a remote server through `call_capability` like a local one; the token goes only to that server, in the `Authorization`
  header of every request, and a token that ran out is renewed once before the call is given up. A server that is not signed in says so in the
  tool's answer.

Not done: servers that need a client id registered by hand (it says so; there is no place to type one yet), a sign-in from a different PC than the one
the server runs on, and the other transports' own sign-ins.

## A council for hard questions

`ask_council(question, context)` debates a question between advisers with roles and a moderator (`tadamoo/council.py`). The roles, their routes, the rounds, the
cap on calls and when the model may convene it are edited under Models > Providers > Council; a conversation can turn the council on with a box, or use
`/council <question>` once. See [council.md](council.md).

## Language servers

When a language server is installed (pyright or pylsp for Python, typescript-language-server, clangd, rust-analyzer, gopls), a conversation
with tools gets three read-only tools: `diagnostics(path)` (the errors and warnings of a file, with line and column), `go_to_definition` and
`find_references` (a line and column counted from 1). The server is started on first use for the language of the file and ended with the
conversation (`tadamoo/lsp.py`). Which program runs comes from `lsp.json` in the user data folder (`{"servers": {"python": ["pyright-langserver",
"--stdio"]}}`) or, without it, the first known server found on the PATH. A folder under work never names a command to run. With no server found
the tools are not offered. What the tools return is marked as untrusted text. Not done: diagnostics added to the result of an edit by themselves,
rename and code actions, and servers that need settings of their own.

## The web pages

The pages are what `TaDaMoo.exe` shows in its window. They are built for windows from 1024 pixels up to about 3600
wide, not for phones.

- **Interface size**: automatic on very wide windows (zoom 1.25 from 2400 pixels up to 2 from 5000), or a fixed
  percentage in Settings.
- **Buttons** are 30 px tall with 13 px type (`--btn-h` and `--btn-fs` in `app.css`), so one setting changes them all; the pages are for
  wide windows, so they are not sized for touch.
- **Sources**: after a link or an address in an answer, and for each site a `search_web` or `browse_url` step used, a small button opens the
  page in the system's browser (`target="_blank"`; the app hands a new window to the default browser). Only `http` and `https` addresses
  without a user name get one.
- **Tabs**: Chat, Agent, Plans, Cron Jobs, Monitor, Models, Settings; **Alt+1…7** open them. Under Monitor a strip of pages: *Server LLM* (the
  Monitor itself, open by default), *Hardware* and *LOGS*. Under Settings: *General*, *Models and capabilities*, *Cloud and privacy* (the
  cloud-filter consent) and *Wallet*. **Ctrl+K** opens a palette that reaches every page and the common actions and settings.
- A notice under the top bar says when no model is loaded and opens Models. The Monitor lists the last 100 requests; the agent's tasks
  and edits are not there (the edits are reviewed in the Agentic coding tab).
- **Reviewing the agent's edits**: the agent applies an edit when it makes it. In the Agentic coding tab, under *Changes*, each edit lists its blocks
  with *Keep* and *Undo* (and *Keep all*, *Undo all*); undoing asks to be pressed twice. A block is undone only while the
  file on disk is exactly what the agent wrote, so nothing you did since is overwritten; if you changed the file, or
  a later edit touched it, the panel says so and does nothing. Only the latest 30 edits can be undone, only for text
  files up to 200 000 characters, and only from the PC the server runs on.
- **Files in answers**: a link written as `[name](tadamoo-file:ID)` (a file the agent made with `write_output_file` or `publish_output_file`) or
  `[name](tadamoo-path:relative/path)` (a file in the folder the conversation works in) becomes a button in the answer that saves it; so does a file the agent wrote or edited,
  with a *Save* button in its step. The page asks for the file with the API key and saves it the way the place it runs in allows: the *Save as* window of the desktop app, the browser's
  save window, or a plain download. The folder's files come from `GET /api/agent/sessions/<id>/file?path=`, which sends only a regular file inside the folder the conversation works in
  (its own copy when it has one), never one in `.tadamoo` (but for `.tadamoo/artifacts`, where the files made with code are saved) or `.git`, as an attachment with `nosniff` and a sandboxing
  policy; with `&inline=1` a PNG, JPEG, GIF, WebP or SVG is sent as a picture to show. The agent is told how to write these links
  (`--page-files`, `FILES_GUIDANCE` in `tadamoo/visuals.py`), only in the conversations of this page. The same guidance says where the person reads (`reader` of the `[state]` note: `this PC`,
  `phone` or `another device`, from the key the message came with): a phone cannot open a path of the PC, so a file is offered as a button, which downloads it over the network.
  A picture is shown from `![caption](tadamoo-path:path)` (a picture file of the folder), from `![caption](data:image/png;base64,...)` (raster only) and from a link to a picture file, which
  also keeps its save button; a picture at an address is not loaded, as below.
- **Pictures and charts in answers**: two switches in *Chat settings → Pictures and charts*, each with a level of presence (very low, low,
  normal, high, very high, highest), set at the start (`images` and `charts` of `POST /api/agent/sessions`, `--images` and `--charts` of the
  conversation's process) and changed while it is open (`POST /api/agent/sessions/<id>/visuals`; the process is sent a `visuals` command, puts the
  tools in or takes them out, and the model is told the rules now in force before the next message). With pictures on, the agent has `page_images` (the pictures a page shows: its own headline picture, then the article's,
  skipping logos, icons and pixels) and `show_image` (fetches a PNG, JPEG, GIF or WebP up to 8 MB into the conversation's files, with the same address checks
  as `browse_url`: no private address, every redirect checked, the bytes must really be a picture, never an SVG). It is told to take the picture from the
  article it cites when that has one, to write `![caption](tadamoo-file:ID)` and to name the source page. **The page loads a picture only from the
  conversation's own files** (`GET /api/outputs/<session>/<id>/file`, fetched with the API key and shown from a blob); a picture written with any other
  address is not loaded, so a hidden instruction in a page cannot make the page call out through an image. With charts on, the agent is told when and how to draw
  a diagram as a ` ```mermaid ` block (flow, sequence, state, class, entity, gantt, pie, mindmap, timeline). The page draws it with Mermaid
  (`serve/web/vendor/mermaid.min.js`, MIT, `securityLevel: strict`, loaded only when an answer holds a diagram; its source stays under the diagram, and a
  diagram that cannot be drawn shows its source). Before the model is asked to repair a diagram the page tries fixed rules (`serve/web/diagramfix.js`: mindmap nodes with an id before a quoted text, labels with brackets or colons, semicolons in a message, line breaks) and keeps the first rewrite that draws. The levels are in the system prompt as a short paragraph, so they cost nothing when off.
- **Agent**: the conversation page of the Chat, working in a **folder** you add. The column at the left lists the folders, each with the
  conversations held in it (*New conversation in this folder*, a cross takes the folder off the list and keeps its files and conversations).
  *Add folder* asks for the full path (the Windows dialog inside the app, a typed path in a browser) and checks that the agent can work there:
  TaDaMoo can write in it. Adding it makes `<folder>/.tadamoo/project.json`, the folder's own registry
  (its name and the conversations held in it, kept up to date as they are made, renamed and deleted), and `<folder>/.tadamoo/.gitignore`
  (the agent's `artifacts/`). The list of folders is in `journal/projects.json` of the user data folder; `GET/POST /api/agent/projects` and
  `/api/agent/projects/remove` serve it. A conversation of a folder is created with that folder as its `workspace`: outside it its file tools
  follow the permission level (harness-file-tools.md), and the commands it runs are not limited to it. There is no model-only or question-only kind here, only conversations with tools, and the four
  modes (*Plan only*, *Read only*, *Ask first*, *Automatic*) change at any time with Shift+Tab as in the Chat. Questions, steps, branches, skills
  and the copy of a git folder are the Chat's. The Chat tab lists only the conversations with no folder (the server's `chat-workspace`), the
  Agentic coding tab only those of the folders. Each tab goes back to its own last conversation. A conversation sends each file edit to the Changes
  panel (`--report-changes`), which opens beside the conversation with the *Changes* button.
- **Questions and suggestions**: `ask_user` v2 (a card with choices, a row of your own and a recommended option), a look at each request before the agent works (cleaning, a note of assumptions, at most one structured question card, large requests recorded as tasks) and next-message chips that only fill the box, and an Optimize prompt checkbox that has the technical session rewrite each message before the model reads it (the chat keeps the person's words, and a note under the message shows the rewrite). Settings > Assistant (the Prompt analysis switch and the checkbox are also in the Chat toolbar). See [intake.md](intake.md).
- **Target Loop**: the *Point by point* tab of the Work until done window (the button next to Send in the Chat and in the Agentic coding tab) has a large text box (and list tools that every prompt box now has: numbered and bulleted lists, Enter for the next item, Tab to indent, Ctrl+Enter to send). The target is split into items to check and tasks, which are done one by one in the conversation and judged against the evidence until all are met, it stalls, or you stop it; achieved parts are struck through in red, with notes and the history of the session's targets. See [target-loop.md](target-loop.md).
- **Plans**: the graph (drawn with status as icon and word as well as colour), an ordered list that works by keyboard,
  proposed changes shown on the graph before they are applied, approve and reject, tasks handed to you, a box to judge events.

`node tools/web_audit.mjs --url http://127.0.0.1:7232 --interact --strict` drives Edge (the engine of WebView2) through every
view at 1024, 1920 and 3600 pixels and fails on page overflow, console errors, a body the zoom does not fit, controls
under 24 pixels, or a broken shortcut or palette; it saves screenshots. Static checks of translations, contrast and markup
run with `python -m pytest serve/tests/test_web_static.py`.

## Personal skills

The agent can write a skill itself with `create_skill(name, description, script, params)` (`tadamoo/personal_skills/authoring.py`, offered when the conversation is given `--personal-skills-dir`). The tool answers every problem of the script at once, and counts the `ai()` calls left in it; its description tells the model to put everything that can be code in code. A skill made this way carries `source: {agent: true}`. **Make a script of a routine**: on the Cron Jobs page, "Make it a script" writes a skill from the routine's last good run (`POST /api/routines/<id>/improve`, nothing changes), and "Use this script" saves it and makes the routine run it (`improve_apply`).

A personal skill is a folder in the user data folder, `personal-skills/<slug>/`, with `skill.json` (name, description, parameters, mode, the tools the
script names, version, counts) and `skill.py`, plus `.versions/` (the last ten) and `.cache/` (the answers of `ai()`). `tadamoo/personal_skills/`
holds the library, `serve/personal_skills_api.py` the page's routes, `serve/web/pskills.js` the windows.

- **The script** defines `main(params)` and uses `from tadamoo_skill import tool, ai, ask, say`: `tool(name, **arguments)` returns the tool's answer as text
  and raises `ToolError` when it is refused or fails; `ai(prompt, cache=True, **inputs)` is one model call at temperature 0 with no thinking, and its answer
  is kept for the same prompt and inputs; `ask(question, options)` asks the person with buttons; `say(text)` tells how it is going. `params.name` holds
  each value (`datetime.date` for a date, `datetime.datetime` for a moment, numbers, lists). What `print` writes is the run's output.
- **Where it runs.** In a process of its own (`tadamoo/personal_skills/runner.py`: the interpreter in isolated mode, the whole environment of the server, a job object
  on Windows that ends what it started, a time limit only when the skill sets one, Stop ends it and what it started; no cap on memory, processes or output), talking in lines of JSON. The calls are answered in the
  conversation's process (`hosting.py`): `tool` goes through `AgentLoop.call_tool`, which is the same gate as a model's call (arguments checked, hooks,
  permissions, a checkpoint, the audit record, a question to the person when one is needed, secrets masked, outside content fenced) and keeps the call and
  its answer in the conversation; it is not counted as a loop when a script repeats a call. A skill is a task of the conversation (`Session.run_skill`):
  one at a time, Stop works, and what it returns is the answer.
- **Access.** There is one: the script runs as a program of the person, with any module, files, programs and the network. `check.py` only needs a
  syntactically valid `main(params)`. What goes through `tool(...)` is decided by the permissions, the hooks and the audit record; the rest of the script is
  not. The optional time limit (seconds, empty for none) is set in the editor.
- **No approval.** A skill saved, edited or imported from the page is the person's own and runs at once; nothing is tied to a hash and an edit
  never withdraws anything. The `.pskill` manifest still carries a hash, which `import` checks against the file.
- **Values.** Types: text, number, date, datetime, choice, list (numbers, texts or mixed), path, bool (`values.py`). A date is read as a date or in
  Italian or English words (yesterday, now, in 3 days, next monday, start of month…); a default written in words is worked out at each run, so a
  skill started later gets that day. `POST /api/personal-skills/preview` reads a form as it is filled.
- **The marks.** `# phrase #` (`markers.py`; with a space inside, in one line, not in code, `\#` is a plain #): the model gets the request without them
  and the message keeps what was written in `raw` (never sent to the server), which the page shows.
- **Making one** (`distill.py`): the steps are the recorded tool calls, copied. Without the model, the program finds the values that probably change:
  the marked phrases, the arguments that come from the person's words, and dates (a date that was the day of the request gets the default *today*, *yesterday*
  or *tomorrow*). The model is asked twice: to name and explain the parameters (`skill-propose`), and, once the person has kept the ones they want, to write the
  program (`skill-script`), told to use code for everything that can be code and `ai()` only where the language must be understood; a script the check
  refuses is sent back with the reasons, twice at most.
- **Routes.** `GET /api/personal-skills`, `GET /api/personal-skills/<slug>` and `.../export` (the `.pskill` zip: `manifest.json` with a hash, `skill.json`,
  `skill.py`); `POST /api/personal-skills` (save), `/check`, `/preview`, `/import` (the file in base64; it arrives usable), `/<slug>/delete`
  and `/restore`; `POST /api/agent/sessions/<id>/skill` (run), `/skill-propose` and `/skill-script`. All from this PC and from a phone with a key.
- **On a schedule:** a routine can run a skill instead of a prompt (`skill` and `values` of `POST /api/routines`, chosen in the Cron Jobs tab). The values are kept as the person
  wrote them and read at each run, so a date in words (`today`, `tomorrow`, `in 3 days`) is the day of that run. Its values are tried when the routine is
  saved, so a wrong one is refused then and not at night. The skill's tool calls run in Automatic, like any routine. The run is a conversation of its own, closed when it ends.
- **Not done:** a test run that compares with the recording, going on with the agent from the step that failed, and a skill for the Agentic coding tab or the command line.

## Evaluation

```powershell
python -m tadamoo.eval --set core --k 5 --endpoint http://127.0.0.1:7232 --gpu-power-limit-w 450 --out report.md
python -m tadamoo.eval --set toolcalls --k 5
python -m tadamoo.eval --set core --k 5 --temperature model --instruction-blocks   # no temperature sent (the model file's own); the working rules added
python -m tadamoo.eval --set knowledge --k 3 --strategies none,rag,cag
python -m tadamoo.eval --compare-strategies --k 5          # the same, and the report gets a none / RAG / CAG table
python -m tadamoo.eval --bfcl D:\data\bfcl --k 5 --limit 200
python -m tadamoo.eval --terminal-bench D:\data\terminal-bench --only tb/hello-world --k 5
python -m tadamoo.eval --swebench D:\data\swe-bench-pro --limit 20 --k 3
```

Each trial is a fresh agent run on a fresh workspace with its own seed, checked on what happened (files, commands, the
answer, the tools called). A crash, a timeout or a server error is a failed trial with its reason, and a task that cannot even start is a
failed task; neither ends the run. `tool_called` and `tool_args` count only calls that ran, not calls the permissions refused. An answer
check compares normalized text (case, Unicode form, curly quotes and dashes, Markdown emphasis and code marks, runs of spaces), takes
`any_of` for alternative wordings, and with `"word": true` matches a number or word only as a whole (`24` is not in `124`); a check with
a missing part is refused when the set loads. The report gives the harness release and
commit, the model, the hardware, the GPU power limit (or says it was not recorded), pass@k and pass^k, a 95% interval, tool-call
validity, cost per trial and the prefix cache hit rate. These are development A/Bs, not headline numbers; a difference under about 3
points is noise until repeated. The task sets are small starting points; add private tasks of your own. Running other
harnesses against the same endpoint is not automated.

The trials also count `length_stops` (replies the output limit ended) and the calls the harness mended before they ran (`repaired_calls`: a model that passes only
because of the mending shows it there); the report gives both. Checks on a call's arguments (`tool_args`, BFCL) read the arguments as the model wrote them, so a mended value does not pass.

A `--k` below 5 is accepted but warned about, on stderr and at the top of the report: pass^k over so few repetitions says little. The
report also carries what the server itself measured: with the request log on (the default) each trial reads the `timing` events of its
requests (`tadamoo/eval/serverlog.py`) and the report gives the median time to the first token and prefill time, the share of the prompt
read from the cache, and a TTFT and cache column per task; the figures belong to a trial only when nothing else used the server meanwhile,
and `--no-server-timings` leaves them out. With `--compare-strategies` (or `--strategies` on the `knowledge` set) the report adds a table of
none, RAG and CAG side by side: success, pass^k, tokens in, seconds and cache share.

**Public benchmarks** are read from a folder you downloaded yourself; nothing is fetched (`tadamoo/eval/benchmarks.py` has the layouts).
`--bfcl` takes `BFCL_v<n>_<category>.json` with `possible_answer/` beside it (simple, multiple, parallel, parallel_multiple and irrelevance by
default) and scores the calls by BFCL's rule: the function, every required argument, no unknown argument, each value among the accepted ones, parallel
calls in any order, and for irrelevance no call at all; Java, JavaScript, SQL, REST and multi-turn files are left out and listed. `--terminal-bench`
takes a folder of tasks (`task.yaml` and `tests/`): the model works in a copy that holds neither the tests nor the solution, the tests are copied in for
the check with `/app` rewritten to the workspace, and the task passes when its own `pytest` does. `--swebench` takes `instances.jsonl` and a checkout of
each repository at its base commit in `repos/<instance_id>` (without `.git`): the instance's test patch is applied with `git apply` and the instance
is resolved when its FAIL_TO_PASS tests pass and its PASS_TO_PASS tests still do (`--swebench-test-command` changes the test command). These run on this machine
with the local Python, not in the containers the datasets were made for, so choose a subset this machine can check (`--only`, `--limit`); the layouts are the ones
the datasets are described as having and were written without a copy of them, so the first real folder is the test. No dataset has been run and no score exists yet.

`python -m tadamoo.eval.alternate` measures what it costs when two conversations take turns on one model (the time to the first token and the share of the
prompt read from the cache, taking turns against one after the other). It decides whether a queue that groups requests by conversation is worth building.

`python -m tadamoo.eval.cases` runs the case studies E1 to E8, the design questions that reasoning cannot settle (the Target Loop's first message, the verify gate, the error
classifier, intake, compaction in a long turn, long answers, prefix-cache survival, Optimize prompt): each has a fixture, a plain-code scorer, an A/A control that measures the noise and a
decision rule written before the run. See [experiments.md](experiments.md).

## Replay of a recorded session

`tadamoo/replay.py` runs a recorded conversation again with a model that answers with the recorded answers, one after the other,
and reports the first place where the tool calls differ: another tool, other arguments, another decision (executed, denied,
invalid, blocked, loop), a call missing or added, and with `compare_results` a call that failed or succeeded where the recording
did the opposite. It tests the harness (loop, permission rules, tools), not the model. `export_trace(messages, turns)` writes the
trace as JSONL (a header line, then one line per message; each tool result carries the decision), with credential-looking values
and any extra values you pass masked (`mask_text`; a trace written for sharing is masked by default). `load_trace` also reads a
conversation's `history.json` and a plain file of messages, where the decision is read from the result's text. `replay(trace)` uses
stand-ins that return the recorded results (so nothing is run); pass your own registry to run the real tools, preferably in a copy of
the folder, and `confirm_from_trace(trace)` to answer questions as the person did. `python -m tadamoo.replay trace.jsonl --mode auto`
does the first and prints the divergence. Permissions are decided by the rules you replay under, so a replay under another level is
the way to see what a change in the rules would have done to a past session.

The LOGS page reaches the same code (section **Session traces**; `serve/traces_api.py`): `GET /api/agent/traces` lists the conversations
with a saved history, `POST /api/agent/traces/<id>/replay` (`{"mode": "read_only|default|auto", "results": bool}`) replays one with the
stand-ins, `GET /api/agent/traces/<id>/export` downloads the masked JSONL, and `GET /api/agent/traces/<id>/audit?limit=<n>` verifies the
hash chain of the audit ledger of the conversation's folder (`status`: `intact`, `broken`, `empty` or `missing`) and returns its newest
records. The ledger belongs to the folder, not to one conversation.

## Running code

`run_code` (`tadamoo/tools/execute.py`) runs a snippet in a separate process: Python with the interpreter of TaDaMoo's own
environment in isolated mode (`-I`), and JavaScript or TypeScript when `deno` is on the PATH (all three languages) or
JavaScript when only `node` is. Each run gets a new working folder under `.tadamoo/run/` in the workspace, the workspace's path
in `TADAMOO_WORKSPACE`, and the same scrubbed environment as the shell. On Windows it runs in a job object (2 GiB of memory, 64
processes); a timeout (30 s by default, 600 s at most) or a cancel of the run kills the whole tree. Output is cut at 50,000
bytes per stream. Files the code leaves in its working folder are listed in the result and kept for a week; a run that makes
none leaves nothing behind. Edits the code makes to workspace text files are recorded for review like a shell command's.

It is an irreversible action for the permission layer (it can write anywhere the user can), so it asks at the default level,
is refused in plan mode, and can be allowed or denied with a rule named `run_code`. **There is no network isolation, and Python can read what
the user can, except the person's secrets.** Python and every Python program it starts load an audit hook
(`tadamoo/sandbox/guard/`) that refuses to open, copy, link, rename, delete or hand to sqlite the vault, the payment files, the
browser profile, the control-token file, the phone keys, the OAuth tokens and the conversations' records, whatever way the path was built
at run time, and refuses `ctypes` libraries and any command that names those places. The shell's Python programs get the same hook. It
does not stop a program in another language that builds the path itself (a PowerShell script started by Python, say), or code written
to defeat the hook: the real separation stays running the agent as another user. JavaScript and TypeScript are narrower: deno and node
(with its permission model) read only the working folder and the workspace, write only the working folder, and node starts no programs.
That deno path was built from Deno's documented flags and not run here, because deno is not installed on the development PC. The memory and process caps
are Windows-only. There is no retry loop of its own: a program that fails is reported with its traceback, and the loop
detector stops identical repeats.

## Subagents

`spawn_subagent` (`tadamoo/swarm/subagent.py`) hands a task to a second conversation and returns its last message as a
summary. The subagent has its own messages and the tools named in `tools` (by default all of the caller's, `spawn_subagent` included, so it may
start another one), for as many turns as `max_turns` says (no limit by default), and the task and the summary are not cut. It shares the parent's model client, permission
manager, hooks, checkpoints, secrets and cancel flag, so its calls are decided by the same rules and questions as the parent's
(plan mode and deny rules included, and reading outside content taints the parent too), and its calls land in the same audit
ledger between `subagent_start` and `subagent_end` records. A summary that follows outside content is fenced as untrusted
data. Independent tasks given together in `tasks` run at once, as many as the model answers in parallel (`concurrency.serving` of
`/v1/status`, which is the engine's batch slots less the technical session's), the others waiting their turn; the summaries come back in
the order of the tasks. With one conversation served they run one after another. Questions to the person are asked one at a time, and the
audit ledger and checkpoints take their own locks; a nested subagent runs inside the one that started it. The older `SwarmOrchestrator` and its `swarm.json` only divide a token
budget among roles and run a mock; nothing uses it and `spawn_subagent` does not.

## Phones and several API keys

`serve/remote.py`. The server has the one key of `--api-key` (kept as it was) and, besides it, any number of **device keys**: each has a name (the phone it is for), is made on this PC in
*Settings > Network and access > Phones*, and is checked by its SHA-256 hash in `api-keys.json` of the user data folder. The key itself is kept in the same file encrypted (AES-256-GCM under a key derived from the vault's device key, with the key's id as associated data), so its code can be shown again (`keys/show`, this PC only); a key made before that, or where `cryptography` is missing, is shown once only. A key is taken away on its own and stops working at once. On the server's own address nothing changes: the master key, when there is one, and no key otherwise. A device key counts only on the **listener for phones** described below, where every request
needs the master key or a device key, as `Authorization: Bearer ...` or `x-api-key`.
A device key **ends** only when the person chose a length when making it (30, 90, 365 days; the default is never, with the risk written under the box), and *Renew* in *Settings > Network and access > Phones* gives it a new end; a phone whose key ran out is refused with `key_expired`
and the name of the key. Keys made before this have no end and show so. By default a phone chooses for itself, as the person does at the PC
(`remote.json`: `phone_chooses`, on). With it off, a conversation, run or routine started or switched from a phone gets the person's limits
(`max_mode`, default `auto`, and `rules`, any number of them): a mode above the limit is refused with `phone_mode_limit`, a rule sent by the phone with
`phone_rules`, and the PC's own rules take the place of the phone's. A holder of a stolen key can still answer the
questions of the conversations it starts, so the limit keeps a phone from starting unattended work, not from using what the phone is for.

A phone comes through a second listener, which binds to the address the person chose in *Settings > Network and access > Phones > Listen on* (`remote.json`: `listen`): **this PC's Tailscale address** (the default, followed as Tailscale moves it), every interface (`0.0.0.0`) or one IPv4 address typed by hand. `remote.json` also keeps whether it is on; it starts
with the server. It is off until the person turns it on. Every request to it needs the master key or a device key, the page itself included. With a valid key a phone reaches every route that a client on this PC reaches with the same credentials: the model (`/v1/`), the
conversations, attached files and the files the agent made, the routines, the plans, the personal skills, the capabilities' on/off list and install requests (`/api/capabilities/settings`, `requests/approve`, `requests/reject`; the other capability changes stay on this PC), `GET /api/remote/hello` (which tells the app that its address and key are good, and the name of the key), `GET /api/remote/peers` and `GET /api/files/roots|list|read`, which let the app browse and read any folder or file of this PC (the roots offered first are the folders added in the Agentic coding tab and the Chat's own folder, then the drives; nothing is hidden or cut; `serve/files_api.py`). A phone also works in any folder. The routes that answer only to a client on this PC (`settings.is_loopback`: the vault, the wallet, the settings, the loading of models, phone setup) refuse a phone, whose address is never this PC's. The control secret is not asked
of a phone, whose own key is the proof. The client's address is not checked, so a key works from anywhere the listener can be reached.

**The control secret on this PC (off unless `--control-secret` is given, or the Loader's switch saves it in the config file, with a text of the person's own choosing or a random one).** Without it the writes through `/api/*` and `/api/control/*` check only that the request comes from this PC.
With it, writes through `/api/*` (approving a question or a plan, the wallet, the settings) need the server's secret,
kept in `control-<port>.token` in the user data folder and given to the page as a cookie. The cookie is given only to a browser navigation to
`/` (`Sec-Fetch-*`; a program has to imitate it), or, with `--api-key`, from `GET /api/session` to a request that carries the key, and never to
a client whose process descends from an agent session (the server finds the client process of the connection and walks its parents against the
processes it started; `serve/util/peer.py`). The same client is refused when it presents the secret in the header or the cookie. The file itself is among the places the
agent's tools cannot open. What stays open: a process the agent starts outside its own tree (a scheduled task, a service) is not seen as the
agent's, and a program that reads the file as this user, outside the agent's tools, can use it.

*Settings > Network and access > Phones* does the setup: it shows whether Tailscale is installed (`tailscale status --json`), installs it with `winget` when asked (`POST /api/remote/tailscale/install`; with no
winget it points to tailscale.com/download), connects it (`tailscale/up`; when a sign-in is needed the page shows the address to open), turns phones on or off (`enable`, `disable`), and makes
(`keys/create`) and takes away (`keys/revoke`, asked twice) the keys, and chooses where the listener binds (`listen`). A key is shown with a **QR code** (when it is made and, from the list, any time after) that holds `{"v":1,"url":"http://<address>:<port>"`,"key":"bsk_...","name":"..."}`
for the app. All these routes work only from this PC. The phone needs Tailscale too (Play Store), signed in to the same account. The app's settings (the address, the key, the preferences) survive an update; for an uninstall and reinstall the app allows Android's backup of that one settings file only (`res/xml/backup_rules.xml`, `data_extraction_rules.xml`), which restores it when the phone's backup and automatic restore are on. Without it, the key is shown again from the PC and scanned once.

**The Android app** (`mobile/`, Flutter; see `mobile/README.md`) is the phone's side: the address (IP:port) and the key are in its Settings, with a QR scan, and it uses the routes above plus
`GET /api/remote/peers` (the other devices Tailscale sees, for *+ > Documents/Files > Network*). The conversation page is a port of the web page's: the same events (`user`, `delta`, `agent`,
`ask`, `done`, ...) followed with `GET /api/agent/sessions/<id>/events?after=N`, the same buttons for questions and modes, copy, read aloud and *Branch from here*, files as buttons, pictures
the agent kept and diagrams as their source. The **+** menu: *Image* (the phone's photo picker), *Photo* (the Camera app), *Documents/Files* with *Local* (the phone's document window),
*Server* (the same window opened on the entry "TaDaMoo - PC", which `BasaltDocumentsProvider.kt` fills from `/api/files/*`) and *Network* (SMB, from the devices Tailscale lists or an
address typed). Speech to text and text to speech are the phone's own. A phone may start conversations and routines only in folders already added on the PC.

## Where the person is

`tadamoo/place.py`, `mobile/lib/src/place.dart`. The Android app can send its position with each message; it is **off** until the person switches it on in the app's Settings, which also asks Android for the permission
(only while the app is open: there is no background reading). The phone reads a fix (3 s at most, else the last one it knows), turns it into street, number, postcode, city, region and country with the phone's own
geocoder when it has one (coordinates alone otherwise), and puts it in the body of `POST /api/agent/sessions/<id>/send` as `place`. A message never waits long for it and never fails because of it.

- **Nothing goes into the prompt.** `SessionManager._place_for` cleans the position (`tadamoo.place.clean`: coordinates in range, a few short plain fields, no other key, so the geocoder's place names or any text it
  returns cannot carry a sentence for the model), keeps the last one **in memory only** and hands it to the conversation's process in the `send` command, once per process unless a newer one comes. A position
  older than a day is not handed over. The process keeps it and offers the tool `where_is_user` from then on (`BuiltAgent.take_place`): a conversation with no position has no such tool and pays no tokens for it.
- **The tool** (`PURE`, untrusted) returns the address, the coordinates, the accuracy and how long ago the fix was taken, with a note when the position is old, rough, or has no address. Its description tells the model to call
  it only when the task depends on the place (what is near, local services, directions, telling someone where to find the person) and not to bring the address into other answers.
- **Not to another provider.** When the conversation's executor is not this PC's model (`RoutedClient.stays_local()`), the tool answers that the position stays on this PC. The words the model then puts in a web search
  (a district, a city) do go to the search engine, as any search does.
- **Forgetting.** Switching the app's setting off calls `POST /api/agent/place/forget`, which erases the last position from the server; a restart of the server erases it too. It is not written to the conversation's history
  or to the person's memories.
- **What it does not do.** It does not place a call. A conversation of the Chat has no phone tools (`--phone` is not passed to it), so in an emergency the assistant can tell the person the address to give and what number to
  call, but does not call for them; `phone_call` exists in the harness, asks below `auto`, and is not offered to the Chat.

## The person's own memories

`tadamoo/personal_memory.py`, `tadamoo/memory_extract.py`, `serve/memory_worker.py`, `serve/memories_api.py`, `serve/web/memories.js`. Two memories about the person, apart from the per-project
`MemoryStore`: **long-term** (sections identity, place, people, companies, partners, character, tastes, interests, values, thinking, foundations, emotions, card) and **short-term** (facts, searches,
topics, projects). Each note has a section, a text of any length, an origin (`said`, `inferred` with a confidence, `confirmed`, `manual`), the time it was last seen and how many times.

- **Storage.** `personal-memory/memories.bin` in the user data folder: AES-256-GCM, key derived (HMAC-SHA256) from the vault's `device.key` (DPAPI-wrapped), so the same protection and the same
  limit as the vault. The file also holds the queue of messages to learn from and the last 100 changes. `memory-settings.json` beside it (not secret) holds the switches: `learn_long`, `learn_short`,
  `use_long`, `use_short`, `short_days` (default 21; a 14 saved by a version without `format` in the file was never chosen and counts as 21), `long_days` (default 0, no limit), `on_delete` (`ask`, `keep`, `delete`: the notes learned only from a conversation when it is deleted; default `keep`), `cloud_ok`, and a weight (`off`, `low`, `normal`, `high`, `highest`) for each section. **Learning and using are on by default for both memories; `cloud_ok` is off.** The file is one for the person, not per chat or project, so a switch applies to every conversation, new or running, and survives restarts.
  One process writes it (the server); each conversation process reads it again whenever the file changes, so a switch works on a running conversation.
- **Learning.** `SessionManager` collects what the person writes in a turn (and the `search_web` queries run for it) and hands it to `MemoryWorker.offer` when the turn ends; a routine's conversation is
  excluded (`keep_out_of_memory`). The message is queued only if a memory learns. `MemoryWorker` runs a thread: when `gpu_free(svc)` is true (the model is loaded, nothing is served or queued, the last request
  is more than 4 s old unless it was the worker's own, and no card is above 50% utilisation) it asks the **loaded model** (never a cloud route; `TadamooClient` on this server) with `memory_extract.SYSTEM`,
  `response_format json_object`, reasoning off, for operations `add`/`update`/`delete`. The model sees only the person's messages (each cut at 1,500 characters), the searches, the project's name and the
  related notes already kept. `apply` refuses notes that look like a secret (long digit runs, long tokens, password/key words) or an order to an assistant (`ignore previous`, `you must`, tags, vault
  placeholders), cannot change or delete a note the person wrote or confirmed, clamps a guess to confidence 0.3-0.9 and counts a repeated note instead of adding it. A failed call leaves the queue for
  the next free moment; switching learning off drops what waited.
- **Tidying up.** Once a day, with nothing waiting to be learned, the worker runs `memory_consolidate.py` in the technical session: batches of 16 notes not looked at since they last changed (short ones after a
  third of `short_days` without a mention or after three mentions; learned long ones) with the kept notes they touch. The model may only `merge` (notes of one kind that say the same become one) and `promote` (a
  long-term note made of short ones, which stay and point to it). Nothing is deleted by age. A joined or promoted note keeps its `parts` with their conversations, so forgetting a conversation takes out what it taught
  and gives back the rest. Notes the person wrote or confirmed are never joined. The switch is Settings > technical session, `memory_consolidate`.
- **Using.** `Recall.message(goal)` (`tadamoo/personal_memory.py`) is called by `BuiltAgent.retrieved_message` and joins the project notes in the same untrusted-data message at the tail of the
  conversation. Only notes of a memory that is on, in a section that is not `off`, and (for the short memory) seen within `short_days`, are candidates. Words are cut to five letters and matched; a match
  is *strong* with two shared words (or one rare word among ten or more notes). The weight of a section sets how many notes it gives (low 1 and only a strong match, normal 2, high 4, highest 8; high and
  highest also give 2 and 6 core notes at the start of a conversation); a guess always needs a strong match. A note already given in the conversation is not given again unless it changed. At most 1,800
  characters. `recall_about_user(query, scope)` (a `PURE`, untrusted tool) searches the eligible notes, or all of them with `scope: "all"` when the person asks to look further back.
- **Not to a provider that is not this PC.** `RoutedClient.stays_local()` says whether every route of the conversation's executor is the loaded model; when it is not, the notes stay out of the request and
  out of the tool's answer unless `cloud_ok` was set, which the page asks twice for.
- **The page and its routes.** `GET /api/memories?q=&kind=&section=` and `POST /api/memories/settings|item|confirm|delete|clear` answer only on this PC (loopback, the page's own origin, JSON); the
  list a phone may reach does not include them, so a phone neither sees nor edits the memories, though its conversations use them. `clear` needs `confirm: true`.
- **What it is not.** Matching is by words, not meaning: a question that shares none with a note does not bring it (except the core notes of a heavy section at the start, and `recall_about_user`). A note the
  person pasted into a message as if it were their own can be learned: read the list now and then. The quality of what the loaded model keeps has not been measured (`tests/QUEUE_daytime.md`, row 27).

## Earlier conversations

`tadamoo/past.py`, `serve/agent_sessions.py` (`index_past`, `index_all_past`, `routine_run`), `serve/handler.py` (`/api/past/chat`). One SQLite FTS5 file, `<user data>/memory/past.db`, indexes every conversation the person has had, whatever the tab:
the Chat in its conversation modes, projects, and the model-only chat. It is cut into pieces of about 500 tokens (paragraph ends), each kept with its conversation, turn, project (the folder's name; none for the Chat), kind (`chat`, `agent`, `routine`), routine name and date. The text is stored, so a hit can be read again as it was said. Tool results and system messages are not indexed.

- **Filling it.** When a turn ends the server adds the whole conversation (`history`, with the originals compaction removed) and replaces what it had of it; at start a background pass adds the conversations saved before the index or changed since. The model-only chat keeps its conversation in the browser and posts its words to `POST /api/past/chat` (this PC only) when the page has been quiet for a moment.
- **Routines.** A routine's conversations are left out unless its switch "Remember what it does" (`index_past`, off by default) is on; they are then indexed with kind `routine` and the routine's name. Other unattended conversations stay out.
- **Using it.** The conversation process is started with `--past-index` and has two read-only tools whose results are untrusted data: `search_past(query, days, project, kind)` (at most two pieces from one conversation, each with conversation id, turn, date and a stretch of text) and `open_past(conversation, first_turn, last_turn)`. With a provider that is not this PC both answer with nothing. The Question-only mode has no tools, so it does not search.
- **Limits.** Matching is by words, as for the project notes: "UE" does not find "Unione Europea". The index is not encrypted (like the conversation files it is made from); the memories of the person are separate and encrypted. Nothing masks a secret the person typed into the model-only chat.

## Routines

`tadamoo/scheduler.py` keeps recurring tasks for the agent in the user data folder (`routines.json`, results in
`routine_runs.json`, the last 200). A routine is a prompt, a folder and a schedule, with optional limits on steps (`max_turns`) and time (`max_minutes`); empty means none. Schedules are
`every 30s`, `every 30m`, `every 2h`, `every 1d` (seconds, minutes, hours or days, any number) or fixed local times: `daily 08:30`, `weekdays 08:30`, `weekends 10:00`,
`mon,wed,fri 18:15`; there is no cron syntax. A routine may have a `check`: a command run in its folder before the model is woken, which costs no model time. Exit code 0 goes on and what it printed is given to the agent, 1 ends the run as `skipped` (nothing to do), any other code fails it. The agent ends its answer with `OUTCOME: nothing_new|progress|done|blocked`; the outcome words and first lines of the last three runs go into the next run's prompt (from the second run on). The file `routines.stop` in the data folder is the kill switch: while it exists nothing starts and what runs is stopped (`Scheduler.emergency_stop`). The next due time is fixed when a run is queued, before it starts. A routine is created **enabled** and always runs in Automatic (it has no mode and no allow rules; an old stored one loses them). Different routines run
at the same time; the same routine never overlaps with itself (a time that falls due during a run waits for it, once). A conversation of the person never holds a routine back, unless the
routine has `yield_s` (0 to 3600 seconds, empty for never): once a conversation of the person's has been at work that long (one that is only asking does not count) the routine is asked to stop and the
result is `yielded`; it is not run again by itself. A routine runs as a conversation through the server's
`SessionManager`, which is closed when it ends. A question does not end the run: a request that only the person can settle is put in the pending list
(`routine_pending.json`, shown in the Cron Jobs tab as *Waiting for you*, removed with `POST /api/routines/<pending id>/dismiss`) and the rest goes on; a run that ends on such a question, or on a blocked step,
has the result `parked`, not `failed`. Overdue interval routines run once when the program starts; a fixed time that
passed while it was off is run once, late, at the start.

The API is `GET /api/routines` (routines, the ids that run, the queued ones, the pending requests) and `GET /api/routines/runs?id=&limit=`, and the writes
`POST /api/routines` (create), `POST /api/routines/<id>/update|enable|disable|run|remove|dismiss` and `POST /api/routines/cancel`, behind
the same control-secret gate, loopback check and own-page check as the other writes. The scheduler is made when the
conversation manager is first made (when the Chat first asks for its conversations) or when the routines API is first used, not
when the server starts, so routines do not run in a server that nobody has opened a page on.

The **Cron Jobs** tab is their page: a list (each job with its schedule, the next time, the last result, and *Turn on/off*, *Run now* and *Delete*, the delete
asking twice), an editor (name, task, folder with the folders of the Agentic coding tab suggested, the schedule with a few quick choices, the optional most steps and longest time, the optional time to give way to a conversation) and, under it, the job's latest results. A new job starts on.
Above the list, *Waiting for you* shows the pending requests, each with *Dismiss*. At the right a small chat talks a job over with the
loaded model (a plain request to `/v1/chat/completions`, no tools): it is given the schedule syntax, the folders and the current jobs, and it may answer with a
```` ```job ```` block of JSON; the page turns that into a card with *Use in the editor*, which only fills the editor. Nothing is saved by the chat.

## Other agents: ACP client and A2A

`delegate_to_acp_agent` (`tadamoo/acp_client.py`) lets TaDaMoo drive another Agent Client Protocol agent (version 1, stdio):
`initialize`, `session/new`, `session/prompt`, the agent's `session/update` notifications (message text and a list of its tool
calls come back), its `session/request_permission` and `session/cancel` when the run is cancelled. The permission requests
are put to the person through the same permission manager as TaDaMoo's own tools, as `acp_permission:<agent>:<title>`: the
person's answer becomes `allow_once` or `reject_once`, and with nobody to ask the request is rejected. The client declares no
`fs` or `terminal` capability, so the other agent works on the folder itself (its edits are recorded like a shell command's),
and it does no authentication. The tool exists only for agents written in `acp_agents.json` in the user data folder
(`{"agents": {"name": {"command": ["program", "arg"], "env": ["VARIABLE_TO_PASS"], "description": "..."}}}`); the model can name
an agent but never a command. The agent starts with the scrubbed environment plus the variables listed in `env`. Its answer is
untrusted text. It is tested against a fake agent and against TaDaMoo's own ACP agent over real pipes, not against a third-party
agent.

`ask_a2a_agent` (`tadamoo/a2a.py`) is a client for Agent2Agent 1.x over the HTTP+JSON binding: it reads the Agent Card from
`/.well-known/agent-card.json`, takes the first `HTTP+JSON` interface of version 1, sends a text message with `POST
/message:send` and asks for the task with `GET /tasks/{id}` until it ends or asks something. A task that is still running when the
wait is over goes on at the agent: the answer has its `task_id`, and `action: check` reads it later, in another conversation too; `send`
with the `task_id` answers its question, `context_id` goes on with a conversation, `cancel` stops it (so does stopping the run). An agent that
does not answer for a moment (it is starting again) is asked again for two minutes. Files of a result are saved in the workspace under
`from-agents/<agent>/`; the token is sent only to the agent's own address. The agents are listed in `a2a_agents.json` (`{"agents": {"name":
{"url": "...", "token_env": "VARIABLE_WITH_A_BEARER_TOKEN"}}}`). It uses polling, not streams or notifications. TaDaMoo also serves an Agent
Card and receives A2A tasks (`a2a-server.md`), and has a mailbox for agents that cannot be called (`outbox.md`). Both tools are irreversible and untrusted. An A2A agent is reached only when its address, and every address its name resolves to, is in the person's own network (`tadamoo/netscope.py`: this PC, 10/8, 172.16/12, 192.168/16, link-local, the shared 100.64/10 space of private overlays); an ACP agent is a local program over stdio. Any listener that takes instructions from agents has to call `netscope.require_private` first.

## Joining a Tailscale network

`tailscale_join` (`tadamoo/tailnet.py`, group `network`) makes this PC ask to join the person's Tailscale network, and says where the request stands. `join` runs `tailscale up` (with the
name the person gives this PC, letters, digits and dashes) and returns the address Tailscale prints: **the person** opens it in their own browser and signs in with their own account, and that
sign-in is the request; nothing signs in for them. When the network asks for approval of new devices the PC then waits (Tailscale's state `NeedsMachineAuth`) until the administrator
approves it under Machines in the Tailscale admin console, and it connects by itself afterwards. `status` says which of these the request is in: `login`, `approval`, `connected`, `stopped`,
`missing` (Tailscale is not installed) or `unknown`. The same is on the page of Settings > Phones (a name box and Connect; the sign-in address, and a note while it waits for the administrator,
which the page keeps polling) through `POST /api/remote/tailscale/up` with `{"hostname"}`. It is irreversible (it sends a request outside) and needs Tailscale installed (the page can install it with winget).

## Energy of a task

`tadamoo/energy.py` samples the GPUs' power once a second (from the server's telemetry) while a task runs and reports the power
limit, the average and peak power and the energy in watt-hours (the samples added up over time). A routine's result carries it
as `energy`. It is the energy of the whole board(s) while the task ran, including anything else using the GPU, and the figure
is an estimate; without readable power it is left out. Runs started from the Agent page and the evaluation reports do not
carry it yet.

## Tests and what is not done

`python -m pytest tests` (harness) and `python -m pytest serve/tests` (server and pages). Tests that would place a real call
are skipped. Seven server tests (`test_config`, `test_lang_and_running`, `test_metrics`) fail on Windows with or without
these changes.

An approval from the page asks the server for an answer, and any process on this PC that can reach the server can post
one, so it matters that an agent which can run arbitrary code (an allow rule such as `python *`, or Automatic mode) can approve
its own later requests: such a rule already grants that power, and only the isolation below would take it away.

Not done: file and network isolation for commands (the job object limits resources only); `terminal/*` in ACP and a try of the ACP agent in a real editor;
reading bank accounts through an authorized aggregator, and a test of Google Pay or an embedded Stripe form on a real site; the compaction of an overlong chat still inserts its summary mid-context, which re-reads what follows.

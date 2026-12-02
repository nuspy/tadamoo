# Code Mode

With Code Mode on, the model has one more tool, `run_script(code)`: a short Python script that chains the conversation's tools. The
intermediate results stay inside the script and only its result comes back, so a chain of calls costs one turn and its pages, files and
lists never fill the context. The plan and the user's answers are in `docs/plans/code_mode/`.

## How a script runs

- **Process:** its own (`tadamoo/scripting`, through the personal skills' runner and protocol, `tadamoo/personal_skills/runner.py`),
  in the workspace, inside a job that ends with it, with Stop and with its `timeout` when one is given.
- **Free Python, like `run_code`:** `run_script` is an irreversible action for the permission layer, so the levels that ask before
  running code ask once for the script. When the person keeps code contained (Settings, execution level), an audit hook refuses what
  would write files, open connections or start programs, so every effect goes through a tool.
- **Tools as functions:** every tool of the conversation, generated from the registry at each run: `read_file(path=...)`,
  `search_web(query=...)`.
  - A refused or failed call raises `ToolError`.
  - `call(name, **arguments)` reaches any tool by name; `tools_list(query)` lists every function with its signature.
  - `result(value)` is what comes back; without it, what the script printed.
- **One interface for every source**, as groups over the existing tools (`SPACES` and `PREFIXES` in `tadamoo/scripting`):

| Group | Functions | Tool under it |
|---|---|---|
| `notes` | `search`, `add`, `forget` | `recall`, `remember`, `forget` (this project) |
| `projects` | `list`, `notes(project, query)` | `project_notes` (the other projects, read only) |
| `me` | `recall` | `recall_about_user` |
| `past` | `search`, `open` | `search_past`, `open_past` |
| `skills` | `find`, `load`, `create` | `find_capability` (skills), `load_skill`, `create_skill` |
| `caps` | `find`, `load`, `call(id, tool, ...)`, `read(...)` | the capability index: skills, plugins, MCP servers |
| `mcp` | `mcp.<server>.<tool>(...)`, `mcp.find`, `mcp.<server>.tools()` | the server's own tool, `mcp_call` or `call_capability` |
| `plans`, `tasks`, `sessions`, `cron`, `jobs`, `browser`… | the rest of the name: `plans.get` | `plan_get` |

  Mods bring no functions: they act on every call at the gate.
- **`ai(prompt, **inputs)`:** one call of the conversation's model with a short instruction of its own, for where text has to be
  understood (the prompt uses `{name}` for each input). The same text is asked once per conversation.
- **Every call goes through the agent's own gate** (`AgentLoop.call_from_script`), at the permission level of the conversation that runs
  the script: arguments, Rule of Two, hooks, mods, permissions, one checkpoint for the whole script, audit.
  - Nothing is added to the model's messages; the calls are shown under the script's card (`tool_start` and `tool_end` with `parent`).
  - A call is not taken for a loop.
- **Outside content:** a result that carries content from outside (a web page) comes back fenced as data, and the conversation counts
  as having read it, as after a direct read.
- **What is kept:** the code of every run in `.tadamoo/run/<id>/code.py`, and an audit record `script_run` with the hash and a preview of
  the code, the number of calls, the seconds and the size of the result.

`tool_help(name)` gives any tool's description, JSON schema and Python signature.

## A catalogue that follows the installs

A conversation's capability index reads the folders again when the server rewrote `capabilities/index.json` (an install, a removal, a
switch) and never writes it, so two conversations do not wake each other (`CapabilityIndex.follow`). It is followed by the capability
tools, by `run_script` and by the `[state]` note, whose field `catalog` says what is new or gone since the conversation began. The
model's tool list never changes, so the cached start of the prompt stays.

## Measurement

- The audit record of each tool call has `result_chars`, and `script` when a script made it (its answer stayed out of the context).
- Each line of the usage log has `ms`, the time of the model call.
- `python -m tadamoo.llm.usage AUDIT.jsonl ...` joins the two per request: model calls, tokens, milliseconds, tool calls, characters,
  the characters kept out by scripts, scripts run.

## Switch

Off by default until the comparison on real tasks (`docs/plans/code_mode/04_qualita_ab.md`); after it, on for every route and
switchable off (the user's answer):
- **in the page:** the inference settings, «Chain tools in a script (Code Mode)», saved as `code_mode` with the other settings of a preset;
- **for a session:** `--code-mode`.

A conversation keeps the choice it started with.

Tests: `tests/test_code_mode.py`.

# Code Mode

With Code Mode on, the model has one more tool, `run_script(code)`: a short Python script that chains the conversation's tools. The
intermediate results stay inside the script and only its result comes back, so a chain of calls costs one turn and its pages, files and
lists never fill the context. The plan, the measurements and the open questions are in `docs/plans/code_mode/`.

## How a script runs

- **Process:** its own (`tadamoo/scripting`, through the personal skills' runner and protocol, `tadamoo/personal_skills/runner.py`),
  in the workspace, inside a job that ends with it, with Stop and with its `timeout` when one is given.
- **Tools as functions:** every tool of the conversation, generated from the registry at each run: `read_file(path=...)`,
  `search_web(query=...)`, an MCP server's tools, memories, skills, plans.
  - A refused or failed call raises `ToolError`.
  - `call(name, **arguments)` reaches any tool by name.
  - `tools_list(query)` lists the functions with their signatures.
  - `result(value)` is what comes back; without it, what the script printed.
- **Every call goes through the agent's own gate** (`AgentLoop.call_from_script`), at the permission level of the conversation that runs
  the script: arguments, Rule of Two, hooks, mods, permissions, one checkpoint for the whole script, audit.
  - Nothing is added to the model's messages.
  - The calls are shown under the script's card (`tool_start` and `tool_end` with `parent`).
  - A call is not taken for a loop.
- **What the script may not do by itself:** write files, open connections or start programs. An audit hook refuses them, so every
  effect goes through a tool. It is containment, not isolation, as for `run_code`.
- **Outside content:** a result that carries content from outside (a web page) comes back fenced as data, and the conversation counts
  as having read it, as after a direct read.
- **What is kept:** the code of every run in `.tadamoo/run/<id>/code.py`, and an audit record `script_run` with the hash and a preview of
  the code, the number of calls, the seconds and the size of the result.

`tool_help(name)` gives any tool's description, JSON schema and Python signature.

## Switch

Off by default, until the comparison on real tasks (`docs/plans/code_mode/04_qualita_ab.md`) shows it does at least as well:
- **in the page:** the inference settings, «Chain tools in a script (Code Mode)», saved as `code_mode` with the other settings of a preset;
- **for a session:** `--code-mode`.

A conversation keeps the choice it started with.

Tests: `tests/test_code_mode.py`.

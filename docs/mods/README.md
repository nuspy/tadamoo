# Mods

A mod is a folder with `.claude-plugin/plugin.json`, `hooks/hooks.json` (`{"modules": ["./register.ts"]}`) and one hooks module that exports `register(on, options)`, as in
Claude Code. A hook is `($, e, next)`: `on(event, matcher?, hook)`, `.catch(handler)` for a guard, `next(e)` to run what is beneath, a call on `$` (`$.fs.read(...)`) is an event of that
name that other hooks may stand on. The aim is to run the mods of Claude Code unchanged. What is not implemented is reported for each mod as partly compatible (`compat.py`), and every
capability that is implemented behaves as in Claude Code.

## Where things are (`tadamoo/mods/`)

| file | what it does |
|---|---|
| `hostjs/host.mjs` | the host: one Node process for a conversation (and one for the server). It keeps the hooks of every loaded mod in one chain, in the order the mods are given (the first is the outermost), and runs it. The last link of every event and call is a request to Python. Also the state (`atom`, `read`, `update`), the panes and the drawing of trees. |
| `host.py` | `ModHost`: starts the host with Node's permission model on (it reads only the folders of the mods, builds and its own, and starts no process), `load`, `emit`, `press`, `draw`. Both sides may ask while the other waits. |
| `transpile.py` | bundles a mod with esbuild (`addons/esbuild`) into one file: TypeScript, JSX against `h` and `Fragment`, `./x.js` for `x.ts`, files that import each other; a mod that imports a file outside its folder is refused. |
| `bridge.py` | `ModBridge`: the mods of one conversation seen from it. `tool_call`, `tool_check`, `submit` (`prompt.submit`), `compose` (`prompt.compose`), `turn_start`, `turn_complete`, `run_command`, and the calls on `$` that are answered. |
| `tools.py` | the tools as the mods know them: `shell_command` is `PowerShell` on Windows (`Bash` elsewhere), `read_file` is `Read`, `write_file` is `Write`, every `edit_file` is `Edit` with its file. Other tools keep their own name and arguments. |
| `registry.py` | the mods installed (`userdata/mods/<id>`), the program's on/off, and what a plan, a conversation or a skill turns on or off (each keeps only what differs). |
| `installer.py` | install from a folder or from a repository (`owner/repo`, a git address) with a `.claude-plugin/marketplace.json`; update replaces the copy and keeps its data; remove. |
| `compat.py` | reads a mod's source and says how much of it runs here (`full`, `partial`, `none`, and the names that are not answered). |
| `updates.py` | once a day: what changed in Claude Code's declaration of the mod API (new and gone names) and which installed mods have a newer commit. It only says. |
| `make.py` | `make_mod` and `turn_on_mod`: the model writes or changes a mod at its highest thinking level, it is built and loaded once to check it, and it is left off until the person says yes. |
| `selftest.py` | a small mod that tries every call and event `compat.py` lists: `python -m tadamoo.mods selftest`. |

## How a mod meets a conversation

- The server writes `history/<id>/mods.json` (the mods that conversation has on) and starts the process with `--mods`; a change is told to the running process (`{"cmd": "mods"}`) and the
  host loads the mods again.
- `tool.call`: the loop's checks come first (Rule of Two, hooks of the person, validation); the chain then ends at the loop's own permission, checkpoint, execution and audit. A mod may
  refuse (`{deny}`), rewrite the arguments (a rewrite is validated again) or answer by itself (the tool does not run). `tool.check` may tighten the permission (`deny`, `ask`).
- `prompt.submit` may rewrite the text, add context blocks, or drop the prompt (`mod_dropped`); `prompt.compose` the sections of the system prompt; `session.start`, `session.end`,
  `turn.start`, `turn.complete` are told, and so are `skill.start` and `skill.end` (a personal skill runs in the conversation) and `plan.start` (it created or started a plan), a contract of the program's own; a command a mod registers runs its `command.run` hook.
- A call on `$` goes to Python with the rules of the tools: files only inside the workspace (read), the mod's own folder (read) and its data folder; a write to the workspace and a
  command and a page fetch go through the agent's own tools (`write_file`, `shell_command`, `browse_url`), so the permission of the conversation decides; the model answers with the
  profile of the conversation; what a mod keeps is in `userdata/mods/.data/<id>/`.
- What a mod draws (a pane it opened, the band above the prompt) is sent as a tree of `{component, props, children}` (`mod_tree`); the page and the Android app draw it with their own
  elements, as text, and send back a press with the key of its handler (`POST /api/agent/sessions/<id>/mod-press`). Status, toasts and the mod's lines for the person are `mod_ui`
  and `mod_line` events.
- A mod is a plugin: a hook that throws is skipped and the chain goes on, unless its `.catch` answers; the person is told in one line.

## On and off

The program keeps whether a mod is on (a mod installed is on). A plan, a conversation and a skill each keep only what differs (`{mod id: true|false}`, `null` follows the level above); a
skill's applies while it runs. `GET`/`POST /api/mods`, `/api/mods/<id>`, `/api/mods/for/<session|plan|skill>/<id>` (`serve/mods_api.py`); the Mods tab of Connectors uses them, with
install, search, how much of each runs here, remove and the update notice (`/api/mods/install`, `/search`, `/<id>/remove`, `/<id>/report`, `/updates`).

## Limits

- The context a mod runs in is not a wall: a mod that breaks out finds a Node with no files and no processes, but the network is open. What a mod does with files, processes and the
  network goes through Python.
- Not answered yet: the events `tool.register`, `agent.*`, `prompt.context`, `prompt.section`, `session.identity`, `telemetry.*`, `classic.*` (the settings hooks), `ui.focus`,
  `ui.scroll`, `turn.step`; the calls `env.set`, `vcs.*`, `http.fetch` other than a plain GET, `process.spawn`; `Client` and HTML drawn by a mod (on Android, in a WebView);
  `plan.*` other than `plan.start`; mods in the model-only Chat (it has no process); a mod's own `userConfig` screen.

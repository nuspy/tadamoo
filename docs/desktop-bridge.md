# The bridge to the person's desktop

TaDaMoo's server can run as a Windows service (the supervisor starts it before anyone signs in). A service runs in session 0, apart from
the person's desktop: a browser page it opens, a program it starts, a picture of the screen it takes reach nobody. The desktop helper
does those things in the person's own session, for the server.

## The pieces

- `tadamoo/desktop/helper.py`: the helper. A scheduled task, **TaDaMoo Desktop Helper**, starts it at the person's logon, in their
  session, without elevation, and starts it again a minute after it ends badly. One helper per user: a second one finds the pipe taken
  and ends.
- `tadamoo/desktop/bridge.py`: the server's side. `call(op, args)` answers the helper's result, or says that the desktop is not reachable
  (nobody signed in, or the helper is not running) and what starts it.
- The pipe is `\\.\pipe\tadamoo-desktop-<user>`. It opens only with the key the helper writes at each start in the user's data folder
  (`desktop-helper.key`, next to `desktop-helper.json` with its process and session); both sides prove they hold it. The helper's log is
  `logs\desktop-helper.log` in the same folder.

## What the helper does

A closed list; anything else is refused. What may be done at all is decided by the server's permissions before it asks.

- `open_url`: an http, https or mailto address, in the person's default browser.
- `open_path`: an existing file or folder, with its own program.
- `run_visible`: a program with its window; its exit code when asked to wait (at most an hour).
- `computer` and `computer_facts`: the computer tools' primitives (screens, pictures, windows, accessibility tree, pointer, keyboard,
  clipboard), done by the backend the helper picks in the person's session (the same choice: agent-desktop when installed, else Windows' own).

## Who uses it

- The computer tools: in session 0 `pick_backend` gives `BridgeBackend`, which does every primitive through the helper.
- The agent's `open_on_desktop` tool: an address or a file opened on the person's screen (a sign-in page a server printed).
- The providers' device sign-in (`llmswitch/oauth.py`) opens its page through `tadamoo.desktop.open_url`.

`TADAMOO_DESKTOP_BRIDGE=1` makes a process use the bridge outside session 0 too, `0` never (tests).

## Installing it

The setup registers the task for the account that runs it (step «Bridge to the desktop»), and so does
`tools/windows/supervisor/Install-Supervisor.ps1`. By hand: `python -m tadamoo.desktop.helper --register` (`--no-start` registers without
starting it now); `--unregister` removes it.

A server that opens a browser page by itself from session 0 (some MCP servers do, for their own sign-in) still opens nothing: the page
address it prints can be opened with `open_on_desktop`.

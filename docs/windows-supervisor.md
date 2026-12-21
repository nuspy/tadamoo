# The TaDaMoo supervisor (Windows)

`tools/windows/supervisor` builds `TaDaMooSupervisor.exe`, the Windows service `TaDaMooSupervisor` (shown as "TaDaMoo Supervisor"): it starts with the system, before
anyone logs in, runs the server, starts it again when it falls, and takes commands from the person's own programs without administrator rights.
`tools/windows/tray` builds `TaDaMooTray.exe`, the one TaDaMoo icon in the tray, which talks to it.

## What it does

- **Runs the launcher.** `Avvia-TaDaMoo.ps1 -PerApp -Standby`, with `TADAMOO_SUPERVISED=1`, in a job of its own (`TaDaMooLauncher`): ending the job ends the launcher,
  the server and the engine together. The launcher keeps handling its two codes, 75 (the Loader chose another model) and 76 (a restart asked of the server).
- **Exit codes:**
  - exit 0, the server's own shutdown: stays stopped until Start;
  - any other code: started again after 2, 5, 10, 30, then 60 seconds; after ten minutes up, the count starts again.
- **Stop:** the model is unloaded first (`/api/control/unload` with the control token), then the job ends. The server stays stopped until Start
  or the next start of the supervisor, that is the next boot.
- **Autostart off:** at the supervisor's start the server is not started. The choice is kept in `%APPDATA%\TaDaMoo\supervisor.json`.
- **Health:** `/health` is read every 15 s for the status; a server that does not answer is reported, not killed.
- **Log:** `%APPDATA%\TaDaMoo\supervisor\supervisor.log`; the server's own output goes to `service\service-out.log`, as before.

## Commands

On the named pipe `\\.\pipe\tadamoo-supervisor`, one JSON line each way, open to the account the service runs as and to SYSTEM; each call
is served on its own thread:

```
TaDaMooSupervisor.exe status | start | stop | restart | autostart on|off
```

`--console` runs it in a console for a test; `--service` is how the service manager starts it.

## The elevated helper

The service runs with the full rights of its account, and no UAC prompt stands between it and a program it starts. On the same pipe:

- `{"cmd": "run", "argv": [...]}` (or `"exe"` and `"args"` as a raw command line), with `cwd`, `env`, `timeout_s`, `stdin`, `max_output` and `id`:
  the program runs elevated; the answer has `exit_code`, `stdout`, `stderr`, `timed_out`, `cancelled`, `truncated` and `seconds`;
- `{"cmd": "cancel", "id": ...}` ends that run.

`tadamoo/elevated.py` is the Python side. At the `admin` level of code (Settings > Wallet, `tadamoo/exec_level.py`), when the process that
runs the tool is not elevated (the server started as a normal program, the `tadamoo` terminal), `shell_command` and `run_code` hand the
command to the helper. A server the service started is elevated already and runs it itself. Without the supervisor nothing changes.

## The tray icon

`TaDaMooTray.exe` starts at the person's login (the user's Run key, written by the icon itself) and runs the voice service, which needs the
person's session. Its menu:

- the state (on, starting, fell, off), the loaded model and the primary provider; **Open TaDaMoo** (the window, `TaDaMoo.exe`);
- **Turn on**, **Turn off**, **Restart**, **Start with the PC** (the supervisor's commands);
- **Local model:** load the Machine Default, or one of the ready models, and make it the primary provider; unload the models and stop the
  engines, going back to the cloud provider that was primary before (kept in `tray.json`);
- **Primary provider:** the local engine or any provider of Models > Providers;
- **Speech recognition (STT):** the models of the catalog (Cohere Transcribe 2 in its two weights, Whisper in its sizes); the choice is written to `voice.json`, the file the window writes too;
- the voice service's state and **Restart the voice service STT**: it unloads and loads the speech recognition alone, with the model `voice.json` holds, and leaves the rest of the service as it is (the voice of the personality only lives while the server runs, so it is not restarted from here); **Close the icon** (TaDaMoo stays on).

Every command but Turn off starts TaDaMoo first when it is off. With a cloud primary and a local model loaded, a window asks once whether to
unload it and stop the engine. A fall of the server shows a balloon.

While the icon runs, the window (`TaDaMoo.exe`) has no icon of its own and no voice service, and closing it closes only the window. With
the supervisor installed, the window asks it to start a server that is off instead of starting one itself, and its Turn off goes through it.

## Install

Once, from an elevated PowerShell, with TaDaMoo closed (the service starts the server):

```
tools\windows\supervisor\Install-Supervisor.ps1
```

It builds both programs, deletes the old `TaDaMoo` service (NSSM, or the supervisor under its old name) when there is one, creates the
`TaDaMooSupervisor` service under the person's own account (Windows asks its password once) or points an existing one at the new build,
starts it and starts the icon with the person's normal rights.

Tests: `tests/test_supervisor.py`, the exe in console mode with a stand-in server, the helper's runs and the `admin` level through it.

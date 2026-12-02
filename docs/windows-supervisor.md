# The TaDaMoo supervisor (Windows)

`tools/windows/supervisor` builds `TaDaMooSupervisor.exe`, the Windows service that takes NSSM's place: it starts with the system, before
anyone logs in, runs the server, starts it again when it falls, and takes commands from the person's own programs without administrator rights.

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

On the named pipe `\\.\pipe\tadamoo-supervisor`, one JSON line each way, open to the account the service runs as and to SYSTEM:

```
TaDaMooSupervisor.exe status | start | stop | restart | autostart on|off
```

`--console` runs it in a console for a test; `--service` is how the service manager starts it.

## Settings (`supervisor.json`)

`autostart` (true), `root` (the folder of `Avvia-TaDaMoo.ps1`, found from the exe when empty), `exe` and `args` (the command, the launcher by
default) and `port` (7232).

## Install in place of NSSM

Once, from an elevated PowerShell (the account and password of the existing `TaDaMoo` service stay as they are):

```
dotnet build -c Release -o bin\out tools\windows\supervisor
Stop-Service TaDaMoo
sc.exe config TaDaMoo binPath= "\"E:\Projects\basalt\tools\windows\supervisor\bin\out\TaDaMooSupervisor.exe\" --service"
Start-Service TaDaMoo
```

Tests: `tests/test_supervisor.py`, the exe in console mode with a stand-in server.

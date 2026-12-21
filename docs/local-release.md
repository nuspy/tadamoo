# Local release

A **local release** is the build of every day: it is made from the harness's own copy of the sources (`E:\Projects\basalt-autodevelop`) and puts the new version in use on this PC. A
**full release** is another thing: it is made only from the development repository (`E:\Projects\basalt`) and is what is published. A local release never touches the development
repository beyond the commit the person asks for, and the copy never pushes. **Nothing is pushed to GitHub by a local release**: commits reach GitHub only with a full release.

    .\Local-Release.ps1 -Plan                                   # says what it would do, does nothing
    .\Local-Release.ps1 -Commit serve\a.py,docs\b.md -Message "area: what it does"
    python -m tadamoo.local_release run                         # the same, from a terminal

## What it does

It stops at the first step that fails, and says which.

1. **Commit.** The paths named, in the development repository, with the message given; never "everything", because other sessions may have work in progress there. What is changed
   and not named is listed as *left out*: only commits enter a build.
2. **Send.** `sync` brings master into the tip of the copy's chain (`docs/architecture/self-evolution/git-and-update.md`). A conflict stops the release and names the files; Lessons >
   «Porta il mio master nella copia» resolves it.
3. **Look.** The files changed since the last local release (`self/local_release.json` in the user data) say which components are rebuilt:

   | Changed | What happens |
   |---|---|
   | `src/`, `include/`, `CMakeLists.txt`, `cmake/` (the engine) | built in the copy's `build-win` (`tools/windows/Build-Engine.ps1`), its CPU tests run |
   | `tools/windows/tray/`, `tools/windows/desktop/` | built into folders not in use |
   | Python, pages, `voice/` | nothing to build: the program is restarted |
   | `tools/windows/supervisor/`, `mobile/`, `tools/windows/setup/` | only reported: the supervisor needs an administrator, the app is installed on the phone, the setup runs once |

4. **Try.** The new version starts on another port, with a data folder of its own and no model, and must answer `/health`. If it does not, nothing is stopped.
5. **Install.** A model being loaded holds the release before anything happens. Then TaDaMoo is stopped (the server, the engine with it, the voice service), the new engine programs go
   into `bin` with the old ones kept in `bin.prev`, and TaDaMoo is started. If it does not answer, the old programs are put back and started.
6. **The apps.** The tray and the desktop app are swapped only where they already run from the copy; `-MoveApps` moves them there (and points the tray's start at login to the copy).

The first local release is measured from the commit the copy's engine was built from, written in `self/local_release.json`.

## What it does not do

The supervisor service is never replaced (it needs an administrator and is outside the version, see `docs/architecture/self-evolution/security.md`). The Android app is built apart
(`flutter build apk`, after `python mobile/tool/fetch_transcribe_cpp.py`). A new setup program is built with `dotnet build tools/windows/setup`.

Tests: `tests/test_local_release.py`.

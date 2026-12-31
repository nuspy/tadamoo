"""The studies of TaDaMoo's own limits, run by the server (tadamoo/selfstudy.py): one at a time for a limit, each in a thread of its own, so the
conversation that asked for a development goes on while the author and the judge work. Where a study is, and the proposal it left, are files in
the folder `self/proposals` of the user data; the person reads the proposal in Settings > Memories > Lessons and accepts or refuses it.
Accepting records their yes. Where the self-development copy is set up (tadamoo/selfgit.py), the accepted change is then put in its chain:
a branch of the copy with the proposal's tests run there. The copy follows the person's master when they ask: where git cannot join a file,
a model joins it (tadamoo/selfmerge.py) and the places it is not sure of wait for the person's choice.

A change that is in the chain is then put in use: a local release (tadamoo/local_release.py) starts when no conversation is at work, the program starts again with the new code,
and the conversations that met the limit are told and go on. A version that does not start is taken back, and that is told too."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from tadamoo import selfgit, selflimits, selfmerge, selfstudy
from tadamoo.local_release import RESULT

INSTALL = "install.json"                    # where an accepted proposal stands in the copy: installing, installed, failed, reverted
SYNC = "sync.json"                          # where bringing the person's master into the copy stands: syncing, joining, asking, merged, current, failed
RELEASE_MAX_S = 7200.0                                         # an engine built from nothing and its tests take less
SYNC_BUSY = ("syncing", "joining", "finishing")

log = logging.getLogger("tadamoo.selfstudy")


class Studies:
    def __init__(self, self_dir: "str | Path", client_for: Callable[[str], Any], names: Optional[Callable[[str], str]] = None, root: Optional[Path] = None,
                 connectors: Optional[Callable[[str], str]] = None) -> None:
        self.dir, self.client_for, self.names, self.root = Path(self_dir), client_for, names or (lambda function: ""), root or selfstudy.ROOT
        self.connectors = connectors                              # the author's search among the connectors: a connector is preferred to a change of code
        self._lock = threading.Lock()
        self._running: Dict[str, threading.Event] = {}            # the limit -> its stop flag
        self._git = threading.Lock()                              # one change of the copy at a time
        self.run_tests = None                                     # how the proposal's tests run in the copy (default: pytest there)
        self.release: Optional[Callable[[], Dict[str, Any]]] = None   # starts a local release; the server sets it. None: an accepted change waits in the chain for the person's own release
        self.deliver: Optional[Callable[..., Any]] = None         # (conversation, text, provenance, run_id): a message to a conversation; the server sets it
        self.idle: Callable[[], bool] = lambda: True              # no conversation is at work: a release stops the program
        self.wait_s = 3.0
        self._syncing = False                                     # the person's master is being brought into the copy

    def _limits(self) -> selflimits.Limits:
        return selflimits.Limits(self.dir)

    def start(self, key: str, notes: str = "") -> Dict[str, Any]:
        """Starts the study of a limit whose development the person asked for; one that is already running is left as it is. `notes`: the person read
        the proposal and says how to rework it; the author gets their words and that proposal. KeyError: no such limit."""
        row = next((r for r in self._limits().rows() if r["key"] == key), None)
        if row is None:
            raise KeyError(key)
        with self._lock:
            if key in self._running:
                return selfstudy.read_status(self.dir, key) or {"key": key, "state": "running"}
            stop = self._running[key] = threading.Event()
        if row["state"] not in selflimits.DEVELOPING:
            self._limits().decide(key, "study")
        earlier = selfstudy.load(self.dir, key) if notes.strip() else None
        status = selfstudy.write_status(self.dir, key, "running", step=0, note="")
        threading.Thread(target=self._run, args=(row, stop, notes.strip() if earlier else "", earlier), name="self-study", daemon=True).start()
        return status

    def stop(self, key: str) -> None:
        with self._lock:
            flag = self._running.get(key)
        if flag is not None:
            flag.set()

    def _run(self, row: Dict[str, Any], stop: threading.Event, notes: str = "", earlier: Optional[Dict[str, Any]] = None) -> None:
        key = row["key"]

        def step(s: Dict[str, Any]) -> None:
            selfstudy.write_status(self.dir, key, "running", step=s.get("n", 0), note=str(s.get("tool") or ""))
        try:
            result = selfstudy.study(row, self.client_for("self_author"), self.client_for("self_judge"), root=self.root, on_step=step, cancel=stop.is_set,
                                     trial_dir=selfstudy.folder_of(self.dir, key) / "changed-files", rework=selfstudy.rework_notes(notes, earlier) if notes and earlier else "",
                                     connectors=self.connectors)
            result["models"] = {"author": self.names("self_author"), "judge": self.names("self_judge")}
            if notes and earlier:
                result["reworked"] = notes[:selfstudy.REWORK_CHARS]         # the person's words this proposal answers
            selfstudy.save(self.dir, result)
            selfstudy.write_status(self.dir, key, "ready")      # before the state: who sees "proposed" finds the study ended
            self._limits().decide(key, "proposed")
        except selfstudy.StudyError as exc:
            selfstudy.write_status(self.dir, key, "stopped" if stop.is_set() else "failed", error=str(exc)[:500])
        except Exception as exc:                                # a model that does not answer, a file that cannot be written: said, and the limit stays in study
            log.info("self study of %s failed: %s", key, type(exc).__name__)
            selfstudy.write_status(self.dir, key, "failed", error=f"{type(exc).__name__}: {exc}"[:500])
        finally:
            with self._lock:
                self._running.pop(key, None)

    def rows(self) -> list:
        """The person's list with, for each limit, where its study is and what its proposal says in short."""
        out = []
        for row in self._limits().rows():
            status = selfstudy.read_status(self.dir, row["key"])
            with self._lock:
                alive = row["key"] in self._running
            if status is not None and status.get("state") == "running" and not alive:
                status = {**status, "state": "failed", "error": "the study was interrupted (the server restarted)"}
            found = selfstudy.load(self.dir, row["key"]) if row["state"] in ("proposed", "accepted") or (status or {}).get("state") == "ready" else None
            short = None
            if found is not None:
                p, c, j = found["proposal"], found.get("checks") or {}, found.get("judge") or {}
                short = {"title": p.get("title", ""), "files": [x["path"] for x in p.get("changes") or []], "added": c.get("added", 0), "removed": c.get("removed", 0),
                         "risk_class": c.get("risk_class", 1), "verdict": j.get("verdict", ""), "tests": (c.get("tests") or {}).get("summary", ""),
                         "tests_passed": bool((c.get("tests") or {}).get("passed")), "at": found.get("at")}
            out.append({**row, "study": status, "proposal": short, "install": self.install_of(row["key"]) if found is not None else None})
        return out

    def changes_between(self, start: float, end: float, language: str = "en") -> list:
        """What changed in TaDaMoo's own code in that time, said in the first person for the diary."""
        said = {"installed": ("I changed my own code: {0}.", "Ho cambiato il mio codice: {0}."), "reverted": ("I took a change of my own code back out: {0}.", "Ho tolto una modifica al mio codice: {0}.")}
        out = []
        for row in self._limits().rows():
            now, found = self.install_of(row["key"]) or {}, selfstudy.load(self.dir, row["key"])
            if now.get("state") in said and start <= float(now.get("at") or 0) < end:
                out.append(said[now["state"]][language == "it"].format(((found or {}).get("proposal") or {}).get("title") or row.get("what") or row["key"]))
        return out

    # -- the accepted change in the self-development copy ----------------------------------------------------

    def copy_ready(self) -> bool:
        """Whether the self-development copy is set up and there: an accepted change can be put in its chain."""
        copy = selfgit.Copy.configured(self.dir)
        return copy is not None and copy.exists()

    def install_of(self, key: str) -> Optional[Dict[str, Any]]:
        try:
            value = json.loads((selfstudy.folder_of(self.dir, key) / INSTALL).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def _note_install(self, key: str, **what: Any) -> None:
        selfstudy._put(selfstudy.folder_of(self.dir, key) / INSTALL, json.dumps({"key": key, "at": time.time(), **what}, ensure_ascii=False))

    def install(self, key: str) -> Optional[Dict[str, Any]]:
        """Puts the accepted proposal in the chain of the copy, in a thread of its own; None when the copy is not set up."""
        copy = selfgit.Copy.configured(self.dir)
        found = selfstudy.load(self.dir, key)
        if copy is None or found is None or not found["proposal"].get("changes"):
            return None
        self._note_install(key, state="installing")

        def work() -> None:
            try:
                diff = (selfstudy.folder_of(self.dir, key) / selfstudy.PATCH).read_text(encoding="utf-8")
                models = found.get("models") or {}
                with self._git:
                    done = copy.apply({**found["proposal"], "limit": key}, diff, self.run_tests,
                                      {"Self-Author": str(models.get("author") or ""), "Self-Judge": f"{models.get('judge') or ''} ({(found.get('judge') or {}).get('verdict') or 'no verdict'})"})
                self._note_install(key, **done)
                self._release_after(key, done)
            except Exception as exc:                            # git missing, the copy gone, a file that cannot be read: said, nothing half done is kept
                log.info("self install of %s failed: %s", key, type(exc).__name__)
                self._note_install(key, state="failed", reason=f"{type(exc).__name__}: {exc}"[:500])
        threading.Thread(target=work, name="self-install", daemon=True).start()
        return self.install_of(key)

    def _release_after(self, key: str, done: Dict[str, Any]) -> None:
        """The person's yes to a change is a yes to having it in use: once it is in the chain and its tests passed, a local release is started with the new code, as soon as no
        conversation is at work. What came of it is told to the conversations that met the limit (`follow`)."""
        if self.release is None or done.get("state") not in ("installed", "reverted"):
            return
        if not self.idle():
            self._note_install(key, **{**done, "release": {"state": "waiting", "at": time.time()}})
            while not self.idle():
                time.sleep(self.wait_s)
        at = time.time()
        try:
            started = {"at": at, **self.release()}
        except Exception as exc:                                    # the release did not start: the change stays in the chain, and it is said
            started = {"state": "failed", "at": at, "reason": f"{type(exc).__name__}: {exc}"[:300]}
        self._note_install(key, **{**done, "release": started})
        if started["state"] == "started":
            self._follow(key)

    def after_start(self) -> None:
        """When the server starts: the releases the last one began, or was waiting to begin, are followed to their end."""
        for row in self._limits().rows():
            inst = self.install_of(row["key"]) or {}
            state = (inst.get("release") or {}).get("state")
            if state == "started":
                _thread(lambda k=row["key"]: self._follow(k))
            elif state == "waiting":
                _thread(lambda k=row["key"], i=inst: self._release_after(k, {n: v for n, v in i.items() if n not in ("key", "at", "release")}))

    def _follow(self, key: str) -> None:
        """Waits for the end of the release this change is in, writes it down and tells the conversations. The release stops this server on its way: the next one goes on from here."""
        inst = self.install_of(key) or {}
        begun = inst["release"].get("at") or 0
        end = None
        while end is None:
            try:
                found = json.loads((self.dir / RESULT).read_text(encoding="utf-8"))
                end = found if found.get("at", 0) >= begun else None
            except (OSError, ValueError):
                pass
            if end is None:
                if time.time() - begun > RELEASE_MAX_S:
                    end = {"state": "failed", "reason": "the release did not say how it ended: see release.log", "at": time.time()}
                else:
                    time.sleep(self.wait_s)
        taken_back = inst.get("id") in (end.get("reverted") or [])
        now = {n: v for n, v in inst.items() if n not in ("key", "at")}
        self._note_install(key, **{**now, "release": end, **({"state": "failed", "reason": end.get("reason", "")} if taken_back else {})})
        self._tell(key, inst.get("state") == "reverted", end)

    def _tell(self, key: str, was_revert: bool, end: Dict[str, Any]) -> None:
        """The conversations that met this limit go on: the change is in use, or it is not and the version of before is."""
        row = next((r for r in self._limits().rows() if r["key"] == key), None)
        if row is None or self.deliver is None:
            return
        proposal = (selfstudy.load(self.dir, key) or {}).get("proposal") or {}
        title, good = proposal.get("title") or row.get("what") or key, end.get("state") == "done"
        waiting: Dict[str, List[str]] = {}
        for w in row["waiting"]:
            waiting.setdefault(w["session"], []).append(w["request"])
        for session in dict.fromkeys([*row["sessions"], *waiting]):
            if not session:
                continue
            if good and was_revert:
                text = f"The change of TaDaMoo «{title}» was taken back as the person asked, and the program was started again without it. Tell them in one sentence."
            elif good:
                text = (f"The change of TaDaMoo the person accepted, «{title}», is in use now: its tests passed and the program was started again with it. "
                        "Tell the person in one or two sentences what TaDaMoo can do now that it could not before.")
                if waiting.get(session):
                    text += " Then do what they had left waiting for it: " + " / ".join(waiting[session])
            else:
                text = (f"The new version of TaDaMoo with the change «{title}» could not be put in use ({end.get('reason') or 'no reason was given'}), and the version of before is "
                        "running. Tell the person in one or two sentences, and do not try to change TaDaMoo by yourself.")
            try:
                self.deliver(session, text, "harness", f"release:{key}:{int(end.get('at') or 0)}")
            except Exception as exc:                               # the conversation was deleted: the list still says how it went
                log.info("the end of the release was not told to %s: %s", session, type(exc).__name__)
        if good and not was_revert and row["waiting"]:
            self._limits().served(key)

    def revert(self, key: str) -> Dict[str, Any]:
        """Takes the change of this limit back out of the chain, with a new commit."""
        copy, now = selfgit.Copy.configured(self.dir), self.install_of(key) or {}
        if copy is None or now.get("state") != "installed":
            raise KeyError(key)
        with self._git:
            done = copy.revert(str(now.get("id") or ""))
        if done["state"] == "reverted":
            out = {"state": "reverted", "branch": done["branch"], "commit": done["commit"], "id": now.get("id")}
            self._note_install(key, **out)
            _thread(lambda: self._release_after(key, out))
        else:
            self._note_install(key, **{**now, "revert_failed": done.get("reason", "")})
        return self.install_of(key) or {}

    # -- the copy follows the person's master ---------------------------------------------------------------

    def sync_state(self) -> Dict[str, Any]:
        try:
            value = json.loads((self.dir / SYNC).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def _note_sync(self, **what: Any) -> None:
        selfstudy._put(self.dir / SYNC, json.dumps({"at": time.time(), **what}, ensure_ascii=False))

    def _in_thread(self, work: Callable[[], None]) -> None:
        def run() -> None:
            try:
                with self._git:
                    work()
            except Exception as exc:                            # git missing, the copy gone, the model silent: said, and the copy is as it was
                log.info("self sync failed: %s", type(exc).__name__)
                self._note_sync(state="failed", reason=f"{type(exc).__name__}: {exc}"[:500])
            finally:
                self._syncing = False
        self._syncing = True
        threading.Thread(target=run, name="self-sync", daemon=True).start()

    def _finish(self, copy: Any, conflicts: Any, files: Any, choices: Dict[str, Any], master: str) -> None:
        by_path = {f["path"]: f for f in files}
        contents = {c["path"]: selfmerge.content(c, by_path[c["path"]], choices.get(c["path"]) or {}) for c in conflicts}
        who = (self.names("self_author") or "a model") + (" and the person's choices" if choices else "")
        self._note_sync(state="finishing", master=master)
        done = copy.resolve(contents, self.run_tests, who)
        self._note_sync(**done, joined=[{"path": f["path"], "places": len(f["places"]), "asked": len(selfmerge.open_places(f))} for f in files])

    def sync(self, language: str = "") -> Optional[Dict[str, Any]]:
        """Brings the person's master into the chain of the copy, in a thread of its own; None when the copy is not set up. Where git cannot join
        a file, the author model joins it; if it is sure of every place the merge is finished (the chain's tests run first), otherwise the places
        wait for the person (`sync_answer`)."""
        copy = selfgit.Copy.configured(self.dir)
        if copy is None or not copy.exists():
            return None
        if self._syncing:
            return self.sync_state()
        self._note_sync(state="syncing")

        def work() -> None:
            done = copy.sync()
            if done["state"] != "conflict":
                self._note_sync(**done)
                return
            self._note_sync(state="joining", master=done["master"], paths=done["files"])
            conflicts = copy.conflicts()
            client = self.client_for("self_author")
            files = [selfmerge.join_file(c, client, language) for c in conflicts]
            if any(selfmerge.open_places(f) for f in files):
                self._note_sync(state="asking", master=done["master"], files=files)
            else:
                self._finish(copy, conflicts, files, {}, done["master"])
        self._in_thread(work)
        return self.sync_state()

    def sync_answer(self, choices: Dict[str, Any]) -> Dict[str, Any]:
        """The person's choices for the places the model was not sure of ({path: {place: joined, chain or master}}): the merge is finished with
        them. KeyError: nothing is waiting for an answer."""
        now, copy = self.sync_state(), selfgit.Copy.configured(self.dir)
        if now.get("state") != "asking" or copy is None or self._syncing:
            raise KeyError("sync")
        if not isinstance(choices, dict) or any(not isinstance(v, dict) for v in choices.values()):
            raise ValueError("choices: for each file, the choice of each place")
        files = now.get("files") or []
        for f in files:                                        # every place that waits has its choice, before anything is started
            missing = [n for n in selfmerge.open_places(f) if (choices.get(f["path"]) or {}).get(str(n)) not in (selfmerge.CHOICES[1:] if f.get("whole") else selfmerge.CHOICES)]
            if missing:
                raise ValueError(f"{f['path']}: no choice for place {missing[0]}")

        def work() -> None:
            conflicts = copy.conflicts()
            by_path = {f["path"]: f for f in files}
            if [c["path"] for c in conflicts] != [f["path"] for f in files] or not all(selfmerge.still(c, by_path[c["path"]]) for c in conflicts):
                self._note_sync(state="failed", reason="master or the chain changed since the places were read: bring master in again")
                return
            self._finish(copy, conflicts, files, choices, str(now.get("master") or ""))
        self._note_sync(state="finishing", master=str(now.get("master") or ""))      # said before the thread starts: the page that asked reads it and keeps watching
        self._in_thread(work)
        return self.sync_state()

    def proposal(self, key: str) -> Dict[str, Any]:
        found = selfstudy.load(self.dir, key)
        if found is None:
            raise KeyError(key)
        return found

    def decide(self, key: str, decision: str) -> None:
        """The person's answer to a proposal: `accept` records their yes and, where the copy is set up, puts the change in its chain; `refuse`
        puts the limit on their list as if they had chosen the other way; `revert` takes an installed change back out of the chain."""
        if decision not in ("accept", "refuse", "revert"):
            raise ValueError("decision: accept, refuse or revert")
        if selfstudy.load(self.dir, key) is None:
            raise KeyError(key)
        if decision == "revert":
            self.revert(key)
            return
        self._limits().decide(key, "accepted" if decision == "accept" else "other")
        if decision == "accept":
            self.install(key)


def _thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="self-release", daemon=True).start()


def start_local_release(self_dir: "str | Path") -> Dict[str, Any]:
    """Starts the local release (tadamoo/local_release.py) in a process that does not depend on this server, because the release stops it and starts it again. It runs
    from the person's repository, with the copy the changes are in, and stops at the first step that fails; where it stands is `local_release.json` of the self folder."""
    copy = selfgit.Copy.configured(self_dir)
    if copy is None:
        raise RuntimeError("the self-development copy is not set up")
    python = Path(copy.origin) / ".venv" / "Scripts" / "python.exe"
    command = [str(python) if python.is_file() else sys.executable, "-m", "tadamoo.local_release", "run", "--self-dir", str(self_dir)]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    log_file = Path(self_dir) / "release.log"
    with open(log_file, "ab") as log_out:
        process = subprocess.Popen(command, cwd=str(copy.origin), stdin=subprocess.DEVNULL, stdout=log_out, stderr=log_out, creationflags=flags if os.name == "nt" else 0,
                                   start_new_session=os.name != "nt")
    return {"state": "started", "pid": process.pid, "at": time.time(), "log": str(log_file)}

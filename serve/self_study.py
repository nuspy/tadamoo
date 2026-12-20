"""The studies of TaDaMoo's own limits, run by the server (tadamoo/selfstudy.py): one at a time for a limit, each in a thread of its own, so the
conversation that asked for a development goes on while the author and the judge work. Where a study is, and the proposal it left, are files in
the folder `self/proposals` of the user data; the person reads the proposal in Settings > Memories > Lessons and accepts or refuses it.
Accepting records their yes. Where the self-development copy is set up (tadamoo/selfgit.py), the accepted change is then put in its chain:
a branch of the copy with the proposal's tests run there. The sources this server runs from are never written here."""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from tadamoo import selfgit, selflimits, selfstudy

INSTALL = "install.json"                    # where an accepted proposal stands in the copy: installing, installed, failed, reverted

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
            self._limits().decide(key, "proposed")
            selfstudy.write_status(self.dir, key, "ready")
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
            except Exception as exc:                            # git missing, the copy gone, a file that cannot be read: said, nothing half done is kept
                log.info("self install of %s failed: %s", key, type(exc).__name__)
                self._note_install(key, state="failed", reason=f"{type(exc).__name__}: {exc}"[:500])
        threading.Thread(target=work, name="self-install", daemon=True).start()
        return self.install_of(key)

    def revert(self, key: str) -> Dict[str, Any]:
        """Takes the change of this limit back out of the chain, with a new commit."""
        copy, now = selfgit.Copy.configured(self.dir), self.install_of(key) or {}
        if copy is None or now.get("state") != "installed":
            raise KeyError(key)
        with self._git:
            done = copy.revert(str(now.get("id") or ""))
        if done["state"] == "reverted":
            self._note_install(key, state="reverted", branch=done["branch"], commit=done["commit"], id=now.get("id"))
        else:
            self._note_install(key, **{**now, "revert_failed": done.get("reason", "")})
        return self.install_of(key) or {}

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

"""The copy of the sources where TaDaMoo's own changes live (docs/architecture/self-evolution/git-and-update.md).

The copy is one clone of the person's repository, with that repository as its origin. The person's own tree is never written: no branch is
changed there, nothing is stashed or reset. In the copy every change is a branch of its own that starts from the tip of the one before (a
chain), so what TaDaMoo developed stays in use from one build to the next until the person takes it into master, which only they do: their
repository fetches from the copy, the copy never pushes.

- `create` clones the repository; `sync` brings the new commits of master into the tip of the chain (a merge commit, never a rebase), after a
  trial merge in memory; a conflict stops the sync and is reported with its files.
- `apply` puts an accepted proposal in the chain: a new branch from the tip, the proposal's diff applied to the index, its tests run in the copy,
  then a commit whose last lines (`Self-*`) are read by code. Tests that fail leave the branch behind and the tip where it was.
- `revert` takes a change back with new commits; the history is never rewritten.

Where the copy is comes from `copy.json` in the folder `self` of the user data; with no such file nothing here is used. Plain git, no model.

    python -m tadamoo.selfgit status|create|sync [--self-dir DIR]"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from serve.userdata import write_whole

SETTINGS = "copy.json"
MASTER = "master"
PREFIX = "self/"
GIT_TIMEOUT_S, TEST_TIMEOUT_S = 300.0, 900.0
TAIL = 40


class GitError(Exception):
    """A git command of the copy failed, or the copy is not in the state the step needs: the message is for the person."""


def git(repo: Path, *args: str, check: bool = True, stdin: Optional[str] = None) -> str:
    """One git command in `repo`. `stdin` is sent as bytes, exactly as it is: a patch whose line ends were rewritten on the way does not apply."""
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, input=stdin.encode("utf-8") if stdin is not None else None, timeout=GIT_TIMEOUT_S)
    out, err = done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")
    if check and done.returncode != 0:
        lines = [l for l in (err or out).strip().splitlines() if "trailing whitespace" not in l and not l.startswith("warning:")] or (err or out).strip().splitlines()
        raise GitError(f"git {' '.join(args[:3])}: {' '.join(lines)[:400]}")
    return out.strip() if done.returncode == 0 else ""


def settings(self_dir: "str | Path") -> Optional[Dict[str, str]]:
    """Where the copy and the person's repository are; None when the copy is not set up."""
    try:
        data = json.loads((Path(self_dir) / SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {"path": data["path"], "origin": data["origin"]} if isinstance(data, dict) and isinstance(data.get("path"), str) and isinstance(data.get("origin"), str) else None


def write_settings(self_dir: "str | Path", path: "str | Path", origin: "str | Path") -> None:
    folder = Path(self_dir)
    folder.mkdir(parents=True, exist_ok=True)
    write_whole(folder / SETTINGS, json.dumps({"path": str(path), "origin": str(origin)}, ensure_ascii=False, indent=1))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "change"


class Copy:
    def __init__(self, path: "str | Path", origin: "str | Path") -> None:
        self.path, self.origin = Path(path), Path(origin)

    @classmethod
    def configured(cls, self_dir: "str | Path") -> Optional["Copy"]:
        found = settings(self_dir)
        return cls(found["path"], found["origin"]) if found else None

    def exists(self) -> bool:
        return (self.path / ".git").exists()

    def create(self) -> Dict[str, Any]:
        """Clones the person's repository into the copy's folder. The folder must not exist or be empty."""
        if self.exists():
            return self.status()
        if self.path.exists() and any(self.path.iterdir()):
            raise GitError(f"{self.path} exists and is not empty: the copy is made in a new folder")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(["git", "clone", "--no-hardlinks", "--branch", MASTER, str(self.origin), str(self.path)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=GIT_TIMEOUT_S * 4)
        if done.returncode != 0:
            raise GitError(f"git clone: {done.stderr.strip()[:400]}")
        return self.status()

    # -- the chain -------------------------------------------------------------------------------------------------

    def branches(self) -> List[str]:
        """The branches of the chain, oldest first (their number orders them)."""
        names = [b for b in git(self.path, "for-each-ref", "--format=%(refname:short)", "refs/heads/" + PREFIX).splitlines() if re.match(PREFIX + r"\d{4}-", b)]
        return sorted(names)

    def tip(self) -> str:
        chain = self.branches()
        return chain[-1] if chain else MASTER

    def head(self) -> str:
        return git(self.path, "rev-parse", "--short=10", "HEAD")

    def clean(self) -> bool:
        return git(self.path, "status", "--porcelain", "--untracked-files=no") == ""

    def changes(self) -> List[Dict[str, str]]:
        """The changes of the chain that are not in master, newest first, read from the last lines of their commits."""
        out = git(self.path, "log", "--format=%H%x1f%s%x1f%(trailers:key=Self-Mod-Id,valueonly,separator=%x20)%x1f%(trailers:key=Self-Limit,valueonly,separator=%x20)%x1e",
                  f"origin/{MASTER}..{self.tip()}", check=False)
        rows, reverted = [], set()
        for record in out.split("\x1e"):
            parts = record.strip("\r\n").split("\x1f")              # not strip(): the separators count as blanks
            if len(parts) != 4:
                continue
            if parts[1].startswith("self: revert "):
                reverted.add(parts[1].split()[-1])                 # a change taken back is no longer in use, though both commits stay
            elif parts[2]:
                rows.append({"commit": parts[0][:10], "subject": parts[1], "id": parts[2].strip(), "limit": parts[3].strip()})
        return [r for r in rows if r["id"] not in reverted]

    def status(self) -> Dict[str, Any]:
        if not self.exists():
            return {"exists": False, "path": str(self.path), "origin": str(self.origin)}
        behind = git(self.path, "rev-list", "--count", f"HEAD..origin/{MASTER}", check=False) or "0"
        return {"exists": True, "path": str(self.path), "origin": str(self.origin), "branch": git(self.path, "rev-parse", "--abbrev-ref", "HEAD"), "tip": self.tip(), "head": self.head(),
                "clean": self.clean(), "master_commits_not_in_the_copy": int(behind), "changes": self.changes()}

    def _on_tip(self) -> str:
        if not self.clean():
            raise GitError("the copy has files changed outside a commit: nothing is done until it is clean")
        tip = self.tip()
        if git(self.path, "rev-parse", "--abbrev-ref", "HEAD") != tip:
            git(self.path, "checkout", "--quiet", tip)
        return tip

    def sync(self) -> Dict[str, Any]:
        """Brings the new commits of the person's master into the tip of the chain. Nothing of the person's repository is written: it is only
        fetched from. A merge that would conflict is not made: the files in conflict are returned and the tip stays where it was."""
        if not self.exists():
            raise GitError("the copy does not exist yet")
        tip = self._on_tip()
        git(self.path, "fetch", "--quiet", "origin", MASTER)
        target = git(self.path, "rev-parse", f"origin/{MASTER}")
        if subprocess.run(["git", "-C", str(self.path), "merge-base", "--is-ancestor", target, "HEAD"], capture_output=True, timeout=GIT_TIMEOUT_S).returncode == 0:
            return {"state": "current", "tip": tip, "head": self.head(), "master": target[:10]}      # master is already in the tip
        if tip == MASTER:                                  # no change of its own yet: the copy simply follows master
            git(self.path, "merge", "--quiet", "--ff-only", f"origin/{MASTER}")
            return {"state": "merged", "tip": tip, "head": self.head(), "master": target[:10]}
        trial = subprocess.run(["git", "-C", str(self.path), "merge-tree", "--write-tree", "--name-only", "HEAD", target], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=GIT_TIMEOUT_S)
        if trial.returncode != 0:                          # the trial merge in memory found conflicts: no file of the copy was touched
            files = [l for l in trial.stdout.splitlines()[1:] if l.strip() and not l.startswith(("Auto-merging", "CONFLICT"))]
            return {"state": "conflict", "tip": tip, "head": self.head(), "master": target[:10], "files": sorted(set(files))[:40]}
        git(self.path, "merge", "--quiet", "--no-ff", "-m", f"self: master as of {target[:10]} joins the chain\n\nSelf-Sync: {target}", f"origin/{MASTER}")
        return {"state": "merged", "tip": tip, "head": self.head(), "master": target[:10]}

    def _merge_open(self) -> List[str]:
        """Starts the merge of master into the tip without committing it; returns the files in conflict (none when it is clean)."""
        subprocess.run(["git", "-C", str(self.path), "-c", "merge.conflictStyle=diff3", "merge", "--no-commit", "--no-ff", f"origin/{MASTER}"], capture_output=True,
                       timeout=GIT_TIMEOUT_S)
        return [l for l in git(self.path, "diff", "--name-only", "--diff-filter=U").splitlines() if l.strip()]

    def conflicts(self) -> List[Dict[str, Any]]:
        """The files master and the chain both changed in ways git cannot join. Each has its three versions: `base` (before both), `chain`
        (TaDaMoo's own change) and `master` (the person's commits), None for a side where the file is not there; `marked`, the file with git's
        marks around each place it could not join (the text before both included); and `purpose`, what the chain's changes of that file were for.
        The copy is left as it was."""
        self._on_tip()
        git(self.path, "fetch", "--quiet", "origin", MASTER)

        def stage(n: int, path: str) -> Optional[str]:
            done = subprocess.run(["git", "-C", str(self.path), "show", f":{n}:{path}"], capture_output=True, timeout=GIT_TIMEOUT_S)
            return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None
        try:
            out = []
            for path in self._merge_open():
                there = self.path / path
                marked = there.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n") if there.is_file() else ""
                purpose = git(self.path, "log", "--format=%s", f"origin/{MASTER}..HEAD", "--", path, check=False)
                out.append({"path": path, "base": stage(1, path), "chain": stage(2, path), "master": stage(3, path), "marked": marked, "purpose": purpose})
            return out
        finally:
            git(self.path, "merge", "--abort", check=False)

    def resolve(self, contents: Dict[str, Optional[str]], run_tests: Optional[Callable[[Path, List[str]], Dict[str, Any]]] = None, who: str = "") -> Dict[str, Any]:
        """Finishes the sync that stopped on a conflict: `contents` gives, for every file in conflict, the text it must have (None: the file goes).
        The tests the chain brought are run on the result before the merge is committed; if they fail, or a file is left unresolved, nothing is kept."""
        tip = self._on_tip()
        git(self.path, "fetch", "--quiet", "origin", MASTER)
        target = git(self.path, "rev-parse", f"origin/{MASTER}")
        try:
            open_files = self._merge_open()
            missing = [f for f in open_files if f not in contents]
            if missing:
                raise GitError("no content was chosen for " + ", ".join(missing[:8]))
            for path in open_files:
                there, text = self.path / path, contents[path]
                if text is None:
                    git(self.path, "rm", "--quiet", "--force", "--ignore-unmatch", "--", path)
                    continue
                ends = b"\r\n" if there.is_file() and b"\r\n" in there.read_bytes() else b"\n"      # the line ends the file has in the copy
                there.parent.mkdir(parents=True, exist_ok=True)
                there.write_bytes(text.replace("\r\n", "\n").encode("utf-8").replace(b"\n", ends))
                git(self.path, "add", "--", path)
            tests = [l for l in git(self.path, "diff", "--name-only", f"origin/{MASTER}...{tip}", "--", "tests").splitlines()
                     if l.endswith(".py") and Path(l).name.startswith("test_") and (self.path / l).is_file()]
            ran = (run_tests or run_pytest)(self.path, tests) if tests else {"ran": False, "passed": True, "summary": "the chain brings no test file"}
            if ran.get("ran") and not ran.get("passed"):
                git(self.path, "merge", "--abort", check=False)
                git(self.path, "reset", "--quiet", "--hard", "HEAD", check=False)
                return {"state": "failed", "tests_failed": True, "reason": "the chain's tests fail on the joined files: " + str(ran.get("summary"))}
            message = (f"self: master as of {target[:10]} joins the chain, {len(open_files)} file(s) in conflict put right\n\nSelf-Sync: {target}\n"
                       f"Self-Resolved: {', '.join(open_files)}\nSelf-Resolved-By: {who or 'the person'}\nSelf-Tests: {ran.get('summary', '')}")
            git(self.path, "commit", "--quiet", "-m", message)
            return {"state": "merged", "tip": tip, "head": self.head(), "master": target[:10], "resolved": open_files, "tests": ran.get("summary", "")}
        except (GitError, OSError, subprocess.SubprocessError) as exc:
            git(self.path, "merge", "--abort", check=False)
            git(self.path, "reset", "--quiet", "--hard", "HEAD", check=False)
            return {"state": "failed", "reason": str(exc)[:500]}

    # -- one change ------------------------------------------------------------------------------------------------

    def _next(self, name: str) -> "tuple[str, str]":
        chain = self.branches()
        number = int(chain[-1][len(PREFIX):len(PREFIX) + 4]) + 1 if chain else 1
        day = time.strftime("%Y%m%d")
        return f"{PREFIX}{number:04d}-{_slug(name)}", f"sm-{day}-{number:04d}"

    def apply(self, proposal: Dict[str, Any], diff: str, run_tests: Optional[Callable[[Path, List[str]], Dict[str, Any]]] = None, lines: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Puts a proposal the person accepted in the chain. `proposal`: what the study kept (title, capability, changes with their paths); `diff`:
        its changes as one patch. The tip is synced first; the patch is applied to a new branch; the proposal's tests run in the copy; then the
        commit. Returns {"state": "installed", "branch", "commit", "id", "tests"}, or {"state": "failed", "reason", ...} with the tip put back."""
        synced = self.sync()
        if synced["state"] == "conflict":
            return {"state": "failed", "reason": "master and the chain conflict in " + ", ".join(synced["files"][:8]) + ": the chain must be put right first"}
        base, start = self.tip(), self.head()
        capability = proposal.get("capability") or {}
        branch, mod = self._next(capability.get("id") or proposal.get("title") or "change")
        try:
            git(self.path, "apply", "--cached", "--check", "--whitespace=nowarn", "-", stdin=diff)
        except GitError as exc:
            return {"state": "failed", "reason": "the change does not apply to the copy as it is now (its files differ from the ones the proposal was written on): " + str(exc)[:300]}
        git(self.path, "checkout", "--quiet", "-b", branch)
        try:
            git(self.path, "apply", "--cached", "--whitespace=nowarn", "-", stdin=diff)
            paths = [c["path"] for c in proposal.get("changes") or []]
            git(self.path, "checkout", "--quiet", "--", *paths)                                   # the working files follow what was applied
            tests = [p for p in paths if p.startswith("tests/") and Path(p).name.startswith("test_") and p.endswith(".py")]
            ran = (run_tests or run_pytest)(self.path, tests) if tests else {"ran": False, "passed": True, "summary": "the proposal brings no test file"}
            if ran.get("ran") and not ran.get("passed"):
                raise GitError("its tests fail in the copy: " + str(ran.get("summary")))
            what = " ".join(str(capability.get("what") or proposal.get("title") or "a change").split())[:160].rstrip(".")
            trailer = {"Self-Mod-Id": mod, "Self-Limit": str(proposal.get("limit") or ""), "Self-Capability": str(capability.get("id") or ""),
                       "Self-Tests": str(ran.get("summary") or ""), "Self-Base": start, "Self-Mode": "authorization (accepted by the owner)", **(lines or {})}
            message = f"self: {capability.get('id') or 'change'}: {what}\n\n" + "\n".join(f"{k}: {v}" for k, v in trailer.items() if v)
            git(self.path, "commit", "--quiet", "-m", message)
            return {"state": "installed", "branch": branch, "commit": self.head(), "id": mod, "tests": ran.get("summary", ""), "base": base}
        except (GitError, subprocess.SubprocessError, OSError) as exc:
            git(self.path, "reset", "--quiet", "--hard", "HEAD", check=False)                      # the copy is TaDaMoo's own: an unfinished change is dropped whole
            git(self.path, "checkout", "--quiet", base, check=False)
            git(self.path, "branch", "--quiet", "-D", branch, check=False)
            return {"state": "failed", "reason": str(exc)[:500]}

    def use(self, commit: str) -> None:
        """The copy's files as they were at `commit`; the chain stays as it is, and the next sync or change goes back to its tip."""
        if not self.clean():
            raise GitError("the copy has files changed outside a commit: nothing is done until it is clean")
        git(self.path, "checkout", "--quiet", "--detach", commit)

    def revert(self, mod: str) -> Dict[str, Any]:
        """Takes a change of the chain back, as new commits on a branch of its own at the tip. A revert that does not apply is left undone."""
        self._on_tip()
        found = [l.split(" ", 1)[0] for l in git(self.path, "log", "--format=%H %(trailers:key=Self-Mod-Id,valueonly,separator=%x20)", f"origin/{MASTER}..HEAD").splitlines()
                 if l.split(" ", 1)[1:] and l.split(" ", 1)[1].strip() == mod]
        if not found:
            raise GitError(f"no change {mod} in the chain")
        base = self.tip()
        branch, _ = self._next("revert-" + mod)
        git(self.path, "checkout", "--quiet", "-b", branch)
        try:
            for commit in found:
                git(self.path, "revert", "--no-edit", "--no-commit", commit)
            git(self.path, "commit", "--quiet", "-m", f"self: revert {mod}\n\nSelf-Reverts: {mod}")
            return {"state": "reverted", "branch": branch, "commit": self.head(), "id": mod}
        except GitError as exc:
            git(self.path, "revert", "--abort", check=False)
            git(self.path, "reset", "--quiet", "--hard", "HEAD", check=False)
            git(self.path, "checkout", "--quiet", base, check=False)
            git(self.path, "branch", "--quiet", "-D", branch, check=False)
            return {"state": "failed", "reason": "the revert does not apply (a later change builds on it): " + str(exc)[:300]}


def run_pytest(root: Path, tests: List[str]) -> Dict[str, Any]:
    """Runs test files inside the copy, with the Python that runs this program."""
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=TEST_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return {"ran": True, "passed": False, "summary": f"the tests did not end within {int(TEST_TIMEOUT_S)} s", "output": ""}
    out = done.stdout.strip().splitlines()
    return {"ran": True, "passed": done.returncode == 0, "summary": (out[-1] if out else f"exit code {done.returncode}")[:300], "output": "\n".join(out[-TAIL:])}


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="python -m tadamoo.selfgit", description="The copy of the sources where TaDaMoo's own changes live.")
    parser.add_argument("command", choices=("status", "create", "sync"))
    parser.add_argument("--self-dir", default="", help="the folder `self` of the user data (default: the one of this PC)")
    args = parser.parse_args(argv)
    if args.self_dir:
        folder = Path(args.self_dir)
    else:
        from serve import userdata
        from tadamoo import selflimits
        folder = Path(userdata.path(selflimits.DIR))
    copy = Copy.configured(folder)
    if copy is None:
        print(json.dumps({"error": f"the copy is not set up: {folder / SETTINGS} is missing"}))
        return 2
    try:
        result = copy.status() if args.command == "status" else copy.create() if args.command == "create" else copy.sync()
    except GitError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result.get("state") != "conflict" else 3


if __name__ == "__main__":
    sys.exit(main())

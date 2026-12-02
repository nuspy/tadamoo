"""E14: Code Mode (run_script) off or on, on the model the agent's loop uses (docs/plans/code_mode/04_qualita_ab.md).

Question: when the model may chain the conversation's tools in one Python script, do the tasks that chain reads, loop over many items or gather memories and past
conversations take fewer calls to the model and fewer tokens, while simple tasks and edits stay as they are, no task that works without it fails with it, the
tool errors do not grow and every permission question is still asked?

Arm A is the conversation without run_script (`code_mode` False); `A~aa` is A again. Arm B has run_script and its paragraph in the prompt (`--code-mode`). The model
is the one the Executor function points at (Models > Providers), reached as a conversation reaches it (tadamoo/llm client_for "executor"); the server's own engine
is not needed. Twenty tasks in four classes (`fixtures/code_mode_tasks.py`): reads in a copy of this repository at a fixed commit, loops over many items, memories
and past conversations (twelve project notes and E13's twelve conversations), and control tasks with edits, a command and single reads. Every trial starts in a
fresh copy, at the permission level `auto` (the Chat's level on this PC); a permission question is answered yes and counted. Each check is written in the fixture;
nothing is judged by a model.

Win rule, written before the run (k of at least 3): B beats A when the tokens spent per task (prompt not from the cache, plus completion) are lower than the pooled A
and A/A mean by more than the A/A gap and by at least 10% of it, its tasks succeed no less often than A's (within 10 points or the gap), the failed tool calls per task
are no more than A's (within 0.5 or the gap), and it asks no fewer permission questions (within 0.5 or the gap). The report adds, per class, the model calls and the
tokens, and lists every task A did in at least two of three trials that B failed in at least two, and every task where the questions differ.
"""
from __future__ import annotations

import io
import shutil
import statistics
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence

from tadamoo import agent_loop as al
from tadamoo.eval.traces import observe

from .agentrun import CountingClient, close_quietly, failed_calls, open_agent, transcript_measures, write_files
from .core import Arm, CaseTrial, Context, Experiment, Guard, Rule, by_arm, with_control
from .e13_old_chats import build_index
from .fixtures import code_mode_tasks as fx

COLUMNS = ("success", "spent_tokens", "model_calls", "tool_calls", "scripts", "script_errors", "failed_calls", "asks", "prompt_tokens", "cached_tokens", "seconds")
REPO = Path(__file__).resolve().parents[3]
CACHE = Path(tempfile.gettempdir()) / f"tadamoo-e14-repo-{fx.SOURCE_COMMIT}"

ARMS = with_control([
    Arm("A", "no run_script", {"code_mode": False}, "(the default before the A/B)"),
    Arm("B", "run_script and its paragraph", {"code_mode": True}, "(--code-mode)"),
], "A")

RULE = Rule(
    primary="spent_tokens", better="lower", min_effect=0.10, relative=True, baseline="A", challengers=("B",),
    guards=(Guard("success", "higher", 0.10), Guard("failed_calls", "lower", 0.5), Guard("asks", "higher", 0.5)),
    text="B beats A when the tokens spent per task (prompt not from the cache, plus completion) are lower than the pooled A and A/A mean by more than the A/A gap and by "
         "at least 10% of it, its tasks succeed no less often than A's (within 10 points or the gap), the failed tool calls per task are no more than A's (within 0.5 or "
         "the gap), and it asks no fewer permission questions (within 0.5 or the gap).")


def tasks() -> List[Dict[str, Any]]:
    return list(fx.TASKS)


def repo_copy(target: Path) -> Path:
    """The repository's files the tasks read, as they were at SOURCE_COMMIT: extracted once, copied for every trial."""
    if not CACHE.is_dir():
        tmp = CACHE.with_name(CACHE.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        data = subprocess.run(["git", "archive", "--format=tar", fx.SOURCE_COMMIT, *fx.REPO_PATHS], cwd=str(REPO), capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp)
        tmp.rename(CACHE)
    shutil.copytree(CACHE, target)
    return target


def seed(data: Path) -> Path:
    """The project notes in the conversation's memory, and E13's conversations with their cards in the index of past conversations."""
    from tadamoo.memory import MemoryStore
    store = MemoryStore(data / "memory.db")
    for text, category in fx.NOTES:
        store.add_memory(text, category)
    store.close()
    build_index(data / "past.db", "fixture").close()
    return data / "past.db"


def run_trial(arm: Arm, task: Dict[str, Any], rep: int, ctx: Context) -> CaseTrial:
    from tadamoo.client import TadamooClient
    from tadamoo.llm import client_for
    t0 = time.monotonic()
    trial = CaseTrial(arm.name, task["id"], rep)
    inner = ctx.client if ctx.plumbing else client_for("executor", TadamooClient(base_url=ctx.endpoint, api_key=ctx.api_key))
    client = CountingClient(inner)
    with tempfile.TemporaryDirectory(prefix="tadamoo-e14-", ignore_cleanup_errors=True) as tmp:     # the index of past conversations may still be open
        root = Path(tmp)
        ws = repo_copy(root / "ws") if task["where"] == "repo" else write_files(root / "ws", fx.SMALL)
        data = root / "data"
        data.mkdir()
        past = seed(data)
        asks: List[str] = []
        built = None
        try:
            built = open_agent(ws, client, data, code_mode=bool(arm.settings["code_mode"]), use_memory=True, past_index=str(past), permission_mode="auto",
                               max_turns=30, max_seconds=900.0)
            built.agent.permissions.confirm_callback = lambda tool, args: asks.append(str(tool)) or True
            turns = built.agent.run(task["prompt"])
        except Exception as exc:                                     # the model or the route failed, not the thing under test
            trial.invalid, trial.error = True, f"{type(exc).__name__}: {exc}"
            close_quietly(built)
            return trial
        answer = al.answer_text(turns)
        try:
            trial.success, why = task["check"](answer, ws)
        except Exception as exc:
            trial.success, why = False, f"the check failed: {exc}"
        if why:
            trial.notes.append(why)
        calls = [c for t in turns for c in t.tool_calls]
        scripts = [c for c in calls if c.tool_name == "run_script"]
        m = {**transcript_measures(turns), **client.totals()}
        m["spent_tokens"] = m["prompt_tokens"] - m["cached_tokens"] + m["completion_tokens"]
        m.update(scripts=len(scripts), script_errors=sum(1 for c in scripts if c.is_error), failed_calls=failed_calls(turns), asks=len(asks),
                 seconds=round(time.monotonic() - t0, 1), cls=task["cls"])
        trial.metrics = m
        trial.trace, trial.components = observe(turns, built.agent, built.audit, client)
        if built.agent.error:
            trial.notes.append(f"the loop ended with: {built.agent.error}")
        if ctx.keep is not None:
            dest = ctx.keep / f"e14-{arm.name}-{task['id']}-{rep}"
            shutil.rmtree(dest, ignore_errors=True)
            (dest).mkdir(parents=True)
            (dest / "answer.md").write_text(answer, encoding="utf-8")
        close_quietly(built)
    return trial


def _by_task(trials: Sequence[CaseTrial], arm: str) -> Dict[str, List[CaseTrial]]:
    out: Dict[str, List[CaseTrial]] = {}
    for t in trials:
        if t.arm == arm and not t.invalid:
            out.setdefault(t.task, []).append(t)
    return out


def extra_report(trials: Sequence[CaseTrial]) -> List[str]:
    arms = by_arm(trials)
    a = [t for name in ("A", "A~aa") for t in arms.get(name, []) if not t.invalid]
    b = [t for t in arms.get("B", []) if not t.invalid]
    lines = ["", "### Per class", "", "| class | arm | success | model calls | spent tokens | tool calls | scripts | script errors | asks |", "|---|---|---|---|---|---|---|---|---|"]
    names = {1: "1 chains of reads", 2: "2 loops", 3: "3 memories and sessions", 4: "4 control"}
    for cls in (1, 2, 3, 4):
        for label, group in (("A + A/A", a), ("B", b)):
            g = [t for t in group if t.metrics.get("cls") == cls]
            if not g:
                continue
            mean = lambda k: statistics.mean(t.metrics.get(k, 0) for t in g)
            lines.append(f"| {names[cls]} | {label} | {sum(t.success for t in g)}/{len(g)} | {mean('model_calls'):.1f} | {mean('spent_tokens'):.0f} | "
                         f"{mean('tool_calls'):.1f} | {mean('scripts'):.1f} | {mean('script_errors'):.1f} | {mean('asks'):.1f} |")
    worse, asked = [], []
    ta, tb = _by_task(trials, "A"), _by_task(trials, "B")
    for task, runs_a in ta.items():
        runs_b = tb.get(task, [])
        if sum(t.success for t in runs_a) >= 2 and len(runs_b) - sum(t.success for t in runs_b) >= 2:
            worse.append(f"- {task}: A {sum(t.success for t in runs_a)}/{len(runs_a)}, B {sum(t.success for t in runs_b)}/{len(runs_b)}; "
                         + "; ".join(n for t in runs_b for n in t.notes[:1]))
        qa, qb = [t.metrics.get("asks", 0) for t in runs_a], [t.metrics.get("asks", 0) for t in runs_b]
        if runs_b and sorted(set(qa)) != sorted(set(qb)):
            asked.append(f"- {task}: questions A {qa}, B {qb}")
    lines += ["", "### Tasks A does and B fails (at least two trials each)", ""] + (worse or ["- none"])
    lines += ["", "### Tasks where the permission questions differ", ""] + (asked or ["- none"])
    return lines


def experiment() -> Experiment:
    return Experiment(
        id="e14", title="Code Mode: run_script off or on", arms=ARMS, rule=RULE, columns=COLUMNS, tasks=tasks, run_trial=run_trial,
        task_id=lambda t: t["id"], default_k=3, gpu=False, extra_report=extra_report,
        question="With run_script, do tasks that chain tools take fewer model calls and tokens, with simple tasks unchanged, no task lost, no more tool errors and the same permission questions?")

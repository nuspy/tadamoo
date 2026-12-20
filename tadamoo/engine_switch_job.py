"""One model switch, run in a process of its own: `python -m tadamoo.engine_switch_job --endpoint URL --journal FILE --id ID`.

A different model is loaded by starting the server again, and no conversation's process survives that, so the sequence cannot run inside the conversation that asked for it.
The conversation (tadamoo/engine_tools.py) writes the journal's first record, which closes the gate for every process, and starts this one detached; this one runs the
sequence of tadamoo/llm/engine_switch.py to its end, whatever happens to the server and the conversations, and tells the conversations that were working to go on.
The server's API key, when there is one, comes in the environment (TADAMOO_SWITCH_KEY), not on the command line."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List, Optional

from tadamoo.client import TadamooError
from tadamoo.llm.engine_switch import EngineSwitcher, Journal, Plan
from tadamoo.llm.qwen_loader import QwenLoader


def sessions_working(loader: QwenLoader) -> List[Dict[str, Any]]:
    """The conversations the server lists, as the journal keeps them: id and state."""
    code, data = loader.call("GET", "/api/agent/sessions", timeout=20.0)
    rows = data.get("sessions") if isinstance(data, dict) else data
    if code != 200 or not isinstance(rows, list):
        return []
    return [{"kind": "session", "id": r["id"], "state": r.get("state")} for r in rows if isinstance(r, dict) and r.get("id") and r.get("state") != "closed"]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="tadamoo.engine_switch_job")
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--journal", required=True)
    ap.add_argument("--id", required=True)
    a = ap.parse_args(argv)
    journal = Journal(a.journal)
    stub = journal.read() or {}
    if stub.get("id") != a.id:
        print("engine switch: the journal does not hold this switch", file=sys.stderr)
        return 2
    plan = Plan(**{k: v for k, v in (stub.get("plan") or {}).items() if k in Plan.__dataclass_fields__})
    loader = QwenLoader(a.endpoint, os.environ.get("TADAMOO_SWITCH_KEY") or None)
    tasks = [h for h in stub.get("held") or [] if h.get("kind") == "task"]
    switcher = EngineSwitcher(loader, journal, collect=lambda: tasks + sessions_working(loader))
    try:
        rec = switcher.run(plan, a.id)
    except TadamooError as exc:
        print(f"engine switch: {exc}", file=sys.stderr)
        return 1
    print(rec["summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

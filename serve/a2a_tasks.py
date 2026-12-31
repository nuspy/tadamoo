"""The tasks of the A2A server (serve/a2a_server.py), in `a2a-tasks.db` of the data folder: they outlive the server.

A row holds the task, who asked for it, the messages exchanged, where to tell its changes (`callbacks`) and the prompt the agent was given, so that a task the server
left halfway can be taken up again. A task that ended is kept KEEP_DAYS."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from serve import userdata

DB_FILE = "a2a-tasks.db"
KEEP_DAYS = 30
FIELDS = ("id", "client", "context", "state", "text", "question", "created", "updated", "files", "auth", "prompt", "attempts", "parent", "callbacks", "deliver", "base")
AS_JSON = ("files", "auth", "callbacks")
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY, client TEXT NOT NULL, context TEXT NOT NULL, state TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', question TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL, updated REAL NOT NULL, files TEXT NOT NULL DEFAULT '[]', auth TEXT NOT NULL DEFAULT 'null', prompt TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0, parent TEXT NOT NULL DEFAULT '', callbacks TEXT NOT NULL DEFAULT '[]', deliver INTEGER NOT NULL DEFAULT 0, base TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS tasks_client ON tasks(client, updated);
CREATE TABLE IF NOT EXISTS history (task TEXT NOT NULL, n INTEGER NOT NULL, message TEXT NOT NULL, PRIMARY KEY (task, n));
"""


def _connect() -> sqlite3.Connection:
    path = userdata.path(DB_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA)
        return con
    except sqlite3.DatabaseError:
        con.close()
        raise


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    with _lock:
        try:
            con = _connect()
        except sqlite3.OperationalError:
            raise
        except sqlite3.DatabaseError:
            userdata.set_aside_damaged(userdata.path(DB_FILE))
            con = _connect()
        try:
            with con:
                yield con
        finally:
            con.close()


def any_kept() -> bool:
    """Whether a task was ever kept: a start with none has nothing to go on with, and makes no file."""
    return userdata.path(DB_FILE).is_file()


def _row(row: sqlite3.Row) -> Dict[str, Any]:
    return {k: json.loads(row[k]) if k in AS_JSON else row[k] for k in FIELDS}


def save(task: Dict[str, Any]) -> None:
    """The whole task, new or changed."""
    values = [json.dumps(task[k], ensure_ascii=False) if k in AS_JSON else task[k] for k in FIELDS]
    with _db() as con:
        con.execute(f"INSERT INTO tasks ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))}) ON CONFLICT(id) DO UPDATE SET "
                    + ", ".join(f"{k} = excluded.{k}" for k in FIELDS if k not in ("id", "created")), values)


def load(task_id: str) -> Optional[Dict[str, Any]]:
    with _db() as con:
        row = con.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _row(row) if row else None


def claim(task_id: str, state: str, new: str) -> bool:
    """Moves a task from one state to another; False when it was not in the first any more (two answers to one question: the first is taken)."""
    with _db() as con:
        return con.execute("UPDATE tasks SET state = ?, updated = ? WHERE id = ? AND state = ?", (new, time.time(), task_id, state)).rowcount == 1


def set_callbacks(task_id: str, callbacks: List[Dict[str, Any]]) -> None:
    with _db() as con:
        con.execute("UPDATE tasks SET callbacks = ? WHERE id = ?", (json.dumps(callbacks, ensure_ascii=False), task_id))


def with_callbacks() -> List[Dict[str, Any]]:
    with _db() as con:
        return [_row(r) for r in con.execute("SELECT * FROM tasks WHERE callbacks != '[]'").fetchall()]


def in_state(state: str) -> List[Dict[str, Any]]:
    with _db() as con:
        return [_row(r) for r in con.execute("SELECT * FROM tasks WHERE state = ? ORDER BY created", (state,)).fetchall()]


def page(client: str, context: str = "", state: str = "", since: float = 0.0, offset: int = 0, size: int = 50) -> Tuple[List[Dict[str, Any]], int]:
    """(the client's tasks, last changed first, how many there are in all)."""
    where, values = "client = ?", [client]
    for column, value in (("context", context), ("state", state)):
        if value:
            where += f" AND {column} = ?"
            values.append(value)
    if since:
        where += " AND updated > ?"
        values.append(since)
    with _db() as con:
        total = int(con.execute(f"SELECT COUNT(*) FROM tasks WHERE {where}", values).fetchone()[0])
        rows = con.execute(f"SELECT * FROM tasks WHERE {where} ORDER BY updated DESC, id LIMIT ? OFFSET ?", [*values, size, offset]).fetchall()
    return [_row(r) for r in rows], total


def knows_context(client: str, context: str) -> bool:
    with _db() as con:
        return con.execute("SELECT 1 FROM tasks WHERE client = ? AND context = ? LIMIT 1", (client, context)).fetchone() is not None


def add_message(task_id: str, message: Dict[str, Any]) -> None:
    with _db() as con:
        n = int(con.execute("SELECT COALESCE(MAX(n), 0) + 1 FROM history WHERE task = ?", (task_id,)).fetchone()[0])
        con.execute("INSERT INTO history (task, n, message) VALUES (?,?,?)", (task_id, n, json.dumps(message, ensure_ascii=False)))


def history(task_id: str, last: Optional[int] = None) -> List[Dict[str, Any]]:
    """The messages exchanged, oldest first; the `last` ones only when it is given."""
    with _db() as con:
        rows = con.execute("SELECT message FROM history WHERE task = ? ORDER BY n DESC LIMIT ?", (task_id, -1 if last is None else last)).fetchall()
    return [json.loads(r["message"]) for r in reversed(rows)]


def purge(ended: Sequence[str]) -> int:
    """Removes the tasks that ended more than KEEP_DAYS ago; returns how many."""
    with _db() as con:
        gone = con.execute(f"DELETE FROM tasks WHERE state IN ({', '.join('?' * len(ended))}) AND updated < ?", [*ended, time.time() - KEEP_DAYS * 86400]).rowcount
        if gone:
            con.execute("DELETE FROM history WHERE task NOT IN (SELECT id FROM tasks)")
        return gone

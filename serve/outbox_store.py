"""The messages of the Outbox (serve/outbox_api.py), in `outbox.db` of the data folder.

A message has an id, who left it (`from`), who it is for (`to`: the name of an A2A client, "TaDaMoo", or empty for every client with a key), a subject, a text, and may
name the message it answers (`reply_to`) and the A2A task it is about (`task`). Each reader confirms for itself: a message for one client is read when that client
confirms it, a message for all stays waiting for each client that has not. A message that was read is removed KEEP_READ_DAYS after; one nobody read is never removed.

`outbox.json`, the file of the first version, is read once into the database and left where it is."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from serve import userdata

DB_FILE = "outbox.db"
OLD_FILE = "outbox.json"
HARNESS = "TaDaMoo"
EVERYONE = ""                      # as a reader: it confirms for all (this PC's own scripts, and what the first version had confirmed)
TEXT_MAX = 20_000
SENDER_MAX = 60
SUBJECT_MAX = 200
KEEP_READ_DAYS = 30
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, sender TEXT NOT NULL, recipient TEXT NOT NULL DEFAULT '', subject TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL, reply_to TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reads (id TEXT NOT NULL, reader TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (id, reader));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
# a message is read when everyone's mark is on it, or its one recipient's; one for all is also counted as read, on the page, once any client confirmed it
SETTLED = "EXISTS (SELECT 1 FROM reads r WHERE r.id = m.id AND (r.reader = '' OR m.recipient = '' OR r.reader = m.recipient COLLATE NOCASE))"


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
        except sqlite3.OperationalError:                         # held or not writable now: nothing is moved
            raise
        except sqlite3.DatabaseError:                            # not a database: kept aside, and the box starts again
            userdata.set_aside_damaged(userdata.path(DB_FILE))
            con = _connect()
        try:
            with con:
                _take_old(con)
                yield con
        finally:
            con.close()


def _take_old(con: sqlite3.Connection) -> None:
    if con.execute("SELECT 1 FROM meta WHERE key = 'old_file'").fetchone():
        return
    path = userdata.path(OLD_FILE)
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        rows = []
    except OSError:
        return                                                   # held for a moment by a writer: looked at again next time
    except ValueError:
        rows = None
    if not isinstance(rows, list):
        userdata.set_aside_damaged(path)
        rows = []
    for m in rows:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not isinstance(m.get("text"), str):
            continue
        try:
            at = datetime.fromisoformat(str(m.get("timestamp"))).timestamp()
        except ValueError:
            at = time.time()
        con.execute("INSERT OR IGNORE INTO messages (id, sender, text, created) VALUES (?,?,?,?)", (m["id"], str(m.get("from") or HARNESS)[:SENDER_MAX], m["text"][:TEXT_MAX], at))
        if m.get("done"):
            con.execute("INSERT OR IGNORE INTO reads (id, reader, at) VALUES (?,?,?)", (m["id"], EVERYONE, at))
    con.execute("INSERT INTO meta (key, value) VALUES ('old_file', ?)", (str(len(rows)),))


def _stamp(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")


def _view(row: sqlite3.Row, done: bool) -> Dict[str, Any]:
    return {"id": row["id"], "seq": row["seq"], "from": row["sender"], "to": row["recipient"], "subject": row["subject"], "text": row["text"],
            "reply_to": row["reply_to"], "task": row["task"], "timestamp": _stamp(row["created"]), "done": done}


def deposit(sender: str, text: str, to: str = "", subject: str = "", reply_to: str = "", task: str = "") -> Dict[str, Any]:
    """A new message, read by nobody yet."""
    now = time.time()
    values = (uuid.uuid4().hex, (sender or "").strip()[:SENDER_MAX] or HARNESS, (to or "").strip()[:SENDER_MAX], " ".join((subject or "").split())[:SUBJECT_MAX],
              text[:TEXT_MAX], (reply_to or "")[:64], (task or "")[:64], now)
    with _db() as con:
        _purge(con, now)
        con.execute("INSERT INTO messages (id, sender, recipient, subject, text, reply_to, task, created) VALUES (?,?,?,?,?,?,?,?)", values)
        return _view(con.execute("SELECT * FROM messages WHERE id = ?", (values[0],)).fetchone(), False)


def _purge(con: sqlite3.Connection, now: float) -> None:
    con.execute(f"DELETE FROM messages AS m WHERE {SETTLED} AND (SELECT MAX(at) FROM reads r WHERE r.id = m.id) < ?", (now - KEEP_READ_DAYS * 86400,))
    con.execute("DELETE FROM reads WHERE id NOT IN (SELECT id FROM messages)")


def _waiting(reader: Optional[str]) -> tuple:
    """(condition, values): what waits for a reader; with None, what waits for any client."""
    if reader is None:
        return f"NOT {SETTLED} AND m.recipient != ? COLLATE NOCASE", [HARNESS]
    return ("(m.recipient = ? COLLATE NOCASE OR (m.recipient = '' AND m.sender != ? COLLATE NOCASE)) AND NOT EXISTS "
            "(SELECT 1 FROM reads r WHERE r.id = m.id AND (r.reader = '' OR r.reader = ? COLLATE NOCASE))"), [reader, reader, reader]


def pending(reader: Optional[str] = None, after: int = 0, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """The messages not yet confirmed, oldest first; `after` is the `seq` of the last one already seen."""
    where, values = _waiting(reader)
    with _db() as con:
        rows = con.execute(f"SELECT * FROM messages m WHERE {where} AND m.seq > ? ORDER BY m.seq LIMIT ?", [*values, int(after), -1 if limit is None else int(limit)]).fetchall()
    return [_view(r, False) for r in rows]


def count(reader: Optional[str] = None) -> int:
    where, values = _waiting(reader)
    with _db() as con:
        return int(con.execute(f"SELECT COUNT(*) FROM messages m WHERE {where}", values).fetchone()[0])


def ack(message_id: str, reader: str = EVERYONE) -> bool:
    """The reader confirms a message; False when there is none with that id for it. Confirming twice is the same as once."""
    with _db() as con:
        row = con.execute("SELECT recipient FROM messages WHERE id = ?", (message_id,)).fetchone()
        if row is None or (reader and row["recipient"] and row["recipient"].lower() != reader.lower()):
            return False
        con.execute("INSERT OR IGNORE INTO reads (id, reader, at) VALUES (?,?,?)", (message_id, reader, time.time()))
    return True


def get(message_id: str) -> Optional[Dict[str, Any]]:
    """A message with who confirmed it and when, or None."""
    with _db() as con:
        row = con.execute(f"SELECT m.*, {SETTLED} AS settled FROM messages m WHERE id = ?", (message_id,)).fetchone()
        return None if row is None else {**_view(row, bool(row["settled"])), "read_by": _reads(con, message_id)}


def _reads(con: sqlite3.Connection, message_id: str) -> List[Dict[str, str]]:
    return [{"reader": r["reader"], "at": _stamp(r["at"])} for r in con.execute("SELECT reader, at FROM reads WHERE id = ? ORDER BY at", (message_id,))]


def newest(limit: int = 100, before: int = 0) -> List[Dict[str, Any]]:
    """The messages for the person's page, newest first, read or not, each with who confirmed it."""
    with _db() as con:
        rows = con.execute(f"SELECT m.*, {SETTLED} AS settled FROM messages m WHERE (? = 0 OR m.seq < ?) ORDER BY m.seq DESC LIMIT ?", (before, before, limit)).fetchall()
        return [{**_view(r, bool(r["settled"])), "read_by": _reads(con, r["id"])} for r in rows]


def delete(message_id: str) -> bool:
    with _db() as con:
        con.execute("DELETE FROM reads WHERE id = ?", (message_id,))
        return con.execute("DELETE FROM messages WHERE id = ?", (message_id,)).rowcount > 0

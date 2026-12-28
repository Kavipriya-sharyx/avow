"""SQLite storage for Avow Monitor: agents, their verified receipts, events (alerts) and stop
switches. One file, standard library only."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
  id TEXT PRIMARY KEY,
  name TEXT,
  card TEXT NOT NULL,
  first_seen INTEGER NOT NULL,
  last_seen INTEGER NOT NULL,
  head_seq INTEGER NOT NULL DEFAULT 0,
  head_jws TEXT,
  chain_ok INTEGER NOT NULL DEFAULT 1,
  chain_problem TEXT,
  stop_reason TEXT,
  stop_at INTEGER,
  guard_stopped INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS receipts (
  agent TEXT NOT NULL,
  seq INTEGER NOT NULL,
  at INTEGER NOT NULL,
  action TEXT NOT NULL,
  outcome TEXT NOT NULL,
  code TEXT,
  target TEXT,
  reason TEXT,
  confirmed INTEGER NOT NULL DEFAULT 0,
  jws TEXT NOT NULL,
  PRIMARY KEY (agent, seq)
);
CREATE INDEX IF NOT EXISTS receipts_at ON receipts (at DESC);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  agent TEXT,
  at INTEGER NOT NULL,
  type TEXT NOT NULL,
  action TEXT,
  target TEXT,
  code TEXT,
  reason TEXT,
  emailed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS events_at ON events (at DESC);
"""


class MonitorStore:
    def __init__(self, path: str = "avow-monitor.db"):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)

    def _q(self, sql: str, args: tuple = ()) -> List[sqlite3.Row]:
        with self._lock:
            return list(self._db.execute(sql, args))

    # -- agents ----------------------------------------------------------------------------

    def agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        rows = self._q("SELECT * FROM agents WHERE id = ?", (agent_id,))
        return dict(rows[0]) if rows else None

    def upsert_agent(self, agent_id: str, name: Optional[str], card: str, now: int) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO agents (id, name, card, first_seen, last_seen) VALUES (?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name = excluded.name, card = excluded.card, last_seen = excluded.last_seen",
                (agent_id, name, card, now, now),
            )

    def seen(self, agent_id: str, now: int, guard_stopped: Optional[bool] = None) -> None:
        if guard_stopped is None:
            self._q("UPDATE agents SET last_seen = ? WHERE id = ?", (now, agent_id))
        else:
            self._q("UPDATE agents SET last_seen = ?, guard_stopped = ? WHERE id = ?", (now, int(guard_stopped), agent_id))

    def set_stop(self, agent_id: str, reason: Optional[str], now: int) -> bool:
        with self._lock:
            cur = self._db.execute("UPDATE agents SET stop_reason = ?, stop_at = ? WHERE id = ?", (reason, now if reason else None, agent_id))
            return cur.rowcount > 0

    def chain_problem(self, agent_id: str, problem: str) -> None:
        self._q("UPDATE agents SET chain_ok = 0, chain_problem = ? WHERE id = ?", (problem[:500], agent_id))

    def agents(self, since: int) -> List[Dict[str, Any]]:
        rows = self._q(
            """SELECT a.id, a.name, a.first_seen, a.last_seen, a.head_seq, a.chain_ok, a.chain_problem,
                      a.stop_reason, a.stop_at, a.guard_stopped,
                      COALESCE(SUM(r.outcome = 'done'), 0) AS done,
                      COALESCE(SUM(r.outcome = 'denied'), 0) AS denied,
                      COALESCE(SUM(r.outcome = 'failed'), 0) AS failed
               FROM agents a LEFT JOIN receipts r ON r.agent = a.id AND r.at >= ?
               GROUP BY a.id ORDER BY a.last_seen DESC""",
            (since,),
        )
        return [dict(r) for r in rows]

    # -- receipts --------------------------------------------------------------------------

    def add_receipts(self, agent_id: str, items: List[Dict[str, Any]], head_jws: str) -> None:
        with self._lock:
            self._db.execute("BEGIN")
            try:
                for it in items:
                    self._db.execute(
                        "INSERT OR IGNORE INTO receipts (agent, seq, at, action, outcome, code, target, reason, confirmed, jws) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (agent_id, it["seq"], it["at"], it["action"], it["outcome"], it.get("code"), it.get("target"), it.get("reason"), int(bool(it.get("confirmed"))), it["jws"]),
                    )
                self._db.execute("UPDATE agents SET head_seq = ?, head_jws = ? WHERE id = ?", (items[-1]["seq"], head_jws, agent_id))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def receipts(self, agent: Optional[str] = None, outcome: Optional[str] = None, limit: Optional[int] = 100, before: Optional[int] = None,
                 since: Optional[int] = None, until: Optional[int] = None, max_limit: int = 500) -> List[Dict[str, Any]]:
        sql = "SELECT r.agent, a.name AS agent_name, r.seq, r.at, r.action, r.outcome, r.code, r.target, r.reason, r.confirmed FROM receipts r JOIN agents a ON a.id = r.agent WHERE 1=1"
        args: list = []
        if agent:
            sql += " AND r.agent = ?"
            args.append(agent)
        if outcome:
            sql += " AND r.outcome = ?"
            args.append(outcome)
        if before:
            sql += " AND r.at < ?"
            args.append(before)
        if since:
            sql += " AND r.at >= ?"
            args.append(since)
        if until:
            sql += " AND r.at < ?"
            args.append(until)
        sql += " ORDER BY r.at DESC, r.seq DESC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(max(1, min(limit, max_limit)))
        return [dict(r) for r in self._q(sql, tuple(args))]

    def receipt_jws(self, agent: str) -> List[str]:
        return [r["jws"] for r in self._q("SELECT jws FROM receipts WHERE agent = ? ORDER BY seq", (agent,))]

    # -- events ----------------------------------------------------------------------------

    def add_event(self, agent: Optional[str], at: int, type_: str, action: Optional[str] = None, target: Optional[str] = None, code: Optional[str] = None, reason: Optional[str] = None) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events (agent, at, type, action, target, code, reason) VALUES (?,?,?,?,?,?,?)",
                (agent, at, type_[:40], (action or "")[:200] or None, (target or "")[:200] or None, (code or "")[:60] or None, (reason or "")[:500] or None),
            )
            return int(cur.lastrowid)

    def events(self, limit: int = 50, agent: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT e.*, a.name AS agent_name FROM events e LEFT JOIN agents a ON a.id = e.agent"
        args: list = []
        if agent:
            sql += " WHERE e.agent = ?"
            args.append(agent)
        sql += " ORDER BY e.at DESC, e.id DESC LIMIT ?"
        args.append(max(1, min(limit, 500)))
        return [dict(r) for r in self._q(sql, tuple(args))]

    def unemailed(self, types: List[str]) -> List[Dict[str, Any]]:
        marks = ",".join("?" * len(types))
        rows = self._q(f"SELECT e.*, a.name AS agent_name FROM events e LEFT JOIN agents a ON a.id = e.agent WHERE e.emailed = 0 AND e.type IN ({marks}) ORDER BY e.id", tuple(types))
        return [dict(r) for r in rows]

    def mark_emailed(self, ids: List[int]) -> None:
        if ids:
            self._q(f"UPDATE events SET emailed = 1 WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))

    def totals(self, since: int) -> Dict[str, int]:
        r = self._q(
            "SELECT COUNT(*) AS actions, COALESCE(SUM(outcome='done'),0) AS done, COALESCE(SUM(outcome='denied'),0) AS denied, COALESCE(SUM(outcome='failed'),0) AS failed FROM receipts WHERE at >= ?",
            (since,),
        )[0]
        alerts = self._q("SELECT COUNT(*) AS n FROM events WHERE at >= ?", (since,))[0]["n"]
        return {**dict(r), "alerts": alerts}


def day_start(now: Optional[float] = None) -> int:
    """Start of today in the server's local time."""
    t = time.localtime(now if now is not None else time.time())
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)))


def as_json(o: Any) -> bytes:
    return json.dumps(o, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

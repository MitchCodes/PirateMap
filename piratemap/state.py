"""Atomic reservations and audit records. No prompts or credentials are persisted."""
import json
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


class BudgetExceeded(Exception):
    pass


class State:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS calls (
          id TEXT PRIMARY KEY, ts REAL, backend TEXT, route TEXT,
          category TEXT, session TEXT, dollars REAL, tokens INTEGER,
          status TEXT, reason TEXT);
        CREATE INDEX IF NOT EXISTS calls_time ON calls(ts);
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY, category TEXT, turn_hash TEXT, failures INTEGER,
          expires REAL);
        CREATE TABLE IF NOT EXISTS outcomes (id TEXT PRIMARY KEY, session TEXT);
        """)

    @staticmethod
    def boundaries():
        now = datetime.now(timezone.utc)
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return day.timestamp(), day.replace(day=1).timestamp()

    def totals(self, since, backend=None):
        query = "SELECT COALESCE(SUM(dollars),0),COALESCE(SUM(tokens),0) FROM calls WHERE ts>=?"
        args = [since]
        if backend:
            query += " AND backend=?"
            args.append(backend)
        row = self.db.execute(query, args).fetchone()
        return {"usd": row[0], "tokens": row[1]}

    def reserve(self, backend, route, category, session, dollars, tokens, limits, token_limit=None, reason=""):
        day, month = self.boundaries()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if dollars and (self.totals(day)["usd"] + dollars > limits.daily_usd + 1e-9 or
                            self.totals(month)["usd"] + dollars > limits.monthly_usd + 1e-9):
                raise BudgetExceeded("paid budget reserve exceeded")
            if token_limit is not None and self.totals(day, backend)["tokens"] + tokens > token_limit:
                raise BudgetExceeded("local subscription token allowance exceeded")
            ident = uuid.uuid4().hex
            self.db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?)", (
                ident, time.time(), backend, route, category, session, dollars, tokens, "reserved", reason))
            self.db.execute("COMMIT")
            return ident
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def finish(self, ident, status, dollars=None, tokens=None):
        # Unknown usage retains its reservation, including process crashes and disconnects.
        self.db.execute("UPDATE calls SET status=?, dollars=COALESCE(?,dollars), tokens=COALESCE(?,tokens) WHERE id=?",
                        (status, dollars, tokens, ident))

    def session(self, ident):
        row = self.db.execute("SELECT * FROM sessions WHERE id=? AND expires>?", (ident, time.time())).fetchone()
        return dict(row) if row else None

    def pin(self, ident, category, turn_hash, ttl):
        if not ident:
            return
        old = self.session(ident)
        self.db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?)",
                        (ident, category, turn_hash, old["failures"] if old else 0, time.time() + ttl))

    def outcome(self, ident, event_id, success):
        if not self.session(ident):
            raise ValueError("Unknown or expired session")
        if self.db.execute("SELECT 1 FROM outcomes WHERE id=?", (event_id,)).fetchone():
            return False
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("INSERT INTO outcomes VALUES (?,?)", (event_id, ident))
            self.db.execute("UPDATE sessions SET failures=CASE WHEN ? THEN 0 ELSE failures+1 END WHERE id=?", (success, ident))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return True

    def status(self):
        day, month = self.boundaries()
        return {"today": self.totals(day), "month": self.totals(month),
                "recent": [dict(row) for row in self.db.execute(
                    "SELECT id,ts,backend,route,category,dollars,tokens,status,reason FROM calls ORDER BY ts DESC LIMIT 25")]}

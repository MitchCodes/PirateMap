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
        self.dashboard_notify = None
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS model_capabilities (
          backend TEXT NOT NULL, model TEXT NOT NULL, fetched_at REAL NOT NULL,
          data TEXT NOT NULL, PRIMARY KEY(backend,model));
        CREATE TABLE IF NOT EXISTS calls (
          id TEXT PRIMARY KEY, ts REAL, backend TEXT, route TEXT,
          category TEXT, session TEXT, dollars REAL, tokens INTEGER,
          status TEXT, reason TEXT);
        CREATE INDEX IF NOT EXISTS calls_time ON calls(ts);
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY, category TEXT, turn_hash TEXT, failures INTEGER,
          expires REAL);
        CREATE TABLE IF NOT EXISTS outcomes (id TEXT PRIMARY KEY, session TEXT);
        CREATE TABLE IF NOT EXISTS requests (
          id TEXT PRIMARY KEY, ts REAL NOT NULL, finished_at REAL,
          alias TEXT, session TEXT, kind TEXT NOT NULL, status TEXT NOT NULL,
          category TEXT, reason TEXT, route TEXT, activity INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS requests_activity ON requests(activity);
        CREATE INDEX IF NOT EXISTS requests_time ON requests(ts,id);
        CREATE TABLE IF NOT EXISTS routing_events (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL,
          ts REAL NOT NULL, kind TEXT NOT NULL, route TEXT, detail TEXT);
        CREATE INDEX IF NOT EXISTS events_request ON routing_events(request_id,seq);
        CREATE TABLE IF NOT EXISTS call_details (
          call_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, model TEXT, effort TEXT,
          estimated_input INTEGER, estimated_output INTEGER DEFAULT 0,
          reported_input INTEGER, reported_output INTEGER, reported_total INTEGER,
          token_source TEXT DEFAULT 'estimated', cost_source TEXT DEFAULT 'reserved');
        CREATE INDEX IF NOT EXISTS details_request ON call_details(request_id);
        """)

    def cached_capabilities(self, backend):
        return {r['model']: {**json.loads(r['data']), 'fetched_at': r['fetched_at']}
                for r in self.db.execute('SELECT * FROM model_capabilities WHERE backend=?', (backend,))}

    def cache_capabilities(self, backend, rows, fetched_at):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.db.execute('DELETE FROM model_capabilities WHERE backend=?', (backend,))
            self.db.executemany('INSERT INTO model_capabilities VALUES (?,?,?,?)',
                                [(backend, model, fetched_at, json.dumps(data)) for model, data in rows.items()])
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def begin_request(self, kind, session="", alias=None):
        ident = uuid.uuid4().hex
        self.db.execute("INSERT INTO requests(id,ts,alias,session,kind,status) VALUES (?,?,?,?,?,?)",
                        (ident, time.time(), alias, session, kind, "running"))
        self.event(ident, "received")
        return ident

    def update_request(self, ident, **fields):
        if not ident:
            return
        allowed = {"alias", "session", "category", "reason", "route", "status", "finished_at"}
        if not fields or not fields.keys() <= allowed:
            raise ValueError("Invalid request update")
        self.db.execute("UPDATE requests SET " + ",".join(f"{key}=?" for key in fields) + " WHERE id=?",
                        [*fields.values(), ident])

    def event(self, ident, kind, route=None, detail=None):
        if not ident:
            return
        cursor = self.db.execute("INSERT INTO routing_events(request_id,ts,kind,route,detail) VALUES (?,?,?,?,?)",
                                 (ident, time.time(), kind, route, detail))
        self.db.execute("UPDATE requests SET activity=? WHERE id=?", (cursor.lastrowid, ident))
        self.notify_dashboard()

    def notify_dashboard(self):
        if self.dashboard_notify is not None:
            self.dashboard_notify()

    def end_request(self, ident, status, detail=None):
        if not ident:
            return
        self.update_request(ident, status=status, finished_at=time.time())
        self.event(ident, "finished", detail=detail or status)

    def recover_requests(self):
        # The service is single-worker. A previous process may have died mid-request.
        for row in self.db.execute("SELECT id FROM requests WHERE status='running'").fetchall():
            self.end_request(row[0], "interrupted", "service_restarted; accounting reservations retained")

    def link_call(self, call_id, request_id, model, effort, estimated_input):
        if request_id:
            self.db.execute("INSERT INTO call_details(call_id,request_id,model,effort,estimated_input) VALUES (?,?,?,?,?)",
                            (call_id, request_id, model, effort, estimated_input))

    def record_usage(self, call_id, estimated_output=0, reported_input=None, reported_output=None,
                     reported_total=None, cost_source="retained_reserve"):
        source = "reported" if reported_total is not None else "partial" if reported_input is not None or reported_output is not None else "estimated"
        self.db.execute("""UPDATE call_details SET estimated_output=?,reported_input=?,reported_output=?,
                        reported_total=?,token_source=?,cost_source=? WHERE call_id=?""",
                        (estimated_output, reported_input, reported_output, reported_total, source, cost_source, call_id))
        self.notify_dashboard()

    def request_logs(self, limit=20, after=None, request_id=None, route=None, status=None):
        clauses, args = [], []
        if after is not None:
            clauses.append("r.activity>?"); args.append(after)
        if request_id:
            clauses.append("r.id=?"); args.append(request_id)
        if route:
            clauses.append("EXISTS (SELECT 1 FROM routing_events e WHERE e.request_id=r.id AND e.route=?)"); args.append(route)
        if status:
            clauses.append("r.status=?"); args.append(status)
        query = "SELECT r.* FROM requests r" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        query += " ORDER BY r.activity " + ("ASC" if after is not None else "DESC") + " LIMIT ?"
        rows = self.db.execute(query, [*args, min(max(limit, 1), 200)]).fetchall()
        requests = []
        for row in rows:
            item = dict(row)
            item["duration_ms"] = round(((item["finished_at"] or time.time()) - item["ts"]) * 1000)
            item["events"] = [dict(e) for e in self.db.execute(
                "SELECT seq,ts,kind,route,detail FROM routing_events WHERE request_id=? ORDER BY seq", (item["id"],))]
            for event in item['events']:
                if event['kind'] == 'configuration':
                    item['config_revision'] = event['detail']
                if event['kind'] == 'context':
                    try:
                        event['context'] = json.loads(event['detail'])
                    except (ValueError, TypeError):
                        pass
            calls = [dict(c) for c in self.db.execute("""
                SELECT c.id,c.ts,c.backend,c.route,c.category,c.status,c.dollars AS accounting_usd,
                c.tokens AS budget_tokens,d.model,d.effort,d.estimated_input,d.estimated_output,
                d.reported_input,d.reported_output,d.reported_total,d.token_source,d.cost_source
                FROM calls c JOIN call_details d ON c.id=d.call_id WHERE d.request_id=? ORDER BY c.ts
                """, (item["id"],))]
            for call in calls:
                call["input_tokens"] = call["reported_input"] if call["reported_input"] is not None else call["estimated_input"]
                call["output_tokens"] = call["reported_output"] if call["reported_output"] is not None else call["estimated_output"]
                call["total_tokens"] = call["reported_total"] if call["reported_total"] is not None else call["input_tokens"] + call["output_tokens"]
            item["calls"] = calls
            item["total_tokens"] = sum(c["total_tokens"] for c in calls)
            item["accounting_usd"] = sum(c["accounting_usd"] for c in calls)
            requests.append(item)
        return {"requests": requests, "next_cursor": max([r["activity"] for r in requests], default=after or 0)}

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
                        (ident, category, turn_hash, old["failures"] if old and old["turn_hash"] == turn_hash else 0, time.time() + ttl))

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

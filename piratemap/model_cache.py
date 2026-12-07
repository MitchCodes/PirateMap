"""Persistent advisory datasets; independent of operational context admission."""
import asyncio
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import sqlite3
import time

import httpx

DAY = 86400


class ModelCache:
    def __init__(self, path, client=None, clock=time.time, notify=None):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute('''CREATE TABLE IF NOT EXISTS datasets (
            source TEXT PRIMARY KEY, data TEXT, fetched REAL, expires REAL,
            etag TEXT, modified TEXT, attempted REAL DEFAULT 0,
            retry REAL DEFAULT 0, failures INTEGER DEFAULT 0,
            forced REAL DEFAULT 0, error TEXT)''')
        self.db.commit()
        self.client = client or httpx.AsyncClient(timeout=20, follow_redirects=False)
        self.clock, self.notify = clock, notify
        self.tasks = {}
        self.closed = False

    def row(self, source):
        row = self.db.execute('SELECT * FROM datasets WHERE source=?', (source,)).fetchone()
        return dict(row) if row else {}

    def status(self, source):
        row = self.row(source)
        return {'source': source, 'fetched_at': row.get('fetched'),
                'expires_at': row.get('expires'), 'retry_at': row.get('retry'),
                'error': row.get('error'), 'refreshing': source in self.tasks,
                'stale': bool(row.get('fetched') and self.clock() >= row.get('expires', 0)),
                'data': json.loads(row['data']) if row.get('data') is not None else None}

    def seed(self, source, data, fetched, ttl=7*DAY):
        if fetched and not self.row(source):
            self.db.execute('INSERT INTO datasets(source,data,fetched,expires) VALUES (?,?,?,?)',
                            (source, json.dumps(data), fetched, fetched+ttl))
            self.db.commit()

    def get(self, source, loader, ttl=7*DAY, force=False):
        """Return stale data immediately and schedule at most one bulk refresh."""
        row, now = self.row(source), self.clock()
        due = now >= (row.get('expires') or 0)
        force_allowed = force and now >= (row.get('forced') or 0) + 900
        if not self.closed and source not in self.tasks and now >= (row.get('retry') or 0) and (due or force_allowed):
            if force and not force_allowed:
                return self.status(source)
            self.db.execute('INSERT OR IGNORE INTO datasets(source) VALUES (?)', (source,))
            if force:
                self.db.execute('UPDATE datasets SET forced=? WHERE source=?', (now, source))
            self.db.commit()
            task = asyncio.create_task(self.refresh(source, loader, ttl))
            self.tasks[source] = task
            task.add_done_callback(lambda done: self.tasks.pop(source, None))
        return self.status(source)

    async def refresh(self, source, loader, ttl):
        row, now = self.row(source), self.clock()
        conditional = {}
        if row.get('etag'):
            conditional['If-None-Match'] = row['etag']
        if row.get('modified'):
            conditional['If-Modified-Since'] = row['modified']
        try:
            data, headers, unchanged = await loader(conditional)
            if unchanged and row.get('data') is None:
                raise ValueError('No cached representation')
            serialized = row.get('data') if unchanged else json.dumps(data, allow_nan=False)
            self.db.execute('''UPDATE datasets SET data=?,fetched=?,expires=?,etag=?,modified=?,
                attempted=?,retry=0,failures=0,error=NULL WHERE source=?''',
                (serialized, now, now + (7*DAY if data is None and not unchanged else ttl),
                 headers.get('etag', row.get('etag')), headers.get('last-modified', row.get('modified')), now, source))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failures = (row.get('failures') or 0) + 1
            delay = min(DAY, 3600 * 2**min(failures-1, 5))
            code = 'source_unavailable'
            if isinstance(exc, httpx.HTTPStatusError):
                code = 'http_' + str(exc.response.status_code)
                if exc.response.status_code == 429:
                    retry = exc.response.headers.get('retry-after', '')
                    try:
                        delay = max(delay, float(retry))
                    except ValueError:
                        try:
                            delay = max(delay, parsedate_to_datetime(retry).timestamp()-now)
                        except (ValueError, TypeError, OverflowError):
                            pass
                elif exc.response.status_code in (401, 403, 404):
                    delay = 7*DAY
            # Never persist exception text: request URLs/headers can contain keys.
            self.db.execute('UPDATE datasets SET attempted=?,retry=?,failures=?,error=? WHERE source=?',
                            (now, now+delay, failures, code, source))
        self.db.commit()
        if self.notify:
            self.notify()

    def http_loader(self, url, headers=None, transform=None):
        async def load(conditional):
            response = await self.client.get(url, headers={**(headers or {}), **conditional})
            if response.status_code == 304:
                return None, response.headers, True
            response.raise_for_status()
            data = response.json()
            if transform:
                data = transform(data)
            return data, response.headers, False
        return load

    async def wait(self):
        if self.tasks:
            await asyncio.gather(*list(self.tasks.values()))

    async def close(self):
        self.closed = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.client.aclose()
        self.db.close()

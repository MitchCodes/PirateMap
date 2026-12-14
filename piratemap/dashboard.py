"""Optional dashboard with explicitly enabled configuration administration."""
import asyncio
from contextlib import contextmanager, closing
import hmac
import logging
import os
from pathlib import Path
import socket
import sqlite3
import time

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from .state import State

LOG = logging.getLogger(__name__)
ASSETS = Path(__file__).with_name("web")


class Updates:
    def __init__(self):
        self.listeners = set()
        self.closed = False

    def notify(self):
        # An invalidation represents all changes since the last snapshot. One
        # pending item is sufficient even for an arbitrarily slow consumer.
        for queue in tuple(self.listeners):
            if queue.empty():
                queue.put_nowait(True)

    async def stream(self):
        queue = asyncio.Queue(maxsize=1)
        self.listeners.add(queue)
        try:
            yield 'event: refresh\ndata: {}\n\n'
            while not self.closed:
                try:
                    await asyncio.wait_for(queue.get(), 15)
                    yield 'event: refresh\ndata: {}\n\n'
                    await asyncio.sleep(.25)
                except asyncio.TimeoutError:
                    # Also refresh rolling time windows during idle periods.
                    yield 'event: heartbeat\ndata: {}\n\n'
        finally:
            self.listeners.discard(queue)


def read_data(config, operation, filters=None, before=None, request_id=None):
    """Run only in a worker thread with its own read-only snapshot connection."""
    uri = Path(config.database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        state = State.__new__(State)
        state.db = db
        if operation == "detail":
            rows = state.request_logs(request_id=request_id)["requests"]
            return rows[0] if rows else None
        start, end, route, backend, category, status, kind = filters
        clauses, args = ["r.ts>=?", "r.ts<?"], [start, end]
        for field, value in (("category", category), ("status", status), ("kind", kind)):
            if value:
                clauses.append(f"r.{field}=?")
                args.append(value)
        if route:
            clauses.append("EXISTS (SELECT 1 FROM routing_events e WHERE e.request_id=r.id AND e.route=?)")
            args.append(route)
        if backend:
            clauses.append("EXISTS (SELECT 1 FROM call_details d JOIN calls c ON c.id=d.call_id WHERE d.request_id=r.id AND c.backend=?)")
            args.append(backend)
        where = " AND ".join(clauses)
        if operation == "requests":
            if before:
                try:
                    stamp, ident = before.split(":", 1)
                    stamp = float(stamp)
                except ValueError:
                    raise ValueError("Invalid history cursor") from None
                where += " AND (r.ts<? OR (r.ts=? AND r.id<?))"
                args += [stamp, stamp, ident]
            rows = db.execute("SELECT r.id,r.ts FROM requests r WHERE " + where + " ORDER BY r.ts DESC,r.id DESC LIMIT 51", args).fetchall()
            items = [state.request_logs(request_id=r["id"])["requests"][0] for r in rows[:50]]
            cursor = f'{rows[49]["ts"]}:{rows[49]["id"]}' if len(rows) > 50 else None
            return {"requests": items, "next_cursor": cursor}
        counts = dict(db.execute("SELECT r.status,COUNT(*) FROM requests r WHERE " + where + " GROUP BY r.status", args).fetchall())
        # Aggregate calls before joining any events, avoiding fallback/event fanout.
        cte = """WITH selected AS (SELECT r.id FROM requests r WHERE """ + where + """), usage AS (
          SELECT c.*,d.model,d.token_source,d.cost_source,
          COALESCE(d.reported_input,d.estimated_input,0) AS input_tokens,
          COALESCE(d.reported_output,d.estimated_output,0) AS output_tokens,
          COALESCE(d.reported_total,COALESCE(d.reported_input,d.estimated_input,0)+COALESCE(d.reported_output,d.estimated_output,0)) AS total_tokens
          FROM calls c JOIN call_details d ON d.call_id=c.id JOIN selected s ON s.id=d.request_id)
        """
        sums = "COUNT(*) AS calls,COALESCE(SUM(input_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens,COALESCE(SUM(dollars),0) AS accounting_usd"
        def query(sql, extra=()):
            return [dict(r) for r in db.execute(cte + sql, [*args, *extra])]
        bucket = 3600 if end - start <= 2 * 86400 else max(86400, int((end-start)/86400/180 + 1)*86400)
        legacy = ["c.ts>=?", "c.ts<?", "NOT EXISTS (SELECT 1 FROM call_details d WHERE d.call_id=c.id)"]
        legacy_args = [start, end]
        for field, value in (("route", route), ("backend", backend), ("category", category)):
            if value:
                legacy.append(f"c.{field}=?"); legacy_args.append(value)
        legacy_row = dict(db.execute("SELECT COUNT(*) AS calls,COALESCE(SUM(dollars),0) AS accounting_usd FROM calls c WHERE " + " AND ".join(legacy), legacy_args).fetchone()) if not status and not kind else {"calls": 0, "accounting_usd": 0}
        return {"counts": counts, "totals": query("SELECT " + sums + " FROM usage")[0],
                "routes": query("SELECT route,backend,model," + sums + " FROM usage GROUP BY route,backend,model ORDER BY accounting_usd DESC"),
                "backends": query("SELECT backend," + sums + " FROM usage GROUP BY backend ORDER BY accounting_usd DESC"),
                "cost_sources": query("SELECT cost_source," + sums + " FROM usage GROUP BY cost_source"),
                "token_sources": query("SELECT token_source," + sums + " FROM usage GROUP BY token_source"),
                "series": query("SELECT CAST(ts / ? AS INTEGER)*? AS ts," + sums + " FROM usage GROUP BY 1 ORDER BY 1", (bucket, bucket)),
                "request_series": [dict(r) for r in db.execute("SELECT CAST(r.ts / ? AS INTEGER)*? AS ts,COUNT(*) AS requests FROM requests r WHERE " + where + " GROUP BY 1 ORDER BY 1", [bucket, bucket, *args])],
                "bucket_seconds": bucket, "start": start, "end": end, "legacy": legacy_row,
                "budgets": {"today": state.totals(State.boundaries()[0]), "month": state.totals(State.boundaries()[1]), "limits": config.limits.model_dump()},
                "options": {"routes": list(config.routes), "backends": list(config.backends), "categories": list(config.categories)},
                "generated_at": time.time()}


def create_dashboard(config, key, updates, runtime=None):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(request, call_next):
        if request.url.path.startswith("/api/"):
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not hmac.compare_digest(token.encode(), key.encode()):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                origin = request.headers.get('origin')
                expected = str(request.base_url).rstrip('/')
                if (origin is not None and origin != expected) or request.headers.get('sec-fetch-site') == 'cross-site':
                    return JSONResponse({'error': 'Cross-origin changes are not allowed'}, status_code=403)
        response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"})
        return response

    if config.dashboard.editor_enabled and runtime and config._source_path:
        from .admin import install_admin
        install_admin(app, runtime)
    if runtime:
        from .model_info import install_model_info
        install_model_info(app, runtime, updates.notify)

    @app.get('/api/features')
    async def features():
        return {'editor': hasattr(app.state, 'config_store'), 'model_explorer': hasattr(app.state, 'model_info')}

    @app.get("/")
    async def index():
        return FileResponse(ASSETS / "index.html")

    @app.get("/assets/{name}")
    async def asset(name: str):
        if name not in {"portal.js", "portal.css", "motion.js", "motion.css", "font-licenses.txt", "jetbrains-mono-latin-400-normal.woff2",
                        "inter-latin-400-normal.woff2", "inter-latin-500-normal.woff2",
                        "inter-latin-600-normal.woff2", "inter-latin-700-normal.woff2"}:
            raise HTTPException(404)
        return FileResponse(ASSETS / name)

    async def filtered(operation, start, end, route, backend, category, status, kind, before=None):
        end = end if end is not None else time.time() + 1
        start = start if start is not None else State.boundaries()[0]
        if not (0 <= start < end <= 253402300799):
            raise HTTPException(422, "Invalid UTC range")
        try:
            return await asyncio.to_thread(read_data, config, operation, (start, end, route, backend, category, status, kind), before)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/api/summary")
    async def summary(start: float | None = None, end: float | None = None, route: str | None = None,
                      backend: str | None = None, category: str | None = None, status: str | None = None, kind: str | None = None):
        return await filtered("summary", start, end, route, backend, category, status, kind)

    @app.get("/api/requests")
    async def requests(start: float | None = None, end: float | None = None, route: str | None = None,
                       backend: str | None = None, category: str | None = None, status: str | None = None,
                       kind: str | None = None, before: str | None = Query(None, max_length=100)):
        return await filtered("requests", start, end, route, backend, category, status, kind, before)

    @app.get("/api/requests/{ident}")
    async def detail(ident: str):
        row = await asyncio.to_thread(read_data, config, "detail", request_id=ident)
        if row is None:
            raise HTTPException(404)
        return row

    @app.get("/api/events")
    async def events(request: Request):
        return StreamingResponse(updates.stream(), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})
    return app


async def start_dashboard(config, state, runtime=None):
    """Failure is isolated from routing, including bind errors."""
    import uvicorn
    key = os.environ.get("PIRATEMAP_DASHBOARD_KEY", "")
    if len(key) < 24:
        LOG.error("Dashboard disabled: set PIRATEMAP_DASHBOARD_KEY to at least 24 characters")
        return None
    sock = None
    try:
        sock = socket.create_server((config.dashboard.host, 3183))
        updates = Updates()
        class DashboardServer(uvicorn.Server):
            @contextmanager
            def capture_signals(self):
                yield
        dashboard_app = create_dashboard(config, key, updates, runtime)
        server = DashboardServer(uvicorn.Config(dashboard_app, access_log=False, log_level="warning"))
        server.dashboard_updates = updates
        async def run():
            try:
                await server.serve(sockets=[sock])
            except (Exception, SystemExit):
                LOG.exception("Dashboard stopped; inference remains available")
            finally:
                state.dashboard_notify = None
                if hasattr(dashboard_app.state, 'auth_jobs'):
                    await dashboard_app.state.auth_jobs.close()
                if hasattr(dashboard_app.state, 'model_info'):
                    await dashboard_app.state.model_info.close()
                sock.close()
        task = asyncio.create_task(run())
        state.dashboard_notify = updates.notify
        LOG.warning("Dashboard enabled on %s:3183", config.dashboard.host)
        return server, task
    except Exception:
        if sock is not None:
            sock.close()
        LOG.exception("Dashboard could not start; inference remains available")
        return None


async def stop_dashboard(handle):
    if handle:
        server, task = handle
        server.dashboard_updates.closed = True
        server.dashboard_updates.notify()
        server.should_exit = True
        try:
            await asyncio.wait_for(task, 3)
        except asyncio.TimeoutError:
            pass

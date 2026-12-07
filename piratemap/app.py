import hashlib
import hmac
import json
import os
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, Request, Query
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .config import load_config
from .engine import Engine, RoutingError, aggregate, session_key
from .providers import Providers, UpstreamError
from .state import State
from . import __version__
from .runtime import Runtime, RuntimeMiddleware, RuntimeView


class Message(BaseModel):
    model_config = ConfigDict(extra="allow")
    role: Literal["system", "developer", "user", "assistant", "tool"]
    content: str | list[dict] | None = None


class Completion(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: str = "piratemap-auto"
    messages: list[Message] = Field(min_length=1)
    stream: bool = False
    max_tokens: int | None = Field(default=None, gt=0)
    max_completion_tokens: int | None = Field(default=None, gt=0)
    n: Literal[1] = 1


def create_app(config=None, providers=None, state=None, api_key=None):
    config = config or load_config(os.environ.get("PIRATEMAP_CONFIG", os.environ.get("ROUTER_CONFIG", "config.yaml")))
    api_key = api_key or os.environ.get("PIRATEMAP_API_KEY", os.environ.get("ROUTER_API_KEY"))
    if not api_key or len(api_key) < 24:
        raise RuntimeError("Set a random PIRATEMAP_API_KEY of at least 24 characters")
    state = state or State(config.database)
    credentials = None
    if config._source_path:
        from .credential_store import SecretStore
        credentials = SecretStore(config._source_path).resolve(config)
    runtime = Runtime(config, state, providers, credentials)
    config, providers, engine = (RuntimeView(runtime, name) for name in ('config', 'providers', 'engine'))

    @asynccontextmanager
    async def lifespan(app):
        state.recover_requests()
        dashboard = None
        if config.dashboard.enabled:
            from .dashboard import start_dashboard
            dashboard = await start_dashboard(config, state, runtime=runtime)
        try:
            yield
        finally:
            if dashboard:
                from .dashboard import stop_dashboard
                await stop_dashboard(dashboard)
            await runtime.close()

    app = FastAPI(title="PirateMap", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.engine = engine
    app.state.runtime = runtime

    @app.middleware("http")
    async def auth_and_limits(request, call_next):
        if request.url.path != "/health":
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not hmac.compare_digest(token.encode(), api_key.encode()):
                return JSONResponse({"error": {"message": "Unauthorized"}}, status_code=401)
        return await call_next(request)

    # The outer ASGI wrapper holds the generation until every streaming chunk
    # has been sent (BaseHTTPMiddleware alone releases it too early).
    app.add_middleware(RuntimeMiddleware, runtime=runtime)

    async def read(request):
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > config.limits.max_body_bytes:
                raise RoutingError("Request too large", 413)
        try:
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except ValueError:
            raise RoutingError("Expected a JSON object", 400) from None

    @app.exception_handler(RoutingError)
    async def routing_error(request, exc):
        ident = getattr(request.state, "trace_id", None)
        return JSONResponse({"error": {"message": str(exc), "type": exc.code, "context": exc.details}}, status_code=exc.status,
                            headers={"x-router-request-id": ident} if ident else None)

    @app.get("/health")
    async def health():
        return {"status": "ok", "name": "PirateMap", "version": __version__}

    @app.get("/v1/models")
    async def models():
        return {"object": "list", "data": [{"id": name, "object": "model", "owned_by": "piratemap"}
                for name in ["piratemap-auto", *["piratemap/" + k for k in config.categories]]]}

    @app.get("/v1/router/status")
    async def status():
        return {**state.status(), "limits": config.limits.model_dump(),
                "classifier": {"mode": config.classifier.mode, "route": config.classifier.route,
                               "fallback_route": config.classifier.fallback_route,
                               "probability_threshold": config.classifier.probability_threshold},
                "model_capabilities": {name: await engine.capabilities.get(name, refresh=False) for name in config.routes},
                "backends": {k: {"enabled": v.enabled, "subscription": v.subscription,
                                 "quota_used_percent": await providers.quota(k) if v.enabled and v.subscription else None}
                             for k, v in config.backends.items()}}

    @app.get("/v1/router/logs")
    async def logs(limit: int = Query(20, ge=1, le=200), after: int | None = Query(None, ge=0),
                   request_id: str | None = None, route: str | None = None, status: str | None = None):
        return state.request_logs(limit, after, request_id, route, status)

    @app.post("/v1/router/outcomes")
    async def outcomes(request: Request):
        data = await read(request)
        if not isinstance(data.get("session_id"), str) or not isinstance(data.get("event_id"), str) or type(data.get("success")) is not bool:
            raise RoutingError("session_id, unique event_id, and boolean success are required", 400)
        try:
            changed = state.outcome(session_key(data["session_id"]), data["event_id"], data["success"])
        except ValueError as exc:
            raise RoutingError(str(exc), 404) from None
        return {"recorded": changed}

    def validate(data):
        try:
            return Completion.model_validate(data).model_dump(exclude_none=True)
        except ValidationError:
            # Do not echo validation inputs: prompts may contain secrets.
            raise RoutingError("Invalid chat request schema", 400) from None

    def begin_trace(request, kind):
        session = session_key(request.headers.get("x-piratemap-session-id", request.headers.get("x-hermes-session-id", "")))
        ident = state.begin_request(kind, session)
        state.event(ident, 'configuration', detail=runtime.selected().revision)
        request.state.trace_id = ident
        return ident, session

    def record_alias(ident, body):
        alias = body.get("model", "piratemap-auto")
        allowed = {"piratemap-auto", "hermes-auto", *[prefix + k for prefix in ("piratemap/", "hermes/") for k in config.categories]}
        state.update_request(ident, alias=alias if alias in allowed else "<unknown>")

    def failure_status(exc):
        if not isinstance(exc, Exception):
            return "interrupted"
        return "rejected" if isinstance(exc, RoutingError) and exc.status < 500 else "failed"

    @app.post("/v1/router/preview")
    async def preview(request: Request):
        ident, session = begin_trace(request, "preview")
        try:
            data = await read(request)
            # Preview never invokes a billable classifier unless explicitly requested.
            invoke = data.pop("invoke_classifier", False) is True
            body = validate(data)
            record_alias(ident, body)
            decision = await engine.choose(body, session, invoke, ident)
            category = config.categories[decision.category]
            contexts = [await engine.context_details(route, body) for route in category.routes]
            for context in contexts:
                state.event(ident, 'context', context['route'], json.dumps(context))
            state.end_request(ident, "completed")
            return JSONResponse({"category": decision.category, "reason": decision.reason, "effort": category.effort,
                    "candidate_routes": category.routes, "context": contexts,
                    "classifier_invoked_if_needed": invoke}, headers={"x-router-request-id": ident})
        except BaseException as exc:
            state.end_request(ident, failure_status(exc), type(exc).__name__)
            raise

    @app.post("/v1/chat/completions")
    async def completions(request: Request):
        request_id, session = begin_trace(request, "completion")
        acquired = False
        try:
            body = validate(await read(request))
            record_alias(request_id, body)
            await engine.inflight.acquire()
            acquired = True
            decision = await engine.choose(body, session, request_id=request_id)
            route, ident, stream = await engine.start(body, decision)
        except BaseException as exc:
            if acquired:
                engine.inflight.release()
            state.end_request(request_id, failure_status(exc), type(exc).__name__)
            raise
        headers = {"x-router-category": decision.category, "x-router-route": route,
                   "x-router-request-id": request_id, "x-router-call-id": ident, "x-router-reason": decision.reason}
        if not body.get("stream"):
            result_status = "interrupted"
            try:
                result = aggregate([item async for item in stream])
                result_status = "completed"
                return JSONResponse(result, headers=headers)
            except UpstreamError:
                result_status = "failed"
                raise RoutingError("Upstream failed; request was not replayed", 502) from None
            finally:
                await stream.aclose()
                state.end_request(request_id, result_status)
                engine.inflight.release()

        async def events():
            result_status = "interrupted"
            try:
                async for item in stream:
                    yield "data: " + json.dumps(item, separators=(",", ":")) + "\n\n"
                result_status = "completed"
                yield "data: [DONE]\n\n"
            except UpstreamError:
                result_status = "failed"
                yield 'data: {"error":{"message":"Upstream stream interrupted; no replay attempted","type":"upstream_error"}}\n\n'
            finally:
                await stream.aclose()
                state.end_request(request_id, result_status)
                engine.inflight.release()
        return StreamingResponse(events(), media_type="text/event-stream", headers={**headers, "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app

import hashlib
import hmac
import json
import os
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .config import load_config
from .engine import Engine, RoutingError, aggregate, session_key
from .providers import Providers, UpstreamError
from .state import State
from . import __version__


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
    providers = providers or Providers(config)
    engine = Engine(config, state, providers)

    @asynccontextmanager
    async def lifespan(app):
        yield
        await providers.close()

    app = FastAPI(title="PirateMap", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.engine = engine

    @app.middleware("http")
    async def auth_and_limits(request, call_next):
        if request.url.path != "/health":
            token = request.headers.get("authorization", "").removeprefix("Bearer ")
            if not hmac.compare_digest(token.encode(), api_key.encode()):
                return JSONResponse({"error": {"message": "Unauthorized"}}, status_code=401)
        return await call_next(request)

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
        return JSONResponse({"error": {"message": str(exc), "type": "routing_error"}}, status_code=exc.status)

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
                "classifier": {"mode": config.classifier.mode, "route": config.classifier.route},
                "backends": {k: {"enabled": v.enabled, "subscription": v.subscription,
                                 "quota_used_percent": await providers.quota(k) if v.enabled and v.subscription else None}
                             for k, v in config.backends.items()}}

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

    @app.post("/v1/router/preview")
    async def preview(request: Request):
        data = await read(request)
        # Preview never invokes a billable classifier unless explicitly requested.
        invoke = data.pop("invoke_classifier", False) is True
        body = validate(data)
        decision = await engine.choose(body, session_key(request.headers.get("x-piratemap-session-id", request.headers.get("x-hermes-session-id", ""))), invoke)
        category = config.categories[decision.category]
        return {"category": decision.category, "reason": decision.reason, "effort": category.effort,
                "candidate_routes": category.routes, "classifier_invoked_if_needed": invoke}

    @app.post("/v1/chat/completions")
    async def completions(request: Request):
        body = validate(await read(request))
        session = session_key(request.headers.get("x-piratemap-session-id", request.headers.get("x-hermes-session-id", "")))
        await engine.inflight.acquire()
        try:
            decision = await engine.choose(body, session)
            route, ident, stream = await engine.start(body, decision)
        except BaseException:
            engine.inflight.release()
            raise
        headers = {"x-router-category": decision.category, "x-router-route": route,
                   "x-router-request-id": ident, "x-router-reason": decision.reason}
        if not body.get("stream"):
            try:
                return JSONResponse(aggregate([item async for item in stream]), headers=headers)
            except UpstreamError:
                raise RoutingError("Upstream failed; request was not replayed", 502) from None
            finally:
                await stream.aclose()
                engine.inflight.release()

        async def events():
            try:
                async for item in stream:
                    yield "data: " + json.dumps(item, separators=(",", ":")) + "\n\n"
                yield "data: [DONE]\n\n"
            except UpstreamError:
                yield 'data: {"error":{"message":"Upstream stream interrupted; no replay attempted","type":"upstream_error"}}\n\n'
            finally:
                await stream.aclose()
                engine.inflight.release()
        return StreamingResponse(events(), media_type="text/event-stream", headers={**headers, "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app

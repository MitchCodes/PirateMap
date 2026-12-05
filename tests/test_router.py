import asyncio
import json
from pathlib import Path
import pytest
import httpx
from piratemap.config import load_config
from piratemap.state import State, BudgetExceeded
from piratemap.engine import Engine, RoutingError, aggregate, session_key
from piratemap.providers import UpstreamError
from piratemap.providers import compatible_payload
from piratemap.app import create_app


KEY = "test-key-that-is-long-enough-for-router"
BODY = {"model": "hermes/simple", "messages": [{"role": "user", "content": "Hello"}], "max_tokens": 20}


class FakeProviders:
    def __init__(self):
        self.used = 10
        self.called = []
        self.errors = {}
        self.classification = '{"category":"script","confidence":0.95}'
        self.closed = 0
        self.missing_usage = False

    async def close(self):
        pass

    async def refresh_catalog(self):
        pass

    async def quota(self, backend):
        return self.used

    def prices(self, route):
        return 0.1, 0.5

    async def chunks(self, route, body):
        self.called.append((route, body))
        try:
            if route in self.errors:
                raise UpstreamError(self.errors[route])
            yield {"id": "a", "model": route, "choices": [{"index": 0, "delta": {"content": self.classification if route == "classifier-paid" else "OK"}, "finish_reason": None}]}
            yield {"id": "a", "model": route, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            if not self.missing_usage:
                yield {"id": "a", "model": route, "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "cost": 0.00001}}
        finally:
            self.closed += 1


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = load_config(str(Path(__file__).parents[1] / "config.example.yaml"))
    # Exercise legacy chat-only configurations in this suite.
    cfg.classifier.route = "classifier-paid"
    cfg.classifier.fallback_route = None
    cfg.database = str(tmp_path / "router.db")
    cfg.backends["chatgpt"].enabled = True
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    state = State(cfg.database)
    providers = FakeProviders()
    return cfg, state, providers, Engine(cfg, state, providers)


async def run(engine, body=BODY, session="s"):
    decision = await engine.choose(body, session)
    route, ident, stream = await engine.start(body, decision)
    return route, ident, [item async for item in stream]


async def test_subscription_first(setup):
    cfg, state, p, engine = setup
    route, ident, chunks = await run(engine)
    assert route == "luna-sub"
    assert state.status()["today"] == {"usd": 0, "tokens": 12}


async def test_claude_before_paid_and_reserve_fallback(setup):
    cfg, state, p, engine = setup
    cfg.backends['claude_subscription'].enabled = True
    body = {**BODY, 'model': 'hermes/script'}
    assert (await run(engine, body))[0] == 'sonnet-claude'
    p.used = 80
    assert (await run(engine, body))[0] == 'deepseek-paid'
    p.used = None
    assert (await run(engine, body))[0] == 'deepseek-paid'


async def test_reserve_threshold_falls_back(setup):
    cfg, state, p, engine = setup
    p.used = 80
    assert (await run(engine))[0] == "luna-paid"


async def test_unknown_quota_can_skip(setup):
    cfg, state, p, engine = setup
    p.used = None
    cfg.backends["chatgpt"].unknown_quota = "skip"
    assert (await run(engine))[0] == "luna-paid"


async def test_local_token_limit_with_unknown_quota(setup):
    cfg, state, p, engine = setup
    p.used = None
    cfg.backends["chatgpt"].daily_token_limit = 1
    assert (await run(engine))[0] == "luna-paid"


async def test_measured_quota_policy_uses_local_cap_only_when_unknown(setup):
    cfg, state, p, engine = setup
    backend = cfg.backends['chatgpt']
    backend.daily_token_limit = 1
    backend.token_limit_policy = 'unknown_quota'
    assert (await run(engine))[0] == 'luna-sub'
    p.used = 80
    assert (await run(engine))[0] == 'luna-paid'
    p.used = None
    assert (await run(engine))[0] == 'luna-paid'


async def test_subscription_reserves_token_estimate_paid_keeps_byte_bound(setup):
    from piratemap.engine import context_estimate, input_bound
    cfg, state, p, engine = setup
    body = {**BODY, 'messages': [{'role': 'user', 'content': 'hello world ' * 1000}]}
    ident, payload = await engine.prepare('luna-sub', body, 'simple', '', 'test')
    reserved = state.db.execute('SELECT tokens FROM calls WHERE id=?', (ident,)).fetchone()[0]
    assert reserved == context_estimate(body) + body['max_tokens']
    assert reserved < input_bound(body)
    ident, _ = await engine.prepare('luna-paid', body, 'simple', '', 'test')
    assert state.db.execute('SELECT tokens FROM calls WHERE id=?', (ident,)).fetchone()[0] == input_bound(body) + body['max_tokens']


@pytest.mark.parametrize('status', [400, 404, 422])
async def test_request_rejection_does_not_poison_route(setup, status):
    cfg, state, p, engine = setup
    p.errors['luna-sub'] = status
    assert (await run(engine))[0] == 'luna-paid'
    assert 'luna-sub' not in engine.cooldowns
    p.errors.clear()
    assert (await run(engine))[0] == 'luna-sub'


@pytest.mark.parametrize('model', ['gpt-6-luna', 'github_copilot/gpt-6-luna', 'openai/gpt-6.2-sol', 'openai/gpt-5.4'])
def test_reasoning_gpt_approval_payload_normalizes_sampling(model):
    body = {'temperature': 0, 'top_p': 0.5, 'reasoning_effort': 'medium', 'max_tokens': 16}
    normalized = compatible_payload(model, body)
    assert normalized == {'reasoning_effort': 'medium', 'max_tokens': 16}
    assert body['temperature'] == 0
    assert compatible_payload(model, {**body, 'reasoning_effort': 'none'})['temperature'] == 0
    assert compatible_payload('anthropic/claude-haiku-5.5', body) == body


async def test_paid_disabled_stops_before_call(setup):
    cfg, state, p, engine = setup
    p.used = 99
    cfg.limits.daily_usd = 0
    with pytest.raises(RoutingError):
        await run(engine)
    assert not p.called


def test_atomic_reserve_and_restart(setup):
    cfg, state, p, engine = setup
    first = state.reserve("paid", "r", "c", "s", 0.6, 100, cfg.limits)
    other = State(cfg.database)
    with pytest.raises(BudgetExceeded):
        other.reserve("paid", "r", "c", "s", 0.6, 100, cfg.limits)
    assert other.status()["today"]["usd"] == 0.6
    state.finish(first, "ok", 0.1, 10)
    other.reserve("paid", "r", "c", "s", 0.6, 100, cfg.limits)


def test_month_budget_independent(setup):
    cfg, state, p, engine = setup
    cfg.limits.monthly_usd = 0.2
    with pytest.raises(BudgetExceeded):
        state.reserve("b", "r", "c", "s", 0.3, 1, cfg.limits)
    assert state.status()["today"]["usd"] == 0


async def test_rejected_route_retries_before_stream(setup):
    cfg, state, p, engine = setup
    p.errors["luna-sub"] = 429
    assert (await run(engine))[0] == "luna-paid"
    assert "luna-sub" in engine.cooldowns
    assert state.db.execute("SELECT dollars,tokens FROM calls WHERE route='luna-sub'").fetchone()[:] == (0, 0)


async def test_uncertain_usage_keeps_reserve(setup):
    cfg, state, p, engine = setup
    p.missing_usage = True
    p.used = 90
    await run(engine)
    assert state.status()["today"]["usd"] > 0
    assert state.status()["recent"][0]["status"] == "ok_usage_unknown"


async def test_model_classifier_custom_category(setup):
    cfg, state, p, engine = setup
    decision = await engine.choose({**BODY, "model": "hermes-auto"})
    assert decision.category == "script"
    assert decision.reason == "decision_model"
    assert state.status()["today"]["usd"] > 0


async def test_classifier_invalid_output_falls_back(setup):
    cfg, state, p, engine = setup
    p.classification = '{"category":"invented","confidence":1}'
    decision = await engine.choose({**BODY, "model": "hermes-auto"})
    assert decision.category == "technical"


@pytest.mark.parametrize("answer", ['[]', 'null', '{"category":"script","confidence":3}', '{"category":"script","confidence":"invalid"}'])
async def test_classifier_wrong_shape_falls_back(setup, answer):
    cfg, state, p, engine = setup
    p.classification = answer
    decision = await engine.choose({**BODY, "model": "hermes-auto"})
    assert decision.category == "technical"


async def test_classifier_timeout_closes_stream(setup):
    cfg, state, p, engine = setup
    cfg.classifier.timeout_seconds = 0.01
    closed = []
    async def slow(route, body):
        try:
            await asyncio.sleep(1)
            yield {}
        finally:
            closed.append(True)
    p.chunks = slow
    decision = await engine.choose({**BODY, "model": "hermes-auto"})
    assert decision.reason == "classifier_unavailable_or_uncertain"
    assert closed


async def test_affinity_avoids_classifying_tool_loop(setup):
    cfg, state, p, engine = setup
    body = {**BODY, "model": "hermes-auto"}
    await run(engine, body)
    continuation = {**body, "messages": body["messages"] + [{"role": "assistant", "content": "working"}, {"role": "tool", "tool_call_id": "a", "content": "result"}]}
    result = await engine.choose(continuation, "s")
    assert result.reason == "tool_sequence_affinity"
    assert sum(r == "classifier-paid" for r, b in p.called) == 1


async def test_new_user_turn_reclassifies(setup):
    cfg, state, p, engine = setup
    await run(engine, {**BODY, "model": "hermes-auto"})
    result = await engine.choose({"model": "hermes-auto", "messages": [{"role": "user", "content": "New question"}]}, "s")
    assert result.reason == "decision_model"


async def test_image_overrides_classifier(setup):
    cfg, state, p, engine = setup
    body = {"model": "hermes-auto", "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://example.test/a.png"}}]}]}
    assert (await engine.choose(body)).category == "screenshot"
    assert not p.called
    body["model"] = "hermes/logs"
    with pytest.raises(RoutingError):
        await run(engine, body)


async def test_old_image_does_not_force_new_task_to_haiku(setup):
    cfg, state, p, engine = setup
    p.classification = '{"category":"feature","confidence":0.9}'
    body = {"model": "hermes-auto", "messages": [
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://example.test/a.png"}}]},
        {"role": "assistant", "content": "This is the screenshot."},
        {"role": "user", "content": "Now implement a complex backend feature."}]}
    assert (await engine.choose(body)).category == "feature"


async def test_reported_failures_escalate_and_deduplicate(setup):
    cfg, state, p, engine = setup
    await run(engine)
    assert state.outcome("s", "event1", False)
    assert not state.outcome("s", "event1", False)
    assert (await engine.choose({**BODY, "model": "hermes-auto"}, "s")).category != "escalation"
    state.outcome("s", "event2", False)
    assert (await engine.choose({**BODY, "model": "hermes-auto"}, "s")).category == "escalation"
    state.outcome("s", "event3", True)
    assert state.session("s")["failures"] == 0


async def test_router_owns_effort(setup):
    cfg, state, p, engine = setup
    await run(engine, {**BODY, "reasoning_effort": "ultra"})
    assert p.called[-1][1]["reasoning_effort"] == "low"


async def test_keyword_rules_do_not_use_tool_output(setup):
    cfg, state, p, engine = setup
    cfg.categories["escalation"].keywords = ["escalate"]
    cfg.classifier.mode = "rules"
    result = await engine.choose({"model": "hermes-auto", "messages": [{"role": "user", "content": "hello"}, {"role": "tool", "content": "escalate"}]})
    assert result.category == "technical"


def test_tool_call_aggregation():
    chunks = [
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_123", "function": {"name": "echo", "arguments": '{"x":'}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]}, "finish_reason": "tool_calls"}]},
        {"id": "x", "model": "m", "choices": [], "usage": {"total_tokens": 5}},
    ]
    answer = aggregate(chunks)
    call = answer["choices"][0]["message"]["tool_calls"][0]
    assert call == {"id": "call_123", "type": "function", "function": {"name": "echo", "arguments": '{"x":1}'}}
    assert answer["choices"][0]["finish_reason"] == "tool_calls"


def test_reasoning_delta_aggregation():
    chunks = [{"choices": [{"delta": {"reasoning_details": [{"type": "reasoning.text", "index": 0, "text": part}]}}]} for part in ["one ", "two"]]
    assert aggregate(chunks)["choices"][0]["message"]["reasoning_details"] == [{"type": "reasoning.text", "index": 0, "text": "one two"}]


async def test_midstream_error_no_replay(setup):
    cfg, state, p, engine = setup
    called = []
    async def broken(route, body):
        called.append(route)
        yield {"choices": [{"delta": {"content": "partial"}}]}
        raise UpstreamError(502)
    p.chunks = broken
    with pytest.raises(UpstreamError):
        await run(engine)
    assert called == ["luna-sub"]
    assert state.status()["recent"][0]["status"].startswith("interrupted")


async def test_api_auth_validation_preview_and_stream(setup):
    cfg, state, p, engine = setup
    app = create_app(cfg, p, state, KEY)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/v1/models")).status_code == 401
        client.headers["Authorization"] = "Bearer " + KEY
        assert (await client.post("/v1/chat/completions", json={"messages": [], "n": 2})).status_code == 400
        r = await client.post("/v1/router/preview", json={**BODY, "model": "hermes-auto"})
        assert r.status_code == 200 and not p.called
        r = await client.post("/v1/chat/completions", json=BODY)
        assert r.json()["choices"][0]["message"]["content"] == "OK"
        assert r.headers["x-router-route"] == "luna-sub"
        r = await client.post("/v1/chat/completions", json={**BODY, "stream": True})
        assert r.text.endswith("data: [DONE]\n\n")


def test_invalid_config_reference_fails(setup):
    cfg, *_ = setup
    raw = cfg.model_dump()
    raw["categories"]["simple"]["routes"] = ["missing"]
    with pytest.raises(ValueError):
        type(cfg).model_validate(raw)


async def test_body_limit(setup):
    cfg, state, p, engine = setup
    cfg.limits.max_body_bytes = 10
    app = create_app(cfg, p, state, KEY)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"Authorization": "Bearer " + KEY}) as client:
        assert (await client.post("/v1/chat/completions", json=BODY)).status_code == 413

async def test_copilot_stream_requests_usage(setup, monkeypatch):
    import sys
    from types import SimpleNamespace
    from piratemap.providers import Providers
    cfg, state, fake, engine = setup
    received = {}
    closed = []
    class Stream:
        def __aiter__(self):
            async def items():
                yield SimpleNamespace(model_dump=lambda **kwargs: {"choices": [], "usage": {"total_tokens": 31}})
            return items()
        async def aclose(self):
            closed.append(True)
    async def complete(**kwargs):
        received.update(kwargs)
        return Stream()
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=complete))
    providers = Providers(cfg)
    try:
        chunks = [chunk async for chunk in providers.chunks("haiku-copilot", BODY)]
        assert received["stream_options"] == {"include_usage": True}
        assert chunks[0]["usage"]["total_tokens"] == 31
        assert closed
    finally:
        await providers.close()

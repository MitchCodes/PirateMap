import asyncio
import json
import httpx
import pytest
from piratemap.providers import Providers, UpstreamError
from test_router import setup, BODY, run


@pytest.fixture
def hybrid(setup):
    cfg, state, provider, engine = setup
    cfg.classifier.route = "classifier-jev"
    cfg.classifier.fallback_route = "classifier-paid"
    provider.result = {"answers": {"category": {"choice": "script", "probabilities": {"script": .95}}},
                       "usage": {"input_tokens": 100, "output_tokens": 9, "cost": .0000042}}
    async def decision(route, payload):
        provider.called.append((route, payload))
        if isinstance(provider.result, BaseException):
            raise provider.result
        return provider.result
    provider.decision = decision
    provider.prices = lambda route: (.042, 0) if route == "classifier-jev" else (1, 5)
    return setup


async def test_primary_decision_accounting_and_privacy(hybrid):
    cfg, state, p, engine = hybrid
    result = await engine.choose({**BODY, "model": "piratemap-auto"})
    assert result.category == "script"
    assert [r for r, _ in p.called] == ["classifier-jev"]
    assert state.status()["today"] == {"usd": .0000042, "tokens": 109}
    assert state.status()["recent"][0]["status"] == "ok"
    sent = p.called[0][1]
    assert sent["questions"]["category"]["type"] == "choice"
    assert "at least two failed attempts" in sent["questions"]["category"]["instructions"]
    assert "logs" not in sent["questions"]["category"]["criteria"]


@pytest.mark.parametrize("answer", [
    {"answers": {"category": {"choice": "script", "probabilities": {"script": .79}}}},
    {"answers": {"category": {"choice": "invented", "probabilities": {"invented": 1}}}},
    {"answers": None}, {"answers": {"category": []}},
    {"answers": {"category": {"choice": "script", "probabilities": {"script": True}}}},
    UpstreamError(429), UpstreamError(502), TimeoutError(),
])
async def test_primary_uncertain_invalid_or_unavailable_falls_back(hybrid, answer):
    cfg, state, p, engine = hybrid
    p.result = answer
    result = await engine.choose({**BODY, "model": "piratemap-auto"})
    assert result.category == "script" and result.reason == "decision_model_fallback"
    assert [r for r, _ in p.called] == ["classifier-jev", "classifier-paid"]
    assert all(row["status"] != "reserved" for row in state.status()["recent"])


async def test_both_fail_and_budget_prevents_paid_calls(hybrid):
    cfg, state, p, engine = hybrid
    p.result = UpstreamError(502)
    p.classification = "invalid JSON"
    result = await engine.choose({**BODY, "model": "piratemap-auto"})
    assert result.category == "technical"
    cfg.limits.daily_usd = 0
    p.called.clear()
    result = await engine.choose({**BODY, "model": "piratemap-auto"})
    assert result.category == "technical" and not p.called


async def test_primary_timeout_allows_fallback(hybrid):
    cfg, state, p, engine = hybrid
    cfg.classifier.timeout_seconds = .01
    closed = []
    async def slow(*args):
        try:
            await asyncio.sleep(1)
        finally:
            closed.append(True)
    p.decision = slow
    result = await engine.choose({**BODY, "model": "piratemap-auto"})
    assert result.reason == "decision_model_fallback" and closed


async def test_new_task_does_not_inherit_failure_count(setup):
    cfg, state, p, engine = setup
    await run(engine)
    state.outcome("s", "first", False)
    state.outcome("s", "second", False)
    body = {"model": "piratemap-auto", "messages": [{"role": "user", "content": "Explain semaphores"}]}
    p.classification = '{"category":"technical","confidence":.99}'.replace(':.99', ':0.99')
    result = await engine.choose(body, "s")
    assert result.category == "technical" and result.reason == "decision_model"
    await run(engine, body)
    assert state.session("s")["failures"] == 0


async def test_decision_transport(hybrid):
    cfg, state, fake, engine = hybrid
    provider = Providers(cfg)
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=fake.result)
    await provider.http.aclose()
    provider.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        result = await provider.decision("classifier-jev", {"state": "example", "questions": {}})
        assert result == fake.result
        assert str(seen[0].url) == "https://openrouter.ai/api/alpha/decisions"
        assert json.loads(seen[0].content)["model"] == "typesafe/jev-1.14"
        assert seen[0].headers["Authorization"] == "Bearer dummy"
    finally:
        await provider.close()


async def test_probability_not_confidence_and_linked_fallback_usage(hybrid):
    cfg, state, p, engine = hybrid
    ident = state.begin_request("preview")
    p.result["answers"]["category"]["probabilities"]["script"] = .8
    p.result["answers"]["category"]["confidence"] = .01
    result = await engine.choose({**BODY, "model": "piratemap-auto"}, request_id=ident)
    assert result.reason == "decision_model"
    assert len(p.called) == 1
    p.result["answers"]["category"]["probabilities"]["script"] = .7
    await engine.choose({**BODY, "model": "piratemap-auto"}, request_id=ident)
    rows = state.db.execute("SELECT * FROM call_details WHERE request_id=?", (ident,)).fetchall()
    assert len(rows) == 3
    assert state.status()["today"]["tokens"] == 230


@pytest.mark.parametrize("change", ["unknown_fallback", "same_fallback", "solver_decisions", "wrong_backend"])
def test_invalid_decision_configuration(hybrid, change):
    from piratemap.config import Config
    cfg, _, _, _ = hybrid
    data = cfg.model_dump()
    if change == "unknown_fallback": data["classifier"]["fallback_route"] = "missing"
    if change == "same_fallback": data["classifier"]["fallback_route"] = "classifier-jev"
    if change == "solver_decisions": data["categories"]["simple"]["routes"] = ["classifier-jev"]
    if change == "wrong_backend": data["routes"]["classifier-jev"]["backend"] = "chatgpt"
    with pytest.raises(ValueError): Config.model_validate(data)

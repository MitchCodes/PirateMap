import asyncio
import json
import time

import httpx
import pytest

from piratemap.context import Capabilities, admission, estimate, normalize
from piratemap.engine import RoutingError, context_estimate
from piratemap.providers import Providers, UpstreamError
from piratemap.provider_errors import is_context_error
from piratemap.state import State
from test_router import setup, BODY, run
from test_router import KEY
from piratemap.app import create_app


def caps(**values):
    return normalize(values, 'test_catalog')


@pytest.mark.parametrize('offset,expected', [(-1, False), (0, True), (1, True)])
def test_total_window_boundary_reserves_output(setup, offset, expected):
    cfg, _, _, _ = setup
    base = admission(cfg, 'luna-paid', BODY, caps())
    total = base['estimated_input_tokens'] + base['buffer_tokens'] + base['output_allowance']
    assert admission(cfg, 'luna-paid', BODY, caps(context_window_tokens=total + offset))['fits'] is expected


def test_input_and_output_caps_are_separate(setup):
    cfg, _, _, _ = setup
    base = admission(cfg, 'luna-paid', BODY, caps(max_output_tokens=5))
    assert base['output_allowance'] == 5
    required = base['estimated_input_tokens'] + base['buffer_tokens']
    assert admission(cfg, 'luna-paid', BODY, caps(max_input_tokens=required))['fits']
    assert not admission(cfg, 'luna-paid', BODY, caps(max_input_tokens=required-1))['fits']


async def test_large_request_unknown_limits_and_explicit_cap(setup):
    cfg, state, provider, engine = setup
    body = {**BODY, 'messages': [{'role': 'user', 'content': 'hello ' * 80000}]}
    assert context_estimate(body) > 100000
    detail = await engine.context_details('luna-paid', body)
    assert detail['fits'] and detail['decision'] == 'provider_decides'
    cfg.routes['luna-paid'].context_window_tokens = 200000
    assert (await engine.context_details('luna-paid', body))['fits']
    cfg.routes['luna-paid'].max_input_tokens = 70000
    with pytest.raises(RoutingError) as exc:
        await engine.prepare('luna-paid', body, 'simple', '', 'test')
    assert exc.value.code == 'context_length_exceeded'
    assert state.status()['today']['usd'] == 0
    assert not provider.called


def test_images_not_tokenized_as_base64_and_tools_counted():
    first = {'messages': [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,abc'}}]}]}
    second = json.loads(json.dumps(first))
    second['messages'][0]['content'][0]['image_url']['url'] += 'A' * 100000
    assert estimate(first, 'unknown', 'openai') == estimate(second, 'unknown', 'openai')
    second['tools'] = [{'type': 'function', 'function': {'name': 'read', 'description': 'tool schema ' * 1000}}]
    assert estimate(second, 'unknown', 'openai')[0] > estimate(first, 'unknown', 'openai')[0]
    assert len(first['messages'][0]['content'][0]['image_url']['url']) < 100


async def test_cache_concurrency_persistence_and_backend_identity(setup):
    cfg, state, provider, engine = setup
    calls = []
    async def discover(backend):
        calls.append(backend)
        await asyncio.sleep(.01)
        return {'openai/gpt-6-luna': {'context_window_tokens': 200000, 'source': 'account_catalog'}}
    provider.discover_capabilities = discover
    rows = await asyncio.gather(*[engine.capabilities.get('luna-paid') for _ in range(10)])
    assert calls == ['openrouter']
    assert all(r['context_window_tokens'] == 200000 for r in rows)
    cfg.routes['luna-paid'].context_window_tokens = 150000
    assert (await engine.capabilities.get('luna-paid'))['context_window_tokens'] == 150000
    other = State(cfg.database)
    restarted = Capabilities(cfg, other, provider)
    assert (await restarted.get('luna-paid'))['context_window_tokens'] == 150000
    assert len(calls) == 1
    cfg.routes['luna-sub'].model = 'openai/gpt-6-luna'
    assert (await restarted.get('luna-sub', refresh=False))['context_window_tokens'] is None
    other.db.close()


async def test_stale_cache_then_unknown_and_failure_backoff(setup):
    cfg, state, provider, engine = setup
    state.cache_capabilities('openrouter', {'openai/gpt-6-luna': caps(context_window_tokens=200000)}, time.time()-7200)
    calls = []
    async def fail(backend):
        calls.append(backend)
        raise RuntimeError('sensitive provider error')
    provider.discover_capabilities = fail
    result = await engine.capabilities.get('luna-paid')
    assert result['stale'] and result['context_window_tokens'] == 200000
    await engine.capabilities.get('luna-paid')
    assert len(calls) == 1
    state.cache_capabilities('openrouter', {'openai/gpt-6-luna': caps(context_window_tokens=200000)}, time.time()-90000)
    result = await engine.capabilities.get('luna-paid')
    assert result['context_window_tokens'] is None and result['source'] == 'unknown'


async def test_preview_details_and_all_context_failures(setup):
    cfg, state, provider, engine = setup
    for route in cfg.categories['simple'].routes:
        cfg.routes[route].context_window_tokens = 10
        cfg.backends[cfg.routes[route].backend].enabled = True
    with pytest.raises(RoutingError) as exc:
        await run(engine)
    assert exc.value.status == 400 and exc.value.code == 'context_length_exceeded'
    assert len(exc.value.details) == len(cfg.categories['simple'].routes)
    cfg.backends['chatgpt'].enabled = False
    with pytest.raises(RoutingError) as mixed:
        await run(engine)
    assert mixed.value.status == 503


async def test_provider_context_rejection_fallback_without_cooldown(setup):
    cfg, state, provider, engine = setup
    original = provider.chunks
    async def chunks(route, body):
        if route == 'luna-sub':
            raise UpstreamError(400, 'context_length_exceeded')
        async for item in original(route, body):
            yield item
    provider.chunks = chunks
    assert (await run(engine))[0] == 'luna-paid'
    assert not engine.cooldowns


async def test_context_error_after_output_is_never_retried(setup):
    cfg, state, provider, engine = setup
    called = []
    async def chunks(route, body):
        called.append(route)
        yield {'choices': [{'delta': {'content': 'partial'}}]}
        raise UpstreamError(400, 'context_length_exceeded')
    provider.chunks = chunks
    with pytest.raises(UpstreamError):
        await run(engine)
    assert called == ['luna-sub']


async def test_provider_catalog_and_private_context_error(setup):
    cfg, state, _, _ = setup
    p = Providers(cfg)
    await p.http.aclose()
    def response(request):
        if request.url.path.endswith('/models'):
            return httpx.Response(200, json={'data': [{'id': 'openai/gpt-6-luna', 'context_length': 1000000,
                'top_provider': {'context_length': 200000, 'max_completion_tokens': 16000}}]})
        return httpx.Response(400, json={'error': {'code': 'context_length_exceeded', 'message': 'PRIVATE_TEXT'}})
    p.http = httpx.AsyncClient(transport=httpx.MockTransport(response))
    try:
        row = (await p.discover_capabilities('openrouter'))['openai/gpt-6-luna']
        assert row['context_window_tokens'] == 200000 and row['max_output_tokens'] == 16000
        with pytest.raises(UpstreamError) as exc:
            await anext(p.chunks('luna-paid', BODY))
        assert str(exc.value) == 'context_length_exceeded'
    finally:
        await p.close()


def test_uncapped_codex_output_uses_declared_maximum(setup):
    cfg, _, _, _ = setup
    c = {**caps(context_window_tokens=200000), 'provider_max_output_tokens': 32000}
    result = admission(cfg, 'luna-sub', BODY, c)
    assert result['output_allowance'] == 20 and result['reserved_output_tokens'] == 32000
    assert result['output_cap_enforced'] is False


@pytest.mark.parametrize('value', ['context_length_exceeded', {'error': {'message': 'maximum context length is 1000'}}, RuntimeError('prompt is too long')])
def test_context_error_recognition(value):
    assert is_context_error(value)
    assert not is_context_error('Invalid API key')


async def test_preview_status_error_and_log_diagnostics(setup):
    cfg, state, provider, engine = setup
    app = create_app(cfg, provider, state, KEY)
    for route in cfg.categories['simple'].routes:
        cfg.routes[route].context_window_tokens = 10
        cfg.backends[cfg.routes[route].backend].enabled = True
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test', headers={'Authorization': 'Bearer '+KEY}) as client:
        preview = await client.post('/v1/router/preview', json=BODY)
        assert preview.status_code == 200
        assert all(not x['fits'] for x in preview.json()['context'])
        assert provider.called == []
        status = (await client.get('/v1/router/status')).json()
        assert status['model_capabilities']['luna-sub']['context_window_tokens'] == 10
        result = await client.post('/v1/chat/completions', json=BODY)
        assert result.status_code == 400
        assert result.json()['error']['type'] == 'context_length_exceeded'
        logs = (await client.get('/v1/router/logs', params={'request_id': result.headers['x-router-request-id']})).json()
        events = logs['requests'][0]['events']
        assert any(e.get('context', {}).get('estimated_input_tokens', 0) > 0 for e in events)
        assert 'Hello' not in json.dumps(logs)


async def test_metadata_timeout_does_not_disable_route(setup, monkeypatch):
    import piratemap.context as module
    cfg, _, provider, engine = setup
    original = asyncio.timeout
    monkeypatch.setattr(module.asyncio, 'timeout', lambda seconds: original(.01))
    async def slow(backend):
        await asyncio.sleep(1)
    provider.discover_capabilities = slow
    detail = await engine.context_details('luna-paid', BODY)
    assert detail['fits'] and detail['source'] == 'unknown'


@pytest.mark.parametrize('invalid', [0, -1, True, '100000', float('inf'), None])
def test_invalid_provider_limits_do_not_become_caps(invalid):
    assert normalize({'context_window_tokens': invalid}, 'provider')['context_window_tokens'] is None

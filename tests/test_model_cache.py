import httpx

from piratemap.model_cache import ModelCache, DAY


async def test_persistent_fresh_stale_conditional_and_dedup(tmp_path):
    now = [1_000_000]
    calls = []
    async def load(headers):
        calls.append(headers)
        return ([{'id': 'test'}], {'etag': 'v1'}, False) if len(calls) == 1 else (None, {}, True)
    path = tmp_path / 'metadata.sqlite3'
    cache = ModelCache(path, clock=lambda: now[0])
    for _ in range(20):
        assert cache.get('models', load)['data'] is None
    await cache.wait()
    assert len(calls) == 1
    assert cache.get('models', load)['data'] == [{'id': 'test'}]
    await cache.close()
    cache = ModelCache(path, clock=lambda: now[0])
    assert not cache.get('models', load)['refreshing']
    now[0] += 7*DAY+1
    result = cache.get('models', load)
    assert result['stale'] and result['data'] == [{'id': 'test'}]
    await cache.wait()
    assert calls[-1] == {'If-None-Match': 'v1'}
    assert not cache.status('models')['stale']
    await cache.close()


async def test_backoff_negative_force_and_stale_retention(tmp_path):
    now, calls = [1_000_000], []
    async def load(headers):
        calls.append(1)
        if len(calls) == 1:
            return {'known': 1}, {}, False
        raise RuntimeError('secret must never be recorded')
    cache = ModelCache(tmp_path / 'cache.db', clock=lambda: now[0])
    cache.get('benchmarks', load, ttl=30*DAY)
    await cache.wait()
    cache.get('benchmarks', load, force=True)
    await cache.wait()
    assert len(calls) == 2
    status = cache.get('benchmarks', load, force=True)
    assert status['data'] == {'known': 1}
    assert status['error'] == 'source_unavailable'
    assert not status['refreshing']
    assert status['retry_at'] == now[0] + 3600
    now[0] += 3601
    cache.get('benchmarks', load, force=True)
    await cache.wait()
    assert len(calls) == 3
    assert cache.status('benchmarks')['retry_at'] == now[0]+7200
    await cache.close()


async def test_rate_limit_retry_after_and_negative_result(tmp_path):
    now = [1_000_000]
    async def handler(request):
        return httpx.Response(429, headers={'Retry-After': '100000'})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cache = ModelCache(tmp_path / 'cache.db', client=client, clock=lambda: now[0])
    cache.get('limited', cache.http_loader('https://example.test'))
    await cache.wait()
    assert cache.status('limited')['retry_at'] == now[0]+100000
    async def missing(headers):
        return None, {}, False
    cache.get('missing', missing, ttl=30*DAY)
    await cache.wait()
    assert cache.status('missing')['expires_at'] == now[0]+7*DAY
    await cache.close()

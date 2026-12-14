import asyncio
from pathlib import Path
import socket
import time

import httpx
import pytest

from piratemap.config import load_config
from piratemap.dashboard import Updates, create_dashboard, read_data, start_dashboard, stop_dashboard
from piratemap.state import State
from piratemap.app import create_app
from piratemap.engine import Engine
from test_logging import Fake

KEY = 'dashboard-test-key-at-least-24-characters'


@pytest.fixture
def setup(tmp_path):
    cfg = load_config(str(Path(__file__).parents[1] / 'config.example.yaml'))
    cfg.database = str(tmp_path / 'test.sqlite3')
    state = State(cfg.database)
    yield cfg, state
    state.db.close()


def seed(cfg, state, count=1):
    ids = []
    for _ in range(count):
        ident = state.begin_request('completion', alias='piratemap/simple')
        state.update_request(ident, category='simple', route='luna-paid')
        state.event(ident, 'skipped', 'luna-sub', 'reserve')
        for category, tokens, cost in [('classifier', 5, .01), ('simple', 20, .02)]:
            call = state.reserve('openrouter', 'luna-paid', category, '', 0, tokens, cfg.limits)
            state.link_call(call, ident, 'test-model', 'low', tokens-2)
            state.finish(call, 'ok', cost, tokens)
            state.record_usage(call, 2, tokens-2, 2, tokens, 'provider_reported')
        state.end_request(ident, 'completed')
        ids.append(ident)
    return ids


async def test_auth_assets_and_readonly(setup):
    cfg, state = setup
    seed(cfg, state)
    app = create_dashboard(cfg, KEY, Updates())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as c:
        assert (await c.get('/')).status_code == 200
        assert (await c.get('/assets/portal.js')).status_code == 200
        for font in ('inter-latin-400-normal.woff2', 'inter-latin-500-normal.woff2',
                     'inter-latin-600-normal.woff2', 'inter-latin-700-normal.woff2',
                     'jetbrains-mono-latin-400-normal.woff2'):
            result = await c.get('/assets/' + font)
            assert result.status_code == 200
            assert result.content.startswith(b'wOF2')
        assert (await c.get('/assets/font-licenses.txt')).status_code == 200
        assert (await c.get('/assets/dashboard.js')).status_code == 404
        assert (await c.get('/assets/missing')).status_code == 404
        for path in ['/api/summary', '/api/requests', '/api/events', '/api/requests/unknown']:
            assert (await c.get(path)).status_code == 401
        c.headers['Authorization'] = 'Bearer '+KEY
        assert (await c.get('/api/summary')).status_code == 200
        assert (await c.post('/v1/chat/completions', json={})).status_code == 404
        assert (await c.get('/api/requests/missing')).status_code == 404
        assert (await c.get('/api/summary?start=20&end=10')).status_code == 422
        assert (await c.get('/api/summary?start=nan')).status_code == 422
        assert (await c.get('/api/requests?before=broken')).status_code == 422
        r = await c.get('/api/summary', headers={'Origin': 'https://other.invalid'})
        assert 'access-control-allow-origin' not in r.headers
        assert "frame-ancestors 'none'" in r.headers['content-security-policy']


def test_aggregates_filters_legacy_and_pagination(setup):
    cfg, state = setup
    ids = seed(cfg, state, 53)
    filters = (0, time.time()+10, None, None, None, None, None)
    summary = read_data(cfg, 'summary', filters)
    assert summary['counts'] == {'completed':53}
    assert summary['totals']['calls'] == 106
    assert summary['totals']['total_tokens'] == 53*25
    assert summary['totals']['accounting_usd'] == pytest.approx(53*.03)
    assert sum(x['requests'] for x in summary['request_series']) == 53
    first = read_data(cfg, 'requests', filters)
    second = read_data(cfg, 'requests', filters, first['next_cursor'])
    assert len(first['requests']) == 50 and len(second['requests']) == 3
    assert len({r['id'] for r in first['requests']+second['requests']}) == 53
    skipped = (0,time.time()+10,'luna-sub',None,None,None,None)
    assert read_data(cfg,'summary',skipped)['totals']['calls'] == 106
    assert read_data(cfg,'summary',(0,time.time()+10,None,None,None,'failed',None))['totals']['calls'] == 0
    legacy = state.reserve('old','old','simple','',0,999,cfg.limits)
    state.finish(legacy,'ok',.5,999)
    summary = read_data(cfg,'summary',filters)
    assert summary['legacy'] == {'calls':1,'accounting_usd':.5}
    assert summary['totals']['total_tokens'] == 53*25
    assert read_data(cfg,'detail',request_id=ids[0])['id'] == ids[0]


async def test_events_coalesce_and_reconnect_without_lost_refresh():
    updates = Updates()
    stream = updates.stream()
    assert 'refresh' in await anext(stream)
    for _ in range(10000): updates.notify()
    assert next(iter(updates.listeners)).qsize() == 1
    assert 'refresh' in await anext(stream)
    await stream.aclose()
    assert not updates.listeners
    stream = updates.stream()
    assert 'refresh' in await anext(stream)
    await stream.aclose()


async def test_optional_lifecycle_and_failures(setup, monkeypatch):
    cfg, state = setup
    provider = Fake()
    app = create_app(cfg, provider, state, 'inference-key-is-different-and-long')
    async with app.router.lifespan_context(app):
        assert state.dashboard_notify is None
    cfg.dashboard.enabled = True
    cfg.dashboard.host = '127.0.0.1'
    monkeypatch.delenv('PIRATEMAP_DASHBOARD_KEY', raising=False)
    assert await start_dashboard(cfg,state) is None
    monkeypatch.setenv('PIRATEMAP_DASHBOARD_KEY',KEY)
    # Test the fixed-port bind contract without colliding with a running service.
    create_server = socket.create_server
    blocker = create_server(('127.0.0.1', 0))
    port = blocker.getsockname()[1]
    def isolated_server(address):
        assert address == ('127.0.0.1', 3183)
        return create_server(('127.0.0.1', port))
    monkeypatch.setattr(socket, 'create_server', isolated_server)
    with blocker:
        async with app.router.lifespan_context(app):
            assert state.dashboard_notify is None
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app),base_url='http://test') as c:
                assert (await c.get('/health')).status_code == 200
    handle = await start_dashboard(cfg,state)
    assert handle and state.dashboard_notify
    try:
        async with httpx.AsyncClient() as c:
            for _ in range(40):
                try:
                    r = await c.get(f'http://127.0.0.1:{port}/api/summary',headers={'Authorization':'Bearer '+KEY})
                    break
                except httpx.ConnectError: await asyncio.sleep(.05)
            assert r.status_code == 200
    finally:
        await stop_dashboard(handle)
    assert state.dashboard_notify is None


async def test_live_estimates_final_usage_and_privacy(setup, monkeypatch):
    cfg,state=setup
    cfg.backends['chatgpt'].enabled=True
    monkeypatch.setenv('OPENROUTER_API_KEY','provider-secret')
    provider=Fake()
    notifications=[]
    state.dashboard_notify=lambda:notifications.append(True)
    app=create_app(cfg,provider,state,'inference-key-is-different-and-long')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app),base_url='http://test',headers={'Authorization':'Bearer inference-key-is-different-and-long'}) as c:
        response=await c.post('/v1/chat/completions',json={'model':'piratemap/simple','messages':[{'role':'user','content':'PRIVATE_PROMPT'}],'stream':True})
        ident=response.headers['x-router-request-id']
    detail=read_data(cfg,'detail',request_id=ident)
    assert detail['calls'][0]['total_tokens']==23
    assert detail['calls'][0]['cost_source']=='subscription'
    assert notifications
    assert 'PRIVATE_PROMPT' not in str(detail) and 'PRIVATE_REPLY' not in str(detail)
    assert provider.calls==['luna-sub']


async def test_stream_progress_reservation_and_final_reconciliation(setup):
    cfg,state=setup
    ident=state.begin_request('completion')
    call=state.reserve('openrouter','luna-paid','simple','',.1,100,cfg.limits)
    state.link_call(call,ident,'test-model','low',10)
    updates=Updates()
    state.dashboard_notify=updates.notify
    subscription=updates.stream()
    await anext(subscription)
    async def chunks():
        yield {'choices':[{'delta':{'content':'0123456789abcdef'}}]}
        yield {'usage':{'prompt_tokens':8,'completion_tokens':4,'total_tokens':12,'cost':.001}}
    tracker=Engine(cfg,state,Fake()).track(chunks(),{'choices':[{'delta':{'content':'abcd'}}]},call,'luna-paid',ident)
    await anext(tracker)
    await anext(tracker)
    row=read_data(cfg,'detail',request_id=ident)['calls'][0]
    assert row['output_tokens']==5 and row['token_source']=='estimated'
    assert row['accounting_usd']==.1 and row['budget_tokens']==100
    assert 'refresh' in await anext(subscription)
    async for _ in tracker: pass
    row=read_data(cfg,'detail',request_id=ident)['calls'][0]
    assert row['total_tokens']==12 and row['accounting_usd']==.001
    await subscription.aclose()


async def test_dashboard_task_failure_does_not_kill_api(setup,monkeypatch):
    import uvicorn
    cfg,state=setup
    cfg.dashboard.enabled=True
    cfg.dashboard.host='127.0.0.1'
    monkeypatch.setenv('PIRATEMAP_DASHBOARD_KEY',KEY)
    async def broken(*args,**kwargs): raise RuntimeError('test failure')
    monkeypatch.setattr(uvicorn.Server,'serve',broken)
    app=create_app(cfg,Fake(),state,'inference-key-is-different-and-long')
    async with app.router.lifespan_context(app):
        await asyncio.sleep(.01)
        assert state.dashboard_notify is None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app),base_url='http://test') as c:
            assert (await c.get('/health')).status_code==200


def test_utc_boundaries_and_unknown_usage(setup):
    cfg,state=setup
    ident=seed(cfg,state)[0]
    stamp=State.boundaries()[0]
    state.db.execute('UPDATE requests SET ts=? WHERE id=?',(stamp,ident))
    assert read_data(cfg,'summary',(stamp,stamp+1,None,None,None,None,None))['counts']=={'completed':1}
    assert read_data(cfg,'summary',(stamp-1,stamp,None,None,None,None,None))['counts']=={}
    state.db.execute("UPDATE call_details SET reported_input=NULL,reported_output=NULL,reported_total=NULL,token_source='estimated',cost_source='retained_reserve'")
    summary=read_data(cfg,'summary',(stamp,stamp+1,None,None,None,None,None))
    assert summary['cost_sources'][0]['cost_source']=='retained_reserve'
    assert summary['token_sources'][0]['token_source']=='estimated'

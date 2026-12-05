import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import httpx
import pytest
from piratemap.app import create_app
from piratemap.config import load_config
from piratemap.state import State
from piratemap.providers import UpstreamError
from piratemap.usage import input_estimate, output_characters
from piratemap.logs import format_request, review_logs

KEY = 'private-test-key-long-enough-for-logging'
BODY = {'model': 'piratemap/simple', 'messages': [{'role': 'user', 'content': 'PRIVATE_PROMPT_DO_NOT_LOG'}]}


class Fake:
    def __init__(self):
        self.calls = []
        self.usage = {'prompt_tokens': 20, 'completion_tokens': 3, 'total_tokens': 23, 'cost': 0.0001}
        self.used = 10
        self.fail_after_output = False
    async def close(self): pass
    async def refresh_catalog(self): pass
    async def quota(self, backend): return self.used
    def prices(self, route): return (1, 5)
    async def chunks(self, route, body):
        self.calls.append(route)
        content = '{"category":"script","confidence":0.99}' if route == 'classifier-paid' else 'PRIVATE_REPLY_DO_NOT_LOG'
        yield {'choices': [{'index': 0, 'delta': {'content': content}, 'finish_reason': None}]}
        if self.fail_after_output:
            raise UpstreamError(502)
        yield {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]}
        if self.usage:
            yield {'choices': [], 'usage': self.usage}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    cfg = load_config(str(Path(__file__).parents[1]/'config.example.yaml'))
    # Exercise legacy chat-only configurations in this suite.
    cfg.classifier.route = "classifier-paid"
    cfg.classifier.fallback_route = None
    cfg.database = str(tmp_path/'router.sqlite3')
    cfg.backends['chatgpt'].enabled = True
    monkeypatch.setenv('OPENROUTER_API_KEY', 'private-provider-key')
    state, provider = State(cfg.database), Fake()
    app = create_app(cfg, provider, state, KEY)
    return cfg, state, provider, app


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test', headers={'Authorization':'Bearer '+KEY})


async def test_request_trace_actual_tokens_privacy_and_no_extra_calls(rig):
    cfg, state, provider, app = rig
    async with client(app) as c:
        response = await c.post('/v1/chat/completions', json=BODY, headers={'x-piratemap-session-id':'PRIVATE_SESSION_ID'})
        assert response.status_code == 200
        ident = response.headers['x-router-request-id']
        data = (await c.get('/v1/router/logs', params={'request_id':ident})).json()
        row = data['requests'][0]
        assert row['id'] == ident and row['status'] == 'completed'
        assert row['reason'] == 'manual_category' and row['route'] == 'luna-sub'
        call = row['calls'][0]
        assert call['model'] == 'gpt-6-luna' and call['effort'] == 'low'
        assert call['total_tokens'] == 23 and call['token_source'] == 'reported'
        assert call['input_tokens'] == 20 and call['output_tokens'] == 3
        assert call['cost_source'] == 'subscription'
        assert response.headers['x-router-call-id'] == call['id']
        serialized = json.dumps(data)
        for secret in ['PRIVATE_PROMPT_DO_NOT_LOG','PRIVATE_REPLY_DO_NOT_LOG','PRIVATE_SESSION_ID',KEY,'private-provider-key']:
            assert secret not in serialized
        assert provider.calls == ['luna-sub']
        assert row['duration_ms'] >= 0


async def test_unknown_usage_is_estimated_separately_from_budget(rig):
    cfg, state, provider, app = rig
    provider.usage = None
    async with client(app) as c:
        await c.post('/v1/chat/completions', json=BODY)
        row = (await c.get('/v1/router/logs')).json()['requests'][0]
    call = row['calls'][0]
    assert call['token_source'] == 'estimated'
    assert call['input_tokens'] == input_estimate(BODY)
    assert call['output_tokens'] == 6
    assert call['budget_tokens'] > call['total_tokens']
    assert state.status()['today']['tokens'] == call['budget_tokens']
    assert 'tokens=~' in format_request(row)


async def test_partial_usage_marks_mixed_counts(rig):
    cfg, state, provider, app = rig
    provider.usage = {'prompt_tokens': 9}
    async with client(app) as c:
        await c.post('/v1/chat/completions', json=BODY)
        row = (await c.get('/v1/router/logs')).json()['requests'][0]
    call = row['calls'][0]
    assert call['token_source'] == 'partial' and call['total_tokens'] == 15
    assert call['reported_input'] == 9 and call['reported_output'] is None
    assert 'in=9, out=~6' in format_request(row)


async def test_quota_skips_are_visible(rig):
    cfg, state, provider, app = rig
    provider.used = 90
    async with client(app) as c:
        await c.post('/v1/chat/completions', json=BODY)
        row = (await c.get('/v1/router/logs', params={'route':'luna-sub'})).json()['requests'][0]
    assert row['route'] == 'luna-paid'
    assert any(e['kind']=='skipped' and e['detail']=='subscription_reserve_reached' for e in row['events'])
    assert row['calls'][0]['cost_source'] == 'provider_reported'


async def test_budget_rejection_has_request_log_without_call(rig):
    cfg, state, provider, app = rig
    cfg.limits.daily_usd = 0
    provider.used = 90
    async with client(app) as c:
        response = await c.post('/v1/chat/completions', json=BODY)
        assert response.status_code == 503
        row = (await c.get('/v1/router/logs', params={'request_id':response.headers['x-router-request-id']})).json()['requests'][0]
    assert row['status'] == 'failed' and row['calls'] == [] and provider.calls == []
    assert any('budget' in (e['detail'] or '') for e in row['events'])


async def test_classifier_and_solver_share_id(rig):
    cfg, state, provider, app = rig
    async with client(app) as c:
        await c.post('/v1/chat/completions', json={**BODY,'model':'piratemap-auto'})
        row = (await c.get('/v1/router/logs')).json()['requests'][0]
    assert row['reason'] == 'decision_model'
    assert [call['category'] for call in row['calls']] == ['classifier','script']
    assert row['total_tokens'] == 46
    assert provider.calls == ['classifier-paid','deepseek-paid']


async def test_stream_completion_and_error_traces(rig):
    cfg, state, provider, app = rig
    async with client(app) as c:
        good = await c.post('/v1/chat/completions', json={**BODY,'stream':True})
        assert '[DONE]' in good.text
        provider.fail_after_output = True
        bad = await c.post('/v1/chat/completions', json={**BODY,'stream':True})
        assert 'upstream_error' in bad.text and '[DONE]' not in bad.text
        rows = (await c.get('/v1/router/logs')).json()['requests']
    assert [r['status'] for r in rows] == ['failed','completed']
    assert rows[0]['calls'][0]['token_source'] == 'estimated'
    assert provider.calls == ['luna-sub','luna-sub']


async def test_invalid_request_has_no_prompt_and_unauthorized_has_no_trace(rig):
    cfg, state, provider, app = rig
    async with client(app) as c:
        denied = await c.get('/v1/router/logs',headers={'Authorization':'Bearer wrong'})
        assert denied.status_code == 401
        assert state.request_logs()['requests'] == []
        bad = await c.post('/v1/chat/completions',json={'messages':[], 'secret':'DO_NOT_LOG'})
        assert bad.status_code == 400
        data = (await c.get('/v1/router/logs')).json()
        assert data['requests'][0]['status'] == 'rejected'
        assert 'DO_NOT_LOG' not in json.dumps(data)
        assert (await c.get('/v1/router/logs?limit=201')).status_code == 422


def test_existing_database_migrates_without_losing_accounting(tmp_path):
    path = tmp_path/'old.db'
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE calls (id TEXT PRIMARY KEY,ts REAL,backend TEXT,route TEXT,category TEXT,session TEXT,dollars REAL,tokens INTEGER,status TEXT,reason TEXT)')
    db.execute("INSERT INTO calls VALUES ('old',9999999999,'paid','r','c','s',0.5,1000,'reserved','unknown')")
    db.commit();db.close()
    state = State(path)
    assert state.status()['today'] == {'usd':0.5,'tokens':1000}
    assert state.request_logs()['requests'] == []
    ident = state.begin_request('completion')
    state.recover_requests()
    reopened = State(path)
    row = reopened.request_logs(request_id=ident)['requests'][0]
    assert row['status'] == 'interrupted'
    assert reopened.status()['today']['usd'] == 0.5


def test_follow_cursor_includes_updates_and_route_filters(rig):
    cfg, state, provider, app = rig
    first = state.begin_request('completion')
    second = state.begin_request('completion')
    page = state.request_logs(after=0,limit=1)
    assert page['requests'][0]['id'] == first
    page2 = state.request_logs(after=page['next_cursor'],limit=1)
    assert page2['requests'][0]['id'] == second
    state.event(first,'skipped','route-one','backend_disabled')
    state.end_request(first,'failed')
    update = state.request_logs(after=page2['next_cursor'],route='route-one',status='failed')
    assert update['requests'][0]['id'] == first
    assert state.request_logs(after=update['next_cursor'])['requests'] == []


def test_estimation_ignores_large_image_encoding_and_duplicate_reasoning():
    a={'messages':[{'role':'user','content':[{'type':'image_url','image_url':{'url':'data:image/png;base64,'+'A'*1000000}}]}]}
    assert input_estimate(a) < 1100
    chunk={'choices':[{'delta':{'content':'1234','reasoning':'abcd','reasoning_details':[{'text':'abcd'}], 'tool_calls':[{'function':{'name':'echo','arguments':'{}'}}]}}]}
    assert output_characters(chunk) == 14

import copy
import asyncio
import sys
from pathlib import Path

import httpx
import pytest

from piratemap.config import load_config
from piratemap.config_store import ConfigStore, EditError, atomic_text
from piratemap.dashboard import Updates, create_dashboard
from piratemap.runtime import Runtime
from piratemap.runtime import RuntimeMiddleware
from piratemap.credential_store import SecretStore
from piratemap.state import State

KEY = 'editor-test-key-at-least-24-characters'


def test_atomic_write_permission_failure_closes_and_removes_temp(tmp_path, monkeypatch):
    target = tmp_path / 'private.yaml'
    target.write_text('original')

    def denied(*args, **kwargs):
        raise PermissionError('permission setup denied')

    monkeypatch.setattr('piratemap.config_store.os.chmod', denied)
    with pytest.raises(PermissionError, match='permission setup denied'):
        atomic_text(target, 'replacement', private=True)
    assert target.read_text() == 'original'
    assert list(tmp_path.iterdir()) == [target]


def test_bridge_directory_does_not_shadow_standard_library():
    directory = Path(__file__).parents[1] / 'piratemap'
    assert not ({path.stem for path in directory.glob('*.py')} & sys.stdlib_module_names)


class Provider:
    closed = False

    async def close(self):
        self.closed = True


@pytest.fixture
def editor(tmp_path):
    path = tmp_path / 'config.yaml'
    source = Path(__file__).parents[1] / 'config.example.yaml'
    path.write_text('# Keep this comment\n' + source.read_text(), encoding='utf-8')
    config = load_config(str(path))
    config.dashboard.editor_enabled = True
    state = State(config.database)
    runtime = Runtime(config, state, Provider())
    store = ConfigStore(runtime, path, SecretStore(path))
    yield runtime, store
    state.db.close()


async def test_roundtrip_revision_conflict_restart_and_restore(editor):
    runtime, store = editor
    before = store.read()
    raw = copy.deepcopy(before['config'])
    raw['limits']['daily_usd'] = 3
    raw['database'] = 'state/new.sqlite3'
    result = await store.apply({'config': raw, 'expected_revision': before['revision']})
    assert '# Keep this comment' in result['yaml']
    assert result['config']['database'] == 'state/new.sqlite3'
    assert runtime.current.config.limits.daily_usd == 3
    assert Path(runtime.current.config.database).as_posix().endswith('state/router.sqlite3')
    assert 'database' in result['restart_required']
    with pytest.raises(EditError) as error:
        await store.apply({'config': raw, 'expected_revision': before['revision']})
    assert error.value.status == 409
    old = next(r for r in store.revisions() if r['revision'] == before['revision'])
    restored = await store.restore(old['id'], result['revision'])
    assert restored['config']['database'] == before['config']['database']
    await runtime.close()


async def test_stream_keeps_generation_until_final_body(editor):
    runtime, store = editor
    first, release = asyncio.Event(), asyncio.Event()
    values = []
    old = runtime.current
    async def application(scope, receive, send):
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        values.append(runtime.selected().config.limits.daily_usd)
        await send({'type': 'http.response.body', 'body': b'first', 'more_body': True})
        first.set()
        await release.wait()
        values.append(runtime.selected().config.limits.daily_usd)
        await send({'type': 'http.response.body', 'body': b'last'})
    async def send(message):
        pass
    async def receive():
        return {'type': 'http.request'}
    stream = asyncio.create_task(RuntimeMiddleware(application, runtime)({'type': 'http'}, receive, send))
    await first.wait()
    current = store.read()
    current['config']['limits']['daily_usd'] = 12
    await store.apply({'config': current['config'], 'expected_revision': current['revision']})
    assert not old.closed and runtime.current.config.limits.daily_usd == 12
    release.set()
    await stream
    assert values == [old.config.limits.daily_usd]*2
    assert old.closed
    await runtime.close()


async def test_category_order_modes(editor, monkeypatch):
    from piratemap.engine import Decision, RoutingError
    runtime, _ = editor
    engine = runtime.current.engine
    config = runtime.current.config
    config.categories['technical'].routes = ['luna-paid', 'luna-sub']
    seen = []
    async def refresh():
        pass
    async def prepare(route, *args):
        seen.append(route)
        raise RoutingError('test_skip')
    monkeypatch.setattr(engine.providers, 'refresh_catalog', refresh, raising=False)
    monkeypatch.setattr(engine, 'prepare', prepare)
    for mode, expected in [('configured', ['luna-paid', 'luna-sub']), ('subscription_first', ['luna-sub', 'luna-paid'])]:
        config.categories['technical'].routing_order = mode
        seen.clear()
        with pytest.raises(RoutingError):
            await engine.start({}, Decision('technical', 'test', '', ''))
        assert seen == expected
    await runtime.close()


async def test_generation_drains_after_stream_lease(editor):
    runtime, store = editor
    old, token = runtime.acquire()
    before = store.read()
    raw = before['config']
    raw['limits']['daily_usd'] = 7
    await store.apply({'config': raw, 'expected_revision': before['revision']})
    assert runtime.selected() is old
    assert old.config.limits.daily_usd != 7
    assert runtime.current.config.limits.daily_usd == 7
    assert not old.providers.closed
    await runtime.release(old, token)
    assert old.providers.closed
    assert runtime.selected() is runtime.current
    await runtime.close()


async def test_admin_origin_secrets_and_disabled(editor):
    runtime, store = editor
    app = create_dashboard(runtime.current.config, KEY, Updates(), runtime)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as client:
        assert (await client.get('/api/admin/config')).status_code == 401
        client.headers['Authorization'] = 'Bearer ' + KEY
        response = await client.post('/api/admin/credentials', json={'label': 'Test', 'value': 'secret-value'}, headers={'Origin': 'http://evil'})
        assert response.status_code == 403
        response = await client.post('/api/admin/credentials', json={'label': 'Test', 'value': 'secret-value'}, headers={'Origin': 'http://test'})
        assert response.status_code == 200
        ident = response.json()['id']
        assert 'secret-value' not in response.text
        assert 'secret-value' not in (await client.get('/api/admin/credentials')).text
        current = (await client.get('/api/admin/config')).json()
        current['config']['backends']['openrouter']['credential_ref'] = ident
        response = await client.post('/api/admin/apply', json={'config': current['config'], 'expected_revision': current['revision']})
        assert response.status_code == 200, response.text
        assert 'secret-value' not in response.text
        assert runtime.current.providers.credentials['openrouter'] == 'secret-value'
        assert (await client.delete('/api/admin/credentials/' + ident)).status_code == 409
        for file in store.history.glob('*.yaml'):
            assert 'secret-value' not in file.read_text()
    runtime.current.config.dashboard.editor_enabled = False
    off = create_dashboard(runtime.current.config, KEY, Updates(), runtime)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(off), base_url='http://test', headers={'Authorization': 'Bearer ' + KEY}) as client:
        assert (await client.get('/api/admin/config')).status_code == 404
    await runtime.close()


async def test_invalid_external_change_and_atomic_failure(editor, monkeypatch):
    runtime, store = editor
    before = store.read()
    original = runtime.current
    with pytest.raises(EditError):
        store.validate({'yaml': 'routes: ['})
    store.path.write_text(before['yaml'] + '\n# external edit\n')
    with pytest.raises(EditError) as error:
        await store.apply({'yaml': before['yaml'], 'expected_revision': before['revision']})
    assert error.value.status == 409
    def fail(*args, **kwargs):
        raise OSError('disk failure')
    monkeypatch.setattr('piratemap.config_store.atomic_text', fail)
    current = store.read()
    with pytest.raises(OSError):
        await store.apply({'yaml': before['yaml'], 'expected_revision': current['revision']})
    assert runtime.current is original
    assert store.read()['revision'] == current['revision']
    await runtime.close()

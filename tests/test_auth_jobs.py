import asyncio
from pathlib import Path

import pytest

from piratemap.auth_jobs import AuthJobs
from piratemap.config_store import EditError
from test_editor import editor


async def test_unsupported_missing_and_duplicate_jobs(editor, monkeypatch):
    runtime, _ = editor
    jobs = AuthJobs(runtime)
    with pytest.raises(EditError):
        jobs.start('openrouter', {})
    with pytest.raises(EditError):
        jobs.start('claude_subscription', {'setup_token': 'not-a-token'})
    async def wait(ident, *args):
        try:
            jobs.jobs[ident].update(status='waiting', user_code='TEST')
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            jobs.jobs[ident]['status'] = 'cancelled'
            jobs.jobs[ident].pop('user_code', None)
        finally:
            jobs.tasks.pop(ident, None)
    monkeypatch.setattr(jobs, 'run', wait)
    job = jobs.start('chatgpt', {})
    await asyncio.sleep(0)
    with pytest.raises(EditError) as exc:
        jobs.start('chatgpt', {})
    assert exc.value.status == 409
    result = await jobs.cancel(job['id'])
    assert result['status'] == 'cancelled' and 'user_code' not in result
    assert not jobs.tasks
    await runtime.close()


async def test_failed_spawn_is_sanitized(editor, monkeypatch):
    runtime, _ = editor
    jobs = AuthJobs(runtime)
    runtime.current.config.hermes_python = 'not-an-executable'
    async def fail(*args, **kwargs):
        raise OSError('sensitive host details')
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', fail)
    job = jobs.start('chatgpt', {})
    await asyncio.gather(*jobs.tasks.values())
    result = jobs.public(job['id'])
    assert result['status'] == 'failed'
    assert 'sensitive' not in str(result)
    await runtime.close()

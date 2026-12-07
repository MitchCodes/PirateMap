"""Bounded, cancellable device authentication using installed provider helpers."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlparse
import uuid

from .config_store import EditError


class AuthJobs:
    def __init__(self, runtime, on_complete=None):
        self.runtime, self.on_complete = runtime, on_complete
        self.jobs, self.tasks = {}, {}

    def public(self, ident):
        if ident not in self.jobs:
            raise EditError('Login job not found', 404)
        return dict(self.jobs[ident])

    def start(self, connection, payload):
        config = self.runtime.current.config
        backend = config.backends.get(connection)
        if not backend or backend.adapter not in ('codex', 'litellm', 'claude_code'):
            raise EditError('This connection does not support device or setup-token login', 422)
        if any(j['connection'] == connection and j['status'] in ('starting', 'waiting') for j in self.jobs.values()):
            raise EditError('A login is already in progress for this connection', 409)
        if len(self.tasks) >= 4:
            raise EditError('Too many pending login jobs', 429)
        if backend.adapter == 'claude_code':
            value = payload.get('setup_token')
            if not isinstance(value, str) or not value.startswith('sk-ant-oat') or len(value) > 32768 or '\n' in value:
                raise EditError('Enter a Claude setup-token from the supported Claude login tool', 422)
        ident = uuid.uuid4().hex
        self.jobs[ident] = {'id': ident, 'connection': connection, 'status': 'starting', 'created_at': time.time(), 'expires_at': time.time()+900}
        self.tasks[ident] = asyncio.create_task(self.run(ident, config, backend.adapter, payload.get('setup_token')))
        # Retain only a bounded set of completed, sanitized jobs.
        for old in list(self.jobs):
            if len(self.jobs) <= 50:
                break
            if old not in self.tasks:
                del self.jobs[old]
        return self.public(ident)

    async def run(self, ident, config, adapter, setup_token):
        process = None
        try:
            executable = sys.executable if adapter == 'litellm' else config.hermes_python
            if not executable:
                raise RuntimeError()
            env = {**os.environ, 'HERMES_HOME': config.hermes_home, 'ROUTER_HERMES_SOURCE': config.hermes_source}
            async with asyncio.timeout(900) as deadline:
                process = await asyncio.create_subprocess_exec(executable, '-u', str(Path(__file__).with_name('auth_bridge.py')),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env)
                process.stdin.write(json.dumps({'adapter': adapter, 'setup_token': setup_token}).encode()+b'\n')
                await process.stdin.drain()
                process.stdin.close()
                async for line in process.stdout:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if row.get('status') not in ('waiting', 'completed', 'failed', 'expired'):
                        continue
                    uri = row.get('verification_uri')
                    if uri and (urlparse(uri).scheme != 'https' or urlparse(uri).hostname not in ('auth.openai.com', 'github.com')):
                        raise RuntimeError()
                    self.jobs[ident].update({k: row[k] for k in ('status', 'verification_uri', 'user_code', 'expires_at', 'error') if k in row})
                    if row.get('expires_at'):
                        deadline.reschedule(min(deadline.when(), asyncio.get_running_loop().time() + max(0, row['expires_at']-time.time())))
                await process.wait()
                if self.jobs[ident]['status'] not in ('completed', 'failed', 'expired'):
                    self.jobs[ident]['status'] = 'failed'
                if self.jobs[ident]['status'] == 'completed' and self.on_complete:
                    self.on_complete(self.jobs[ident]['connection'])
        except asyncio.CancelledError:
            self.jobs[ident]['status'] = 'cancelled'
        except TimeoutError:
            self.jobs[ident]['status'] = 'expired'
        except Exception:
            self.jobs[ident].update(status='failed', error='Provider login could not start or finish. Check the installed integration.')
        finally:
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            if self.jobs[ident]['status'] != 'waiting':
                self.jobs[ident].pop('user_code', None)
            self.tasks.pop(ident, None)

    async def cancel(self, ident):
        self.public(ident)
        task = self.tasks.get(ident)
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                self.jobs[ident]['status'] = 'cancelled'
                self.jobs[ident].pop('user_code', None)
                self.tasks.pop(ident, None)
        return self.public(ident)

    async def close(self):
        for ident in list(self.tasks):
            await self.cancel(ident)

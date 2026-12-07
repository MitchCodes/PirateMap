"""Request-scoped configuration generations with draining provider lifetimes."""
import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import json
import logging

from .engine import Engine
from .providers import Providers


@dataclass(eq=False)
class Generation:
    config: object
    providers: object
    engine: object
    revision: str
    references: int = 0
    retired: bool = False
    closed: bool = False


def config_revision(config):
    return hashlib.sha256(json.dumps(config.model_dump(), sort_keys=True).encode()).hexdigest()


class Runtime:
    def __init__(self, config, state, providers=None, credentials=None):
        self.state = state
        self.inflight = asyncio.Semaphore(8)
        self.bound = ContextVar('piratemap_generation', default=None)
        self.generations = []
        self.current = self.prepare(config, config_revision(config), providers, credentials)

    def prepare(self, config, revision, providers=None, credentials=None):
        providers = providers or Providers(config, credentials)
        engine = Engine(config, self.state, providers)
        engine.inflight = self.inflight
        return Generation(config, providers, engine, revision)

    def selected(self):
        return self.bound.get() or self.current

    def acquire(self):
        generation = self.current
        generation.references += 1
        return generation, self.bound.set(generation)

    async def release(self, generation, token):
        self.bound.reset(token)
        generation.references -= 1
        await self.drain(generation)

    async def drain(self, generation):
        if generation.retired and not generation.references and not generation.closed:
            generation.closed = True
            try:
                await generation.providers.close()
            except Exception:
                logging.getLogger(__name__).warning('A retired provider client could not close cleanly')
            if generation in self.generations:
                self.generations.remove(generation)

    async def activate(self, candidate):
        previous = self.current
        previous.retired = True
        self.generations.append(previous)
        self.current = candidate
        await self.drain(previous)

    async def close(self):
        for generation in [self.current, *self.generations]:
            if not generation.closed:
                generation.closed = True
                await generation.providers.close()


class RuntimeView:
    def __init__(self, runtime, field):
        object.__setattr__(self, '_runtime', runtime)
        object.__setattr__(self, '_field', field)

    def __getattr__(self, name):
        return getattr(getattr(self._runtime.selected(), self._field), name)

    def __setattr__(self, name, value):
        setattr(getattr(self._runtime.selected(), self._field), name, value)


class RuntimeMiddleware:
    def __init__(self, app, runtime):
        self.app, self.runtime = app, runtime

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        generation, token = self.runtime.acquire()
        scope.setdefault('state', {})['config_revision'] = generation.revision
        try:
            await self.app(scope, receive, send)
        finally:
            await self.runtime.release(generation, token)

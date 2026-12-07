"""Backend-specific context admission; independent of financial reservations."""
import asyncio
import copy
import json
import math
import time
from functools import lru_cache


def positive(value):
    return value if type(value) is int and value > 0 else None


def normalize(row, source):
    return {**{key: positive(row.get(key)) for key in ('context_window_tokens', 'max_input_tokens', 'max_output_tokens')},
            'source': source}


def minimum(*values):
    return min((v for v in values if positive(v)), default=None)


class Capabilities:
    def __init__(self, config, state, providers):
        self.config, self.state, self.providers = config, state, providers
        self.locks, self.attempts, self.successes = {}, {}, {}

    async def get(self, route_name, refresh=True):
        route = self.config.routes[route_name]
        backend = route.backend
        scope = self.providers.capability_scope(backend) if hasattr(self.providers, 'capability_scope') else backend
        rows = self.state.cached_capabilities(scope)
        now = time.time()
        latest = max([r['fetched_at'] for r in rows.values()] + [self.successes.get(backend, 0)])
        if refresh and self.config.backends[backend].enabled and now - latest >= 3600:
            async with self.locks.setdefault(backend, asyncio.Lock()):
                if time.time() - self.attempts.get(backend, 0) >= 60:
                    self.attempts[backend] = time.time()
                    try:
                        async with asyncio.timeout(5):
                            discovered = await self.providers.discover_capabilities(backend)
                        clean = {model: normalize(data, data.get('source', 'backend_catalog'))
                                 for model, data in discovered.items() if isinstance(model, str) and isinstance(data, dict)}
                        stamp = time.time()
                        self.state.cache_capabilities(scope, clean, stamp)
                        self.successes[backend] = stamp
                    except Exception:
                        # A metadata outage must never disable inference or disclose credentials.
                        pass
            rows = self.state.cached_capabilities(scope)
        found = rows.get(route.model, {})
        stamp = found.get('fetched_at')
        valid = stamp is not None and 0 <= time.time() - stamp < 86400
        data = found if valid else {}
        result = {key: minimum(getattr(route, key), data.get(key))
                  for key in ('context_window_tokens', 'max_input_tokens', 'max_output_tokens')}
        result.update(source=data.get('source', 'unknown'), fetched_at=stamp,
                      stale=bool(valid and time.time() - stamp >= 3600),
                      configured_caps={key: getattr(route, key) for key in result if getattr(route, key) is not None})
        if result['configured_caps']:
            result['source'] = 'configured' if not data else result['source'] + '+configured'
        result['provider_max_output_tokens'] = data.get('max_output_tokens')
        return result


@lru_cache(maxsize=32)
def encoding(model):
    import tiktoken
    try:
        return tiktoken.encoding_for_model(model.rsplit('/', 1)[-1]), 'model_tokenizer_estimate'
    except KeyError:
        return tiktoken.get_encoding('o200k_base'), 'o200k_base_estimate'


def estimate(body, model, adapter):
    data = copy.deepcopy({k: body[k] for k in ('messages', 'tools') if k in body})
    images = 0
    for message in data.get('messages', []):
        if isinstance(message.get('content'), list):
            for i, part in enumerate(message['content']):
                if isinstance(part, dict) and part.get('type') in ('image_url', 'input_image'):
                    images += 1
                    message['content'][i] = {'type': 'image'}
    codec, method = encoding(model)
    count = len(codec.encode(json.dumps(data, ensure_ascii=False), disallowed_special=()))
    # Cover serialized message framing and private adapter instructions, separately
    # from the configurable safety buffer. Images are estimates, never base64 tokens.
    framing = 256 + (256 if adapter in ('codex', 'claude_code') else 0)
    return count + framing + images * 20000, method + ('+image_allowance' if images else '')


def admission(config, route_name, body, capabilities):
    route = config.routes[route_name]
    backend = config.backends[route.backend]
    count, method = estimate(body, route.model, backend.adapter)
    buffer = max(config.limits.context_buffer_tokens,
                 math.ceil(count * config.limits.context_buffer_percent / 100))
    output = min(body.get('max_tokens') or body.get('max_completion_tokens') or config.limits.max_output_tokens,
                 config.limits.max_output_tokens)
    if capabilities.get('max_output_tokens'):
        output = min(output, capabilities['max_output_tokens'])
    # Codex's Responses backend does not accept the chat output cap; do not
    # pretend that dropping max_tokens enforces it. Reserve its declared maximum
    # where available and label the remaining admission estimate honestly.
    enforced = backend.adapter != 'codex' and route.protocol != 'decisions'
    reserved_output = output if enforced else capabilities.get('provider_max_output_tokens') or output
    input_limit, window = capabilities.get('max_input_tokens'), capabilities.get('context_window_tokens')
    fits = (input_limit is None or count + buffer <= input_limit) and (window is None or count + buffer + reserved_output <= window)
    return {'route': route_name, 'model': route.model, 'estimated_input_tokens': count,
            'estimation_method': method, 'buffer_tokens': buffer, 'output_allowance': output,
            'reserved_output_tokens': reserved_output, 'output_cap_enforced': enforced,
            **capabilities, 'fits': fits,
            'decision': 'context_length_exceeded' if not fits else 'provider_decides' if input_limit is None and window is None else 'within_estimated_limit'}

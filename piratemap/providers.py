import asyncio
import hashlib
import json
import os
import re
from pathlib import Path
import time
import httpx
from .provider_errors import is_context_error


class UpstreamError(Exception):
    def __init__(self, status=502, code="upstream_error"):
        self.status, self.code = status, code
        super().__init__(code)


def compatible_payload(model, payload):
    """GPT reasoning uses fixed sampling; aliases hide this from Hermes helpers."""
    payload = dict(payload)
    bare = model.rsplit("/", 1)[-1]
    if re.match(r"gpt-(?:5|6)(?:[.-]|$)", bare) and payload.get("reasoning_effort") not in (None, "none"):
        payload.pop("temperature", None)
        payload.pop("top_p", None)
    return payload


class Providers:
    def __init__(self, config, credentials=None):
        self.config = config
        self.credentials = {name: os.environ.get(b.key_env, '') for name, b in config.backends.items()}
        if credentials is not None:
            self.credentials.update(credentials)
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(180, connect=15), follow_redirects=False)
        self.quotas = {}
        self.catalog = {}
        self.catalog_time = 0
        self.quota_lock = asyncio.Lock()
        self.claude_inflight = asyncio.Semaphore(2)

    async def close(self):
        await self.http.aclose()

    def has_credential(self, backend):
        return bool(self.credentials.get(backend))

    def capability_scope(self, backend):
        value = json.dumps(self.config.backends[backend].model_dump(), sort_keys=True) + self.credentials.get(backend, '')
        return backend + ':' + hashlib.sha256(value.encode()).hexdigest()[:24]

    async def discover_capabilities(self, backend_name, full=False):
        from .context import minimum
        backend = self.config.backends[backend_name]
        if backend.adapter in ('codex', 'claude_code'):
            packets = [p async for p in self.bridge('catalog', {
                'models': [r.model for r in self.config.routes.values() if r.backend == backend_name], 'full': full
            }, adapter=backend.adapter)]
            rows = packets[0].get('models', []) if packets else []
            return {m['id']: {**m, 'source': backend.adapter + '_catalog'} for m in rows if isinstance(m, dict) and isinstance(m.get('id'), str)}
        prefix = ''
        if backend.adapter == 'litellm':
            if not full and not any(r.backend == backend_name and r.model.startswith('github_copilot/') for r in self.config.routes.values()):
                return {}
            # Use the installed Copilot adapter's endpoint/auth helpers, never a
            # generic model-family table or a new interactive device login.
            def copilot_auth():
                from litellm.llms.github_copilot.chat.transformation import GithubCopilotConfig
                from litellm.llms.github_copilot.common_utils import get_copilot_default_headers
                adapter = GithubCopilotConfig()
                token = adapter.authenticator._stored_access_token()
                if not token:
                    raise UpstreamError(503, 'missing_credential')
                return adapter.api_base_without_login(), get_copilot_default_headers(token)
            base, headers = await asyncio.to_thread(copilot_auth)
            prefix, source = 'github_copilot/', 'copilot_catalog'
        else:
            base = backend.base_url
            key = self.credentials.get(backend_name, '')
            if (backend.key_env or backend.credential_ref) and not key:
                raise UpstreamError(503, 'missing_credential')
            headers = {'Authorization': 'Bearer ' + key} if key else {}
            source = 'openrouter_catalog' if base.rstrip('/') == 'https://openrouter.ai/api/v1' else 'backend_catalog'
        response = await self.http.get(base.rstrip('/') + '/models', headers=headers, timeout=5)
        response.raise_for_status()
        rows = response.json()['data']
        if source == 'openrouter_catalog' and (full or any(r.backend == backend_name and r.protocol == 'decisions' for r in self.config.routes.values())):
            decisions = await self.http.get(base.rstrip('/') + '/models', params={'output_modalities': 'decisions'}, headers=headers, timeout=5)
            decisions.raise_for_status()
            rows = [*rows, *decisions.json()['data']]
        result = {}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str):
                continue
            top = row.get('top_provider') or {}
            limits = (row.get('capabilities') or {}).get('limits') or {}
            result[prefix + row['id']] = {
                'context_window_tokens': minimum(row.get('context_length'), row.get('context_window'), top.get('context_length'), limits.get('max_context_window_tokens')),
                'max_input_tokens': minimum(row.get('max_input_tokens'), limits.get('max_prompt_tokens')),
                'max_output_tokens': minimum(row.get('max_output_tokens'), top.get('max_completion_tokens'), limits.get('max_output_tokens')),
                'source': source,
            }
            if full:
                result[prefix + row['id']].update({key: row[key] for key in (
                    'name', 'description', 'canonical_slug', 'created', 'pricing', 'architecture',
                    'supported_parameters', 'top_provider', 'context_length', 'capabilities', 'policy'
                ) if key in row})
        return result

    async def bridge(self, action, body=None, adapter="codex"):
        if not self.config.hermes_python:
            raise UpstreamError(503, "hermes_runtime_unconfigured")
        env = {**os.environ, "HERMES_HOME": self.config.hermes_home,
               "ROUTER_HERMES_SOURCE": self.config.hermes_source}
        script = "claude_bridge.py" if adapter == "claude_code" else "hermes_bridge.py"
        proc = await asyncio.create_subprocess_exec(
            self.config.hermes_python, "-u", str(Path(__file__).with_name(script)), action,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env=env, limit=16 * 1024 * 1024)
        try:
            proc.stdin.write(json.dumps(body or {}).encode() + b"\n")
            await proc.stdin.drain()
            proc.stdin.close()
            while line := await asyncio.wait_for(proc.stdout.readline(), timeout=200):
                try:
                    packet = json.loads(line)
                except ValueError:
                    continue  # Hermes' optional startup notices are not protocol frames.
                if "error" in packet:
                    if packet['error'].get('code') == 'context_length_exceeded':
                        raise UpstreamError(400, 'context_length_exceeded')
                    local = packet["error"].get("type") in {"ModuleNotFoundError", "ImportError", "FileNotFoundError", "TypeError", "AttributeError"}
                    raise UpstreamError(503 if local else packet["error"].get("status") or 502,
                                        adapter + ("_runtime_error" if local else "_error"))
                yield packet
            if await proc.wait() != 0:
                raise UpstreamError(502, adapter + "_process_error")
        finally:
            if proc.returncode is None:
                if adapter == "claude_code":
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5)
                    except TimeoutError:
                        proc.kill()
                else:
                    proc.kill()
            await proc.wait()

    async def quota(self, backend):
        adapter = self.config.backends[backend].quota
        if adapter not in ("codex", "claude_code"):
            return None
        async with self.quota_lock:
            old = self.quotas.get(backend)
            if old and time.time() - old[0] < self.config.limits.quota_cache_seconds:
                return old[1]
            try:
                async with asyncio.timeout(25):
                    packets = [x async for x in self.bridge("quota", adapter=adapter)]
                windows = packets[0].get("windows", []) if packets else []
                values = [float(w["used_percent"]) for w in windows if isinstance(w.get("used_percent"), (int, float))]
                result = max(values) if values else None
            except (UpstreamError, TimeoutError):
                result = None
            self.quotas[backend] = (time.time(), result)
            return result

    async def refresh_catalog(self):
        if time.time() - self.catalog_time < 3600:
            return
        try:
            r = await self.http.get("https://openrouter.ai/api/v1/models", timeout=15)
            r.raise_for_status()
            self.catalog = {m["id"]: m for m in r.json()["data"]}
            self.catalog_time = time.time()
        except (httpx.HTTPError, ValueError, KeyError):
            pass

    def prices(self, route):
        r = self.config.routes[route]
        if "openrouter.ai" in self.config.backends[r.backend].base_url and r.model in self.catalog:
            pricing = self.catalog[r.model].get("pricing", {})
            rows = [pricing, *pricing.get("overrides", [])]
            return (max(float(x.get("prompt", 0)) for x in rows) * 1e6,
                    max(float(x.get("completion", 0)) for x in rows) * 1e6)
        return r.input_per_million, r.output_per_million

    async def decision(self, route_name, payload):
        route = self.config.routes[route_name]
        backend = self.config.backends[route.backend]
        key = self.credentials.get(route.backend, "")
        if (backend.key_env or backend.credential_ref) and not key:
            raise UpstreamError(503, "missing_credential")
        try:
            response = await self.http.post(
                "https://openrouter.ai/api/alpha/decisions",
                json={"model": route.model, **payload},
                headers={"Authorization": f"Bearer {key}"})
            if response.status_code != 200:
                raise UpstreamError(response.status_code)
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("Invalid decision response")
            return result
        except (httpx.HTTPError, ValueError):
            raise UpstreamError(502, "decision_response_error") from None

    async def chunks(self, route_name, payload):
        route = self.config.routes[route_name]
        backend = self.config.backends[route.backend]
        payload = {**compatible_payload(route.model, payload), "model": route.model, "stream": True}
        if backend.adapter == "claude_code":
            payload['_piratemap_quota_threshold'] = 100 - self.config.limits.subscription_reserve_percent
            async with self.claude_inflight:
                async for packet in self.bridge("complete", payload, adapter="claude_code"):
                    if "chunk" in packet:
                        yield packet["chunk"]
            return
        if backend.adapter == "codex":
            async for packet in self.bridge("complete", payload):
                if "chunk" in packet:
                    yield packet["chunk"]
            return
        if backend.adapter == "litellm":
            # Only the free SDK's provider adapter is used; routing remains our code.
            import litellm
            litellm.telemetry = False
            payload["stream_options"] = {"include_usage": True}
            try:
                stream = await litellm.acompletion(**payload, num_retries=0)
                try:
                    async for item in stream:
                        yield item.model_dump(exclude_none=True)
                finally:
                    close = getattr(stream, "aclose", None)
                    if close:
                        await close()
            except Exception as exc:
                if is_context_error(exc):
                    raise UpstreamError(400, 'context_length_exceeded') from None
                raise UpstreamError(getattr(exc, "status_code", 502) or 502, "sdk_provider_error") from None
            return
        key = self.credentials.get(route.backend, "")
        if (backend.key_env or backend.credential_ref) and not key:
            raise UpstreamError(503, "missing_credential")
        payload["stream_options"] = {"include_usage": True}
        if "openrouter.ai" in backend.base_url:
            # Require real parameter support and disable upstream opaque model fallbacks.
            payload["provider"] = {"require_parameters": True}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        done = False
        try:
            async with self.http.stream("POST", backend.base_url.rstrip("/") + "/chat/completions", json=payload, headers=headers) as resp:
                if resp.status_code != 200:
                    await resp.aread()
                    if is_context_error(resp.text):
                        raise UpstreamError(400, 'context_length_exceeded')
                    raise UpstreamError(resp.status_code)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        done = True
                        break
                    if not data:
                        continue
                    try:
                        item = json.loads(data)
                    except ValueError:
                        raise UpstreamError(502, "malformed_upstream_stream") from None
                    if "error" in item:
                        if is_context_error(item['error']):
                            raise UpstreamError(400, 'context_length_exceeded')
                        raise UpstreamError(502, "upstream_stream_error")
                    yield item
            if not done:
                raise UpstreamError(502, "incomplete_upstream_stream")
        except httpx.HTTPError:
            raise UpstreamError(502, "upstream_network_error") from None

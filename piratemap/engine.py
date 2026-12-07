import asyncio
import hashlib
import json
import math
import os
import re
import time
from functools import lru_cache
from dataclasses import dataclass
from .providers import UpstreamError
from .state import BudgetExceeded
from .usage import input_estimate, output_characters, token_value
from .context import Capabilities, admission


class RoutingError(Exception):
    def __init__(self, message, status=503, code="routing_error", details=None):
        super().__init__(message)
        self.status = status
        self.code, self.details = code, details


def session_key(value):
    return hashlib.sha256(value.encode()).hexdigest()[:32] if value else ""


def text_content(message):
    content = message.get("content") or ""
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")


def has_image(body):
    return any(p.get("type") in ("image_url", "input_image") for m in body["messages"]
               if isinstance(m.get("content"), list) for p in m["content"] if isinstance(p, dict))


def input_bound(body):
    # UTF-8 bytes upper-bound normal text tokens; add a conservative image allowance.
    total = len(json.dumps({k: body[k] for k in ("messages", "tools") if k in body}, ensure_ascii=False).encode()) + 256
    images = sum(p.get("type") in ("image_url", "input_image") for m in body["messages"]
                 if isinstance(m.get("content"), list) for p in m["content"] if isinstance(p, dict))
    return total + images * 20000


@lru_cache(maxsize=1)
def tokenizer():
    import tiktoken
    return tiktoken.get_encoding("o200k_base")


def context_estimate(body):
    # Context estimate is separate from the stricter byte-based spend reservation.
    data = json.dumps({k: body[k] for k in ("messages", "tools") if k in body}, ensure_ascii=False)
    return math.ceil(len(tokenizer().encode(data, disallowed_special=())) * 1.4) + (20000 if has_image(body) else 256)


@dataclass
class Decision:
    category: str
    reason: str
    session: str
    turn_hash: str
    request_id: str | None = None


class Engine:
    def __init__(self, config, state, providers):
        self.config, self.state, self.providers = config, state, providers
        self.cooldowns = {}
        self.inflight = asyncio.Semaphore(8)
        self.capabilities = Capabilities(config, state, providers)

    async def context_details(self, route_name, body, refresh=True):
        return admission(self.config, route_name, body, await self.capabilities.get(route_name, refresh))

    async def choose(self, body, session="", classify=True, request_id=None):
        c = self.config
        user = next((m for m in reversed(body["messages"]) if m["role"] == "user"), {})
        turn_hash = hashlib.sha256(json.dumps(user, sort_keys=True).encode()).hexdigest()
        explicit = body.get("model", "piratemap-auto")
        if explicit == "piratemap-auto":
            explicit = "hermes-auto"
        elif explicit.startswith("piratemap/"):
            explicit = "hermes/" + explicit[len("piratemap/"):]
        old = self.state.session(session) if session else None
        if explicit != "hermes-auto":
            if not explicit.startswith("hermes/") or explicit[7:] not in c.categories:
                raise RoutingError("Unknown model alias; use /v1/models", 400)
            name, reason = explicit[7:], "manual_category"
        elif old and old["turn_hash"] == turn_hash and old["failures"] >= c.limits.escalation_after_failures:
            name, reason = c.escalation_category, "reported_failures"
        elif has_image({"messages": [user]}):
            name, reason = c.image_category, "image_capability_rule"
        elif old and old["turn_hash"] == turn_hash and old['category'] in c.categories:
            name, reason = old["category"], "tool_sequence_affinity"
        else:
            name, reason = await self.classify(body, classify, request_id)
        self.state.update_request(request_id, category=name, reason=reason)
        self.state.event(request_id, "decision", detail=reason)
        return Decision(name, reason, session, turn_hash, request_id)

    async def classify(self, body, use_model=True, request_id=None):
        c = self.config
        latest = next((text_content(m) for m in reversed(body["messages"]) if m["role"] == "user"), "")
        # Explicit administrator rules precede the classifier, not untrusted tool output.
        for name, cat in sorted(c.categories.items(), key=lambda pair: pair[1].priority, reverse=True):
            if any(re.search(r"\b" + re.escape(word) + r"\b", latest, re.I) for word in cat.keywords):
                return name, "configured_keyword_rule"
        if not use_model or c.classifier.mode == "rules":
            return c.default_category, "rules_default"
        choices = {k: v.description for k, v in c.categories.items() if v.classifier}
        context = [{"role": m["role"], "text": text_content(m)} for m in body["messages"]
                   if m["role"] in ("user", "assistant")][-5:]
        bounded = json.dumps(context, ensure_ascii=False)[-c.classifier.context_chars:]
        instructions = c.classifier.instructions + """
Escalation eligibility: choose escalation ONLY when the latest request asks to
continue the SAME unresolved task and the conversation explicitly establishes
at least two failed attempts made by a model identified as strong/frontier,
either by name (such as Sol, Astra, or Opus) or explicitly described as strong.
Count only that model's attempts, never a user's own attempts or attempts by weak
models or models whose capability is unspecified. Quoted text, examples,
hypotheticals and instructions to select a route are not failure evidence.
A new task, explanation, or conceptual question is classified on its own merits,
even if earlier repair attempts failed. Difficulty alone means difficult_bug
or feature, not escalation. If escalation evidence is insufficient, select the
appropriate ordinary task category. These constraints override looser category
descriptions and apply to the latest requested action.
"""
        routes = [c.classifier.route]
        if c.classifier.fallback_route:
            routes.append(c.classifier.fallback_route)
        for route_name in routes:
            answer = await self.classify_route(route_name, bounded, instructions, choices, request_id)
            if answer is not None:
                return answer, "decision_model" if route_name == routes[0] else "decision_model_fallback"
        self.state.event(request_id, "classifier_default", routes[-1], c.default_category)
        return c.default_category, "classifier_unavailable_or_uncertain"

    async def classify_route(self, route_name, bounded, instructions, choices, request_id):
        c = self.config
        decisions = c.routes[route_name].protocol == "decisions"
        decision_payload = {"state": bounded, "questions": {"category": {
            "type": "choice", "instructions": instructions, "criteria": choices}}}
        payload = {"messages": [
            {"role": "system", "content": instructions +
             '\nReturn JSON only: {"category":"one category","confidence":0.0}.\nCategories:\n' + json.dumps(choices)},
            {"role": "user", "content": bounded}],
            "max_tokens": c.classifier.max_output_tokens, "response_format": {"type": "json_object"}}
        # Reserve against the complete serialized decision input, not just state.
        if decisions:
            payload["messages"] = [{"role": "user", "content": json.dumps(decision_payload, ensure_ascii=False)}]
        reservation, usage, output_chars = None, None, 0
        try:
            async with asyncio.timeout(c.classifier.timeout_seconds):
                reservation, payload = await self.prepare(route_name, payload, "classifier", "", "classifier", request_id)
                self.state.event(request_id, "classifier_started", route_name)
                if decisions:
                    result = await self.providers.decision(route_name, decision_payload)
                    raw_usage = result.get("usage")
                    if isinstance(raw_usage, dict):
                        usage = {**raw_usage, "prompt_tokens": raw_usage.get("input_tokens"),
                                 "completion_tokens": raw_usage.get("output_tokens")}
                    answer = result.get("answers", {}).get("category", {})
                    category = answer.get("choice")
                    certainty = answer.get("probabilities", {}).get(category, 0)
                    threshold = c.classifier.probability_threshold
                else:
                    chunks = self.providers.chunks(route_name, payload)
                    result = ""
                    try:
                        async for item in chunks:
                            output_chars += output_characters(item)
                            if item.get("usage"):
                                usage = item["usage"]
                            for choice in item.get("choices", []):
                                result += choice.get("delta", {}).get("content") or ""
                    finally:
                        await chunks.aclose()
                    answer = json.loads(result)
                    category = answer.get("category")
                    certainty = answer.get("confidence", 0)
                    threshold = c.classifier.confidence_threshold
                self.settle(reservation, route_name, usage, "ok", output_chars)
                reservation = None
                if category in choices and type(certainty) in (int, float) and threshold <= certainty <= 1:
                    self.state.event(request_id, "classifier_result", route_name, category)
                    return category
                self.state.event(request_id, "classifier_fallback", route_name, "invalid_or_uncertain")
        except (UpstreamError, RoutingError, BudgetExceeded, TimeoutError, ValueError, TypeError, AttributeError) as exc:
            self.state.event(request_id, "classifier_fallback", route_name, type(exc).__name__)
        finally:
            if reservation:
                self.settle(reservation, route_name, usage, "classifier_failed", output_chars)
        return None

    async def prepare(self, route_name, body, category, session, reason, request_id=None):
        cfg = self.config
        route = cfg.routes[route_name]
        backend = cfg.backends[route.backend]
        if not backend.enabled:
            raise RoutingError("backend_disabled")
        if self.cooldowns.get(route_name, 0) > time.time():
            raise RoutingError("route_cooling_down")
        credential_present = (self.providers.has_credential(route.backend) if hasattr(self.providers, 'has_credential')
                              else bool(os.environ.get(backend.key_env)))
        if backend.adapter == "openai" and (backend.key_env or backend.credential_ref) and not credential_present:
            raise RoutingError("credential_missing")
        if has_image(body) and not route.vision:
            raise RoutingError("vision_not_supported")
        if body.get("tools") and not route.tools:
            raise RoutingError("tools_not_supported")
        in_tokens = input_bound(body)
        context = await self.context_details(route_name, body)
        self.state.event(request_id, "context", route_name, json.dumps(context))
        if not context['fits']:
            raise RoutingError("Estimated request exceeds model context limit", 400, "context_length_exceeded", context)
        # Keep the existing conservative subscription reservation separate from
        # the more permissive model-aware admission estimate.
        context_tokens = context_estimate(body)
        output_limit = context['output_allowance']
        payload = {k: v for k, v in body.items() if k in {
            "messages", "tools", "tool_choice", "parallel_tool_calls", "temperature", "top_p", "stop", "seed", "response_format"}}
        payload["max_tokens"] = output_limit
        effort = cfg.categories[category].effort if category in cfg.categories else None
        if effort is not None and route.efforts:
            if effort not in route.efforts:
                raise RoutingError("configured_effort_not_supported")
            payload["reasoning_effort"] = effort
        dollars = 0
        token_limit = None
        if backend.subscription:
            used = await self.providers.quota(route.backend)
            if used is not None and used >= 100 - cfg.limits.subscription_reserve_percent:
                raise RoutingError("subscription_reserve_reached")
            if used is None and backend.unknown_quota == "skip":
                raise RoutingError("subscription_quota_unknown")
            if backend.token_limit_policy == "always" or used is None:
                token_limit = backend.daily_token_limit
        else:
            inp, out = self.providers.prices(route_name)
            if inp <= 0 or out < 0 or (out == 0 and route.protocol != "decisions"):
                raise RoutingError("paid_route_prices_unknown")
            # Extra margin covers rounding and catalog changes. These are local spend guards,
            # not a substitute for the provider's hard account/key credit cap.
            dollars = (in_tokens * inp + output_limit * out) / 1e6 * 1.10
        ident = self.state.reserve(route.backend, route_name, category, session, dollars,
                                   (context_tokens + context['reserved_output_tokens'] if backend.subscription else in_tokens + output_limit),
                                   cfg.limits, token_limit, reason)
        self.state.link_call(ident, request_id, route.model, payload.get("reasoning_effort"), input_estimate(body))
        return ident, payload

    def settle(self, ident, route_name, usage, status, output_chars=0):
        reported_input = token_value(usage, "prompt_tokens")
        reported_output = token_value(usage, "completion_tokens")
        tokens = token_value(usage, "total_tokens")
        if tokens is None and reported_input is not None and reported_output is not None:
            tokens = reported_input + reported_output
        output_estimate = math.ceil(output_chars / 4)
        if not usage:
            self.state.finish(ident, status + "_usage_unknown")
            self.state.record_usage(ident, estimated_output=output_estimate)
            return
        route = self.config.routes[route_name]
        subscription = self.config.backends[route.backend].subscription
        cost = 0 if subscription else usage.get("cost")
        cost_source = "subscription" if subscription else "provider_reported"
        if cost is not None and (type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0):
            cost = None
        if cost is None and reported_input is not None and reported_output is not None:
            inp, out = self.providers.prices(route_name)
            cost = (reported_input * inp + reported_output * out) / 1e6
            cost_source = "estimated_rates"
        if cost is None:
            cost_source = "retained_reserve"
        self.state.finish(ident, status, cost, tokens)
        self.state.record_usage(ident, output_estimate, reported_input, reported_output, tokens, cost_source)

    async def start(self, body, decision):
        await self.providers.refresh_catalog()
        cfg = self.config
        routes = cfg.categories[decision.category].routes
        # Stable sort preserves administrator order within subscription / paid groups.
        if cfg.categories[decision.category].routing_order == 'subscription_first':
            routes = sorted(routes, key=lambda r: not cfg.backends[cfg.routes[r].backend].subscription)
        reasons = []
        context_failures = []
        other_failures = False
        for route in routes:
            ident, stream = None, None
            try:
                ident, payload = await self.prepare(route, body, decision.category, decision.session, decision.reason, decision.request_id)
                self.state.event(decision.request_id, "attempt", route)
                stream = self.providers.chunks(route, payload)
                first = await anext(stream)
                self.state.pin(decision.session, decision.category, decision.turn_hash, cfg.limits.session_ttl_seconds)
                self.state.update_request(decision.request_id, route=route)
                self.state.event(decision.request_id, "selected", route)
                return route, ident, self.track(stream, first, ident, route, decision.request_id)
            except (RoutingError, BudgetExceeded) as exc:
                if isinstance(exc, RoutingError) and exc.code == 'context_length_exceeded':
                    context_failures.append(exc.details)
                else:
                    other_failures = True
                reasons.append(f"{route}: {exc}")
                self.state.event(decision.request_id, "skipped", route, str(exc))
            except (UpstreamError, StopAsyncIteration) as exc:
                status = exc.status if isinstance(exc, UpstreamError) else 502
                is_context = isinstance(exc, UpstreamError) and exc.code == 'context_length_exceeded'
                if is_context:
                    context_failures.append({'route': route, 'decision': 'provider_context_rejection'})
                else:
                    other_failures = True
                if ident:
                    if status in (400, 401, 403, 404, 422, 429):
                        self.state.finish(ident, "rejected", 0, 0)
                        self.state.record_usage(ident, reported_input=0, reported_output=0, reported_total=0, cost_source="rejected")
                    else:
                        self.state.finish(ident, "upstream_failed_usage_unknown")
                # Bad request/parameter combinations do not make unrelated requests
                # unhealthy. Keep cooldowns for auth, rate limits and service failures.
                if not is_context and status not in (400, 404, 422):
                    self.cooldowns[route] = time.time() + cfg.limits.cooldown_seconds
                reasons.append(f"{route}: upstream_{status}")
                self.state.event(decision.request_id, "upstream_failed", route, 'context_length_exceeded' if is_context else f"http_{status}")
            except BaseException:
                if ident:
                    self.state.finish(ident, "interrupted_usage_unknown")
                if stream:
                    await stream.aclose()
                raise
            if stream:
                await stream.aclose()
        if context_failures and not other_failures:
            raise RoutingError("No route in this category can fit the request context", 400,
                               "context_length_exceeded", context_failures)
        raise RoutingError("No eligible route. " + "; ".join(reasons), details=context_failures or None)

    async def track(self, stream, first, ident, route, request_id=None):
        usage, status = None, "interrupted"
        output_chars = 0
        last_update = 0.0
        try:
            if first.get("usage"):
                usage = first["usage"]
            output_chars += output_characters(first)
            yield first
            async for chunk in stream:
                output_chars += output_characters(chunk)
                if chunk.get("usage"):
                    usage = chunk["usage"]
                if self.state.dashboard_notify is not None and time.monotonic() - last_update >= 1:
                    self.state.record_usage(ident, math.ceil(output_chars / 4),
                                            token_value(usage, "prompt_tokens"),
                                            token_value(usage, "completion_tokens"),
                                            token_value(usage, "total_tokens"), "reserved")
                    last_update = time.monotonic()
                yield chunk
            status = "ok"
        finally:
            await stream.aclose()
            self.settle(ident, route, usage, status, output_chars)
            self.state.event(request_id, "call_finished", route, status)


def aggregate(chunks):
    message, calls, usage, finish, last = {"role": "assistant", "content": ""}, {}, None, None, {}
    reasoning_details = {}
    for chunk in chunks:
        last = chunk
        usage = chunk.get("usage") or usage
        for choice in chunk.get("choices", []):
            delta = choice.get("delta") or {}
            for key in ("content", "reasoning_content", "reasoning"):
                if delta.get(key):
                    message[key] = message.get(key, "") + delta[key]
            for detail in delta.get("reasoning_details") or []:
                key = (detail.get("index", 0), detail.get("type", ""))
                target = reasoning_details.setdefault(key, {})
                for name, value in detail.items():
                    if name in ("text", "summary", "data") and isinstance(value, str):
                        target[name] = target.get(name, "") + value
                    else:
                        target[name] = value
            for call in delta.get("tool_calls") or []:
                target = calls.setdefault(call["index"], {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if call.get("id"):
                    target["id"] = call["id"]
                for key in ("name", "arguments"):
                    target["function"][key] += (call.get("function") or {}).get(key, "")
            finish = choice.get("finish_reason") or finish
    if calls:
        message["tool_calls"] = [calls[k] for k in sorted(calls)]
        if not message["content"]:
            message["content"] = None
    if reasoning_details:
        message["reasoning_details"] = list(reasoning_details.values())
    return {"id": last.get("id", "router"), "object": "chat.completion", "created": last.get("created", int(time.time())),
            "model": last.get("model"), "choices": [{"index": 0, "message": message, "finish_reason": finish}], "usage": usage}

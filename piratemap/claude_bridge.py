"""Private bridge to Hermes' official Claude Code provider. Never reads login files."""
import json
import math
import os
import signal
import sys
try:
    from .provider_errors import is_context_error
except ImportError:
    from provider_errors import is_context_error


class SubscriptionUnavailable(Exception):
    status_code = 429


def subscription_windows(limits):
    # Refuse even the first potentially paid request, not merely the next request
    # after Claude reports overage. Unknown billing state fails closed as well.
    extra = limits.get('extra_usage') if isinstance(limits, dict) else None
    if not isinstance(extra, dict) or extra.get('is_enabled') is not False:
        raise SubscriptionUnavailable('claude_extra_usage_enabled_or_unknown')
    rows = limits.get('limits') or []
    if rows:
        values = [r.get('percent') for r in rows if isinstance(r, dict)]
    else:
        values = [v.get('utilization') for k, v in limits.items()
                  if k.startswith(('five_hour', 'seven_day')) and isinstance(v, dict)]
    values = [v for v in values if type(v) in (int, float) and math.isfinite(v) and v >= 0]
    if not values:
        raise SubscriptionUnavailable('claude_quota_unknown')
    return [{'used_percent': v} for v in values]


def prepare_payload(request):
    payload = dict(request)
    effort = payload.pop('reasoning_effort', None)
    if effort:
        payload['extra_body'] = {'reasoning': {'effort': effort}}
    payload['stream'] = True
    payload['stream_options'] = {'include_usage': True}
    return payload


def main(emit):
    sys.path.insert(0, os.environ['ROUTER_HERMES_SOURCE'])
    from providers import get_provider_profile
    profile = get_provider_profile('claude-subscription-directsdk-experimental')
    if profile is None:
        raise ImportError('Claude subscription provider plugin is not installed')
    plugin = sys.modules[type(profile).__module__]
    request = json.loads(sys.stdin.readline() or '{}')
    if sys.argv[1] == 'catalog':
        if request.get('full'):
            rows = profile.discover_models()
            if rows is None:
                raise RuntimeError('Account model catalog unavailable')
            emit({'models': [{**{key: row[key] for key in ('id', 'label', 'note') if key in row},
                              'context_window_tokens': profile.get_model_context_length(row['id'])}
                             for row in rows if isinstance(row, dict) and row.get('id')]})
            return
        emit({'models': [{'id': model, 'context_window_tokens': profile.get_model_context_length(model)}
                         for model in request.get('models', [])]})
        return
    limits, _ = plugin._directsdk_setup.fetch_usage(timeout=15)
    windows = subscription_windows(limits)
    if sys.argv[1] == 'quota':
        emit({'windows': windows})
        return
    threshold = request.pop('_piratemap_quota_threshold', 80)
    if max(w['used_percent'] for w in windows) >= threshold:
        raise SubscriptionUnavailable('claude_subscription_reserve_reached')
    client = profile.create_client(timeout=180)
    stream = None

    def cancelled(*_):
        client.cancel()
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, cancelled)
    try:
        stream = client.chat.completions.create(**prepare_payload(request))
        for item in stream:
            emit({'chunk': item.model_dump(exclude_none=True)})
    finally:
        if stream is not None:
            stream.close()
        client.close()


if __name__ == '__main__':
    def emit(value):
        print(json.dumps(value, separators=(',', ':')), flush=True)
    try:
        main(emit)
    except Exception as exc:
        # Fixed class names/status only; provider error text may contain user data.
        status = getattr(exc, 'status_code', 502)
        if type(exc).__name__ in ('RequestRejected', 'ClaudeModelNotFound'):
            status = 400
        emit({'error': {'type': type(exc).__name__, 'status': status,
                        'code': 'context_length_exceeded' if is_context_error(exc) else 'upstream_error'}})
        sys.exit(1)

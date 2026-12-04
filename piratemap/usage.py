"""Cheap telemetry estimates, deliberately independent of budget reservations.

No extra tokenizer or model calls. Four text characters per token is only a rough
heuristic; images receive a clearly estimated allowance, not base64 text tokens.
"""
import math


def input_estimate(body):
    def count(value):
        if isinstance(value, str):
            return len(value)
        if isinstance(value, list):
            return sum(count(v) for v in value)
        if isinstance(value, dict):
            if value.get("type") in ("image_url", "input_image"):
                return 4000  # 1,000 estimated tokens/image; not a provider billing rule.
            return sum(len(str(k)) + count(v) + 4 for k, v in value.items())
        return 4
    return math.ceil(count({k: body[k] for k in ("messages", "tools") if k in body}) / 4)


def output_characters(chunk):
    count = 0
    for choice in chunk.get("choices", []):
        delta = choice.get("delta") or {}
        count += len(delta.get("content") or "")
        # Providers often repeat the same reasoning in multiple formats. Count one.
        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
        if isinstance(reasoning, str):
            count += len(reasoning)
        else:
            count += sum(len(d.get("text") or d.get("summary") or "") for d in delta.get("reasoning_details") or [])
        for call in delta.get("tool_calls") or []:
            function = call.get("function") or {}
            count += len(function.get("name") or "") + len(function.get("arguments") or "")
    return count


def token_value(usage, key):
    value = (usage or {}).get(key)
    return value if type(value) is int and value >= 0 else None

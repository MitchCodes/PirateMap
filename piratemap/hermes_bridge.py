"""Private subprocess bridge: Hermes owns OAuth refresh; secrets never leave this process.

The router consumes NDJSON on a private pipe, not a listening credential service.
Run with Hermes' Python and source path. No prompts or tokens are logged.
"""
import json
import os
import sys
import time
from provider_errors import is_context_error, ContextLimitError


def emit(value):
    print(json.dumps(value, separators=(",", ":")), flush=True)


def main():
    sys.path.insert(0, os.environ["ROUTER_HERMES_SOURCE"])
    from hermes_cli.auth_codex import resolve_codex_runtime_credentials
    from agent.codex_headers import codex_account_headers, codex_cloudflare_headers
    action = sys.argv[1]
    request = json.loads(sys.stdin.readline() or "{}")
    credentials = resolve_codex_runtime_credentials()
    token, base = credentials["api_key"], credentials["base_url"].rstrip("/")
    headers = {**codex_cloudflare_headers(token, base_url=base), **codex_account_headers(token)}
    import httpx
    if action == "quota":
        from agent.account_usage import _codex_backend_urls
        with httpx.Client(timeout=15) as client:
            r = client.get(_codex_backend_urls(base)[0], headers={**headers, "Authorization": f"Bearer {token}"})
            r.raise_for_status()
            data = r.json()
        windows = [{"used_percent": w["used_percent"], "reset_at": w.get("reset_at")} for w in
                   (data.get("rate_limit") or {}).values() if isinstance(w, dict) and "used_percent" in w]
        emit({"windows": windows})
        return
    if action == "catalog":
        with httpx.Client(timeout=20) as client:
            r = client.get(base + "/models", params={"client_version": "0.130.0"},
                           headers={**headers, "Authorization": f"Bearer {token}"})
            r.raise_for_status()
            data = r.json()
        emit({"models": [{"id": m.get("slug"), "context_window_tokens": m.get("context_window"),
                          "max_input_tokens": m.get("max_input_tokens"), "max_output_tokens": m.get("max_output_tokens"),
                          **({key: m[key] for key in ('display_name', 'description', 'supported_reasoning_levels', 'input_modalities', 'supports_image_detail_original') if key in m} if request.get('full') else {})}
                         for m in data.get("models", [])]})
        return
    from agent.codex_responses_adapter import _chat_messages_to_responses_input, _responses_tools
    from openai import OpenAI
    payload = {
        "model": request["model"],
        "instructions": "Follow the conversation instructions and use the provided tools when appropriate.",
        "input": _chat_messages_to_responses_input(request["messages"], drop_replay_item_ids=True,
                                                  replay_encrypted_reasoning=False),
        "store": False, "stream": True,
    }
    if request.get("tools"):
        payload["tools"] = _responses_tools(request["tools"])
    if request.get("reasoning_effort"):
        payload["reasoning"] = {"effort": request["reasoning_effort"], "summary": "auto"}
    if request.get("tool_choice") is not None:
        choice = request["tool_choice"]
        payload["tool_choice"] = {"type": "function", "name": choice["function"]["name"]} if isinstance(choice, dict) else choice
    if request.get("parallel_tool_calls") is not None:
        payload["parallel_tool_calls"] = request["parallel_tool_calls"]
    tool_indices = {}
    completion_id = "chatcmpl-router-" + str(time.time_ns())
    created = int(time.time())

    def chunk(delta=None, finish=None, usage=None):
        result = {"id": completion_id, "object": "chat.completion.chunk", "created": created,
                  "model": request["model"], "choices": [] if usage else
                  [{"index": 0, "delta": delta or {}, "finish_reason": finish}]}
        if usage is not None:
            result["usage"] = usage
        emit({"chunk": result})

    complete = False
    with OpenAI(api_key=token, base_url=base, default_headers=headers, timeout=180, max_retries=0) as client:
        with client.responses.create(**payload) as stream:
            for event in stream:
                typ = event.type
                if typ == "response.output_text.delta":
                    chunk({"content": event.delta})
                elif typ == "response.reasoning_summary_text.delta":
                    chunk({"reasoning_content": event.delta})
                elif typ == "response.output_item.added" and event.item.type == "function_call":
                    idx = len(tool_indices)
                    tool_indices[event.output_index] = idx
                    chunk({"tool_calls": [{"index": idx, "id": event.item.call_id, "type": "function",
                                            "function": {"name": event.item.name, "arguments": ""}}]})
                elif typ == "response.function_call_arguments.delta":
                    chunk({"tool_calls": [{"index": tool_indices[event.output_index], "function": {"arguments": event.delta}}]})
                elif typ in ("response.completed", "response.incomplete"):
                    complete = True
                    chunk(finish="length" if typ == "response.incomplete" else "tool_calls" if tool_indices else "stop")
                    usage = event.response.usage
                    if usage:
                        chunk(usage={"prompt_tokens": usage.input_tokens, "completion_tokens": usage.output_tokens,
                                     "total_tokens": usage.total_tokens})
                elif typ in ("error", "response.failed"):
                    if is_context_error(event.model_dump()):
                        raise ContextLimitError()
                    raise RuntimeError("Upstream response failed")
    if not complete:
        raise RuntimeError("Upstream stream ended before completion")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Provider bodies can contain credentials or prompt fragments: never serialize exception text.
        emit({"error": {"type": type(exc).__name__, "status": getattr(exc, "status_code", 502),
                        "code": "context_length_exceeded" if is_context_error(exc) else "upstream_error"}})
        sys.exit(1)

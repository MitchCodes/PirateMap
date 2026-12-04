"""Read stored request traces through the local authenticated API."""
from datetime import datetime, timezone
import json
import time


def format_request(item, details=False):
    timestamp = datetime.fromtimestamp(item["ts"], timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    lines = [f"{timestamp}  {item['id']}  {item['status']}  {item['duration_ms']}ms",
             f"  {item['kind']}  {item.get('alias') or '-'} -> {item.get('category') or '-'} -> {item.get('route') or '-'}",
             f"  reason={item.get('reason') or '-'}  accounting_usd={item['accounting_usd']:.6f}"]
    for call in item["calls"]:
        total = ("~" if call["token_source"] != "reported" else "") + str(call["total_tokens"])
        inp = ("~" if call["reported_input"] is None else "") + str(call["input_tokens"])
        out = ("~" if call["reported_output"] is None else "") + str(call["output_tokens"])
        lines.append(f"  {call['category']}: {call['route']} [{call['backend']}] {call['model']} effort={call['effort'] or 'default'}")
        lines.append(f"    {call['status']}  tokens={total} ({call['token_source']}; in={inp}, out={out})  cost_source={call['cost_source']}")
    if details:
        for event in item["events"]:
            lines.append(f"    {event['kind']}: {event.get('route') or '-'} {event.get('detail') or ''}".rstrip())
    return "\n".join(lines)


def review_logs(client, args):
    params = {"limit": args.limit}
    for name, value in (("request_id", args.request), ("route", args.route), ("status", args.status)):
        if value:
            params[name] = value
    try:
        while True:
            response = client.get("/v1/router/logs", params=params)
            response.raise_for_status()
            data = response.json()
            for item in sorted(data["requests"], key=lambda r: r["activity"]):
                print(json.dumps(item, separators=(",", ":")) if args.json else format_request(item, args.details), flush=True)
            if not args.follow:
                if not data["requests"] and not args.json:
                    print("No matching requests logged. Traces begin with PirateMap 0.2.0; older accounting remains in status.")
                return
            params["after"] = data["next_cursor"]
            time.sleep(2)
    except KeyboardInterrupt:
        return

import argparse
import asyncio
import json
import os
import secrets
from importlib.resources import files
from pathlib import Path
import httpx
from dotenv import load_dotenv
from . import __version__
from .config import load_config
from .providers import Providers


def initialize(directory):
    target = Path(directory).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    destinations = [target / "config.yaml", target / ".env"]
    if any(p.exists() for p in destinations):
        raise SystemExit("config.yaml or .env already exists; refusing to overwrite your settings")
    template = files("piratemap").joinpath("templates")
    data = [template.joinpath("config.example.yaml").read_text(encoding="utf-8"),
            template.joinpath(".env.example").read_text(encoding="utf-8").replace("GENERATE_A_RANDOM_KEY", secrets.token_urlsafe(36))]
    for destination, content in zip(destinations, data):
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
    print(f"PirateMap initialized in {target}. Add provider credentials to .env, then run piratemap check.")


def main():
    parser = argparse.ArgumentParser(description="PirateMap — chart a course to the right model")
    parser.add_argument("--version", action="version", version=f"PirateMap {__version__}")
    parser.add_argument("--config", default=os.environ.get("PIRATEMAP_CONFIG", os.environ.get("ROUTER_CONFIG", "config.yaml")))
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init", help="Create config.yaml and a private .env without overwriting files")
    p.add_argument("directory", nargs="?", default=".")
    p = sub.add_parser("serve", help="Run the authenticated local API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=4000)
    sub.add_parser("check")
    sub.add_parser("status")
    sub.add_parser("catalog", help="Probe models on the configured Hermes Codex account")
    p = sub.add_parser("logs", help="Review stored request routing and usage without model calls")
    p.add_argument("--limit", type=int, default=20, choices=range(1, 201), metavar="1..200")
    p.add_argument("--request", help="Filter by the full x-router-request-id")
    p.add_argument("--route", help="Filter by any attempted or skipped route")
    p.add_argument("--status", choices=["running", "completed", "failed", "rejected", "interrupted"])
    p.add_argument("--details", action="store_true", help="Include each routing decision and skipped candidate")
    p.add_argument("--follow", action="store_true", help="Poll for new or updated requests every two seconds")
    p.add_argument("--json", action="store_true", help="Output one JSON object per request snapshot (JSONL)")
    for name in ["preview", "ask"]:
        p = sub.add_parser(name)
        p.add_argument("prompt")
        p.add_argument("--model", default="piratemap-auto")
        p.add_argument("--session", default="piratemap-cli")
        if name == "preview":
            p.add_argument("--classify", action="store_true", help="Allow a billable classifier call")
    p = sub.add_parser("outcome")
    p.add_argument("session")
    p.add_argument("event_id", help="Unique id for this outcome; duplicates are ignored")
    p.add_argument("result", choices=["success", "failure"])
    args = parser.parse_args()
    if args.command == "init":
        initialize(args.directory)
        return
    config_path = Path(args.config).expanduser().resolve()
    load_dotenv(config_path.parent / ".env")
    try:
        config = load_config(str(config_path))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot load valid configuration ({type(exc).__name__}). Check {config_path} against config.example.yaml.") from None
    if args.command == "check":
        if config.dashboard.enabled and len(os.environ.get("PIRATEMAP_DASHBOARD_KEY", "")) < 24:
            raise SystemExit("Enabled dashboard requires PIRATEMAP_DASHBOARD_KEY of at least 24 characters")
        print(f"Valid: {len(config.categories)} categories, {len(config.routes)} routes. This checks schema, not account access.")
        return
    if args.command == "serve":
        import uvicorn
        from .app import create_app
        uvicorn.run(create_app(config), host=args.host, port=args.port, access_log=False)
        return
    if args.command == "catalog":
        async def catalog():
            p = Providers(config)
            try:
                async for result in p.bridge("catalog"):
                    print(json.dumps(result, indent=2))
            finally:
                await p.close()
        asyncio.run(catalog())
        return
    key = os.environ.get("PIRATEMAP_API_KEY", os.environ.get("ROUTER_API_KEY", ""))
    if not key:
        raise SystemExit("Set PIRATEMAP_API_KEY in the configuration directory's .env")
    headers = {"Authorization": "Bearer " + key}
    base = os.environ.get("PIRATEMAP_URL", "http://127.0.0.1:4000")
    with httpx.Client(base_url=base, headers=headers, timeout=240) as client:
        if args.command == "logs":
            from .logs import review_logs
            review_logs(client, args)
            return
        if args.command == "status":
            r = client.get("/v1/router/status")
        elif args.command == "outcome":
            r = client.post("/v1/router/outcomes", json={"session_id": args.session, "event_id": args.event_id, "success": args.result == "success"})
        else:
            body = {"model": args.model, "messages": [{"role": "user", "content": args.prompt}]}
            if args.command == "preview":
                body["invoke_classifier"] = args.classify
            r = client.post("/v1/router/preview" if args.command == "preview" else "/v1/chat/completions",
                            json=body, headers={"x-piratemap-session-id": args.session})
        print(json.dumps(r.json(), indent=2))
        for key in ["x-router-category", "x-router-route", "x-router-reason", "x-router-request-id", "x-router-call-id"]:
            if key in r.headers:
                print(f"{key}: {r.headers[key]}")
        r.raise_for_status()


if __name__ == "__main__":
    main()

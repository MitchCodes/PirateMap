"""Verify the signed-in Copilot account before enabling its configured routes."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import httpx
import yaml
from .config import load_config


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--enable", action="store_true")
    args = parser.parse_args()
    config = load_config("config.yaml")
    token_file = Path(os.environ.get("GITHUB_COPILOT_TOKEN_DIR", str(Path.home()/".config/litellm/github_copilot"))) / "access-token"
    if not token_file.exists():
        raise SystemExit("Run python -m piratemap.copilot_login first")
    token = token_file.read_text().strip()
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json",
               "copilot-integration-id": "vscode-chat", "editor-version": "vscode/1.95.0",
               "editor-plugin-version": "copilot-chat/0.26.7"}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get("https://api.githubcopilot.com/models", headers=headers)
        if r.status_code != 200:
            raise SystemExit(f"Copilot model catalog returned HTTP {r.status_code}; backend left disabled")
        catalog = r.json()
    available = {m["id"] for m in catalog.get("data", [])}
    matches = {name: route for name, route in config.routes.items()
               if route.backend == "copilot" and route.model.removeprefix("github_copilot/") in available}
    print("Configured models available:", list(matches), flush=True)
    print("Other model IDs:", sorted(available), flush=True)
    if not matches:
        raise SystemExit("No configured Copilot models available. Update model IDs before enabling.")
    import litellm
    litellm.telemetry = False
    verified = []
    for name, route in matches.items():
        kwargs = {"model": route.model, "messages": [{"role": "user", "content": "Reply exactly OK. Do not use tools."}], "max_tokens": 64, "num_retries": 0}
        if route.efforts:
            kwargs["reasoning_effort"] = route.efforts[0]
        try:
            result = await litellm.acompletion(**kwargs)
            if "OK" not in (result.choices[0].message.content or ""):
                print(name, "unexpected response; not enabled", flush=True)
                continue
            verified.append(name)
            print(name, "inference passed", flush=True)
        except Exception as exc:
            print(name, "failed:", type(exc).__name__, getattr(exc, "status_code", None), flush=True)
    if args.enable and verified:
        p = Path("config.yaml")
        data = yaml.safe_load(p.read_text())
        data["backends"]["copilot"]["enabled"] = True
        # Never leave unverified Copilot candidates in an active category.
        for category in data["categories"].values():
            category["routes"] = [r for r in category["routes"] if data["routes"][r]["backend"] != "copilot" or r in verified]
        temporary = p.with_suffix(".yaml.tmp")
        temporary.write_text(yaml.safe_dump(data, sort_keys=False))
        temporary.chmod(0o600)
        temporary.replace(p)
        print("Verified Copilot routes enabled. Restart PirateMap to apply.")
    elif args.enable:
        raise SystemExit("No inference test passed. Copilot remains disabled.")


if __name__ == "__main__":
    asyncio.run(main())

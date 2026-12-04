"""Interactive GitHub device flow using the SDK's app, with the full server expiry.

The SDK's one-minute polling window is too short for an asynchronous setup chat.
"""
import os
from pathlib import Path
import time
import httpx


def main():
    from litellm.llms.github_copilot.authenticator import (
        Authenticator, DEFAULT_GITHUB_CLIENT_ID, DEFAULT_GITHUB_DEVICE_CODE_URL,
        DEFAULT_GITHUB_ACCESS_TOKEN_URL)
    auth = Authenticator()
    target = Path(auth.access_token_file)
    if target.exists() and target.read_text().strip():
        print("Copilot token already stored; verify it with a model request.", flush=True)
        return
    client_id = os.environ.get("GITHUB_COPILOT_CLIENT_ID", DEFAULT_GITHUB_CLIENT_ID)
    with httpx.Client(timeout=20, headers={"Accept": "application/json"}) as client:
        r = client.post(DEFAULT_GITHUB_DEVICE_CODE_URL, json={"client_id": client_id, "scope": "read:user"})
        r.raise_for_status()
        device = r.json()
        print(f"Open {device['verification_uri']} and enter {device['user_code']}", flush=True)
        print(f"This code is valid for {device.get('expires_in', 900)} seconds.", flush=True)
        deadline = time.monotonic() + min(device.get("expires_in", 900), 1800)
        interval = max(device.get("interval", 5), 5)
        while time.monotonic() < deadline:
            time.sleep(interval)
            r = client.post(DEFAULT_GITHUB_ACCESS_TOKEN_URL, json={"client_id": client_id,
                "device_code": device["device_code"], "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
            r.raise_for_status()
            data = r.json()
            if data.get("access_token"):
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                tmp = target.with_suffix(".tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(data["access_token"])
                tmp.replace(target)
                target.chmod(0o600)
                print("COPILOT_LOGIN_COMPLETE", flush=True)
                return
            error = data.get("error")
            if error == "slow_down":
                interval += 5
            elif error not in ("authorization_pending", None):
                raise SystemExit("GitHub device flow ended: " + str(error))
    raise SystemExit("Code expired. Run the login command again.")


if __name__ == "__main__":
    main()

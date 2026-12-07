"""Fixed provider login operations; token material never appears in output."""
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace


def emit(data):
    sys.__stdout__.write(json.dumps(data) + '\n')
    sys.__stdout__.flush()


def codex():
    sys.path.insert(0, os.environ['ROUTER_HERMES_SOURCE'])
    from hermes_cli.auth_codex import (CODEX_OAUTH_CLIENT_ID, _codex_request_device_code,
        _codex_poll_authorization_code, _codex_exchange_authorization_code, _save_codex_tokens)
    issuer = 'https://auth.openai.com'
    device = _codex_request_device_code(issuer, CODEX_OAUTH_CLIENT_ID)
    emit({'status': 'waiting', 'verification_uri': issuer + '/codex/device',
          'user_code': device['user_code'], 'expires_at': time.time() + min(int(device.get('expires_in', 900)), 900)})
    code = _codex_poll_authorization_code(issuer, device_auth_id=device['device_auth_id'],
                                         user_code=device['user_code'], poll_interval=device['interval'])
    tokens = _codex_exchange_authorization_code(issuer, CODEX_OAUTH_CLIENT_ID, code)
    _save_codex_tokens({key: tokens.get(key, '') for key in ('access_token', 'refresh_token')}, set_active=False)


def copilot():
    import httpx
    from litellm.llms.github_copilot.authenticator import (Authenticator, DEFAULT_GITHUB_CLIENT_ID,
        DEFAULT_GITHUB_DEVICE_CODE_URL, DEFAULT_GITHUB_ACCESS_TOKEN_URL)
    target = Path(Authenticator().access_token_file)
    client_id = os.environ.get('GITHUB_COPILOT_CLIENT_ID', DEFAULT_GITHUB_CLIENT_ID)
    with httpx.Client(timeout=20, headers={'Accept': 'application/json'}) as client:
        response = client.post(DEFAULT_GITHUB_DEVICE_CODE_URL, json={'client_id': client_id, 'scope': 'read:user'})
        response.raise_for_status()
        device = response.json()
        expires = time.time() + min(int(device.get('expires_in', 900)), 900)
        interval = max(int(device.get('interval', 5)), 5)
        emit({'status': 'waiting', 'verification_uri': device['verification_uri'], 'user_code': device['user_code'], 'expires_at': expires})
        while time.time() < expires:
            time.sleep(interval)
            response = client.post(DEFAULT_GITHUB_ACCESS_TOKEN_URL, json={'client_id': client_id,
                'device_code': device['device_code'], 'grant_type': 'urn:ietf:params:oauth:grant-type:device_code'})
            response.raise_for_status()
            result = response.json()
            if result.get('access_token'):
                from piratemap.config_store import atomic_text
                atomic_text(target, result['access_token'], private=True)
                return
            if result.get('error') == 'slow_down':
                interval += 5
            elif result.get('error') not in ('authorization_pending', None):
                raise RuntimeError('Device flow ended')
    raise TimeoutError()


def claude(request):
    sys.path.insert(0, os.environ['ROUTER_HERMES_SOURCE'])
    from providers import get_provider_profile
    profile = get_provider_profile('claude-subscription-directsdk-experimental')
    if profile is None or not profile.auth_handler:
        raise RuntimeError('Claude plugin unavailable')
    if not profile.auth_handler('add', SimpleNamespace(api_key=request['setup_token'], label='PirateMap dashboard', priority=None)):
        raise RuntimeError('Setup token was not accepted')


if __name__ == '__main__':
    request = json.loads(sys.stdin.readline())
    try:
        with open(os.devnull, 'w') as sink, redirect_stdout(sink), redirect_stderr(sink):
            if request['adapter'] == 'codex':
                codex()
            elif request['adapter'] == 'litellm':
                copilot()
            elif request['adapter'] == 'claude_code':
                claude(request)
            else:
                raise ValueError()
        emit({'status': 'completed'})
    except TimeoutError:
        emit({'status': 'expired'})
    except (Exception, SystemExit):
        emit({'status': 'failed', 'error': 'Provider login failed. Check that the installed provider supports this login method.'})

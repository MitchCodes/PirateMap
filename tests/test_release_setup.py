from pathlib import Path
import json
import os
import subprocess
import sys
import pytest
import httpx
import yaml
from piratemap.cli import initialize
from piratemap.config import load_config
from piratemap.app import create_app
from piratemap import __version__


def test_config_preserves_virtualenv_python_symlink(tmp_path):
    initialize(tmp_path)
    executable = tmp_path / 'venv' / 'bin' / 'python'
    executable.parent.mkdir(parents=True)
    try:
        executable.symlink_to(sys.executable)
    except OSError:
        pytest.skip('Symlink creation unavailable')
    path = tmp_path / 'config.yaml'
    data = yaml.safe_load(path.read_text())
    data['hermes_python'] = 'venv/bin/python'
    path.write_text(yaml.safe_dump(data))
    cfg = load_config(str(path))
    assert cfg.hermes_python == str(executable)
    assert Path(cfg.hermes_python).is_symlink()


def test_init_is_portable_private_and_non_destructive(tmp_path):
    initialize(tmp_path)
    env = (tmp_path / '.env').read_text()
    assert 'GENERATE_A_RANDOM_KEY' not in env
    key = next(line.split('=', 1)[1] for line in env.splitlines() if line.startswith('PIRATEMAP_API_KEY='))
    assert len(key) >= 24
    config = load_config(str(tmp_path / 'config.yaml'))
    assert Path(config.database).is_absolute()
    assert Path(config.database).parent == tmp_path / 'state'
    assert not config.backends['chatgpt'].enabled
    assert config.hermes_home == str(Path.home() / '.hermes')
    if os.name != 'nt':
        assert (tmp_path / '.env').stat().st_mode & 0o777 == 0o600
    with pytest.raises(SystemExit):
        initialize(tmp_path)
    assert (tmp_path / '.env').read_text() == env


def test_templates_match_source_examples():
    root = Path(__file__).parents[1]
    for name in ['config.example.yaml', '.env.example']:
        assert (root/name).read_bytes() == (root/'piratemap/templates'/name).read_bytes()


def test_cli_version_and_fresh_config(tmp_path):
    initialize(tmp_path)
    version = subprocess.run([sys.executable, '-m', 'piratemap.cli', '--version'], capture_output=True, text=True, check=True)
    assert f'PirateMap {__version__}' in version.stdout
    check = subprocess.run([sys.executable, '-m', 'piratemap.cli', '--config', str(tmp_path/'config.yaml'), 'check'], capture_output=True, text=True, check=True)
    assert 'Valid:' in check.stdout


@pytest.mark.asyncio
async def test_public_brand_aliases_and_compatibility(tmp_path):
    initialize(tmp_path)
    config = load_config(str(tmp_path/'config.yaml'))
    app = create_app(config=config, api_key='test-piratemap-api-key-long-enough')
    headers={'Authorization':'Bearer test-piratemap-api-key-long-enough'}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test', headers=headers) as client:
        assert (await client.get('/health')).json()['name'] == 'PirateMap'
        names = [m['id'] for m in (await client.get('/v1/models')).json()['data']]
        assert 'piratemap-auto' in names and 'piratemap/script' in names
        for alias in ['piratemap/script','hermes/script']:
            response = await client.post('/v1/router/preview', json={'model':alias,'messages':[{'role':'user','content':'Test'}]})
            assert response.json()['category']=='script'
        response = await client.post('/v1/router/preview', json={'model':'piratemap-auto','messages':[{'role':'user','content':'Test'}]})
        assert response.status_code == 200
    await app.state.engine.providers.close()

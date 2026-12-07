"""Isolated browser-test server; never loads host credentials or production state."""
import os
from pathlib import Path
import tempfile

from piratemap.config import load_config
from piratemap.dashboard import create_dashboard, Updates
from piratemap.runtime import Runtime
from piratemap.state import State

root = Path(tempfile.mkdtemp(prefix='piratemap-portal-test-'))
source = Path(__file__).parents[1] / 'config.example.yaml'
path = root / 'config.yaml'
path.write_text(source.read_text())
config = load_config(str(path))
config.dashboard.editor_enabled = True
config.dashboard.enabled = True
state = State(config.database)
runtime = Runtime(config, state)
app = create_dashboard(config, 'piratemap-browser-test-key-12345', Updates(), runtime)
# Serve deterministic public research data without network reads or account auth.
service = app.state.model_info
service.cache.closed = True

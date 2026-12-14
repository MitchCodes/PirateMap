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

# The isolated preview shares production components, but supplies only this
# fixture's key. Neither these routes nor the preview bundle ship in the wheel.
from fastapi.responses import FileResponse, HTMLResponse
preview = Path(__file__).parents[1] / 'test-results' / 'preview'

@app.get('/preview')
def preview_page():
    html = (Path(__file__).parents[1] / 'piratemap/web/index.html').read_text()
    return HTMLResponse(html.replace('/assets/portal.', '/preview/portal.'))

@app.get('/preview/portal.js')
def preview_script():
    return FileResponse(preview / 'portal.js')

@app.get('/preview/portal.css')
def preview_styles():
    return FileResponse(preview / 'portal.css')

if os.environ.get('PORTAL_SEED_TRAFFIC'):
    import time
    for index in range(58):
        ident = state.begin_request('completion', alias='piratemap/auto')
        state.update_request(ident, category='coding' if index % 3 else 'simple', route='luna-paid')
        state.event(ident, 'decision', detail='tool_sequence_affinity' if index % 4 == 0 else 'classifier')
        if index % 4 == 0:
            state.event(ident, 'skipped', 'luna-sub', 'conservative_context_bound_exceeded')
        call = state.reserve('openrouter', 'luna-paid', 'simple', '', 0, 200, config.limits)
        state.link_call(call, ident, 'openai/gpt-6-luna', 'low', 180)
        state.finish(call, 'ok', .00042, 200)
        state.record_usage(call, 20, 180, 20, 200, 'provider_reported')
        if index < 56:
            state.end_request(ident, 'failed' if index % 7 == 0 else 'completed', 'RoutingError' if index % 7 == 0 else None)
        state.db.execute('UPDATE requests SET ts=? WHERE id=?', (time.time() - (57-index)*40, ident))
    state.db.commit()

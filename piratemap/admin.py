"""Authenticated configuration operations for the optional dashboard editor."""
import json
import asyncio
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .config import Config
from .config_store import ConfigStore, EditError
from .credential_store import SecretStore
from .auth_jobs import AuthJobs


def install_admin(app, runtime):
    store = ConfigStore(runtime, runtime.current.config._source_path,
                        SecretStore(runtime.current.config._source_path))
    app.state.config_store = store
    def login_complete(connection):
        if hasattr(app.state, 'model_info'):
            app.state.model_info.invalidate_connection(connection)
    app.state.auth_jobs = AuthJobs(runtime, login_complete)
    model_test_times = {}
    router = APIRouter(prefix='/api/admin')

    @app.exception_handler(EditError)
    async def edit_error(request, exc):
        return JSONResponse({'error': str(exc), 'fields': exc.fields}, status_code=exc.status)

    async def payload(request):
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 2_100_000:
                raise EditError('Editor request is too large', 413)
        try:
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except ValueError:
            raise EditError('Expected a JSON object', 422) from None

    @router.get('/config')
    async def configuration():
        return store.read()

    @router.get('/schema')
    async def schema():
        return Config.model_json_schema()

    @router.post('/validate')
    async def validate(request: Request):
        return store.validate(await payload(request))

    @router.post('/apply')
    async def apply(request: Request):
        return await store.apply(await payload(request))

    @router.get('/history')
    async def history():
        return {'revisions': store.revisions()}

    @router.get('/history/{ident}')
    async def revision(ident: str):
        return {'yaml': store.revision_document(ident)}

    @router.post('/history/{ident}/restore')
    async def restore(ident: str, request: Request):
        data = await payload(request)
        return await store.restore(ident, data.get('expected_revision'))

    @router.get('/credentials')
    async def credentials():
        return {'credentials': store.secrets.list()}

    @router.post('/credentials')
    async def credential(request: Request):
        data = await payload(request)
        return store.secrets.put(data.get('label'), data.get('value'))

    @router.delete('/credentials/{ident}')
    async def delete_credential(ident: str):
        saved = Config.model_validate(store.read()['config'])
        store.secrets.remove(ident, [saved, runtime.current.config,
                                    *(g.config for g in runtime.generations)])
        return {'deleted': True}

    @router.post('/connections/{connection}/login')
    async def start_login(connection: str, request: Request):
        return app.state.auth_jobs.start(connection, await payload(request))

    @router.get('/auth-jobs/{ident}')
    async def login_status(ident: str):
        return app.state.auth_jobs.public(ident)

    @router.delete('/auth-jobs/{ident}')
    async def cancel_login(ident: str):
        return await app.state.auth_jobs.cancel(ident)

    @router.post('/test-model')
    async def test_model(request: Request):
        from .config import Route
        from .engine import Engine
        from .providers import Providers
        data = await payload(request)
        connection, model = data.get('connection'), data.get('model')
        if not isinstance(connection, str) or not isinstance(model, str) or not model or len(model) > 300:
            raise EditError('Select a connection and model', 422)
        current = runtime.current
        if connection not in current.config.backends:
            raise EditError('Connection not found', 404)
        marker = (connection, model)
        if time.time() - model_test_times.get(marker, 0) < 60:
            raise EditError('Wait one minute between tests of this model', 429)
        info = app.state.model_info
        found = next((m for m in info.catalog(connection)['models'] if m['id'] == model), None)
        config = current.config.model_copy(deep=True)
        rates = found['pricing'] if found else {}
        rows = [rates, *rates.get('tiers', [])]
        inp = max((r.get('input_per_million') or 0 for r in rows), default=0)
        out = max((r.get('output_per_million') or 0 for r in rows), default=0)
        if not config.backends[connection].subscription and (inp <= 0 or (4096*inp+128*out)/1e6*1.1 > .01):
            raise EditError('This test requires known pricing and a conservative estimated cost below $0.01', 422)
        route_name = '__dashboard_model_test__'
        config.routes[route_name] = Route(backend=connection, model=model, protocol=found['protocol'] if found else 'chat',
                                        input_per_million=inp, output_per_million=out, max_output_tokens=128)
        config.classifier.max_output_tokens = 128
        config.classifier.confidence_threshold = config.classifier.probability_threshold = 0
        config.classifier.timeout_seconds = 30
        model_test_times[marker] = time.time()
        providers = Providers(config, current.providers.credentials)
        engine = Engine(config, runtime.state, providers)
        ident = runtime.state.begin_request('model_test', alias=model)
        runtime.state.event(ident, 'configuration', detail=current.revision)
        try:
            async with runtime.inflight:
                result = await engine.classify_route(route_name, 'Hello, how are you?',
                    'Classify this short message into one of the supplied categories.',
                    {'greeting': 'A greeting or hello', 'code': 'A request to write software'}, ident)
            success = result == 'greeting'
            runtime.state.end_request(ident, 'completed' if success else 'failed')
            if success:
                info.record_test(connection, model)
            return {'verified': success, 'request_id': ident,
                    'message': 'Small synthetic classification test passed' if success else 'Test failed or returned an unexpected answer; inspect request activity'}
        except BaseException:
            runtime.state.end_request(ident, 'interrupted')
            raise
        finally:
            await providers.close()

    app.include_router(router)

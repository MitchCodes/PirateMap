"""Model Explorer: exact identities, attributed evidence and advisory prices."""
import hashlib
from decimal import Decimal
import json
import math
import os
import time
from pathlib import Path

from fastapi import HTTPException, Query

from .model_cache import ModelCache, DAY
from .providers import Providers

OPENROUTER = 'https://openrouter.ai/api/v1'
SOURCES = {'artificial-analysis': 'https://artificialanalysis.ai/',
           'design-arena': 'https://www.designarena.ai/', 'openrouter': 'https://openrouter.ai/rankings'}
GROUPS = ['coding', 'reasoning', 'research', 'agentic', 'vision', 'long_context', 'classification', 'writing_multilingual']


def number(value):
    try:
        value = float(value)
        return value if math.isfinite(value) and value >= 0 else None
    except (TypeError, ValueError):
        return None


def pricing(row, subscription=False):
    if subscription:
        return {'billing': 'subscription', 'input_per_million': None, 'output_per_million': None,
                'note': 'Included subject to plan quota; plan fees and premium-request charges are not known.'}
    raw = row.get('pricing') or {}
    rates = {}
    for source, target in [('prompt', 'input_per_million'), ('completion', 'output_per_million'),
                           ('input_cache_read', 'cache_read_per_million'), ('input_cache_write', 'cache_write_per_million')]:
        n = number(raw.get(source))
        rates[target] = float(Decimal(str(raw[source])) * 1_000_000) if n is not None else None
    tiers = []
    for tier in raw.get('overrides', []):
        if isinstance(tier, dict):
            tiers.append({'min_prompt_tokens': tier.get('min_prompt_tokens'),
                          **pricing({'pricing': {k: v for k, v in tier.items() if k != 'overrides'}})})
    return {'billing': 'metered', 'currency': 'USD', **rates, 'tiers': tiers,
            'other_units': {k: v for k, v in raw.items() if k not in {'prompt', 'completion', 'input_cache_read', 'input_cache_write', 'overrides'}},
            'note': 'Published provider rates; actual endpoint, cache, tools, taxes and other billing units may change the invoice.'}


def estimate_cost(prices, inputs, outputs, cached=0):
    if not all(type(x) is int and x >= 0 for x in (inputs, outputs, cached)) or cached > inputs:
        raise ValueError('Token counts must be nonnegative integers; cached tokens cannot exceed input tokens')
    rates = dict(prices)
    for tier in sorted(prices.get('tiers', []), key=lambda t: t.get('min_prompt_tokens') or 0):
        if tier.get('min_prompt_tokens') is not None and inputs >= tier['min_prompt_tokens']:
            rates.update({k: v for k, v in tier.items() if v is not None})
    i, o, c = (rates.get(k) for k in ('input_per_million', 'output_per_million', 'cache_read_per_million'))
    if i is None or o is None or (cached and c is None):
        return {'usd': None, 'note': 'Insufficient pricing data for this estimate'}
    return {'usd': float(((inputs-cached)*Decimal(str(i)) + outputs*Decimal(str(o)) + cached*Decimal(str(c or 0)))/1_000_000),
            'note': prices.get('note'), 'applied_input_per_million': i, 'applied_output_per_million': o}


def benchmarks(dataset, canonical, provenance):
    results = []
    meta = dataset.get('meta') or {}
    for row in dataset.get('data', []):
        if row.get('model_permaslug') != canonical:
            continue
        source = row.get('source', 'unknown')
        common = {'model_version': canonical, 'source': source, 'source_url': SOURCES.get(source),
                  'attribution': source + ' via OpenRouter', 'evidence_type': 'independent' if source != 'openrouter' else 'provider_evaluation',
                  'evaluation_date': row.get('last_run_timestamp'), 'publication_date': meta.get('as_of'),
                  'version': meta.get('version'), 'configuration': row.get('run_config'),
                  'evaluated_name': row.get('display_name'), **provenance}
        if source == 'artificial-analysis':
            for field, group in [('intelligence_index', 'reasoning'), ('coding_index', 'coding'), ('agentic_index', 'agentic'),
                                 ('multilingual_index', 'writing_multilingual'), ('decision_index', 'classification')]:
                if number(row.get(field)) is not None:
                    results.append({**common, 'name': field, 'use_case': group, 'score': row[field], 'unit': 'publisher index',
                                    'higher_is_better': True, 'proxy': group == 'classification',
                                    'conditions': 'Best evaluated configuration per index; configurations can differ. Decision Index is a proxy for routing classification, not a direct test.'})
        elif row.get('benchmark_type') and number(row.get('accuracy')) is not None:
            name = row['benchmark_type']
            group = 'research' if name.startswith('search_') else 'agentic' if 'tau_' in name else 'reasoning'
            results.append({**common, 'name': name, 'use_case': group, 'score': row['accuracy'], 'unit': 'fraction correct',
                            'higher_is_better': True, 'sample_size': row.get('total_tasks'), 'stddev': row.get('accuracy_stddev'),
                            'conditions': 'Publisher harness; search results may use the best eligible configuration.'})
        elif source == 'design-arena':
            # Keep source records intact when no stable score schema is supplied.
            results.append({**common, 'name': row.get('category', 'Design Arena'), 'use_case': 'coding',
                            'score': row.get('elo'), 'unit': 'publisher rating', 'higher_is_better': True,
                            'conditions': 'Design Arena task preferences are a proxy for software engineering.', 'proxy': True,
                            'published_record': row})
    return results


class ModelInfo:
    def __init__(self, runtime, notify=None):
        self.runtime = runtime
        config = runtime.current.config
        root = Path(config._source_path).parent if config._source_path else Path(config.database).parent
        self.cache = ModelCache(root / '.piratemap' / 'model-info.sqlite3', notify=notify)
        data = Path(__file__).with_name('data')
        self.fallback = json.loads((data / 'researched-models.json').read_text())
        self.local = json.loads((data / 'local-classification.json').read_text())
        self.auth_epochs = {}
        self.verified = {}

    def record_test(self, connection, model):
        self.verified[(connection, model)] = (self.runtime.current.revision, time.time())

    def invalidate_connection(self, connection):
        self.auth_epochs[connection] = time.time()
        self.cache.db.execute('DELETE FROM datasets WHERE source LIKE ?', ('connection:' + connection + ':%',))
        self.cache.db.commit()

    def public_sources(self, force=False):
        sources = {}
        provider = self.runtime.current.providers
        if getattr(provider, 'catalog', None):
            self.cache.seed('openrouter:models', {'data': list(provider.catalog.values())}, provider.catalog_time)
        for kind, suffix in [('models', '/models'), ('decisions', '/models?output_modalities=decisions')]:
            sources[kind] = self.cache.get('openrouter:' + kind, self.cache.http_loader(OPENROUTER + suffix), force=force)
        generation = self.runtime.current
        key = next((generation.providers.credentials.get(name) for name, b in generation.config.backends.items()
                    if b.enabled and b.base_url.rstrip('/') == OPENROUTER and generation.providers.credentials.get(name)), None)
        if key:
            sources['benchmarks'] = self.cache.get('openrouter:benchmarks', self.cache.http_loader(
                OPENROUTER + '/benchmarks?include_run_config=true', {'Authorization': 'Bearer ' + key}), ttl=30*DAY, force=force)
        else:
            sources['benchmarks'] = self.cache.status('openrouter:benchmarks')
        sources['models.dev'] = self.cache.get('models.dev', self.cache.http_loader('https://models.dev/api.json'), force=force)
        aa_key = os.environ.get('ARTIFICIAL_ANALYSIS_API_KEY')
        if aa_key:
            async def aa_load(conditional):
                rows, version = [], None
                for page in range(1, 21):
                    response = await self.cache.client.get('https://artificialanalysis.ai/api/v2/language/models/free',
                        params={'page': page}, headers={'x-api-key': aa_key})
                    response.raise_for_status()
                    data = response.json()
                    rows.extend(data.get('data', []))
                    version = data.get('intelligence_index_version')
                    if not (data.get('pagination') or {}).get('has_more'):
                        return {'data': rows, 'version': version}, {}, False
                raise ValueError('Unexpected benchmark pagination')
            sources['artificial-analysis'] = self.cache.get('artificial-analysis:free', aa_load, ttl=30*DAY, force=force)
        return sources

    def discovery(self, name, force=False):
        generation = self.runtime.current
        backend = generation.config.backends.get(name)
        if backend is None:
            raise HTTPException(404, 'Connection not found')
        if not backend.enabled:
            return {'data': None, 'error': 'connection_disabled', 'source': name}
        # Credential changes invalidate account discovery without exposing keys.
        identity = json.dumps(backend.model_dump(), sort_keys=True) + generation.providers.credentials.get(name, '') + str(self.auth_epochs.get(name, ''))
        scope = 'connection:' + name + ':' + hashlib.sha256(identity.encode()).hexdigest()[:24]
        async def load(conditional):
            provider = Providers(generation.config, generation.providers.credentials)
            try:
                rows = await provider.discover_capabilities(name, full=True)
                return rows, {}, False
            finally:
                await provider.close()
        return self.cache.get(scope, load, force=force)

    def catalog(self, connection, force=False):
        sources = self.public_sources(force)
        generation = self.runtime.current
        backend = generation.config.backends.get(connection)
        if backend is None:
            raise HTTPException(404, 'Connection not found')
        is_openrouter = backend.base_url.rstrip('/') == OPENROUTER
        public, provenance = {}, {}
        for kind in ('models', 'decisions'):
            data = sources[kind]
            for row in (data.get('data') or {}).get('data', []):
                public[row['id']] = row
                provenance[row['id']] = {'status': 'cached', 'fetched_at': data.get('fetched_at'), 'stale': data.get('stale'), 'source_url': OPENROUTER+'/models'}
        for ident, row in self.fallback['models'].items():
            if ident not in public:
                public[ident] = row
                provenance[ident] = {'status': 'researched_fallback', 'research_date': self.fallback['researched_at'], 'source_url': self.fallback['source_url']}
        discovery = {'data': public, 'fetched_at': sources['models'].get('fetched_at')} if is_openrouter else self.discovery(connection, force)
        discovered = discovery.get('data') or {}
        configured = {r.model for r in generation.config.routes.values() if r.backend == connection}
        models = []
        for ident in sorted(set(discovered) | configured):
            row = discovered.get(ident, {})
            # No fuzzy aliasing between account catalogs and public models.
            details = row if is_openrouter else {}
            # Secondary catalog facts must match both provider and model IDs.
            secondary = (sources['models.dev'].get('data') or {}).get('openrouter' if is_openrouter else '', {}).get('models', {}).get(ident, {})
            if secondary and not details:
                details = {'context_length': (secondary.get('limit') or {}).get('context'),
                           'created': None, 'name': secondary.get('name')}
            prov = provenance.get(ident, {'status': 'cached' if row else 'unknown', 'fetched_at': discovery.get('fetched_at'), 'source_url': backend.base_url or None})
            canonical = details.get('canonical_slug') or ident
            related = (self.fallback.get('benchmark_aliases', {}).get(backend.adapter) or {}).get(ident)
            benchmark_identity = public.get(related, {}).get('canonical_slug') if related else canonical
            bench_source = sources['benchmarks']
            bench_data = bench_source.get('data') or self.fallback['benchmarks']
            evidence = benchmarks(bench_data, benchmark_identity, {'status': 'cached' if bench_source.get('data') else 'researched_fallback',
                                  'fetched_at': bench_source.get('fetched_at'), 'research_date': None if bench_source.get('data') else self.fallback['researched_at']})
            if related:
                for item in evidence:
                    item['proxy'] = True
                    item['identity_basis'] = 'researched_related_alias'
                    item['conditions'] += ' ' + self.fallback['alias_policy']
            if ident in self.local['results']:
                result = self.local['results'][ident]
                evidence.append({'name': 'PirateMap task routing v1', 'use_case': 'classification', 'score': result['accuracy'],
                                 'unit': 'fraction correct', 'higher_is_better': True, 'sample_size': result['n'], 'wilson95': result['wilson95'],
                                 'source': self.local['source'], 'source_url': '/api/models/local-evaluation', 'evidence_type': 'local_synthetic',
                                 'model_version': ident, 'conditions': self.local['limitations'], 'dataset_sha256': self.local['dataset_sha256'],
                                 'status': 'researched_fallback', 'research_date': self.local['researched_at']})
            routes = [{'name': name, **r.model_dump()} for name, r in generation.config.routes.items() if r.backend == connection and r.model == ident]
            top = details.get('top_provider') or {}
            provider_window = row.get('context_window_tokens') or top.get('context_length')
            for route in routes:
                route['effective_context_window'] = min((x for x in [provider_window, route.get('context_window_tokens')] if type(x) is int and x > 0), default=None)
                route['effective_input_limit'] = min((x for x in [row.get('max_input_tokens'), route.get('max_input_tokens')] if type(x) is int and x > 0), default=None)
            field_provenance = {field: prov for field in ('pricing', 'advertised_context', 'provider_context', 'max_output_tokens', 'architecture', 'reasoning')}
            models.append({'id': ident, 'connection': connection, 'canonical_id': canonical, 'name': row.get('name') or row.get('label') or row.get('display_name') or ident,
                'access': 'verified' if self.verified.get((connection, ident), (None,))[0] == generation.revision else ('listed' if is_openrouter else 'account_listed') if row and prov.get('status') != 'researched_fallback' else 'no_longer_listed' if discovery.get('fetched_at') and not row else 'unknown',
                'enabled': backend.enabled, 'provenance': prov, 'field_provenance': field_provenance, 'pricing': pricing(details, backend.subscription),
                'advertised_context': details.get('context_length'), 'provider_context': row.get('context_window_tokens') or top.get('context_length'),
                'max_output_tokens': row.get('max_output_tokens') or top.get('max_completion_tokens'),
                'architecture': details.get('architecture'), 'supported_parameters': details.get('supported_parameters'),
                'reasoning': details.get('reasoning') or row.get('supported_reasoning_levels'), 'release_timestamp': details.get('created'),
                'protocol': 'decisions' if 'decisions' in (details.get('architecture') or {}).get('output_modalities', []) or any(r['protocol'] == 'decisions' for r in routes) else 'chat',
                'routes': routes, 'benchmarks': evidence, 'unknown_benchmark_groups': [g for g in GROUPS if not any(e['use_case'] == g for e in evidence)]})
            for field in field_provenance:
                if models[-1].get(field) is None:
                    field_provenance[field] = {'status': 'unknown'}
        return {'models': models, 'connection': connection, 'discovery': {k: v for k, v in discovery.items() if k != 'data'},
                'sources': [{k: v for k, v in s.items() if k != 'data'} for s in sources.values()]}

    async def close(self):
        await self.cache.close()


def install_model_info(app, runtime, notify=None):
    service = ModelInfo(runtime, notify)
    app.state.model_info = service

    @app.get('/api/models')
    async def catalog(connection: str):
        return service.catalog(connection)

    @app.get('/api/models/connections')
    async def connections():
        return {'connections': [{'id': name, 'adapter': b.adapter, 'enabled': b.enabled, 'subscription': b.subscription}
                                for name, b in runtime.current.config.backends.items()]}

    @app.get('/api/models/local-evaluation')
    async def local_evaluation():
        return service.local

    @app.get('/api/models/source-evidence')
    async def source_evidence():
        # Optional AA records retain publisher IDs; never fuzzy-match slugs to
        # subscription aliases or substitute API costs for subscription charges.
        sources = service.public_sources()
        return {'artificial_analysis': sources.get('artificial-analysis'),
                'attribution': 'Artificial Analysis — https://artificialanalysis.ai/',
                'identity_policy': 'Publisher IDs are retained. Unmapped records are source evidence, not verified matches to a connection model.'}

    @app.get('/api/models/compare')
    async def compare(selection: list[str] = Query(min_length=1, max_length=4)):
        result = []
        for item in selection:
            connection, separator, ident = item.partition(':')
            if not separator:
                raise HTTPException(422, 'Use connection:model identifiers')
            model = next((m for m in service.catalog(connection)['models'] if m['id'] == ident), None)
            if model is None:
                raise HTTPException(404, 'Model not found')
            result.append(model)
        return {'models': result, 'comparison_policy': 'Only compare scores with the same benchmark, version, units and known evaluation conditions. Missing evidence is unknown.'}

    @app.get('/api/models/estimate')
    async def estimate(connection: str, model: str, input_tokens: int = Query(ge=0), output_tokens: int = Query(ge=0), cached_tokens: int = Query(default=0, ge=0)):
        found = next((m for m in service.catalog(connection)['models'] if m['id'] == model), None)
        if found is None:
            raise HTTPException(404, 'Model not found')
        try:
            return estimate_cost(found['pricing'], input_tokens, output_tokens, cached_tokens)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    if runtime.current.config.dashboard.editor_enabled:
        @app.post('/api/admin/discovery/{connection}')
        async def refresh(connection: str):
            return service.catalog(connection, force=True)
    return service

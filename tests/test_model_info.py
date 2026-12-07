from piratemap.model_info import pricing, estimate_cost, benchmarks
from test_editor import editor


def test_prices_tiers_cache_unknown_and_subscription():
    prices = pricing({'pricing': {'prompt': '0.0000001', 'completion': '0.0000005', 'input_cache_read': '0.00000001',
                                 'web_search': '0.01', 'overrides': [{'min_prompt_tokens': 272000, 'prompt': '0.0000002', 'completion': '0.00000075'}]}})
    assert prices['input_per_million'] == .1
    assert estimate_cost(prices, 1000, 1000)['usd'] == .0006
    assert estimate_cost(prices, 300000, 1000)['applied_input_per_million'] == .2
    assert estimate_cost(prices, 1000, 0, 1000)['usd'] == .00001
    assert prices['other_units']['web_search'] == '0.01'
    assert estimate_cost(pricing({}), 1000, 1000)['usd'] is None
    assert estimate_cost(pricing({'pricing': {'prompt': '0', 'completion': '0'}}, True), 1000, 1000)['usd'] is None
    assert estimate_cost(pricing({'pricing': {'prompt': '0', 'completion': '0'}}), 1000, 1000)['usd'] == 0


def test_exact_benchmarks_no_null_zero_or_family_transfer():
    data = {'meta': {'version': 'v1'}, 'data': [
        {'model_permaslug': 'vendor/model-version', 'source': 'artificial-analysis', 'coding_index': None, 'decision_index': 0},
        {'model_permaslug': 'vendor/model-other', 'source': 'openrouter', 'benchmark_type': 'gpqa_diamond', 'accuracy': .99}]}
    assert benchmarks(data, 'vendor/model', {}) == []
    rows = benchmarks(data, 'vendor/model-version', {})
    assert len(rows) == 1
    assert rows[0]['score'] == 0
    assert rows[0]['proxy'] and rows[0]['use_case'] == 'classification'
    assert rows[0]['source_url'] == 'https://artificialanalysis.ai/'


async def test_offline_fallback_does_not_transfer_api_prices_to_subscription(editor):
    from piratemap.model_info import ModelInfo
    from piratemap.providers import Providers
    runtime, _ = editor
    runtime.current.providers = Providers(runtime.current.config)
    info = ModelInfo(runtime)
    info.cache.closed = True
    api = info.catalog('openrouter')
    luna = next(m for m in api['models'] if m['id'] == 'openai/gpt-6-luna')
    assert luna['provenance']['status'] == 'researched_fallback'
    assert luna['access'] == 'unknown'
    assert luna['pricing']['input_per_million'] == .1
    subscription = info.catalog('chatgpt')
    luna = next(m for m in subscription['models'] if m['id'] == 'gpt-6-luna')
    assert luna['pricing']['input_per_million'] is None
    assert luna['provider_context'] is None
    assert all(b.get('proxy') for b in luna['benchmarks'])
    assert not info.cache.tasks
    await info.close()
    await runtime.close()

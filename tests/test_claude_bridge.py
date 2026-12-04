import io
import sys
from types import SimpleNamespace
import pytest
from piratemap.claude_bridge import subscription_windows, SubscriptionUnavailable, prepare_payload, main
from piratemap.engine import aggregate
from piratemap.usage import output_characters


def limits(percent=8, enabled=False):
    return {'extra_usage': {'is_enabled': enabled}, 'limits': [{'kind': 'session', 'percent': 1}, {'kind': 'weekly_all', 'percent': percent}]}


@pytest.mark.parametrize('value', [None, {}, {'extra_usage': []}, limits(enabled=True), limits(enabled=None), {'extra_usage': {'is_enabled': False}}])
def test_unknown_or_paid_usage_refuses(value):
    with pytest.raises(SubscriptionUnavailable):
        subscription_windows(value)


def test_measured_windows_and_legacy_percent_units():
    assert max(w['used_percent'] for w in subscription_windows(limits())) == 8
    legacy = {'extra_usage': {'is_enabled': False}, 'five_hour': {'utilization': 1}, 'seven_day': {'utilization': 8}}
    assert subscription_windows(legacy) == [{'used_percent': 1}, {'used_percent': 8}]


def test_reasoning_mapping_preserves_tool_contract():
    request = {'model': 'haiku', 'messages': [], 'tools': [{'type': 'function'}], 'reasoning_effort': 'high', 'tool_choice': 'auto'}
    p = prepare_payload(request)
    assert p['extra_body'] == {'reasoning': {'effort': 'high'}}
    assert p['tools'] == request['tools'] and p['tool_choice'] == 'auto'
    assert 'reasoning_effort' not in p and request['reasoning_effort'] == 'high'


@pytest.mark.parametrize('percent,enabled,allowed', [(8,False,True), (80,False,False), (8,True,False)])
def test_bridge_checks_billing_and_reserve_before_inference(monkeypatch, percent, enabled, allowed):
    calls, closed, emitted = [], [], []
    class Stream:
        def __iter__(self):
            yield SimpleNamespace(model_dump=lambda **kw: {'choices': [], 'usage': {'total_tokens': 7}})
        def close(self): closed.append(True)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: (calls.append(kw), Stream())[1])), close=lambda: None, cancel=lambda: None)
    profile_type = type('Profile', (), {'__module__': 'fake_claude_plugin', 'create_client': lambda self, **kw: client})
    plugin = SimpleNamespace(_directsdk_setup=SimpleNamespace(fetch_usage=lambda **kw: (limits(percent, enabled),None)))
    monkeypatch.setitem(sys.modules, 'fake_claude_plugin', plugin)
    monkeypatch.setitem(sys.modules, 'providers', SimpleNamespace(get_provider_profile=lambda name: profile_type()))
    monkeypatch.setenv('ROUTER_HERMES_SOURCE', '/fake/hermes')
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setattr(sys, 'argv', ['bridge','complete'])
    monkeypatch.setattr(sys, 'stdin', io.StringIO('{"model":"haiku","messages":[],"_piratemap_quota_threshold":80}'))
    monkeypatch.setattr('piratemap.claude_bridge.signal.signal', lambda *args: None)
    if allowed:
        main(emitted.append)
        assert len(calls) == 1 and closed and emitted[0]['chunk']['usage']['total_tokens'] == 7
        assert '_piratemap_quota_threshold' not in calls[0]
    else:
        with pytest.raises(SubscriptionUnavailable): main(emitted.append)
        assert not calls and not emitted


def test_native_null_deltas_and_replay_carrier_survive_aggregation():
    carrier={'type':'claude-subscription-directsdk-experimental.native_assistant', 'data': {'content': [{'type':'text','text':'OK'}]}}
    chunks=[{'choices':[{'delta':{'content':'OK','tool_calls':None,'reasoning_details':None}}]},
            {'choices':[{'delta':{'content':None,'tool_calls':None,'reasoning_details':[carrier]},'finish_reason':'stop'}], 'usage':{'total_tokens':7}}]
    assert sum(output_characters(c) for c in chunks) == 2
    result=aggregate(chunks)
    assert result['choices'][0]['message']['reasoning_details'] == [carrier]
    assert result['usage']['total_tokens'] == 7

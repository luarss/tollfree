"""
Failover behavior for router.chat().

The router does two-level rotation in providers.json priority order:
  1. rotate a provider's models (default first)
  2. when a provider is exhausted, fall over to the next provider

Status handling:
  401 / 403                -> skip the WHOLE provider (bad/expired key)
  429 / 404 / 5xx / timeout -> retryable: next model, then next provider
"""

import pytest

from fakes import RoutedTransport, completion, scripted_provider

from tollfree import AllProvidersFailed, chat
from tollfree.chain import default_chain

DEFAULT_CHAIN = default_chain(env={})


FIRST, SECOND, THIRD, FOURTH = DEFAULT_CHAIN[:4]
FIRST_DEFAULT, FIRST_SECOND = FIRST.models[:2]


def test_happy_path_uses_first_provider_first_model(router_sim):
    status, provider, model, text = router_sim({})
    assert status == "ok"
    assert (provider, model) == (FIRST.name, FIRST_DEFAULT)
    assert text == f"<reply via {FIRST_DEFAULT}>"


def test_model_rotation_stays_within_provider(router_sim):
    status, provider, model, _ = router_sim({f"{FIRST.name}/{FIRST_DEFAULT}": 429})
    assert status == "ok"
    assert (provider, model) == (FIRST.name, FIRST_SECOND)


def test_provider_exhausted_falls_over_to_next(router_sim):
    status, provider, model, _ = router_sim({FIRST.name: 429})
    assert status == "ok"
    assert (provider, model) == (SECOND.name, SECOND.model)


@pytest.mark.parametrize("bad_key_status", [401, 403])
def test_auth_error_skips_whole_provider(router_sim, bad_key_status):
    status, provider, model, _ = router_sim({FIRST.name: bad_key_status})
    assert status == "ok"
    assert provider == SECOND.name


@pytest.mark.parametrize("retryable", [429, 404, 500, 502, 503, "timeout", "conn"])
def test_retryable_outcomes_advance_one_model(router_sim, retryable):
    status, provider, model, _ = router_sim({f"{FIRST.name}/{FIRST_DEFAULT}": retryable})
    assert status == "ok"
    assert (provider, model) == (FIRST.name, FIRST_SECOND)


def test_cascade_across_multiple_providers(router_sim):
    status, provider, _, _ = router_sim({FIRST.name: 429, SECOND.name: 500, THIRD.name: 404})
    assert status == "ok"
    assert provider == FOURTH.name


def test_missing_key_skips_provider_without_http(router_sim):
    keys = [p.key_env for p in DEFAULT_CHAIN if p.name != FIRST.name]
    status, provider, _, _ = router_sim({}, keys=keys)
    assert status == "ok"
    assert provider == SECOND.name


def test_all_providers_fail_raises_with_diagnostics(router_sim):
    status, detail = router_sim({p.name: 500 for p in DEFAULT_CHAIN})
    assert status == "fail"
    # every model on every provider should appear in the aggregated error
    for p in DEFAULT_CHAIN:
        for m in p.models:
            assert f"{p.name}/{m}" in detail


def test_no_keys_at_all_falls_through_to_keyless_provider(router_sim):
    status, provider, model, _ = router_sim({}, keys=[])
    assert status == "ok"
    assert provider == "kilocode"
    assert model == DEFAULT_CHAIN[-1].models[0]


def test_no_keys_and_keyless_provider_down_raises(router_sim):
    status, detail = router_sim({"kilocode": 500}, keys=[])
    assert status == "fail"
    for p in DEFAULT_CHAIN:
        if p.keyless:
            for m in p.models:
                assert f"{p.name}/{m}" in detail
        else:
            assert p.key_env in detail


def test_priority_order_matches_registry(router_sim):
    # sanity: the first provider tried is the first in providers.json
    status, provider, _, _ = router_sim({})
    assert provider == DEFAULT_CHAIN[0].name


def keyless_chain(outcomes_by_host):
    transport = RoutedTransport(outcomes_by_host)
    specs = [
        {"name": "groq"},
        {"name": "local", "base_url": "https://local.test/v1", "model": "m", "keyless": True},
    ]
    return [scripted_provider(spec, transport, env={}) for spec in specs], transport


def test_keyless_provider_is_attempted_when_no_keys_are_set():
    providers, transport = keyless_chain({"local": [completion("hello")]})
    result = chat("ping", providers=providers, return_result=True)
    assert (result.provider, result.model, result.text) == ("local", "m", "hello")
    assert result.errors == ["groq/*: no key (GROQ_API_KEY) in env"]
    assert transport.hosts == ["local"]


def test_failing_keyless_provider_is_reported_like_any_other():
    providers, transport = keyless_chain({"local": [500]})
    with pytest.raises(AllProvidersFailed) as raised:
        chat("ping", providers=providers)
    assert raised.value.errors[0] == "groq/*: no key (GROQ_API_KEY) in env"
    assert raised.value.errors[1].startswith("local/m: HTTP 500")
    assert transport.hosts == ["local"]

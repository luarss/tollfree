import hashlib

import pytest

from tollfree import PROVIDERS, build_chain, default_chain, resolve_provider


def test_default_chain_excludes_opt_in_catalog_entries():
    names = [provider.name for provider in default_chain(env={})]
    assert names == ["groq", "google", "openrouter", "zai", "requesty", "aihubmix", "vercel", "meganova", "sealion", "kado", "inferbase", "hanzo", "bazaarlink", "clod", "plugsky", "kilocode"]
    assert not {"cloudflare", "cerebras", "mistral", "deepseek", "mimo", "nvidia", "ollama", "ovh", "aihorde", "runcrate", "cohere", "routeway"} & set(names)


def test_build_chain_keeps_caller_order_and_drops_missing_keys():
    env = {"DEEPSEEK_API_KEY": "d", "OPENROUTER_API_KEY": "o"}
    chain = build_chain(["openrouter", "mimo", "deepseek"], env=env)
    assert [provider.name for provider in chain] == ["openrouter", "deepseek"]


def test_build_chain_applies_overrides():
    env = {"OPENROUTER_API_KEY": "o"}
    [provider] = build_chain(
        [
            {
                "name": "openrouter",
                "model": "google/gemma-4-31b-it:free",
                "headers": {"X-Title": "app"},
                "timeout": 120,
                "extra_body": {"reasoning_effort": "low"},
            }
        ],
        env=env,
    )
    assert provider.models == ("google/gemma-4-31b-it:free",)
    assert provider.model == "google/gemma-4-31b-it:free"
    assert provider.headers == {"X-Title": "app"}
    assert provider.timeout == 120
    assert provider.extra_body == {"reasoning_effort": "low"}


def test_mimo_accepts_key_alias_and_base_url_override():
    provider = resolve_provider("mimo", env={"XIAOMI_API_KEY": "x", "MIMO_BASE_URL": "https://mimo.example/v1/"})
    assert provider.api_key == "x"
    assert provider.base_url == "https://mimo.example/v1"


def test_mimo_defaults_to_public_endpoint():
    provider = resolve_provider("mimo", env={"MIMO_API_KEY": "m"})
    assert provider.base_url == "https://api.xiaomimimo.com/v1"
    assert provider.api_key == "m"


def test_custom_provider_needs_base_url():
    with pytest.raises(ValueError):
        resolve_provider({"name": "nowhere", "model": "m", "api_key": "k"})
    provider = resolve_provider({"name": "local", "base_url": "http://localhost:1/v1", "model": "m", "api_key": "k"})
    assert (provider.name, provider.model, provider.api_key) == ("local", "m", "k")


def test_empty_env_value_counts_as_missing():
    assert build_chain(["deepseek"], env={"DEEPSEEK_API_KEY": ""}) == []


def test_registry_entries_name_a_key_or_are_keyless():
    for entry in PROVIDERS:
        assert entry.get("key_env") or entry.get("keyless"), entry["name"]


def test_build_chain_keeps_keyless_providers_without_a_key():
    chain = build_chain(["openrouter", "kilocode", "deepseek", "ovh", "aihorde"], env={})
    assert [provider.name for provider in chain] == ["kilocode", "ovh", "aihorde"]
    for provider in chain:
        assert provider.api_key is None
        assert provider.keyless and provider.usable
        assert provider.client is not None


def test_keyed_provider_without_a_key_is_not_usable():
    provider = resolve_provider("openrouter", env={})
    assert not provider.keyless
    assert not provider.usable
    assert provider.client is None


def test_keyless_provider_uses_a_key_when_one_is_set():
    assert resolve_provider("kilocode", env={"KILOCODE_API_KEY": "primary"}).api_key == "primary"
    assert resolve_provider("kilocode", env={"KILO_API_KEY": "alias"}).api_key == "alias"


def test_keyless_only_provider_has_no_key_env():
    provider = resolve_provider("ovh", env={"OVH_API_KEY": "ignored"})
    assert (provider.key_env, provider.api_key) == ("", None)
    assert resolve_provider({"name": "ovh", "api_key": "explicit"}, env={}).api_key == "explicit"


def test_spec_can_mark_a_self_hosted_endpoint_keyless():
    spec = {"name": "local", "base_url": "http://localhost:1/v1", "model": "m"}
    assert build_chain([spec], env={}) == []
    [provider] = build_chain([{**spec, "keyless": True}], env={})
    assert provider.usable and provider.api_key is None


def test_spec_can_require_a_key_for_a_keyless_registry_entry():
    assert build_chain([{"name": "kilocode", "keyless": False}], env={}) == []


def test_key_fingerprint_field_is_filled_with_the_key_digest():
    provider = resolve_provider("kado", env={"KADO_API_KEY": "sk-one"})
    assert provider.extra_body == {"safety_identifier": hashlib.sha256(b"sk-one").hexdigest()}
    assert resolve_provider("kado", env={"KADO_API_KEY": "sk-one"}).extra_body == provider.extra_body
    assert resolve_provider("kado", env={"KADO_API_KEY": "sk-two"}).extra_body != provider.extra_body


def test_spec_extra_body_overrides_the_key_fingerprint():
    spec = {"name": "kado", "extra_body": {"safety_identifier": "per-user", "other": 1}}
    provider = resolve_provider(spec, env={"KADO_API_KEY": "sk-one"})
    assert provider.extra_body == {"safety_identifier": "per-user", "other": 1}


def test_no_key_fingerprint_without_a_key_or_a_registry_field():
    assert resolve_provider("kado", env={}).extra_body == {}
    assert resolve_provider("groq", env={"GROQ_API_KEY": "sk-one"}).extra_body == {}

import http.client
import importlib.util
import json
import urllib.error
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_models.py"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "model-check.yml"
spec = importlib.util.spec_from_file_location("check_models", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
check_models = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_models)


def make_registry():
    return {
        "_comment": "test",
        "providers": [
            {"name": "alpha", "base_url": "https://alpha.test/v1", "key_env": "ALPHA_KEY", "models": ["a-1", "a-2", "a-3"]},
            {
                "name": "beta",
                "base_url": "https://beta.test/v1",
                "key_env": "BETA_KEY",
                "key_env_aliases": ["BETA_ALIAS"],
                "models": ["b-1", "b-2"],
            },
            {"name": "gamma", "base_url": "https://gamma.test/v1", "key_env": "GAMMA_KEY", "models": ["g-1"]},
            {
                "name": "delta",
                "base_url": "https://placeholder/v1",
                "base_url_env": "DELTA_URL",
                "key_env": "DELTA_KEY",
                "models": ["d-1"],
            },
        ],
    }


class FakeFetch:
    def __init__(self, listings):
        self.listings = listings
        self.calls = []

    def __call__(self, base_url, api_key):
        self.calls.append((base_url, api_key))
        listing = self.listings[base_url]
        if isinstance(listing, Exception):
            raise listing
        return [{"id": model_id} if isinstance(model_id, str) else model_id for model_id in listing]


def fake_fetch(listings):
    return FakeFetch(listings)


def test_missing_models_are_pruned_and_reported():
    registry = make_registry()
    fetch = fake_fetch({"https://alpha.test/v1": ["a-1", "a-3", "a-9"]})
    results = check_models.check_registry(registry, {"ALPHA_KEY": "k"}, fetch=fetch)
    removed = check_models.prune_registry(registry, results)
    assert removed == {"alpha": ["a-2"]}
    assert registry["providers"][0]["models"] == ["a-1", "a-3"]
    assert "`alpha`: `a-2`" in check_models.format_report(results, removed)


def test_pruned_models_also_leave_vision_models():
    registry = make_registry()
    registry["providers"][0]["vision_models"] = ["a-2", "a-3"]
    results = {"alpha": {"status": "checked", "missing": ["a-2"], "new_free": [], "all_missing": False}}
    check_models.prune_registry(registry, results)
    assert registry["providers"][0]["models"] == ["a-1", "a-3"]
    assert registry["providers"][0]["vision_models"] == ["a-3"]


def test_provider_with_every_model_missing_is_left_unchanged():
    registry = make_registry()
    fetch = fake_fetch({"https://gamma.test/v1": ["something-else"]})
    results = check_models.check_registry(registry, {"GAMMA_KEY": "k"}, fetch=fetch)
    removed = check_models.prune_registry(registry, results)
    assert removed == {}
    assert registry["providers"][2]["models"] == ["g-1"]
    assert "Every configured model missing" in check_models.format_report(results, removed)


def test_providers_without_keys_are_skipped_without_requests():
    registry = make_registry()
    fetch = fake_fetch({})
    results = check_models.check_registry(registry, {}, fetch=fetch)
    assert fetch.calls == []
    assert {result["status"] for result in results.values()} == {"skipped"}


def make_keyless_registry():
    registry = make_registry()
    registry["providers"][0]["keyless"] = True
    registry["providers"].append({"name": "open", "base_url": "https://open.test/v1", "models": ["o-1", "o-2"], "keyless": True})
    return registry


def test_keyless_providers_are_checked_without_a_key():
    registry = make_keyless_registry()
    fetch = fake_fetch({"https://alpha.test/v1": ["a-1", "a-2", "a-3"], "https://open.test/v1": ["o-1"]})
    results = check_models.check_registry(registry, {}, fetch=fetch)
    assert fetch.calls == [("https://alpha.test/v1", None), ("https://open.test/v1", None)]
    assert results["alpha"]["missing"] == []
    assert results["open"]["missing"] == ["o-2"]
    assert results["beta"]["status"] == "skipped"


def test_keyless_provider_uses_its_key_when_set():
    registry = make_keyless_registry()
    fetch = fake_fetch({"https://alpha.test/v1": ["a-1", "a-2", "a-3"], "https://open.test/v1": ["o-1", "o-2"]})
    check_models.check_registry(registry, {"ALPHA_KEY": "k"}, fetch=fetch)
    assert ("https://alpha.test/v1", "k") in fetch.calls


def test_request_headers_only_carry_authorization_with_a_key():
    assert "Authorization" not in check_models.request_headers(None)
    assert check_models.request_headers("k")["Authorization"] == "Bearer k"


def test_key_alias_and_base_url_override_are_used():
    registry = make_registry()
    fetch = fake_fetch({"https://beta.test/v1": ["b-1", "b-2"], "https://delta.real/v1": ["d-1"]})
    env = {"BETA_ALIAS": "alias-key", "DELTA_KEY": "d", "DELTA_URL": "https://delta.real/v1"}
    results = check_models.check_registry(registry, env, fetch=fetch)
    assert ("https://beta.test/v1", "alias-key") in fetch.calls
    assert ("https://delta.real/v1", "d") in fetch.calls
    assert results["beta"]["missing"] == [] and results["delta"]["missing"] == []


def test_fetch_errors_are_reported_and_do_not_prune():
    registry = make_registry()
    fetch = fake_fetch({"https://alpha.test/v1": urllib.error.URLError("timed out")})
    results = check_models.check_registry(registry, {"ALPHA_KEY": "k"}, fetch=fetch)
    assert results["alpha"]["status"] == "error"
    assert check_models.prune_registry(registry, results) == {}


def test_truncated_response_is_reported_as_error():
    registry = make_registry()
    fetch = fake_fetch({"https://alpha.test/v1": http.client.IncompleteRead(b"partial")})
    results = check_models.check_registry(registry, {"ALPHA_KEY": "k"}, fetch=fetch)
    assert results["alpha"]["status"] == "error"


def test_model_id_prefix_is_normalized():
    registry = make_registry()
    fetch = fake_fetch({"https://alpha.test/v1": ["models/a-1", "models/a-2", "models/a-3"]})
    results = check_models.check_registry(registry, {"ALPHA_KEY": "k"}, fetch=fetch)
    assert results["alpha"]["missing"] == []


def test_new_free_models_are_listed_but_not_added():
    registry = make_registry()
    listing = [
        "a-1",
        "a-2",
        "a-3",
        "new:free",
        "other-free",
        "paid-model",
        {"id": "zero-priced", "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "priced", "pricing": {"prompt": "0.000001", "completion": "0"}},
    ]
    fetch = fake_fetch({"https://alpha.test/v1": listing})
    results = check_models.check_registry(registry, {"ALPHA_KEY": "k"}, fetch=fetch)
    assert results["alpha"]["new_free"] == ["new:free", "other-free", "zero-priced"]
    assert check_models.prune_registry(registry, results) == {}


def test_parse_model_listing_accepts_data_or_bare_list():
    assert check_models.parse_model_listing({"data": [{"id": "x"}, {"name": "no-id"}]}) == [{"id": "x"}]
    assert check_models.parse_model_listing([{"id": "y"}]) == [{"id": "y"}]


def test_main_fix_rewrites_registry_in_place(tmp_path, monkeypatch):
    registry_path = tmp_path / "providers.json"
    registry_path.write_text(json.dumps(make_registry(), indent=2) + "\n", encoding="utf-8")
    report_path = tmp_path / "report.md"
    monkeypatch.setattr(check_models, "fetch_model_records", FakeFetch({"https://alpha.test/v1": ["a-1", "a-2"]}))
    monkeypatch.setattr(check_models.os, "environ", {"ALPHA_KEY": "k"})
    check_models.main(["--registry", str(registry_path), "--fix", "--report", str(report_path)])
    assert json.loads(registry_path.read_text())["providers"][0]["models"] == ["a-1", "a-2"]
    assert "`alpha`: `a-3`" in report_path.read_text()


def test_workflow_passes_every_registry_env_var():
    registry = json.loads((REPO_ROOT / "providers.json").read_text(encoding="utf-8"))
    workflow = WORKFLOW_PATH.read_text(encoding="utf-8")
    names = {entry["key_env"] for entry in registry["providers"] if entry.get("key_env")}
    names |= {entry["base_url_env"] for entry in registry["providers"] if entry.get("base_url_env")}
    missing = sorted(name for name in names if f"{name}: ${{{{ secrets.{name} }}}}" not in workflow)
    assert missing == []

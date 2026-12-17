import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_listings.py"
spec = importlib.util.spec_from_file_location("check_listings", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
check_listings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_listings)

OLD_COMMITS = {"nejib1": "a" * 40, "mnfst": "b" * 40}
NEW_COMMITS = {"nejib1": "c" * 40, "mnfst": "d" * 40}
REGISTRY = {"providers": [{"name": "alpha", "base_url": "https://alpha.test/v1", "models": ["a-1"]}]}


def make_record(host, **overrides):
    record = {
        "name": host.split(".")[0].title(),
        "base_url": f"https://{host}/v1",
        "free": True,
        "signup": "registration",
        "limits": "10 RPM",
        "verified": True,
        "models": ["a-1", "a-2"],
    }
    return {host: {**record, **overrides}}


def build(old_nejib1=None, new_nejib1=None, old_mnfst=None, new_mnfst=None):
    old = {"nejib1": old_nejib1 or {}, "mnfst": old_mnfst or {}}
    new = {"nejib1": new_nejib1 or {}, "mnfst": new_mnfst or {}}
    return check_listings.build_report(REGISTRY, old, new, OLD_COMMITS, NEW_COMMITS, "2026-12-21")


def make_nejib1_provider(**overrides):
    provider = {
        "name": "Alpha",
        "type": "API",
        "openai_base_url": "https://alpha.test/v1",
        "free_tier": "truly_free",
        "signup_requirement": "credit_card",
        "rate_limit": "10 RPM",
        "daily_limit": None,
        "verified": True,
        "models": [{"id": "chat-1", "kind": "chat"}, {"id": "embed-1", "kind": "embedding"}],
    }
    return {**provider, **overrides}


def test_parse_nejib1_keeps_hosted_chat_models():
    payload = {
        "providers": [
            make_nejib1_provider(),
            make_nejib1_provider(type="Local", openai_base_url="http://localhost:8080/v1"),
            make_nejib1_provider(openai_base_url=None),
        ]
    }
    records = check_listings.parse_nejib1(payload)
    assert list(records) == ["alpha.test"]
    assert records["alpha.test"]["models"] == ["chat-1"]
    assert records["alpha.test"]["limits"] == "10 RPM"
    assert records["alpha.test"]["signup"] == "card required"


def test_parse_mnfst_applies_host_alias_and_skips_placeholder_models():
    models = [
        {"id": "command", "modality": "Text"},
        {"id": None, "modality": "Text"},
        {"id": "embed", "modality": "Embeddings"},
    ]
    provider = {"name": "Cohere", "baseUrl": "https://api.cohere.com/v2", "description": "Trial key", "models": models}
    records = check_listings.parse_mnfst({"providers": [provider]})
    assert records["api.cohere.ai"]["models"] == ["command"]


@pytest.mark.parametrize("payload", [{}, [], {"providers": []}])
def test_empty_listing_is_an_error(payload):
    with pytest.raises(ValueError):
        check_listings.parse_nejib1(payload)


def test_unchanged_listings_give_an_empty_report():
    record = make_record("alpha.test")
    assert build(record, record, record, record) == ""


def test_new_provider_in_both_listings_is_one_candidate():
    record = make_record("fresh.test")
    report = build(new_nejib1=record, new_mnfst=record)
    assert report.count("- [ ] **Fresh** [both]: `https://fresh.test/v1` · `FRESH_API_KEY`") == 1


def test_provider_already_known_to_the_other_listing_is_not_a_candidate():
    record = make_record("known.test")
    report = build(new_nejib1=record, old_mnfst=record, new_mnfst=record)
    assert "### New candidates" not in report
    assert "| Known | new | now listed as free | nejib1 |" in report


def test_new_trial_only_provider_is_ignored():
    assert build(new_nejib1=make_record("trial.test", free=False)) == ""


def test_removed_configured_model_is_highlighted():
    report = build(make_record("alpha.test"), make_record("alpha.test", models=["a-3"]))
    assert "### Affects our registry" in report
    assert "| `alpha` | models | **configured here:** − `a-1`; − `a-2`; + `a-3` | nejib1 |" in report


def test_ended_free_tiers_are_listed():
    old = {**make_record("gone.test"), **make_record("trial.test")}
    report = build(old, make_record("trial.test", free=False))
    assert "| Gone | free | no longer listed | nejib1 |" in report
    assert "| Trial | free | trial credits only | nejib1 |" in report


def test_limit_and_signup_changes_are_reported():
    report = build(make_record("alpha.test"), make_record("alpha.test", limits="5 RPM", signup="card required"))
    assert "| `alpha` | limits | `10 RPM` → `5 RPM` | nejib1 |" in report
    assert "| `alpha` | signup | `registration` → `card required` | nejib1 |" in report


def test_listing_text_cannot_inject_markdown():
    report = build(
        new_nejib1=make_record("evil.test", name="[x](http://bad) @someone <b>", limits="`@someone` |\n<!-- x -->")
    )
    candidate = next(line for line in report.splitlines() if line.startswith("- [ ]"))
    assert "**x (http bad) someone b**" in candidate
    assert "`'@someone' / <!-- x -->`" in candidate


def test_long_model_lists_are_capped():
    models = [f"m-{index:02}" for index in range(12)]
    assert check_listings.format_models(models).endswith("`m-07`, 4 more")


def test_oversized_report_drops_other_providers(monkeypatch):
    monkeypatch.setattr(check_listings, "MAX_REPORT_LENGTH", 10)
    report = build(make_record("other.test"), make_record("other.test", limits="1 RPM"))
    assert "<details>" not in report
    assert "1 changes to other providers left out" in report


def test_report_marker_round_trips_as_state():
    report = build(new_nejib1=make_record("fresh.test"))
    earlier = check_listings.format_marker(OLD_COMMITS)
    state = f"{earlier}\r\nunrelated comment\n{report.splitlines()[0]}\n"
    assert check_listings.read_last_commits(state) == NEW_COMMITS


def test_missing_state_falls_back_to_the_baseline():
    baseline = {source: listing["baseline"] for source, listing in check_listings.LISTINGS.items()}
    assert check_listings.read_last_commits("quoted <!-- listing-check nejib1=x mnfst=y -->") == baseline

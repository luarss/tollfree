#!/usr/bin/env python3
import argparse
import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "providers.json"
REQUEST_TIMEOUT_SECONDS = 30
USER_AGENT = "tollfree-model-check"
MODEL_ID_PREFIXES = ("models/",)
FREE_MARKERS = (":free", "-free")


def resolve_key(entry, env):
    for name in [entry.get("key_env"), *entry.get("key_env_aliases", ())]:
        if name and env.get(name):
            return env[name]
    return None


def resolve_base_url(entry, env):
    override = entry.get("base_url_env")
    if override and env.get(override):
        return env[override]
    return entry["base_url"]


def normalize_model_id(model_id):
    for prefix in MODEL_ID_PREFIXES:
        if model_id.startswith(prefix):
            return model_id[len(prefix):]
    return model_id


def parse_model_listing(payload):
    records = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise ValueError("response has no model list")
    return [record for record in records if isinstance(record, dict) and record.get("id")]


def is_usable(entry, api_key):
    return bool(api_key) or bool(entry.get("keyless"))


def request_headers(api_key):
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def fetch_model_records(base_url, api_key):
    request = urllib.request.Request(base_url.rstrip("/") + "/models", headers=request_headers(api_key))
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return parse_model_listing(json.load(response))


def is_free_record(record):
    model_id = record["id"]
    if model_id.endswith(FREE_MARKERS):
        return True
    pricing = record.get("pricing")
    if not isinstance(pricing, dict):
        return False
    prices = [pricing.get("prompt"), pricing.get("completion")]
    return all(price is not None and str(price) in {"0", "0.0"} for price in prices)


def compare_provider(entry, records):
    available = {normalize_model_id(record["id"]) for record in records}
    configured = entry["models"]
    missing = [model for model in configured if model not in available]
    new_free = sorted(
        normalize_model_id(record["id"])
        for record in records
        if is_free_record(record) and normalize_model_id(record["id"]) not in configured
    )
    return {"missing": missing, "new_free": new_free, "all_missing": len(missing) == len(configured)}


def check_registry(registry, env, fetch=None):
    fetch = fetch or fetch_model_records
    results = {}
    for entry in registry["providers"]:
        name = entry["name"]
        api_key = resolve_key(entry, env)
        if not is_usable(entry, api_key):
            results[name] = {"status": "skipped", "reason": f"no {entry.get('key_env')} set"}
            continue
        try:
            records = fetch(resolve_base_url(entry, env), api_key)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as error:
            results[name] = {"status": "error", "reason": str(error)}
            continue
        results[name] = {"status": "checked", **compare_provider(entry, records)}
    return results


def prune_registry(registry, results):
    removed = {}
    for entry in registry["providers"]:
        result = results.get(entry["name"], {})
        if result.get("status") != "checked" or result["all_missing"] or not result["missing"]:
            continue
        entry["models"] = [model for model in entry["models"] if model not in result["missing"]]
        if "vision_models" in entry:
            entry["vision_models"] = [model for model in entry["vision_models"] if model in entry["models"]]
        removed[entry["name"]] = result["missing"]
    return removed


def format_report(results, removed):
    lines = ["## Model check", ""]
    if removed:
        lines += ["### Removed (no longer in the provider's `/models` list)", ""]
        lines += [f"- `{name}`: {', '.join(f'`{model}`' for model in models)}" for name, models in removed.items()]
        lines.append("")
    suspicious = [name for name, result in results.items() if result.get("all_missing")]
    if suspicious:
        lines += ["### Every configured model missing (left unchanged; check by hand)", ""]
        lines += [f"- `{name}`: {', '.join(f'`{model}`' for model in results[name]['missing'])}" for name in suspicious]
        lines.append("")
    candidates = {name: result["new_free"] for name, result in results.items() if result.get("new_free")}
    if candidates:
        lines += ["### New models that look free (not added; review by hand)", ""]
        lines += [f"- `{name}`: {', '.join(f'`{model}`' for model in models)}" for name, models in candidates.items()]
        lines.append("")
    lines += ["### Providers", "", "| Provider | Status | Detail |", "|---|---|---|"]
    for name, result in results.items():
        detail = result.get("reason", "")
        if result["status"] == "checked":
            detail = f"{len(result['missing'])} missing" if result["missing"] else "all configured models listed"
        lines.append(f"| `{name}` | {result['status']} | {detail} |")
    return "\n".join(lines) + "\n"


def write_registry(path, registry):
    path.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Check configured models against each provider's /models list.")
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--fix", action="store_true", help="remove missing models from the registry")
    parser.add_argument("--report", type=Path, help="write the markdown report to this file")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    results = check_registry(registry, os.environ)
    removed = prune_registry(registry, results) if args.fix else {}
    if removed:
        write_registry(args.registry, registry)
    report = format_report(results, removed)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()

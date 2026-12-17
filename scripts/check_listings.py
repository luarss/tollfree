#!/usr/bin/env python3
import argparse
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "providers.json"
REQUEST_TIMEOUT_SECONDS = 30
USER_AGENT = "tollfree-listing-check"
LISTINGS = {
    "nejib1": {
        "repo": "nejib1/Free-LLM",
        "path": "data/providers.json",
        "baseline": "98fa62e00a03412209e5f3fadca0624b5e73a9cb",
    },
    "mnfst": {
        "repo": "mnfst/awesome-free-llm-apis",
        "path": "data.json",
        "baseline": "0da899d76adce563797cbaf8251e97ce6ea87c74",
    },
}
HOST_ALIASES = {
    "api.cohere.com": "api.cohere.ai",
    "ai-gateway.kilo.ai": "api.kilo.ai",
}
SIGNUP_LABELS = {
    "no": "no sign-up check",
    "registration": "registration",
    "phone_verification": "phone verification",
    "credit_card": "card required",
}
CHANGE_ORDER = ("new", "ended", "models", "limits", "signup")
MARKER_PATTERN = re.compile(r"<!-- listing-check nejib1=([0-9a-f]{40}) mnfst=([0-9a-f]{40}) -->")
MAX_MODELS_SHOWN = 8
MAX_TEXT_LENGTH = 300
MAX_REPORT_LENGTH = 60000


def provider_host(url):
    host = urlsplit(url or "").hostname
    return HOST_ALIASES.get(host, host)


def require_providers(payload):
    providers = payload.get("providers") if isinstance(payload, dict) else None
    if not isinstance(providers, list) or not providers:
        raise ValueError("listing has no providers")
    return providers


def join_limits(*limits):
    return "; ".join(dict.fromkeys(limit for limit in limits if limit))


def parse_nejib1(payload):
    records = {}
    for provider in require_providers(payload):
        host = provider_host(provider["openai_base_url"])
        if not host or provider["type"] == "Local":
            continue
        signup = provider["signup_requirement"]
        records[host] = {
            "name": provider["name"],
            "base_url": provider["openai_base_url"],
            "free": provider["free_tier"] == "truly_free",
            "signup": SIGNUP_LABELS.get(signup, signup),
            "limits": join_limits(provider["rate_limit"], provider["daily_limit"]),
            "verified": provider["verified"],
            "models": [model["id"] for model in provider["models"] if model["kind"] == "chat"],
        }
    return records


def parse_mnfst(payload):
    records = {}
    for provider in require_providers(payload):
        host = provider_host(provider["baseUrl"])
        if not host:
            continue
        records[host] = {
            "name": provider["name"],
            "base_url": provider["baseUrl"],
            "free": True,
            "signup": None,
            "limits": provider["description"],
            "verified": True,
            "models": [
                model["id"] for model in provider["models"] if model["id"] and model["modality"] != "Embeddings"
            ],
        }
    return records


PARSERS = {"nejib1": parse_nejib1, "mnfst": parse_mnfst}


def compare_record(old, new):
    if not (old and old["free"]):
        return [{"type": "new"}] if new and new["free"] else []
    if not new:
        return [{"type": "ended", "now": "no longer listed"}]
    if not new["free"]:
        return [{"type": "ended", "now": "trial credits only"}]
    changes = []
    added = sorted(set(new["models"]) - set(old["models"]))
    removed = sorted(set(old["models"]) - set(new["models"]))
    if added or removed:
        changes.append({"type": "models", "added": added, "removed": removed})
    for field in ("limits", "signup"):
        if old[field] != new[field]:
            changes.append({"type": field, "was": old[field], "now": new[field]})
    return changes


def compare_listing(source, old_records, new_records):
    return [
        {
            **change,
            "host": host,
            "source": source,
            "name": (new_records.get(host) or old_records[host])["name"],
        }
        for host in sorted(old_records.keys() | new_records.keys())
        for change in compare_record(old_records.get(host), new_records.get(host))
    ]


def is_free_in(records, host):
    return host in records and records[host]["free"]


def classify_changes(changes, old, registry):
    configured = {provider_host(entry["base_url"]): entry for entry in registry["providers"]}
    sections = {"registry": [], "candidates": [], "ended": [], "other": []}
    ordered = sorted(
        changes, key=lambda change: (CHANGE_ORDER.index(change["type"]), change["name"].lower(), change["source"])
    )
    for change in ordered:
        host = change["host"]
        if host in configured:
            sections["registry"].append({**change, "entry": configured[host]})
        elif change["type"] == "ended":
            sections["ended"].append(change)
        elif change["type"] == "new" and not any(is_free_in(records, host) for records in old.values()):
            if host not in sections["candidates"]:
                sections["candidates"].append(host)
        else:
            sections["other"].append(change)
    return sections


def code(text):
    cleaned = " ".join(str(text).replace("`", "'").replace("|", "/").split())
    if len(cleaned) > MAX_TEXT_LENGTH:
        cleaned = cleaned[: MAX_TEXT_LENGTH - 1] + "…"
    return f"`{cleaned}`" if cleaned else "not stated"


def plain_name(name):
    return " ".join(re.sub(r"[^\w\s.()+-]", " ", name).split())


def format_models(models, sign=""):
    shown = ", ".join(f"{sign}{code(model)}" for model in models[:MAX_MODELS_SHOWN])
    hidden = len(models) - MAX_MODELS_SHOWN
    return f"{shown}, {sign}{hidden} more" if hidden > 0 else shown


def format_model_change(change):
    configured = change.get("entry", {}).get("models", [])
    dropped = [model for model in change["removed"] if model in configured]
    others = [model for model in change["removed"] if model not in configured]
    parts = []
    if dropped:
        parts.append(f"**configured here:** {format_models(dropped, '− ')}")
    if others:
        parts.append(format_models(others, "− "))
    if change["added"]:
        parts.append(format_models(change["added"], "+ "))
    return "; ".join(parts)


def format_detail(change):
    if change["type"] == "new":
        return "now listed as free"
    if change["type"] == "ended":
        return f"free tier → {change['now']}"
    if change["type"] == "models":
        return format_model_change(change)
    return f"{code(change['was'] or '')} → {code(change['now'] or '')}"


def format_change_table(changes):
    rows = ["| Provider | Change | Detail | Source |", "|---|---|---|---|"]
    for change in changes:
        name = code(change["entry"]["name"]) if "entry" in change else plain_name(change["name"])
        rows.append(f"| {name} | {change['type']} | {format_detail(change)} | {change['source']} |")
    return rows


def format_ended_table(changes):
    rows = ["| Provider | Was | Now | Source |", "|---|---|---|---|"]
    rows += [f"| {plain_name(change['name'])} | free | {change['now']} | {change['source']} |" for change in changes]
    return rows


def format_candidate(host, new):
    sources = [source for source, records in new.items() if is_free_in(records, host)]
    record = new[sources[0]][host]
    tag = "both" if len(sources) == len(LISTINGS) else sources[0]
    name = plain_name(record["name"])
    key_name = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_") + "_API_KEY"
    parts = [
        code(record["base_url"]),
        code(key_name),
        format_models(record["models"]) or "no models listed",
        code(record["limits"]),
    ]
    if record["signup"]:
        parts.append(code(record["signup"]))
    if not record["verified"]:
        parts.append("unverified")
    return f"- [ ] **{name}** [{tag}]: " + " · ".join(parts)


def format_marker(commits):
    return f"<!-- listing-check nejib1={commits['nejib1']} mnfst={commits['mnfst']} -->"


def format_commit_range(source, old_commit, new_commit):
    url = f"https://github.com/{LISTINGS[source]['repo']}/compare/{old_commit}...{new_commit}"
    return f"{source} [`{old_commit[:7]}` → `{new_commit[:7]}`]({url})"


def format_report(sections, new, old_commits, new_commits, date):
    if not any(sections.values()):
        return ""
    ranges = " · ".join(format_commit_range(source, old_commits[source], new_commits[source]) for source in LISTINGS)
    lines = [format_marker(new_commits), f"## Listing changes: {date}", "", ranges, ""]
    if sections["registry"]:
        lines += ["### Affects our registry", "", *format_change_table(sections["registry"]), ""]
    if sections["candidates"]:
        lines += ["### New candidates", ""]
        lines += [format_candidate(host, new) for host in sections["candidates"]]
        lines.append("")
    if sections["ended"]:
        lines += ["### Ended or downgraded", "", *format_ended_table(sections["ended"]), ""]
    if sections["other"]:
        other = [
            "<details>",
            f"<summary>Other providers: {len(sections['other'])}</summary>",
            "",
            *format_change_table(sections["other"]),
            "",
            "</details>",
        ]
        if len("\n".join(lines + other)) > MAX_REPORT_LENGTH:
            other = [f"{len(sections['other'])} changes to other providers left out: the comment would be too long."]
        lines += other
    return "\n".join(lines).rstrip() + "\n"


def read_last_commits(state_text):
    commits = {source: listing["baseline"] for source, listing in LISTINGS.items()}
    for line in state_text.splitlines():
        match = MARKER_PATTERN.fullmatch(line.strip())
        if match:
            commits = {"nejib1": match.group(1), "mnfst": match.group(2)}
    return commits


def fetch_json(url, token=None):
    headers = {"User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return json.load(response)


def fetch_latest_commit(source, token=None):
    listing = LISTINGS[source]
    commits = fetch_json(
        f"https://api.github.com/repos/{listing['repo']}/commits?path={listing['path']}&per_page=1", token
    )
    if not commits:
        raise ValueError(f"{source}: no commit found for {listing['path']}")
    return commits[0]["sha"]


def fetch_records(source, commit):
    listing = LISTINGS[source]
    payload = fetch_json(f"https://raw.githubusercontent.com/{listing['repo']}/{commit}/{listing['path']}")
    return PARSERS[source](payload)


def build_report(registry, old, new, old_commits, new_commits, date):
    changes = [change for source in LISTINGS for change in compare_listing(source, old[source], new[source])]
    sections = classify_changes(changes, old, registry)
    return format_report(sections, new, old_commits, new_commits, date)


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Report changes in the community listings of free LLM providers.")
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--state", type=Path, help="file with the first line of each earlier report comment")
    parser.add_argument("--report", type=Path, help="write the markdown report to this file (empty when unchanged)")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    old_commits = read_last_commits(args.state.read_text(encoding="utf-8") if args.state else "")
    new_commits = {source: fetch_latest_commit(source, os.environ.get("GH_TOKEN")) for source in LISTINGS}
    old = {source: fetch_records(source, commit) for source, commit in old_commits.items()}
    new = {source: fetch_records(source, commit) for source, commit in new_commits.items()}
    date = datetime.now(timezone.utc).date().isoformat()
    report = build_report(registry, old, new, old_commits, new_commits, date)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report or "No listing changes.")


if __name__ == "__main__":
    main()

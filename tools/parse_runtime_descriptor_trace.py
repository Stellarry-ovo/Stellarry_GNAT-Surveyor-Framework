from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


LINE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) "
    r"full-detail descriptor resource=(?P<resource>.*?) "
    r"primary=(?P<primary>0x[0-9A-Fa-f]+)"
    r"(?: secondary=(?P<secondary>0x[0-9A-Fa-f]+)"
    r"(?: context_seed=(?P<context_seed>0x[0-9A-Fa-f]+)"
    r"| context_ptr=(?P<context_ptr>0x[0-9A-Fa-f]+)"
    r" context_seed_data=(?P<context_seed_data>0x[0-9A-Fa-f]+)"
    r" context_seed_owner=(?P<context_seed_owner>0x[0-9A-Fa-f]+))"
    r" callsite=(?P<callsite>\d+)"
    r"(?: caller_rva=(?P<caller_rva>0x[0-9A-Fa-f]+))?"
    r" thread=(?P<thread>\d+)"
    r" filter_a=\"(?P<filter_a>.*?)\" filter_b=\"(?P<filter_b>.*?)\")?"
    r" tokens=(?P<tokens>.*)$"
)


def normalized_hex(value: str | None) -> str | None:
    if not value:
        return None
    return "0x" + value[2:].upper()


def category(resource: str) -> str:
    normalized = resource.replace("\\", "/").upper()
    if "HQTREE" in normalized:
        return "tree"
    if "GRASS" in normalized:
        return "grass"
    if "CRYSTAL" in normalized:
        return "crystal"
    if "SANDWORM" in normalized:
        return "sandworm"
    if "GRUB" in normalized or "FIEND" in normalized or "ARTHROPODQUEEN" in normalized:
        return "grub_fiend"
    if "/CREATURES/" in normalized:
        return "creature"
    return "other"


def parse_trace(path: Path) -> dict[str, object]:
    events: list[dict[str, object]] = []
    unique: dict[tuple[object, ...], dict[str, object]] = {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    load_model_count = sum("full-detail load-model " in raw for raw in lines)
    for raw in lines:
        match = LINE.match(raw)
        if match is None:
            continue
        resource = match.group("resource").replace("\\", "/")
        tokens = [value for value in match.group("tokens").split(",") if value]
        legacy_context_seed = normalized_hex(match.group("context_seed"))
        context_seed_owner = normalized_hex(match.group("context_seed_owner"))
        resolved_context_seed = context_seed_owner or legacy_context_seed
        if resolved_context_seed == "0x0000000000000000":
            resolved_context_seed = None
        event = {
            "timestamp": match.group("time"),
            "category": category(resource),
            "resource": resource,
            "primary_seed": normalized_hex(match.group("primary")),
            "secondary_seed": normalized_hex(match.group("secondary")),
            "context_planet_seed": resolved_context_seed,
            "context_pointer": normalized_hex(match.group("context_ptr")),
            "context_seed_data": normalized_hex(match.group("context_seed_data")),
            "context_seed_owner": context_seed_owner,
            "callsite_kind": (
                int(match.group("callsite")) if match.group("callsite") else None
            ),
            "caller_rva": normalized_hex(match.group("caller_rva")),
            "thread_id": int(match.group("thread")) if match.group("thread") else None,
            "filter_a": match.group("filter_a") or "",
            "filter_b": match.group("filter_b") or "",
            "tokens": tokens,
        }
        events.append(event)
        key = (
            resource.upper(), str(event["primary_seed"]),
            str(event["secondary_seed"]), str(event["context_planet_seed"]),
            str(event["context_pointer"]), str(event["context_seed_data"]),
            str(event["context_seed_owner"]),
            str(event["callsite_kind"]),
            str(event["caller_rva"]),
            str(event["filter_a"]), str(event["filter_b"]), tuple(tokens),
        )
        unique.setdefault(key, event)
    counts = Counter(str(item["category"]) for item in events)
    unique_counts = Counter(str(item["category"]) for item in unique.values())
    planet_seed_counts = Counter(
        str(item["context_planet_seed"])
        for item in events if item["context_planet_seed"] is not None
    )
    return {
        "schema_version": 2,
        "source": "CURRENT_GAME_RUNTIME_DESCRIPTOR_TRACE",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source_log": str(path.resolve()),
        "event_count": len(events),
        "unique_event_count": len(unique),
        "category_counts": dict(sorted(counts.items())),
        "unique_category_counts": dict(sorted(unique_counts.items())),
        "load_model_event_count": load_model_count,
        "load_model_join_observed": load_model_count > 0,
        "planet_seed_counts": dict(sorted(planet_seed_counts.items())),
        "owned_event_count": sum(planet_seed_counts.values()),
        "unowned_event_count": len(events) - sum(planet_seed_counts.values()),
        "evidence_scope": (
            "Final Descriptor resources, seeds, and committed tokens. Planet ownership "
            "is recorded only when the runtime owner context exposes its seed at +0x3220; "
            "events without that runtime context remain explicitly unowned."
        ),
        "events": events,
        "unique_events": list(unique.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    payload = parse_trace(args.log)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({key: payload[key] for key in (
        "event_count", "unique_event_count", "category_counts",
        "unique_category_counts", "load_model_join_observed",
    )}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

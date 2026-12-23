"""Exact-planet discovery status, with fail-closed legacy handling."""
from __future__ import annotations

from typing import Any

EVIDENCE = "NATIVE_DISCOVERY_UI_RECORD"
UNKNOWN = "PENDING_OR_UNAVAILABLE"


def verified_result(result: dict[str, Any]) -> dict[str, Any]:
    value = dict(result)
    if value.get("schema_version") != 2 or value.get("evidence") != EVIDENCE:
        value.update(status=UNKNOWN, query_state="UNVERIFIED_LEGACY")
    state = value.get("query_state")
    if (value.get("status") == "UPLOADED" and state not in {
        "NATIVE_UPLOADED", "NATIVE_UPLOADED_OTHER",
    }) or (value.get("status") == "NOT_UPLOADED" and state != "NATIVE_NOT_UPLOADED"):
        value["status"] = UNKNOWN
    return value


def planet_upload_fields(result: dict[str, Any], portal: str, galaxy_index: int) -> dict[str, Any]:
    value = verified_result(result)
    exact = (value.get("system_portal") == portal.upper()
             and value.get("galaxy_index") == galaxy_index)
    return {
        "planet_upload_status": value.get("status", UNKNOWN) if exact else UNKNOWN,
        "planet_upload_query_state": value.get("query_state", "PENDING") if exact else "UNCONFIRMED",
        "planet_upload_checked_at_ns": value.get("checked_at_ns") if exact else None,
        "planet_upload_evidence": EVIDENCE if exact and value.get("evidence") == EVIDENCE else None,
    }

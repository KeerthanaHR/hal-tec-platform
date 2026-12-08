"""Server-side compliance decision rules and summary computation."""
from __future__ import annotations

from typing import Any

ALLOWED_VENDOR_DECISIONS = {"Acceptable", "Not Acceptable", "Review Required"}


def vendor_has_remarks(vendor: dict[str, Any]) -> bool:
    """Return True when any requirement contains a reviewer/vendor remark."""
    rows_map = vendor.get("rows", {})
    return any(
        str(r.get("remarks", "") if isinstance(r, dict) else getattr(r, "remarks", "")).strip()
        for r in rows_map.values()
    )


def compute_vendor_decision(vendor: dict[str, Any], all_vendors: list[dict[str, Any]]) -> str:
    """Compute the suggested decision; any remark requires explicit evaluator review."""
    vname = str(vendor.get("vendor") or "").strip()
    if not vname:
        return "Review Required"

    duplicate_count = sum(
        1 for v in all_vendors if str(v.get("vendor") or "").strip().lower() == vname.lower()
    )
    if duplicate_count > 1:
        return "Review Required"

    rows_map = vendor.get("rows", {})
    if vendor_has_remarks(vendor):
        return "Review Required"
    statuses = [
        (r.get("status") if isinstance(r, dict) else getattr(r, "status", "Review Required"))
        for r in rows_map.values()
    ]
    if any(s == "Not Complied" for s in statuses):
        return "Not Acceptable"
    if not statuses or any(s != "Complied" for s in statuses):
        return "Review Required"
    return "Acceptable"


def recompute_all_decisions(vendors: list[dict[str, Any]]) -> dict[str, int]:
    """Apply suggestions unless an evaluator supplied a valid final decision."""
    for vendor in vendors:
        selected = vendor.get("decision")
        vendor["decision"] = (
            selected if selected in ALLOWED_VENDOR_DECISIONS else compute_vendor_decision(vendor, vendors)
        )

    return {
        "received": len(vendors),
        "acceptable": sum(1 for v in vendors if v["decision"] == "Acceptable"),
        "not_acceptable": sum(1 for v in vendors if v["decision"] == "Not Acceptable"),
        "review_required": sum(1 for v in vendors if v["decision"] == "Review Required"),
    }

"""Writing slice.json and dedup.json (design contracts 2/3, plan T-08, AC-7).

Every conclusion the stage reaches has to land on disk in a fixed shape, because
the point of the stage is that a human can ask later why two pictures were called
the same picture (AC-3).  Both records go through the canonical JSON writer so
their bytes do not depend on dictionary order.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psd2ui.assets.dedup import Plan, Resource
from psd2ui.ir import serialize

SLICE_SCHEMA = "psd2ui.slice/1"
DEDUP_SCHEMA = "psd2ui.dedup/1"

SLICE_NAME = "slice.json"
DEDUP_NAME = "dedup.json"


def _resource_payload(resource: Resource) -> dict[str, Any]:
    record: dict[str, Any] = {
        "file": resource.file,
        "size": list(resource.size),
        "border": list(resource.border) if resource.border is not None else None,
        "stretchable": resource.stretchable,
        "confidence": resource.confidence,
    }
    if resource.fallback_reason is not None:
        # Only a resource that actually fell back carries the reason, so its
        # presence in the record is itself the signal (plan T-04).
        record["stretch_fallback_reason"] = resource.fallback_reason
    return record


def build_slice_payload(plan: Plan) -> dict[str, Any]:
    """Contract 2: the resources to export and the usages that point at them."""
    return {
        "schema": SLICE_SCHEMA,
        "resources": {
            resource: _resource_payload(record) for resource, record in sorted(plan.resources.items())
        },
        "usages": [
            {
                "node": usage.node,
                "resource": usage.resource,
                "target_bbox": list(usage.target_bbox),
                "stretch_mode": usage.stretch_mode,
            }
            for usage in plan.usages
        ],
    }


def build_dedup_payload(plan: Plan) -> dict[str, Any]:
    """Contract 3: the groups and the statistics behind them."""
    return {
        "schema": DEDUP_SCHEMA,
        "groups": [
            {
                "resource": group.resource,
                "members": list(group.members),
                "basis": group.basis,
                "evidence": group.evidence,
            }
            for group in plan.groups
        ],
        "stats": dict(plan.stats),
    }


def write_records(stage_dir: str | Path, plan: Plan) -> list[str]:
    """Write both records into *stage_dir* and return their stage-relative paths."""
    stage = Path(stage_dir)
    serialize.dump_json(build_slice_payload(plan), stage / SLICE_NAME)
    serialize.dump_json(build_dedup_payload(plan), stage / DEDUP_NAME)
    return [SLICE_NAME, DEDUP_NAME]
"""The three classification artifacts (contracts 2, 3 and 4).

Each one is written through the shared deterministic writer, so identical input
produces identical bytes (core design D-3).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from psd2ui.classify.base import (
    CLASSIFICATION_SCHEMA,
    COMPONENT_TREE_SCHEMA,
    STAGE,
    UNKNOWN_SCHEMA,
    ComponentTree,
)
from psd2ui.ir import serialize

TREE_NAME = "component-tree.json"
UNKNOWN_NAME = "unknown-components.json"
CLASSIFICATION_NAME = "classification.json"

ARTIFACT_NAMES = (TREE_NAME, UNKNOWN_NAME, CLASSIFICATION_NAME)


def tree_payload(tree: ComponentTree) -> dict[str, Any]:
    """The unified component tree (contract 2)."""
    return {
        "schema": COMPONENT_TREE_SCHEMA,
        "mode": tree.mode,
        "canvas": dict(tree.canvas),
        "nodes": {
            node_id: _node_record(record) for node_id, record in tree.nodes.items()
        },
        "root": list(tree.root),
    }


def classification_payload(tree: ComponentTree) -> dict[str, Any]:
    """Per-node verdicts with every candidate score, for S5 triage (contract 4).

    Only nodes with a verdict appear: the derived screen root is not a
    classification result and must not show up here (design contract 4).
    """
    return {
        "schema": CLASSIFICATION_SCHEMA,
        "mode": tree.mode,
        "threshold": tree.threshold,
        "nodes": {
            node_id: tree.verdicts[node_id].report_record()
            for node_id in tree.order()
            if node_id in tree.verdicts
        },
    }


def unknown_payload(tree: ComponentTree) -> dict[str, Any]:
    """The degraded nodes (contract 3); `entries` stays an array when empty."""
    return {
        "schema": UNKNOWN_SCHEMA,
        "threshold": tree.threshold,
        "entries": [verdict.unknown_record() for verdict in tree.unknown()],
    }


def write_outputs(out_dir: str | Path, tree: ComponentTree) -> list[str]:
    """Write all three artifacts and return their paths relative to *out_dir*."""
    root = Path(out_dir)
    stage_dir = root / STAGE
    payloads: Mapping[str, dict[str, Any]] = {
        TREE_NAME: tree_payload(tree),
        UNKNOWN_NAME: unknown_payload(tree),
        CLASSIFICATION_NAME: classification_payload(tree),
    }
    written: list[str] = []
    for name in sorted(payloads):
        path = serialize.dump_json(payloads[name], stage_dir / name)
        written.append(str(path.relative_to(root)))
    return written


def _node_record(record: Mapping[str, Any]) -> dict[str, Any]:
    payload = {key: value for key, value in record.items() if key != "evidence"}
    payload["evidence"] = [dict(item) for item in record["evidence"]]
    return payload

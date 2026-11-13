"""Shared fixtures for the classification test suite."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from psd2ui.classify import base, rules

REPO_ROOT = Path(__file__).resolve().parents[3]
REFERENCE_OUT = REPO_ROOT / "artifacts" / "ugui-demo"


def seed_out_dir(destination: Path) -> Path:
    """Copy the parse stage into *destination* so classify has an IR to read."""
    shutil.copytree(REFERENCE_OUT / base.PARSE_STAGE, destination / base.PARSE_STAGE)
    return destination


@pytest.fixture(scope="session")
def demo_out(tmp_path_factory) -> Path:
    """A writable copy of the demo output directory holding the parse stage."""
    return seed_out_dir(tmp_path_factory.mktemp("demo-out"))


@pytest.fixture(scope="session")
def demo_ir(demo_out) -> base.Ir:
    """The sample document's IR, loaded once for the whole session."""
    return base.load_ir(demo_out)


@pytest.fixture
def scratch_out(tmp_path) -> Path:
    """A private output directory seeded with the parse stage."""
    return seed_out_dir(tmp_path)


def derived_tree(ir: base.Ir, mode: str = "auto") -> base.ComponentTree:
    """The fully derived tree the classify command writes.

    The command performs the screen-root derivation and display-name pass on top
    of the classifier result (plan T-06); this helper reuses exactly that code so
    the tests never re-implement the production pipeline.
    """
    from psd2ui.commands.classify import build_derived_tree

    return build_derived_tree(ir, mode)


def write_rules(tmp_path: Path, **overrides) -> Path:
    """Write a rules file derived from the shipped one, with fields replaced.

    Rules given by a test default to a discriminating rule; a test that wants to
    exercise the `fallback` contract sets the field explicitly.
    """
    payload = json.loads(rules.RULES_PATH.read_text(encoding="utf-8"))
    payload.update(overrides)
    for rule in payload.get("rules", []):
        rule.setdefault("fallback", False)
    path = tmp_path / "component_rules.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def build_ir(canvas, nodes, root, features=None, colors=None) -> base.Ir:
    """Build a synthetic IR from terse node descriptions.

    Each node value accepts name, kind, bbox and children; every other field
    falls back to the sample document's defaults (visible, fully opaque).
    """
    records = {
        node_id: base.IrNode(
            id=node_id,
            kind=spec["kind"],
            bbox=tuple(spec["bbox"]),
            visible=spec.get("visible", True),
            opacity=spec.get("opacity", 255),
            children=tuple(spec.get("children", ())),
        )
        for node_id, spec in nodes.items()
    }
    measured = dict(features or {})
    for node_id, node in records.items():
        record = dict(base.DEFAULT_MEASURE)
        record["aspect_ratio"] = base.Ir._aspect_ratio(node.bbox)
        record.update(measured.get(node_id, {}))
        measured[node_id] = record
    return base.Ir(
        canvas=dict(canvas),
        nodes=records,
        root=tuple(root),
        features=measured,
        colors=dict(colors or {}),
        names={node_id: spec.get("name", "") for node_id, spec in nodes.items()},
    )

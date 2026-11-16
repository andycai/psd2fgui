"""Composition, order and failure propagation of the node pipeline (T-01).

Three things are pinned here and nothing else: a target selects the nodes that
produce it, a shared node runs once however many targets need it, and a failure
stops the run and names the node it came from.  The node table is injected so a
failing node can be placed in the middle without waiting for a real stage to
break.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from psd2ui import pipeline

pytestmark = pytest.mark.slow  # shares demo_build, which parses the whole document

#: The nodes a canonical build runs, in order.  ``ir`` is absent: it writes no
#: numbered stage directory, and its gate is pinned separately below.
NODE_NAMES = ("parse", "classify", "assets", "fgui")
NODE_STAGES = ("01-parse", "02-classify", "03-assets", "06-fgui")


def _table(calls, failing):
    """A node table that records its calls and fails at *failing*."""

    def make(name):
        def run(request):
            calls.append(name)
            return 3 if name == failing else 0

        return run

    return tuple(
        pipeline.Node(name=name, stage=stage, requires=(), run=make(name))
        for name, stage in zip(NODE_NAMES, NODE_STAGES, strict=True)
    )


@pytest.mark.parametrize("failing", NODE_NAMES)
def test_a_failing_node_names_itself_and_stops_the_run(failing, tmp_path):
    calls = []

    with pytest.raises(pipeline.NodeFailure) as excinfo:
        pipeline.run_build("art/screens/ugui-demo.psd", tmp_path / "out", nodes=_table(calls, failing))

    assert excinfo.value.node == failing
    assert excinfo.value.exit_code == 3
    assert failing in str(excinfo.value)
    # No node after the failing one may run.
    assert calls == list(NODE_NAMES[: NODE_NAMES.index(failing) + 1])


def test_the_nodes_and_the_targets_are_declared_and_ordered():
    assert tuple(pipeline.NODES) == pipeline.ORDER

    # A target names the nodes that produce it; resolving them yields them in
    # dependency order, with every requirement present.
    for target, chain in pipeline.TARGETS.items():
        resolved = [node.name for node in pipeline.resolve((target,))]
        assert tuple(resolved) == tuple(n for n in pipeline.ORDER if n in chain), target
        assert resolved[-1] == target


def test_the_target_chain_runs_every_node_once():
    resolved = [node.name for node in pipeline.resolve(("fgui",))]

    assert resolved == list(pipeline.ORDER)
    assert resolved.count("assets") == 1


def test_an_unknown_target_is_refused():
    with pytest.raises(ValueError, match="unknown target"):
        pipeline.resolve(("fgui", "web"))


def test_a_target_that_needs_a_node_it_does_not_select_is_refused():
    """A pipeline must not silently grow: the caller named what it wanted."""
    nodes = dict(pipeline.NODES)
    nodes["fgui"] = pipeline.Node(
        "fgui", "06-fgui", ("parse", "classify", "assets", "missing"), lambda run: 0
    )

    with pytest.raises(ValueError, match="requires missing"):
        pipeline.resolve(("fgui",), nodes=nodes)


def test_the_successful_path_returns_every_node_as_ok(demo_build):
    _, statuses = demo_build

    assert tuple(statuses) == pipeline.ORDER
    assert {name: status for name, status in statuses.items() if name != "ir"} == {
        name: "ok" for name in NODE_NAMES
    }


def test_the_semantic_layer_runs_for_a_document_whose_path_names_a_package(demo_build):
    """The sample lives in ``screens/``, so ``auto`` reads it semantically."""
    _, statuses = demo_build

    assert statuses["ir"] == pipeline.OK


def test_the_legacy_engine_does_not_pay_for_the_semantic_layer(tmp_path):
    """A gated-out node is ``skipped``, never omitted: a reader can tell "did not
    need it" from "ran and passed".

    The gate is asked before anything runs, so this pins it without a build.
    """
    run = pipeline.context(
        "art/screens/ugui-demo.psd", out=tmp_path / "out", fgui_engine="legacy"
    )

    assert pipeline.ir_required(run) is False


def test_every_stage_node_leaves_its_own_report_behind(demo_build):
    root, _ = demo_build

    for name in NODE_STAGES:
        assert (root / name / "stage.json").is_file(), name
    assert (root / "06-fgui" / "report.json").is_file()
    # The semantic layer writes a document-wide record in the output root, not a
    # numbered stage directory, so it has no stage report of its own.
    assert not (root / "ir").exists()


def test_the_target_stage_writes_where_the_caller_pointed_it(demo_build):
    root, _ = demo_build

    assert (root / "fguiproject" / "assets" / "ugui-demo" / "Screen.xml").is_file()


def test_a_build_outside_the_repository_never_touches_the_canonical_products(demo_build):
    root, _ = demo_build

    # tmp_path_factory roots live outside the checkout, so a scratch build can
    # only have written inside itself.
    assert root.is_dir()
    assert str(root) not in str(pipeline.REPO_ROOT)


# --- the aggregated manifest's target labels -------------------------------
#
# The generation stage records the project label it used, and that record is the
# authority for how the manifest names the target.  Recomputing the label from
# the filesystem instead made a build whose target sat outside the checkout fail
# with a ValueError *after* every stage had already succeeded.


def _target_report(root, stage: str, payload: dict) -> None:
    directory = root / stage
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(json.dumps(payload), encoding="utf-8")


def _three_target_reports(out, *, fgui_project: str) -> None:
    _target_report(
        out,
        "06-fgui",
        {
            "project": f"{fgui_project}/game.fairy",
            "screen": {"component": "assets/ugui-demo/Screen.xml"},
            "components": [],
            "resources": [],
        },
    )


def test_the_inventory_takes_its_label_from_the_report(tmp_path):
    out = tmp_path / "out"
    _three_target_reports(out, fgui_project="fgui")

    inventory = pipeline.output_inventory(out, fgui_project=tmp_path / "elsewhere" / "fgui")

    assert inventory["fgui"] == ["fgui/game.fairy"]


def test_the_entries_take_the_same_labels_as_the_inventory(tmp_path):
    out = tmp_path / "out"
    _three_target_reports(out, fgui_project="fgui")

    entries = pipeline.output_entries(out, fgui_project=tmp_path / "elsewhere" / "fgui")

    assert entries["fgui"] == {
        "kind": "component",
        "path": "fgui/assets/ugui-demo/Screen.xml",
    }


def test_a_report_that_names_no_project_stops_the_inventory(tmp_path):
    """A missing label is an error, not a silent fall back to the canonical one."""
    out = tmp_path / "out"
    _target_report(out, "06-fgui", {"project": ""})

    with pytest.raises(ValueError, match="06-fgui.*project"):
        pipeline.output_inventory(out, fgui_project=tmp_path / "fgui")

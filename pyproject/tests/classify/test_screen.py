"""The derived screen root (design D-5/contract 7, FRD AC-9, plan T-01/T-07).

The sample document's parse result is a forest of sixteen top-level nodes.  A
component tree must instead be a single-rooted tree whose root covers the whole
canvas, and deriving that root may not move or reparent a single parsed node.
"""

from __future__ import annotations

import pytest

from psd2ui.classify import base, screen
from tests.classify.conftest import build_ir, demo_ir, derived_tree


def _derive(ir):
    node_id = screen.screen_id(ir)
    node = screen.derive_screen_node(ir, node_id)
    verdict = screen.screen_verdict(node_id)
    return node_id, node, verdict


def test_screen_id_is_screen_for_the_sample(demo_ir):
    assert screen.screen_id(demo_ir) == "screen"


def test_screen_id_skips_every_id_the_ir_already_uses():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "screen": dict(name="a", kind="group", bbox=(0, 0, 10, 10)),
            "screen_2": dict(name="b", kind="group", bbox=(0, 0, 10, 10)),
            "n0": dict(name="c", kind="group", bbox=(0, 0, 10, 10)),
        },
        root=["n0"],
    )

    assert screen.screen_id(ir) == "screen_3"


def test_the_derived_node_covers_the_canvas_and_carries_the_ir_children(demo_ir):
    node_id, node, verdict = _derive(demo_ir)

    assert node.id == node_id == "screen"
    assert node.kind == "canvas"
    assert node.visible is True
    assert node.opacity == 255
    assert node.bbox == (0, 0, 750, 1334)
    assert node.children == tuple(demo_ir.root)
    assert len(node.children) == 16


def test_the_screen_verdict_is_a_fixed_derived_container():
    verdict = screen.screen_verdict("screen")

    assert verdict.node == "screen"
    assert verdict.type == "container"
    assert verdict.confidence == 1.0
    assert verdict.rule == "screen-root"
    assert verdict.degraded is False
    assert verdict.candidates == ()
    assert [(item.feature, item.value) for item in verdict.evidence] == [("kind", "canvas")]


def test_a_single_root_ir_still_derives_a_screen_node():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name="solo", kind="pixel", bbox=(10, 10, 20, 20))},
        root=["n0"],
    )

    node_id, node, _ = _derive(ir)

    assert node_id == "screen"
    assert node.children == ("n0",)
    assert node.bbox == (0, 0, 100, 100)


def test_deriving_the_node_does_not_touch_the_parsed_ir(demo_ir):
    before = {
        node_id: (node.bbox, node.children) for node_id, node in demo_ir.nodes.items()
    }

    _derive(demo_ir)

    after = {
        node_id: (node.bbox, node.children) for node_id, node in demo_ir.nodes.items()
    }
    assert after == before


def test_the_sample_tree_has_a_single_root_that_covers_the_canvas(demo_ir):
    tree = derived_tree(demo_ir, "auto")

    assert list(tree.root) == ["screen"]
    root = tree.nodes["screen"]
    assert root["bbox"] == [0, 0, 750, 1334]
    assert root["derived"] is True
    assert root["name"] == "Screen"


def test_the_original_top_level_nodes_are_direct_children_of_the_root(demo_ir):
    tree = derived_tree(demo_ir, "auto")

    assert tree.nodes["screen"]["children"] == list(demo_ir.root)


def test_every_ir_node_keeps_its_own_bbox_and_children(demo_ir):
    tree = derived_tree(demo_ir, "auto")

    assert tree.order()[0] == "screen"
    assert tree.order()[1:] == demo_ir.order()
    for node_id, node in demo_ir.nodes.items():
        assert tree.nodes[node_id]["bbox"] == list(node.bbox), node_id
        assert tree.nodes[node_id]["children"] == list(node.children), node_id

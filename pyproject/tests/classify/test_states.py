"""The component tree carries the ``@state`` markers of its layers (benchmark #1).

The marker language (``uiir/markers.py``, psd-spec §3) is the project's own
state protocol; the classify stage records it on the tree nodes so the
generators can consume button states without re-reading layer names.
"""

from __future__ import annotations

from tests.classify.conftest import build_ir, derived_tree


def _tree(nodes, root):
    ir = build_ir(
        {"width": 200, "height": 100, "scale": 1},
        nodes,
        root,
    )
    return derived_tree(ir)


def test_a_layer_with_a_glued_state_records_it() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["down"], "name": "Btn"},
            "down": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "plate@down"},
        },
        ["root"],
    )
    assert tree.nodes["down"].get("states") == ["down"]


def test_a_layer_with_token_states_records_them_in_canonical_order() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["n"], "name": "Btn"},
            "n": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "plate @down @up"},
        },
        ["root"],
    )
    assert tree.nodes["n"].get("states") == ["up", "down"]


def test_a_layer_without_states_carries_no_states_key() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["n"], "name": "Btn"},
            "n": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "BlueBt.btn"},
        },
        ["root"],
    )
    assert "states" not in tree.nodes["n"]
    assert "states" not in tree.nodes["root"]


def test_selected_and_disabled_are_recorded_verbatim() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["a", "b"], "name": "Btn"},
            "a": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "sel @selected"},
            "b": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "x@disabled"},
        },
        ["root"],
    )
    assert tree.nodes["a"].get("states") == ["selected"]
    assert tree.nodes["b"].get("states") == ["disabled"]

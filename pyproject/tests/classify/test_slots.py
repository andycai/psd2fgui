"""The ``#slot`` markers of button children reach the component tree (benchmark #3).

``#slot=title`` / ``#slot=icon`` are part of the shipped marker vocabulary
(psd-spec §3.2, "parsed but unconsumed"); recording them on the tree nodes is
what lets the fgui stage lift a button's title and icon to the instance.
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


def test_a_title_slot_is_recorded() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["n"], "name": "Btn"},
            "n": {"kind": "type", "bbox": [0, 0, 100, 50], "name": "Label #slot=title"},
        },
        ["root"],
    )
    assert tree.nodes["n"].get("slot") == "title"


def test_an_icon_slot_is_recorded() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["n"], "name": "Btn"},
            "n": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "close #slot=icon"},
        },
        ["root"],
    )
    assert tree.nodes["n"].get("slot") == "icon"


def test_a_layer_without_a_slot_carries_no_slot_key() -> None:
    tree = _tree(
        {
            "root": {"kind": "group", "bbox": [0, 0, 200, 100], "children": ["n"], "name": "Btn"},
            "n": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "BlueBt.btn"},
        },
        ["root"],
    )
    assert "slot" not in tree.nodes["n"]

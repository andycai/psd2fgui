"""Layer tree extraction (design contract 2, plan T-03)."""

from __future__ import annotations

from psd2ui.parse import reader

EXPECTED_NODE_COUNT = 50


def test_canvas_describes_the_document(demo_psd):
    tree = reader.read_layers(demo_psd)

    assert tree.payload["schema"] == "psd2ui.layers/1"
    assert tree.payload["canvas"] == {
        "width": 750,
        "height": 1334,
        "scale": 2,
        "color_mode": "RGB",
        "depth": 8,
    }


def test_every_layer_becomes_a_node(demo_psd):
    tree = reader.read_layers(demo_psd)

    assert len(tree.nodes) == EXPECTED_NODE_COUNT
    assert len(tree.payload["nodes"]) == EXPECTED_NODE_COUNT
    assert len(tree.payload["root"]) == 16


def test_node_ids_follow_document_order(demo_psd):
    tree = reader.read_layers(demo_psd)

    ids = list(tree.nodes)
    assert ids == [f"n{index:06d}" for index in range(EXPECTED_NODE_COUNT)]
    assert tree.nodes["n000000"].name == "BgColor.fillcolor"


def test_background_node_keeps_canvas_geometry(demo_psd):
    tree = reader.read_layers(demo_psd)
    node = tree.payload["nodes"]["n000000"]

    assert node["bbox"] == [0, 0, 750, 1334]
    assert node["kind"] == "pixel"
    assert node["visible"] is True
    assert node["opacity"] == 255
    assert node["blend_mode"] == "normal"
    assert node["parent"] is None
    assert node["children"] == []


def test_group_children_point_back_at_their_parent(demo_psd):
    tree = reader.read_layers(demo_psd)

    buttons = next(node for node in tree.nodes.values() if node.name == "Buttons")
    assert buttons.kind == "group"
    assert len(buttons.children) == 3

    children = [tree.payload["nodes"][child] for child in buttons.children]
    assert [child["parent"] for child in children] == [buttons.id] * 3
    assert [child["kind"] for child in children] == ["group", "group", "group"]


def test_every_node_carries_the_five_required_fields(demo_psd):
    tree = reader.read_layers(demo_psd)

    for node_id, node in tree.payload["nodes"].items():
        for field in ("bbox", "visible", "opacity", "blend_mode", "kind"):
            assert field in node, f"{node_id} is missing {field}"
        assert node["bbox"][2] > node["bbox"][0]
        assert node["bbox"][3] > node["bbox"][1]


def test_hierarchy_is_closed(demo_psd):
    tree = reader.read_layers(demo_psd)
    nodes = tree.payload["nodes"]

    claimed = list(tree.payload["root"])
    for node in nodes.values():
        if node["parent"] is not None:
            assert node["parent"] in nodes
        claimed.extend(node["children"])
    assert sorted(claimed) == sorted(nodes)

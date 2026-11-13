"""T-02/T-03/T-06: component-root descriptions with inlined leaves (AC-2, AC-11, AC-12)."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import pytest

from psd2ui.generate.fgui import elements as fgui_elements
from psd2ui.generate.fgui import schema as fgui_schema
from psd2ui.generate.fgui import generator
from psd2ui.generate.fgui import package as fgui_package

from tests.fgui.conftest import (
    component_root_ids,
    display_objects,
    inlined_displays,
    read_component,
)


def _package_dir(generated):
    return generated["project"] / "assets" / "ugui-demo"


def _leaves(component_tree) -> list[str]:
    return [
        node_id
        for node_id, node in component_tree["nodes"].items()
        if not fgui_elements.is_component_root(node["type"])
    ]


# -- T-01: granularity criterion and ownership ---------------------------------


def test_component_root_types_are_every_type_except_leaf_pictures_and_text() -> None:
    """The granularity rule is the single source both the generator and tests read."""
    assert fgui_elements.COMPONENT_ROOT_TYPES == frozenset(fgui_elements.ELEMENTS) - {
        "image",
        "label",
        "movie",
    }
    for node_type in (
        "button",
        "toggle",
        "checkbox",
        "slider",
        "dropdown",
        "scrollview",
        "input",
        "container",
    ):
        assert fgui_elements.is_component_root(node_type), node_type
    for node_type in ("image", "label"):
        assert not fgui_elements.is_component_root(node_type), node_type


def test_component_root_of_self_is_the_node_itself() -> None:
    types = {"n0": "container", "n1": "label"}
    parents = {"n0": None, "n1": "n0"}
    assert generator.owner_of("n0", types, parents) == "n0"


def test_owner_of_is_the_nearest_component_root_ancestor_not_the_direct_parent() -> None:
    """A leaf nested under another leaf still belongs to the first component root."""
    types = {"root": "container", "mid": "label", "leaf": "image"}
    parents = {"root": None, "mid": "root", "leaf": "mid"}
    assert generator.owner_of("leaf", types, parents) == "root"
    assert generator.owner_of("mid", types, parents) == "root"


def test_owner_of_rejects_a_tree_without_any_component_root() -> None:
    types = {"leaf": "label"}
    parents = {"leaf": None}
    with pytest.raises(ValueError):
        generator.owner_of("leaf", types, parents)


# -- T-02: converged description set and inlined display objects ---------------


def test_component_count_matches_the_component_root_count(generated, component_tree) -> None:
    package_dir = _package_dir(generated)
    descriptions = sorted(
        path.name for path in package_dir.glob("components/*.xml") if path.name != "package.xml"
    )
    roots = component_root_ids(component_tree)
    assert len(roots) == 13
    expected = sorted(
        component_tree["nodes"][node_id]["name"] + ".xml" for node_id in roots
    )
    # The interface's Screen component sits at the package root instead.
    assert descriptions == [name for name in expected if name != "Screen.xml"]
    assert (package_dir / "Screen.xml").is_file()


def test_every_component_root_description_is_well_formed(generated, component_tree) -> None:
    for node_id in component_root_ids(component_tree):
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        assert root.tag == "component"
        assert root.find("displayList") is not None


def test_description_size_matches_the_node_bounding_box(generated, component_tree) -> None:
    for node_id in component_root_ids(component_tree):
        left, top, right, bottom = component_tree["nodes"][node_id]["bbox"]
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        assert root.get("size") == f"{right - left},{bottom - top}", node_id


def test_component_root_children_are_referenced_as_component_instances(
    generated, component_tree
) -> None:
    nodes = component_tree["nodes"]
    for node_id in component_root_ids(component_tree):
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        instances = [item.get("src") for item in display_objects(root) if item.tag == "component"]
        expected = [
            child_id
            for child_id in nodes[node_id]["children"]
            if fgui_elements.is_component_root(nodes[child_id]["type"])
        ]
        assert instances == expected, node_id


def test_component_root_child_placement_is_relative_to_the_component(
    generated, component_tree
) -> None:
    nodes = component_tree["nodes"]
    for node_id in component_root_ids(component_tree):
        left, top = nodes[node_id]["bbox"][0], nodes[node_id]["bbox"][1]
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        instances = {
            item.get("src"): item
            for item in display_objects(root)
            if item.tag == "component"
        }
        for child_id in nodes[node_id]["children"]:
            if not fgui_elements.is_component_root(nodes[child_id]["type"]):
                continue
            child = nodes[child_id]
            assert instances[child_id].get("xy") == f"{child['bbox'][0] - left},{child['bbox'][1] - top}"
            assert (
                instances[child_id].get("size")
                == f"{child['bbox'][2] - child['bbox'][0]},{child['bbox'][3] - child['bbox'][1]}"
            ), child_id


def test_every_leaf_is_inlined_exactly_once(generated, component_tree) -> None:
    leaves = _leaves(component_tree)
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    assert set(found) == set(leaves)
    assert all(len(items) == 1 for items in found.values())


def test_inline_display_objects_are_positioned_relative_to_their_owner(
    generated, component_tree
) -> None:
    """Coordinates are relative to the owning component, not the direct parent."""
    nodes = component_tree["nodes"]
    types = {node_id: node["type"] for node_id, node in nodes.items()}
    parents = generator.parent_map(nodes)
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    for leaf in _leaves(component_tree):
        owner = generator.owner_of(leaf, types, parents)
        owner_bbox = nodes[owner]["bbox"]
        bbox = nodes[leaf]["bbox"]
        expected_xy = f"{bbox[0] - owner_bbox[0]},{bbox[1] - owner_bbox[1]}"
        expected_size = f"{bbox[2] - bbox[0]},{bbox[3] - bbox[1]}"
        element = found[leaf][0]
        assert element.get("xy") == expected_xy, leaf
        assert element.get("size") == expected_size, leaf


def test_display_of_a_tree_without_a_component_root_raises() -> None:
    """The owner contract is the same everywhere: no component root -> raise."""
    tree = {
        "root": ["leaf"],
        "nodes": {"leaf": {"type": "label", "name": "L", "bbox": [0, 0, 4, 4], "children": []}},
    }
    with pytest.raises(ValueError):
        generator.display_elements(tree, {"resources": {}, "usages": []}, {})


def test_screen_block_reports_a_missing_component_without_pretending(tmp_path) -> None:
    """Contract 2: a missing main component is warned about, not faked."""
    from psd2ui.generate.fgui import project as project_module

    tree = {
        "root": ["ghost"],
        "nodes": {"ghost": {"type": "container", "name": "Ghost", "bbox": [0, 0, 4, 4], "children": []}},
    }
    project = project_module.Project(root=tmp_path, name="demo")
    block, warning = generator.screen_block(tree, [], project, tmp_path / "assets" / "demo")
    assert block["id"] == "ghost"
    assert block["name"] == "Ghost"
    assert block["children"] == []
    assert warning is not None and warning["code"] == "missing-screen-component"


def test_a_leaf_below_another_leaf_is_still_inlined_in_its_component_root(tmp_path) -> None:  # noqa: E501
    """The owner rule is general, so a deeper leaf must not be dropped."""
    tree = {
        "root": ["root"],
        "nodes": {
            "root": {
                "type": "container",
                "name": "Root",
                "bbox": [0, 0, 100, 100],
                "children": ["mid"],
            },
            "mid": {
                "type": "label",
                "name": "Mid",
                "bbox": [10, 10, 50, 50],
                "children": ["leaf"],
            },
            "leaf": {"type": "image", "name": "Leaf", "bbox": [20, 20, 40, 40], "children": []},
        },
    }
    slice_record = {"resources": {}, "usages": [{"node": "leaf", "resource": "r1"}]}

    specs = generator.component_specs(tree)
    assert [spec.node_id for spec in specs] == ["root"]
    displays = generator.display_elements(tree, slice_record, {})
    specs = generator.attach_inline(specs, tree, displays)
    # Inlined in tree order: the parent label before the image nested below it.
    assert [item.node_id for item in specs[0].inline] == ["mid", "leaf"]
    placed = {item.node_id: item.element for item in specs[0].inline}
    assert placed["mid"].get("xy") == "10,10"
    assert placed["leaf"].get("xy") == "20,20"

    fgui_package.write_package(tmp_path / "pkg", "demo", specs, [], {"r1": b""}, displays)
    # The tree's entry root is the package's Screen, so it sits at the root.
    root = ET.fromstring((tmp_path / "pkg" / "Root.xml").read_text(encoding="utf-8"))
    items = {item.get("id"): item for item in root.find("displayList")}
    assert set(items) == {"mid", "leaf"}
    assert items["mid"].get("xy") == "10,10"
    assert items["leaf"].get("xy") == "20,20"


def test_a_leaf_that_covers_its_component_follows_its_size(generated, component_tree) -> None:
    """A background must track the component box when an instance is resized.

    The editor's own sample says it plainly: *"Change the width or height of the
    component does not stretch the content by default"*, and every artwork that
    covers the whole box there carries ``<relation target="" sidePair=
    "width-width,height-height"/>``.  Without it a resized instance leaves its
    background at the design-time size -- the component looks broken in the
    editor even though the description is valid.
    """
    nodes = component_tree["nodes"]
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    covered = 0
    for leaf in _leaves(component_tree):
        element = found[leaf][0]
        relations = [
            child
            for child in element
            if child.tag == fgui_schema.SCHEMA.relation_tag
        ]
        assert len(relations) <= 1, leaf
        if not relations:
            continue
        assert relations[0].get(fgui_schema.SCHEMA.relation_target_attr) == ""
        assert (
            relations[0].get(fgui_schema.SCHEMA.relation_side_pair_attr)
            == fgui_schema.SCHEMA.relation_full_side_pair_value
        )
        covered += 1
    assert covered > 0, "no generated artwork covers its component, so the rule is untested"


def test_only_a_leaf_that_covers_its_component_gets_a_relation(generated, component_tree) -> None:
    """A label inset inside a button must keep its insets, not scale with them."""
    nodes = component_tree["nodes"]
    types = {node_id: node["type"] for node_id, node in nodes.items()}
    parents = generator.parent_map(nodes)
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    for leaf in _leaves(component_tree):
        owner = generator.owner_of(leaf, types, parents)
        has_relation = any(
            child.tag == fgui_schema.SCHEMA.relation_tag for child in found[leaf][0]
        )
        assert has_relation is (nodes[leaf]["bbox"] == nodes[owner]["bbox"]), leaf


def test_leaf_labels_carry_the_parsed_text(generated, component_tree) -> None:
    texts = json.loads(
        (generated["out"] / "01-parse" / "text.json").read_text(encoding="utf-8")
    )["layers"]
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    for node_id, record in texts.items():
        assert component_tree["nodes"][node_id]["type"] == "label"
        element = found[node_id][0]
        assert element.tag == "text", node_id
        assert element.get("text") == record["text"]
        assert element.get("fontSize") == str(round(record["font_size"]))
        assert element.get("color") == record["fill_color"].lower()
        assert element.get("font") == record["font"]


def test_leaf_images_reference_their_sliced_resource(generated, slice_record, component_tree) -> None:
    usage = {item["node"]: item["resource"] for item in slice_record["usages"]}
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    for node_id, node in component_tree["nodes"].items():
        if node["type"] != "image":
            continue
        element = found[node_id][0]
        assert element.tag == "image", node_id
        assert element.get("src") == usage[node_id], node_id


# -- T-03: display names for files and objects, node ids for references --------


def test_component_files_are_named_by_display_name(generated, component_tree) -> None:
    package = ET.fromstring((_package_dir(generated) / "package.xml").read_text(encoding="utf-8"))
    entries = {item.get("id"): item for item in package.find("resources").findall("component")}
    assert set(entries) == component_root_ids(component_tree)
    for node_id, entry in entries.items():
        expected = component_tree["nodes"][node_id]["name"] + ".xml"
        assert entry.get("name") == expected, node_id
        directory = _package_dir(generated)
        if expected == "Screen.xml":
            assert (directory / expected).is_file(), node_id
        else:
            assert (directory / "components" / expected).is_file(), node_id


def test_display_objects_use_the_display_name_but_keep_the_node_id(
    generated, component_tree
) -> None:
    nodes = component_tree["nodes"]
    found = inlined_displays(generated["project"], "ugui-demo", component_tree)
    for leaf in _leaves(component_tree):
        assert found[leaf][0].get("id") == leaf
        assert found[leaf][0].get("name") == nodes[leaf]["name"], leaf
    for node_id in component_root_ids(component_tree):
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        instances = {item.get("id"): item for item in display_objects(root) if item.tag == "component"}
        for child_id, instance in instances.items():
            assert instance.get("name") == nodes[child_id]["name"], child_id
            assert instance.get("src") == child_id, child_id

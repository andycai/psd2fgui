"""Button state controllers and gearDisplay wiring (benchmark #1).

A button whose subtree carries ``@state`` layers gets the editor's button
controller (``0,up,1,down,2,over,3,selectedOver``) and one gearDisplay per
state layer, so each picture shows exactly on the pages it is the artwork for.
Missing states fall back the way the official psd2fgui does: every absent state
shows the up artwork, and an absent selectedOver shows the down artwork when a
down artwork exists.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from psd2ui.classify import report
from psd2ui.generate.fgui import generator, package, states


def _button_tree(states_by_node: dict[str, list[str]]) -> dict:
    """One button root with one image child per entry of *states_by_node*."""
    children = list(states_by_node)
    nodes: dict = {
        "btn": {
            "type": "button",
            "name": "Btn",
            "bbox": [0, 0, 120, 60],
            "children": children,
        }
    }
    for index, node_id in enumerate(children):
        node: dict = {
            "type": "image",
            "name": node_id,
            "bbox": [10 * index, 0, 100, 50],
            "children": [],
        }
        if states_by_node[node_id]:
            node["states"] = list(states_by_node[node_id])
        nodes[node_id] = node
    return {"root": ["btn"], "nodes": nodes}


def _built_xml(
    tmp_path, states_by_node: dict[str, list[str]], node_type: str = "button"
) -> ET.Element:
    tree = _button_tree(states_by_node)
    tree["nodes"]["btn"]["type"] = node_type
    usages = [
        {"node": node_id, "resource": node_id}
        for node_id in tree["nodes"]
        if node_id != "btn"
    ]
    slice_record = {"resources": {}, "usages": usages}
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, slice_record, {})
    specs = generator.attach_inline(specs, tree, displays)
    specs = generator.wire_button_states(specs, tree)
    package_dir = tmp_path / "pkg"
    package.write_package(package_dir, "demo", specs, [], {}, displays)
    # This tree's root is the button itself, so it is the package's Screen and
    # is written at the package root.
    return ET.fromstring((package_dir / "Btn.xml").read_text(encoding="utf-8"))


def _by_id(root: ET.Element) -> dict[str, ET.Element]:
    return {item.get("id"): item for item in root.find("displayList")}


def _gear_pages(root: ET.Element, node_id: str) -> str | None:
    gear = _by_id(root)[node_id].find("gearDisplay")
    return None if gear is None else gear.get("pages")


def test_a_button_with_states_gets_the_button_controller(tmp_path) -> None:
    root = _built_xml(
        tmp_path, {"plate": [], "plate_down": ["down"], "hover": ["over"], "sel": ["selected"]}
    )
    controller = root.find("controller")
    assert controller is not None
    assert controller.get("name") == "button"
    assert controller.get("pages") == states.BUTTON_PAGES
    # The controller is written before the displayList, the editor sample order.
    assert list(root)[0] is controller


def test_each_state_layer_displays_exactly_on_its_own_page(tmp_path) -> None:
    root = _built_xml(
        tmp_path, {"plate": [], "plate_down": ["down"], "hover": ["over"], "sel": ["selected"]}
    )
    assert _gear_pages(root, "plate") is None
    assert _gear_pages(root, "plate_down") == "1"
    assert _gear_pages(root, "hover") == "2"
    assert _gear_pages(root, "sel") == "3"


def test_missing_states_fall_back_to_existing_artwork(tmp_path) -> None:
    root = _built_xml(tmp_path, {"plate_up": ["up"], "plate_down": ["down"]})
    # over falls back to up (page 2), selected to down (page 3), and disabled --
    # which nobody drew -- to up again (page 4).
    assert _gear_pages(root, "plate_up") == "0,2,4"
    assert _gear_pages(root, "plate_down") == "1,3"


def test_missing_selected_over_falls_back_to_the_down_artwork(tmp_path) -> None:
    root = _built_xml(tmp_path, {"plate_up": ["up"], "plate_down": ["down"], "hover": ["over"]})
    assert _gear_pages(root, "plate_up") == "0,4"
    assert _gear_pages(root, "plate_down") == "1,3"
    assert _gear_pages(root, "hover") == "2"


def test_a_button_without_states_gets_no_controller(tmp_path) -> None:
    root = _built_xml(tmp_path, {"plate": []})
    assert root.find("controller") is None
    assert _gear_pages(root, "plate") is None


def test_a_toggle_starts_checked_on_its_instance(tmp_path) -> None:
    # The definition says only what kind of button it is; starting out checked
    # is a per-instance default the editor samples and the official psd2fgui
    # both write on the component that instantiates it.
    tree = {
        "root": ["screen"],
        "nodes": {
            "screen": {
                "type": "container",
                "name": "Screen",
                "bbox": [0, 0, 200, 100],
                "children": ["btn"],
            },
            "btn": {
                "type": "toggle",
                "name": "Btn",
                "bbox": [0, 0, 120, 60],
                "children": ["plate"],
            },
            "plate": {"type": "image", "name": "Plate", "bbox": [0, 0, 120, 60], "children": []},
        },
    }
    slice_record = {"resources": {}, "usages": [{"node": "plate", "resource": "r1"}]}
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, slice_record, {})
    specs = generator.attach_inline(specs, tree, displays)
    specs = generator.wire_button_slots(specs, tree, "a1b2c3d4")
    package_dir = tmp_path / "pkg"
    package.write_package(package_dir, "demo", specs, [], {}, displays)
    component = ET.fromstring((package_dir / "components" / "Btn.xml").read_text(encoding="utf-8"))
    extension = component.find("Button")
    assert extension is not None
    assert extension.get("mode") == "Check"
    assert extension.get("checked") is None
    screen = ET.fromstring((package_dir / "Screen.xml").read_text(encoding="utf-8"))
    instance = next(item for item in screen.find("displayList") if item.get("src") == "btn")
    button = instance.find("Button")
    assert button is not None
    assert button.get("checked") == "true"


def test_states_flow_from_layer_names_through_the_tree_to_the_xml(tmp_path) -> None:
    """The whole slice in one pass: names -> classify tree -> description."""
    from tests.classify.conftest import build_ir, derived_tree

    ir = build_ir(
        {"width": 200, "height": 100, "scale": 1},
        {
            "btn": {
                "kind": "group",
                "bbox": [0, 0, 120, 60],
                "children": ["plate", "plate_down"],
                "name": "Btn",
            },
            "plate": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "plate"},
            "plate_down": {"kind": "pixel", "bbox": [0, 0, 100, 50], "name": "plate@down"},
        },
        ["btn"],
    )
    tree = report.tree_payload(derived_tree(ir, "suffix"))
    # The classify side recorded the marker on the tree node; the derived root
    # is the single-rooted screen container the command writes.
    btn_id = next(
        node_id
        for node_id, node in tree["nodes"].items()
        if node_id not in tree["root"] and node["type"] == "button"
    )
    down_id = next(
        node_id for node_id in tree["nodes"] if "down" in tree["nodes"][node_id]["layer"]
    )
    assert tree["nodes"][down_id].get("states") == ["down"]

    slice_record = {
        "resources": {},
        "usages": [{"node": "plate", "resource": "r1"}, {"node": down_id, "resource": "r1"}],
    }
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, slice_record, {})
    specs = generator.attach_inline(specs, tree, displays)
    specs = generator.wire_button_states(specs, tree)
    spec = next(item for item in specs if item.node_id == btn_id)
    assert spec.controller_pages == states.BUTTON_PAGES
    stateful = [inline for inline in spec.inline if inline.element.find("gearDisplay") is not None]
    assert [inline.element.get("id") for inline in stateful] == [down_id]
    # Missing selectedOver falls back to the down artwork, hence page 3 too.
    assert stateful[0].element.find("gearDisplay").get("pages") == "1,3"

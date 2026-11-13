"""Button title and icon slots lifted to the instance (benchmark #3).

A button's ``#slot=title`` text child becomes the editor's ``title`` child
object without text of its own, and an ``#slot=icon`` picture child becomes
the ``icon`` loader; both values ride the instance element as Button
attributes, the shape the official psd2fgui ends with and the editor's own
samples carry.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from psd2ui.generate.fgui import generator, package


def _button_tree():
    return {
        "root": ["screen", "btn"],
        "nodes": {
            "screen": {
                "type": "container",
                "name": "Screen",
                "bbox": [0, 0, 200, 100],
                "children": ["btn"],
            },
            "btn": {
                "type": "button",
                "name": "Btn",
                "bbox": [0, 0, 120, 60],
                "children": ["plate", "label", "mark"],
            },
            "plate": {"type": "image", "name": "Plate", "bbox": [0, 0, 120, 60], "children": []},
            "label": {"type": "label", "name": "Label", "bbox": [10, 10, 100, 20], "children": []},
            "mark": {"type": "image", "name": "Mark", "bbox": [10, 30, 20, 20], "children": []},
        },
    }


def _texts():
    return {"label": {"text": "Hello", "font": "Impact", "font_size": 33.0, "fill_color": "#ffffff"}}


def _built(tmp_path, *, label_slot=None, mark_slot=None):
    tree = _button_tree()
    if label_slot:
        tree["nodes"]["label"]["slot"] = label_slot
    if mark_slot:
        tree["nodes"]["mark"]["slot"] = mark_slot
    slice_record = {
        "resources": {},
        "usages": [
            {"node": "plate", "resource": "r1"},
            {"node": "mark", "resource": "r2"},
        ],
    }
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, slice_record, _texts())
    specs = generator.attach_inline(specs, tree, displays)
    specs = generator.wire_button_slots(specs, tree, "a1b2c3d4")
    package_dir = tmp_path / "pkg"
    package.write_package(package_dir, "demo", specs, [], {}, displays)
    component = ET.fromstring((package_dir / "components" / "Btn.xml").read_text(encoding="utf-8"))
    screen = ET.fromstring((package_dir / "Screen.xml").read_text(encoding="utf-8"))
    return component, screen


def test_a_title_slot_text_is_lifted_to_the_instance(tmp_path) -> None:
    component, screen = _built(tmp_path, label_slot="title")
    by_id = {item.get("id"): item for item in component.find("displayList")}
    # The child object is the editor's title object: renamed, no text of its own.
    assert by_id["label"].get("name") == "title"
    assert by_id["label"].get("text") is None
    # The value rides the instance element inside the parent's displayList.
    instance = next(
        item for item in screen.find("displayList") if item.get("src") == "btn"
    )
    button = instance.find("Button")
    assert button is not None
    assert button.get("title") == "Hello"


def test_an_icon_slot_picture_becomes_the_icon_loader(tmp_path) -> None:
    component, screen = _built(tmp_path, mark_slot="icon")
    by_id = {item.get("id"): item for item in component.find("displayList")}
    mark = by_id["mark"]
    assert mark.tag == "loader"
    assert mark.get("name") == "icon"
    assert mark.get("src") is None
    assert mark.get("url") is None
    instance = next(
        item for item in screen.find("displayList") if item.get("src") == "btn"
    )
    button = instance.find("Button")
    assert button is not None
    assert button.get("icon") == "ui://a1b2c3d4r2"


def test_slots_outside_a_button_are_left_alone(tmp_path) -> None:
    # A slot inside a non-button component has no Button to ride on, so the
    # child keeps its name, its text and its picture shape.
    tree = {
        "root": ["screen", "list"],
        "nodes": {
            "screen": {
                "type": "container",
                "name": "Screen",
                "bbox": [0, 0, 200, 100],
                "children": ["list"],
            },
            "list": {
                "type": "scrollview",
                "name": "List",
                "bbox": [0, 0, 200, 100],
                "children": ["label"],
            },
            "label": {"type": "label", "name": "Label", "bbox": [10, 10, 100, 20], "children": []},
        },
    }
    tree["nodes"]["label"]["slot"] = "title"
    texts = {"label": {"text": "Hello", "font": "Impact", "font_size": 33.0, "fill_color": "#ffffff"}}
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, {"resources": {}, "usages": []}, texts)
    specs = generator.attach_inline(specs, tree, displays)
    specs = generator.wire_button_slots(specs, tree, "a1b2c3d4")
    package_dir = tmp_path / "pkg"
    package.write_package(package_dir, "demo", specs, [], {}, displays)
    component = ET.fromstring((package_dir / "components" / "List.xml").read_text(encoding="utf-8"))
    label = next(item for item in component.find("displayList") if item.get("id") == "label")
    assert label.get("name") == "Label"
    assert label.get("text") == "Hello"
    screen = ET.fromstring((package_dir / "Screen.xml").read_text(encoding="utf-8"))
    instance = next(item for item in screen.find("displayList") if item.get("src") == "list")
    assert instance.find("Button") is None


def test_a_button_without_slots_writes_no_instance_button(tmp_path) -> None:
    component, screen = _built(tmp_path)
    by_id = {item.get("id"): item for item in component.find("displayList")}
    assert by_id["label"].get("name") == "Label"
    assert by_id["label"].get("text") == "Hello"
    assert by_id["mark"].tag == "image"
    instance = next(
        item for item in screen.find("displayList") if item.get("src") == "btn"
    )
    assert instance.find("Button") is None


def test_an_icon_without_a_resource_stays_a_picture(tmp_path) -> None:
    tree = _button_tree()
    tree["nodes"]["mark"]["slot"] = "icon"
    slice_record = {"resources": {}, "usages": [{"node": "plate", "resource": "r1"}]}
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, slice_record, _texts())
    specs = generator.attach_inline(specs, tree, displays)
    specs = generator.wire_button_slots(specs, tree, "a1b2c3d4")
    spec = next(item for item in specs if item.node_id == "btn")
    # Without a sliced bitmap the picture has no display object at all, so the
    # slot can only leave it as it was -- nothing to convert to a loader.
    mark = next((inline for inline in spec.inline if inline.node_id == "mark"), None)
    assert mark is None
    assert spec.instance_icon is None

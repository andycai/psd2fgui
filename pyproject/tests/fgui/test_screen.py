"""T-04: exactly one main-screen component per package (FRD REQ-10, AC-10, design D-5)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from tests.fgui.conftest import component_file, display_objects, read_component


def _package_dir(generated):
    return generated["project"] / "assets" / "ugui-demo"


def _package_entries(generated) -> dict[str, ET.Element]:
    root = ET.fromstring((_package_dir(generated) / "package.xml").read_text(encoding="utf-8"))
    return {item.get("id"): item for item in root.find("resources").findall("component")}


def test_the_package_has_exactly_one_exported_component(generated, component_tree) -> None:
    exported = [item for item in _package_entries(generated).values() if item.get("exported") == "true"]
    assert len(exported) == 1
    assert exported[0].get("id") == component_tree["root"][0]


def test_the_exported_component_is_the_screen_root(generated, component_tree) -> None:
    root_id = component_tree["root"][0]
    root = read_component(generated["project"], "ugui-demo", component_tree, root_id)
    assert root.tag == "component"
    assert component_tree["nodes"][root_id]["name"] == "Screen"


def test_screen_display_list_holds_the_top_level_nodes_in_tree_order(generated, component_tree) -> None:
    root_id = component_tree["root"][0]
    root = read_component(generated["project"], "ugui-demo", component_tree, root_id)
    written = [item.get("id") for item in display_objects(root)]
    assert written == list(component_tree["nodes"][root_id]["children"])


def test_screen_children_omit_a_top_level_image_with_no_bitmap() -> None:
    """A picture the editor cannot draw is left out and reported, not faked.

    The one-to-one correspondence of AC-10 holds for every node that produced a
    display object; a slice-less image is the documented degraded exception and
    is surfaced through the image-without-resource warning.
    """
    from psd2ui.generate.fgui import generator, project as project_module

    tree = {
        "root": ["screen"],
        "nodes": {
            "screen": {
                "type": "container",
                "name": "Screen",
                "bbox": [0, 0, 10, 10],
                "children": ["pic"],
            },
            "pic": {"type": "image", "name": "Pic", "bbox": [0, 0, 4, 4], "children": []},
        },
    }
    slice_record = {"resources": {}, "usages": []}
    specs = generator.component_specs(tree)
    displays = generator.display_elements(tree, slice_record, {})
    specs = generator.attach_inline(specs, tree, displays)
    project = project_module.Project(root=Path("."), name="demo")
    block, warning = generator.screen_block(tree, specs, project, Path("assets/demo"))
    assert warning is None
    assert block["children"] == []
    assert "image-without-resource" in {
        entry["code"] for entry in generator.collect_warnings(tree, slice_record, {})
    }


def test_package_export_names_the_screen_file(generated, component_tree) -> None:
    root_id = component_tree["root"][0]
    expected = component_file(generated["project"], "ugui-demo", component_tree, root_id)
    assert _package_entries(generated)[root_id].get("name") == expected.name
    assert expected.is_file()

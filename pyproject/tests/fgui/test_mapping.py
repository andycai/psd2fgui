"""T-06: component type to editor element mapping (FRD REQ-3, AC-3, design D-3)."""

from __future__ import annotations

from psd2ui.generate.fgui import elements

from tests.fgui.conftest import display_objects, inlined_displays, read_component

#: (design element id, extension written on the component root, overflow value, own display tag)
EXPECTED = {
    "button": ("button", "Button", None, None),
    "toggle": ("toggle_button", "Button", None, None),
    "checkbox": ("toggle_button", "Button", None, None),
    "slider": ("slider", "Slider", None, None),
    "dropdown": ("dropdown", "ComboBox", None, None),
    "scrollview": ("scroll_container", None, "scroll", None),
    "input": ("input", None, None, "text"),
    "label": ("text", None, None, "text"),
    "image": ("image", None, None, "image"),
    "container": ("container", None, None, None),
    # A list scrolls like a scrollview.  Its *display object* is a separate tag
    # and is written by the IR generator only when the design names an item
    # template (`#item`); the element table itself owns no display object.
    "list": ("list", None, "scroll", None),
    # A loader holds a placeholder picture as a child and owns no display object.
    "loader": ("loader", None, None, None),
    # A frame animation is drawn where the design puts it, like a picture.
    "movie": ("movie", None, None, "jta"),
}


def test_the_mapping_table_covers_every_component_type() -> None:
    assert set(EXPECTED) == set(elements.ELEMENTS)


def test_element_id_is_stable_for_every_type() -> None:
    for node_type, (element_id, _, _, _) in EXPECTED.items():
        assert elements.editor_element(node_type).element == element_id


def test_unknown_component_type_is_rejected() -> None:
    try:
        elements.editor_element("hologram")
    except KeyError:
        return
    raise AssertionError("unknown component type must not silently map to a container")


def test_generated_components_match_the_mapping_table(generated, component_tree) -> None:
    """A component root carries the element on its description; a leaf is inlined."""
    inlined = inlined_displays(generated["project"], "ugui-demo", component_tree)
    for node_id, node in component_tree["nodes"].items():
        element_id, extension, overflow, display = EXPECTED[node["type"]]
        assert elements.editor_element(node["type"]).element == element_id, node_id
        if not elements.is_component_root(node["type"]):
            assert inlined[node_id][0].tag == display, node_id
            continue
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        assert root.get("extention") == extension, node_id
        assert root.get("overflow") == overflow, node_id
        if display is None:
            own = [item for item in display_objects(root) if item.get("id") == node_id]
            assert own == [], node_id
        else:
            own = [item for item in display_objects(root) if item.get("id") == node_id]
            assert len(own) == 1 and own[0].tag == display, node_id


def test_the_seven_acceptance_classes_never_degrade_to_a_plain_component(
    generated, component_tree
) -> None:
    """AC-3: these classes must not be written as a generic container."""
    required = ("button", "label", "image", "slider", "dropdown", "scrollview", "checkbox")
    inlined = inlined_displays(generated["project"], "ugui-demo", component_tree)
    seen = set()
    for node_id, node in component_tree["nodes"].items():
        if node["type"] not in required:
            continue
        seen.add(node["type"])
        if not elements.is_component_root(node["type"]):
            assert inlined[node_id][0].tag in ("image", "text"), node_id
            continue
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        assert root.get("extention") is not None or root.get("overflow") is not None or any(
            item.tag in ("image", "text") for item in display_objects(root)
        ), node_id
    assert seen == set(required)


def test_checkable_types_use_the_checked_button_mode(generated, component_tree) -> None:
    for node_id, node in component_tree["nodes"].items():
        if node["type"] not in ("toggle", "checkbox"):
            continue
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        buttons = root.findall("Button")
        assert len(buttons) == 1, node_id
        assert buttons[0].get("mode") == "Check", node_id


def test_input_field_is_an_empty_input_text_and_draws_on_top(generated, component_tree) -> None:
    for node_id, node in component_tree["nodes"].items():
        if node["type"] != "input":
            continue
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        items = display_objects(root)
        own = [item for item in items if item.get("id") == node_id]
        assert len(own) == 1, node_id
        field = own[0]
        assert field.tag == "text", node_id
        assert field.get("input") == "true", node_id
        # The placeholder label stays an object of its own; the field must not
        # repeat it, and must be written after its children so it is not hidden.
        assert field.get("text") == "", node_id
        assert items[-1] is field, node_id
        assert field.get("font"), node_id


def test_image_node_without_a_bitmap_degrades_loudly() -> None:
    """A missing slice must be reported, not abort the run, and not be silent."""
    from psd2ui.generate.fgui import generator, package

    tree = {
        "root": ["root"],
        "nodes": {
            "root": {
                "type": "container",
                "name": "Root",
                "bbox": [0, 0, 8, 8],
                "children": ["n000000"],
            },
            "n000000": {"type": "image", "name": "Pic", "bbox": [0, 0, 4, 4], "children": []},
        },
    }
    empty_slice = {"resources": {}, "usages": []}
    # The leaf owns no description of its own; the container root does.
    assert [spec.node_id for spec in generator.component_specs(tree)] == ["root"]

    assert generator.display_elements(tree, empty_slice, {}) == {"root": None, "n000000": None}
    warnings = generator.collect_warnings(tree, empty_slice, {})
    assert [entry["code"] for entry in warnings] == ["image-without-resource"]
    assert "written without a display object" in warnings[0]["detail"]

    # The builder still produces a component element for a leaf spec; the
    # granularity rule is what decides whether that spec is ever written.
    spec = package.ComponentSpec("n000000", "image", (4, 4))
    assert package.component_element(spec, None, [], elements.editor_element("image")) is not None


def test_plain_container_keeps_no_element_semantics(generated, component_tree) -> None:
    for node_id, node in component_tree["nodes"].items():
        if node["type"] != "container":
            continue
        root = read_component(generated["project"], "ugui-demo", component_tree, node_id)
        assert root.get("extention") is None, node_id
        assert root.get("overflow") is None, node_id


def test_report_records_the_mapping_for_every_component_root(generated, component_tree) -> None:
    """The report lists component-root descriptions only; leaves are inlined."""
    from tests.fgui.conftest import component_root_ids

    reported = {entry["node"]: entry for entry in generated["report"]["components"]}
    assert set(reported) == component_root_ids(component_tree)
    for node_id in component_root_ids(component_tree):
        node = component_tree["nodes"][node_id]
        element_id, extension, _, _ = EXPECTED[node["type"]]
        assert reported[node_id]["type"] == node["type"]
        assert reported[node_id]["element"] == element_id
        assert reported[node_id]["extension"] == extension

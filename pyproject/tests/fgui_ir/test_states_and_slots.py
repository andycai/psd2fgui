"""7c: button states and slots on the IR path.

A button's states are artwork layers in the PSD and a controller plus
``gearDisplay`` in the editor; its slots are ``#slot=title``/``#slot=icon``
placeholders whose values belong on the instance.  Both are declared by the IR, so
these tests pin that the generator reads them rather than ignoring them.

The fixtures are synthetic on purpose: the library's 330 real components each
carry one picture and no state layers (measured), so a real-corpus test would
assert nothing.  The mechanism is what this slice delivers; the corpus is the
artist's work.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from psd2ui.generate.fgui import package, schema, states
from psd2ui.generate.fgui_ir import generator, wire


def read_xml(path: Path) -> ET.Element:
    """Parse a description this test's own generator wrote in this process."""
    return ET.fromstring(path.read_text(encoding="utf-8"))  # noqa: S314 - local, generated here


# --- the shared rule --------------------------------------------------------


def test_the_page_mapping_is_the_editors_not_the_marker_tables_order():
    """selected is the editor's selectedOver page, which is page 3, not 4."""
    assert states.STATE_PAGES == {"up": 0, "down": 1, "over": 2, "selected": 3, "disabled": 4}
    assert states.BUTTON_PAGES == "0,up,1,down,2,over,3,selectedOver,4,disabled"


#: Every state the marker language can name, so no fallback applies.
EVERY_STATE = {"up", "down", "over", "selected", "disabled"}


def test_artwork_for_one_state_shows_on_that_page_only():
    """With every state covered, an artwork answers for exactly its own page."""
    assert states.gear_pages(["down"], EVERY_STATE) == "1"
    assert states.gear_pages(["up"], EVERY_STATE) == "0"
    assert states.gear_pages(["up", "down"], EVERY_STATE) == "0,1"
    assert states.gear_pages(["disabled"], EVERY_STATE) == "4"


def test_the_disabled_artwork_is_gated_off_every_other_page():
    """Measured defect: an ungated @disabled plate covered the button.

    A state with no page produced no gearDisplay at all, and the editor then
    draws that artwork on *every* page -- so an opaque disabled plate sat on top
    of the button in all four states.  It has a page of its own now, and showing
    it in the state that is not disabled is what the fallback must not do.
    """
    # The up plate stands in for the three states nobody drew, and stops at 3:
    # page 4 belongs to the disabled artwork, which exists here.
    assert states.gear_pages(["up"], {"up", "disabled"}) == "0,1,2,3"


def test_a_state_the_component_lacks_falls_back_to_the_up_artwork():
    """The official psd2fgui rule: no hover picture shows the up picture.

    The fallback is per *state the component has no artwork for*, not per
    artwork, so the up artwork answers for every other page when it is the only
    one.
    """
    assert states.gear_pages(["up"], {"up"}) == "0,1,2,3,4"


def test_a_missing_selected_falls_back_to_down_when_a_down_artwork_exists():
    """selectedOver shows the pressed artwork, which is what a player expects."""
    assert states.gear_pages(["up", "down"], {"up", "down"}) == "0,1,2,3,4"
    # The down artwork answers for selectedOver only; disabled falls back to the
    # up artwork, which this component does not draw as a down plate.
    assert states.gear_pages(["down"], {"up", "down"}) == "1,3"


def test_a_stateless_artwork_gets_no_gear():
    assert states.gear_pages([], {"up", "down"}) is None


def test_states_present_is_the_union_of_the_artworks():
    assert states.states_present([("up",), ("down", "over")]) == {"up", "down", "over"}


# --- a synthetic IR with a stateful button ----------------------------------


def _stateful_ir(*, with_slots: bool = False) -> dict:
    """One screen holding a button component whose artwork carries states.

    Shaped exactly as ``uiir`` writes it: the component in ``components``, its
    leaves in ``elements``, and the ``@state`` markers in the ``states`` block
    keyed by element key.
    """
    children = ["e_plate_up", "e_plate_down"]
    elements = {
        "e_plate_up": {"kind": "image", "uid": "u:up", "bbox": [0, 0, 100, 40]},
        "e_plate_down": {"kind": "image", "uid": "u:down", "bbox": [0, 0, 100, 40]},
    }
    state_block = {
        "e_plate_up": {"states": ["up"]},
        "e_plate_down": {"states": ["down"]},
    }
    usages = [
        {"node": "u:up", "resource": "r000001", "target_bbox": [0, 0, 100, 40], "stretch_mode": "simple"},
        {"node": "u:down", "resource": "r000002", "target_bbox": [0, 0, 100, 40], "stretch_mode": "simple"},
    ]
    if with_slots:
        children += ["e_label", "e_icon"]
        elements["e_label"] = {
            "kind": "text",
            "uid": "u:label",
            "bbox": [10, 10, 60, 30],
            "slot": "title",
            "text": {
                "text": "购买",
                "font": "Impact",
                "font_size": 14.0,
                "fill_color": "#FFFFFF",
            },
        }
        elements["e_icon"] = {"kind": "image", "uid": "u:icon", "bbox": [2, 2, 20, 20], "slot": "icon"}
        usages.append(
            {"node": "u:icon", "resource": "r000003", "target_bbox": [2, 2, 20, 20], "stretch_mode": "simple"}
        )
    return {
        "schema": "psd2ui.uiir/1",
        "screens": {"Demo": {"package": "Demo", "root": "c_root"}},
        "components": {
            "c_root": {"kind": "screen", "size": [200, 100], "children": ["e_btn"]},
            "e_btn": {"kind": "component", "role": "btn", "bbox": [10, 10, 110, 50], "children": children},
        },
        "elements": elements,
        "references": {},
        "states": state_block,
        "assets": {
            "resources": {
                "r000001": {"file": "psd2ui-assets/r000001.png", "size": [100, 40], "stretchable": False},
                "r000002": {"file": "psd2ui-assets/r000002.png", "size": [100, 40], "stretchable": False},
                "r000003": {"file": "psd2ui-assets/r000003.png", "size": [18, 18], "stretchable": False},
            },
            "usages": usages,
            "fonts": {},
        },
        "documents": [
            {
                "doc_key": "Demo",
                "size": [200, 100],
                "nodes": {
                    "u:up": {"name": "@up", "uid": "u:up"},
                    "u:down": {"name": "@down", "uid": "u:down"},
                    "u:label": {"name": "label #slot=title", "uid": "u:label"},
                    "u:icon": {"name": "icon #slot=icon", "uid": "u:icon"},
                },
            }
        ],
    }


def _specs(ir: dict):
    join = {usage["node"]: usage["resource"] for usage in ir["assets"]["usages"]}
    specs, gaps, skipped, renamed = generator.component_specs(ir, join=join, package_name="Demo")
    return specs, gaps, skipped, renamed


# --- states -----------------------------------------------------------------


def test_a_stateful_button_gets_a_controller_and_one_gear_per_artwork():
    ir = _stateful_ir()
    specs, _, _, _ = _specs(ir)

    wired, notes = wire.wire_states(specs, ir)

    button = next(spec for spec in wired if spec.node_type == "button")
    assert notes == []
    assert button.controller_pages == states.BUTTON_PAGES
    gears = {
        inline.node_id: [
            child.get("pages") for child in inline.element if child.tag == schema.SCHEMA.gear_display_tag
        ]
        for inline in button.inline
    }
    assert gears["plate_up"] or gears["plate_down"], gears
    by_uid = {
        generator._id(key): gears.get(generator._id(key), [])
        for key in ("e_plate_up", "e_plate_down")
    }
    # The component covers up and down only, so over falls back to the up
    # artwork (page 2) and selected falls back to the down artwork (page 3);
    # nobody drew the disabled state, so page 4 falls back to up as well.
    assert by_uid["plate_up"] == ["0,2,4"]
    assert by_uid["plate_down"] == ["1,3"]


def test_a_button_with_no_state_artwork_keeps_its_plain_description_and_is_noted():
    """The note must not claim the design declared states that went missing.

    Nothing in the IR says which states a component *should* have, so a state-less
    button cannot be distinguished from one whose states nobody drew.  The earlier
    wording ("按钮声明了状态，但没有任何状态美术") said the opposite of what the
    branch knows, and read as a generator dropping artwork.
    """
    ir = _stateful_ir()
    ir["states"] = {}
    specs, _, _, _ = _specs(ir)

    wired, notes = wire.wire_states(specs, ir)

    button = next(spec for spec in wired if spec.node_type == "button")
    assert button.controller_pages is None
    assert notes and "没有任何状态美术" in notes[0]["note"]
    assert "声明了状态" not in notes[0]["note"]


def test_a_toggle_is_wired_like_a_button():
    """Both map to the button extension, so both carry the state controller."""
    ir = _stateful_ir()
    ir["components"]["e_btn"]["role"] = "toggle"
    specs, _, _, _ = _specs(ir)

    wired, _ = wire.wire_states(specs, ir)

    toggle = next(spec for spec in wired if spec.node_type == "toggle")
    assert toggle.controller_pages == states.BUTTON_PAGES


def test_a_container_is_left_alone():
    ir = _stateful_ir()
    specs, _, _, _ = _specs(ir)

    wired, _ = wire.wire_states(specs, ir)

    root = next(spec for spec in wired if spec.exported)
    assert root.controller_pages is None


# --- slots ------------------------------------------------------------------


def test_a_title_slot_moves_its_text_onto_the_instance():
    ir = _stateful_ir(with_slots=True)
    specs, _, _, _ = _specs(ir)

    wired, notes = wire.wire_slots(specs, ir, "pkg1234")

    button = next(spec for spec in wired if spec.node_type == "button")
    assert button.instance_title == "购买"
    assert notes == []
    label = next(
        inline for inline in button.inline
        if inline.element.tag == schema.SCHEMA.display_text_tag
        and inline.element.get("name") == schema.SCHEMA.display_title_name_value
    )
    # The value lives on the instance; the child object carries no text of its own.
    assert label.element.get(schema.SCHEMA.text_value_attr) is None


def test_an_icon_slot_becomes_a_loader_carrying_the_package_url():
    ir = _stateful_ir(with_slots=True)
    specs, _, _, _ = _specs(ir)

    wired, _ = wire.wire_slots(specs, ir, "pkg1234")

    button = next(spec for spec in wired if spec.node_type == "button")
    assert button.instance_icon == "ui://pkg1234r000003"
    loader = next(
        inline for inline in button.inline
        if inline.element.tag == schema.SCHEMA.display_loader_tag
    )
    assert loader.element.get(schema.SCHEMA.display_name_attr) == schema.SCHEMA.display_icon_name_value
    assert loader.element.get(schema.SCHEMA.display_src_attr) is None


def test_a_checkable_button_starts_checked_on_its_instances():
    ir = _stateful_ir()
    ir["components"]["e_btn"]["role"] = "toggle"
    specs, _, _, _ = _specs(ir)

    wired, _ = wire.wire_slots(specs, ir, "pkg")

    toggle = next(spec for spec in wired if spec.node_type == "toggle")
    assert toggle.instance_checked is True


def test_a_slot_outside_a_button_is_left_as_it_was_and_noted():
    """A `#slot` on a non-button is an instruction with nowhere to land.

    Leaving it as it was is right -- there is no instance attribute to lift it
    to -- but doing so silently made the marker look ignored.  The docstring
    promised "noted" while the code returned before looking, so both now agree
    and this test holds them to it.

    The spec is built directly rather than through ``component_specs``: what is
    under test is ``wire_slots``'s own branch, and a container produced by the
    generator would make this depend on how that module groups children.
    """
    ir = _stateful_ir(with_slots=True)
    container = package.ComponentSpec(
        node_id="c_container",
        node_type="container",
        size=(200, 100),
        inline=(
            package.InlineDisplay(
                node_id="slot_title",
                element=ET.Element(schema.SCHEMA.display_text_tag),
            ),
            package.InlineDisplay(
                node_id="slot_icon",
                element=ET.Element(schema.SCHEMA.display_image_tag),
            ),
        ),
    )
    ir["elements"] = {
        "e_slot_title": {"kind": "text", "slot": "title"},
        "e_slot_icon": {"kind": "image", "slot": "icon"},
    }
    # `_id` strips the `e_` prefix, so these keys resolve to the inline ids below.

    wired, notes = wire.wire_slots([container], ir, "pkg")

    assert wired[0].instance_title is None
    assert wired[0].instance_icon is None
    assert sorted(note["node"] for note in notes) == ["slot_icon", "slot_title"]
    assert all("不是按钮族" in note["note"] for note in notes)


def test_an_unfilled_slot_is_reported_rather_than_raised():
    """An empty slot shows the component's own artwork -- a legitimate design."""
    ir = _stateful_ir(with_slots=True)
    ir["references"] = {
        "r_inst": {
            "component": "e_btn",
            "component_id": "btn_common_1",
            "unfilled_slots": ["icon"],
            "bbox": [10, 10, 110, 50],
            "uid": "so:1",
        }
    }

    report = wire.unfilled_slot_report(ir)

    assert report == [
        {"node": "r_inst", "component": "btn_common_1", "unfilled": ["icon"]}
    ]


# --- end to end through a real PSD -----------------------------------------
#
# The synthetic IRs above pin the wiring; this one pins that the markers reach it.
# A PSD is the only place the marker language is actually parsed, so a test that
# stopped at a hand-built IR would not notice the two halves disagreeing about
# what ``#btn`` or ``@up`` mean.


def _stateful_button_psd(tmp_path: Path) -> Path:
    """A screen whose button carries two state artworks, written as a real PSD."""
    from PIL import Image
    from psd_tools import PSDImage
    from psd_tools.api.layers import Group, PixelLayer

    psd = PSDImage.frompil(Image.new("RGBA", (200, 100), (0, 0, 0, 0)))
    root = Group.new(psd, "WindowDemo #screen")
    button = Group.new(root, "buy #btn")
    for name, colour in (("@up", (200, 30, 30, 255)), ("@down", (80, 10, 10, 255))):
        PixelLayer.frompil(Image.new("RGBA", (100, 40), colour), button, name)
    path = tmp_path / "art" / "screens" / "WindowDemo.psd"
    path.parent.mkdir(parents=True, exist_ok=True)
    psd.save(path)
    return path


def test_a_real_psd_with_state_artwork_reaches_the_package(tmp_path):
    """#btn makes a button; @up/@down become pages 0 and 1 on its gears."""
    from psd2ui.uiir import assets as asset_slice
    from psd2ui.uiir import build

    psd = _stateful_button_psd(tmp_path)
    result = build.build(psd, project_root=tmp_path)
    result.payload["assets"] = asset_slice.slice_document(result.documents[0], tmp_path / "run")
    build.write(result, tmp_path / "run")

    report = generator.generate(tmp_path / "run", tmp_path / "fgui")

    types = {entry["type"] for entry in report["components"]}
    assert "button" in types, types
    # A report entry records its file relative to the *project* root, not to the
    # package directory.  Joining it onto the package directory doubles the path
    # and reads a file that was never written.
    button = next(entry for entry in report["components"] if entry["type"] == "button")
    xml = read_xml(tmp_path / "fgui" / button["file"])
    gears = [
        child.get("pages")
        for child in xml.iter()
        if child.tag == schema.SCHEMA.gear_display_tag
    ]
    assert gears, "the button has no gearDisplay despite having state artwork"
    controllers = [
        item for item in xml.iter() if item.tag == schema.SCHEMA.controller_tag
    ]
    assert controllers, "the button has no controller despite having state artwork"


# --- instance overrides (`#override=<slot>`) --------------------------------


def _ir_with_overrides() -> dict:
    """One button placed twice, each placement overriding a different slot.

    The IR writes ``references[].overrides`` for the ``#override=title`` /
    ``#override=icon`` layers the panel adds beside an instance (plan v2 §6.5), and
    the whole point of an override is that it is a property of *this* placement:
    the component's description is shared, so a value stored there would show on
    every instance of it.
    """
    ir = _stateful_ir(with_slots=True)
    ir["components"]["c_root"]["children"] = ["r_buy", "r_cancel"]
    ir["components"]["c_btn"] = ir["components"].pop("e_btn")
    ir["components"]["c_btn"]["package"] = "Demo"
    ir["elements"]["e_label"]["slot"] = "title"
    ir["elements"]["e_icon"]["slot"] = "icon"
    ir["references"] = {
        "r_buy": {
            "component": "c_btn",
            "uid": "u:btn",
            "instance": "u:buy",
            "bbox": [10, 10, 110, 50],
            "visible": True,
            "package": "Demo",
            "overrides": {"title": "购买", "icon": {"asset": "u:swap"}},
        },
        "r_cancel": {
            "component": "c_btn",
            "uid": "u:btn",
            "instance": "u:cancel",
            "bbox": [10, 60, 110, 100],
            "visible": True,
            "package": "Demo",
            "overrides": {"title": "取消"},
        },
    }
    ir["elements"]["e_swap"] = {"kind": "image", "uid": "u:swap", "bbox": [12, 12, 30, 30]}
    ir["assets"]["resources"]["r000009"] = {
        "file": "psd2ui-assets/r000009.png",
        "size": [18, 18],
        "stretchable": False,
    }
    ir["assets"]["usages"].append(
        {"node": "u:swap", "resource": "r000009", "target_bbox": [12, 12, 30, 30], "stretch_mode": "simple"}
    )
    ir["documents"][0]["nodes"].update(
        {
            "u:btn": {"name": "主按钮", "uid": "u:btn"},
            "u:buy": {"name": "购买按钮", "uid": "u:buy", "smart_object": {"uid": "u:btn"}},
            "u:cancel": {"name": "取消按钮", "uid": "u:cancel", "smart_object": {"uid": "u:btn"}},
            "u:swap": {"name": "换图 #override=icon", "uid": "u:swap"},
        }
    )
    return ir


def _wire_slots(ir):
    specs, _, _, _ = _specs(ir)
    return wire.wire_slots(specs, ir, "pkg1234")


def test_an_override_replaces_the_caption_on_that_instance_only():
    """Two placements of one button show two captions; a shared field cannot."""
    ir = _ir_with_overrides()

    wired, notes = _wire_slots(ir)

    root = next(spec for spec in wired if spec.exported)
    assert [child.title for child in root.children] == ["购买", "取消"]
    assert notes == []


def test_an_icon_override_becomes_the_instances_own_url():
    ir = _ir_with_overrides()

    wired, _ = _wire_slots(ir)

    root = next(spec for spec in wired if spec.exported)
    icons = [child.icon for child in root.children]
    assert icons == ["ui://pkg1234r000009", None], icons


def test_an_override_with_no_sliced_picture_is_noted_rather_than_written(tmp_path):
    """An `#override=icon` whose layer was not sliced has no URL to carry."""
    ir = _ir_with_overrides()
    ir["assets"]["usages"] = [
        usage for usage in ir["assets"]["usages"] if usage["node"] != "u:swap"
    ]

    wired, notes = _wire_slots(ir)

    root = next(spec for spec in wired if spec.exported)
    assert [child.icon for child in root.children] == [None, None]
    assert any("override" in note["note"] for note in notes), notes


def test_the_written_instance_carries_its_override_and_the_picture_is_packed(tmp_path):
    """The value has to reach the editor's instance element, not just the spec.

    And an icon override names a picture on the instance rather than on any
    display object, so the same collection that packs a slot's icon has to see
    it -- measured before: `defaultItem`-style URLs resolved while the picture sat
    in no package, and the instance drew nothing.
    """
    from psd2ui.generate.fgui import project

    ir = _ir_with_overrides()
    specs, _, _, _ = _specs(ir)
    specs, notes = wire.wire_slots(specs, ir, project.identifier("Demo", project.PACKAGE_ID_LENGTH))

    join = {usage["node"]: usage["resource"] for usage in ir["assets"]["usages"]}
    generated = generator._package_resources(specs, project.identifier("Demo", project.PACKAGE_ID_LENGTH))
    resources = [
        package.ResourceSpec(resource_id=key, size=tuple(record["size"]))
        for key, record in sorted(ir["assets"]["resources"].items())
        if key in generated
    ]
    package.write_package(
        tmp_path / "Demo",
        "Demo",
        specs,
        resources,
        {resource.resource_id: b"png-" + resource.resource_id.encode() for resource in resources},
        {inline.node_id: inline.element for spec in specs for inline in spec.inline},
    )

    root_spec = next(spec for spec in specs if spec.exported)
    written = (
        tmp_path / "Demo" / (root_spec.name + ".xml")
        if root_spec.at_root
        else tmp_path / "Demo" / "components" / (root_spec.name + ".xml")
    )
    screen = read_xml(written)
    display = screen.find(schema.SCHEMA.display_list_tag)
    assert display is not None
    buttons = [child for child in display if child.tag == schema.SCHEMA.display_component_tag]
    assert len(buttons) == 2, [child.get("name") for child in buttons]
    first = buttons[0].find(schema.SCHEMA.extension_button_tag)
    assert first is not None
    assert first.get(schema.SCHEMA.extension_button_title_attr) == "购买"
    assert first.get(schema.SCHEMA.extension_button_icon_attr) == (
        "ui://" + project.identifier("Demo", project.PACKAGE_ID_LENGTH) + join["u:swap"]
    )
    # The instance that overrides only the caption keeps the component's own
    # icon: an override replaces one slot and leaves the others as declared.
    second = buttons[1].find(schema.SCHEMA.extension_button_tag)
    assert second is not None
    assert second.get(schema.SCHEMA.extension_button_title_attr) == "取消"
    assert second.get(schema.SCHEMA.extension_button_icon_attr) == (
        "ui://" + project.identifier("Demo", project.PACKAGE_ID_LENGTH) + "r000003"
    )

    declared = read_xml(tmp_path / "Demo" / "package.xml")
    ids = {item.get("id") for item in declared.iter() if item.tag == "image"}
    assert join["u:swap"] in ids, ids


def test_an_override_naming_a_slot_the_editor_lacks_is_noted_not_dropped():
    """Only the button extension has `title`/`icon`; anything else has no landing。

    静默忽略会让美术以为标记生效了 —— 标记词表对未知 code 立的就是这条规矩。
    """
    ir = _ir_with_overrides()
    ir["references"]["r_buy"]["overrides"] = {"summary": "副标题"}

    wired, notes = _wire_slots(ir)

    root = next(spec for spec in wired if spec.exported)
    # The second placement keeps its own valid override; only the unknown name
    # is refused, and it is named so the artist can find it.
    assert [child.title for child in root.children] == [None, "取消"]
    assert any("#override=summary" in note["note"] for note in notes), notes

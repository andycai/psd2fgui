"""7b: the IR-driven FairyGUI generator.

The generator reads ``uiir.json`` plus the asset slice the same run produced and
writes one package per screen.  These tests pin what makes it usable rather than
merely present: the displayList is complete (nothing silently dropped), geometry
is relative to the owning component, ids and file names are shapes the editor
accepts, and a rerun of the same input writes the same bytes.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from psd2ui.generate.fgui import elements, package, schema
from psd2ui.generate.fgui_ir import generator, mapping, naming
from psd2ui.uiir import assets as asset_slice
from psd2ui.uiir import build

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_PSD = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


# --- a run whose IR carries an asset slice -----------------------------------


@pytest.fixture(scope="module")
def ir_with_assets(tmp_path_factory) -> Path:
    """Build one IR with assets into a scratch directory, once per module.

    Built rather than committed: the slice is derived data, and a fixture that
    carried it would let the generator and the slicer drift apart while both
    tests stayed green.
    """
    out = tmp_path_factory.mktemp("ir-run")
    result = build.build(DEMO_PSD, project_root=REPO_ROOT)
    result.payload["assets"] = asset_slice.slice_document(result.documents[0], out)
    build.write(result, out)
    return out


@pytest.fixture(scope="module")
def generated(ir_with_assets, tmp_path_factory) -> dict:
    base = tmp_path_factory.mktemp("fgui-ir")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(base)
        report = generator.generate(ir_with_assets, "fguiproject")
    return {"project": base / "fguiproject", "report": report, "out": ir_with_assets}


def read_xml(path: Path) -> ET.Element:
    """Parse a description this test's own generator just wrote in this process.

    The input is not untrusted: it never leaves the test, so the entity-expansion
    hazard S314 guards against has no attacker here.  Reading it back is the point
    -- the assertion is about the shape the generator produced.
    """
    return ET.fromstring(path.read_text(encoding="utf-8"))  # noqa: S314 - local, generated here


# --- mapping: the IR's vocabulary on the element table ----------------------


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ({"kind": "image"}, "image"),
        ({"kind": "text", "text": {"text": "x"}}, "label"),
        ({"kind": "group"}, "container"),
        ({"kind": "screen"}, "container"),
        ({"kind": "component", "role": "btn"}, "button"),
        ({"kind": "component", "role": "toggle"}, "toggle"),
        ({"kind": "component", "role": "scroll"}, "scrollview"),
        ({"kind": "component", "role": "input"}, "input"),
        ({"kind": "component", "role": "combo"}, "dropdown"),
        ({"kind": "component", "role": "slider"}, "slider"),
        ({"kind": "component", "role": "movie"}, "movie"),
    ],
)
def test_an_ir_node_maps_onto_the_existing_element_table(record, expected):
    """No second element table: the mapping lands on names the table already has."""
    mapped = mapping.map_node(record)

    assert mapped.ok
    assert mapped.type_name == expected
    assert mapped.type_name in mapping.elements.ELEMENTS


@pytest.mark.parametrize("record", [{"kind": "shape"}, {"kind": "component", "role": "hologram"}])
def test_an_unmappable_node_is_refused_with_a_reason(record):
    """The element table has no entry, so inventing one would write bad XML.

    ``shape`` is unmapped unless this run sliced it into a picture; a role the
    editor has no element for is unmapped outright.  ``movie`` used to be the
    second case and is not any more -- it has an element and a writer now.
    """
    mapped = mapping.map_node(record)

    assert not mapped.ok
    assert mapped.reason


# --- the displayList is complete --------------------------------------------


def test_every_element_with_a_picture_or_text_reaches_the_package(generated):
    """A group is structure; its leaves still belong in the owner's displayList.

    Measured before the fix: descending stopped at the group, so the sample's
    下拉选项 group made four nodes vanish from the package.
    """
    ir = json.loads((generated["out"] / "uiir.json").read_text(encoding="utf-8"))
    report = generated["report"]
    gap_nodes = {entry["node"] for entry in report["gaps"]}

    expected = {
        key
        for key, record in (ir["elements"] or {}).items()
        if record.get("kind") in {"image", "text"} and key not in gap_nodes
    }

    root = next(iter((ir["screens"] or {}).values()))["root"]
    root_file = next(
        entry["file"] for entry in report["components"] if entry["node"] == root
    )
    display_list = read_xml(generated["project"] / root_file).find(
        schema.SCHEMA.display_list_tag
    )
    assert display_list is not None
    written = {item.get("id") for item in display_list if item.get("id")}

    missing = sorted(key for key in expected if generator._id(key) not in written)
    assert missing == [], f"inlined elements missing from the displayList: {missing}"


def test_a_node_the_table_cannot_express_is_reported_not_dropped(generated):
    """A silently missing control is found by a player, not by a build."""
    ir = json.loads((generated["out"] / "uiir.json").read_text(encoding="utf-8"))
    shapes = {key for key, record in ir["elements"].items() if record.get("kind") == "shape"}

    reported = {entry["node"] for entry in generated["report"]["gaps"]}

    assert shapes <= reported


def test_every_reported_gap_names_a_reason(generated):
    for entry in generated["report"]["gaps"]:
        assert entry["reason"], entry


# --- geometry ---------------------------------------------------------------


def test_positions_are_relative_to_the_owning_component(generated):
    """An absolute box written as a relative one would move every nested leaf."""
    report = generated["report"]
    for entry in report["components"]:
        xml = read_xml(generated["project"] / entry["file"])
        for item in xml.iter():
            xy = item.get(schema.SCHEMA.display_xy_attr)
            if xy is None:
                continue
            left, top = (int(value) for value in xy.split(","))
            # A relative offset is never negative beyond the owner's own frame.
            assert left >= -entry["size"][0]
            assert top >= -entry["size"][1]


def test_the_root_component_is_the_document_canvas(generated):
    ir = json.loads((generated["out"] / "uiir.json").read_text(encoding="utf-8"))
    document_size = ir["documents"][0]["size"]
    report = generated["report"]

    assert report["design_size"] == document_size
    root = next(iter((ir["screens"] or {}).values()))["root"]
    root_entry = next(entry for entry in report["components"] if entry["node"] == root)
    assert root_entry["size"] == document_size
    assert root_entry["id"] == generator._id(root)


# --- shapes the editor accepts ----------------------------------------------


def test_every_editor_id_is_alphanumeric(generated):
    """The recorded editor project contains no underscore in any id."""
    package_dir = generated["project"] / "assets" / generated["report"]["package"]
    for path in sorted(package_dir.glob("*.xml")):
        for item in read_xml(path).iter():
            for attribute in ("id", "src"):
                value = item.get(attribute)
                if value is None:
                    continue
                assert value.isalnum(), f"{path.name}: {attribute}={value!r}"


def test_a_chinese_layer_name_becomes_an_ascii_file_name(generated):
    """Transliteration is what makes the fallback to an item id unnecessary.

    Before naming existed a Chinese layer name could not be a file name, so the
    description was called after its hash; now every name is ASCII, and a reader
    of the file list sees what the artist drew.
    """
    assert generated["report"]["renamed_components"] == []
    for entry in generated["report"]["components"]:
        assert Path(entry["file"]).name.removesuffix(".xml").isascii(), entry


def test_every_package_writes_its_id_constants(generated):
    """The constants are the stable handle; a name is free to change."""
    package = generated["report"]["packages"][0]["package"]
    ids_file = generated["project"] / "assets" / package / f"{naming.class_name(package)}Ids.cs"

    assert ids_file.is_file()
    assert ids_file.relative_to(generated["project"]).as_posix() in generated["report"]["files"]
    source = ids_file.read_text(encoding="utf-8")
    for entry in generated["report"]["components"]:
        assert f'"{entry["id"]}"' in source, entry
    # Every constant carries a distinct id, and no name is written twice.
    constants = [line.strip() for line in source.splitlines() if "public const" in line]
    assert len(constants) == len(set(constants))


def test_package_xml_lists_every_component_and_resource(generated):
    package_dir = generated["project"] / "assets" / generated["report"]["package"]
    root = read_xml(package_dir / "package.xml")
    listed = {
        (item.get("id"), item.get("name"))
        for item in root.iter()
        if item.tag in {"component", "image"} and item.get("id")
    }

    for entry in generated["report"]["components"]:
        # The package lists the editor id, not the IR key: they answer different
        # questions and the report carries both.
        assert (entry["id"], Path(entry["file"]).name) in listed, entry
    for entry in generated["report"]["resources"]:
        assert (entry["resource"], Path(entry["file"]).name) in listed, entry


def _ir_with_one_instance() -> dict:
    """A minimal IR whose screen holds one instance of another component.

    Built by hand rather than taken from a PSD: demo.psd has no smart objects, and
    the case under test is exactly "a reference to another component", which needs
    one.  The shape mirrors what ``uiir`` writes.
    """
    return {
        "schema": "psd2ui.uiir/1",
        "screens": {"Demo": {"package": "Demo", "root": "c_root"}},
        "components": {
            "c_root": {"kind": "screen", "size": [100, 100], "children": ["r_child"], "uid": "u:root"},
            "c_child": {"kind": "component", "role": "btn", "children": [], "uid": "u:child"},
        },
        "elements": {},
        "references": {
            "r_child": {
                "component": "c_child",
                "uid": "u:ref",
                "bbox": [10, 20, 30, 40],
                "visible": True,
            }
        },
        "states": {},
        "assets": {
            "resources": {},
            "usages": [],
            "fonts": {},
        },
        "documents": [
            {
                "doc_key": "Demo",
                "size": [100, 100],
                "nodes": {
                    "u:ref": {"name": "buy", "uid": "u:ref", "smart_object": {"uid": "so:1"}},
                },
            }
        ],
    }


def test_a_reference_becomes_an_instance_of_its_target_component():
    """``src`` must name the target component, not the reference itself.

    Naming the reference would write a component element pointing at a
    description that was never created.
    """
    ir = _ir_with_one_instance()

    specs, gaps, skipped, renamed = generator.component_specs(ir, join={}, package_name="Demo")

    assert not gaps and not skipped and not renamed
    root = next(spec for spec in specs if spec.exported)
    assert [child.node_id for child in root.children] == [generator._id("c_child")]
    assert (root.children[0].xy, root.children[0].size) == ((10, 20), (20, 20))
    assert root.children[0].name == "buy"


def test_a_component_reached_only_through_an_instance_still_gets_a_description():
    """A smart-object component carries no bbox; its instance supplies the size."""
    ir = _ir_with_one_instance()

    specs, _, skipped, _ = generator.component_specs(ir, join={}, package_name="Demo")

    child = next(spec for spec in specs if spec.node_id == generator._id("c_child"))
    assert child.size == (20, 20)
    assert skipped == []


def _ir_with_two_instances(first: str, second: str) -> dict:
    """One screen placing two instances of the same smart-object component.

    Built by hand: the case is "one definition, two placements", and the layer
    names are the only thing that tells the two placements apart in the editor.
    """
    ir = _ir_with_one_instance()
    ir["components"]["c_root"]["children"] = ["r_first", "r_second"]
    ir["references"] = {
        "r_first": {
            "component": "c_child",
            "uid": "so:1",
            "instance": "u:first",
            "bbox": [10, 20, 30, 40],
            "visible": True,
        },
        "r_second": {
            "component": "c_child",
            "uid": "so:1",
            "instance": "u:second",
            "bbox": [10, 60, 30, 80],
            "visible": True,
        },
    }
    ir["documents"][0]["nodes"] = {
        "u:first": {"name": first, "uid": "u:first", "smart_object": {"uid": "so:1"}},
        "u:second": {"name": second, "uid": "u:second", "smart_object": {"uid": "so:1"}},
    }
    return ir


def test_each_instance_is_named_after_its_own_layer():
    """Two placements of one component are two controls, so they need two names.

    Measured before the fix: the reference recorded the definition's uid only, so
    ``name_of`` fell back to the first instance's layer and both placements were
    written as ``name="卡片副本"`` -- a lookup by name then hit either of them.
    """
    ir = _ir_with_two_instances("卡片", "卡片副本")

    specs, gaps, _, _ = generator.component_specs(ir, join={}, package_name="Demo")

    assert not gaps
    root = next(spec for spec in specs if spec.exported)
    # Transliterated, not the Chinese layer name: a child name has to be ASCII in
    # the editor, and both placements keep their own reading of the layer.
    assert [child.name for child in root.children] == ["ka_pian", "ka_pian_fu_ben"]


def test_two_instances_with_one_layer_name_are_disambiguated_and_reported():
    """Copy-paste leaves both layers named the same; a rename has to be visible.

    The editor requires a child name to be unique inside one displayList, and a
    silent rename would leave the artist looking for a control whose name they
    never typed.
    """
    ir = _ir_with_two_instances("卡片", "卡片")

    specs, _, _, _ = generator.component_specs(ir, join={}, package_name="Demo")
    named, renames = generator.disambiguate_instance_names(specs)

    root = next(spec for spec in named if spec.exported)
    assert [child.name for child in root.children] == ["ka_pian", "ka_pian2"]
    assert [entry["to"] for entry in renames] == ["ka_pian2"]
    assert renames[0]["from"] == "ka_pian"
    assert renames[0]["reason"]


# --- the displayList is what the player draws, in order ---------------------


def _ir_with_mixed_children() -> dict:
    """A screen holding a leaf, then an instance, then another leaf.

    The two collections the generator fills -- component instances and inlined
    leaves -- are written by separate loops, so a screen whose document order
    interleaves them is the case that exposes a concatenation.
    """
    ir = _ir_with_one_instance()
    ir["elements"] = {
        "e_below": {
            "kind": "text",
            "uid": "u:below",
            "bbox": [0, 80, 40, 90],
            "text": {
            "text": "b",
            "font": "Arial",
            "font_size": 12,
            "fill_color": "#ffffff",
        },
        },
        "e_above": {
            "kind": "text",
            "uid": "u:above",
            "bbox": [0, 0, 40, 10],
            "text": {
            "text": "a",
            "font": "Arial",
            "font_size": 12,
            "fill_color": "#ffffff",
        },
        },
    }
    ir["components"]["c_root"]["children"] = ["e_above", "r_child", "e_below"]
    ir["documents"][0]["nodes"].update(
        {
            "u:above": {"name": "a", "uid": "u:above"},
            "u:below": {"name": "b", "uid": "u:below"},
        }
    )
    return ir


# --- a `#list` group is a scrolling component, not the editor's `<list>` -----
#
# The decision is pinned here because it was invisible: the generator's docstring
# said list support was missing, which reads as a gap somebody should fill, and
# this module is where the answer lives.


def _ir_with_list_children() -> dict:
    """A screen whose one ``#list`` group holds two rows.

    Built by hand: ``demo.psd`` has no ``#list`` layer, and the case under test
    is the mapping decision itself, not anything about one document.
    """
    ir = _ir_with_one_instance()
    ir["elements"] = {
        "e_row1": {"kind": "image", "uid": "u:row1", "bbox": [0, 0, 300, 56]},
        "e_row2": {"kind": "image", "uid": "u:row2", "bbox": [0, 66, 300, 122]},
    }
    ir["components"] = {
        "c_root": {
            "kind": "screen",
            "size": [300, 122],
            "children": ["c_list"],
            "uid": "u:root",
        },
        "c_list": {
            "kind": "group",
            "role": "list",
            "size": [300, 122],
            "children": ["e_row1", "e_row2"],
            "uid": "u:list",
        },
    }
    ir["references"] = {}
    ir["documents"][0]["nodes"].update(
        {
            "u:row1": {"name": "row1", "uid": "u:row1"},
            "u:row2": {"name": "row2", "uid": "u:row2"},
        }
    )
    return ir


def test_a_list_group_is_a_scrolling_component_and_not_a_list_element(tmp_path):
    """The editor has a `<list>` element; a `#list` group is deliberately not one.

    Evidence for why (recorded from the editor's own project, FairyGUI-Unity-
    Examples): every one of its 25 ``<list>`` elements carries ``defaultItem``,
    a ``ui://`` url of an item-template *component* -- in the samples a button
    with a child loader named ``icon``, because that is what
    ``<item icon="ui://..."/>`` overrides.  A design's ``#list`` group contains
    no such template component, and synthesising one would put an item template
    into the product that the artist never drew.

    So the group becomes a scrolling component and its rows stay ordinary
    children -- and it is *mapped*, not reported as a gap, because a gap reads as
    "unsupported" and would invite the invention above.
    """
    ir = _ir_with_list_children()
    specs, gaps, _, _ = generator.component_specs(ir, join={}, package_name="Demo")

    list_spec = next(spec for spec in specs if spec.node_type == "list")

    assert elements.editor_element(list_spec.node_type).scroll is True
    assert not [gap for gap in gaps if gap.get("node") == list_spec.node_id]

    package.write_package(tmp_path / "Demo", "Demo", specs, [], {}, {})
    written = read_xml(tmp_path / "Demo" / "components" / f"{list_spec.name}.xml")

    # The scrolling container is the component root, and no `<list>` element is
    # invented anywhere in the description.
    assert written.tag == "component"
    assert written.get("overflow") == "scroll"
    assert [element for element in written.iter() if element.tag == "list"] == []


def _written_display_list(ir: dict, tmp_path) -> list[ET.Element]:
    """Write the package this IR describes and return its screen's items."""
    specs, _, _, _ = generator.component_specs(ir, join={}, package_name="Demo")
    package.write_package(tmp_path / "Demo", "Demo", specs, [], {}, {})
    screen = next(path for path in (tmp_path / "Demo").glob("*.xml") if path.name != "package.xml")
    display_list = read_xml(screen).find(schema.SCHEMA.display_list_tag)
    assert display_list is not None
    return list(display_list)


def test_a_display_list_keeps_the_document_order_of_leaves_and_instances(tmp_path):
    """Measured before the fix: every instance came first, background included."""
    items = _written_display_list(_ir_with_mixed_children(), tmp_path)

    assert [item.get("id") for item in items] == ["above", "child", "below"]


def test_two_instances_of_one_component_get_their_own_display_ids(tmp_path):
    """``id`` names this placement; ``src`` names the component being placed.

    Measured before the fix: both instances carried the target's id, and an
    editor displayList cannot hold two items with one id.
    """
    ir = _ir_with_one_instance()
    ir["references"]["r_second"] = {
        "component": "c_child",
        "uid": "u:ref",
        "bbox": [10, 60, 30, 80],
        "visible": True,
    }
    ir["components"]["c_root"]["children"] = ["r_child", "r_second"]

    items = _written_display_list(ir, tmp_path)

    assert [item.get("id") for item in items] == ["child", "second"]
    assert {item.get("src") for item in items} == {"child"}


# --- a hidden group hides what it holds -------------------------------------
#
# A plain group owns no display object, so `_place` descends into it and writes
# its children into the owning component.  The group's own `visible` used to be
# dropped on the way down: every child was written as visible, and a block the
# artist hid in the document was drawn in the product.


def _ir_with_a_group_holding_a_caption(*, group_visible: bool) -> dict:
    """A screen whose one plain group holds one caption.

    A caption rather than a picture: ``_written_display_list`` writes the package
    with ``join={}``, and a picture with no joined resource is a gap rather than a
    display object.  The rule under test is the group's visibility, so the leaf
    kind does not matter.
    """
    ir = _ir_with_one_instance()
    ir["elements"] = {
        "e_caption": {
            "kind": "text",
            "uid": "u:caption",
            "bbox": [0, 0, 40, 20],
            "text": {
                "text": "caption",
                "font": "Arial",
                "font_size": 12,
                "fill_color": "#ffffff",
            },
        },
        "g_block": {
            "kind": "group",
            "uid": "u:block",
            "bbox": [0, 0, 40, 20],
            "visible": group_visible,
            "children": ["e_caption"],
        },
    }
    ir["components"] = {
        "c_root": {
            "kind": "screen",
            "size": [400, 300],
            "children": ["g_block"],
            "uid": "u:root",
        },
    }
    ir["references"] = {}
    ir["documents"][0]["nodes"].update(
        {
            "u:caption": {"name": "caption", "uid": "u:caption"},
            "u:block": {"name": "block", "uid": "u:block"},
        }
    )
    return ir


def test_a_hidden_group_hides_the_caption_inside_it(tmp_path):
    """Measured on a hidden plain group: its children were written visible."""
    items = _written_display_list(_ir_with_a_group_holding_a_caption(group_visible=False), tmp_path)

    assert [item.tag for item in items] == [schema.SCHEMA.display_text_tag]
    assert items[0].get(schema.SCHEMA.display_visible_attr) == (
        schema.SCHEMA.display_visible_false_value
    )


def test_a_visible_group_writes_no_visible_attribute(tmp_path):
    """The fix must not start writing `visible="true"` everywhere."""
    items = _written_display_list(_ir_with_a_group_holding_a_caption(group_visible=True), tmp_path)

    assert items[0].get(schema.SCHEMA.display_visible_attr) is None


def _ir_with_a_group_holding_a_list(*, group_visible: bool) -> dict:
    """A screen whose one plain group holds a `#list` with a `#item` template.

    The list is written as an editor `<list>` display object rather than as a
    component of its own, which is the third way `_place` can emit something.
    """
    ir = _ir_with_a_group_holding_a_caption(group_visible=group_visible)
    ir["elements"]["e_row"] = {
        "kind": "component",
        "uid": "u:row",
        "bbox": [0, 0, 100, 40],
        "component": True,
        "list_item": True,
    }
    ir["elements"]["g_list"] = {
        "kind": "component",
        "uid": "u:list",
        "bbox": [0, 0, 100, 40],
        "role": "list",
        "visible": True,
        "children": ["e_row"],
    }
    ir["elements"]["g_block"]["children"] = ["g_list"]
    ir["documents"][0]["nodes"].update(
        {
            "u:row": {"name": "row", "uid": "u:row"},
            "u:list": {"name": "list", "uid": "u:list"},
        }
    )
    return ir


def test_a_list_inside_a_hidden_group_is_written_hidden(tmp_path):
    """Measured: the `<list>` branch of `_place` dropped the group's visibility."""
    items = _written_display_list(_ir_with_a_group_holding_a_list(group_visible=False), tmp_path)

    lists = [item for item in items if item.tag == schema.SCHEMA.display_list_object_tag]
    assert [item.get(schema.SCHEMA.display_visible_attr) for item in lists] == (
        [schema.SCHEMA.display_visible_false_value] * len(lists)
    )
    assert lists, "the list was not written at all"



# --- determinism ------------------------------------------------------------


def test_a_rerun_into_the_same_project_writes_the_same_bytes(generated, tmp_path, monkeypatch):
    project_dir = generated["project"]
    before = {
        path.relative_to(project_dir): path.read_bytes()
        for path in sorted(project_dir.rglob("*"))
        if path.is_file()
    }

    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(project_dir.parent)
        second = generator.generate(generated["out"], project_dir.name)

    after = {
        path.relative_to(project_dir): path.read_bytes()
        for path in sorted(project_dir.rglob("*"))
        if path.is_file()
    }

    assert second == generated["report"]
    assert after == before


# --- what it refuses --------------------------------------------------------


def test_a_run_that_names_no_picture_is_exportable(tmp_path):
    """A document of nothing but type layers names no resource at all.

    Measured before the fix: such a run was refused with "carries no asset
    slice", which made a whole class of documents unexportable even though
    every description it writes is drawable.
    """
    result = build.build(DEMO_PSD, project_root=REPO_ROOT)
    result.payload["assets"] = {"resources": {}, "usages": [], "fonts": {}}
    build.write(result, tmp_path)

    report = generator.generate(tmp_path, tmp_path / "fgui")

    assert report["resources"] == []


def test_a_picture_the_run_names_but_did_not_write_is_refused(tmp_path):
    """What still has to hold: every named resource is on disk."""
    result = build.build(DEMO_PSD, project_root=REPO_ROOT)
    payload = result.payload["assets"]
    payload["resources"] = {
        "r0000001": {"file": "images/r0000001.png", "size": [4, 4]},
    }
    build.write(result, tmp_path)

    with pytest.raises(ValueError, match="rerun `psd2ui uiir --assets`"):
        generator.generate(tmp_path, tmp_path / "fgui")


def test_generating_from_a_run_without_an_ir_is_refused(tmp_path):
    with pytest.raises(ValueError, match="uiir.json"):
        generator.generate(tmp_path, tmp_path / "fgui")


def test_the_command_reads_the_ir_and_nothing_else(tmp_path):
    """`psd2ui uiir` then `psd2ui fgui` is the pair; there is no engine to pick.

    The second engine was retired with the v1 chain, so the flag that used to
    choose between them is gone: a caller cannot ask for an output that no code
    can produce any more.
    """
    from psd2ui.cli import build_parser

    args = build_parser().parse_args(["fgui", "--out", "x", "--project", "y"])

    assert not hasattr(args, "engine")
    with pytest.raises(SystemExit):
        build_parser().parse_args(["fgui", "--out", "x", "--project", "y", "--engine", "legacy"])


def test_the_screen_canvas_prefers_the_root_component_over_the_project_design():
    """config.design is the project target (1920x1080), not this document's size."""
    ir = {
        "components": {"c_root": {"kind": "screen", "size": [720, 1440]}},
        "documents": [{"size": [800, 600]}],
    }
    index = generator._Index(ir)

    assert generator.screen_canvas(ir, index, "c_root") == (720, 1440)


def test_the_screen_canvas_falls_back_to_the_document_size():
    ir = {
        "components": {"c_root": {"kind": "screen"}},
        "documents": [{"size": [800, 600]}],
    }
    index = generator._Index(ir)

    assert generator.screen_canvas(ir, index, "c_root") == (800, 600)


def test_a_component_without_any_size_is_refused_rather_than_guessed():
    ir = {"components": {"c_root": {"kind": "screen"}}, "documents": [{}]}
    index = generator._Index(ir)

    with pytest.raises(ValueError, match="no canvas"):
        generator.screen_canvas(ir, index, "c_root")


# --- the control gap, stated rather than assumed ----------------------------
#
# The zero-naming plan drops v1's suffix vocabulary, so a control is a component
# only when the artist marked it (#btn/#toggle/...) or when a smart object defines
# it.  demo.psd uses v1 suffixes (.btn/.sv/.tg), which the IR deliberately does
# not read, so the IR path emits one flat screen component for it -- measured: 1
# component against the legacy classifier's 13.  That is the intended behaviour
# of this path, not a defect, and it is recorded here so the difference between
# the two engines is a known fact rather than a surprise during acceptance.


def test_a_layer_whose_only_type_evidence_is_a_v1_suffix_is_not_a_control():
    ir = {
        "screens": {"Demo": {"package": "Demo", "root": "c_root"}},
        "components": {"c_root": {"kind": "screen", "size": [10, 10], "children": ["e_btn"]}},
        "elements": {
            "e_btn": {
                "kind": "image",
                "uid": "u:btn",
                "bbox": [0, 0, 10, 10],
            }
        },
        "references": {},
        "assets": {"resources": {}, "usages": [], "fonts": {}},
        "documents": [{"doc_key": "Demo", "size": [10, 10], "nodes": {
            "u:btn": {"name": "BlueBt.btn", "uid": "u:btn"}
        }}],
    }

    specs, _, _, _ = generator.component_specs(ir, join={"u:btn": "r000001"}, package_name="Demo")

    # One component (the screen); the button is an inlined picture, not a button.
    assert [spec.node_type for spec in specs] == ["container"]


def test_an_explicit_role_marker_makes_a_control_component():
    """The zero-naming path: a marker, not a suffix, decides the control type."""
    ir = {
        "screens": {"Demo": {"package": "Demo", "root": "c_root"}},
        "components": {
            "c_root": {"kind": "screen", "size": [10, 10], "children": ["e_btn"]},
            "e_btn": {"kind": "component", "role": "btn", "bbox": [0, 0, 10, 10]},
        },
        "elements": {},
        "references": {},
        "assets": {"resources": {}, "usages": [], "fonts": {}},
        "documents": [{"doc_key": "Demo", "size": [10, 10], "nodes": {}}],
    }

    specs, gaps, _, _ = generator.component_specs(ir, join={}, package_name="Demo")

    types = sorted(spec.node_type for spec in specs)
    assert types == ["button", "container"], gaps


def test_a_component_body_draws_its_picture_at_its_own_origin(tmp_path, monkeypatch):
    """The definition is reached through instances, not through the screen walk.

    Without its own origin the body wrote its picture at the canvas position of
    the instance that defined it (measured: xy="572,31" in a 256x83 component).
    """
    ir = {
        "schema": "psd2ui.uiir/1",
        "project": {"canvas": [400, 200], "design": [1920, 1080]},
        "screens": {"Wnd": {"package": "Wnd", "root": "c_screen", "rung": "canvas"}},
        "packages": {"Wnd": {"name": "Wnd", "kind": "screen"}},
        "components": {
            "c_screen": {
                "kind": "screen",
                "uid": "doc:canvas",
                "package": "Wnd",
                "size": [400, 200],
                "children": ["r_inst"],
            },
            "c_def": {
                "kind": "component",
                "uid": "so:1",
                "package": "Wnd",
                "bbox": [100, 50, 180, 90],
                "content_hash": "h",
                "source": "psd/x.psd",
                "children": ["e_art"],
            },
        },
        "elements": {
            "e_art": {
                "kind": "image",
                "uid": "doc:layer:1",
                "package": "Wnd",
                "bbox": [100, 50, 180, 90],
                "visible": True,
            }
        },
        "references": {
            "r_inst": {
                "component": "c_def",
                "uid": "so:1",
                "package": "Wnd",
                "bbox": [100, 50, 180, 90],
                "visible": True,
                "overrides": {},
            }
        },
        "states": {},
        "assets": {
            "fonts": {},
            "resources": {"r1": {"file": "r1.png", "size": [80, 40]}},
            "usages": [{"node": "doc:layer:1", "resource": "r1"}],
        },
        "documents": [
            {
                "source": "psd/x.psd",
                "sha256": "0" * 64,
                "nodes": {"doc:layer:1": {"name": "button", "smart_object": {"uid": "so:1"}}},
            }
        ],
    }
    out = tmp_path / "run"
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(ir), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    generator.generate(out, "fguiproject")

    components = tmp_path / "fguiproject" / "assets" / "Wnd" / "components"
    written = sorted(components.glob("*.xml"))
    assert written, "the definition must be described"
    display = read_xml(written[0]).find("displayList")
    assert display is not None and len(display) == 1
    picture = display[0]
    assert picture.get("src") == "r1"
    assert picture.get("xy") == "0,0"
    assert picture.get("size") == "80,40"


def _ir_with_a_marked_group(*, marked: bool) -> dict:
    """A screen holding one group; ``marked`` makes it an advanced group."""
    ir = _ir_with_a_group_holding_a_caption(group_visible=True)
    if marked:
        ir["elements"]["g_block"]["group"] = True
    return ir


def test_a_group_marker_writes_an_advanced_group_around_its_members(tmp_path):
    """The editor keeps an advanced group in the product; a plain one is structure.

    Measured on the official sample (UIProject/assets/Basics/Main.xml): members
    are siblings carrying ``group="n23"``, and ``<group id name xy size
    advanced="true"/>`` sits after them in the same displayList.
    """
    items = _written_display_list(_ir_with_a_marked_group(marked=True), tmp_path)

    assert [item.tag for item in items] == [
        schema.SCHEMA.display_text_tag,
        schema.SCHEMA.display_group_tag,
    ]
    caption, group = items
    assert caption.get(schema.SCHEMA.display_group_attr) == group.get(schema.SCHEMA.display_id_attr)
    assert group.get(schema.SCHEMA.display_group_advanced_attr) == (
        schema.SCHEMA.display_group_advanced_value
    )
    # Named by the same walk as every other node, so the kind's prefix leads.
    assert group.get(schema.SCHEMA.display_name_attr) == "group_block"


def test_an_unmarked_group_still_writes_no_group_element(tmp_path):
    """One marker opts in; it must not become the default for every group."""
    items = _written_display_list(_ir_with_a_marked_group(marked=False), tmp_path)

    assert [item.tag for item in items] == [schema.SCHEMA.display_text_tag]
    assert items[0].get(schema.SCHEMA.display_group_attr) is None


def _ir_with_two_marked_groups() -> dict:
    """A marked group holding another marked group holding one caption."""
    ir = _ir_with_a_marked_group(marked=True)
    ir["elements"]["g_outer"] = {
        "kind": "group",
        "uid": "u:outer",
        "bbox": [0, 0, 80, 60],
        "visible": True,
        "group": True,
        "children": ["g_block"],
    }
    ir["components"]["c_root"]["children"] = ["g_outer"]
    ir["documents"][0]["nodes"]["u:outer"] = {"name": "outer", "uid": "u:outer"}
    return ir


def test_a_marked_group_inside_another_links_to_it(tmp_path):
    """Nesting keeps one handle on the whole block, not two independent ones.

    The runtime chains the link: every display object reads a group index in
    ``GObject.Setup_AfterAdd`` (``GObject.cs:1984``, and ``GGroup`` calls that
    base first), and ``internalVisible`` is ``_internalVisible && (group == null
    || group.internalVisible)``.  So an inner group that names the outer one is
    hidden, moved and faded with it.  Measured: none of the sample project's 27
    groups is nested, so this shape comes from the runtime, not from the editor
    project -- see the note on the ``#group`` rule in docs/psd-spec.md §2.4.16.
    """
    items = _written_display_list(_ir_with_two_marked_groups(), tmp_path)

    groups = {item.get(schema.SCHEMA.display_id_attr): item for item in items}
    caption, inner = items[0], next(
        item
        for item in items
        if item.get(schema.SCHEMA.display_name_attr) == "group_block"
    )
    assert caption.get(schema.SCHEMA.display_group_attr) == inner.get(
        schema.SCHEMA.display_id_attr
    )
    assert inner.get(schema.SCHEMA.display_group_attr) == groups["outer"].get(
        schema.SCHEMA.display_id_attr
    )
    assert groups["outer"].get(schema.SCHEMA.display_group_attr) is None

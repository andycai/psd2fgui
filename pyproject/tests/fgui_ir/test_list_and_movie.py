"""`#list` with an `#item` template, and `#movie` as a `.jta`.

Two things the design states and the editor expresses differently:

* a **list** is a display object that names an item-template component
  (``defaultItem``), and each row is an ``<item>`` overriding that template's
  ``title``/``icon``.  A ``#list`` group therefore becomes an inline ``<list>``
  inside its owner, and its ``#item`` child becomes the described component;
* a **frame animation** is a ``<jta>`` display object plus a ``<movieclip>``
  resource holding a ``.jta`` file, which packs the frames' pictures itself.

The fixtures are synthetic because the recorded sample PSD carries neither
construct yet; the mechanism is what this slice delivers.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from psd2ui.generate.fgui import jta, package, schema
from psd2ui.generate.fgui_ir import generator


def read_xml(path: Path) -> ET.Element:
    return ET.fromstring(path.read_text(encoding="utf-8"))  # noqa: S314 - written here


# --- fixtures ---------------------------------------------------------------


def _base_ir() -> dict:
    """A screen holding one group, plus whatever the caller puts under it."""
    return {
        "schema": "psd2ui.uiir/1",
        "screens": {"Demo": {"package": "Demo", "root": "c_root"}},
        "components": {
            "c_root": {
                "kind": "screen",
                "size": [400, 300],
                "children": [],
                "uid": "u:root",
            }
        },
        "elements": {},
        "references": {},
        "states": {},
        "assets": {"resources": {}, "usages": [], "fonts": {}},
        "documents": [{"doc_key": "Demo", "size": [400, 300], "nodes": {}}],
    }


def _picture(ir: dict, key: str, bbox: list[int], resource: str) -> None:
    """One sliced picture: the IR element plus the asset record and usage."""
    ir["elements"][key] = {"kind": "image", "uid": "u:" + key, "bbox": bbox}
    ir["assets"]["resources"][resource] = {
        "file": f"psd2ui-assets/{resource}.png",
        "size": [bbox[2] - bbox[0], bbox[3] - bbox[1]],
    }
    ir["assets"]["usages"].append({"node": "u:" + key, "resource": resource})
    ir["documents"][0]["nodes"]["u:" + key] = {"name": key, "uid": "u:" + key}


def _list_ir(*, template: bool = True) -> dict:
    """A `#list` group with two rows, optionally naming one row's group as `#item`."""
    ir = _base_ir()
    ir["components"]["c_list"] = {
        "kind": "component",
        "role": "list",
        "bbox": [10, 10, 310, 130],
        "children": ["e_row1", "e_row2"],
        "uid": "u:list",
    }
    ir["components"]["c_root"]["children"] = ["c_list"]
    if template:
        # The template is a child of the list that is *not* one of the rows, and
        # the two rows are what the list shows.
        ir["components"]["c_list"]["children"] = ["c_item", "e_row1", "e_row2"]
        ir["components"]["c_item"] = {
            "kind": "component",
            "component": True,
            "list_item": True,
            "bbox": [10, 10, 310, 70],
            "children": ["e_slot_icon"],
            "uid": "u:item",
        }
        _picture(ir, "e_slot_icon", [14, 14, 54, 54], "r_icon")
        ir["elements"]["e_slot_icon"]["slot"] = "icon"
    _picture(ir, "e_row1", [10, 10, 310, 70], "r_row1")
    _picture(ir, "e_row2", [10, 70, 310, 130], "r_row2")
    return ir


def _movie_ir(*, frames: int = 2) -> dict:
    ir = _base_ir()
    children = [f"e_frame{index}" for index in range(frames)]
    ir["elements"]["e_movie"] = {
        "kind": "component",
        "role": "movie",
        "bbox": [20, 20, 140, 140],
        "children": children,
        "uid": "u:movie",
    }
    ir["components"]["c_root"]["children"] = ["e_movie"]
    for index in range(frames):
        _picture(
            ir,
            f"e_frame{index}",
            [20 + index * 120, 20, 140 + index * 120, 140],
            f"r_frame{index}",
        )
    return ir


def _write(ir: dict, tmp_path: Path) -> dict:
    specs, gaps, skipped, renamed = generator.component_specs(
        ir,
        join={usage["node"]: usage["resource"] for usage in ir["assets"]["usages"]},
        package_name="Demo",
        root_key="c_root",
        root_name=package.SCREEN_COMPONENT_NAME,
        interface=True,
    )
    images = {key: b"\x89PNG-fake-" + key.encode() for key in ir["assets"]["resources"]}
    join = {usage["node"]: usage["resource"] for usage in ir["assets"]["usages"]}
    index = generator._Index(ir)
    clips = generator._movie_clips(index, "Demo", join=join, images=images, gaps=gaps)
    # The resources actually drawn: the same rule the generator uses, so a picture
    # a row names is packed exactly when the writer knows about it.
    described = generator._package_resources(specs, package_id())
    resources = [
        package.ResourceSpec(resource_id=key, size=tuple(record["size"]))
        for key, record in sorted(ir["assets"]["resources"].items())
        if key in described
    ]
    package.write_package(
        tmp_path / "Demo",
        "Demo",
        specs,
        resources,
        {resource.resource_id: images[resource.resource_id] for resource in resources},
        {inline.node_id: inline.element for spec in specs for inline in spec.inline},
        clips,
    )
    return {"specs": specs, "gaps": gaps, "clips": clips, "dir": tmp_path / "Demo"}


# --- the list ---------------------------------------------------------------


def test_a_list_with_an_item_template_becomes_an_editor_list(tmp_path):
    written = _write(_list_ir(), tmp_path)
    root = read_xml(written["dir"] / "Screen.xml")

    lists = [item for item in root.iter() if item.tag == "list"]
    assert len(lists) == 1
    assert lists[0].get("overflow") == "scroll"
    # defaultItem names the template component: ui://<package id><item id>.
    assert lists[0].get("defaultItem") == "ui://" + package_id() + editor_id("c_item")

    items = lists[0].findall("item")
    assert len(items) == 2
    assert items[0].get("icon") == "ui://" + package_id() + "r_row1"
    assert items[1].get("icon") == "ui://" + package_id() + "r_row2"


def test_the_item_template_is_described_as_a_button(tmp_path):
    """`<item icon>` overrides the template's child named `icon`, so it is a button."""
    written = _write(_list_ir(), tmp_path)

    template = next(spec for spec in written["specs"] if spec.node_id == editor_id("c_item"))
    assert template.node_type == "button"
    assert (written["dir"] / "components" / (editor_id("c_item") + ".xml")).is_file()


def test_the_list_itself_gets_no_component_description(tmp_path):
    """A `<list>` is a display object; describing it too would nest an empty box."""
    written = _write(_list_ir(), tmp_path)

    assert not [spec for spec in written["specs"] if spec.node_id == editor_id("c_list")]
    assert not (written["dir"] / "components" / (editor_id("c_list") + ".xml")).exists()


def test_a_list_without_a_template_keeps_the_scrolling_component_it_had(tmp_path):
    """The old shape, unchanged: a document that names no item template."""
    written = _write(_list_ir(template=False), tmp_path)

    assert [spec.node_id for spec in written["specs"] if spec.node_type == "list"] == [editor_id("c_list")]
    root = read_xml(written["dir"] / "components" / (editor_id("c_list") + ".xml"))
    assert root.get("overflow") == "scroll"
    assert [item for item in root.iter() if item.tag == "list"] == []


def test_two_item_templates_are_reported_and_the_list_stays_a_component(tmp_path):
    """Two templates leave `defaultItem` to a draw, so neither is promised."""
    ir = _list_ir()
    ir["components"]["c_item2"] = dict(ir["components"]["c_item"])
    ir["components"]["c_item2"]["uid"] = "u:item2"
    ir["components"]["c_list"]["children"].append("c_item2")

    written = _write(ir, tmp_path)

    assert [spec.node_id for spec in written["specs"] if spec.node_type == "list"] == [editor_id("c_list")]
    assert any("#item" in gap["reason"] for gap in written["gaps"])


def test_every_picture_a_list_row_names_is_packed_into_its_package(tmp_path):
    """A row's icon is a `ui://` URL on the `<item>`, not a `src` on a display object.

    Measured before the fix on art/screens/uiir_fgui_demo.psd: `defaultItem` resolved, so
    the product looked assembled, while neither row's picture was in
    `package.xml` -- every row drew nothing.
    """
    written = _write(_list_ir(), tmp_path)

    described = read_xml(written["dir"] / "package.xml")
    packed = {entry.get("id") for entry in described.iter() if entry.get("id")}
    lists = [item for item in read_xml(written["dir"] / "Screen.xml").iter() if item.tag == "list"]

    for item in lists[0].findall("item"):
        icon = item.get("icon")
        if icon is None:
            continue
        assert icon[5 + len(package_id()) :] in packed, icon


# --- the frame animation ----------------------------------------------------


def test_a_movie_becomes_a_jta_display_object_backed_by_a_movieclip(tmp_path):
    written = _write(_movie_ir(), tmp_path)

    root = read_xml(written["dir"] / "Screen.xml")
    displays = [item for item in root.iter() if item.tag == schema.SCHEMA.display_movie_tag]
    assert len(displays) == 1
    assert displays[0].get("src") == editor_id("e_movie")

    descriptions = read_xml(written["dir"] / "package.xml")
    movies = [item for item in descriptions.iter() if item.tag == "movieclip"]
    assert len(movies) == 1
    assert movies[0].get("id") == editor_id("e_movie")
    assert movies[0].get("name") == editor_id("e_movie") + ".jta"
    assert (written["dir"] / "images" / (editor_id("e_movie") + ".jta")).is_file()


def test_the_written_jta_parses_back_into_the_frames_the_design_has(tmp_path):
    """Read back by this test's own walk of the format, not by the writer."""
    written = _write(_movie_ir(frames=3), tmp_path)
    payload = (written["dir"] / "images" / (editor_id("e_movie") + ".jta")).read_bytes()

    parsed = parse_jta(payload)

    assert parsed["mark"] == "yytou"
    assert parsed["version"] == 102
    assert parsed["bounds"] == (120, 120)
    # Each frame sits where its layer does, relative to the movie's own origin.
    assert [frame[1:5] for frame in parsed["frames"]] == [
        (0, 0, 120, 120),
        (120, 0, 120, 120),
        (240, 0, 120, 120),
    ]
    assert [frame[5] for frame in parsed["frames"]] == [0, 1, 2]
    assert len(parsed["textures"]) == 3


def test_a_movie_layer_with_no_picture_is_reported_rather_than_dropped(tmp_path):
    ir = _movie_ir()
    ir["assets"]["usages"] = [
        usage for usage in ir["assets"]["usages"] if usage["node"] != "u:e_frame1"
    ]

    written = _write(ir, tmp_path)

    assert any(gap["node"] == "e_frame1" for gap in written["gaps"])
    # The frame that does have a picture is still written.
    written_jta = written["dir"] / "images" / (editor_id("e_movie") + ".jta")
    assert len(parse_jta(written_jta.read_bytes())["frames"]) == 1


def test_a_movie_with_no_drawable_frame_writes_no_jta(tmp_path):
    ir = _movie_ir()
    ir["assets"]["usages"] = []

    written = _write(ir, tmp_path)

    assert written["clips"] == []
    assert any(gap["node"] == "e_movie" for gap in written["gaps"])


# --- the format itself ------------------------------------------------------


def package_id() -> str:
    from psd2ui.generate.fgui import project

    return project.identifier("Demo", project.PACKAGE_ID_LENGTH)


def editor_id(key: str) -> str:
    """The id the writer uses for an IR key: the prefix is dropped."""
    return generator._id(key)


def parse_jta(data: bytes) -> dict:
    """Version-102 layout, walked independently of :mod:`psd2ui.generate.fgui.jta`.

    This exists so the writer cannot pass by agreeing with itself: the two
    implementations were written from the same documentation, and the assertions
    above are about what a reader gets.
    """
    position = 0

    def take(fmt: str) -> int:
        nonlocal position
        size = struct.calcsize(fmt)
        value = struct.unpack(fmt, data[position : position + size])[0]
        position += size
        return value

    mark_length = take(">H")
    mark = data[position : position + mark_length].decode("ascii")
    position += mark_length
    version = take(">i")
    fps = take(">b")
    position += 3
    position += 4  # bounds origin
    width = take(">H")
    height = take(">H")
    take(">B")  # speed
    take(">B")  # repeat delay
    take(">b")  # swing
    frames = [tuple(take(">h") for _ in range(6)) for _ in range(take(">h"))]
    textures = []
    for _ in range(take(">h")):
        length = take(">i")
        textures.append(data[position : position + length])
        position += length
    assert position == len(data), f"{len(data) - position} bytes left over"
    return {
        "mark": mark,
        "version": version,
        "fps": fps,
        "bounds": (width, height),
        "frames": frames,
        "textures": textures,
    }


def test_the_encoder_refuses_an_animation_with_no_frame():
    try:
        jta.encode(jta.Movie(size=(10, 10)))
    except ValueError as error:
        assert "at least one frame" in str(error)
    else:  # pragma: no cover - the refusal is the point
        raise AssertionError("an empty animation was encoded")


def test_the_encoder_refuses_a_frame_naming_a_texture_it_does_not_carry():
    try:
        jta.encode(
            jta.Movie(size=(10, 10), frames=(jta.Frame(texture=3),), textures=(b"x",))
        )
    except ValueError as error:
        assert "texture 3" in str(error)
    else:  # pragma: no cover
        raise AssertionError("a dangling texture reference was encoded")

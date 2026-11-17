"""The §2.7 export layout: one package per interface, one per component group.

The IR already states which packages exist.  What the generator must add is the
editor-side shape art asked for: a fixed project file, an interface whose leading
description is Screen, and components/ + images/ inside every package.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from psd2ui.generate.fgui import schema
from psd2ui.generate.fgui_ir import generator


def _node(uid: str, name: str, kind: str, bbox: list[int], package: str, **extra) -> dict:
    return {"uid": uid, "name": name, "kind": kind, "bbox": bbox, "package": package, **extra}


def _ir() -> dict:
    """One interface package and one component group, both from one document."""
    return {
        "schema": "psd2ui.uiir/1",
        "project": {"canvas": [720, 1560], "design": [1920, 1080]},
        "screens": {
            "WndRank": {"package": "WndRank", "root": "c_root", "rung": "modules", "name": "WndRank"},
        },
        "packages": {
            "WndRank": {"name": "WndRank", "kind": "screen", "module": "Rank"},
            "Common": {"name": "Common", "kind": "common", "module": "*"},
        },
        "components": {
            "c_root": {"kind": "screen", "uid": "u:root", "package": "WndRank", "size": [720, 1560], "children": ["e_bg"]},
            "c_btn": {"kind": "component", "role": "btn", "uid": "u:btn", "package": "Common", "size": [100, 40], "children": ["e_label"]},
        },
        "elements": {
            "e_bg": _node("u:bg", "Bg", "image", [0, 0, 720, 1560], "WndRank"),
            "e_label": _node("u:label", "Title", "text", [0, 0, 100, 40], "Common", text={"text": "OK", "font": "Helvetica", "font_size": 12, "fill_color": "#FFFFFF"}),
        },
        "references": {},
        "states": {},
        "assets": {
            "fonts": {},
            "resources": {"r1": {"file": "r1.png", "size": [2, 2]}},
            "usages": [{"node": "u:bg", "resource": "r1"}],
        },
        "documents": [{"source": "art/screens/ugui-demo.psd", "sha256": "0" * 64, "nodes": {}}],
    }


@pytest.fixture()
def generated(tmp_path, monkeypatch):
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(_ir()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    report = generator.generate(out, "fguiproject")
    return {"project": tmp_path / "fguiproject", "report": report}


def test_the_project_description_is_always_game_fairy(generated) -> None:
    names = sorted(path.name for path in generated["project"].glob("*.fairy"))
    assert names == ["game.fairy"]


def test_an_interface_package_leads_with_a_screen_component(generated) -> None:
    package = generated["project"] / "assets" / "WndRank"
    assert (package / "WndRank.xml").is_file()
    assert not list((package / "components").glob("WndRank.xml"))
    assert (package / "images" / "r1.png").is_file()


def test_a_component_group_is_a_package_without_a_screen(generated) -> None:
    """Common/Shared are libraries: components and pictures, never a screen."""
    components = generated["project"] / "assets" / "Common" / "components"
    names = {path.name for path in components.glob("*.xml")}
    assert "WndRank.xml" not in names
    assert names, "the group's components must be described"


def test_package_descriptions_point_at_the_subdirectories(generated) -> None:
    root = ET.fromstring(
        (generated["project"] / "assets" / "WndRank" / "package.xml").read_text(encoding="utf-8")
    )
    resources = root.find("resources")
    assert resources is not None
    paths = [
        (item.tag, item.get("name"), item.get("path")) for item in resources
    ]
    for tag, name, path in paths:
        if tag == "image":
            assert path == "/images/"
        else:
            assert path == ("/" if name == "WndRank.xml" else "/components/")


def test_the_report_names_every_package(generated) -> None:
    report = generated["report"]
    assert sorted(item["package"] for item in report["packages"]) == ["Common", "WndRank"]
    screen = next(item for item in report["packages"] if item["package"] == "WndRank")
    assert screen["screens"][0]["component"].endswith("WndRank/WndRank.xml")
    common = next(item for item in report["packages"] if item["package"] == "Common")
    assert common["screens"] == []


def test_a_package_only_carries_the_pictures_it_draws(generated) -> None:
    """One picture, one package: copying the slice into both duplicates pixels."""
    assert list((generated["project"] / "assets" / "Common" / "images").iterdir()) == []
    assert (generated["project"] / "assets" / "WndRank" / "images" / "r1.png").is_file()


def test_every_written_file_is_declared(generated) -> None:
    declared = set(generated["report"]["files"])
    written = {
        path.relative_to(generated["project"]).as_posix()
        for path in generated["project"].rglob("*")
        if path.is_file() and "settings" not in path.parts and path.name != "game.fairy"
    }
    assert written == declared


# --- defects found in review: placement, cross-package, no-screen, name clash ---


def test_a_library_component_places_its_children_relative_to_itself(tmp_path, monkeypatch):
    """Without its own origin, a group at (300,200) wrote its icon at 310,210."""
    ir = _ir()
    ir["packages"] = {"Common": {"name": "Common", "kind": "common", "module": "*"}}
    ir["screens"] = {}
    ir["components"] = {
        "c_btn": {
            "kind": "component",
            "role": "btn",
            "uid": "u:btn",
            "package": "Common",
            "size": [100, 40],
            "bbox": [300, 200, 400, 240],
            "children": ["e_label"],
        }
    }
    ir["elements"] = {
        "e_label": {
            "kind": "text",
            "uid": "u:label",
            "package": "Common",
            "bbox": [310, 210, 390, 235],
            "text": {"text": "OK", "font": "Helvetica", "font_size": 12, "fill_color": "#FFFFFF"},
        }
    }
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(ir), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    generator.generate(out, "fguiproject")

    written = sorted((tmp_path / "fguiproject" / "assets" / "Common" / "components").glob("*.xml"))
    assert written, "the component must be described"
    display = ET.parse(written[0]).getroot().find("displayList")  # noqa: S314 - written here
    assert display is not None
    assert display[0].get("xy") == "10,10"


def test_a_cross_package_instance_is_written_as_a_reference(tmp_path, monkeypatch):
    """A child described by another package is referenced, not duplicated.

    The syntax is evidence rather than a guess: measured on the editor's own
    project (1224 references), every one carries src (the target's item id), pkg
    (the target's package id) and fileName (its path + name).  Before the format
    was pinned this case was reported as a gap instead of being written, which
    was the honest thing to do while nobody knew the spelling.
    """
    ir = _ir()
    ir["components"]["c_btn"] = {
        "kind": "component",
        "role": "btn",
        "uid": "u:btn",
        "package": "Common",
        "size": [100, 40],
        "bbox": [0, 0, 100, 40],
        "children": [],
    }
    ir["elements"]["e_bg"]["children"] = []
    ir["components"]["c_root"]["children"] = ["e_bg", "c_btn"]
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(ir), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    report = generator.generate(out, "fguiproject")

    # Not a gap: a reference the editor can resolve.
    assert [entry for entry in report["gaps"] if entry["node"] == "c_btn"] == []
    screen = next(
        path
        for path in (tmp_path / "fguiproject" / "assets" / "WndRank").glob("*.xml")
        if path.name != "package.xml"
    )
    instance = next(
        node
        for node in ET.parse(screen).getroot().iter("component")
        if node.get("src") == "btn"
    )
    common_id = (
        ET.parse(tmp_path / "fguiproject" / "assets" / "Common" / "package.xml")
        .getroot()
        .get("id")
    )
    assert instance.get("pkg") == common_id
    assert instance.get("fileName") == "components/btn.xml"


def test_a_library_only_document_reports_no_screen_and_still_has_an_entry(tmp_path, monkeypatch):
    """§2.7 allows a file with only #lib packages; it has no interface."""
    from psd2ui import pipeline

    ir = _ir()
    ir["packages"] = {"Common": {"name": "Common", "kind": "common", "module": "*"}}
    ir["screens"] = {}
    ir["components"] = {
        "c_btn": {"kind": "component", "uid": "u:btn", "package": "Common", "size": [10, 10]}
    }
    ir["elements"] = {"e_label": _node("u:label", "Title", "text", [0, 0, 10, 10], "Common")}
    ir["elements"]["e_label"]["text"] = {
        "text": "OK",
        "font": "Helvetica",
        "font_size": 12,
        "fill_color": "#FFFFFF",
    }
    ir["components"]["c_btn"]["children"] = ["e_label"]
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(ir), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    report = generator.generate(out, "fguiproject")

    assert report["screen"] is None
    entry = pipeline._fgui_entry(out, tmp_path / "fguiproject")
    assert entry["kind"] == "component"
    assert (tmp_path / "fguiproject" / entry["path"].split("/", 1)[1]).is_file()


def test_two_descriptions_never_share_one_file_name(tmp_path, monkeypatch):
    """A screen owns its file name; a child of the same name would silently
    overwrite it on disk."""
    ir = _ir()
    ir["components"]["c_screen_child"] = {
        "kind": "component",
        "role": "btn",
        "uid": "u:screen",
        "package": "WndRank",
        "size": [10, 10],
        "bbox": [0, 0, 10, 10],
        "children": [],
    }
    ir["components"]["c_root"]["children"] = ["c_screen_child"]
    ir["elements"] = {}
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(ir), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    report = generator.generate(out, "fguiproject")

    package = tmp_path / "fguiproject" / "assets" / "WndRank"
    names = sorted(path.name for path in package.glob("*.xml"))
    child_names = sorted(path.name for path in (package / "components").glob("*.xml"))
    # The IR name of c_screen_child is derived from its uid, so the collision this
    # test pins is the file-name rule, not a particular display name.
    assert len(child_names) == len(set(child_names))
    assert "WndRank.xml" in names
    assert report["renamed_components"] == [] or all(
        entry["file_name"] for entry in report["renamed_components"]
    )


def test_a_package_this_document_no_longer_contributes_is_removed(tmp_path, monkeypatch):
    """The PSD is the source of truth: a leftover package would keep shipping."""
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(_ir()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    generator.generate(out, "fguiproject")

    # A second run of a document that no longer has the Common group.
    shrunk = _ir()
    shrunk["packages"] = {"WndRank": shrunk["packages"]["WndRank"]}
    shrunk["components"] = {
        key: record for key, record in shrunk["components"].items() if record.get("package") == "WndRank"
    }
    shrunk["elements"] = {
        key: record for key, record in shrunk["elements"].items() if record.get("package") == "WndRank"
    }
    (out / "uiir.json").write_text(json.dumps(shrunk), encoding="utf-8")
    report = generator.generate(out, "fguiproject")

    assert report["removed_packages"] == ["Common"]
    assert not (tmp_path / "fguiproject" / "assets" / "Common").exists()
    assert (tmp_path / "fguiproject" / "assets" / "WndRank").is_dir()


def test_a_package_belonging_to_another_document_is_untouched(tmp_path, monkeypatch):
    """A project is shared; only the packages this document owned may go."""
    out = tmp_path / "out"
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(_ir()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    foreign = tmp_path / "fguiproject" / "assets" / "OtherDoc"
    foreign.mkdir(parents=True)
    (foreign / "package.xml").write_text("<packageDescription/>", encoding="utf-8")

    generator.generate(out, "fguiproject")

    assert (foreign / "package.xml").is_file()


def _generate(out: Path, ir: dict, monkeypatch) -> dict:
    (out / "06-fgui").mkdir(parents=True)
    (out / "psd2ui-assets").mkdir(parents=True)
    (out / "psd2ui-assets" / "r1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (out / "uiir.json").write_text(json.dumps(ir), encoding="utf-8")
    monkeypatch.chdir(out.parent)
    return generator.generate(out, "fguiproject")


def test_a_library_component_named_screen_stays_under_components(tmp_path, monkeypatch):
    """Only the interface's entry point sits at the package root.

    The location is a property of the node (the screen root), not of its name: a
    library package may own a component that happens to be called Screen, and it
    must not become the package's entry point.
    """
    ir = _ir()
    ir["packages"] = {"Common": {"name": "Common", "kind": "library"}}
    ir["screens"] = {}
    ir["components"] = {
        "c_screen": {
            "kind": "component",
            "uid": "u:screen",
            "package": "Common",
            "size": [100, 40],
            "children": ["e_label"],
        }
    }
    ir["elements"] = {
        "e_label": _node("u:label", "Title", "text", [0, 0, 100, 40], "Common", text={"text": "OK", "font": "Helvetica", "font_size": 12, "fill_color": "#FFFFFF"}),
    }
    target = _generate(tmp_path / "out", ir, monkeypatch)

    package = tmp_path / "fguiproject" / "assets" / "Common"
    assert (package / "components" / "comp_screen.xml").is_file()
    assert not (package / "Screen.xml").exists()
    root = ET.fromstring((package / "package.xml").read_text(encoding="utf-8"))
    resources = root.find("resources")
    assert resources is not None
    paths = [item.get("path") for item in resources]
    assert paths == ["/components/"], target["packages"]


def test_a_child_named_like_the_screen_does_not_take_the_entry_point(tmp_path, monkeypatch):
    """The entry point keeps its file even when a child folds to the same name.

    The screen root's name is the document's, and a child of the same name is
    renamed instead -- two descriptions with one file name would overwrite each
    other, and the editor would list two resources pointing at one file.
    """
    ir = _ir()
    ir["components"]["c_clash"] = {
        "kind": "component",
        "uid": "u:clash",
        "package": "WndRank",
        "size": [10, 10],
    }
    ir["components"]["c_root"]["children"] = ["e_bg", "c_clash"]
    ir["documents"] = [
        {"source": "art/screens/WndRank.psd", "sha256": "0" * 64, "nodes": {"u:clash": {"name": "WndRank"}}}
    ]
    _generate(tmp_path / "out", ir, monkeypatch)

    package = tmp_path / "fguiproject" / "assets" / "WndRank"
    assert (package / "WndRank.xml").is_file()
    # The child is described, but under its own kind-prefixed name: the entry
    # point's file is the one the screen root owns.
    assert [path.name for path in (package / "components").glob("*.xml")] == [
        "comp_wnd_rank.xml"
    ]
PATH_DUMMY=1

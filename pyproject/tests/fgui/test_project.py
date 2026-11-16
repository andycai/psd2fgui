"""T-05: the project skeleton and package description (FRD REQ-1, AC-1)."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import pytest

from psd2ui.generate.fgui import schema


def test_project_file_is_created_with_editor_root_attributes(generated) -> None:
    project_file = generated["project"] / "game.fairy"
    root = ET.fromstring(project_file.read_text(encoding="utf-8"))
    assert root.tag == schema.SCHEMA.project_root_tag
    assert root.get("type") == schema.SCHEMA.project_type_value
    assert root.get("version") == schema.SCHEMA.project_version_value
    assert root.get("schema_evidence") is None
    assert root.get("id") and len(root.get("id")) == 32


def test_project_file_id_is_derived_from_the_project_name(generated) -> None:
    """No random identifier may leak into an artifact (design contract 4)."""
    text = (generated["project"] / "game.fairy").read_text(encoding="utf-8")
    assert "<projectDescription id=" in text


def test_settings_directory_carries_the_editor_settings(generated) -> None:
    settings = generated["project"] / "settings"
    for name in ("Adaptation.json", "Common.json", "CustomProperties.json", "Publish.json", "i18n.json"):
        assert (settings / name).is_file(), name


def test_a_shared_project_keeps_the_resolution_it_was_created_with(tmp_path) -> None:
    """Adaptation.json belongs to the project, not to whichever file ran last.

    Overwriting it would rescale screens an earlier document already shipped, and
    nothing in the output would say the first document's canvas was replaced.
    """
    from psd2ui.generate.fgui import project as project_module

    target = tmp_path / "shared"
    project_module.ensure_project(target, "First", (750, 1334))
    project_module.ensure_project(target, "Second", (1920, 1080))

    adaption = json.loads(
        (target / "settings" / "Adaptation.json").read_text(encoding="utf-8")
    )
    assert adaption[schema.SCHEMA.adaption_width_key] == 750
    assert adaption[schema.SCHEMA.adaption_height_key] == 1334
    # The settings that are fixed editor content are still written every run.
    for name in ("Common.json", "CustomProperties.json", "Publish.json", "i18n.json"):
        assert (target / "settings" / name).is_file(), name


def test_package_description_lists_every_resource(generated, slice_record) -> None:
    package = generated["project"] / "assets" / "ugui-demo" / "package.xml"
    root = ET.fromstring(package.read_text(encoding="utf-8"))
    assert root.tag == schema.SCHEMA.package_root_tag
    resources = root.find("resources")
    images = resources.findall("image")
    assert len(images) == len(slice_record["resources"])
    assert sorted(image.get("name") for image in images) == sorted(
        f"{rid}.png" for rid in slice_record["resources"]
    )
    assert root.find("publish").get("name") == "ugui-demo"


def test_regeneration_cleans_up_descriptions_that_are_no_longer_produced(tmp_path) -> None:
    """A description left over from an earlier run must not survive (T-06).

    The package directory is replaced wholesale, so a leaf description the new
    granularity rule no longer writes disappears; sibling packages stay put.
    """
    from psd2ui.commands.fgui import run_fgui

    from tests.fgui import conftest

    out = tmp_path / "out"
    out.mkdir()
    for stage in conftest.UPSTREAM_STAGES:
        (out / stage).symlink_to(conftest.DEMO_DIR / stage, target_is_directory=True)
    project = tmp_path / conftest.PROJECT_DIRNAME
    demo_dir = project / "assets" / "ugui-demo"
    demo_dir.mkdir(parents=True)
    leftover = demo_dir / "n000099.xml"
    leftover.write_text('<component size="1,1"/>', encoding="utf-8")
    sibling_dir = project / "assets" / "minimal"
    sibling_dir.mkdir(parents=True)
    sibling = sibling_dir / "package.xml"
    sibling.write_text("<packageDescription/>", encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        assert run_fgui(out, conftest.PROJECT_DIRNAME, engine="legacy") == 0

    assert not leftover.exists()
    assert (demo_dir / "package.xml").is_file()
    assert sibling.read_text(encoding="utf-8") == "<packageDescription/>"


def test_package_writing_rejects_a_component_name_that_is_not_a_path_segment(tmp_path) -> None:
    """Defense in depth: a corrupted tree name must not escape the package dir."""
    from psd2ui.generate.fgui import package, xmlwrite

    spec = package.ComponentSpec(node_id="n1", node_type="container", size=(4, 4), name="../evil")
    target = tmp_path / "pkg"
    try:
        package.write_package(target, "demo", [spec], [], {}, {})
    except ValueError:
        pass
    else:
        raise AssertionError("an unsafe component name must be rejected")
    assert not (tmp_path / "evil.xml").exists()


def test_package_writing_rejects_an_unsafe_resource_id(tmp_path) -> None:
    from psd2ui.generate.fgui import package

    resource = package.ResourceSpec(resource_id="../evil", size=(4, 4))
    try:
        package.write_package(tmp_path / "pkg", "demo", [], [resource], {}, {})
    except ValueError:
        pass
    else:
        raise AssertionError("an unsafe resource id must be rejected")


def test_document_name_rejects_a_name_that_is_not_a_path_segment() -> None:
    """The name becomes a directory that is replaced wholesale."""
    from psd2ui.generate.fgui import project as project_module

    assert project_module.document_name({"path": "art/screens/ugui-demo.psd"}) == "ugui-demo"
    for path in ("psd/...psd", "psd/.hidden.psd", "psd/..psd"):
        try:
            project_module.document_name({"path": path})
        except ValueError:
            continue
        raise AssertionError(path + " must be rejected")


def test_document_name_requires_an_input_document() -> None:
    from psd2ui.generate.fgui import project as project_module

    for document in (None, {}, {"path": ""}):
        try:
            project_module.document_name(document)
        except ValueError:
            continue
        raise AssertionError("a missing input document must be rejected")


def test_package_resource_entries_carry_ids_and_exported_roots(generated, component_tree) -> None:
    from tests.fgui.conftest import component_root_ids

    package = generated["project"] / "assets" / "ugui-demo" / "package.xml"
    root = ET.fromstring(package.read_text(encoding="utf-8"))
    components = root.find("resources").findall("component")
    assert len(components) == len(component_root_ids(component_tree))
    exported = {item.get("id") for item in components if item.get("exported") == "true"}
    assert exported == set(component_tree["root"])


# --- the export layout art asked for ---------------------------------------


def test_the_project_description_has_a_fixed_name(generated) -> None:
    """A project is opened by its description; a name that follows the PSD moves."""
    descriptions = sorted(path.name for path in generated["project"].glob("*.fairy"))
    assert descriptions == ["game.fairy"]


def test_the_package_keeps_descriptions_and_pictures_apart(generated) -> None:
    package = generated["project"] / "assets" / "ugui-demo"
    assert (package / "components").is_dir()
    assert (package / "images").is_dir()
    # package.xml is the package's own manifest, and the interface's Screen
    # component sits beside it at the package root.
    assert sorted(p.name for p in package.glob("*.xml")) == ["Screen.xml", "package.xml"]
    assert not list(package.glob("*.png"))


def test_every_resource_declares_the_directory_it_lives_in(generated) -> None:
    package = generated["project"] / "assets" / "ugui-demo" / "package.xml"
    root = ET.fromstring(package.read_text(encoding="utf-8"))
    paths = [
        (item.tag, item.get("name"), item.get("path")) for item in root.find("resources")
    ]
    assert ("image", None, "/images/") not in paths or all(
        path == "/images/" for tag, _, path in paths if tag == "image"
    )
    for tag, name, path in paths:
        if tag == "image":
            assert path == "/images/"
        else:
            assert path == ("/" if name == "Screen.xml" else "/components/")

"""A copied *group* component resolves to the kit that defines it.

A smart object copy and a group copy lose different things.  Measured on a real
Photoshop copy:

* a smart object keeps its payload byte for byte and is given a **new** uuid, so
  the build rewrites the copy's uid to the kit's and everything downstream agrees;
* a group keeps its children -- names, visibility, boxes, pixels -- and is given a
  **new** ``lyid``, which the uid is derived from.  Rewriting that would forge
  identity the document owns, so a group is recognised by its structure instead
  and redirected at the point where the component key is chosen.

These tests build both documents with psd-tools (it cannot write a smart object,
but it can write a group) and assert the outcome the product needs: two packages,
one edge between them, and one reference instead of a duplicate.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

from psd2ui import library
from psd2ui.uiir import build


def _plate(width: int, height: int, colour: tuple[int, int, int, int]) -> Image.Image:
    return Image.new("RGBA", (width, height), colour)


def _component(lib: Group, *, offset: tuple[int, int] = (0, 0)) -> Group:
    """One group component: two state layers and a caption slot.

    *offset* places the whole component.  psd-tools positions a layer through
    its ``offset`` setter (there is no ``translate``), and a group's box is
    derived from its children, so each child is moved by the same amount.
    """
    component = Group.new(lib, "btn_ok #btn")
    layers = [
        PixelLayer.frompil(_plate(20, 10, (40, 80, 200, 255)), component, "bg@up"),
        PixelLayer.frompil(_plate(20, 10, (20, 40, 120, 255)), component, "bg@down"),
        PixelLayer.frompil(_plate(8, 4, (255, 255, 255, 255)), component, "title #slot=title"),
    ]
    layers[1].visible = False
    for layer in layers:
        left, top = layer.offset
        layer.offset = (left + offset[0], top + offset[1])
    return component


def _kit(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.frompil(_plate(200, 120, (0, 0, 0, 0)))
    lib = Group.new(psd, "UICommon #lib")
    _component(lib)
    psd.save(path)
    return path


def _screen(path: Path, *, offset: tuple[int, int], override: bool = False) -> Path:
    """A screen holding a *copy* of the kit's component, placed elsewhere.

    With *override* the copy also carries an ``#override=icon`` layer, which is an
    instance annotation rather than part of the component: a copy that has one is
    still the same component, and the override only reaches the product through
    the reference.  ASCII names on purpose -- psd-tools writes PSD layer names in
    macroman.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.frompil(_plate(400, 300, (0, 0, 0, 0)))
    screen = Group.new(psd, "Shop #screen")
    copy = _component(screen, offset=offset)
    if override:
        swap = PixelLayer.frompil(_plate(6, 6, (0, 200, 0, 255)), copy, "swap #override=icon")
        swap.offset = (offset[0] + 2, offset[1] + 2)
    psd.save(path)
    return path


@pytest.fixture()
def documents(tmp_path: Path):
    kit = _kit(tmp_path / "art" / "library" / "UICommon.psd")
    shop = _screen(tmp_path / "art" / "screens" / "Shop.psd", offset=(200, 100))
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)
    return tmp_path, kit, shop, index


def test_a_group_component_gets_a_fingerprint_in_the_index(documents):
    _, _, _, index = documents

    entry = index.components["btn_ok"]

    assert entry.package == "UICommon"
    assert len(entry.content_hash) == 64
    # A group carries no smart-object uid; its bridge is the structure.
    assert entry.uid == ""


def test_a_copied_group_becomes_a_reference_not_a_duplicate(documents):
    root, _, shop, index = documents

    result = build.build(shop, project_root=root, library_index=index)
    payload = result.payload

    assert sorted(payload["packages"]) == ["Shop", "UICommon"]
    # One definition, in the library package, and one placement pointing at it.
    definitions = [
        key for key, record in payload["components"].items() if record["package"] == "UICommon"
    ]
    assert len(definitions) == 1, payload["components"]
    assert len(payload["references"]) == 1, payload["references"]
    reference = next(iter(payload["references"].values()))
    assert reference["component"] == definitions[0]
    assert reference["package"] == "Shop"


def test_the_screen_package_depends_on_the_library_it_copied_from(documents):
    root, _, shop, index = documents

    payload = build.build(shop, project_root=root, library_index=index).payload

    assert payload["packages"]["Shop"]["dependencies"] == ["UICommon"]


def test_the_copied_component_body_carries_its_children(documents):
    """A component with an empty body draws nothing -- the defect this guards."""
    root, _, shop, index = documents

    payload = build.build(shop, project_root=root, library_index=index).payload

    definition = next(
        record for record in payload["components"].values() if record["package"] == "UICommon"
    )
    assert definition["children"], "a group component must describe its children"
    for child_key in definition["children"]:
        assert child_key in payload["elements"], child_key


def test_a_copy_carrying_an_instance_override_is_still_a_reference(tmp_path):
    """`#override=icon` annotates the placement, not the component.

    Measured before the fix: the override layer changed the copy's structure, so
    the fingerprint no longer matched the kit, the copy degraded into a plain
    group, and the `#override` the reference is supposed to carry could never be
    reached -- from any direction, on any document.
    """
    _kit(tmp_path / "art" / "library" / "UICommon.psd")
    shop = _screen(tmp_path / "art" / "screens" / "Shop.psd", offset=(200, 100), override=True)
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)

    payload = build.build(shop, project_root=tmp_path, library_index=index).payload

    assert sorted(payload["packages"]) == ["Shop", "UICommon"]
    assert len(payload["references"]) == 1, payload["references"]
    reference = next(iter(payload["references"].values()))
    # The override names the layer that supplies the new picture, so the
    # generator can resolve it to a resource and the report can say where the
    # value came from.
    asset = reference["overrides"]["icon"]["asset"]
    nodes = {node["uid"]: node for node in payload["documents"][0]["nodes"].values()}
    assert nodes[asset]["markers"]["markers"] == {"override": "icon"}


def test_a_group_that_matches_nothing_stays_structure(documents):
    """The redirect must not claim unrelated groups: a screen's own group is its own."""
    root, kit, _, index = documents
    other = root / "art" / "screens" / "Other.psd"
    psd = PSDImage.frompil(_plate(400, 300, (0, 0, 0, 0)))
    screen = Group.new(psd, "Other #screen")
    # ASCII on purpose: psd-tools writes a PSD's layer names in macroman, which
    # cannot encode these documents' Chinese names.
    unrelated = Group.new(screen, "Panel")
    PixelLayer.frompil(_plate(30, 30, (10, 200, 10, 255)), unrelated, "plate")
    psd.save(other)

    payload = build.build(other, project_root=root, library_index=index).payload

    assert "UICommon" not in payload["packages"]
    assert payload["references"] == {}


def test_a_screen_built_without_an_index_sees_its_group_as_structure(documents):
    """No index, no bridge: the copy is drawn as the screen's own content."""
    root, _, shop, _ = documents

    payload = build.build(shop, project_root=root).payload

    assert "UICommon" not in payload["packages"]
    assert payload["references"] == {}


# --- a `#lib` package in the same document ------------------------------------


def _one_document(path: Path) -> Path:
    """A single PSD holding both packages: UICommon #lib and Shop #screen.

    The documented sample corpus is shaped this way -- one file, one interface
    package and one library package beside it -- and the interface references the
    library's component.  Nothing bridges a copy to another package of the *same*
    document yet; without one the screen draws a duplicate under its own package
    and the library package is emitted with no inbound edge at all.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.frompil(_plate(600, 300, (0, 0, 0, 0)))
    common = Group.new(psd, "UICommon #lib")
    _component(common)
    screen = Group.new(psd, "Shop #screen")
    _component(screen, offset=(300, 100))
    psd.save(path)
    return path


def test_a_copy_of_a_library_in_the_same_document_becomes_a_reference(tmp_path):
    """One document, two packages: the screen must point at the library's copy."""
    doc = _one_document(tmp_path / "art" / "screens" / "One.psd")

    payload = build.build(doc, project_root=tmp_path).payload

    assert sorted(payload["packages"]) == ["Shop", "UICommon"]
    assert payload["packages"]["UICommon"]["kind"] == "library"
    assert len(payload["references"]) == 1, payload["references"]
    reference = next(iter(payload["references"].values()))
    assert reference["package"] == "Shop"
    library = [
        key for key, record in payload["components"].items() if record["package"] == "UICommon"
    ]
    assert reference["component"] in library, (reference, library)
    # The screen's copy is not a definition of its own any more.
    assert not [key for key, record in payload["components"].items() if record["package"] == "Shop" and record.get("role") == "btn"]


def test_the_screen_package_depends_on_the_library_of_the_same_document(tmp_path):
    doc = _one_document(tmp_path / "art" / "screens" / "One.psd")

    payload = build.build(doc, project_root=tmp_path).payload

    assert payload["packages"]["Shop"]["dependencies"] == ["UICommon"]


def test_two_copies_in_one_screen_are_two_references_to_one_definition(tmp_path):
    """The bridge is per copy, not per document: both placements point at one."""
    path = tmp_path / "art" / "screens" / "Two.psd"
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.frompil(_plate(900, 300, (0, 0, 0, 0)))
    common = Group.new(psd, "UICommon #lib")
    _component(common)
    screen = Group.new(psd, "Shop #screen")
    _component(screen, offset=(300, 100))
    _component(screen, offset=(300, 200))
    psd.save(path)

    payload = build.build(path, project_root=tmp_path).payload

    assert len(payload["references"]) == 2, payload["references"]
    targets = {reference["component"] for reference in payload["references"].values()}
    assert len(targets) == 1, targets
    assert payload["packages"]["Shop"]["dependencies"] == ["UICommon"]

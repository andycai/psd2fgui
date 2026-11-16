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
from types import SimpleNamespace

import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer

from psd2ui import library
from psd2ui.uiir import build


def _codes(result) -> list[str]:
    """The codes this file is about.

    ``LAYER_ID_FALLBACK`` comes from psd-tools writing the fixture documents: a
    layer it creates has no ``lyid``, so the reader allocates one.  Real documents
    do not, and this file asserts about recognition, not about identity.
    """
    return [entry.code for entry in result.diagnostics.items if entry.code != "LAYER_ID_FALLBACK"]


def _plate(width: int, height: int, colour: tuple[int, int, int, int]) -> Image.Image:
    return Image.new("RGBA", (width, height), colour)


def _component(
    lib: Group,
    *,
    offset: tuple[int, int] = (0, 0),
    name: str = "btn_ok #btn",
    colour: tuple[int, int, int, int] = (40, 80, 200, 255),
) -> Group:
    """One group component: two state layers and a caption slot.

    *offset* moves the whole component, *name* is the component's name, and
    *colour* is the artwork -- which is what tells two components of one shape
    apart (or fails to).  psd-tools positions a layer through its ``offset``
    setter (there is no ``translate``), and a group's box is derived from its
    children, so each child is moved by the same amount.
    """
    component = Group.new(lib, name)
    layers = [
        PixelLayer.frompil(_plate(20, 10, colour), component, "bg@up"),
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


def _kit_of_one_shape(path: Path) -> Path:
    """Two components that differ only in artwork -- the shape tie."""
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.frompil(_plate(200, 120, (0, 0, 0, 0)))
    lib = Group.new(psd, "UICommon #lib")
    _component(lib, name="btn_ok #btn")
    _component(lib, name="btn_no #btn", offset=(0, 40), colour=(200, 40, 40, 255))
    psd.save(path)
    return path


def _screen(
    path: Path,
    *,
    offset: tuple[int, int],
    override: bool = False,
    name: str = "btn_ok #btn",
    colour: tuple[int, int, int, int] = (40, 80, 200, 255),
) -> Path:
    """A screen holding a *copy* of the kit's component, placed elsewhere.

    With *override* the copy also carries an ``#override=icon`` layer, which is an
    instance annotation rather than part of the component: a copy that has one is
    still the same component, and the override only reaches the product through
    the reference.  *name* and *colour* let a copy be a different component or a
    divergent edit.  ASCII names on purpose -- psd-tools writes PSD layer names in
    macroman.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    psd = PSDImage.frompil(_plate(400, 300, (0, 0, 0, 0)))
    screen = Group.new(psd, "Shop #screen")
    copy = _component(screen, offset=offset, name=name, colour=colour)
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


# --- the three ways a copy relates to a kit component -------------------------
# Same content -> an instance; retyped captions only -> an instance carrying
# them; anything else -> the screen's own group, with a warning saying why.  The
# third case is the important one: drawing the kit's artwork over an artist's
# edit would be a wrong product, so it must not be the silent outcome.


def test_a_copy_whose_artwork_changed_stays_local_and_says_so(tmp_path):
    _kit(tmp_path / "art" / "library" / "UICommon.psd")
    # One colour changed: the structure still matches, the content does not.
    shop = _screen(
        tmp_path / "art" / "screens" / "Shop.psd", offset=(200, 100), colour=(200, 40, 40, 255)
    )
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)

    result = build.build(shop, project_root=tmp_path, library_index=index)

    # A local group: no reference, so the kit is not even a package of the run...
    assert sorted(result.payload["packages"]) == ["Shop"]
    assert result.payload["references"] == {}
    # ...but the divergence is reported instead of being silently absorbed.
    codes = _codes(result)
    assert codes == ["LIB_COPY_DIVERGED"], codes
    divergent = next(entry for entry in result.diagnostics.items if entry.code == "LIB_COPY_DIVERGED")
    assert "btn_ok" in divergent.message
    # Non-blocking: the screen still builds, from its own artwork.
    assert not result.diagnostics.has_errors


def test_two_components_of_one_shape_are_not_guessed(tmp_path):
    _kit_of_one_shape(tmp_path / "art" / "library" / "UICommon.psd")
    # The copy matches both components' structure and its name picks neither.
    shop = _screen(
        tmp_path / "art" / "screens" / "Shop.psd",
        offset=(200, 100),
        name="btn #btn",
        colour=(30, 160, 30, 255),
    )
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)

    result = build.build(shop, project_root=tmp_path, library_index=index)

    assert sorted(result.payload["packages"]) == ["Shop"]
    assert result.payload["references"] == {}
    codes = _codes(result)
    assert codes == ["LIB_AMBIGUOUS"], codes
    message = next(entry.message for entry in result.diagnostics.items if entry.code == "LIB_AMBIGUOUS")
    # The message has to name both candidates, or it cannot be acted on.
    assert "btn_ok" in message and "btn_no" in message


def test_the_layer_name_breaks_a_shape_tie_but_never_creates_an_identity(tmp_path):
    """Naming a copy is a hint about which component the artist meant.

    Two components share one shape, so the name is the only thing that says
    which; the content still decides whether it really is that component.
    """
    _kit_of_one_shape(tmp_path / "art" / "library" / "UICommon.psd")
    shop = _screen(
        tmp_path / "art" / "screens" / "Shop.psd",
        offset=(200, 100),
        name="btn_no #btn",
        colour=(30, 160, 30, 255),
    )
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)

    result = build.build(shop, project_root=tmp_path, library_index=index)

    assert result.payload["references"] == {}
    codes = _codes(result)
    # The name picked btn_no; the green artwork still does not match it.
    assert codes == ["LIB_COPY_DIVERGED"], codes
    divergent = next(entry for entry in result.diagnostics.items if entry.code == "LIB_COPY_DIVERGED")
    assert "btn_no" in divergent.message


def test_an_identical_copy_needs_no_override(tmp_path):
    """A copy with nothing retyped carries no caption to override."""
    _kit(tmp_path / "art" / "library" / "UICommon.psd")
    shop = _screen(tmp_path / "art" / "screens" / "Shop.psd", offset=(200, 100))
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)

    result = build.build(shop, project_root=tmp_path, library_index=index)

    reference = next(iter(result.payload["references"].values()))
    assert reference["match"] == library.COPY_IDENTICAL
    assert reference["overrides"] == {}
    # The kit's own caption is drawn, so this slot is not overridden here.
    assert reference["unfilled_slots"] == ["title"]


# --- the same match, one layer further out -----------------------------------
#
# The three cases above are built from real PSDs, which psd-tools can only fill
# with pixels: it has no way to write a caption.  So the "only the wording
# changed" case is pinned here instead, on the matching function itself -- the
# branch that turns a shape hit into a reference is the same one either way, and
# without this test it could be deleted with every other test still green.


class _Leaf:
    """A layer with pixels, and a caption record when it is a text layer."""

    def __init__(self, name: str, *, ink: bytes = b"\x01", text: str | None = None) -> None:
        self.name = name
        self.kind = "type" if text is not None else "pixel"
        self.bbox = (0, 0, 8, 4)
        self.visible = True
        self._ink = ink
        self.text = {"text": text, "font": "PingFang SC"} if text is not None else None

    def topil(self) -> Image.Image:
        return Image.frombytes("L", (1, 1), self._ink)

    def is_group(self) -> bool:
        return False


class _Holder:
    """A group of leaves, enough for the fingerprints to read."""

    def __init__(self, name: str, children: list[_Leaf]) -> None:
        self.name = name
        self.kind = "group"
        self.bbox = (0, 0, 8, 4)
        self.visible = True
        self._children = children

    def __iter__(self):
        return iter(self._children)

    def is_group(self) -> bool:
        return True


def _button(caption: str, *, ink: bytes = b"\x01") -> _Holder:
    return _Holder(
        "btn_ok",
        [
            _Leaf("bg", ink=b"\x09"),
            _Leaf("title #slot=title", ink=ink, text=caption),
        ],
    )


def test_a_retyped_caption_is_the_component_with_an_override():
    """A copy whose only edit is wording travels as an override, not as local art.

    This is the middle of the three kinds: the content digest says "different",
    the shape says "the same", and the diff says "the difference is a caption".
    """
    kit = _button("OK")
    copy = _button("确认", ink=b"\x02")
    entry = build.GroupComponent(
        package="UICommon",
        uid="UICommon:layer:1",
        component_id="btn_ok",
        states=(),
        slots=("title",),
        layer=kit,
    )
    components = build.GroupComponents(
        members=(entry,),
        by_fingerprint={library.group_fingerprint(kit): entry},
        by_shape={library.group_shape(kit): (entry,)},
    )
    node = SimpleNamespace(uid="Shop:layer:9", name="btn_ok", kind="group", layer=copy)
    document = SimpleNamespace(nodes={node.uid: node}, uids={})
    diags = build.diagnostics.Diagnostics()

    found = build.library_copies(document, components, diags)

    assert [item.code for item in diags] == []
    assert found[node.uid].kind == library.COPY_TEXT
    assert found[node.uid].overrides == {"title": "确认"}

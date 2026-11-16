"""The library index: what counts as a component, and what the index records.

The index answers one question for the rest of the pipeline -- "does this
component id exist, and which package owns it" -- so these tests pin the answer
rather than the file format: which group is a component, which states it
carries, and which ids the library refuses to accept.
"""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from psd2ui import library
from psd2ui.uiir import markers, roles


class Fake:
    """A layer good enough for the indexer: name, kind, bbox, children."""

    def __init__(
        self, name: str, *, kind: str = "pixel", bbox=None, children=(), visible: bool = True
    ):
        self.name = name
        self.kind = kind
        self.bbox = bbox if bbox is not None else (0, 0, 10, 10)
        # psd-tools exposes `visible` on every layer, and the group fingerprint
        # reads it (a hidden `@down` layer is part of a component's identity).
        self.visible = visible
        self._children = list(children)

    def is_group(self) -> bool:
        return self.kind == "group"

    def __iter__(self):
        return iter(self._children)


def _group(name: str, children, bbox=(0, 0, 120, 40)) -> Fake:
    return Fake(name, kind="group", bbox=bbox, children=children)


# --- the one rule: what is a component ---------------------------------------


def test_a_single_root_group_makes_its_children_the_components():
    """A kit shaped UICommon > buttons lists the buttons, not UICommon."""
    layers = [
        _group(
            "UICommon",
            [_group("btn_a", [Fake("@up")]), _group("btn_b", [Fake("@up")])],
        )
    ]

    assert [group.name for group in library.component_groups(layers)] == ["btn_a", "btn_b"]


def test_a_flat_kit_makes_its_top_level_groups_the_components():
    layers = [_group("btn_a", [Fake("@up")]), _group("btn_b", [Fake("@up")])]

    assert [group.name for group in library.component_groups(layers)] == ["btn_a", "btn_b"]


def test_hidden_names_are_not_components():
    layers = [_group("UICommon", [_group("Common", []), _group(".tmp", [])])]

    assert [group.name for group in library.component_groups(layers)] == ["Common"]


def test_a_pixel_layer_never_becomes_a_component_id():
    """A group holding only pixel art is itself the component, not its children."""
    layers = [_group("UICommon", [Fake("a_button")])]

    ids = [group.name for group in library.component_groups(layers)]

    assert ids == ["UICommon"], ids
    assert "a_button" not in ids


def test_a_wrapper_of_smart_objects_is_a_container():
    """Measured on ``art/library/通用按钮库.psd``: six smart objects under one wrapper.

    The wrapper's children are components even though none of them is a group;
    reading the wrapper as the component collapsed six ids into one.
    """
    layers = [
        _group(
            "CommonButtons",
            [Fake("btn_a", kind="smartobject"), Fake("btn_b", kind="smartobject")],
        )
    ]

    assert [group.name for group in library.component_groups(layers)] == ["btn_a", "btn_b"]


def test_a_group_holding_a_plain_layer_is_a_component_itself():
    """A wrapper whose content is mixed is not transparent: one pixel disqualifies it."""
    layers = [_group("Common", [Fake("btn_a", kind="smartobject"), Fake("note")])]

    assert [group.name for group in library.component_groups(layers)] == ["Common"]


def test_the_rule_is_the_same_one_the_exporter_states():
    """Both sides read document_root, so "component" cannot mean two things."""
    root, inside = library.document_root(
        [_group("Common", [_group("A", []), _group("B", [])])]
    )
    assert root is not None
    assert root.name == "Common"
    assert [child.name for child in inside] == ["A", "B"]
    flat, _ = library.document_root([Fake("a"), Fake("b")])
    assert flat is None
    # An empty group is a component with nothing in it, not a container with no
    # components: `all()` is vacuously true for it, and reporting "this kit
    # exports nothing" would hide which group is at fault.
    alone, _ = library.document_root([_group("Root", [])])
    assert alone is None


# --- what a component records ------------------------------------------------


def test_states_are_taken_from_the_at_layers_in_marker_order():
    group = _group(
        "btn",
        [
            Fake("@down"),
            Fake("@up"),
            Fake("@over"),
            Fake("caption"),
        ],
    )

    entries, _ = library.components_of([_group("Kit", [group])], package="Common", file="Kit.psd")

    assert entries[0].states == ("up", "over", "down")


def test_marker_pages_count_as_states_too():
    """A page is the editor's own way of showing one artwork per state."""
    group = _group("btn", [Fake("art @page:pressed"), Fake("art @page:normal")])

    entries, _ = library.components_of([_group("Kit", [group])], package="Common", file="Kit.psd")

    assert set(entries[0].states) == {"pressed", "normal"}


def test_slots_are_taken_from_the_slot_marker():
    group = _group(
        "btn",
        [Fake("@up"), Fake("label #slot=title"), Fake("icon #slot=icon")],
    )

    entries, _ = library.components_of([_group("Kit", [group])], package="Common", file="Kit.psd")

    assert entries[0].slots == ("icon", "title")


def test_the_size_comes_from_the_group_box():
    group = _group("btn", [Fake("@up")], bbox=(40, 50, 160, 90))

    entries, _ = library.components_of([_group("Kit", [group])], package="Common", file="Kit.psd")

    assert entries[0].size == (120, 40)


def test_a_component_marked_with_a_role_is_indexed_under_its_bare_name():
    """The id is what a screen references, and a marker is not part of it.

    Measured: the index kept `#comp`, while the screen that links the component
    names its file, so the reference could never find its entry and
    `unfilled_slots` stayed empty for every screen.
    """
    group = _group("card #btn", [Fake("@up")])

    entries, _ = library.components_of([_group("Kit", [group])], package="Common", file="Kit.psd")

    assert [entry.id for entry in entries] == ["card"]


def test_a_retired_marker_stays_in_the_name():
    """`#comp` is gone from the vocabulary; a name carrying it is just a name.

    It used to mean "this group is a component", which the container and path
    rules answer now.  Keeping it out of the id would be the old behaviour
    without the old meaning, so the token stays where it was typed and the
    reader reports it as unrecognised.
    """
    group = _group("card #comp", [Fake("@up")])

    entries, _ = library.components_of([_group("Kit", [group])], package="Common", file="Kit.psd")

    assert [entry.id for entry in entries] == ["card #comp"]


def test_a_component_without_area_is_reported_not_indexed():
    group = _group("btn", [Fake("@up")], bbox=(10, 10, 10, 10))

    entries, problems = library.components_of(
        [_group("Kit", [group])], package="Common", file="Kit.psd"
    )

    assert entries == []
    assert any("没有像素" in note for note in problems)


def test_a_duplicate_id_inside_one_kit_is_reported():
    layers = [
        _group("Kit", [_group("btn", [Fake("@up")]), _group("btn", [Fake("@up")])])
    ]

    entries, problems = library.components_of(layers, package="Common", file="Kit.psd")

    assert [entry.id for entry in entries] == ["btn"]
    assert any("id 重复" in note for note in problems)


def test_missing_button_states_are_reported_for_a_stateful_component():
    partial = library.ComponentEntry(
        id="btn",
        package="Common",
        file="Kit.psd",
        states=("up", "down"),
        slots=(),
        size=(10, 10),
    )
    still = library.ComponentEntry(
        id="pic", package="Common", file="Kit.psd", states=(), slots=(), size=(10, 10)
    )

    assert partial.missing_states == ("over", "selected", "disabled")
    # A component with no state layers at all is a picture, not a broken button.
    assert still.missing_states == ()


# --- packages: the path decides ----------------------------------------------


def test_the_package_comes_from_the_path_not_from_a_layer_name():
    """`art/library/Common/UICommon.psd` is package Common; nothing in it says so."""
    role = roles.role_of("art/library/Common/UICommon.psd")

    assert role is not None
    assert (role.kind, role.package) == (roles.LIBRARY, "Common")


def test_a_kit_outside_the_library_directory_names_no_library_package():
    screen = roles.role_of("art/screens/Kit.psd")
    assert screen is not None and screen.kind == roles.SCREEN
    assert roles.role_of("art/unsorted/Kit.psd") is None


def test_a_marker_in_a_layer_name_no_longer_names_a_package(tmp_path):
    """`#lib` is retired: the layer name is decoration, the path is the package."""
    _seed(tmp_path, "Common/UICommon.psd", [])
    layers = [_group("Btn", [Fake("@up")])]

    index = library.scan(
        tmp_path / "art" / "library",
        project_root=tmp_path,
        open_document=lambda path: layers,
    )

    assert index.components["Btn"].package == "Common"
    assert index.problems == ()


# --- scanning a whole library ------------------------------------------------


def _seed(tmp_path: Path, relative: str, layers) -> Path:
    path = tmp_path / "art" / "library" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_a_scan_indexes_every_kit_under_the_root(tmp_path):
    a = _seed(tmp_path, "Common/UICommon.psd", [])
    b = _seed(tmp_path, "Bag/UIBag.psd", [])
    documents = {
        a.resolve(): [_group("btn_a", [Fake("@up")])],
        b.resolve(): [_group("cell_a", [Fake("@up")])],
    }

    index = library.scan(
        tmp_path / "art" / "library",
        project_root=tmp_path,
        open_document=lambda path: documents[path.resolve()],
    )

    assert sorted(index.components) == ["btn_a", "cell_a"]
    assert index.components["btn_a"].package == "Common"
    assert index.components["cell_a"].package == "Bag"
    assert index.by_package() == {"Bag": ["cell_a"], "Common": ["btn_a"]}
    assert index.problems == ()


def test_an_id_defined_in_two_kits_is_a_problem(tmp_path):
    """A screen references an id, so two definitions of it cannot both win."""
    a = _seed(tmp_path, "Common/UICommon.psd", [])
    b = _seed(tmp_path, "Bag/UIBag.psd", [])
    layers = [_group("btn_a", [Fake("@up")])]
    documents = {a.resolve(): layers, b.resolve(): layers}

    index = library.scan(
        tmp_path / "art" / "library",
        project_root=tmp_path,
        open_document=lambda path: documents[path.resolve()],
    )

    assert list(index.components) == ["btn_a"]
    assert any("跨库重复" in note for note in index.problems)


def test_a_kit_outside_the_convention_is_a_problem(tmp_path):
    """A PSD whose path names no package cannot be indexed: nothing says which."""
    _seed(tmp_path, "Loose.psd", [])
    stray = tmp_path / "art" / "unsorted" / "Stray.psd"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"")

    index = library.scan(
        tmp_path / "art", project_root=tmp_path, open_document=lambda path: []
    )

    assert [note for note in index.problems if "unsorted" in note] == [
        "art/unsorted/Stray.psd: 不在 library/ 约定目录下；库文件的包由路径决定"
        "（`library/<包名>/` 或 `library/<包名>.psd`）"
    ]


def test_an_unreadable_kit_is_reported_and_the_others_still_index(tmp_path):
    good = _seed(tmp_path, "Common/UICommon.psd", [])
    _seed(tmp_path, "Bag/Broken.psd", [])

    def opener(path):
        if path.name == "Broken.psd":
            raise OSError("corrupt")
        return [_group("Common #lib", [_group("btn_a", [Fake("@up")])])]

    index = library.scan(
        tmp_path / "art" / "library", project_root=tmp_path, open_document=opener
    )

    assert list(index.components) == ["btn_a"]
    assert any("无法读取" in note for note in index.problems)
    assert good.exists()


def test_an_empty_library_scans_to_an_empty_index(tmp_path):
    index = library.scan(tmp_path / "art" / "library", project_root=tmp_path)

    assert index.components == {}
    assert index.problems == ()


# --- the written index -------------------------------------------------------


def _entry(
    *,
    id: str = "btn",
    package: str = "Common",
    file: str = "art/library/Common/Kit.psd",
    states: tuple[str, ...] = ("up", "down"),
    slots: tuple[str, ...] = ("title",),
    size: tuple[int, int] = (120, 40),
) -> library.ComponentEntry:
    return library.ComponentEntry(
        id=id, package=package, file=file, states=states, slots=slots, size=size
    )


def test_the_index_round_trips_through_disk(tmp_path):
    index = library.LibraryIndex(components={"btn": _entry()}, problems=("note",))

    path = library.write(index, tmp_path / "index.json")
    loaded = library.load(path)

    assert loaded.components["btn"] == _entry()
    assert loaded.problems == ("note",)


def test_the_index_is_byte_identical_for_the_same_input(tmp_path):
    index = library.LibraryIndex(components={"btn": _entry()})

    first = library.write(index, tmp_path / "a.json").read_bytes()
    second = library.write(index, tmp_path / "b.json").read_bytes()

    assert first == second


def test_the_index_is_written_in_a_stable_order(tmp_path):
    index = library.LibraryIndex(
        components={"z_last": _entry(id="z_last"), "a_first": _entry(id="a_first")},
    )

    payload = json.loads(library.write(index, tmp_path / "index.json").read_text("utf-8"))

    assert list(payload["components"]) == ["a_first", "z_last"]
    assert payload["schema"] == library.SCHEMA


def test_an_index_from_another_schema_is_refused(tmp_path):
    path = tmp_path / "index.json"
    path.write_text(json.dumps({"schema": "something/2"}), encoding="utf-8")

    with pytest.raises(ValueError, match="not a"):
        library.load(path)


def test_an_unreadable_index_is_refused_with_its_path(tmp_path):
    path = tmp_path / "index.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(ValueError, match="unreadable"):
        library.load(path)


# --- the "≥2 references" decision -------------------------------------------


def test_reference_counts_count_places_not_distinct_components():
    """An id linked twice in one screen is two places to keep in step."""
    counts = library.reference_counts(["btn_a", "btn_a", "cell_b"])

    assert counts == {"btn_a": 2, "cell_b": 1}
    assert sorted(key for key, value in counts.items() if value >= 2) == ["btn_a"]


def test_component_id_is_the_source_file_name_without_extension():
    """The id a screen carries is the linked file's stem, not its path."""
    assert library.component_id("btn_common_ck_1.png") == "btn_common_ck_1"
    assert library.component_id("art/library/Common/btn_a.psd") == "btn_a"


def test_the_state_order_used_for_reporting_is_the_marker_language_one():
    assert library.BUTTON_STATES == ("up", "over", "down", "selected", "disabled")
    assert set(library.BUTTON_STATES) <= markers.STATES


def test_a_kit_with_exactly_one_component_does_not_mistake_it_for_the_root():
    """The single-group rule must not swallow a one-component kit.

    Measured against a real PhotoCraft-built kit: ``UICommon.psd`` holding one
    component group plus a Background pixel read as "one top-level group", so the
    group was taken for the document root and its ``@up``/``@down`` pixels for its
    children -- the kit indexed zero components.
    """
    component = _group("btn_small", [Fake("@up"), Fake("@down")])
    layers = [component, Fake("Background", bbox=(0, 0, 800, 400))]

    assert [group.name for group in library.component_groups(layers)] == ["btn_small"]


def test_a_container_root_is_still_transparent():
    """A root whose children are groups is a container, not a component."""
    layers = [_group("UICommon", [_group("btn_a", [Fake("@up")])])]

    assert [group.name for group in library.component_groups(layers)] == ["btn_a"]


# --- a component may be a smart object ---------------------------------------
#
# Measured against the two kits in this repository (2026-11-08): every component
# of ``art/library/通用按钮库.psd`` is a smart object, and so is ``art/library/Shared.psb``'s.
# The index only accepted groups, so both kits indexed zero components while the
# IR engine already produced six and one.  A smart object is therefore a
# component candidate too, and what it declares (states, slots) lives *inside*
# the object, so reading it needs the object's internal document.


class SmartObject:
    """A smart-object layer: its own box, and an internal document behind a call.

    Mirrors the one thing ``psd-tools`` gives us (``layer.smart_object.open()``):
    the internal layers are read on demand and can fail, which is why the index
    reports an unreadable object rather than pretending it declares nothing.
    """

    def __init__(
        self, name: str, internals=(), *, bbox=(0, 0, 256, 73), broken=False, payload=None
    ):
        self.name = name
        self.kind = "smartobject"
        self.bbox = bbox
        self._internals = list(internals)
        self._broken = broken
        self.payload = payload
        # psd-tools' shape: `.smart_object.open()` yields the payload bytes and
        # `.smart_object.unique_id` names the definition.  Mimicked rather than
        # simplified, because the reader under test calls exactly those two.
        self.smart_object = _So(self)

    def is_group(self) -> bool:
        return False

    def __iter__(self):
        return iter(())

    def internal_layers(self):
        if self._broken:
            raise ValueError("cannot read the embedded document")
        return self._internals


class _So:
    """The ``layer.smart_object`` psd-tools exposes, for a test layer."""

    def __init__(self, owner: SmartObject):
        self._owner = owner
        self.unique_id = f"uid-{id(owner)}"

    def open(self):
        payload = self._owner.payload
        if payload is None:
            raise ValueError("the object holds no payload")
        return contextlib.nullcontext(io.BytesIO(payload))


def _internals(layer):
    return layer.internal_layers()


def _payload(layer):
    """The bytes a smart object holds, as psd-tools' ``so.open()`` returns them."""
    return layer.payload


@pytest.fixture()
def _so_layer():
    """A layer whose smart object opens the given bytes, as psd-tools does."""

    class FakeSmartObject:
        def __init__(self, payload):
            self._payload = payload

        def open(self):
            return contextlib.nullcontext(io.BytesIO(self._payload))

    class SoLayer:
        def __init__(self, payload):
            self.smart_object = FakeSmartObject(payload)

    return SoLayer


def test_a_smart_object_in_a_kit_is_a_component():
    layers = [SmartObject("btn_common_33#btn")]

    entries, problems = library.components_of(
        layers, package="Common", file="Kit.psd", internals=_internals
    )

    assert [entry.id for entry in entries] == ["btn_common_33"]
    assert entries[0].size == (256, 73)
    assert entries[0].package == "Common"
    assert problems == []


def test_a_smart_object_declares_its_states_inside_itself():
    """The state artwork of a smart-object component is not one of its children."""
    component = SmartObject(
        "btn#btn",
        internals=[Fake("normal@up"), Fake("down@down"), Fake("enable@disabled")],
    )

    entries, _ = library.components_of(
        [component], package="Common", file="Kit.psd", container=False, internals=_internals
    )

    assert entries[0].states == ("up", "down", "disabled")


def test_a_smart_object_declares_its_slots_inside_itself():
    component = SmartObject(
        "btn#btn",
        internals=[Fake("底图@up"), Fake("文字 #slot=title"), Fake("图标 #slot=icon")],
    )

    entries, _ = library.components_of(
        [component], package="Common", file="Kit.psd", container=False, internals=_internals
    )

    assert entries[0].slots == ("icon", "title")


def test_a_flattened_smart_object_declares_nothing():
    """A single-pixel internal document is common and is not a defect.

    Measured: five of the six components of ``art/library/通用按钮库.psd`` hold one
    flattened pixel, so they declare no states.  Reporting them as broken buttons
    would be noise; declaring nothing is the truth.
    """
    component = SmartObject("btn#btn", internals=[Fake("btn#btn")])

    entries, _ = library.components_of(
        [component], package="Common", file="Kit.psd", container=False, internals=_internals
    )

    assert entries[0].states == ()
    assert entries[0].slots == ()


def test_an_unreadable_smart_object_is_reported_not_silently_empty():
    component = SmartObject("btn#btn", broken=True)

    entries, problems = library.components_of(
        [component], package="Common", file="Kit.psd", container=False, internals=_internals
    )

    # It still has pixels, so it is still a component; only what it declares is
    # unknown, and that has to be visible rather than indistinguishable from a
    # component that declares nothing.
    assert [entry.id for entry in entries] == ["btn"]
    assert entries[0].states == ()
    assert any("btn" in note and "智能对象" in note for note in problems)


def test_a_group_component_still_reads_its_own_children():
    """Adding the smart-object path must not reroute the group path to internals."""
    component = _group("btn_a", [Fake("@up"), Fake("@down")])

    entries, _ = library.components_of(
        [component],
        package="Common",
        file="Kit.psd",
        container=False,
        internals=lambda layer: pytest.fail("a group has no internal document"),
    )

    assert entries[0].states == ("up", "down")


def test_a_kit_saved_as_psb_is_indexed(tmp_path):
    """The library's own file is a .psb in this repository, and was skipped silently."""
    kit = _seed(tmp_path, "Common/Shared.psb", [])
    layers = [SmartObject("Button #btn")]

    index = library.scan(
        tmp_path / "art" / "library",
        project_root=tmp_path,
        open_document=lambda path: layers,
    )

    assert kit.is_file()
    assert list(index.components) == ["Button"]


def test_a_wrapper_group_inside_a_smart_object_is_looked_through():
    """Photoshop wraps the object's content in a group named after the object.

    Measured on ``art/library/Shared.psb``: the component's internals are one
    ``Button`` group holding ``底图@up`` and ``#slot=title``, so reading only the
    internal document's root declares nothing.
    """
    component = SmartObject(
        "Button #btn",
        internals=[_group("Button #btn", [Fake("底图@up"), Fake("文字 #slot=title")])],
    )

    entries, _ = library.components_of(
        [component], package="Shared", file="Shared.psb", container=False, internals=_internals
    )

    assert entries[0].states == ("up",)
    assert entries[0].slots == ("title",)


def test_a_smart_object_holding_a_picture_cannot_declare_anything(_so_layer):
    """An embedded PNG is a flattened component, not a broken document.

    Measured on ``psd/new/按钮合集.psd``: its smart objects embed
    ``btn_common_10.png``, which psd-tools refuses to open as a document.  That
    is not a defect to report -- a picture declares no states.
    """
    assert library._open_internal_layers(_so_layer(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)) == ()


def test_a_smart_object_that_looks_like_a_document_but_is_not_is_reported(_so_layer):
    """A damaged PSD must not look like a component that declares nothing."""
    assert library._open_internal_layers(_so_layer(b"8BPS" + b"\x00" * 64)) is None


# --- the bridge a copied component is resolved through ------------------------
#
# A screen that copies a component out of a kit gets a *new* smart-object uuid
# (measured: Photoshop assigns one on cross-document copy), so the uuid cannot
# bridge the two documents.  What does survive the copy is the payload: measured
# byte-identical (sha256 6f373988...) between the kit's object and its copy.  The
# index therefore records both, and a screen resolves a copy by the hash.


def test_a_smart_object_component_records_the_uid_that_defines_it():
    component = SmartObject("btn#btn")

    entries, _ = library.components_of(
        [component], package="Common", file="Kit.psd", container=False, internals=_internals
    )

    assert entries[0].uid.startswith("so:")


def test_a_smart_object_component_records_the_hash_of_its_payload():
    component = SmartObject("btn#btn", internals=[Fake("btn#btn")], payload=b"8BPS" + b"\x00" * 60)

    entries, _ = library.components_of(
        [component], package="Common", file="Kit.psd", container=False, internals=_internals
    )

    assert len(entries[0].content_hash) == 64
    assert all(character in "0123456789abcdef" for character in entries[0].content_hash)


def test_a_group_component_records_no_uid_but_does_record_a_fingerprint():
    """A group has no smart-object uid; its bridge is the structure instead.

    Rewriting a group's uid would forge identity the document owns -- the uid is
    `<doc>:layer:<lyid>` and Photoshop assigns a fresh one on paste -- so the
    build redirects a matching group rather than renaming it.
    """
    entries, _ = library.components_of(
        [_group("btn_a", [Fake("@up")])],
        package="Common",
        file="Kit.psd",
        container=False,
        internals=_internals,
    )

    assert entries[0].uid == ""
    assert len(entries[0].content_hash) == 64


def test_the_hash_of_a_copy_matches_the_hash_of_the_kit_component(tmp_path):
    """The property the whole resolution rests on, asserted rather than assumed."""
    payload = b"8BPS" + b"\x00" * 60
    kit = SmartObject("btn#btn", internals=[Fake("btn#btn")], payload=payload)
    copy = SmartObject("btn 副本", internals=[Fake("btn#btn")], payload=payload)

    kit_entries, _ = library.components_of(
        [kit], package="Common", file="Kit.psd", container=False, internals=_internals
    )
    copy_entries, _ = library.components_of(
        [copy], package="Common", file="Shop.psd", container=False, internals=_internals
    )

    assert kit_entries[0].content_hash == copy_entries[0].content_hash
    # The uuid differs, which is exactly why the hash is the bridge.
    assert kit_entries[0].uid != copy_entries[0].uid


def test_the_index_answers_which_component_a_payload_belongs_to():
    """A copy is recognised by its bytes; the index is where that answer lives."""
    kit = SmartObject("btn#btn", internals=[Fake("btn#btn")], payload=b"8BPS" + b"\x00" * 60)
    entries, _ = library.components_of(
        [kit], package="Common", file="Kit.psd", container=False, internals=_internals
    )
    index = library.LibraryIndex(components={entry.id: entry for entry in entries})

    assert index.by_content_hash()[entries[0].content_hash].id == "btn"


def test_every_component_form_is_in_the_hash_table():
    """Both bridges land in one table: a caller asks "who is this content?" once."""
    grouped, _ = library.components_of(
        [_group("btn_a", [Fake("@up")])],
        package="Common",
        file="Kit.psd",
        container=False,
        internals=_internals,
    )
    index = library.LibraryIndex(components={entry.id: entry for entry in grouped})

    assert index.by_content_hash()[grouped[0].content_hash].id == "btn_a"


# --- a component drawn as a group is bridged by its structure -----------------
#
# A group copy cannot be bridged by uid: its uid is `<doc>:layer:<lyid>`, assigned
# by Photoshop, and rewriting it would rewrite identity that the document owns.
# What survives a cross-document copy is the *content*: measured on a real
# Photoshop copy, the child layer names, their visibility, their boxes and their
# pixels all arrive unchanged.  So a group's fingerprint is built from exactly
# those, and the build redirects a matching group instead of renaming it.


def _group_with(name, children):
    return _group(name, children)


def test_a_group_component_records_a_fingerprint():
    entries, _ = library.components_of(
        [_group("btn_a", [Fake("@up"), Fake("@down")])],
        package="Common",
        file="Kit.psd",
        container=False,
    )

    assert len(entries[0].content_hash) == 64


def test_a_group_fingerprint_ignores_the_marker_tokens_in_child_names():
    """`底图@up` and `底图@down` are what the artist wrote; the markers are ours."""
    plain, _ = library.components_of(
        [_group("btn_a", [Fake("bg@up"), Fake("bg@down")])],
        package="Common", file="Kit.psd", container=False,
    )
    named, _ = library.components_of(
        [_group("btn_a", [Fake("bg @up"), Fake("bg @down")])],
        package="Common", file="Kit.psd", container=False,
    )

    assert plain[0].content_hash == named[0].content_hash


def test_an_override_layer_is_not_part_of_a_group_component_fingerprint():
    """`#override=title` sits inside the instance, not inside the component.

    Measured on a real paste: a copy of a kit component that carries an
    instance override stopped fingerprinting as that component, so the build
    drew it twice as a plain group instead of referencing the kit -- and the
    override, which only a reference can carry, became unreachable from every
    direction at once.
    """
    plain, _ = library.components_of(
        [_group("btn_a", [Fake("bg"), Fake("label #slot=title")])],
        package="Common", file="Kit.psd", container=False,
    )
    overridden, _ = library.components_of(
        [
            _group(
                "btn_a",
                [Fake("bg"), Fake("label #slot=title"), Fake("覆盖 #override=title")],
            )
        ],
        package="Common", file="Kit.psd", container=False,
    )

    assert plain[0].content_hash == overridden[0].content_hash


def test_two_groups_with_different_children_do_not_share_a_fingerprint():
    first, _ = library.components_of(
        [_group("btn_a", [Fake("@up", bbox=(0, 0, 10, 10))])],
        package="Common", file="Kit.psd", container=False,
    )
    second, _ = library.components_of(
        [_group("btn_a", [Fake("@up", bbox=(0, 0, 20, 10))])],
        package="Common", file="Kit.psd", container=False,
    )

    assert first[0].content_hash != second[0].content_hash


def test_the_fingerprint_does_not_depend_on_child_order():
    """A copy may arrive with its children reordered; that is not a new component."""
    forward, _ = library.components_of(
        [_group("btn_a", [Fake("a", bbox=(0, 0, 5, 5)), Fake("b", bbox=(5, 0, 10, 5))])],
        package="Common", file="Kit.psd", container=False,
    )
    backward, _ = library.components_of(
        [_group("btn_a", [Fake("b", bbox=(5, 0, 10, 5)), Fake("a", bbox=(0, 0, 5, 5))])],
        package="Common", file="Kit.psd", container=False,
    )

    assert forward[0].content_hash == backward[0].content_hash


# --- three ways a copied group relates to a kit component ---------------------
# Identity comes from content, never from a name.  A copy is one of: the same
# content (a fingerprint hit), the same structure with retyped captions (a shape
# hit plus a text diff), or something else -- in which case it stays the screen's
# own group and the build says why.


class _Ink(Fake):
    """A leaf with pixels, and a caption when it is a text layer.

    ``ink`` is what the fingerprints read and ``text`` what the artist typed, so
    two leaves with the same ``ink`` are the same artwork whatever they say.
    """

    def __init__(
        self,
        name: str,
        *,
        ink: bytes = b"\x00",
        text: str | None = None,
        font: str = "PingFang SC",
        **rest,
    ):
        super().__init__(name, kind="type" if text is not None else "pixel", **rest)
        self._ink = ink
        self.text = {"text": text, "font": font} if text is not None else None

    def topil(self):
        return Image.frombytes("L", (1, 1), self._ink)


def _button(caption: str = "OK", *, ink: bytes = b"\x01", font: str = "PingFang SC"):
    """One button: artwork, plus a caption a generator can address by slot."""
    letters = b"\x02" if caption == "OK" else b"\x03"
    return _group(
        "btn_ok",
        [
            _Ink("bg", ink=ink),
            _Ink("title #slot=title", ink=letters, text=caption, font=font),
        ],
    )


def test_a_retyped_caption_is_the_same_component():
    """The designer duplicated a kit button and typed `确认`.  That is an override."""
    kit = _button("OK")
    copy = _button("确认")

    # The pixels differ, so the content digest says they are different things...
    assert library.group_fingerprint(kit) != library.group_fingerprint(copy)
    # ...and the structure says they are the same thing.
    assert library.group_shape(kit) == library.group_shape(copy)
    assert library.text_differences(copy, kit) == {"title": "确认"}


def test_a_caption_on_a_layer_with_no_slot_is_not_addressable():
    """An override needs a slot name; without one there is nothing to key it by."""
    kit = _group("btn_ok", [_Ink("bg", ink=b"\x01"), _Ink("title", ink=b"\x02", text="OK")])
    copy = _group("btn_ok", [_Ink("bg", ink=b"\x01"), _Ink("title", ink=b"\x03", text="确认")])

    assert library.group_shape(kit) == library.group_shape(copy)
    assert library.text_differences(copy, kit) is None


def test_a_caption_with_a_new_style_is_an_art_edit():
    """Wording and its look are two edits; only the wording is an override."""
    kit = _button("OK")
    copy = _button("确认", font="PingFang SC Heavy")

    assert library.group_shape(kit) == library.group_shape(copy)
    assert library.text_differences(copy, kit) is None


def test_a_changed_picture_is_an_art_edit():
    """Pixels under the words are artwork: drawing the kit's over it would be wrong."""
    kit = _button("OK")
    copy = _button("OK", ink=b"\x05")

    assert library.group_shape(kit) == library.group_shape(copy)
    assert library.group_fingerprint(kit) != library.group_fingerprint(copy)
    assert library.text_differences(copy, kit) is None


def test_a_shifted_child_is_an_art_edit():
    """Layout is structure: moving a child changes the shape, so it is not a copy."""
    kit = _group("btn_ok", [_Ink("bg", bbox=(0, 0, 10, 10))])
    copy = _group("btn_ok", [_Ink("bg", bbox=(4, 0, 14, 10))])

    assert library.group_shape(kit) != library.group_shape(copy)
    assert library.text_differences(copy, kit) is None


def test_a_shape_hit_across_nested_groups_finds_the_caption():
    """The caption may sit two groups down; the diff walks the whole tree."""

    def build_with(caption: str):
        letters = b"\x02" if caption == "a" else b"\x03"
        return _group(
            "card",
            [
                _group("head", [_Ink("bg", ink=b"\x01")]),
                _group("foot", [_Ink("label #slot=note", ink=letters, text=caption)]),
            ],
        )

    kit, copy = build_with("a"), build_with("b")

    assert library.group_shape(kit) == library.group_shape(copy)
    assert library.text_differences(copy, kit) == {"note": "b"}


def test_declarations_report_what_a_group_component_offers():
    """A copy needs its kit's states and slots without reopening the kit."""
    states, slots = library.declarations(
        _group(
            "btn_ok",
            [
                _Ink("bg@up", ink=b"\x01"),
                _Ink("bg@down", ink=b"\x02", visible=False),
                _Ink("title #slot=title", ink=b"\x03", text="OK"),
            ],
        )
    )

    assert states == ("up", "down")
    assert slots == ("title",)


def test_the_shape_of_an_unrelated_group_is_not_a_hit():
    kit = _group("btn_ok", [_Ink("bg", ink=b"\x01"), _Ink("title #slot=title", text="OK")])
    other = _group("panel", [_Ink("plate", ink=b"\x01")])

    assert library.group_shape(kit) != library.group_shape(other)

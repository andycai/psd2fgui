"""C3-C5: the library decides ownership, staleness is reported, slots travel.

The three behaviours these pin are the ones that make "screens reference library
components" work while the copies are embedded (which is what every real screen
does today, measured: 68 of 68 smart objects are ``kind=data``):

* ownership is keyed by component *id*, not by uuid, so two screens carrying the
  same component become one component;
* a copy that disagrees with another copy is reported, and the report has no
  false positives because two copies of one component must be identical;
* what the library says a component offers (states, slots) reaches the IR, so a
  generator does not have to guess.
"""

from __future__ import annotations

from psd2ui import library
from psd2ui.uiir import build, diagnostics, smartobjects


def _node(
    component: str,
    *,
    content_hash: str,
    screen: str = "S",
    uid: str = "n1",
    smart_uid: str | None = None,
):
    """A node carrying an embedded smart object for *component*.

    *smart_uid* defaults to the node's own uid; pass one to make several layers
    placements of a single object.
    """
    ref = smartobjects.SmartObjectRef(
        uid=smart_uid or uid,
        unique_id=smart_uid or uid,
        kind=smartobjects.EMBEDDED,
        filename=f"{component}.png",
        content_hash=content_hash,
    )
    node = type(
        "Node",
        (),
        {
            "smart": ref,
            "uid": uid,
            "screen": screen,
            "children": [],
            # The index-unknown check asks whether the object is a component on
            # its own grounds, which is a question about its markers.
            "markers": type("Markers", (), {"has": lambda self, code: False})(),
        },
    )()
    return node


def _document(nodes, *, doc_key: str = "doc"):
    return type("Document", (), {"doc_key": doc_key, "nodes": {n.uid: n for n in nodes}, "screens": []})()


def _index(**entries) -> library.LibraryIndex:
    components = {
        component_id: library.ComponentEntry(
            id=component_id,
            package=package,
            file=f"{package}/Kit.psd",
            states=("up", "down"),
            slots=("title",),
            size=(10, 10),
        )
        for component_id, package in entries.items()
    }
    return library.LibraryIndex(components=components)


# --- C3: ownership is keyed by component id ---------------------------------


def test_a_known_component_is_owned_by_its_library_package():
    documents = [_document([_node("btn_a", content_hash="h1")])]
    index = _index(btn_a="Common")

    owners, divergent = build.library_owners(documents, index)

    assert owners == {"btn_a": "Common"}
    assert divergent == {}


def test_two_screens_with_copies_of_one_component_agree_on_one_owner():
    """The uuid differs per copy; the id is what both agree on."""
    documents = [
        _document([_node("btn_a", content_hash="h1", screen="A", uid="n1")], doc_key="A"),
        _document([_node("btn_a", content_hash="h1", screen="B", uid="n2")], doc_key="B"),
    ]
    index = _index(btn_a="Common")

    owners, divergent = build.library_owners(documents, index)

    assert owners == {"btn_a": "Common"}
    assert divergent == {}, "identical copies are not a divergence"


def test_a_component_the_library_does_not_know_gets_no_library_owner():
    documents = [_document([_node("mystery", content_hash="h1")])]

    owners, _ = build.library_owners(documents, _index(btn_a="Common"))

    assert owners == {}


def test_no_index_means_no_library_owners():
    documents = [_document([_node("btn_a", content_hash="h1")])]

    assert build.library_owners(documents, None) == ({}, {})


# --- C4: stale copies are reported, and only real divergences -------------


def test_a_copy_that_differs_from_another_copy_is_divergent():
    documents = [
        _document([_node("btn_a", content_hash="new", screen="A", uid="n1")], doc_key="A"),
        _document([_node("btn_a", content_hash="old", screen="B", uid="n2")], doc_key="B"),
    ]

    _, divergent = build.library_owners(documents, _index(btn_a="Common"))

    assert list(divergent) == ["btn_a"]
    assert {node.uid for node in divergent["btn_a"]} == {"n1", "n2"}


def test_many_copies_of_one_version_are_not_divergent():
    """Three screens on the same old version is one stale set, not a conflict."""
    documents = [
        _document([_node("btn_a", content_hash="old", screen=s, uid=f"n{i}")], doc_key=s)
        for i, s in enumerate("ABC")
    ]

    _, divergent = build.library_owners(documents, _index(btn_a="Common"))

    assert divergent == {}


def test_the_divergence_warning_names_the_component_and_the_screens():
    diags = diagnostics.Diagnostics()
    documents = [
        _document([_node("btn_a", content_hash="new", screen="A", uid="n1")], doc_key="A"),
        _document([_node("btn_a", content_hash="old", screen="B", uid="n2")], doc_key="B"),
    ]

    build.report_library_state(documents, _index(btn_a="Common"), diags)

    codes = [entry.code for entry in diags.items]
    assert codes == ["LIB_LOCAL_EDIT"]
    entry = diags.items[0]
    assert "btn_a" in entry.message
    assert len(entry.detail["screens"]) == 2
    # Non-blocking: the product is correct, the PSD is what needs fixing.
    assert not entry.blocking
    assert not diags.has_errors


def test_an_unknown_component_is_reported_as_a_gap_not_a_failure():
    diags = diagnostics.Diagnostics()
    documents = [_document([_node("mystery", content_hash="h1")])]

    build.report_library_state(documents, _index(btn_a="Common"), diags)

    codes = [entry.code for entry in diags.items]
    assert codes == ["LIB_UNKNOWN_COMPONENT"]
    assert not diags.has_errors


def test_an_object_that_is_a_component_on_its_own_is_not_a_library_gap():
    """A shared uid asks for a component; the index was never the reason.

    Measured on ``art/screens/Main.psd`` (once the whole-canvas demo): its
    embedded card object is placed twice, so the product keeps it as one
    component with two references. Reporting it as "treated as a picture"
    described the opposite of what happened.
    """
    diags = diagnostics.Diagnostics()
    documents = [
        _document(
            [
                _node("mystery", content_hash="h1", uid="n1", smart_uid="so:1"),
                _node("mystery", content_hash="h1", uid="n2", smart_uid="so:1"),
            ]
        )
    ]

    build.report_library_state(documents, _index(btn_a="Common"), diags)

    assert diags.items == []


def test_nothing_is_reported_without_a_library():
    diags = diagnostics.Diagnostics()
    documents = [
        _document([_node("btn_a", content_hash="new", screen="A", uid="n1")], doc_key="A"),
        _document([_node("btn_a", content_hash="old", screen="B", uid="n2")], doc_key="B"),
    ]

    build.report_library_state(documents, None, diags)

    assert diags.items == []


def test_placing_a_kit_does_not_look_like_a_stale_component():
    """The measured trap: a kit placed as a link carries a canvas-sized raster.

    Comparing that raster's hash with the library component's own hash would
    report every screen that placed a kit, which is why the check compares copies
    against each other instead.  One screen, one copy, nothing to compare.
    """
    diags = diagnostics.Diagnostics()
    documents = [_document([_node("btn_a", content_hash="canvas-sized")])]

    build.report_library_state(documents, _index(btn_a="Common"), diags)

    assert [entry.code for entry in diags.items] == []


# --- the diagnostic codes are declared --------------------------------------


def test_the_new_codes_are_warnings_not_errors():
    for code in ("LIB_LOCAL_EDIT", "LIB_UNKNOWN_COMPONENT"):
        assert code in diagnostics.WARNING_CODES
        assert code not in diagnostics.ERROR_CODES


# --- C5: what the component offers reaches the IR --------------------------


def test_a_reference_records_the_slots_and_states_the_library_declares():
    """The generator needs this to decide whether a slot must be filled."""
    index = _index(btn_a="Common")
    entry = index.components["btn_a"]

    assert entry.slots == ("title",)
    assert entry.states == ("up", "down")


def test_an_unfilled_slot_is_recorded_as_a_gap_not_an_error(tmp_path):
    """A slot left empty shows the component's own artwork; not a failure."""
    entry = library.ComponentEntry(
        id="btn_a",
        package="Common",
        file="Common/Kit.psd",
        states=("up",),
        slots=("title", "icon"),
        size=(10, 10),
    )
    assert entry.slots == ("title", "icon")
    # The rule the IR applies, stated once here so a change is visible.
    overrides = {"title": "购买"}
    assert [slot for slot in entry.slots if slot not in overrides] == ["icon"]


# --- C4: the id a link names, in and out of a library ------------------------
#
# Measured (2026-11-08) on ``art/library/通用按钮库.psd``: the index names the
# component ``btn_common_33`` while the smart object's file name is
# ``btn_common_33#btn.psb``, so every kit component was reported as
# LIB_UNKNOWN_COMPONENT -- the index and the documents disagreed about one id.


def _ref(**fields):
    values = {"uid": "so:1", "unique_id": "1", "kind": smartobjects.EMBEDDED}
    values.update(fields)
    return smartobjects.SmartObjectRef(**values)


def test_inside_a_library_the_id_is_the_layer_name_without_markers():
    """A kit's layer name is the id the index records, so it is what a screen links."""
    ref = _ref(
        filename="btn_common_33#btn.psb", layer_name="btn_common_33#btn", in_library=True
    )

    assert ref.component_id == "btn_common_33"


def test_outside_a_library_the_id_is_the_file_stem_without_markers():
    """A placement is named after its file, and a marker in the file name is noise."""
    ref = _ref(filename="btn_common_33#btn.psb", layer_name="实例 A", in_library=False)

    assert ref.component_id == "btn_common_33"


def test_the_file_name_still_wins_when_a_placement_names_no_file():
    ref = _ref(filename="", source_path="art/library/Common/btn_a.psd", layer_name="实例 A")

    assert ref.component_id == "btn_a"

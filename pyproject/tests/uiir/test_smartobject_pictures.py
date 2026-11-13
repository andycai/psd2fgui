"""A smart object draws the picture it was placed as.

``psd/new/按钮合集.psd`` is 330 smart-object layers on one canvas, each named
``btn_xxx#btn`` and grouped under ``CommonButtons#lib``: the glued marker makes
them components of that library.  Before the fix
every instance was turned into a component reference, and the component it named
had no body: measured on that file, ``uiir --assets`` wrote 0 resources and the
FGUI stage wrote 330 component descriptions whose ``<displayList/>`` was empty.
The screen drew 330 references to blank components -- no picture anywhere.

The rule (``docs/psd-spec.md`` §2.4.8/2.4.9): a smart object is a picture unless
something asks for reuse -- a marker on the layer, a uid another layer shares, or
a component id the library index knows.  A component built this way must carry
its own picture in the body, and the smart-object record (uid, definition,
content hash) stays beside the picture rather than being replaced by it.

The corpus is not vendored, so the two end-to-end tests skip on a checkout that
does not carry it; the predicate test runs everywhere.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from psd2ui.generate.fgui_ir import generator
from psd2ui.uiir import assets as asset_slice
from psd2ui.uiir import build, markers, smartobjects

REPO_ROOT = Path(__file__).resolve().parents[3]
BUTTONS_PSD = REPO_ROOT / "art" / "screens" / "按钮合集.psd"

needs_corpus = pytest.mark.skipif(
    not BUTTONS_PSD.is_file(), reason="psd/new/按钮合集.psd 不在工作区（未随仓库分发）"
)


@pytest.fixture(scope="module")
def sliced(tmp_path_factory) -> tuple[build.Built, Path]:
    """The real document built and sliced once, as the ``uiir --assets`` run does."""
    out = tmp_path_factory.mktemp("buttons-run")
    result = build.build(BUTTONS_PSD, project_root=REPO_ROOT)
    result.payload["assets"] = asset_slice.slice_document(result.documents[0], out)
    build.write(result, out)
    return result, out


def _smart_nodes(result: build.Built) -> list:
    return [node for node in result.documents[0].nodes.values() if node.kind == "smartobject"]


def _display_list(path: Path):
    """The displayList of a description this test's generator just wrote.

    The input never leaves the test, so the entity-expansion hazard ``S314``
    guards against has no attacker here; reading it back is the assertion.
    """
    return ET.parse(path).getroot().find("displayList")  # noqa: S314 - local file, written here


@needs_corpus
def test_an_unmarked_unshared_smart_object_slices_as_a_picture(sliced):
    """resources > 0 and every smart-object layer keeps its own picture.

    The sample is a button library: every layer carries ``#btn`` glued to its
    name, so each one is a component and the references are expected.  What the
    defect was and still must not come back is that the component has *no*
    picture: 330 layers and 0 resources, or 330 blank bodies.
    """
    result, _ = sliced
    payload = result.payload
    joined = asset_slice.resources_by_node(payload["assets"])
    nodes = _smart_nodes(result)
    assert nodes, "the sample is a smart-object document"

    # The whole defect in one assertion: 330 layers, no picture at all.
    assert payload["assets"]["resources"], "智能对象没有切出任何一张图"

    # 出图 + 保留 SO 结构：both records, not one instead of the other.
    for node in nodes:
        assert node.uid in joined, f"{node.name} 没有图"
        assert node.smart is not None
        recorded = payload["documents"][0]["nodes"][node.uid]["smart_object"]
        assert recorded["uid"] == node.smart.uid
        assert recorded["content_hash"] == node.smart.content_hash

    images = [record for record in payload["elements"].values() if record["kind"] == "image"]
    assert {str(record["uid"]) for record in images} >= {node.uid for node in nodes}


@needs_corpus
def test_no_component_description_is_written_with_an_empty_display_list(sliced, tmp_path):
    """The generated package has no blank body: the failure the user sees."""
    _, run_dir = sliced
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        generator.generate(run_dir, "fguiproject")
    package = tmp_path / "fguiproject" / "assets" / "CommonButtons"
    # The interface's own description sits at the package root; anything else a
    # document contributes is under components/.
    files = sorted(
        path
        for path in (*package.glob("*.xml"), *package.glob("components/*.xml"))
        if path.name != "package.xml"
    )
    assert files, "没有写出任何组件描述"
    empty: list[str] = []
    for path in files:
        display = _display_list(path)
        if display is None or len(display) == 0:
            empty.append(path.name)
    assert empty == [], f"空的 <displayList/>：{empty}"
    assert list((package / "images").glob("*.png")), "界面一个图都没有打包"


# --- what makes a smart object a component, without a document ---------------


def _node(name: str, uid: str = "so:1", component: str = "") -> SimpleNamespace:
    ref = smartobjects.SmartObjectRef(
        uid=uid,
        unique_id=uid.removeprefix("so:"),
        kind=smartobjects.EMBEDDED,
        filename=f"{component}.png" if component else "",
        content_hash="hash",
    )
    return SimpleNamespace(smart=ref, markers=markers.parse(name))


def test_a_shared_uid_or_a_marker_is_what_asks_for_reuse():
    """A lone, unmarked object is a picture; reuse has to be asked for."""
    alone = {"so:1": 1}

    assert not build.smart_object_is_component(
        _node("button"), instances=alone, known_component_ids=()
    )
    # A marker is the artist asking for a control.
    assert build.smart_object_is_component(
        _node("button #btn"), instances=alone, known_component_ids=()
    )
    assert build.smart_object_is_component(
        _node("button #comp"), instances=alone, known_component_ids=()
    )
    # A uid several layers share is reuse even without a marker.
    assert build.smart_object_is_component(
        _node("button"), instances={"so:1": 2}, known_component_ids=()
    )
    # A component the library index knows is owned by that library package.
    assert build.smart_object_is_component(
        _node("button", component="btn_common"),
        instances=alone,
        known_component_ids={"btn_common"},
    )
    # A nine-slice marker asks for stretching, not for a component, and a state
    # marker is how a state layer is drawn -- neither is a reuse request.
    assert not build.smart_object_is_component(
        _node("panel #9"), instances=alone, known_component_ids=()
    )
    assert not build.smart_object_is_component(
        _node("panel@down"), instances=alone, known_component_ids=()
    )
    # An id the index does not know is not an owner: without the index the run
    # has no library to resolve against, and the layer stays a picture.
    assert not build.smart_object_is_component(
        _node("button", component="btn_common"),
        instances=alone,
        known_component_ids={"other"},
    )


# --- a kit's smart-object child is a component, index or no index ------------
#
# Measured (2026-11-08) on art/library/通用按钮库.psd with the layer markers removed:
# six smart objects directly under `CommonButtons#lib`, one instance each, no
# marker.  Without --library-index the IR reported 0 components and 6 pictures;
# with it, 6 components.  The same file must not mean two different things
# depending on whether a caller happened to pass an index: being a direct child
# of a #lib group is what makes it a component.


def _kit_document(*, marked: bool):
    """A document whose #lib group holds one unmarked smart object.

    Built from the real ``UiNode``/``Screen`` shapes rather than from a PSD:
    psd-tools cannot write a smart object, and the rule under test is about
    where the layer sits, not about the file's bytes.
    """
    from psd2ui.uiir import document as document_module
    from psd2ui.uiir import identity, screens

    scope_uid = "kit:layer:1"
    child_uid = "kit:layer:2"
    container = document_module.UiNode(
        uid=scope_uid,
        layer_id=1,
        raw_name="Kit #lib",
        name="Kit",
        kind="group",
        bbox=(0, 0, 200, 100),
        visible=True,
        opacity=255,
        fill_opacity=255,
        blend_mode="normal",
        parent=None,
        children=[child_uid],
        markers=markers.parse("Kit #lib"),
        depth=0,
    )
    child = document_module.UiNode(
        uid=child_uid,
        layer_id=2,
        raw_name="Button #btn" if marked else "Button",
        name="Button",
        kind="smartobject",
        bbox=(0, 0, 180, 56),
        visible=True,
        opacity=255,
        fill_opacity=255,
        blend_mode="normal",
        parent=scope_uid,
        children=[],
        markers=markers.parse("Button #btn" if marked else "Button"),
        depth=1,
    )
    child.smart = smartobjects.SmartObjectRef(
        uid="so:kit-button",
        unique_id="kit-button",
        kind=smartobjects.EMBEDDED,
        filename="Button.psb",
        content_hash="hash",
    )
    child.screen = "Kit"
    container.screen = "Kit"
    doc = document_module.Document(
        doc_key="kit",
        path=Path("/nonexistent/kit.psd"),
        source="kit.psd",
        content_hash="h",
        size=(200, 100),
        nodes={scope_uid: container, child_uid: child},
        root=[scope_uid],
        screens=[
            screens.Screen(
                name="Kit",
                package="Kit",
                doc_key="kit",
                layer_uid=scope_uid,
                bbox=(0, 0, 200, 100),
                source="lib-marker",
                kind=screens.LIBRARY_PACKAGE,
            )
        ],
        layer_audit=identity.LayerIds(),
        skipped=[],
        definitions=[],
        links=[child.smart],
        uids={1: scope_uid, 2: child_uid},
        fallback=False,
        flatten=(),
    )
    return doc, container, child


def _payload_of(doc):
    from psd2ui.uiir import build as build_module
    from psd2ui.uiir import config, diagnostics

    settings = config.ProjectConfig(root=Path("/nonexistent"))
    diags = diagnostics.Diagnostics()
    owners = {"so:kit-button": "kit"}
    component_packages = {"so:kit-button": "Kit"}
    return build_module.ir_payload(
        [doc],
        settings,
        build_module.package_graph(
            [doc], owner_packages=component_packages, diags=diags
        ),
        owners,
        component_packages,
        diags,
        backend="psd_tools",
        library_index=None,
    )


def test_a_smart_object_under_a_lib_group_is_a_component_without_any_index():
    doc, _, _ = _kit_document(marked=False)

    payload = _payload_of(doc)

    assert len(payload["components"]) == 1, payload["components"]
    component = next(iter(payload["components"].values()))
    assert component["uid"] == "so:kit-button"
    assert component["package"] == "Kit"
    # A definition, not a placement: nothing in this document places it.
    assert payload["references"] == {}


def test_a_marked_smart_object_under_a_lib_group_is_the_same_one_component():
    """The marker must not produce a second description of the same object."""
    doc, _, _ = _kit_document(marked=True)

    payload = _payload_of(doc)

    assert len(payload["components"]) == 1, payload["components"]


# --- resolving a copy back to the kit it came from ---------------------------
#
# The bridge is the payload hash: measured, a cross-document copy keeps the bytes
# exactly and gets a *new* uuid, so the bytes are the only thing the two
# documents agree on.


def _copy_document(payload_hash: str, *, uid: str = "so:copy"):
    """A screen document holding one copied object with *payload_hash*."""
    from psd2ui.uiir import document as document_module
    from psd2ui.uiir import identity, screens

    scope_uid = "shop:layer:1"
    copy_uid = "shop:layer:4"
    screen = document_module.UiNode(
        uid=scope_uid, layer_id=1, raw_name="Shop #screen", name="Shop", kind="group",
        bbox=(0, 0, 720, 400), visible=True, opacity=255, fill_opacity=255,
        blend_mode="normal", parent=None, children=[copy_uid],
        markers=markers.parse("Shop #screen"), depth=0,
    )
    copy = document_module.UiNode(
        uid=copy_uid, layer_id=4, raw_name="btn#btn", name="btn", kind="smartobject",
        bbox=(316, 149, 572, 222), visible=True, opacity=255, fill_opacity=255,
        blend_mode="normal", parent=scope_uid, children=[],
        markers=markers.parse("btn#btn"), depth=1,
    )
    copy.smart = smartobjects.SmartObjectRef(
        uid=uid, unique_id=uid, kind=smartobjects.EMBEDDED,
        filename="btn.png", content_hash=payload_hash,
    )
    copy.screen = "Shop"
    screen.screen = "Shop"
    return document_module.Document(
        doc_key="Shop", path=Path("/nonexistent/Shop.psd"), source="Shop.psd",
        content_hash="h2", size=(720, 400),
        nodes={scope_uid: screen, copy_uid: copy}, root=[scope_uid],
        screens=[screens.Screen(name="Shop", package="Shop", doc_key="Shop",
                                layer_uid=scope_uid, bbox=(0, 0, 720, 400),
                                source="screen-marker")],
        layer_audit=identity.LayerIds(), skipped=[], definitions=[],
        links=[copy.smart], uids={1: scope_uid, 4: copy_uid},
        fallback=False, flatten=(),
    )


def _ref_of(document, uid: str):
    """The smart-object record of a node, asserting there is one.

    ``UiNode.smart`` is optional because a node need not be an object; these
    tests build ones that are, and saying so once keeps every assertion below
    about the rule instead of about the type.
    """
    ref = document.nodes[uid].smart
    assert ref is not None, f"{uid} is not a smart object"
    return ref


def test_a_copy_takes_the_uid_of_the_kit_component_it_matches():
    from psd2ui.uiir import diagnostics

    kit, _, kit_child = _kit_document(marked=True)
    _ref_of(kit, kit_child.uid).content_hash = "same-bytes"
    shop = _copy_document("same-bytes")

    rewrites = build.resolve_copies([shop], [kit], diagnostics.Diagnostics())

    assert _ref_of(shop, "shop:layer:4").uid == _ref_of(kit, kit_child.uid).uid
    assert len(rewrites) == 1
    assert rewrites[0]["from"] == "so:copy"


def test_a_copy_whose_bytes_match_nothing_keeps_its_own_uid():
    from psd2ui.uiir import diagnostics

    kit, _, kit_child = _kit_document(marked=True)
    _ref_of(kit, kit_child.uid).content_hash = "kit-bytes"
    shop = _copy_document("different-bytes")

    rewrites = build.resolve_copies([shop], [kit], diagnostics.Diagnostics())

    assert _ref_of(shop, "shop:layer:4").uid == "so:copy"
    assert rewrites == []


def test_an_embedded_copy_older_than_the_library_is_reported_by_id():
    """Now that the index holds the component's own hash, staleness is precise.

    The old test compared screens with each other because a *linked* placement
    stores the whole linked file's raster (measured: a 120x40 component placed
    from a 200x100 kit arrives as 200x100), so comparing against the library
    reported every screen that placed a kit.  An *embedded* copy has no such
    ambiguity: its payload is the component.
    """
    from psd2ui.uiir import diagnostics

    shop = _copy_document("old-bytes")
    entry = library_component(id="btn", package="Common", file="Kit.psd", content_hash="new-bytes")
    diags = diagnostics.Diagnostics()

    build.report_library_state([shop], _index_of(entry), diags)

    codes = [item.code for item in diags.items]
    assert "LIB_LOCAL_EDIT" in codes, codes


def test_a_linked_placement_is_not_reported_as_stale():
    """Its payload is the whole linked file, which is never the component's hash."""
    from psd2ui.uiir import diagnostics

    shop = _copy_document("whole-kit-file-bytes")
    _ref_of(shop, "shop:layer:4").kind = smartobjects.EXTERNAL
    entry = library_component(id="btn", package="Common", file="Kit.psd", content_hash="component")
    diags = diagnostics.Diagnostics()

    build.report_library_state([shop], _index_of(entry), diags)

    assert [item.code for item in diags.items] == []


def library_component(**fields):
    from psd2ui import library

    values = {"id": "btn", "package": "Common", "file": "Kit.psd",
              "states": (), "slots": (), "size": (10, 10)}
    values.update(fields)
    return library.ComponentEntry(**values)


def _index_of(*entries):
    from psd2ui import library

    return library.LibraryIndex(components={entry.id: entry for entry in entries})


# --- a kit pulled into the run must contribute its pictures too --------------
#
# Measured by the acceptance reviewer: a Shop build with --library-index wrote 2
# packages and 0 images, so every library component was "structure with no
# picture", `ofgui publish` packed nothing, and the product drew nothing.  The
# slice only walked the root document.


def test_slicing_covers_every_document_the_run_read(tmp_path):
    """One assets block, one picture per pixel node, whichever document it is in."""
    from psd2ui.uiir import assets as asset_slice

    kit, _, _ = _kit_document(marked=True)
    shop = _copy_document("same-bytes")
    # Both documents need a node that actually owns pixels; the pictures come
    # from the layer each node keeps, so a stubbed node is enough to count them.
    for document, uid in ((kit, "kit:layer:2"), (shop, "shop:layer:4")):
        document.nodes[uid].layer = _stub_layer(document.size)

    for document in (kit, shop):
        document.psd = _stub_psd()
    payload = asset_slice.slice_documents([shop, kit], tmp_path)

    for uid in ("kit:layer:2", "shop:layer:4"):
        assert any(usage["node"] == uid for usage in payload["usages"]), payload["usages"]


def _stub_psd():
    """The colour mode the pixel boundary reads; psd-tools names it on its own enum."""

    class Mode:
        name = "RGB"

    class Psd:
        color_mode = Mode()

    return Psd()


def _stub_layer(size):
    """A layer whose pixels are a flat colour: enough to be sliced once."""
    import numpy as np

    class Layer:
        def numpy(self, **_kwargs):
            return np.zeros((size[1], size[0], 4), dtype=np.uint8)

    return Layer()

"""The semantic tree and its identity audit (plan v2 P0-2, P0-3)."""

from __future__ import annotations

from pathlib import Path

from psd_tools import PSDImage

from psd2ui.uiir import build, config, diagnostics, document

from .conftest import REPO_ROOT, make_psd


def walk(psd_path: Path, project_root: Path):
    diags = diagnostics.Diagnostics()
    settings = config.ProjectConfig(root=project_root)
    document = build.read_document(
        psd_path,
        project_root=project_root,
        settings=settings,
        diags=diags,
        depth=0,
    )
    return document, diags


def codes(diags: diagnostics.Diagnostics) -> list[str]:
    return [item.code for item in diags]


def test_the_real_demo_has_an_id_for_every_layer(demo_psd: Path) -> None:
    document, diags = walk(demo_psd, REPO_ROOT)
    assert document.layer_audit.hit_rate == 1.0
    assert document.layer_audit.missing == 0
    assert document.fallback is False
    # Identity, not silence: a style the renderer cannot draw is a separate
    # finding about appearance and must not make this audit look broken.
    assert [code for code in codes(diags) if "LAYER_ID" in code] == []


def test_every_visible_layer_of_the_demo_is_walked(demo_psd: Path) -> None:
    """A sibling loop that short-circuits would silently drop whole subtrees."""
    psd = PSDImage.open(demo_psd)
    visible = {layer.name for layer in psd.descendants() if layer.visible}
    document, _ = walk(demo_psd, REPO_ROOT)
    walked = {node.raw_name for node in document.nodes.values()}
    assert visible <= walked


def test_a_directory_above_the_project_does_not_name_a_package(tmp_path: Path) -> None:
    # The convention is spelled from the project root (§2.7).  Scanning the whole
    # absolute path would let an ancestor that happens to be called `library` or
    # `screens` -- a CI checkout, a home directory -- adopt an unplaced document.
    project = tmp_path / "library" / "project"
    source = make_psd(project / "art" / "unsorted" / "Stray.psd", layers=["bg"])

    document, diags = walk(source, project)

    assert [scope.name for scope in document.screens] == []
    assert "PACKAGE_PATH" in codes(diags)


def test_a_layer_uid_is_derived_from_its_id_not_its_name(demo_psd: Path) -> None:
    from psd2ui.uiir import document as document_module

    psd = PSDImage.open(demo_psd)
    before = document_module.read_document(
        psd,
        path=demo_psd,
        project_root=REPO_ROOT,
        diags=diagnostics.Diagnostics(),
    )
    target = next(layer for layer in psd.descendants() if layer.kind == "pixel")
    old_uid = before.uids[id(target)]
    target.name = "改了个名字"
    after = document_module.read_document(
        psd,
        path=demo_psd,
        project_root=REPO_ROOT,
        diags=diagnostics.Diagnostics(),
    )
    assert after.uids[id(target)] == old_uid


def test_inserting_a_sibling_does_not_move_existing_uids(tmp_path: Path) -> None:
    """The old traversal-order ids shifted here; layer ids must not."""
    root = tmp_path
    path = root / "art" / "screens" / "A.psd"
    make_psd(
        path,
        layers=["a", "b", "c"],
        layer_ids={"a": 11, "b": 12, "c": 13},
    )
    a, _ = walk(path, root)
    make_psd(
        path,
        layers=["inserted", "a", "b", "c"],
        layer_ids={"inserted": 10, "a": 11, "b": 12, "c": 13},
    )
    b, _ = walk(path, root)
    by_name_a = {node.name: node.uid for node in a.nodes.values()}
    by_name_b = {node.name: node.uid for node in b.nodes.values()}
    for name in ("a", "b", "c"):
        assert by_name_a[name] == by_name_b[name]


def test_hiding_a_layer_does_not_move_the_other_uids(tmp_path: Path) -> None:
    path = tmp_path / "art" / "screens" / "Hide.psd"
    make_psd(path, layers=["a", "b", "c"], layer_ids={"a": 61, "b": 62, "c": 63})
    before, _ = walk(path, tmp_path)
    psd = PSDImage.open(path)
    next(layer for layer in psd.descendants() if layer.name == "b").visible = False
    psd.save(path)
    after, _ = walk(path, tmp_path)
    by_name_before = {node.name: node.uid for node in before.nodes.values()}
    by_name_after = {node.name: node.uid for node in after.nodes.values()}
    assert by_name_before["a"] == by_name_after["a"]
    assert by_name_before["c"] == by_name_after["c"]
    assert "b" not in by_name_after


def test_renaming_back_returns_the_same_uid(demo_psd: Path) -> None:
    from psd2ui.uiir import document as document_module

    psd = PSDImage.open(demo_psd)
    target = next(layer for layer in psd.descendants() if layer.kind == "pixel")
    original = target.name
    uids = []
    for name in (original, "临时名字", original):
        target.name = name
        document = document_module.read_document(
            psd,
            path=demo_psd,
            project_root=REPO_ROOT,
            diags=diagnostics.Diagnostics(),
        )
        uids.append(document.uids[id(target)])
    assert len(set(uids)) == 1


def test_text_is_preserved_on_its_layer(demo_psd: Path) -> None:
    document, _ = walk(demo_psd, REPO_ROOT)
    texts = [node for node in document.nodes.values() if node.kind == "type"]
    assert texts
    first = texts[0]
    assert first.text is not None
    assert first.text["text"]
    assert first.text["font"]
    assert first.text["font_size"] > 0
    assert first.text["fill_color"].startswith("#")


def test_a_document_without_ids_falls_back_and_says_so(no_lyid_psd: Path, tmp_path: Path) -> None:
    document, diags = walk(no_lyid_psd, tmp_path)
    assert document.fallback is True
    assert "LAYER_ID_FALLBACK" in codes(diags)
    assert all(node.uid.startswith(f"{document.doc_key}:path:") for node in document.nodes.values())


def test_the_fallback_is_stable_between_two_reads(no_lyid_psd: Path, tmp_path: Path) -> None:
    first, _ = walk(no_lyid_psd, tmp_path)
    second, _ = walk(no_lyid_psd, tmp_path)
    assert {uid: node.uid for uid, node in first.nodes.items()} == {
        uid: node.uid for uid, node in second.nodes.items()
    }


def test_a_partially_identified_document_blocks(partial_lyid_psd: Path, tmp_path: Path) -> None:
    _, diags = walk(partial_lyid_psd, tmp_path)
    assert "LAYER_ID_MISSING" in codes(diags)


def test_a_duplicate_id_blocks(duplicate_lyid_psd: Path, tmp_path: Path) -> None:
    _, diags = walk(duplicate_lyid_psd, tmp_path)
    assert "LAYER_ID_DUPLICATE" in codes(diags)


def test_a_hidden_layer_is_skipped_but_its_name_is_recorded(tmp_path: Path) -> None:
    source = make_psd(
        tmp_path / "art" / "screens" / "Hidden.psd",
        groups={"group": ["visible", "hidden"]},
        layer_ids={"group": 40, "visible": 41, "hidden": 42},
    )
    psd = PSDImage.open(source)
    next(layer for layer in psd.descendants() if layer.name == "hidden").visible = False
    psd.save(source)
    document, _ = walk(source, tmp_path)
    names = {node.name for node in document.nodes.values()}
    assert "visible" in names
    assert "hidden" not in names
    assert "hidden" in document.skipped


def test_a_hidden_state_layer_is_still_content(tmp_path: Path) -> None:
    """§4.5: a state layer is content even when the artist hid it."""
    source = make_psd(
        tmp_path / "art" / "screens" / "State.psd",
        groups={"Button #btn": ["bg@down"]},
        layer_ids={"Button #btn": 50, "bg@down": 51},
    )
    psd = PSDImage.open(source)
    next(layer for layer in psd.descendants() if layer.name == "bg@down").visible = False
    psd.save(source)
    document, _ = walk(source, tmp_path)
    names = {node.name for node in document.nodes.values()}
    assert "bg" in names
    state = next(node for node in document.nodes.values() if node.name == "bg")
    assert state.markers.states == ["down"]


def test_embedded_smart_objects_share_one_component(so_psd: Path) -> None:
    document, diags = walk(so_psd, REPO_ROOT)
    refs = [node.smart for node in document.nodes.values() if node.smart is not None]
    assert len(refs) == 5
    assert len({ref.uid for ref in refs}) == 2
    assert all(ref.kind == "data" for ref in refs)
    # Identity, not silence: a style the renderer cannot draw is a separate
    # finding about appearance and must not make this audit look broken.
    assert [code for code in codes(diags) if "LAYER_ID" in code] == []


def test_a_smart_object_definition_is_recorded_per_instance(so_psd: Path) -> None:
    document, _ = walk(so_psd, REPO_ROOT)
    assert len(document.definitions) == 5
    assert all(item.content_hash for item in document.definitions)


def test_a_marked_package_keeps_its_own_findings(tmp_path: Path) -> None:
    """A typo on the package marker itself must stay visible."""
    source = make_psd(
        tmp_path / "art" / "screens" / "Marked.psd",
        groups={"Wnd #scren": ["bg"]},
    )

    _, diags = walk(source, tmp_path)

    assert "UNKNOWN_MARKER" in codes(diags)


def test_every_group_on_the_canvas_belongs_to_the_package(tmp_path: Path) -> None:
    """There is no "outside the package" any more: the canvas is the package."""
    source = make_psd(
        tmp_path / "art" / "screens" / "Mixed.psd",
        groups={"Wnd #screen": ["bg"], "Scratch": ["draft"], "Kit #lib": ["btn"]},
    )

    document, diags = walk(source, tmp_path)

    # Marker-looking names are ordinary names now, and nothing about the canvas
    # is a finding: no package is nested, duplicated or left outside.  (The
    # synthetic PSD has no layer ids, which is reported on its own.)
    assert [code for code in codes(diags) if code != "LAYER_ID_FALLBACK"] == []
    assert [(item.name, item.kind) for item in document.screens] == [
        ("Mixed", "screen")
    ]
    assert {node.screen for node in document.nodes.values()} == {"Mixed"}


def test_the_removed_nine_slice_marker_is_silent(tmp_path: Path) -> None:
    """``#9`` no longer means anything, and saying so would be noise.

    Nine-slice bounds come from the pixels, so a legacy file that still carries
    the token is correct as it stands -- there is nothing to migrate.
    """
    source = make_psd(
        tmp_path / "art" / "screens" / "Old.psd",
        groups={"Wnd #screen": ["bg #9"]},
    )

    _, diags = walk(source, tmp_path)

    assert [item for item in diags if item.code == "UNKNOWN_MARKER"] == []


def test_a_retired_comp_token_is_reported_and_stays_in_the_name(
    tmp_path: Path,
) -> None:
    """``#comp`` is gone, and the group it used to mark is an ordinary group.

    Reporting is the point: "this is re-usable" no longer has a written form,
    so the only useful message is that the token does nothing.
    """
    source = make_psd(
        tmp_path / "art" / "screens" / "Retired.psd",
        groups={"Card #comp": ["title"]},
    )

    document, diags = walk(source, tmp_path)

    reported = [item for item in diags if item.code == "UNKNOWN_MARKER"]
    assert [item.message for item in reported] == [
        "无法识别的标记，已按普通名字处理：#comp；已改名：#comp（已取消）"
    ]
    assert reported[0].detail["retired"] == {"#comp": ""}
    names = {node.uid: node.name for node in document.nodes.values()}
    assert "Card #comp" in names.values()


# --- `#item` belongs on a `#list`'s direct child -----------------------------


class _FakeLayer:
    """The two facts the orphan test reads: a name, and a parent layer."""

    def __init__(self, name: str, parent: _FakeLayer | None = None) -> None:
        self.name = name
        self.parent = parent

    def is_group(self) -> bool:
        return self.parent is None


def test_an_item_template_is_recognised_under_its_list_group():
    from psd2ui.uiir.document import _owns_list_item

    list_group = _FakeLayer("列表 #list")
    assert _owns_list_item(_FakeLayer("行模板 #item", list_group)) is True


def test_an_item_template_without_a_list_parent_is_an_orphan():
    """A `#item` anywhere else does nothing, so it is reported, not ignored."""
    from psd2ui.uiir.document import _owns_list_item

    assert _owns_list_item(_FakeLayer("孤儿 #item")) is False
    assert _owns_list_item(_FakeLayer("孤儿 #item", _FakeLayer("Header"))) is False


def test_splitting_a_kit_across_files_keeps_every_uid(tmp_path: Path) -> None:
    """A kit is a package: the file a component lives in is not its identity.

    Splitting a kit into a second file is a Photoshop performance move.  If the
    uid followed the path, every item id, editor reference and transition below
    it would break -- so the uid segment is the package name.
    """
    one = make_psd(
        tmp_path / "art" / "library" / "Common" / "One.psd",
        groups={"btn": ["bg", "label"]},
        layer_ids={"btn": 7, "bg": 8, "label": 9},
    )
    other = make_psd(
        tmp_path / "art" / "library" / "Common" / "Hero" / "Two.psd",
        groups={"btn": ["bg", "label"]},
        layer_ids={"btn": 7, "bg": 8, "label": 9},
    )
    before, _ = walk(one, tmp_path)
    after, _ = walk(other, tmp_path)
    # uids is keyed by the PSD layer object, so the *values* are the identity.
    assert sorted(before.uids.values()) == sorted(after.uids.values())
    assert sorted(before.uids.values()) == ["Common:layer:7", "Common:layer:8", "Common:layer:9"]


def test_a_kit_in_another_package_is_another_component(tmp_path: Path) -> None:
    """Moving a file across packages must change the uids, not preserve them."""
    common = make_psd(
        tmp_path / "art" / "library" / "Common" / "Kit.psd",
        groups={"btn": ["bg"]},
        layer_ids={"btn": 7, "bg": 8},
    )
    shared = make_psd(
        tmp_path / "art" / "library" / "Shared" / "Kit.psd",
        groups={"btn": ["bg"]},
        layer_ids={"btn": 7, "bg": 8},
    )
    first, _ = walk(common, tmp_path)
    second, _ = walk(shared, tmp_path)
    assert set(first.uids.values()).isdisjoint(second.uids.values())


# --- how a report names the document ----------------------------------------
#
# A manifest must not carry an absolute path, or the same document produces
# different bytes on two machines.  The name still has to resolve back from the
# working directory, so the directories cannot simply be dropped either.


def test_an_in_project_document_is_recorded_project_relative() -> None:
    assert document.recorded_path(Path("art/screens/ugui-demo.psd"), Path(".")) == (
        "art/screens/ugui-demo.psd"
    )


def test_a_document_outside_the_project_keeps_only_its_file_name(tmp_path: Path) -> None:
    project = tmp_path / "repo"
    project.mkdir()
    elsewhere = tmp_path / "designs"
    elsewhere.mkdir()
    psd = elsewhere / "WindowBag.psd"
    psd.write_bytes(b"")

    recorded = document.recorded_path(psd, project)

    assert not Path(recorded).is_absolute(), "a manifest must not carry an absolute path"
    assert recorded == "WindowBag.psd"

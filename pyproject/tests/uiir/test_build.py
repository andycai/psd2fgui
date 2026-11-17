"""End-to-end P0: the IR, the package graph, the check verdict and determinism."""

from __future__ import annotations

import json
from pathlib import Path

from psd2ui.ir import serialize
from psd2ui.uiir import build

from .conftest import REPO_ROOT, make_psd


def codes(result: build.Built) -> list[str]:
    return [item.code for item in result.diagnostics]


def test_the_demo_is_one_screen_and_one_package(demo_psd: Path) -> None:
    result = build.build(demo_psd, project_root=REPO_ROOT)
    payload = result.payload
    assert result.ok, codes(result)
    assert list(payload["screens"]) == ["ugui-demo"]
    assert payload["screens"]["ugui-demo"]["package"] == "ugui-demo"
    assert payload["project"]["packages"] == ["ugui-demo"]
    assert payload["documents"][0]["doc_key"] == "art/screens/ugui-demo"
    assert payload["documents"][0]["source"] == "art/screens/ugui-demo.psd"


def test_the_demo_ir_does_not_depend_on_wall_clock_or_traversal_order(demo_psd: Path) -> None:
    first = build.build(demo_psd, project_root=REPO_ROOT)
    second = build.build(demo_psd, project_root=REPO_ROOT)
    assert serialize.dumps_json(first.payload) == serialize.dumps_json(second.payload)


def test_one_document_is_one_package(two_screens_psd: Path, tmp_path: Path) -> None:
    """The file's path names the package; groups inside it cannot split it up."""
    result = build.build(two_screens_psd, project_root=tmp_path)
    assert result.ok, codes(result)
    assert sorted(result.payload["screens"]) == ["Multi"]
    assert result.payload["project"]["packages"] == ["Multi"]


def test_the_package_comes_from_the_path(two_screens_psd: Path, tmp_path: Path) -> None:
    result = build.build(two_screens_psd, project_root=tmp_path)
    sources = {screen["rung"] for screen in result.payload["screens"].values()}
    assert sources == {"path"}


def test_smart_object_instances_point_at_one_component_each(so_psd: Path) -> None:
    result = build.build(so_psd, project_root=REPO_ROOT)
    assert result.ok, codes(result)
    payload = result.payload
    components = {key: value for key, value in payload["components"].items() if "uid" in value}
    definitions = {
        key: value
        for key, value in components.items()
        if str(value.get("uid", "")).startswith("so:")
    }
    assert len(definitions) == 2
    assert len(payload["references"]) == 5
    for reference in payload["references"].values():
        assert reference["component"] in definitions


def test_every_reference_parent_exists(so_psd: Path) -> None:
    result = build.build(so_psd, project_root=REPO_ROOT)
    payload = result.payload
    known = set(payload["elements"]) | set(payload["references"]) | set(payload["components"])
    for component in payload["components"].values():
        for child in component.get("children", []):
            assert child in known
    for reference in payload["references"].values():
        for child in reference.get("children", []):
            assert child in known


def test_marker_conflict_blocks_the_build(marker_conflict_psd: Path, tmp_path: Path) -> None:
    result = build.build(marker_conflict_psd, project_root=tmp_path)
    assert result.ok is False
    assert "MARKER_CONFLICT" in codes(result)


def test_a_comp_group_that_asks_to_stay_a_group_names_both_markers(
    tmp_path: Path,
) -> None:
    """`#comp` is outside the type family, so the message has to add it itself.

    Measured before the fix: the message was built from `type_family` alone, so
    `#comp #group` reported "两个类型标记：group" -- one marker, and not the one
    that had just been ruled out.
    """
    psd = make_psd(
        tmp_path / "art" / "screens" / "CardScreen.psd",
        groups={"Card #comp #group": ["plate"]},
        layers=["bg"],
    )

    result = build.build(psd, project_root=tmp_path)

    assert result.ok is False
    message = next(
        item.message for item in result.diagnostics if item.code == "MARKER_CONFLICT"
    )
    assert "#comp" in message
    assert "#group" in message


def test_the_whole_canvas_belongs_to_the_package(
    ambiguous_screen_psd: Path, tmp_path: Path
) -> None:
    """There is nothing outside a package any more: the canvas is the package."""
    result = build.build(ambiguous_screen_psd, project_root=tmp_path)
    assert result.ok is True
    assert not result.diagnostics.has_errors
    assert sorted(result.packages) == ["Ambiguous"]
    nodes = result.payload["documents"][0]["nodes"]
    assert {node["screen"] for node in nodes.values()} == {"Ambiguous"}


def test_the_library_index_and_the_ir_name_the_same_component(tmp_path: Path) -> None:
    """The index and the IR agree on which groups a kit's components are.

    They used to differ: the index treated a lone wrapper group as transparent
    (listing the wrapper's children) while the IR described the wrapper itself.
    One document, two answers, and a screen linking an id only one of them knew.
    """
    from PIL import Image
    from psd_tools import PSDImage
    from psd_tools.api.layers import Group, PixelLayer

    from psd2ui import library

    psd = PSDImage.frompil(Image.new("RGBA", (200, 120), (0, 0, 0, 0)))
    wrapper = Group.new(psd, "Buttons")
    button = Group.new(wrapper, "BtnPrimary")
    PixelLayer.frompil(Image.new("RGBA", (40, 20), (255, 0, 0, 255)), button, "plate")
    source = tmp_path / "art" / "library" / "Common" / "Wrap.psd"
    source.parent.mkdir(parents=True, exist_ok=True)
    psd.save(source)

    index = library.scan(tmp_path, project_root=tmp_path)
    result = build.build(source, project_root=tmp_path)
    described = {
        result.payload["documents"][0]["nodes"][record["uid"]]["name"]
        for record in result.payload["components"].values()
    }

    assert index.by_package() == {"Common": ["BtnPrimary"]}
    assert described == {"BtnPrimary"}


def test_a_partial_identity_blocks_the_build(partial_lyid_psd: Path, tmp_path: Path) -> None:
    result = build.build(partial_lyid_psd, project_root=tmp_path)
    assert result.ok is False
    assert "LAYER_ID_MISSING" in codes(result)


# --- `#comp` is how a screen's group becomes a component ---------------------
#
# Without it a screen's group was structure only: a block the artist built once
# and placed three times became three unrelated copies, so moving it or hiding it
# meant editing every copy (and a group the artist hid hid nothing -- see the
# `_place` wrapper note).


def test_a_comp_group_becomes_a_component_of_its_own(tmp_path: Path) -> None:
    source = make_psd(
        tmp_path / "art" / "screens" / "CardScreen.psd",
        groups={"Card #comp": ["plate"], "Header": ["title"]},
        layers=["bg"],
    )

    result = build.build(source, project_root=tmp_path)

    assert result.ok is True
    # Flagged rather than given a kind of its own, the way `#item` is: the
    # record *is* a component, and `component: true` is what the generator reads
    # to give it a description (mapping.is_component_root).
    flagged = [
        record
        for record in result.payload["elements"].values()
        if record.get("component") is True
    ]
    assert len(flagged) == 1
    names = result.payload["documents"][0]["nodes"]
    assert names[flagged[0]["uid"]]["name"] == "Card"
    # The unmarked group is still structure: one flag, not a new default.
    groups = [
        record for record in result.payload["elements"].values() if record["kind"] == "group"
    ]
    assert len(groups) == 1


def test_a_comp_group_gets_its_own_description(tmp_path: Path) -> None:
    """The flag reaches the product: one component description for the block."""
    from psd2ui.generate.fgui_ir import generator

    source = make_psd(
        tmp_path / "art" / "screens" / "CardScreen.psd",
        groups={"Card #comp": ["plate"], "Header": ["title"]},
        layers=["bg"],
    )
    result = build.build(source, project_root=tmp_path)

    specs, _, _, _ = generator.component_specs(
        result.payload, join={}, package_name="CardScreen"
    )

    # The screen root plus the `#comp` block; the unmarked Header is not one.
    assert sorted(spec.node_type for spec in specs) == ["container", "container"]
    assert len(specs) == 2


def test_comp_on_a_layer_that_is_not_a_group_is_reported(tmp_path: Path) -> None:
    """A marker that silently does nothing is an error, as with `#item`."""
    source = make_psd(
        tmp_path / "art" / "screens" / "Orphan.psd",
        groups={"Card": ["plate #comp"]},
    )

    result = build.build(source, project_root=tmp_path)

    assert result.ok is False
    assert "COMP_ORPHAN" in codes(result)


def test_a_duplicate_identity_blocks_the_build(duplicate_lyid_psd: Path, tmp_path: Path) -> None:
    result = build.build(duplicate_lyid_psd, project_root=tmp_path)
    assert result.ok is False
    assert "LAYER_ID_DUPLICATE" in codes(result)


def test_a_document_without_ids_builds_with_a_visible_warning(
    no_lyid_psd: Path, tmp_path: Path
) -> None:
    result = build.build(no_lyid_psd, project_root=tmp_path)
    assert result.ok is True
    assert "LAYER_ID_FALLBACK" in codes(result)
    assert result.payload["documents"][0]["layer_ids"]["fallback"] is True


def test_writing_produces_the_three_artifacts(demo_psd: Path, tmp_path: Path) -> None:
    result = build.build(demo_psd, project_root=REPO_ROOT)
    out = tmp_path / "out"
    manifest = build.write(result, out)
    assert sorted(path.name for path in out.iterdir()) == [
        "diagnostics.json",
        "manifest.json",
        "uiir.json",
    ]
    assert manifest["schema"] == build.MANIFEST_SCHEMA
    # Errors are what "clean" means for a build; the warning count is not pinned,
    # because a new non-blocking finding (a style the renderer cannot draw) is not
    # a regression in the artifact contract this test is about.
    assert manifest["diagnostics"]["error"] == 0
    assert json.loads((out / "uiir.json").read_text(encoding="utf-8"))["schema"] == build.IR_SCHEMA


def test_a_renamed_file_is_migrated_by_content_hash(demo_psd: Path, tmp_path: Path) -> None:
    root = tmp_path
    original = root / "art" / "screens" / "Old.psd"
    original.parent.mkdir(parents=True)
    original.write_bytes(demo_psd.read_bytes())
    first = build.build(original, project_root=root)
    out = root / "out"
    previous = build.write(first, out)

    renamed = original.with_name("New.psd")
    original.rename(renamed)
    second = build.build(renamed, project_root=root, previous_manifest=previous)
    assert "DOC_RENAMED" in codes(second)
    assert second.payload["documents"][0]["doc_key"] == "art/screens/New"
    written = build.write(second, out)
    assert written["renames"] == [
        {
            "from": "art/screens/Old",
            "to": "art/screens/New",
            "sha256": written["docs"]["art/screens/New"]["sha256"],
            "path": "art/screens/New.psd",
        }
    ]


def test_the_cli_check_returns_one_for_a_blocked_fixture(
    marker_conflict_psd: Path, tmp_path: Path
) -> None:
    from psd2ui.commands.uiir import run_uiir

    status = run_uiir(
        psd_path=marker_conflict_psd,
        out_dir=None,
        project_root=tmp_path,
        check_only=True,
    )
    assert status == 1


def test_check_and_out_together_are_a_usage_error() -> None:
    from argparse import Namespace

    from psd2ui.commands.uiir import _run

    args = Namespace(
        psd_path="art/screens/ugui-demo.psd",
        out="/tmp/x",
        project=None,
        project_root=".",
        check=True,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[],
        screen_threshold=16,
    )
    assert _run(args) == 2


def test_check_with_a_render_or_baseline_flag_is_a_usage_error(demo_psd: Path) -> None:
    """Silently dropping these flags made --check and a real run disagree."""
    from argparse import Namespace

    from psd2ui.commands.uiir import _run

    base = {
        "psd_path": str(demo_psd),
        "out": None,
        "project": None,
        "project_root": str(REPO_ROOT),
        "check": True,
        "backend": "psd_tools",
        "render": False,
        "baseline_a": None,
        "baseline_b": None,
        "screens": [],
        "screen_threshold": 16,
    }
    for change in (
        {"render": True},
        {"baseline_a": "/tmp/x"},
        {"baseline_b": "/tmp/x"},
        {"screens": ["demo=psd_tools"]},
    ):
        assert _run(Namespace(**{**base, **change})) == 2


def test_neither_check_nor_out_is_a_usage_error(demo_psd: Path) -> None:
    from argparse import Namespace

    from psd2ui.commands.uiir import _run

    args = Namespace(
        psd_path=str(demo_psd),
        out=None,
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[],
        screen_threshold=16,
    )
    assert _run(args) == 2


def test_the_cli_writes_and_returns_zero_for_the_demo(demo_psd: Path, tmp_path: Path) -> None:
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    status = run_uiir(
        psd_path=demo_psd,
        out_dir=out,
        project_root=REPO_ROOT,
    )
    assert status == 0
    assert (out / "uiir.json").exists()


def test_a_render_warning_reaches_the_report(demo_psd: Path, tmp_path: Path) -> None:
    """§9.2: a warning that only exists inside the renderer is not visible.

    The render stage runs after parsing, so its diagnostics have to be folded in
    before the manifest is written; otherwise `--render --backend photoshop` on a
    machine without Photoshop would report a clean run.
    """
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    status = run_uiir(
        psd_path=demo_psd,
        out_dir=out,
        project_root=REPO_ROOT,
        backend="photoshop",
        render_layers=True,
    )
    assert status == 0
    diagnostics_doc = json.loads((out / "diagnostics.json").read_text(encoding="utf-8"))
    codes = {item["code"] for item in diagnostics_doc["items"]}
    assert "RENDER_FALLBACK" in codes
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["diagnostics"]["warning"] > 0
    assert manifest["backend"] == "psd_tools"


def test_a_failed_baseline_blocks_without_pretending_to_be_a_clean_run(
    demo_psd: Path, tmp_path: Path
) -> None:
    import numpy as np
    from PIL import Image

    from psd2ui.commands.uiir import run_uiir

    baseline = tmp_path / "baseline"
    assert run_uiir(psd_path=demo_psd, out_dir=baseline, project_root=REPO_ROOT, render_layers=True) == 0
    for path in sorted((baseline / "render" / "layers").glob("*.png")):
        with Image.open(path) as image:
            array = np.asarray(image.convert("RGBA")).copy()
        array[:] = 0
        Image.fromarray(array).save(path, format="PNG", compress_level=9)

    out = tmp_path / "out"
    status = run_uiir(
        psd_path=demo_psd,
        out_dir=out,
        project_root=REPO_ROOT,
        render_layers=True,
        baseline_a=baseline / "render",
    )
    assert status == 1
    report = json.loads((out / "diagnostics.json").read_text(encoding="utf-8"))
    assert "BASELINE_STALE" in {item["code"] for item in report["items"]}
    # The manifest is what a later stage or a cache key reads; a blocked run
    # that leaves no trace there is indistinguishable from a clean one.
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["blocked"] is True
    assert manifest["ok"] is False


def test_the_ir_contains_no_absolute_path(demo_psd: Path) -> None:
    result = build.build(demo_psd, project_root=REPO_ROOT)
    text = serialize.dumps_json(result.payload)
    assert str(REPO_ROOT) not in text
    assert str(REPO_ROOT.resolve()) not in text


# --- c1: every P0-raiseable error code, on its own fixture, through the CLI ---


def _cli(psd: Path, root: Path) -> int:
    from psd2ui.commands.uiir import run_uiir

    return run_uiir(psd_path=psd, out_dir=None, project_root=root, check_only=True)


def test_an_adjustment_layer_reports_effect_unsupported(adjustment_psd: Path, tmp_path: Path) -> None:
    """The blocking code must be EFFECT_UNSUPPORTED, not an incidental id clash.

    psd-tools names an adjustment layer's kind after its subclass ("invert",
    "curves", ...), so a `kind == "adjustment"` test never fires and the layer
    would be exported as if it were a picture.
    """
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    status = run_uiir(psd_path=adjustment_psd, out_dir=out, project_root=tmp_path)
    assert status == 1
    report = json.loads((out / "diagnostics.json").read_text(encoding="utf-8"))
    codes = {item["code"] for item in report["items"]}
    # The blocking code must be present; other warnings the fixture happens to
    # carry (its pixel layers came from the sample, which has layer styles) are
    # not what this test is about.
    assert "EFFECT_UNSUPPORTED" in codes, codes
    assert status != 0


def test_a_linked_file_outside_a_lib_group_has_no_library_package(tmp_path: Path) -> None:
    """The library-root placement rule is gone: a link may live anywhere."""
    from psd2ui.uiir import config, diagnostics
    from psd2ui.uiir import smartobjects as so

    definition = so.Definition(
        uid="so:u",
        doc_key="art/screens/A",
        layer_uid="art/screens/A:layer:1",
        content_hash="h",
        kind=so.EXTERNAL,
        filetype="8bpb",
        source_path="art/library/Loose.psb",
    )
    diags = diagnostics.Diagnostics()
    documents = [
        type(
            "Doc",
            (),
            {
                "doc_key": "art/screens/A",
                "source": "art/screens/A.psd",
                "definitions": [definition],
                "nodes": {},
                "screens": [],
            },
        )()
    ]
    build.ownership(documents, config.ProjectConfig(root=tmp_path), diags)
    assert list(diags) == []


def test_a_component_used_by_two_screens_is_defined_once(tmp_path: Path) -> None:
    """No module-scope rule remains: the first screen by document key owns it."""
    from psd2ui.uiir import config, diagnostics, screens
    from psd2ui.uiir import smartobjects as so

    def definition(doc: str) -> object:
        return so.Definition(
            uid="so:shared",
            doc_key=doc,
            layer_uid=f"{doc}:layer:1",
            content_hash="h",
            kind=so.EMBEDDED,
            filetype="png",
        )

    class Node:
        smart = type("Ref", (), {"uid": "so:shared", "kind": so.EMBEDDED})()
        screen = "Wnd"

    class Screen:
        name = "Wnd"
        kind = screens.SCREEN_PACKAGE

        def __init__(self, package: str) -> None:
            self.package = package

    def document(doc: str, package: str) -> object:
        return type(
            "Doc",
            (),
            {
                "doc_key": doc,
                "source": f"{doc}.psd",
                "definitions": [definition(doc)],
                "nodes": {"n": Node()},
                "screens": [Screen(package)],
            },
        )()

    documents = [document("shop/Shop", "WndShop"), document("bag/Bag", "WndBag")]
    diags = diagnostics.Diagnostics()
    _, component_packages = build.ownership(
        documents, config.ProjectConfig(root=tmp_path), diags
    )
    assert "LINK_SCOPE" not in [item.code for item in diags]
    assert component_packages == {"so:shared": "WndBag"}


def test_two_files_of_one_kit_claiming_one_layer_id_is_an_error() -> None:
    """The id belongs to the package, so two files may not both own layer 7."""
    from psd2ui.uiir import diagnostics

    def document(doc: str, uids: dict[int, str]) -> object:
        return type(
            "Doc", (), {"doc_key": doc, "source": f"{doc}.psd", "uids": uids}
        )()

    diags = diagnostics.Diagnostics()
    build.report_uid_conflicts(
        [
            document("art/library/Common/One", {7: "Common:layer:7"}),
            document("art/library/Common/Two", {7: "Common:layer:7", 8: "Common:layer:8"}),
        ],
        diags,
    )
    assert [item.code for item in diags] == ["LAYER_ID_ACROSS_FILES"]
    message = diags.items[0].message
    assert "art/library/Common/One.psd" in message
    assert "art/library/Common/Two.psd" in message


def test_two_packages_may_number_their_layers_alike() -> None:
    """The check is per package: equal layer ids in different kits are normal."""
    from psd2ui.uiir import diagnostics

    def document(doc: str, uid: str) -> object:
        return type("Doc", (), {"doc_key": doc, "source": f"{doc}.psd", "uids": {7: uid}})()

    diags = diagnostics.Diagnostics()
    build.report_uid_conflicts(
        [
            document("art/library/Common/Kit", "Common:layer:7"),
            document("art/library/Shared/Kit", "Shared:layer:7"),
        ],
        diags,
    )
    assert [item.code for item in diags] == []


def test_a_group_marker_keeps_the_group_in_the_product(tmp_path: Path) -> None:
    """`#group` flags the grouping layer; the unmarked one stays structure."""
    source = make_psd(
        tmp_path / "art" / "screens" / "PanelScreen.psd",
        groups={"Panel #group": ["plate"], "Header": ["title"]},
        layers=["bg"],
    )

    result = build.build(source, project_root=tmp_path)

    assert result.ok is True
    flagged = [
        record for record in result.payload["elements"].values() if record.get("group") is True
    ]
    assert len(flagged) == 1
    names = result.payload["documents"][0]["nodes"]
    assert names[flagged[0]["uid"]]["name"] == "Panel"
    # Its kind is unchanged: it is still a group, just one the writer keeps.
    assert flagged[0]["kind"] == "group"


def test_group_on_a_layer_that_is_not_a_group_is_reported(tmp_path: Path) -> None:
    """A marker that silently does nothing is an error, as with `#comp`."""
    source = make_psd(
        tmp_path / "art" / "screens" / "OrphanGroup.psd",
        groups={"Panel": ["plate #group"]},
    )

    result = build.build(source, project_root=tmp_path)

    assert result.ok is False
    assert "GROUP_ORPHAN" in codes(result)

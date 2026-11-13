"""The free whole-screen truth: the merged image Photoshop stored (plan v2 §9.4).

`PSDImage.topil()` decodes the merged picture Photoshop wrote at save time, so a
whole screen can be checked without Photoshop, without a renderer and without the
product's fonts.  These tests pin the three things that make it evidence: the
picture is that merged image and not a re-render, a document without one says so,
and a difference report attributes pixels back to the layer boxes they fall in.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from psd2ui.uiir import fidelity

from .conftest import DEMO_PSD, REPO_ROOT
from psd2ui.uiir import diagnostics, document

from psd_tools import PSDImage


def read_demo():
    psd = PSDImage.open(DEMO_PSD)
    diags = diagnostics.Diagnostics()
    doc = document.read_document(
        psd,
        path=DEMO_PSD,
        project_root=REPO_ROOT,
        diags=diags,
    )
    return psd, doc


def solid(size, color=(255, 255, 255)) -> Image.Image:
    return Image.new("RGB", size, color)


def region(key, bbox, *, name="", kind="image", effects=()) -> fidelity.Region:
    return fidelity.Region(
        key=key, name=name or key, kind=kind, bbox=tuple(bbox), effects=tuple(effects)
    )


def exported_pixels(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def test_the_reference_is_the_merged_picture_photoshop_stored(tmp_path: Path) -> None:
    psd = PSDImage.open(DEMO_PSD)
    reference = fidelity.export_reference(psd, tmp_path)
    assert reference is not None
    assert reference.size == psd.size
    assert reference.source == "psd_preview"
    # Compare with the pixels the report itself measures, not with another
    # convert("RGB"): the two agree on an opaque document and diverge on a
    # transparent one, which is exactly how the export drifted from the report.
    stored = fidelity._flatten(psd.topil())
    assert np.array_equal(stored, exported_pixels(tmp_path / reference.file))


def test_an_image_with_transparency_is_exported_flattened(tmp_path: Path) -> None:
    """The file must hold the pixels `compare` uses, alpha included."""
    canvas = Image.new("RGBA", (8, 8), (10, 20, 30, 0))
    canvas.paste((200, 40, 90, 255), (0, 0, 4, 4))
    reference = fidelity.export_reference(PSDImage.frompil(canvas), tmp_path)
    assert reference is not None
    assert reference.mode == "RGB"
    assert reference.source_mode == "RGBA"
    written = exported_pixels(tmp_path / reference.file)
    # A fully transparent pixel was stored with colour 10/20/30; the exported
    # file must show the white backdrop instead, because that is what a viewer
    # sees and what the comparison counts.
    assert tuple(written[7, 7]) == (255, 255, 255)
    assert tuple(written[0, 0]) == (200, 40, 90)


def test_the_reference_is_not_a_psd_tools_re_render(tmp_path: Path) -> None:
    """The whole point: a re-render is not the file's own merged image."""
    psd = PSDImage.open(DEMO_PSD)
    reference = fidelity.export_reference(psd, tmp_path)
    merged = Image.open(tmp_path / reference.file)
    rerendered = fidelity.psd_tools_screen(psd)
    report = fidelity.compare(merged, rerendered, [], threshold=32)
    assert report["totals"]["ratio"] > 0.01


def test_a_document_without_a_preview_says_so_instead_of_inventing_one(tmp_path: Path) -> None:
    psd = PSDImage.open(DEMO_PSD)
    assert psd.has_preview()
    # The one way psd-tools can write such a document: drop the version-info
    # composite flag, which is exactly the "最大兼容" option turned off in PS.
    from psd_tools.constants import Resource

    psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    assert not psd.has_preview()
    assert fidelity.preview_picture(psd) is None
    assert fidelity.export_reference(psd, tmp_path) is None
    assert not (tmp_path / fidelity.REFERENCE_NAME).exists()


def test_a_previous_reference_in_the_same_directory_is_removed(tmp_path: Path) -> None:
    """Asserting on a directory that never held one would pass without the unlink."""
    psd = PSDImage.open(DEMO_PSD)
    first = fidelity.export_reference(psd, tmp_path)
    assert first is not None and (tmp_path / fidelity.REFERENCE_NAME).exists()

    from psd_tools.constants import Resource

    psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    assert fidelity.export_reference(psd, tmp_path) is None
    assert not (tmp_path / fidelity.REFERENCE_NAME).exists()


def test_two_exports_are_byte_identical(tmp_path: Path) -> None:
    psd = PSDImage.open(DEMO_PSD)
    first = fidelity.export_reference(psd, tmp_path / "a")
    second = fidelity.export_reference(psd, tmp_path / "b")
    assert first is not None and second is not None
    assert (tmp_path / "a" / first.file).read_bytes() == (tmp_path / "b" / second.file).read_bytes()
    assert first.sha256 == second.sha256


def test_a_difference_is_attributed_to_the_smallest_box_that_contains_it() -> None:
    reference = solid((20, 20))
    candidate = reference.copy()
    candidate.paste((255, 0, 0), (6, 6, 10, 10))
    inner = region("inner", (4, 4, 12, 12))
    outer = region("outer", (0, 0, 20, 20))
    report = fidelity.compare(reference, candidate, [outer, inner], threshold=16)
    by_key = {item["uid"]: item for item in report["regions"]}
    assert by_key["inner"]["differing"] == 16
    assert by_key["inner"]["ratio"] == 0.25
    assert by_key["outer"]["differing"] == 0
    assert report["totals"]["differing"] == 16
    assert report["totals"]["unattributed"] == 0
    assert report["totals"]["pixels"] == 400


def test_a_pixel_lands_in_the_same_region_as_an_independent_recount() -> None:
    """An oracle, not another sum of the same arrays.

    The `covered`/`unattributed` totals are computed from the same label plane the
    rows come from, so asserting that they add up proves nothing: an attribution
    that assigns every pixel to nothing still satisfies both equations.  What can
    fail is a comparison against an implementation written the other way round --
    one boolean mask per region, first match wins.
    """
    rng = np.random.default_rng(20261027)
    reference = Image.fromarray(rng.integers(0, 255, (48, 64, 3), dtype=np.uint8))
    candidate = reference.copy()
    marks = rng.random((48, 64)) < 0.2
    pixels = np.asarray(candidate).copy()
    pixels[marks] = (255, 0, 0)
    candidate = Image.fromarray(pixels)

    regions = [
        fidelity.Region(key=f"r{index}", name=f"r{index}", kind="image", bbox=box, depth=index % 3)
        for index, box in enumerate(
            [
                (0, 0, 64, 48),
                (2, 2, 30, 20),
                (10, 8, 40, 36),
                (30, 2, 63, 24),
                (0, 20, 20, 47),
                (20, 20, 60, 40),
            ]
        )
    ]
    report = fidelity.compare(reference, candidate, regions, threshold=16)
    by_key = {row["uid"]: row for row in report["regions"]}

    # The oracle: paint regions in priority order into a label plane of its own,
    # written independently of fidelity._attribution.
    delta = np.abs(
        np.asarray(reference, dtype=np.int16) - np.asarray(candidate, dtype=np.int16)
    ).max(axis=2)
    labels = np.full((48, 64), -1, dtype=np.int32)
    ordered = sorted(regions, key=lambda item: item.priority)
    for position, item in enumerate(ordered):
        x1, y1, x2, y2 = item.bbox
        for y in range(y1, y2):
            for x in range(x1, x2):
                if labels[y, x] < 0:
                    labels[y, x] = position
    for position, item in enumerate(ordered):
        mine = labels == position
        assert by_key[item.key]["assigned"] == int(mine.sum()), item.key
        assert by_key[item.key]["differing"] == int((mine & (delta > 16)).sum()), item.key
        assert by_key[item.key]["max_delta"] == (int(delta[mine].max()) if mine.any() else 0), item.key
    assert report["totals"]["covered"] == int((labels >= 0).sum())
    assert report["totals"]["unattributed"] == int(((labels < 0) & (delta > 16)).sum())


def test_a_delta_below_the_threshold_is_reported_but_not_counted() -> None:
    reference = solid((10, 10))
    candidate = reference.copy()
    candidate.paste((250, 250, 250), (0, 0, 5, 5))
    report = fidelity.compare(reference, candidate, [region("all", (0, 0, 10, 10))], threshold=16)
    assert report["totals"]["differing"] == 0
    curve = {item["threshold"]: item["differing"] for item in report["deltas"]}
    assert curve[0] == 25
    assert curve[16] == 0


def test_a_size_mismatch_is_refused_with_both_sizes() -> None:
    with pytest.raises(ValueError) as error:
        fidelity.compare(solid((10, 10)), solid((10, 11)), [], threshold=16)
    assert "10" in str(error.value) and "11" in str(error.value)


def test_the_diff_map_marks_exactly_the_counted_pixels() -> None:
    reference = solid((10, 10))
    candidate = reference.copy()
    candidate.paste((0, 0, 0), (2, 2, 4, 6))
    report = fidelity.compare(reference, candidate, [], threshold=16)
    marks = np.asarray(fidelity.diff_map(reference, candidate, 16).convert("RGB"), dtype=np.uint8)
    painted = np.all(marks == (255, 0, 0), axis=2)
    assert int(painted.sum()) == report["totals"]["differing"] == 8


class FakeNode:
    def __init__(
        self, uid, bbox, *, visible=True, effects=(), name="", kind="image", parent=None, depth=0, screen=""
    ):
        self.uid = uid
        self.bbox = bbox
        self.visible = visible
        self.effects = list(effects)
        self.name = name or uid
        self.kind = kind
        self.parent = parent
        self.depth = depth
        self.screen = screen


class FakeDocument:
    def __init__(self, nodes, size):
        self.nodes = {node.uid: node for node in nodes}
        self.size = size


def test_screen_regions_are_cropped_and_moved_into_the_crop_space() -> None:
    from types import SimpleNamespace

    doc = FakeDocument(
        [
            FakeNode("inside", (120, 220, 160, 260)),
            FakeNode("straddles", (90, 190, 230, 330)),
            FakeNode("outside", (0, 0, 40, 40)),
            FakeNode("hidden", (130, 230, 150, 250), visible=False),
        ],
        (750, 1334),
    )
    screen = SimpleNamespace(bbox=(100, 200, 400, 500))
    assert fidelity.crop_box(doc, screen) == (100, 200, 400, 500)
    regions = {item.key: item for item in fidelity.screen_regions(doc, screen)}
    assert regions["inside"].bbox == (20, 20, 60, 60)
    assert regions["straddles"].bbox == (0, 0, 130, 130)
    assert "outside" not in regions
    assert "hidden" not in regions


def test_a_hidden_ancestor_hides_its_children() -> None:
    """PSD keeps the child's own flag, so a hidden group leaks its children."""
    from types import SimpleNamespace

    doc = FakeDocument(
        [
            FakeNode("group", (100, 200, 300, 400), visible=False),
            FakeNode("child", (100, 200, 300, 400), parent="group", depth=1),
            FakeNode("state", (110, 210, 150, 250), visible=False, parent="group", depth=1),
            FakeNode("free", (120, 220, 180, 260), depth=0),
        ],
        (750, 1334),
    )
    regions = {item.key for item in fidelity.screen_regions(doc, SimpleNamespace(bbox=(0, 0, 750, 1334), name=""))}
    assert regions == {"free"}


def test_a_box_from_another_screen_does_not_claim_pixels() -> None:
    from types import SimpleNamespace

    doc = FakeDocument(
        [
            FakeNode("a_bg", (0, 0, 200, 200), screen="A"),
            FakeNode("b_panel", (50, 50, 400, 400), screen="B"),
            FakeNode("loose", (60, 60, 100, 100), screen=""),
        ],
        (750, 1334),
    )
    regions = {
        item.key
        for item in fidelity.screen_regions(doc, SimpleNamespace(bbox=(0, 0, 200, 200), name="A"))
    }
    assert regions == {"a_bg", "loose"}


def test_a_group_and_its_only_child_are_not_ties_the_group_wins() -> None:
    """The common PSD shape: one group box equal to its single child's box."""
    from types import SimpleNamespace

    doc = FakeDocument(
        [
            FakeNode("InputField.ipt", (148, 755, 600, 815), kind="group", depth=0),
            FakeNode("Input.bg", (148, 755, 600, 815), parent="InputField.ipt", depth=1),
        ],
        (750, 1334),
    )
    screen = SimpleNamespace(bbox=(0, 0, 750, 1334), name="")
    regions = fidelity.screen_regions(doc, screen)
    assert [item.key for item in sorted(regions, key=lambda r: r.priority)] == ["Input.bg", "InputField.ipt"]

    draw = Image.new("RGB", (750, 1334), (0, 0, 0))
    draw.paste((255, 0, 0), (148, 755, 168, 775))
    report = fidelity.compare(draw, draw, regions, threshold=16)
    rows = {row["uid"]: row for row in report["regions"]}
    # A tie broken by area alone would hand all 27120 px to the group; the child
    # is what paints them, so the child must own them.
    assert rows["Input.bg"]["assigned"] == 452 * 60
    assert rows["InputField.ipt"]["assigned"] == 0


def test_ratio_area_is_measured_against_the_box_and_ratio_against_what_it_owns() -> None:
    reference = solid((40, 40))
    candidate = reference.copy()
    candidate.paste((0, 0, 0), (0, 0, 10, 10))
    inner = region("inner", (0, 0, 10, 10))
    outer = region("outer", (0, 0, 40, 40))
    report = fidelity.compare(reference, candidate, [outer, inner], threshold=16)
    rows = {row["uid"]: row for row in report["regions"]}
    assert rows["inner"]["assigned"] == 100 and rows["inner"]["ratio"] == 1.0
    # The outer box keeps only the pixels its child did not take.
    assert rows["outer"]["assigned"] == 1500
    assert rows["outer"]["area"] == 1600
    assert rows["outer"]["ratio"] == 0.0
    assert rows["outer"]["ratio_area"] == 0.0


def test_a_screen_box_is_clipped_to_the_canvas() -> None:
    from types import SimpleNamespace

    doc = FakeDocument([FakeNode("a", (0, 0, 10, 10))], (100, 200))
    assert fidelity.crop_box(doc, SimpleNamespace(bbox=(-10, 50, 120, 260))) == (0, 50, 100, 200)


def test_screen_regions_carry_the_enabled_effects_of_their_layer() -> None:
    psd, doc = read_demo()
    screen = doc.screens[0]
    by_key = {item.key: item for item in fidelity.screen_regions(doc, screen)}
    gradient = next(
        node
        for node in doc.nodes.values()
        if "GradientOverlay" in node.effects and node.visible
    )
    assert by_key[gradient.uid].effects == ("GradientOverlay",)


def test_the_report_is_byte_identical_between_two_runs() -> None:
    reference = solid((32, 32))
    candidate = reference.copy()
    candidate.paste((0, 0, 255), (4, 4, 12, 12))
    regions = [region("a", (0, 0, 32, 32)), region("b", (2, 2, 16, 16))]
    first = fidelity.compare(reference, candidate, regions, threshold=16)
    second = fidelity.compare(reference, candidate, regions, threshold=16)
    from psd2ui.ir import serialize

    assert serialize.dumps_json(first) == serialize.dumps_json(second)

def candidate_with_a_red_block(tmp_path: Path, psd, doc) -> tuple[Path, str, int]:
    """A screenshot stand-in: the stored merge plus one red square in one node."""
    screen = doc.screens[0]
    box = fidelity.crop_box(doc, screen)
    regions = fidelity.screen_regions(doc, screen)
    target = min(regions, key=lambda item: item.area)
    x1, y1, x2, y2 = target.bbox
    size = min(20, x2 - x1, y2 - y1)
    left = x1 + (x2 - x1 - size) // 2
    top = y1 + (y2 - y1 - size) // 2
    picture = fidelity.preview_picture(psd).crop(box).copy()
    picture.paste((255, 0, 0), (left, top, left + size, top + size))
    path = tmp_path / "candidate.png"
    picture.save(path)
    return path, target.key, size * size


def test_the_cli_writes_a_screen_report_that_names_the_layers_carrying_the_difference(
    tmp_path: Path,
) -> None:
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, uid, painted = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    status = run_uiir(
        psd_path=DEMO_PSD,
        out_dir=out,
        project_root=REPO_ROOT,
        render_layers=True,
        screens={"ugui-demo": str(candidate)},
    )
    assert status == 0
    assert (out / "render" / "reference.png").exists()
    report = json.loads((out / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["schema"] == fidelity.SCREEN_SCHEMA
    assert report["threshold"] == fidelity.DEFAULT_THRESHOLD
    assert report["totals"]["differing"] == painted
    rows = {row["uid"]: row for row in report["regions"]}
    assert rows[uid]["differing"] == painted
    assert rows[uid]["ratio"] == 1.0
    assert sum(row["assigned"] for row in report["regions"]) == report["totals"]["covered"]
    assert (
        sum(row["differing"] for row in report["regions"]) + report["totals"]["unattributed"]
        == report["totals"]["differing"]
    )
    marks = np.asarray(Image.open(out / "screen" / "ugui-demo-diff.png").convert("RGB"), dtype=np.uint8)
    assert int(np.all(marks == (255, 0, 0), axis=2).sum()) == painted


def test_the_psd_tools_candidate_puts_the_drift_on_the_styled_layers(tmp_path: Path) -> None:
    """Answer key: psd-tools is known not to paint four style classes (§1.3)."""
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    status = run_uiir(
        psd_path=DEMO_PSD,
        out_dir=out,
        project_root=REPO_ROOT,
        screens={"ugui-demo": fidelity.PSD_TOOLS},
    )
    assert status == 0
    report = json.loads((out / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["candidate"]["source"] == fidelity.PSD_TOOLS
    assert report["totals"]["ratio"] > 0.01
    top = [row for row in report["regions"] if row["differing"] > 0][:5]
    assert top
    assert any(row["effects"] for row in top)


def test_a_wrong_size_candidate_is_refused(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    small = tmp_path / "small.png"
    Image.new("RGB", (100, 100), (0, 0, 0)).save(small)
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={small}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 1


def test_a_malformed_screen_argument_is_a_usage_error() -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out="/tmp/out",
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=["ugui-demo"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2


def test_an_unknown_screen_name_is_a_usage_error() -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out="/tmp/out",
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"nope={fidelity.PSD_TOOLS}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2

def test_two_cli_runs_produce_identical_reference_and_report(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    outputs = []
    for name in ("a", "b"):
        out = tmp_path / name
        assert (
            run_uiir(
                psd_path=DEMO_PSD,
                out_dir=out,
                project_root=REPO_ROOT,
                screens={"ugui-demo": str(candidate)},
            )
            == 0
        )
        outputs.append(out)
    for relative in ("screen/reference.png", "screen/ugui-demo.json", "screen/ugui-demo-diff.png"):
        assert (outputs[0] / relative).read_bytes() == (outputs[1] / relative).read_bytes()

def test_a_stale_reference_and_stale_screen_reports_do_not_survive(tmp_path: Path) -> None:
    """Artifact directories describe this run; a leftover truth picture lies."""
    from psd2ui.commands.uiir import run_uiir
    from psd2ui.uiir import render

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert (out / "screen" / "reference.png").exists()
    (out / "screen" / "ghost.json").write_text("{}", encoding="utf-8")

    # A document without a merged picture must not leave the previous one behind.
    from psd_tools.constants import Resource

    doc.psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    no_preview = tmp_path / "out-nopreview"
    assert (
        render.render(doc, no_preview / "render", backend="psd_tools", diags=diagnostics.Diagnostics())
        .reference
        is None
    )
    assert not (no_preview / "render" / "reference.png").exists()

    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert not (out / "screen" / "ghost.json").exists()
    assert (out / "screen" / "ugui-demo.json").exists()


def test_a_missing_candidate_fails_before_anything_is_written(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    out = tmp_path / "out"
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(out),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={tmp_path / 'nope.png'}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    assert not out.exists()


def test_a_wrong_size_candidate_also_fails_before_the_render(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    small = tmp_path / "small.png"
    Image.new("RGB", (100, 100), (0, 0, 0)).save(small)
    out = tmp_path / "out"
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(out),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={small}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 1
    assert not (out / "render").exists()


def test_a_threshold_flag_without_a_screen_is_a_usage_error() -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out="/tmp/out",
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[],
        screen_threshold=32,
    )
    assert _run(args) == 2


def test_a_duplicate_screen_name_is_a_usage_error() -> None:
    from psd2ui.commands.uiir import parse_screens

    screens, problem = parse_screens(["ugui-demo=psd_tools", "ugui-demo=psd_tools"])
    assert screens == {} and problem is not None


def test_a_screen_name_that_cannot_be_a_file_name_is_a_usage_error() -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out="/tmp/out",
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=["../escape=psd_tools"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2


def test_the_psd_tools_candidate_records_the_renderer_version(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": fidelity.PSD_TOOLS}) == 0
    report = json.loads((out / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["candidate"]["renderer_version"] == fidelity.renderer_version()


def test_a_screen_comparison_alone_does_not_export_layer_pictures(tmp_path: Path) -> None:
    """The screen report needs the merged picture, not one PNG per layer."""
    from psd2ui.commands.uiir import run_uiir
    from psd2ui.uiir import render

    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": fidelity.PSD_TOOLS}) == 0
    # The truth picture a comparison run writes lives with its own reports; the
    # `render/` directory is owned by `--render` and stays absent.
    assert (out / "screen" / "reference.png").exists()
    assert not (out / "render").exists()

def test_rerunning_without_a_screen_comparison_clears_the_old_reports(tmp_path: Path) -> None:
    """A screen report whose truth picture is gone must not read as this run's."""
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert (out / "screen" / "ugui-demo.json").exists()
    # A run that asks for no pictures and no comparison has no truth picture to
    # leave a report about.
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT) == 0
    assert not (out / "screen").exists()


def test_a_document_without_a_preview_is_refused_before_any_render(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace
    from psd_tools.constants import Resource

    psd = PSDImage.open(DEMO_PSD)
    psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    stripped = tmp_path / "art" / "screens" / "NoPreview.psd"
    stripped.parent.mkdir(parents=True)
    psd.save(stripped)
    assert not PSDImage.open(stripped).has_preview()

    out = tmp_path / "out"
    args = SimpleNamespace(
        psd_path=str(stripped),
        out=str(out),
        project=None,
        project_root=str(tmp_path),
        check=False,
        backend="psd_tools",
        render=True,
        baseline_a=None,
        baseline_b=None,
        screens=["NoPreview=psd_tools"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 1
    assert not (out / "render").exists()


def test_a_threshold_out_of_range_is_refused_even_with_a_screen() -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out="/tmp/out",
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=["ugui-demo=psd_tools"],
        screen_threshold=300,
    )
    assert _run(args) == 2


def test_an_unreadable_candidate_says_which_file_in_chinese(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a png")
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={broken}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    assert not (tmp_path / "out").exists()


def test_compare_validates_its_own_threshold() -> None:
    reference = solid((4, 4))
    for bad in (-1, 256):
        with pytest.raises(ValueError):
            fidelity.compare(reference, reference, [], threshold=bad)

def test_a_dialog_screen_does_not_claim_the_base_screen_area() -> None:
    """The screen group itself is the one node a screen never tags.

    `_assign_screens` tags a screen's children, not the group that *is* the
    screen.  A dialog group overlapping the base screen would therefore pass the
    per-node `screen` filter and win the whole overlap, hiding the styled layers
    that actually paint it.
    """
    from types import SimpleNamespace

    doc = FakeDocument(
        [
            FakeNode("base_root", (0, 0, 750, 1334), kind="group", screen="Base"),
            FakeNode("base_bg", (0, 0, 750, 1334), parent="base_root", depth=1, screen="Base"),
            FakeNode("dialog_root", (75, 400, 675, 900), kind="group", screen=""),
            FakeNode("dialog_panel", (75, 400, 675, 900), parent="dialog_root", depth=1, screen="Dialog"),
            FakeNode("dialog_title", (100, 420, 400, 480), parent="dialog_root", depth=1,
                     kind="text", effects=("DropShadow",), screen="Dialog"),
        ],
        (750, 1334),
    )
    doc.screens = [
        SimpleNamespace(name="Base", layer_uid="base_root", bbox=(0, 0, 750, 1334)),
        SimpleNamespace(name="Dialog", layer_uid="dialog_root", bbox=(75, 400, 675, 900)),
    ]
    keys = {item.key for item in fidelity.screen_regions(doc, doc.screens[0])}
    assert keys == {"base_root", "base_bg"}

    # The dialog's own group does belong to the dialog screen (it is its root),
    # and it loses the tie to its child by area then depth.
    dialog_keys = {item.key for item in fidelity.screen_regions(doc, doc.screens[1])}
    assert dialog_keys == {"dialog_root", "dialog_panel", "dialog_title"}


def test_a_parent_cycle_does_not_hang_the_hidden_walk() -> None:
    from types import SimpleNamespace

    doc = FakeDocument(
        [FakeNode("a", (0, 0, 4, 4), parent="b"), FakeNode("b", (0, 0, 4, 4), parent="a")],
        (10, 10),
    )
    assert fidelity.screen_regions(doc, SimpleNamespace(bbox=(0, 0, 10, 10), name="")) is not None

def test_a_comparison_run_does_not_touch_the_render_directory(tmp_path: Path) -> None:
    """`render/` is owned by --render; a mixed directory must not be producible."""
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, render_layers=True) == 0
    rendered_json = (out / "render" / "render.json").read_text(encoding="utf-8")
    reference_before = (out / "render" / "reference.png").read_bytes()

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    # The comparison wrote its own copy instead of republishing render/reference.png.
    assert (out / "render" / "render.json").read_text(encoding="utf-8") == rendered_json
    assert (out / "render" / "reference.png").read_bytes() == reference_before
    report = json.loads((out / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["reference"]["file"] == "screen/reference.png"
    assert report["bases"]["reference"] == "artifacts"


def test_a_screen_only_run_records_the_reference_under_screen(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": fidelity.PSD_TOOLS}) == 0
    report = json.loads((out / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["reference"]["file"] == "screen/reference.png"
    assert (out / "screen" / "reference.png").exists()
    # The psd_tools candidate names no file, so it carries no file base either.
    assert report["candidate"]["source"] == "psd_tools"
    assert "file" not in report["candidate"]
    assert "base" not in report["candidate"]
    assert set(report["bases"]) == {"reference", "diff_map"}


def test_a_sixteen_bit_candidate_is_refused_instead_of_read_as_white(tmp_path: Path) -> None:
    """convert("RGB") truncates 16-bit data, so the report would blame the product."""
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    wide = tmp_path / "wide.png"
    Image.fromarray(np.full((1334, 750), 300, dtype=np.uint16)).save(wide)
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={wide}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    assert not (tmp_path / "out").exists()

def sixteen_bit_rgb_png(path: Path, size=(750, 1334), value=300) -> Path:
    """A real 16-bit RGB PNG.  Pillow cannot write one, so the bytes are built here.

    `Image.mode` reports this file as plain "RGB"; only the codec's rawmode says
    `RGB;16B`, which is why a mode whitelist alone let it through.
    """
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    width, height = size
    row = b"".join(struct.pack(">H", value) for _ in range(width * 3))
    raw = b"".join(b"\x00" + row for _ in range(height))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)
    return path


def test_a_sixteen_bit_rgb_candidate_is_refused(tmp_path: Path) -> None:
    """`Image.mode` says RGB; only the rawmode says RGB;16B."""
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    wide = sixteen_bit_rgb_png(tmp_path / "rgb16.png")
    with Image.open(wide) as opened:
        assert opened.mode == "RGB"
    assert fidelity.open_candidate(wide)[0].problem is not None
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={wide}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    assert not (tmp_path / "out").exists()


def test_a_truncated_candidate_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    """A valid IHDR with a broken IDAT passes `open()` and fails only on decode."""
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    whole = tmp_path / "whole.png"
    Image.new("RGB", (750, 1334), (128, 128, 128)).save(whole)
    data = whole.read_bytes()
    broken = tmp_path / "broken.png"
    broken.write_bytes(data[: len(data) // 2])

    out = tmp_path / "out"
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(out),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={broken}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    assert not out.exists()


def test_a_render_round_clears_the_previous_screen_reports(tmp_path: Path) -> None:
    """A `--render` round can delete the picture those reports point at."""
    from psd2ui.commands.uiir import run_uiir
    from psd_tools.constants import Resource

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert (out / "screen" / "ugui-demo.json").exists()

    psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    stripped = tmp_path / "art" / "screens" / "NoPreview.psd"
    stripped.parent.mkdir(parents=True, exist_ok=True)
    psd.save(stripped)
    assert run_uiir(psd_path=stripped, out_dir=out, project_root=tmp_path, render_layers=True) == 0
    # The render round deleted reference.png, so the old report now points at a
    # file that is gone; it must not survive.
    assert not (out / "screen").exists()


def test_a_missing_preview_is_printed_not_only_recorded(tmp_path: Path, capsys) -> None:
    from psd2ui.uiir import render
    from psd_tools.constants import Resource

    psd, doc = read_demo()
    psd.image_resources.get_data(Resource.VERSION_INFO).has_composite = False
    result = render.render(doc, tmp_path / "render", backend="psd_tools", diags=diagnostics.Diagnostics())
    assert result.reference is None
    assert "没有合并预览图" in capsys.readouterr().err


def test_real_eight_bit_files_of_every_usual_mode_are_accepted(tmp_path: Path) -> None:
    """Real files, not `Image.new`: a picture built in memory has no decoder
    evidence at all, so it would exercise the short-circuit rather than the check.
    """
    samples = {
        "rgb.png": Image.new("RGB", (8, 8)),
        "rgba.png": Image.new("RGBA", (8, 8), (0, 0, 0, 128)),
        "gray.png": Image.new("L", (8, 8), 200),
        "gray_alpha.png": Image.new("LA", (8, 8), (200, 128)),
        "palette.png": Image.new("P", (8, 8)),
    }
    for name, picture in samples.items():
        path = tmp_path / name
        picture.save(path)
        assert fidelity.open_candidate(path)[0].problem is None, name
    jpeg = tmp_path / "shot.jpg"
    Image.new("RGB", (8, 8), (10, 20, 30)).save(jpeg, quality=90)
    assert fidelity.open_candidate(jpeg)[0].problem is None


def test_a_sixteen_bit_ppm_is_refused_too(tmp_path: Path) -> None:
    """PPM carries its depth in the codec args, not in the rawmode string."""
    path = tmp_path / "wide.ppm"
    path.write_bytes(b"P6\n8 8\n65535\n" + (300).to_bytes(2, "big") * 3 * 8 * 8)
    with Image.open(path) as opened:
        assert opened.mode == "RGB"
    assert fidelity.open_candidate(path)[0].problem is not None


def test_a_sixteen_bit_tiff_is_refused_too(tmp_path: Path) -> None:
    import numpy as np

    path = tmp_path / "wide.tiff"
    # This one is refused by the *mode* rule (`I;16`), not by the BitsPerSample
    # tag; the tag path has its own case in
    # `test_a_planar_sixteen_bit_tiff_is_refused`.
    Image.fromarray(np.full((8, 8), 400, dtype=np.uint16)).save(path)
    assert fidelity.open_candidate(path)[0].problem is not None


def test_an_eight_bit_tiled_tiff_is_accepted(tmp_path: Path) -> None:
    """A TIFF tile carries its row stride in the codec args, not a bit depth.

    A 128px-wide RGB tile makes that number 384.  A rule of "any integer above 255
    means deep pixels" would read it as 384 bits per channel and refuse an
    ordinary 8-bit file -- which is why the maxval reading is limited to the
    PPM/PGM/PBM family.
    """
    import numpy as np

    import tifffile
    path = tmp_path / "tiled.tif"
    pixels = (np.arange(64 * 500 * 3) % 251).astype("uint8").reshape((64, 500, 3))
    tifffile.imwrite(path, pixels, photometric="rgb", tile=(16, 128))
    with Image.open(path) as opened:
        assert opened.mode == "RGB"
        strides = [
            item
            for tile in opened.tile
            for item in (tile.args if isinstance(tile.args, tuple) else ())
            if isinstance(item, int) and item > 255
        ]
    # The fixture only means something if a stride really is above 255.
    assert strides
    assert fidelity.open_candidate(path)[0].problem is None


def test_an_unknown_screen_name_says_which_documents_are_searched(tmp_path: Path, capsys) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=["nope=psd_tools"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    message = capsys.readouterr().err
    assert "没有名为 nope 的界面" in message
    assert "只支持入口 PSD 的界面" in message

def test_a_candidate_base_says_where_its_path_is_relative_to(tmp_path: Path) -> None:
    """`bases` must not claim `project` for a path outside it."""
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    # Inside the project root: a path a committed artifact can reproduce.  The
    # candidate sits directly in the root, so the relative path has no directory --
    # `base` is what tells the reader which, not the presence of a slash.
    inside = tmp_path / "out-inside"
    assert (
        run_uiir(
            psd_path=DEMO_PSD,
            out_dir=inside,
            project_root=tmp_path,
            screens={"ugui-demo": str(candidate)},
        )
        == 0
    )
    report = json.loads((inside / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["candidate"]["base"] == "project"
    assert report["candidate"]["file"] == "candidate.png"

    # Outside it: the file name is all there is, and the record says so instead of
    # claiming a project-relative path that does not resolve.
    outside = tmp_path / "nested" / "deeper" / "out"
    assert (
        run_uiir(
            psd_path=DEMO_PSD,
            out_dir=outside,
            project_root=tmp_path / "nested" / "deeper",
            screens={"ugui-demo": str(candidate)},
        )
        == 0
    )
    report = json.loads((outside / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["candidate"]["base"] == "none"
    assert report["candidate"]["file"] == "candidate.png"
    # Same file name, different claim: the base is what distinguishes them.
    assert report["candidate"]["sha256"]

def test_a_failed_run_puts_the_previous_reports_back(tmp_path: Path) -> None:
    """Parking the old reports must be reversible: a failure loses nothing."""
    from psd2ui.commands.uiir import SCREEN_STASH, run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    before = (out / "screen" / "ugui-demo.json").read_bytes()

    # Make the render fail: a plain file where the layer directory has to go.
    (out / "render").mkdir(exist_ok=True)
    (out / "render" / "layers").write_text("not a directory", encoding="utf-8")
    with pytest.raises((OSError, ValueError)):
        run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, render_layers=True)
    # The previous run's evidence is back, and no stash is left behind.
    assert (out / "screen" / "ugui-demo.json").read_bytes() == before
    assert not (out / SCREEN_STASH).exists()


def test_parked_reports_are_removed_once_the_new_run_wrote_its_own(tmp_path: Path) -> None:
    from psd2ui.commands.uiir import SCREEN_STASH, run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    (out / "screen" / "ghost.json").write_text("{}", encoding="utf-8")
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert not (out / "screen" / "ghost.json").exists()
    assert not (out / SCREEN_STASH).exists()

def planar_sixteen_bit_tiff(path: Path, size=(64, 100), value=300) -> Path:
    """An uncompressed planar (separate) 16-bit RGB TIFF, written by hand.

    Pillow reports it as plain ``RGB``, and its per-plane codec args are
    ``('R', 0, 1)`` / ``('G', 0, 1)`` / ``('B', 0, 1)`` -- no ``;16`` rawmode and no
    numeric maximum like PPM's.  The only evidence of the depth is the TIFF
    BitsPerSample tag, which is why that tag has to be read: without it a correctly
    exported 16-bit screenshot decodes to its low byte and the report blames the
    product for a 99% difference.
    """
    import struct

    width, height = size
    planes = [b"".join(struct.pack(">H", value) * width for _ in range(height)) for _ in range(3)]
    cursor = 8
    offsets = []
    for plane in planes:
        offsets.append(cursor)
        cursor += len(plane)
    ifd_offset = cursor
    extra_start = ifd_offset + 2 + 12 * 10 + 4
    extra = b""

    def place(payload: bytes) -> int:
        nonlocal extra
        position = extra_start + len(extra)
        extra += payload
        return position

    bits_at = place(struct.pack("<3H", 16, 16, 16) + b"\0\0")
    offsets_at = place(struct.pack("<3I", *offsets))
    counts_at = place(struct.pack("<3I", *[len(plane) for plane in planes]))

    out = bytearray(b"II" + struct.pack("<HI", 42, ifd_offset))
    for plane in planes:
        out += plane
    assert len(out) == ifd_offset
    entries = [
        (256, 3, 1, width),
        (257, 3, 1, height),
        (258, 3, 3, bits_at),
        (259, 3, 1, 1),
        (262, 3, 1, 2),
        (273, 4, 3, offsets_at),
        (277, 3, 1, 3),
        (278, 4, 1, height),
        (279, 4, 3, counts_at),
        (284, 3, 1, 2),
    ]
    out += struct.pack("<H", len(entries))
    for tag, kind, count, value in entries:
        if kind == 3 and count == 1:
            out += struct.pack("<HHIHH", tag, kind, count, value, 0)
        else:
            out += struct.pack("<HHII", tag, kind, count, value)
    out += struct.pack("<I", 0)
    assert len(out) == extra_start, (len(out), extra_start)
    out += extra
    path.write_bytes(bytes(out))
    return path


def test_a_planar_sixteen_bit_tiff_is_refused(tmp_path: Path) -> None:
    """The one case where the BitsPerSample tag is the only evidence left."""
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    wide = planar_sixteen_bit_tiff(tmp_path / "planar16.tif")
    with Image.open(wide) as opened:
        assert opened.mode == "RGB"
        rawmodes = [tile.args[0] for tile in opened.tile]
        assert all("16" not in mode for mode in rawmodes), rawmodes
        assert opened.tag_v2.get(258) == (16, 16, 16)
    assert fidelity.open_candidate(wide)[0].problem is not None

    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={wide}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    assert not (tmp_path / "out").exists()

def test_a_candidate_is_decoded_once_and_measured_as_it_was_judged(tmp_path: Path, monkeypatch) -> None:
    """Judging and measuring must share one decode.

    A second `open()` of the path would leave a window in which the file is
    replaced by a 16-bit picture after it passed the check -- which reproduces the
    "99% difference" false positive this check exists to prevent.
    """
    from psd2ui.commands.uiir import run_uiir
    from psd2ui.uiir import fidelity

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    reads: list[str] = []
    original = Path.read_bytes

    def counting(self, *args, **kwargs):
        reads.append(str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", counting)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT,
                    screens={"ugui-demo": str(candidate)}) == 0
    # One read of the candidate's bytes: they are judged, measured and hashed as
    # one file.  A second read would be the bug this test exists for.
    assert sum(1 for path in reads if path == str(candidate)) == 1, reads
    import hashlib

    report = json.loads((out / "screen" / "ugui-demo.json").read_text(encoding="utf-8"))
    assert report["candidate"]["sha256"] == hashlib.sha256(candidate.read_bytes()).hexdigest()


def test_a_failed_cleanup_of_the_parked_reports_does_not_discard_this_run(tmp_path: Path, monkeypatch) -> None:
    """Dropping last run's stash is cleanup; failing it must not roll back a good run."""
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    marker = (out / "screen" / "ugui-demo.json").read_bytes()

    # This run's numbers differ, so a rolled-back report is distinguishable.
    other = tmp_path / "other.png"
    Image.new("RGB", (750, 1334), (12, 34, 56)).save(other)

    import psd2ui.commands.uiir as module

    def failing_drop(path):
        raise ValueError("无法删除上一轮的界面报告：模拟失败")

    monkeypatch.setattr(module, "drop_stashed_reports", failing_drop)
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(other)}) == 0
    # This run's report survived: it is not the previous one.
    assert (out / "screen" / "ugui-demo.json").read_bytes() != marker

def test_a_symlinked_screen_directory_is_cleared_instead_of_blocking_forever(tmp_path: Path) -> None:
    """`rmtree` refuses symlinks; a leftover one must not block every later run."""
    from psd2ui.commands.uiir import run_uiir

    out = tmp_path / "out"
    out.mkdir()
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "demo.json").write_text("{}", encoding="utf-8")
    (out / "screen").symlink_to(target, target_is_directory=True)

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert (out / "screen" / "ugui-demo.json").is_file()
    assert not (out / "screen").is_symlink()
    # The link target is untouched: only the link was removed.
    assert (target / "demo.json").exists()


def test_an_empty_out_dir_does_not_skip_the_candidate_check(tmp_path: Path, monkeypatch) -> None:
    """`""` is falsy but not None: the two checks must agree, or the invariant fires.

    With a falsy-but-not-None directory the candidate was skipped by one check and
    used by the other, so the run died on the internal guard after writing a truth
    picture into the working directory.
    """
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    monkeypatch.chdir(tmp_path)
    assert run_uiir(psd_path=DEMO_PSD, out_dir="", project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert (tmp_path / "screen" / "ugui-demo.json").is_file()

def test_the_library_api_refuses_check_with_any_writing_switch(tmp_path: Path) -> None:
    """The CLI guards this too, but the API is reachable on its own."""
    from psd2ui.commands.uiir import UsageError, run_uiir

    for kwargs in (
        {"screens": {"ugui-demo": fidelity.PSD_TOOLS}},
        {"render_layers": True},
        {"baseline_a": str(tmp_path)},
        {"baseline_b": str(tmp_path)},
    ):
        with pytest.raises(UsageError):
            run_uiir(psd_path=DEMO_PSD, out_dir=None, project_root=REPO_ROOT, check_only=True, **kwargs)

def test_a_dangling_screen_symlink_does_not_block_every_later_run(tmp_path: Path) -> None:
    """`exists()` is False for a dangling link; leaving it blocks `mkdir` forever."""
    from psd2ui.commands.uiir import run_uiir

    psd, doc = read_demo()
    candidate, _, _ = candidate_with_a_red_block(tmp_path, psd, doc)
    out = tmp_path / "out"
    out.mkdir()
    (out / "screen").symlink_to(tmp_path / "never-created", target_is_directory=True)
    assert not (out / "screen").exists()  # dangling

    assert run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, screens={"ugui-demo": str(candidate)}) == 0
    assert (out / "screen" / "ugui-demo.json").is_file()
    assert not (out / "screen").is_symlink()


def test_a_candidate_record_without_a_fingerprint_is_refused() -> None:
    """Omitting the measured sha256 must fail, not silently hash the path."""
    from psd2ui.commands.uiir import _candidate_record

    with pytest.raises(ValueError):
        _candidate_record(str(DEMO_PSD), REPO_ROOT)


def test_an_unreadable_candidate_names_the_format_not_a_memory_address(
    tmp_path: Path, capsys
) -> None:
    from psd2ui.commands.uiir import _run
    from types import SimpleNamespace

    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image at all")
    args = SimpleNamespace(
        psd_path=str(DEMO_PSD),
        out=str(tmp_path / "out"),
        project=None,
        project_root=str(REPO_ROOT),
        check=False,
        backend="psd_tools",
        render=False,
        baseline_a=None,
        baseline_b=None,
        screens=[f"ugui-demo={broken}"],
        screen_threshold=fidelity.DEFAULT_THRESHOLD,
    )
    assert _run(args) == 2
    message = capsys.readouterr().err
    # The exit code is the same before and after the wording fix, so asserting it
    # alone would keep passing with the bug back: name the text.
    assert "不是可识别的图片格式" in message
    assert "0x" not in message
    assert "BytesIO" not in message

def test_a_failed_run_restores_even_a_dangling_parked_stash(tmp_path: Path, monkeypatch) -> None:
    """Every predicate on the stash must agree, or a rollback silently skips it."""
    from psd2ui.commands.uiir import run_uiir

    # No candidate picture: this test checks the rollback path, not a comparison,
    # and building one costs about half a second per run.
    out = tmp_path / "out"
    out.mkdir()
    (out / "screen").symlink_to(tmp_path / "never-created", target_is_directory=True)

    import psd2ui.commands.uiir as module

    def boom(*args, **kwargs):
        raise ValueError("模拟渲染失败")

    monkeypatch.setattr(module, "_render", boom)
    with pytest.raises(ValueError):
        run_uiir(psd_path=DEMO_PSD, out_dir=out, project_root=REPO_ROOT, render_layers=True)
    # The parked stash was a dangling link; it must be put back, not abandoned.
    # `exists()` is False for a dangling link whether or not it is still there, so
    # that assertion alone would pass with the stash abandoned; `is_symlink()` is
    # what distinguishes "restored" from "lost".
    assert (out / "screen").is_symlink()
    assert not (out / ".screen.previous").exists()
    assert not (out / ".screen.previous").is_symlink()

@pytest.mark.parametrize("shape", ["directory", "file", "symlink"])
def test_restoring_puts_the_previous_reports_back_over_any_leftover(tmp_path: Path, shape: str) -> None:
    """`rename` onto a non-directory fails with ENOTDIR, and the rollback swallows it.

    The current call graph never leaves a non-directory at `screen/` when it rolls
    back, but the restore function is public and the guard is one line: without
    this test, reverting it to plain `rmtree` goes unnoticed.
    """
    from psd2ui.commands.uiir import restore_stashed_reports

    out = tmp_path / "out"
    out.mkdir()
    stash = out / ".screen.previous"
    stash.mkdir()
    (stash / "old.json").write_text("{}", encoding="utf-8")
    leftover = out / "screen"
    if shape == "directory":
        leftover.mkdir()
        (leftover / "half-written.json").write_text("{}", encoding="utf-8")
    elif shape == "file":
        leftover.write_text("not a directory", encoding="utf-8")
    else:
        leftover.symlink_to(tmp_path / "dangling-target", target_is_directory=True)

    restore_stashed_reports(out)

    assert (out / "screen").is_dir() and not (out / "screen").is_symlink()
    assert (out / "screen" / "old.json").exists()
    assert not stash.exists() and not stash.is_symlink()
    if shape == "directory":
        assert not (out / "screen" / "half-written.json").exists()

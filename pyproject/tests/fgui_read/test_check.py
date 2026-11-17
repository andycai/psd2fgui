"""S5: the report, the structural check and the pixel comparison.

Each of the three answers a question the others cannot, so each is asserted where
it can fail on its own:

* the **check** compares a written file with the plan it came from, and must
  notice a layer that was removed, moved or renamed -- a check that only proved
  "the file opens" would pass on an empty document;
* the **comparison** must put a difference inside a region when the region
  explains it, and leave it as residue when it does not;
* the **report** must be byte-identical between two runs of the same input, or a
  diff of two runs is noise.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from psd_tools import PSDImage

from psd2ui.fgui_read import (
    check,
    compare,
    plan,
    psd_write,
    read_project,
    text,
)
from psd2ui.fgui_read import (
    report as report_module,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT = REPO_ROOT / "fguiproject"
SOURCE_DESIGN = REPO_ROOT / "art" / "screens" / "ugui-demo.psd"


@pytest.fixture(scope="module")
def demo():
    reading = read_project(PRODUCT)
    package = reading.project.package("ugui-demo")
    assert package is not None
    screen = next(c for c in package.components if c.name == "ugui-demo.xml")
    return reading, screen


@pytest.fixture(scope="module")
def written(demo, tmp_path_factory: pytest.TempPathFactory):
    reading, screen = demo
    out = tmp_path_factory.mktemp("product") / "screen.psd"
    built = plan.build(reading, screen, text_findings=text.TextFindings())
    written = psd_write.write_screen(reading, screen, out)
    return built, written, out


def test_a_freshly_written_product_passes_its_own_check(written) -> None:
    built, _, out = written
    assert check.check(built, out) == []


def test_the_check_notices_a_removed_layer(written, tmp_path: Path) -> None:
    """The negative control: the check must fail on a product that lost a layer."""
    _, _, out = written
    document = PSDImage.open(out)
    keep = list(document)[1:]
    damaged = tmp_path / "damaged.psd"
    trimmed = PSDImage.new("RGB", document.size, color=(255, 255, 255), depth=8)
    layers = [layer for layer in keep if not layer.is_group()]
    for layer in layers[: max(1, len(layers) // 2)]:
        trimmed.create_pixel_layer(
            layer.topil() or Image.new("RGBA", (1, 1)),
            name=layer.name,
            top=layer.bbox[1],
            left=layer.bbox[0],
        )
    trimmed.save(damaged)

    problems = check.check(written[0], damaged)
    assert problems, "a product missing most of its layers must not pass"


def test_the_check_notices_a_moved_layer(written, tmp_path: Path) -> None:
    """A layer three pixels off is a writer defect, and the check must say so."""
    built, _, _ = written
    moved = dataclasses.replace(
        next(
            layer
            for layer in built.layers
            if isinstance(layer, plan.Picture)
        ),
        top=built.layers[0].top + 3,  # type: ignore[union-attr]
    )
    shifted = plan.Plan(size=built.size, layers=(moved, *built.layers[1:]))
    out = tmp_path / "shifted.psd"
    psd_write.write_plan(shifted, out, screen="shifted")

    problems = check.check(built, out)
    assert any("box" in str(problem) for problem in problems), problems


def test_a_type_layer_is_reported_as_text(tmp_path: Path) -> None:
    """The text reader only answers for layers that really are text."""
    reader = read_project(PRODUCT)
    package = reader.project.package("ugui-demo")
    assert package is not None
    screen = next(c for c in package.components if c.name == "ugui-demo.xml")
    built = plan.build(
        reader, screen, text_mode="layers", text_findings=text.TextFindings()
    )
    assert any(isinstance(layer, plan.TextLayer) for layer in built.layers)
    assert built.text_regions


def test_a_type_layer_may_outgrow_its_box_around_its_anchor() -> None:
    """A caption wider than its box is the design, not a defect.

    The editor writes a ``singleLine`` caption in a box a few pixels wide and lets
    the type overflow it symmetrically; it shrink-fits others, and a substituted
    face changes the ink's size either way -- so the declared box and the ink box
    never agree.  What does stay checkable is the anchor the type hangs off.
    """
    declared = check.Node(
        "title", "type", (100, 100, 140, 140), text=True, anchor=("center", "middle")
    )
    wider = check.Node("title", "type", (90, 105, 150, 145), text=True)
    problems: list[check.Problem] = []
    check._compare(declared, wider, "", problems)
    assert problems == []

    moved = check.Node("title", "type", (140, 105, 200, 145), text=True)
    shifted: list[check.Problem] = []
    check._compare(declared, moved, "", shifted)
    assert shifted, "a caption that left its box must still be reported"


def test_a_difference_inside_a_region_is_explained() -> None:
    left = np.zeros((20, 20, 3), dtype=int)
    right = left.copy()
    right[5:8, 5:8] = 255
    result = compare.compare(left, right, regions={"hole": [(5, 5, 3, 3)]}, spill=0)
    assert result.residue == 0
    assert result.explained == {"hole": 9}
    assert result.differing == 9


def test_a_difference_outside_every_region_is_residue() -> None:
    left = np.zeros((20, 20, 3), dtype=int)
    right = left.copy()
    right[15:18, 15:18] = 255
    result = compare.compare(left, right, regions={"hole": [(0, 0, 3, 3)]}, spill=0)
    assert result.residue == 9
    assert result.explained == {"hole": 0}


def test_a_difference_within_the_tolerance_is_not_counted() -> None:
    left = np.zeros((4, 4, 3), dtype=int)
    right = left + compare.TOLERANCE
    assert compare.compare(left, right).differing == 0
    assert compare.compare(left, right + 1).differing == 16


def test_the_design_and_its_restore_differ_only_in_text(demo, written) -> None:
    """The end-to-end pixel claim, at the numbers the report states."""
    built, _, out = written
    boxes = [(rect.x, rect.y, rect.width, rect.height) for rect in built.text_regions]
    result = compare.compare(
        compare.composite(SOURCE_DESIGN),
        compare.composite(out),
        regions={"text": boxes},
    )
    assert result.residue == 0
    assert result.ratio > 0, "the run under test must actually differ somewhere"


def test_the_report_is_byte_identical_between_runs(demo, written, tmp_path: Path) -> None:
    reading, screen = demo
    built, written_report, _ = written
    one = report_module.build_report(reading, screen, built, written_report)
    two = report_module.build_report(reading, screen, built, written_report)
    first = report_module.write(tmp_path / "a.json", one)
    second = report_module.write(tmp_path / "b.json", two)
    assert first.read_bytes() == second.read_bytes()


def test_the_report_states_what_it_could_not_draw(demo, written) -> None:
    reading, screen = demo
    built, written_report, _ = written
    payload = report_module.build_report(reading, screen, built, written_report).report()
    assert payload["schema"] == report_module.SCHEMA
    assert payload["component"] == "ugui-demo.xml"
    assert as_dict(payload["plan"])["undrawn"] == {}
    assert as_dict(payload["written"])["layers"] > 0  # type: ignore[operator]
    assert payload["pixels"] is None, "no comparison was made, so none is claimed"
    assert json.loads(json.dumps(payload))["size"] == list(screen.size)


def as_dict(value: object) -> dict:
    """A nested entry of the report, asserted to be a mapping before use."""
    assert isinstance(value, dict), f"expected a mapping, found {type(value).__name__}"
    return value


def test_a_run_that_left_something_undrawn_is_not_complete(demo, written) -> None:
    reading, screen = demo
    built, written_report, _ = written
    complete = report_module.build_report(reading, screen, built, written_report)
    assert complete.complete

    built.undrawn["loader: 后续切片"] = 1
    incomplete = report_module.build_report(reading, screen, built, written_report)
    assert not incomplete.complete

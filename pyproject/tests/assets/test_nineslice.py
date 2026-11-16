"""Nine-slice detection: constant bands, border and confidence (design D-2, plan T-03, AC-5).

Three hard constraints decide whether a border may be published at all: every
border stays within half of its dimension, the four corners are not constant,
and the stretchable middle stays wider than one pixel. Each one is exercised on
a sample whose correct answer is known by construction, and the sample document
pins the detector to real data.
"""

from __future__ import annotations

import numpy as np
import pytest

from psd2ui.assets import nineslice

from tests.assets.conftest import REPO_ROOT, bbox_size, node_of_size
from tests.assets.synthetic import (
    BASE,
    EDGE,
    banded_plate,
    framed_plate,
    gradient_plate,
    overwide_plate,
    rounded_rect,
    vertical_gradient_button,
)


def test_rounded_rectangle_yields_the_border_its_radius_defines():
    result = nineslice.detect(rounded_rect(width=20, height=20, radius=5))

    assert result.stretchable is True
    assert result.border == (5, 5, 5, 5)
    assert result.reason is None


def test_border_is_ordered_left_bottom_right_top():
    # Distinct borders on every side, so a transposed order cannot pass by luck.
    result = nineslice.detect(banded_plate(40, 24, top=3, bottom=5, left=7, right=9))

    assert result.stretchable is True
    assert result.border == (7, 5, 9, 3)


def test_confidence_is_one_minus_the_widest_border_ratio():
    result = nineslice.detect(banded_plate(40, 24, top=3, bottom=5, left=7, right=9))

    assert result.confidence == pytest.approx(1 - 9 / 40)


def test_solid_colour_is_not_a_slice():
    result = nineslice.detect(np.full((20, 20, 4), 255, dtype=np.uint8))

    assert result.stretchable is False
    assert result.border is None
    assert result.reason == nineslice.REASON_DEGENERATE_BAND


def test_noise_has_no_constant_band():
    rng = np.random.default_rng(20260910)
    result = nineslice.detect(rng.integers(0, 256, size=(20, 20, 4), dtype=np.uint8))

    assert result.stretchable is False
    assert result.reason == nineslice.REASON_NO_CONSTANT_BAND


def test_a_single_constant_row_is_not_stretchable():
    # top=9 and bottom=10 leave exactly one constant row, which cannot stretch.
    result = nineslice.detect(banded_plate(20, 20, top=9, bottom=10, left=5, right=5))

    assert result.stretchable is False
    assert result.reason == nineslice.REASON_DEGENERATE_BAND


def test_a_square_corner_is_a_slice_not_a_refusal():
    """The old rule refused a flat corner; a square-cornered plate is normal.

    What disqualifies an image is having *nothing* but the middle colour around
    it, and that is a separate case — see
    ``test_a_plate_with_nothing_but_its_middle_colour_is_refused``.
    """
    plate = banded_plate(40, 24, top=3, bottom=5, left=7, right=9, corner_detail=False)

    result = nineslice.detect(plate)

    assert result.stretchable is True
    assert result.border == (7, 5, 9, 3)


def test_a_plate_with_nothing_but_its_middle_colour_is_refused():
    """A solid field with a border drawn around it is a rectangle, not a slice."""
    plate = np.full((24, 40, 4), BASE, dtype=np.uint8)

    result = nineslice.detect(plate)

    assert result.stretchable is False
    assert result.border is None


def test_sample_sliced_asset_is_stretchable(sample_slices, nodes):
    node_id = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    result = sample_slices[node_id]

    assert result.stretchable is True
    assert result.border == (5, 5, 5, 5)
    assert max(result.border) <= 10
    assert 0.0 <= result.confidence <= 1.0


def test_sample_stretchable_assets_are_the_measured_ones(sample_slices, nodes):
    """The set grew when the detector stopped asking for whole uniform rows.

    Measured 2026-11-09: the previous rule found four assets because it required
    a row to be one colour from edge to edge, which a framed plate never is.  The
    current rule finds seven, and each one is checked to be safe by the same
    geometric test the writer relies on -- the assertion pins the set so a future
    change has to say what it added or removed.

    Measured 2026-11-13: ten, because keeping the *widest* frame candidate stopped
    `ButtonBlack`'s 11-pixel corner radius from being cut off the candidate list.
    """
    stretchable = sorted(
        nodes[node_id]["name"]
        for node_id, result in sample_slices.items()
        if result.stretchable
    )

    assert stretchable == [
        "ButtonBlack",
        "DropdownBg.bg",
        "Panel.bg",
        "ToggleBg.bg",
        "ToggleBg.bg",
        "VbarBG.sliced",
        "VbarFill.vbar",
        "ref VbarBG.vbarbg",
        "ref VbarBG.vbarbg",
        "ref VbarFill.vbar",
    ]


def test_every_published_border_stays_within_half_of_its_dimension(sample_slices, nodes):
    checked = 0
    for node_id, result in sample_slices.items():
        if not result.stretchable:
            assert result.border is None
            continue
        left, bottom, right, top = result.border
        width, height = bbox_size(nodes[node_id]["bbox"])
        assert left <= width // 2 and right <= width // 2
        assert top <= height // 2 and bottom <= height // 2
        checked += 1
    assert checked == 10


def test_a_border_beyond_half_the_dimension_is_rejected():
    result = nineslice.detect(overwide_plate())

    assert result.stretchable is False
    assert result.border is None
    assert result.reason == nineslice.REASON_BORDER_TOO_WIDE


def test_non_stretchable_sample_assets_report_a_reason(sample_slices):
    reasons = {result.reason for result in sample_slices.values() if not result.stretchable}

    assert None not in reasons
    assert reasons <= set(nineslice.REASONS)


# --- what a band may carry ---------------------------------------------------
#
# Measured on the sample document: ``面板 #9`` is a real nine-slice plate whose
# bands are solid, yet the detector called it ``degenerate_band`` -- because it
# asked whether a whole row is a single colour, and a row of a framed plate never
# is (the two corner columns differ).  These tests pin the property that actually
# decides safety: uniformity *along the direction of the stretch*.


def test_a_framed_plate_is_a_slice_even_when_its_band_is_solid():
    result = nineslice.detect(framed_plate(120, 80, inset=12))

    assert result.stretchable is True
    assert result.border == (12, 12, 12, 12)


def test_a_square_cornered_plate_is_not_rejected_for_being_flat():
    """A flat corner block is a shape, not a defect."""
    result = nineslice.detect(framed_plate(120, 80, inset=12, corner_detail=False))

    assert result.stretchable is True
    assert result.border == (12, 12, 12, 12)


def test_the_verdict_names_both_axes_when_both_are_safe():
    result = nineslice.detect(framed_plate(120, 80, inset=10))

    assert result.axes == ("horizontal", "vertical")


def test_a_gradient_across_the_side_bands_cannot_stretch_vertically():
    """Left/right bands are stretched vertically: a change across y is unsafe."""
    image = gradient_plate(120, 80, inset=12, side_along_y=True)

    both = nineslice.detect(image)
    one = nineslice.detect(image, allow_single_axis=True)

    assert both.stretchable is False
    assert one.stretchable is True
    assert one.axes == ("horizontal",)
    assert one.border == (12, 0, 12, 0)

def test_a_vertically_gradient_rounded_button_slices_one_way():
    """The most common resizable button: a fill gradient inside round corners.

    Only the two rows that touch the corner circle are narrower than the shape,
    so the radius is proposed by two lines while six inner frames are proposed by
    more, and ranking by support alone cut the real border off the list.  The
    refusal that came out was ``border_too_wide`` -- an instruction to narrow a
    frame that was already correct.
    """
    image = vertical_gradient_button(240, 60, radius=12)

    one = nineslice.detect(image, allow_single_axis=True)

    assert one.stretchable is True
    assert one.axes == ("horizontal",)
    assert one.border == (12, 0, 12, 0)


def test_a_vertically_gradient_rounded_button_refuses_both_axes():
    image = vertical_gradient_button(240, 60, radius=12)

    both = nineslice.detect(image)

    assert both.stretchable is False
    assert both.reason is not None


def test_a_gradient_across_the_top_bands_cannot_stretch_horizontally():
    image = gradient_plate(120, 80, inset=12, top_along_x=True)

    one = nineslice.detect(image, allow_single_axis=True)

    assert one.stretchable is True
    assert one.axes == ("vertical",)
    assert one.border == (0, 12, 0, 12)


def test_a_single_axis_border_is_not_published_unless_it_is_asked_for():
    image = gradient_plate(120, 80, inset=12, side_along_y=True)

    result = nineslice.detect(image)

    assert result.stretchable is False


def test_a_middle_that_cannot_stretch_either_way_is_refused():
    """The middle is stretched in both directions, so it has to be one colour."""
    checker = np.zeros((56, 96, 4), dtype=np.uint8)
    for y in range(56):
        for x in range(96):
            checker[y, x] = BASE if (x // 8 + y // 8) % 2 == 0 else EDGE
    image = gradient_plate(120, 80, inset=12, middle=checker)

    assert nineslice.detect(image).stretchable is False
    assert nineslice.detect(image, allow_single_axis=True).stretchable is False


# --- measured against the other sample document ------------------------------
#
# These two plates live in ``Main.psd`` / ``Popup.psd``, not in the ``ugui-demo``
# tree the fixtures above read, so they are read from the documents directly.


def _plate(plate: str):
    import numpy as np
    from psd_tools import PSDImage

    from psd2ui.assets import export

    for name in ("Main.psd", "Popup.psd"):
        psd = PSDImage.open(REPO_ROOT / "art" / "screens" / name)
        for layer in psd.descendants():
            if layer.name == plate:
                image = layer.topil()
                if image is None:
                    raise ValueError(f"{plate} has no raster")
                return np.asarray(image.convert("RGBA"))
    raise KeyError(plate)


def test_the_sample_plate_with_solid_bands_is_a_slice():
    """``面板 #9``: solid bands with decorated corners; the old rule refused it."""
    result = nineslice.detect(_plate("面板 #9"))

    assert result.stretchable is True
    assert result.border == (12, 12, 12, 12)


def test_the_sample_dialog_plate_is_a_slice():
    result = nineslice.detect(_plate("弹窗底"))

    assert result.stretchable is True
    assert result.border == (10, 10, 10, 10)

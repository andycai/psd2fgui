"""Low-confidence nine-slice fallback (design D-2, plan T-04, AC-6).

A border is only published when the decomposition is trustworthy. When it is not,
the resource is stretched as a whole and the reason is written down, so an
auditor can tell a deliberate fallback from a missing feature.
"""

from __future__ import annotations

import numpy as np

from psd2ui.assets import nineslice

from tests.assets.conftest import node_of_size, usage_of
from tests.assets.synthetic import banded_plate, rippled_corners


def test_the_confidence_threshold_is_a_single_named_constant():
    assert nineslice.NINESLICE_CONFIDENCE_THRESHOLD == 0.6


def test_a_border_wider_than_the_threshold_allows_falls_back():
    # left/right of 9 on a 20 pixel plate is 45% of the width.
    result = nineslice.detect(banded_plate(20, 20, top=4, bottom=4, left=9, right=9))

    assert result.stretchable is False
    assert result.border is None
    assert result.reason == nineslice.REASON_LOW_CONFIDENCE
    assert result.confidence is not None
    assert result.confidence < nineslice.NINESLICE_CONFIDENCE_THRESHOLD


def test_a_border_at_the_threshold_still_publishes():
    # left/right of 8 on a 20 pixel plate is 40%, which is the last accepted width.
    result = nineslice.detect(banded_plate(20, 20, top=4, bottom=4, left=8, right=8))

    assert result.confidence == 0.6
    assert result.stretchable is True
    assert result.border == (8, 4, 8, 4)


def test_a_one_level_ripple_is_absorbed_by_the_tolerance():
    """`rippled_corners` differs by one level, which is what the tolerance is for.

    A 1-level difference is a re-export artefact, not a design (measured: the
    sample's button differs from its own composite by up to 1 level on 489
    pixels).  With ``TOLERANCE = 2`` such a plate is uniform, so it is refused as
    a coloured rectangle rather than sliced -- the same answer, reached earlier.
    """
    result = nineslice.detect(rippled_corners())

    assert result.stretchable is False
    assert result.border is None
    assert result.reason == nineslice.REASON_DEGENERATE_BAND


def test_real_nine_slice_assets_are_not_dragged_into_the_fallback(sample_slices):
    stretchable = [node_id for node_id, result in sample_slices.items() if result.stretchable]

    # Measured 2026-11-09: nine, up from four, once whole-row uniformity was no
    # longer required.  Ten since 2026-11-13, when a candidate the widest-border
    # rule would have dropped stopped being truncated away (ButtonBlack).  The
    # exact membership is pinned in test_nineslice.py; this asserts the fallback
    # did not swallow the real assets.
    assert len(stretchable) == 10


def test_a_refusal_before_scoring_reports_no_confidence_rather_than_zero():
    """AC-7 auditability: "never measured" must be distinguishable from "scored 0"."""
    early = nineslice.detect(np.zeros((8, 8, 4), dtype=np.uint8))
    scored = nineslice.detect(banded_plate(20, 20, top=4, bottom=4, left=9, right=9))

    assert early.reason == nineslice.REASON_DEGENERATE_BAND
    assert early.confidence is None
    assert scored.reason == nineslice.REASON_LOW_CONFIDENCE
    assert scored.confidence is not None and scored.confidence < 0.6


def test_fallback_reason_is_recorded_for_every_unstretchable_resource(slice_payload):
    for resource_id, record in slice_payload["resources"].items():
        if record["stretchable"]:
            assert "stretch_fallback_reason" not in record
            continue
        assert record["border"] is None
        assert record["stretch_fallback_reason"] in nineslice.REASONS


def test_fallback_resources_are_referenced_as_simple_stretches(slice_payload, nodes):
    node_id = node_of_size(nodes, "Logo.img", 491, 82)
    usage = usage_of(slice_payload, node_id)
    record = slice_payload["resources"][usage["resource"]]

    assert record["stretchable"] is False
    assert record["border"] is None
    assert usage["stretch_mode"] == "simple"

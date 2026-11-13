"""Nine-slice normalised fingerprint (design D-1, plan T-05, AC-4).

The fingerprint is what lets a stretched instance be recognised as the same
resource as its source even though the two images are not pixel-equal. The
sample document supplies both a genuine pair and two look-alikes that must stay
apart, so the tests below pin recall and precision at once.
"""

from __future__ import annotations

import numpy as np
import pytest

from psd2ui.assets import dedup, export, nineslice

from tests.assets.conftest import node_of_size
from tests.assets.synthetic import rounded_rect


def replace_detection(detection: nineslice.Detection) -> nineslice.Detection:
    """The same image judged as not sliceable at all."""
    from dataclasses import replace

    return replace(detection, stretchable=False, border=None)


@pytest.fixture(scope="module")
def fingerprints(demo_tree):
    """Fingerprint of every stretchable pixel node of the sample document."""
    found = {}
    for node in demo_tree.nodes.values():
        if node.kind != "pixel":
            continue
        image = export.layer_rgba(node)
        found[node.id] = dedup.fingerprint(image, nineslice.detect(image))
    return found


def test_the_stretched_instance_shares_the_fingerprint_of_its_source(fingerprints, nodes):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    stretched = node_of_size(nodes, "ref VbarBG.vbarbg", 20, 200)

    assert fingerprints[source] is not None
    assert fingerprints[source] == fingerprints[stretched]


def test_a_same_named_but_unrelated_instance_does_not_share_the_fingerprint(fingerprints, nodes):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    unrelated = node_of_size(nodes, "ref VbarBG.vbarbg", 30, 341)

    assert fingerprints[unrelated] is not None
    assert fingerprints[unrelated] != fingerprints[source]


def test_a_differently_coloured_panel_does_not_share_the_fingerprint(fingerprints, nodes):
    source = node_of_size(nodes, "VbarBG.sliced", 20, 20)
    panel = node_of_size(nodes, "Panel.bg", 450, 341)

    assert fingerprints[panel] is not None
    assert fingerprints[panel] != fingerprints[source]


def test_the_two_look_alikes_are_distinct_from_each_other(fingerprints, nodes):
    unrelated = node_of_size(nodes, "ref VbarBG.vbarbg", 30, 341)
    panel = node_of_size(nodes, "Panel.bg", 450, 341)

    assert fingerprints[unrelated] != fingerprints[panel]


def test_unstretchable_resources_have_no_fingerprint(fingerprints, nodes, sample_slices):
    for node_id, detection in sample_slices.items():
        if not detection.stretchable:
            assert fingerprints[node_id] is None, node_id


def test_the_fingerprint_is_invariant_under_stretching(demo_tree, nodes):
    source = demo_tree.nodes[node_of_size(nodes, "VbarBG.sliced", 20, 20)]
    image = export.layer_rgba(source)
    stretched = dedup.stretch(image, height=140)

    assert not np.array_equal(stretched, image)
    assert dedup.fingerprint(stretched, nineslice.detect(stretched)) == dedup.fingerprint(
        image, nineslice.detect(image)
    )


def test_the_same_corners_with_a_different_border_are_not_the_same_resource():
    """The border is part of the identity, not just scaffolding around it.

    Two plates can share byte-identical corners and still need different borders;
    merging them would stretch the wrong region on one of the two.
    """
    from tests.assets.synthetic import banded_plate

    narrow = banded_plate(40, 40, top=4, bottom=4, left=4, right=4)
    wide = banded_plate(40, 40, top=8, bottom=8, left=8, right=8)
    narrow_detection = nineslice.detect(narrow)
    wide_detection = nineslice.detect(wide)

    assert narrow_detection.border == (4, 4, 4, 4)
    assert wide_detection.border == (8, 8, 8, 8)
    # The corners are the same picture sampled at different widths, so the two
    # identities differ.
    assert dedup.fingerprint(narrow, narrow_detection) != dedup.fingerprint(
        wide, wide_detection
    )


def test_the_border_is_part_of_the_identity_not_just_decorative():
    """Identity is (fingerprint, stretch mode); the border belongs to the fingerprint.

    Two detections of one image with different borders describe different stretch
    behaviour, so they must not share an identity even though the pixels are the
    same object.  The border reaches the fingerprint through the corner block
    shapes, which are exactly the border widths.
    """
    from dataclasses import replace

    image = rounded_rect(width=20, height=20, radius=5)
    real = nineslice.detect(image)
    forged = replace(real, border=(4, 4, 4, 4))

    assert real.border == (5, 5, 5, 5)
    assert dedup.fingerprint(image, real) != dedup.fingerprint(image, forged)


def test_the_stretch_mode_is_part_of_the_identity():
    """A border and no border are different resources, not one resource twice."""
    image = rounded_rect(width=20, height=20, radius=5)
    stretchable = nineslice.detect(image)
    whole = replace_detection(stretchable)

    assert dedup.fingerprint(image, stretchable) is not None
    assert dedup.fingerprint(image, whole) is None


def test_fingerprint_evidence_records_the_border_ratios(demo_tree, nodes):
    node = demo_tree.nodes[node_of_size(nodes, "VbarBG.sliced", 20, 20)]
    image = export.layer_rgba(node)
    evidence = dedup.fingerprint_evidence(image, nineslice.detect(image))

    assert evidence["border"] == [5, 5, 5, 5]
    assert evidence["border_ratio"] == [0.25, 0.25, 0.25, 0.25]
    assert len(evidence["corner_hash"]) == 64
    assert len(evidence["edge_hash"]) == 64
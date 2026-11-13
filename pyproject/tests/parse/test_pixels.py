"""Representative colours and geometric features (design contract 5, plan T-06).

The colours below are measured from the sample document.  They also guard the
single most expensive mistake in this area: layer pixels come back normalised to
0..1, so forgetting to scale by 255 would make every layer look transparent.
"""

from __future__ import annotations

import re

import numpy as np
import pytest
from psd_tools import PSDImage

from psd2ui.parse import pixels, reader

#: Alpha of a pixel that counts as opaque, on the 0..255 scale.
OPAQUE_ALPHA = 204


@pytest.fixture(scope="module")
def tree(demo_psd):
    return reader.read_layers(demo_psd)


@pytest.fixture(scope="module")
def colors(tree):
    return pixels.extract_colors(tree)


@pytest.fixture(scope="module")
def features(tree):
    return pixels.extract_features(tree)


def test_reference_layers_keep_their_measured_colour(tree, colors):
    assert colors[tree.by_name("BgColor.fillcolor").id]["color"] == "#398CBF"
    assert colors[tree.by_name("CircleFilled.filled").id]["color"] == "#00DE3F"
    assert colors[tree.by_name("ButtonBule").id]["color"] == "#00C8D5"


def test_colour_records_carry_alpha_and_sample_size(tree, colors):
    record = colors[tree.by_name("BgColor.fillcolor").id]

    assert record["alpha"] == 255
    assert record["pixels"] == 750 * 1334


def test_no_layer_with_opaque_pixels_is_reported_as_transparent(tree, colors):
    for node in tree.nodes.values():
        if node.kind != "pixel":
            continue
        rgba = (node.layer.numpy() * 255).round().astype(np.uint8)
        opaque = int((rgba[..., 3] > OPAQUE_ALPHA).sum())
        if opaque > 0:
            assert node.id in colors, f"{node.name} was dropped from colors.json"
            assert colors[node.id]["pixels"] == opaque


def test_text_layers_are_not_colour_sampled(tree, colors):
    assert tree.by_name("Shadow").id not in colors


def test_pixel_layer_is_scaled_before_it_is_measured(tree, colors):
    # A layer whose stored alpha maxes out at 128/255 legitimately has no
    # opaque pixels; the point is that the 255-scaling happened at all, which
    # the fully opaque background assertion above already proves.
    panel = tree.by_name("Panel.bg")
    rgba = (panel.layer.numpy() * 255).round().astype(np.uint8)

    assert rgba[..., 3].max() == 128
    assert panel.id not in colors


def test_background_geometry(tree, features):
    record = features[tree.by_name("BgColor.fillcolor").id]

    assert record["aspect_ratio"] == 0.5622
    assert record["fill_ratio"] == 1.0
    assert record["corner_radius"] == 0
    assert record["border_widths"] == {"left": 0, "top": 0, "right": 0, "bottom": 0}
    assert record["row_constancy"] == 1.0
    assert record["column_constancy"] == 1.0
    assert record["child_text_count"] == 0
    assert record["child_image_count"] == 0


def test_circle_is_recognised_as_round(tree, features):
    node = tree.by_name("CircleFilled.filled")
    record = features[node.id]
    left, top, right, bottom = node.bbox

    # The estimator counts the leading rows whose first opaque pixel is inset
    # from the left edge (58 for this 131x131 ring); what matters downstream is
    # that a round layer scores well above zero while a filled rectangle scores
    # exactly zero.
    assert record["corner_radius"] > 0.25 * min(right - left, bottom - top)
    assert record["fill_ratio"] < 0.6
    assert record["row_constancy"] < 0.5


def test_group_counts_its_children_by_kind(tree, features):
    record = features[tree.by_name("Buttons").id]

    assert record["child_text_count"] == 3
    assert record["child_image_count"] == 3
    assert record["fill_ratio"] is None


def test_every_node_has_a_feature_record(tree, features):
    assert sorted(features) == sorted(tree.nodes)


def test_colour_records_are_well_formed(colors):
    for node_id, record in colors.items():
        assert re.fullmatch(r"#[0-9A-F]{6}", record["color"]), node_id
        assert 0 <= record["alpha"] <= 255
        assert record["pixels"] > 0

    # A zero-filled fallback would have collapsed every layer onto one colour.
    assert len({record["color"] for record in colors.values()}) > 1


# --- Pixel data that is not RGBA -------------------------------------------
#
# psd-tools' ``numpy()`` returns the layer's own plane set, not a fixed four:
# ``numpy_io.get_layer_data`` concatenates the transparency plane only when the
# layer has one, and returns None when no channel carries data.  A white-background
# document's base layer has no transparency channel (Photoshop omits it, the layer
# is opaque), and an empty layer stores no channel data at all -- so the two
# shapes below are what real documents put in front of this module, and both used
# to crash it.  Each fixture asserts its own precondition, because a fixture that
# silently stopped modelling the case would leave the test green and the bug live.


def _blank_document(size=(8, 8), mode="RGB") -> PSDImage:
    from PIL import Image

    return PSDImage.frompil(Image.new(mode, size, (255, 255, 255) if mode == "RGB" else 128))


def _opaque_layer_without_transparency(psd, name: str, colour=(255, 255, 255)):
    """A layer shaped like a Photoshop Background: colour planes, no alpha plane.

    Photoshop omits the transparency channel on a Background layer because such a
    layer is opaque by definition; every other layer carries channel -1.
    """
    from PIL import Image
    from psd_tools.api.layers import PixelLayer
    from psd_tools.constants import ChannelID

    layer = PixelLayer.frompil(
        Image.new("RGBA", psd.size, (*colour, 255)), psd, name
    )
    opaque_planes = (ChannelID.CHANNEL_0, ChannelID.CHANNEL_1, ChannelID.CHANNEL_2)
    # Trim in place: ``_channels`` is psd-tools' own list type, and what this
    # models is a layer whose transparency plane was never written.
    for index in reversed(range(len(layer._record.channel_info))):
        if layer._record.channel_info[index].id not in opaque_planes:
            del layer._record.channel_info[index]
            del layer._channels[index]
    layer._record.mask_data = None
    return layer


def _empty_layer(psd, name: str):
    """A layer that carries no pixel data, which is what an empty layer stores."""
    from PIL import Image
    from psd_tools.api.layers import PixelLayer

    layer = PixelLayer.frompil(Image.new("RGBA", psd.size, (0, 0, 0, 0)), psd, name)
    layer._record.mask_data = None
    for channel in layer._channels:
        channel.data = b""
    return layer


def test_a_layer_without_a_transparency_channel_is_opaque_rgb(tmp_path):
    psd = _blank_document()
    _opaque_layer_without_transparency(psd, "Background")
    path = tmp_path / "white-background.psd"
    psd.save(path)

    tree = reader.read_layers(PSDImage.open(path))
    node = tree.by_name("Background")
    planes = node.layer.numpy()
    assert planes is not None and planes.shape[2] == 3, (
        "fixture must model a layer with no transparency plane"
    )
    # The fixture has to reach `_expand_to_rgba`, not the degraded path: psd-tools
    # stores alpha as a User Layer Mask on a document without a transparency band,
    # and `degrade.detect` degrades any layer with a mask.  Clearing `mask_data`
    # is what keeps this test on the path it is about; if that stops working the
    # assertions below would still pass on the rasterised bitmap.
    assert node.degraded is None and node.kind == "pixel"

    rgba = pixels.layer_rgba(node)

    assert rgba.shape == (8, 8, 4), "the RGBA contract is this module's, not psd-tools'"
    assert rgba[..., 3].min() == 255, "no transparency channel means fully opaque"
    assert pixels.extract_colors(tree)[node.id]["color"] == "#FFFFFF"


def test_an_empty_layer_is_transparent_instead_of_fatal(tmp_path):
    psd = _blank_document(mode="RGBA")
    _empty_layer(psd, "Empty")
    path = tmp_path / "empty-layer.psd"
    psd.save(path)

    tree = reader.read_layers(PSDImage.open(path))
    node = tree.by_name("Empty")
    assert node.layer.numpy() is None, "fixture must model a layer with no pixel data"
    assert node.degraded is None and node.kind == "pixel", (
        "the empty-layer path is only covered while this node is not degraded"
    )

    rgba = pixels.layer_rgba(node)

    assert rgba.shape == (8, 8, 4)
    assert rgba[..., 3].max() == 0, "a layer with no pixel data draws nothing"
    # Nothing to sample, so the node contributes no colour -- the same treatment
    # a text node gets -- and its pixel features must still be computable.
    assert node.id not in pixels.extract_colors(tree)
    # This box has area, so coverage is genuinely measured -- and measured as zero.
    # That is the other half of the split above: 0.0 here, None for a zero-area box.
    assert pixels.extract_features(tree)[node.id]["fill_ratio"] == 0.0


def test_a_grayscale_layer_is_expanded_to_rgb(tmp_path):
    from PIL import Image
    from psd_tools.api.layers import PixelLayer

    psd = PSDImage.frompil(Image.new("L", (8, 8), 128))
    grey = PixelLayer.frompil(Image.new("L", (8, 8), 200), psd, "Grey")
    grey._record.mask_data = None
    path = tmp_path / "grey.psd"
    psd.save(path)

    tree = reader.read_layers(PSDImage.open(path))
    node = tree.by_name("Grey")
    planes = node.layer.numpy()
    assert planes is not None and planes.shape[2] == 2, "grey plus alpha"
    assert node.degraded is None and node.kind == "pixel"

    rgba = pixels.layer_rgba(node)

    assert rgba.shape == (8, 8, 4)
    assert rgba[4, 4, :3].tolist() == [200, 200, 200], "grey replicates across RGB"
    assert rgba[..., 3].min() == 255


def test_an_empty_layer_with_no_rectangle_still_yields_features(tmp_path):
    """The empty layer keeps no box, so coverage has to answer without dividing.

    ``_aspect_ratio`` already returns None for a zero-height box; coverage is the
    other per-box number, and a zero-area box has no pixels to cover.  Without
    that, the layer that was just made non-fatal would abort the parse one call
    later.
    """
    psd = _blank_document(mode="RGBA")
    layer = _empty_layer(psd, "EmptyZero")
    for edge in ("top", "left", "bottom", "right"):
        setattr(layer._record, edge, 0)
    layer._bbox = None
    path = tmp_path / "empty-zero-box.psd"
    psd.save(path)

    tree = reader.read_layers(PSDImage.open(path))
    node = tree.by_name("EmptyZero")
    assert node.bbox == (0, 0, 0, 0), "fixture must model a node with no rectangle"

    record = pixels.extract_features(tree)[node.id]

    # Every per-box number answers None for a box that does not exist.  Mixing
    # 0.0 in would claim a measurement ("0% covered") where nothing was measured,
    # and `classify` treats the two differently: None never matches a rule, 0.0
    # can satisfy one.
    assert record["fill_ratio"] is None
    assert record["aspect_ratio"] is None
    assert record["row_constancy"] is None
    assert record["column_constancy"] is None


def test_a_colour_mode_this_module_cannot_read_is_refused_by_name(tmp_path):
    """Four planes are RGBA in an RGB document and CMYK in a CMYK one.

    Treating the latter as RGBA would take K for alpha and shift every colour
    without a word, so the mode decides, and a mode this module does not model
    fails loudly instead of silently.
    """
    from PIL import Image
    from psd_tools.api.layers import PixelLayer

    psd = PSDImage.frompil(Image.new("CMYK", (8, 8), (0, 255, 255, 0)))
    layer = PixelLayer.frompil(Image.new("CMYK", (8, 8), (0, 255, 255, 0)), psd, "Cmyk")
    layer._record.mask_data = None
    path = tmp_path / "cmyk.psd"
    psd.save(path)

    tree = reader.read_layers(PSDImage.open(path))
    node = tree.by_name("Cmyk")

    with pytest.raises(ValueError, match="CMYK"):
        pixels.layer_rgba(node)

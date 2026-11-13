"""Layer style extraction (design contract 4, plan T-05)."""

from __future__ import annotations

import pytest

from psd2ui.parse import effects, reader

EXPECTED_LAYERS_WITH_EFFECTS = 9


@pytest.fixture(scope="module")
def records(demo_psd):
    return effects.extract(reader.read_layers(demo_psd))


def _types(records, node):
    return [effect["type"] for effect in records[node.id]]


def test_every_styled_layer_is_covered(records):
    assert len(records) == EXPECTED_LAYERS_WITH_EFFECTS


def test_drop_shadow_keeps_angle_distance_size_colour_and_opacity(demo_psd, records):
    node = reader.read_layers(demo_psd).by_name("Shadow")

    assert _types(records, node) == ["drop_shadow"]
    shadow = records[node.id][0]
    assert shadow["angle"] == 90
    assert shadow["distance"] == 5
    assert shadow["size"] == 0
    assert shadow["color"] == "#000000"
    assert shadow["opacity"] == 1.0


def test_outline_keeps_both_of_its_effects(demo_psd, records):
    node = reader.read_layers(demo_psd).by_name("Outline")

    assert _types(records, node) == ["drop_shadow", "stroke"]
    stroke = records[node.id][1]
    assert stroke["size"] == 4
    assert stroke["color"] == "#000000"


def test_disabled_effects_are_kept_and_flagged(demo_psd, records):
    node = reader.read_layers(demo_psd).by_name("Outline")

    assert records[node.id][0]["enabled"] is False
    assert records[node.id][1]["enabled"] is True


def test_inner_glow_keeps_size_and_colour(demo_psd, records):
    node = reader.read_layers(demo_psd).by_name("InnerGlow.tmptxt")
    glow = next(effect for effect in records[node.id] if effect["type"] == "inner_glow")

    assert glow["size"] == 8
    assert glow["color"] == "#FFFFFF"


def test_outer_glow_keeps_its_colour(demo_psd, records):
    node = reader.read_layers(demo_psd).by_name("Glow.tmptxt")
    glow = records[node.id][0]

    assert glow["type"] == "outer_glow"
    assert glow["color"] == "#FFFF00"


def test_bevel_keeps_depth_and_angle(demo_psd, records):
    node = reader.read_layers(demo_psd).by_name("Bevel.tmptxt")
    bevel = records[node.id][0]

    assert bevel["type"] == "bevel_emboss"
    assert bevel["angle"] == 90
    assert bevel["depth"] == 70
    assert bevel["altitude"] == 30


def test_toggle_label_drop_shadow_keeps_its_own_angle(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    group = tree.by_name("Toggle.tg")
    node = next(node for node in tree.descendants_of(group.id) if node.name == "ToggleLabel.label")

    assert records[node.id][0]["angle"] == 45
    assert records[node.id][0]["distance"] == 5


def test_gradient_overlay_keeps_every_stop_the_document_has(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    node = tree.by_name("Gradient.tmptxt")
    overlay = records[node.id][0]
    descriptor_stops = node.layer.effects[0].descriptor[b"Grad"][b"Clrs"]

    assert overlay["type"] == "gradient_overlay"
    assert overlay["angle"] == 90
    # The sample gradient is a two-stop custom gradient, so "at least three
    # stops" (plan T-05 DoD) is not a property of this document.  What the
    # contract does require is that no stop is dropped: every stop in the
    # descriptor must appear, in order, with its position and colour.
    assert len(descriptor_stops) == 2
    assert len(overlay["stops"]) == len(descriptor_stops)
    # Gradient channels are already on a 0..255 scale, so the near-zero
    # channels of this custom gradient land on 0.
    assert overlay["stops"][0] == {"position": 0.0, "color": "#FF0000", "midpoint": 0.5}
    assert overlay["stops"][1] == {"position": 1.0, "color": "#00FF18", "midpoint": 0.5}


def test_gradient_stops_are_never_truncated_to_first_and_last():
    descriptor = {
        b"Clrs": [
            {b"Clr ": {b"Rd  ": 0.0, b"Grn ": 0.0, b"Bl  ": 0.0}, b"Lctn": 0, b"Mdpn": 50},
            {b"Clr ": {b"Rd  ": 64.0, b"Grn ": 0.0, b"Bl  ": 0.0}, b"Lctn": 1024, b"Mdpn": 25},
            {b"Clr ": {b"Rd  ": 128.0, b"Grn ": 0.0, b"Bl  ": 0.0}, b"Lctn": 2048, b"Mdpn": 75},
            {b"Clr ": {b"Rd  ": 255.0, b"Grn ": 255.0, b"Bl  ": 255.0}, b"Lctn": 4096, b"Mdpn": 50},
        ]
    }

    stops = effects.gradient_stops(descriptor)

    assert [stop["color"] for stop in stops] == [
        "#000000",
        "#400000",
        "#800000",
        "#FFFFFF",
    ]
    assert [stop["position"] for stop in stops] == [0.0, 0.25, 0.5, 1.0]


def test_layers_without_effects_are_absent(demo_psd, records):
    tree = reader.read_layers(demo_psd)

    assert tree.by_name("BgColor.fillcolor").id not in records
    assert tree.by_name("Logo.img").id not in records

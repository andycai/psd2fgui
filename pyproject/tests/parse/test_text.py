"""Text engine data extraction (design contract 3, plan T-04).

The fixtures below pin *measured* values: the style lives in the Photoshop text
engine data, not in the layer's text-type field, and the fill colour is stored
normalised to 0..1.
"""

from __future__ import annotations

import pytest

from psd2ui.parse import reader, text

EXPECTED_TEXT_LAYERS = 16


@pytest.fixture(scope="module")
def records(demo_psd):
    return text.extract(reader.read_layers(demo_psd))


def _descendant(tree, group_name, child_name):
    group = tree.by_name(group_name)
    return next(node for node in tree.descendants_of(group.id) if node.name == child_name)


def test_every_text_layer_is_covered(records):
    assert len(records) == EXPECTED_TEXT_LAYERS


def test_every_record_carries_the_five_required_fields(records):
    for node_id, record in records.items():
        for field in ("text", "font", "font_size", "fill_color", "tracking", "leading"):
            assert field in record, f"{node_id} is missing {field}"


def test_shadow_matches_the_measured_specification(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    record = records[tree.by_name("Shadow").id]

    assert record["text"] == "Shadow"
    assert record["font"] == "Impact"
    assert record["font_size"] == 66.67
    assert record["fill_color"] == "#FFC087"


def test_tracking_and_leading_keep_the_engine_values(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    record = records[tree.by_name("Shadow").id]

    assert record["tracking"] == -20
    assert record["leading"] == 0.01


def test_toggle_label_uses_its_own_size_not_the_dropdown_copy(demo_psd, records):
    tree = reader.read_layers(demo_psd)

    toggle = records[_descendant(tree, "Toggle.tg", "ToggleLabel.label").id]
    dropdown = records[_descendant(tree, "DropdownItem.tg", "ToggleLabel.label").id]

    assert toggle["font_size"] == 58.33
    assert dropdown["font_size"] == 41.67


def test_chinese_placeholder_keeps_its_characters_and_colour(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    record = records[tree.by_name("Placeholder.tips").id]

    assert record["text"] == "请输入账号"
    assert record["fill_color"] == "#FEFEFE"
    # text.extract reports the name exactly as the document stores it; the
    # pipeline turns it into a resolved family name (see test_fonts.py).
    assert record["font"] == "MicrosoftYaHeiUI"


def test_non_text_layers_are_absent(demo_psd, records):
    tree = reader.read_layers(demo_psd)

    assert tree.by_name("BgColor.fillcolor").id not in records
    assert tree.by_name("Logo.img").id not in records


def test_a_semi_transparent_text_records_its_opacity(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    record = records[tree.by_name("Placeholder.tips").id]

    assert record["opacity"] == 77


def test_an_opaque_text_records_no_opacity(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    record = records[tree.by_name("Shadow").id]

    assert "opacity" not in record


def test_centered_labels_record_align_and_left_ones_stay_keyless(demo_psd, records):
    tree = reader.read_layers(demo_psd)
    # Measured: the demo carries centered labels (EngineData Justification == 2)
    # next to plain left-default ones, which must not gain a guessed key.
    assert records[tree.by_name("TMPButton").id]["align"] == "center"
    assert records[tree.by_name("Scroll View Title").id]["align"] == "center"
    assert records[_descendant(tree, "Slider.sld", "SliderTitle.tmptxt").id]["align"] == "center"
    assert "align" not in records[tree.by_name("Placeholder.tips").id]
    assert "align" not in records[tree.by_name("Shadow").id]


def test_the_justification_mapping_follows_the_file_format_enum():
    # psd_tools.constants.Justification: 0 left, 1 right, 2 center, 3+ justify.
    assert text._align({"EngineDict": {}}) is None
    assert (
        text._align(
            {
                "EngineDict": {
                    "ParagraphRun": {
                        "RunArray": [
                            {
                                "ParagraphSheet": {
                                    "Properties": {"Justification": 2},
                                }
                            }
                        ]
                    }
                }
            }
        )
        == "center"
    )
    assert (
        text._align(
            {
                "EngineDict": {
                    "ParagraphRun": {
                        "RunArray": [
                            {
                                "ParagraphSheet": {
                                    "Properties": {"Justification": 1},
                                }
                            }
                        ]
                    }
                }
            }
        )
        == "right"
    )
    assert (
        text._align(
            {
                "EngineDict": {
                    "ParagraphRun": {
                        "RunArray": [
                            {
                                "ParagraphSheet": {
                                    "Properties": {"Justification": 3},
                                }
                            }
                        ]
                    }
                }
            }
        )
        == "justify"
    )

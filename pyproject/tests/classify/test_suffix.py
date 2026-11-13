"""The naming classifier (REQ-2, plan T-03)."""

from __future__ import annotations

import pytest

from psd2ui.classify import base, report
from psd2ui.classify.suffix import SuffixClassifier
from tests.classify.conftest import build_ir

MAPPED = {
    "BlueBt.btn": "button",
    "BlackBt.tmpbtn": "button",
    "ScrollView.sv": "scrollview",
    "DropdownListView.sv": "scrollview",
    "Slider.sld": "slider",
    "Toggle.tg": "toggle",
    "DropdownItem.tg": "checkbox",
    "InputField.ipt": "input",
    "Dropdown.dpd": "dropdown",
    "ToggleLabel.label": "label",
    "SliderTitle.tmptxt": "label",
    "Placeholder.tips": "label",
    "Label.iptlb": "label",
    "Logo.img": "image",
    "Mark.img.mark": "image",
    "SliderFill.fill": "image",
    "BgColor.fillcolor": "image",
    "CircleFilled.filled": "image",
    "ref VbarBG.vbarbg": "image",
    "ref VbarFill.vbar": "image",
    "Input.bg": "image",
    "VbarBG.sliced": "image",
}


def _classify(ir):
    return SuffixClassifier().classify(ir, base.ClassifyOptions(mode="suffix", use_name_hints=True))


def test_dod_six_named_components_are_mapped_to_their_types(demo_ir):
    verdicts = _classify(demo_ir).verdicts

    assert verdicts["n000006"].type == "button"
    assert verdicts["n000012"].type == "scrollview"
    assert verdicts["n000017"].type == "slider"
    assert verdicts["n000028"].type == "toggle"
    assert verdicts["n000032"].type == "input"
    assert verdicts["n000036"].type == "dropdown"


def test_every_declared_suffix_maps_to_its_declared_type():
    mode = SuffixClassifier().rules.suffix_mode

    for family in mode.families:
        for suffix in family.suffixes:
            found = mode.lookup(f"Example{suffix}")

            assert found is not None, suffix
            assert (found.type, found.suffix) == (family.type, suffix), suffix
            assert found.rule == mode.matched_rule


@pytest.mark.parametrize(("name", "expected"), sorted(MAPPED.items()))
def test_name_to_type_mapping(name, expected):
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={"n0": dict(name=name, kind="pixel", bbox=(0, 0, 10, 10), children=[])},
        root=["n0"],
    )

    assert _classify(ir).verdicts["n0"].type == expected


def test_a_shared_suffix_is_split_by_the_layer_stem():
    mode = SuffixClassifier().rules.suffix_mode

    plain = mode.lookup("Toggle.tg")
    shared = mode.lookup("DropdownItem.tg")

    assert (plain.type, plain.suffix, plain.rule) == ("toggle", ".tg", mode.matched_rule)
    assert (shared.type, shared.suffix, shared.rule) == ("checkbox", ".tg", mode.stem_rule)


def test_suffix_lookup_ignores_case():
    mode = SuffixClassifier().rules.suffix_mode

    found = mode.lookup("Ref VbarBG.VBARBG")

    assert (found.type, found.suffix) == ("image", ".vbarbg")


def test_an_unknown_suffix_falls_back_to_the_layer_kind():
    ir = build_ir(
        canvas={"width": 100, "height": 100, "scale": 1},
        nodes={
            "n0": dict(name="ButtonBlack", kind="pixel", bbox=(0, 0, 10, 10), children=[]),
            "n1": dict(name="TMPButton", kind="type", bbox=(0, 0, 10, 10), children=[]),
            "n2": dict(name="Buttons", kind="group", bbox=(0, 0, 10, 10), children=[]),
        },
        root=["n0", "n1", "n2"],
    )

    verdicts = _classify(ir).verdicts

    assert verdicts["n0"].type == "image"
    assert verdicts["n1"].type == "label"
    assert verdicts["n2"].type == "container"
    for node_id in ("n0", "n1", "n2"):
        assert verdicts[node_id].rule == "suffix.kind"
        assert [item.feature for item in verdicts[node_id].evidence] == ["kind"]


def test_a_disambiguated_match_says_which_rule_split_it(demo_ir):
    verdict = _classify(demo_ir).verdicts["n000044"]

    assert verdict.type == "checkbox"
    assert verdict.rule == "suffix.stem_override"
    assert verdict.candidates[0].rules == ("suffix.stem_override",)


def test_a_suffix_match_records_the_suffix_as_evidence(demo_ir):
    verdict = _classify(demo_ir).verdicts["n000006"]

    assert verdict.rule == "suffix.match"
    assert [item.feature for item in verdict.evidence] == ["name_hint", "kind"]
    assert verdict.evidence[0].value == ".btn"
    assert verdict.confidence == 1.0


def test_the_classifier_covers_every_node_in_depth_first_order(demo_ir):
    tree = _classify(demo_ir)

    assert tree.order() == demo_ir.order()
    assert len(tree.nodes) == len(demo_ir.nodes)


def test_every_sample_node_is_classified_by_a_name_or_by_its_kind(demo_ir):
    tree = _classify(demo_ir)
    payload = report.tree_payload(tree)

    for node_id, record in payload["nodes"].items():
        assert record["evidence"], node_id
        assert record["type"] in base.COMPONENT_TYPES

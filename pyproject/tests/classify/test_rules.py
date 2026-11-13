"""Rule loading and predicate evaluation (contract 5, design D-3, plan T-02).

The rule file is the only source of decision data, so a single rule must be
loadable and assertable on its own (AC-7).
"""

from __future__ import annotations

import json

import pytest

from psd2ui.classify import base, rules
from psd2ui.classify.rules import (
    COMPARATORS,
    SCHEMA,
    Predicate,
    Rule,
    load_rules,
)
from tests.classify.conftest import write_rules


def test_shipped_rules_load_with_the_declared_thresholds():
    rules = load_rules()

    assert rules.schema == SCHEMA
    assert rules.confidence_threshold == 0.55
    assert rules.margin == 0.1
    assert rules.path.name == "component_rules.json"


def test_every_rule_declares_the_five_contract_fields():
    rules = load_rules()

    assert rules.rules
    for rule in rules.rules:
        assert rule.id
        assert rule.type in base.COMPONENT_TYPES
        assert rule.requires
        assert rule.weight > 0
        assert isinstance(rule.veto, tuple)


def test_every_component_type_is_covered_by_at_least_one_rule():
    rules = load_rules()

    for component_type in base.COMPONENT_TYPES:
        assert rules.rules_for(component_type), component_type


def test_every_shipped_rule_fires_on_the_sample_document(demo_ir):
    classifier_rules = load_rules()
    fired = {
        match.rule_id
        for node_id in demo_ir.order()
        for match in classifier_rules.matches(demo_ir.measure(node_id))
    }

    assert fired == set(classifier_rules.rule_ids())


def test_matches_report_weight_and_evidence(demo_ir):
    classifier_rules = load_rules()
    matches = classifier_rules.matches(demo_ir.measure("n000006"))
    button = next(match for match in matches if match.rule_id == "button.control")

    assert button.type == "button"
    assert button.weight == 1.0
    assert [item.feature for item in button.evidence] == [
        "kind",
        "child_text_count",
        "child_image_count",
        "aspect_ratio",
    ]
    assert all(item.weight == button.weight for item in button.evidence)


def test_comparators_are_the_five_declared_operators():
    assert COMPARATORS == (">=", "<=", "==", "!=", "between")


@pytest.mark.parametrize(
    ("op", "value", "observed", "expected"),
    [
        (">=", 2, 2, True),
        (">=", 2, 1.9, False),
        ("<=", 2, 2, True),
        ("<=", 2, 2.1, False),
        ("==", 2, 2, True),
        ("==", 2, 3, False),
        ("!=", 2, 3, True),
        ("!=", 2, 2, False),
        ("between", [1.5, 4.5], 1.5, True),
        ("between", [1.5, 4.5], 4.5, True),
        ("between", [1.5, 4.5], 4.6, False),
    ],
)
def test_every_operator_matches_its_expected_boolean(op, value, observed, expected):
    assert Predicate("aspect_ratio", op, value).matches({"aspect_ratio": observed}) is expected


def test_string_features_compare_by_equality_only():
    assert Predicate("kind", "==", "group").matches({"kind": "group"})
    assert Predicate("kind", "!=", "group").matches({"kind": "pixel"})
    # Ordering a string feature never matches instead of raising.
    assert Predicate("kind", ">=", 2).matches({"kind": "group"}) is False


def test_a_missing_feature_never_matches():
    assert Predicate("fill_ratio", ">=", 0.5).matches({"fill_ratio": None}) is False
    assert Predicate("fill_ratio", ">=", 0.5).matches({}) is False
    assert Predicate("fill_ratio", "!=", 0.5).matches({"fill_ratio": None}) is False


def test_veto_suppresses_a_rule_whose_requirements_hold():
    rule = Rule(
        id="demo",
        type="button",
        requires=(Predicate("child_text_count", ">=", 1),),
        weight=1.0,
        veto=(Predicate("kind", "==", "pixel"),),
    )

    assert rule.matches({"child_text_count": 1, "kind": "group"}) is True
    assert rule.matches({"child_text_count": 1, "kind": "pixel"}) is False


def test_a_rule_without_requirements_never_matches():
    rule = Rule(id="demo", type="button", requires=(), weight=1.0, veto=())

    assert rule.matches({"kind": "group"}) is False


def test_loader_rejects_a_rule_missing_a_contract_field(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[{"id": "broken", "type": "button", "requires": [], "veto": []}],
    )

    with pytest.raises(ValueError, match="missing weight"):
        load_rules(path)


def test_loader_rejects_a_rule_missing_the_fallback_flag(tmp_path):
    path = tmp_path / "rules.json"
    payload = json.loads(rules.RULES_PATH.read_text(encoding="utf-8"))
    del payload["rules"][0]["fallback"]
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="missing fallback"):
        load_rules(path)


def test_loader_rejects_a_non_boolean_fallback_flag(tmp_path):
    path = tmp_path / "rules.json"
    payload = json.loads(rules.RULES_PATH.read_text(encoding="utf-8"))
    payload["rules"][0]["fallback"] = "yes"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="fallback must be a boolean"):
        load_rules(path)


def test_loader_rejects_kind_tables_that_disagree(tmp_path):
    path = tmp_path / "rules.json"
    payload = json.loads(rules.RULES_PATH.read_text(encoding="utf-8"))
    del payload["degradation"]["by_kind"]["type"]
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="same layer kinds"):
        load_rules(path)


def test_the_catch_all_rule_is_marked_as_a_fallback():
    declared = load_rules()
    by_id = {rule.id: rule for rule in declared.rules}

    assert by_id["container.group"].fallback is True
    assert by_id["button.control"].fallback is False
    assert by_id["image.pixel"].fallback is False


def test_loader_rejects_a_rule_without_requirements(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[{"id": "broken", "type": "button", "requires": [], "weight": 1.0, "veto": []}],
    )

    with pytest.raises(ValueError, match="at least one requirement"):
        load_rules(path)


def test_loader_rejects_an_unknown_operator(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "broken",
                "type": "button",
                "requires": [{"feature": "kind", "op": "~=", "value": "group"}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )

    with pytest.raises(ValueError, match="unknown operator"):
        load_rules(path)


def test_loader_rejects_an_unknown_feature(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "broken",
                "type": "button",
                "requires": [{"feature": "glow", "op": ">=", "value": 1}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )

    with pytest.raises(ValueError, match="unknown feature"):
        load_rules(path)


def test_the_declared_features_are_exactly_the_measurable_ones():
    assert base.DECISION_FEATURES == set(base.DEFAULT_MEASURE) | {
        "kind",
        "name_hint",
        "area_ratio",
    }


def test_loader_rejects_a_feature_that_no_measurement_produces(tmp_path):
    # The design table's combined name is not what the artifact measures, so a
    # rule citing it would silently never fire.
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "broken",
                "type": "button",
                "requires": [{"feature": "row_col_constancy", "op": ">=", "value": 0.5}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )

    with pytest.raises(ValueError, match="unknown feature"):
        load_rules(path)


def test_loader_rejects_an_unknown_component_type(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "broken",
                "type": "progressbar",
                "requires": [{"feature": "kind", "op": "==", "value": "group"}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )

    with pytest.raises(ValueError, match="unknown type"):
        load_rules(path)


def test_loader_rejects_duplicate_rule_ids(tmp_path):
    entry = {
        "id": "twice",
        "type": "button",
        "requires": [{"feature": "kind", "op": "==", "value": "group"}],
        "weight": 1.0,
        "veto": [],
    }
    path = write_rules(tmp_path, rules=[entry, dict(entry)])

    with pytest.raises(ValueError, match="duplicate rule id"):
        load_rules(path)


def test_loader_rejects_an_inverted_between_range(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "broken",
                "type": "button",
                "requires": [{"feature": "aspect_ratio", "op": "between", "value": [5, 1]}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )

    with pytest.raises(ValueError, match="inverted range"):
        load_rules(path)


def test_loader_rejects_a_between_range_that_is_not_a_pair(tmp_path):
    path = write_rules(
        tmp_path,
        rules=[
            {
                "id": "broken",
                "type": "button",
                "requires": [{"feature": "aspect_ratio", "op": "between", "value": [1, 2, 3]}],
                "weight": 1.0,
                "veto": [],
            }
        ],
    )

    with pytest.raises(ValueError, match="two-number range"):
        load_rules(path)


def test_loader_rejects_a_wrong_schema(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps({"schema": "psd2ui.rules/2"}), encoding="utf-8")

    with pytest.raises(ValueError, match="expected schema"):
        load_rules(path)

"""Rule values must live in data, not in classifier code (AC-7, plan T-08).

The check reads the classifier sources and the rules file: no layer-name suffix
may appear as a literal, and no numeric literal may equal one of the thresholds
the rules file declares.
"""

from __future__ import annotations

import re

from psd2ui.classify import rules as rules_module
from tests.classify.conftest import REPO_ROOT

SOURCE_FILES = (
    *sorted((REPO_ROOT / "pyproject" / "src" / "psd2ui" / "classify").glob("*.py")),
    REPO_ROOT / "pyproject" / "src" / "psd2ui" / "commands" / "classify.py",
)

SUFFIX_LITERAL = re.compile(r"""["']\.[a-z]{2,10}["']""")
NUMBER_LITERAL = re.compile(r"(?<![\w.])\d+\.\d+(?![\w])")


def _read(path):
    return path.read_text(encoding="utf-8")


def suffix_violations(source: str) -> list[str]:
    return [match.group(0) for match in SUFFIX_LITERAL.finditer(source)]


def threshold_violations(source: str, values: set[float]) -> list[str]:
    return [
        match.group(0)
        for match in NUMBER_LITERAL.finditer(source)
        if float(match.group(0)) in values
    ]


def test_the_rule_files_are_scanned_and_exist():
    assert SOURCE_FILES
    assert all(path.is_file() for path in SOURCE_FILES)
    assert any(path.name == "auto.py" for path in SOURCE_FILES)


def test_classifier_code_contains_no_layer_suffix_literals():
    for path in SOURCE_FILES:
        assert suffix_violations(_read(path)) == [], path


def test_classifier_code_contains_no_rule_threshold_literals():
    declared = rules_module.load_rules()
    values = {declared.confidence_threshold, declared.margin}

    for path in SOURCE_FILES:
        assert threshold_violations(_read(path), values) == [], path


def test_the_checks_detect_the_violations_they_are_meant_to_detect():
    assert suffix_violations('SUFFIX = ".btn"') == ['".btn"']
    assert threshold_violations("LIMIT = 0.55", {0.55, 0.1}) == ["0.55"]
    assert threshold_violations("LEAD = 0.551", {0.55, 0.1}) == []
    assert suffix_violations('NAME = "btn"') == []


def test_every_decision_number_is_read_from_the_rules_file():
    declared = rules_module.load_rules()

    assert declared.confidence_threshold == 0.55
    assert declared.margin == 0.1
    assert declared.degradation.evidence_weight == 0.0
    assert declared.suffix_mode.matched_confidence == 1.0
    assert declared.suffix_mode.fallback_confidence == 0.6
    assert declared.path.is_file()


def test_only_the_loader_knows_where_the_rules_file_lives():
    referencing = [path.name for path in SOURCE_FILES if "component_rules.json" in _read(path)]

    assert referencing == ["rules.py"]

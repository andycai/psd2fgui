"""Rule loading and predicate evaluation (contract 5, design D-3).

Every threshold, suffix and fallback used by a classifier is data in
`rules/component_rules.json`; this module only knows how to read it and how to
evaluate a predicate.  That is what makes a single rule assertable in a test
and what keeps decision values out of the classifier code (plan T-08).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from psd2ui.classify.base import COMPONENT_TYPES, DECISION_FEATURES, Evidence

SCHEMA = "psd2ui.rules/1"

RULES_PATH = Path(__file__).resolve().parents[1] / "rules" / "component_rules.json"

COMPARATORS = (">=", "<=", "==", "!=", "between")

_ORDERED = (">=", "<=", "between")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


@dataclass(frozen=True)
class Predicate:
    """One structural-signature test, e.g. `aspect_ratio between [1.5, 4.5]`."""

    feature: str
    op: str
    value: Any

    def matches(self, features: Mapping[str, Any]) -> bool:
        """Whether the observed feature satisfies this predicate.

        A feature a node cannot have -- `fill_ratio` on a text layer, say --
        reads as None and never matches: the rule stays silent instead of
        guessing.
        """
        observed = features.get(self.feature)
        if observed is None:
            return False
        if self.op in _ORDERED:
            return _is_number(observed) and self._ordered(observed)
        if self.op == "==":
            return observed == self.value
        return observed != self.value

    def _ordered(self, observed: float) -> bool:
        low, high = self.value if self.op == "between" else (self.value, self.value)
        if self.op == ">=":
            return observed >= low
        if self.op == "<=":
            return observed <= low
        return low <= observed <= high


@dataclass(frozen=True)
class Rule:
    """One scoring rule: `requires` must hold and no `veto` may hold.

    `fallback` marks a catch-all rule that only restates the layer kind.  It
    may decide a node's *fallback* type but never counts as having recognised a
    component, so a node it alone matched is reported as degraded instead of
    being silently typed (see :mod:`psd2ui.classify.auto`).
    """

    id: str
    type: str
    requires: tuple[Predicate, ...]
    weight: float
    veto: tuple[Predicate, ...]
    fallback: bool = False

    def matches(self, features: Mapping[str, Any]) -> bool:
        if any(predicate.matches(features) for predicate in self.veto):
            return False
        return bool(self.requires) and all(
            predicate.matches(features) for predicate in self.requires
        )

    def evidence(self, features: Mapping[str, Any]) -> tuple[Evidence, ...]:
        return tuple(
            Evidence(predicate.feature, features.get(predicate.feature), self.weight)
            for predicate in self.requires
        )


@dataclass(frozen=True)
class RuleMatch:
    """A rule that fired, with the score it contributed."""

    rule_id: str
    type: str
    weight: float
    evidence: tuple[Evidence, ...]
    fallback: bool = False


@dataclass(frozen=True)
class SuffixFamily:
    type: str
    suffixes: tuple[str, ...]


@dataclass(frozen=True)
class Disambiguator:
    """A suffix one type shares with another, split by a stem keyword."""

    suffix: str
    stem_contains: str
    type: str


@dataclass(frozen=True)
class SuffixMatch:
    """What a layer name resolved to, and which naming rule resolved it."""

    type: str
    suffix: str
    rule: str


@dataclass(frozen=True)
class SuffixMode:
    """Everything the naming classifier needs, read from the rules file."""

    matched_confidence: float
    fallback_confidence: float
    matched_rule: str
    stem_rule: str
    fallback_rule: str
    families: tuple[SuffixFamily, ...]
    disambiguators: tuple[Disambiguator, ...]
    fallback_by_kind: Mapping[str, str]

    def lookup(self, name: str) -> SuffixMatch | None:
        """Resolve a layer name, or return None when no suffix is declared."""
        stem, _, suffix = name.rpartition(".")
        suffix = f".{suffix.lower()}"
        for disambiguator in self.disambiguators:
            if suffix == disambiguator.suffix and disambiguator.stem_contains in stem.lower():
                return SuffixMatch(disambiguator.type, suffix, self.stem_rule)
        for family in self.families:
            if suffix in family.suffixes:
                return SuffixMatch(family.type, suffix, self.matched_rule)
        return None

    def fallback_for(self, kind: str) -> str:
        """The type a name without any known suffix falls back to."""
        try:
            return self.fallback_by_kind[kind]
        except KeyError as error:  # pragma: no cover - rules file covers every kind
            raise ValueError(f"rules file has no suffix fallback for kind {kind!r}") from error


@dataclass(frozen=True)
class Degradation:
    """Where an undecidable node lands, and what its evidence weighs."""

    by_kind: Mapping[str, str]
    evidence_weight: float

    def type_for(self, kind: str) -> str:
        try:
            return self.by_kind[kind]
        except KeyError as error:  # pragma: no cover - rules file covers every kind
            raise ValueError(f"rules file has no degradation type for kind {kind!r}") from error


@dataclass(frozen=True)
class RuleSet:
    """The loaded rule file: decision data plus the thresholds around it."""

    schema: str
    confidence_threshold: float
    margin: float
    rules: tuple[Rule, ...]
    suffix_mode: SuffixMode
    degradation: Degradation
    path: Path

    def matches(self, features: Mapping[str, Any]) -> tuple[RuleMatch, ...]:
        return tuple(
            RuleMatch(rule.id, rule.type, rule.weight, rule.evidence(features), rule.fallback)
            for rule in self.rules
            if rule.matches(features)
        )

    def rule_ids(self) -> tuple[str, ...]:
        return tuple(rule.id for rule in self.rules)

    def rules_for(self, component_type: str) -> tuple[Rule, ...]:
        return tuple(rule for rule in self.rules if rule.type == component_type)


def load_rules(path: str | Path | None = None) -> RuleSet:
    """Load and validate the rule file, or raise ValueError naming the problem."""
    target = Path(path) if path is not None else RULES_PATH
    payload = json.loads(target.read_text(encoding="utf-8"))
    if payload.get("schema") != SCHEMA:
        raise ValueError(f"{target}: expected schema {SCHEMA!r}, got {payload.get('schema')!r}")
    suffix_mode = _suffix_mode(payload, target)
    degradation = _degradation(payload, target)
    _require_same_kinds(suffix_mode, degradation, target)
    return RuleSet(
        schema=SCHEMA,
        confidence_threshold=_number(payload, "confidence_threshold", target),
        margin=_number(payload, "margin", target),
        rules=_rules(payload, target),
        suffix_mode=suffix_mode,
        degradation=degradation,
        path=target,
    )


def _require_same_kinds(mode: SuffixMode, degradation: Degradation, target: Path) -> None:
    """Both kind tables must describe the same kinds.

    A kind present in only one of them turns "this layer kind has no verdict"
    into a runtime failure instead of a load-time one.
    """
    suffix_kinds = set(mode.fallback_by_kind)
    degraded_kinds = set(degradation.by_kind)
    if suffix_kinds != degraded_kinds:
        missing = sorted(suffix_kinds ^ degraded_kinds)
        raise ValueError(
            f"{target}: suffix_mode.fallback_by_kind and degradation.by_kind must "
            f"cover the same layer kinds; differing kinds: {', '.join(missing)}"
        )


def _number(payload: Mapping[str, Any], key: str, target: Path) -> float:
    value = payload.get(key)
    if not _is_number(value):
        raise ValueError(f"{target}: {key} must be a number, got {value!r}")
    return float(value)


def _rules(payload: Mapping[str, Any], target: Path) -> tuple[Rule, ...]:
    entries = payload.get("rules")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{target}: rules must be a non-empty list")
    rules: list[Rule] = []
    for entry in entries:
        rules.append(_rule(entry, target, seen={rule.id for rule in rules}))
    return tuple(rules)


def _rule(entry: Any, target: Path, seen: set[str]) -> Rule:
    if not isinstance(entry, Mapping):
        raise ValueError(f"{target}: every rule must be an object, got {entry!r}")
    required = ("id", "type", "requires", "weight", "veto", "fallback")
    missing = [key for key in required if key not in entry]
    if missing:
        raise ValueError(f"{target}: rule {entry.get('id')!r} is missing {', '.join(missing)}")
    rule_id = str(entry["id"])
    if rule_id in seen:
        raise ValueError(f"{target}: duplicate rule id {rule_id!r}")
    component_type = entry["type"]
    if component_type not in COMPONENT_TYPES:
        raise ValueError(f"{target}: rule {rule_id!r} has unknown type {component_type!r}")
    weight = entry["weight"]
    if not _is_number(weight) or weight <= 0:
        raise ValueError(f"{target}: rule {rule_id!r} has a non-positive weight {weight!r}")
    requires = _predicates(entry["requires"], target, rule_id, "requires")
    if not requires:
        raise ValueError(f"{target}: rule {rule_id!r} needs at least one requirement")
    is_fallback = entry["fallback"]
    if not isinstance(is_fallback, bool):
        raise ValueError(f"{target}: rule {rule_id!r} field fallback must be a boolean")
    return Rule(
        id=rule_id,
        type=component_type,
        requires=requires,
        weight=float(weight),
        veto=_predicates(entry["veto"], target, rule_id, "veto"),
        fallback=is_fallback,
    )


def _predicates(entries: Any, target: Path, rule_id: str, field: str) -> tuple[Predicate, ...]:
    if not isinstance(entries, list):
        raise ValueError(f"{target}: rule {rule_id!r} field {field} must be a list")
    return tuple(_predicate(entry, target, rule_id, field) for entry in entries)


def _predicate(entry: Any, target: Path, rule_id: str, field: str) -> Predicate:
    where = f"{target}: rule {rule_id!r} {field}"
    if not isinstance(entry, Mapping):
        raise ValueError(f"{where} must be an object, got {entry!r}")
    missing = [key for key in ("feature", "op", "value") if key not in entry]
    if missing:
        raise ValueError(f"{where} is missing {', '.join(missing)}")
    feature = entry["feature"]
    if feature not in DECISION_FEATURES:
        raise ValueError(f"{where} reads unknown feature {feature!r}")
    op = entry["op"]
    if op not in COMPARATORS:
        raise ValueError(f"{where} uses unknown operator {op!r}")
    value = entry["value"]
    if op == "between":
        if not isinstance(value, list) or len(value) != 2 or not all(
            _is_number(item) for item in value
        ):
            raise ValueError(f"{where} needs a two-number range, got {value!r}")
        if value[0] > value[1]:
            raise ValueError(f"{where} has an inverted range {value!r}")
    elif op in _ORDERED and not _is_number(value):
        raise ValueError(f"{where} compares numerically but value is {value!r}")
    return Predicate(feature=str(feature), op=str(op), value=value)


def _suffix_mode(payload: Mapping[str, Any], target: Path) -> SuffixMode:
    block = payload.get("suffix_mode")
    if not isinstance(block, Mapping):
        raise ValueError(f"{target}: suffix_mode must be an object")
    families: list[SuffixFamily] = []
    for entry in _list(block, "families", target):
        component_type = entry.get("type")
        suffixes = entry.get("suffixes")
        if component_type not in COMPONENT_TYPES:
            raise ValueError(f"{target}: suffix family has unknown type {component_type!r}")
        if not isinstance(suffixes, list) or not suffixes:
            raise ValueError(f"{target}: suffix family {component_type!r} needs suffixes")
        families.append(
            SuffixFamily(str(component_type), tuple(str(item).lower() for item in suffixes))
        )
    disambiguators = tuple(
        Disambiguator(
            suffix=str(entry["suffix"]).lower(),
            stem_contains=str(entry["stem_contains"]).lower(),
            type=entry["type"],
        )
        for entry in _list(block, "disambiguators", target)
    )
    fallback = block.get("fallback_by_kind")
    if not isinstance(fallback, Mapping) or not fallback:
        raise ValueError(f"{target}: suffix_mode.fallback_by_kind must be a non-empty object")
    for kind, component_type in fallback.items():
        if component_type not in COMPONENT_TYPES:
            raise ValueError(f"{target}: fallback for {kind!r} has unknown type {component_type!r}")
    return SuffixMode(
        matched_confidence=_number(block, "matched_confidence", target),
        fallback_confidence=_number(block, "fallback_confidence", target),
        matched_rule=str(block["matched_rule"]),
        stem_rule=str(block["stem_rule"]),
        fallback_rule=str(block["fallback_rule"]),
        families=tuple(families),
        disambiguators=disambiguators,
        fallback_by_kind=dict(fallback),
    )


def _degradation(payload: Mapping[str, Any], target: Path) -> Degradation:
    block = payload.get("degradation")
    if not isinstance(block, Mapping):
        raise ValueError(f"{target}: degradation must be an object")
    by_kind = block.get("by_kind")
    if not isinstance(by_kind, Mapping) or not by_kind:
        raise ValueError(f"{target}: degradation.by_kind must be a non-empty object")
    for kind, component_type in by_kind.items():
        if component_type not in COMPONENT_TYPES:
            raise ValueError(f"{target}: degradation for {kind!r} has unknown type {component_type!r}")
    return Degradation(
        by_kind=dict(by_kind),
        evidence_weight=_number(block, "evidence_weight", target),
    )


def _list(block: Mapping[str, Any], key: str, target: Path) -> Iterable[Mapping[str, Any]]:
    entries = block.get(key)
    if not isinstance(entries, list):
        raise ValueError(f"{target}: suffix_mode.{key} must be a list")
    return entries

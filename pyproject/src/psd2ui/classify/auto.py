"""The structural-signature classifier (REQ-3, design D-2 and D-4).

Two properties are structural rather than promised.  First, the input is a copy
of the IR whose name table is empty and whose node objects have no `name` field
at all, so no rule *can* read a layer name (design D-2, AC-8).  Second, every
threshold, rule and fallback target comes from the rules file (design D-3,
AC-7); the only strings this module adds are the `DEGRADED_*` report labels.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from psd2ui.classify.base import (
    Candidate,
    ClassifyOptions,
    ComponentTree,
    Evidence,
    Ir,
    Verdict,
    build_tree,
)
from psd2ui.classify.rules import RuleSet, load_rules

#: Report labels for the four ways a node can end up degraded (design D-4).
DEGRADED_NO_MATCH = "degraded.no_match"
DEGRADED_LOW_CONFIDENCE = "degraded.low_confidence"
DEGRADED_TIE = "degraded.tie"
DEGRADED_KIND_ONLY = "degraded.kind_only"


class AutoClassifier:
    """Classifies from geometry, pixels and tree shape alone."""

    def __init__(self, rules: RuleSet | None = None, path: str | Path | None = None) -> None:
        self._rules = rules if rules is not None else load_rules(path)

    @property
    def rules(self) -> RuleSet:
        return self._rules

    def classify(self, ir: Ir, options: ClassifyOptions) -> ComponentTree:
        if options.use_name_hints:
            raise ValueError("the automatic classifier never reads layer names (design D-2)")
        blind = ir.blank_names()
        threshold = self.threshold(options)
        verdicts = {
            node_id: self._verdict(node_id, blind.measure(node_id), threshold)
            for node_id in blind.order()
        }
        return build_tree(ir, options.mode, verdicts, threshold)

    def threshold(self, options: ClassifyOptions) -> float:
        """The confidence floor for this run; the rules file holds the default."""
        if options.confidence_threshold is None:
            return self._rules.confidence_threshold
        return options.confidence_threshold

    def _verdict(self, node_id: str, features: Mapping[str, Any], threshold: float) -> Verdict:
        scored = self._score(features)
        candidates = tuple(
            sorted((item[0] for item in scored.values()), key=lambda item: (-item.score, item.type))
        )
        if not candidates:
            return self._degraded(node_id, features, None, (), candidates, DEGRADED_NO_MATCH)
        best = candidates[0]
        evidence = scored[best.type][1]
        if not self._recognised(best):
            # Only catch-all rules fired: nothing was actually recognised, so
            # the node is reported as degraded instead of silently typed.
            return self._degraded(
                node_id, features, best, evidence, candidates, DEGRADED_KIND_ONLY
            )
        if best.score < threshold:
            return self._degraded(
                node_id, features, best, evidence, candidates, DEGRADED_LOW_CONFIDENCE
            )
        if len(candidates) > 1 and best.score - candidates[1].score < self._rules.margin:
            return self._degraded(node_id, features, best, evidence, candidates, DEGRADED_TIE)
        return Verdict(
            node=node_id,
            type=best.type,
            confidence=best.score,
            evidence=evidence,
            rule=best.rules[0],
            candidates=candidates,
        )

    def _score(
        self, features: Mapping[str, Any]
    ) -> dict[str, tuple[Candidate, tuple[Evidence, ...]]]:
        """Total each component type's matched weight for one node."""
        totals: dict[str, tuple[float, list[str], list[Evidence]]] = {}
        for match in self._rules.matches(features):
            totals.setdefault(match.type, (0.0, [], []))
            score, rule_ids, evidence = totals[match.type]
            totals[match.type] = (
                score + match.weight,
                [*rule_ids, match.rule_id],
                [*evidence, *match.evidence],
            )
        return {
            component_type: (
                Candidate(component_type, min(1.0, round(score, 4)), tuple(rule_ids)),
                tuple(evidence),
            )
            for component_type, (score, rule_ids, evidence) in totals.items()
        }

    def _recognised(self, candidate: Candidate) -> bool:
        """Whether any ruling rule was more than a restatement of the layer kind."""
        by_id = {rule.id: rule for rule in self._rules.rules}
        return any(not by_id[rule_id].fallback for rule_id in candidate.rules)

    def _degraded(
        self,
        node_id: str,
        features: Mapping[str, Any],
        best: Candidate | None,
        best_evidence: tuple[Evidence, ...],
        candidates: tuple[Candidate, ...],
        rule: str,
    ) -> Verdict:
        """Fall back to a non-interactive type instead of guessing (design D-4)."""
        fallback = self._rules.degradation.type_for(str(features["kind"]))
        evidence = best_evidence or (
            Evidence("kind", features["kind"], self._rules.degradation.evidence_weight),
        )
        return Verdict(
            node=node_id,
            type=fallback,
            confidence=best.score if best is not None else 0.0,
            evidence=evidence,
            rule=rule,
            candidates=candidates,
            degraded=True,
            guess=best.type if best is not None else None,
        )

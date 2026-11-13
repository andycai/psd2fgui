"""The naming classifier: layer suffixes decide the component type (REQ-2).

The suffix vocabulary lives in the rules file, not here, so a test can assert
one mapping at a time (plan T-03/T-08).  A name carrying no known suffix falls
back to its layer kind: a group organizes children, a pixel has pixels, a text
layer carries text.
"""

from __future__ import annotations

from pathlib import Path

from psd2ui.classify.base import (
    Candidate,
    ClassifyOptions,
    ComponentTree,
    Evidence,
    Ir,
    Verdict,
    build_tree,
)
from psd2ui.classify.rules import RuleSet, SuffixMode, load_rules


class SuffixClassifier:
    """Classifies by the naming convention a designer annotated the PSD with."""

    def __init__(self, rules: RuleSet | None = None, path: str | Path | None = None) -> None:
        self._rules = rules if rules is not None else load_rules(path)

    @property
    def rules(self) -> RuleSet:
        return self._rules

    def classify(self, ir: Ir, options: ClassifyOptions) -> ComponentTree:
        verdicts = {
            node_id: self._verdict(ir, node_id, self._rules.suffix_mode)
            for node_id in ir.order()
        }
        return build_tree(ir, options.mode, verdicts, self._rules.confidence_threshold)

    def _verdict(self, ir: Ir, node_id: str, mode: SuffixMode) -> Verdict:
        node = ir.nodes[node_id]
        found = mode.lookup(ir.name_of(node_id))
        if found is not None:
            evidence = (
                Evidence("name_hint", found.suffix, mode.matched_confidence),
                Evidence("kind", node.kind, mode.matched_confidence),
            )
            candidate = Candidate(found.type, mode.matched_confidence, (found.rule,))
            return Verdict(
                node=node_id,
                type=found.type,
                confidence=mode.matched_confidence,
                evidence=evidence,
                rule=found.rule,
                candidates=(candidate,),
            )
        component_type = mode.fallback_for(node.kind)
        evidence = (Evidence("kind", node.kind, mode.fallback_confidence),)
        candidate = Candidate(component_type, mode.fallback_confidence, (mode.fallback_rule,))
        return Verdict(
            node=node_id,
            type=component_type,
            confidence=mode.fallback_confidence,
            evidence=evidence,
            rule=mode.fallback_rule,
            candidates=(candidate,),
        )

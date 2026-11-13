"""Component classification: two classifiers, one unified component tree.

The mode concept stops here.  Downstream generators consume
`ComponentTree` and never learn whether names or structure produced it
(design D-1).
"""

from psd2ui.classify.base import (
    COMPONENT_TYPES,
    COMPONENT_TREE_SCHEMA,
    ClassifyOptions,
    Classifier,
    ComponentTree,
    Ir,
    IrNode,
    Verdict,
)

__all__ = [
    "COMPONENT_TYPES",
    "COMPONENT_TREE_SCHEMA",
    "ClassifyOptions",
    "Classifier",
    "ComponentTree",
    "Ir",
    "IrNode",
    "Verdict",
]

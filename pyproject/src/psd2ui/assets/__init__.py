"""Image asset stage: export, dedup and nine-slice detection.

Everything here answers "which pictures does this design need, and which of them
are really the same picture?".  The stage is a pure consumer of the parsed
layer tree plus the source document, and it never decides what a node *is* --
that is the semantic layer's question (design D-1).
"""
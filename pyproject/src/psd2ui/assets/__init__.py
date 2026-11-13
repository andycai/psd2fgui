"""Image asset stage: export, dedup and nine-slice detection.

Everything here answers "which pictures does this design need, and which of them
are really the same picture?".  The stage is a pure consumer of the 01-parse
artifacts plus the source document, and it never decides what a node *is* --
that is the classification stage's question (design D-1).
"""
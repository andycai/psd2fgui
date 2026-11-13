"""The FGUI semantic layer (plan v2 §8).

Nothing in this package is consumed by the HTML or uGUI generators yet: P0 adds
the UI IR beside them, sharing only ``parse`` and ``assets``.  The package owns
three questions the older layer tree never asked -- what a layer *is* across
documents (stable uid), which layers form a screen (package graph), and where a
smart object's bytes come from (link resolution).
"""

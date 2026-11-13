"""Acceptance reporting for the whole pipeline (design contract 3).

The package answers one question -- which of the eight acceptance items FRD AC-3
names are actually satisfied by the artifacts on disk -- and keeps the answer
honest by separating what a script can decide from what only a human can.
"""

from psd2ui.verify import assembly, report, variants

__all__ = ["assembly", "report", "variants"]

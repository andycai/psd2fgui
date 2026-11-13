"""Reading a FairyGUI editor project back into a tree the PSD writer can draw.

The forward pipeline writes a project; this package reads one.  It is a package
of its own rather than a mode of :mod:`psd2ui.generate.fgui` because the reverse
direction has its own failure modes -- an editor feature with no PSD counterpart
-- and folding them into the generator would let a forward run fail for a reason
that only exists backwards.
"""

from __future__ import annotations

from psd2ui.fgui_read.reader import (
    Ledger,
    Reading,
    ReadingError,
    parse_ui_url,
    read_project,
)

__all__ = ["Ledger", "Reading", "ReadingError", "parse_ui_url", "read_project"]

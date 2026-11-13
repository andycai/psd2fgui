"""The diagnostic code tables, and the document that claims to list them.

``docs/psd-spec.md`` §7.2/§7.3 says the two tables are *closed sets* and that the
document lists every member, so a reader may compare them literally.  That claim
is only true while something enforces it: thirteen codes had no producer at all
and stayed in the vocabulary until a grep found them, and a code that can never
be raised reads like coverage that does not exist.

These tests are two directions of one equivalence -- nothing in the closure is
missing from the document, and nothing in the document is missing from the
closure.
"""

from __future__ import annotations

import re
from pathlib import Path

from psd2ui.uiir import diagnostics

SPEC = Path(__file__).resolve().parents[3] / "docs" / "psd-spec.md"


def _section(text: str, heading: str, until: str) -> str:
    """The body of one ``###`` section, up to the next one."""
    body = text.split(heading, 1)[1].split(until, 1)[0]
    # Drop the remainder of the heading line itself, which the split keeps.
    return body.split("\n", 1)[1]


def _listed_codes(section: str) -> set[str]:
    """The codes the section lists.

    The list is the paragraph directly under the heading; the prose below it
    names codes too (``RENDER_FALLBACK`` needs ``--render``), and those are
    explanations, not the table.
    """
    body = section.strip().split("\n\n", 1)
    return set(re.findall(r"`([A-Z][A-Z_]+)`", body[0]))


def test_the_error_table_is_the_closed_set():
    text = SPEC.read_text(encoding="utf-8")
    listed = _listed_codes(_section(text, "### 7.2", "### 7.3"))

    assert listed == set(diagnostics.ERROR_CODES)


def test_the_warning_table_is_the_closed_set():
    text = SPEC.read_text(encoding="utf-8")
    listed = _listed_codes(_section(text, "### 7.3", "### 7.4"))

    assert listed == set(diagnostics.WARNING_CODES)


def test_every_code_has_a_producer():
    """A code nothing can raise is coverage a reader would wrongly trust."""
    sources = [
        path
        for path in (SPEC.parent.parent / "pyproject").rglob("*.py")
        if path.name != "diagnostics.py" and "tests" not in path.parts
    ]
    texts = [path.read_text(encoding="utf-8") for path in sources]

    unproduced = sorted(
        code
        for code in diagnostics.ERROR_CODES | diagnostics.WARNING_CODES
        if not any(code in text for text in texts)
    )

    assert unproduced == [], f"codes with no producer anywhere in the package: {unproduced}"

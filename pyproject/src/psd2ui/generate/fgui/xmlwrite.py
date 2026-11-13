"""Deterministic serialisation of the FairyGUI description files (design contract 4).

The tree is modelled with xml.etree.ElementTree and serialised by an
explicit writer rather than by ElementTree's own printer: only the explicit
writer reproduces the shape the editor emits, namely a double-quoted XML
declaration, two-space indentation, the self-closing form without a space before
the slash, and a trailing newline.

Determinism rules, all enforced here so no call site can opt out:

* attributes are emitted in the order the caller declared them;
* indentation is two spaces and the file ends with a newline;
* the file is UTF-8 and carries no timestamp, random identifier or absolute path.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable, Sequence

INDENT = "  "
DECLARATION = '<?xml version="1.0" encoding="utf-8"?>'

def element(
    tag: str,
    attributes: Sequence[tuple[str, str]] = (),
    children: Iterable[ET.Element] = (),
) -> ET.Element:
    """Build an element whose attributes keep *attributes* order."""
    node = ET.Element(tag)
    for name, value in attributes:
        node.set(name, str(value))
    for child in children:
        node.append(child)
    return node


def _attribute_text(value: str) -> str:
    """Escape an attribute value so a parser reads back exactly what was written.

    Whitespace has to be escaped as character references: an XML parser
    normalises a literal newline or tab inside an attribute value to a space, so
    a multi-line text would come back corrupted.
    """
    escaped = (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    for character, reference in (("\n", "&#xA;"), ("\r", "&#xD;"), ("\t", "&#x9;")):
        escaped = escaped.replace(character, reference)
    return escaped


def _render(node: ET.Element, depth: int, lines: list[str]) -> None:
    prefix = INDENT * depth
    attributes = "".join(
        " " + name + '="' + _attribute_text(value) + '"' for name, value in node.attrib.items()
    )
    children = list(node)
    text = (node.text or "").strip()
    if not children and not text:
        lines.append(prefix + "<" + node.tag + attributes + "/>")
        return
    if not children:
        lines.append(prefix + "<" + node.tag + attributes + ">" + text + "</" + node.tag + ">")
        return
    lines.append(prefix + "<" + node.tag + attributes + ">")
    for child in children:
        _render(child, depth + 1, lines)
    lines.append(prefix + "</" + node.tag + ">")


def serialize(root: ET.Element) -> str:
    """Serialise *root* to the canonical description-file text."""
    lines = [DECLARATION]
    _render(root, 0, lines)
    return "\n".join(lines) + "\n"


def write(root: ET.Element, path: str | Path) -> Path:
    """Write *root* to *path* in the canonical form and return the path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize(root), encoding="utf-8")
    return target

"""What a PSD document is, decided by where it sits (design 2026-11-16 §1).

A document used to say what it was with a ``#screen`` or ``#lib`` marker on a
group, which made the two things a reader needs -- type and package -- properties
of a layer name.  They are properties of the file instead, and there are three
rules and no more:

* ``library/<X>/`` -- every PSD in that directory is one library package ``X``
  (the files share a package; the file name names nothing);
* ``library/<X>.psd`` -- one library package ``X``;
* ``screens/**/<X>.psd`` -- one interface package ``X``; directories under
  ``screens/`` are organisational only.

Anything else is an error: a document outside both conventions could only get a
package by guessing, and the guess would be the silent kind of wrong -- a package
name that looks right in the output and matches nothing in the PSD.

The last convention segment wins, so ``art/library/kit/screens/Shop.psd`` is a
screen: the nearer word is the one the artist wrote about this file.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

#: An interface package: a screen, loaded by FairyGUI as one unit.
SCREEN = "screen"
#: A library package: components only, loaded as one unit.
LIBRARY = "library"

SCREENS_DIRECTORY = "screens"
LIBRARY_DIRECTORY = "library"

_SUFFIXES = (".psd", ".psb")


@dataclass(frozen=True)
class Role:
    """What a document is and which package its products belong to."""

    kind: str
    package: str


def _stem(name: str) -> str:
    """*name* without a PSD suffix; a name that has none is already a stem."""
    lowered = name.lower()
    for suffix in _SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return name


def role_of(path: str | Path) -> Role | None:
    """The role *path* declares, or None when it declares none.

    *path* may be a document key (``art/screens/Shop``) or a file on disk
    (``art/screens/Shop.psd``); both spell the same document.
    """
    parts = list(PurePosixPath(Path(path).as_posix()).parts)
    if not parts:
        return None
    for index in range(len(parts) - 2, -1, -1):
        segment = parts[index]
        if segment not in {SCREENS_DIRECTORY, LIBRARY_DIRECTORY}:
            continue
        tail = parts[index + 1 :]
        if not tail:
            return None
        if segment == SCREENS_DIRECTORY:
            package = _stem(tail[-1])
        else:
            # ``library/<X>/Buttons.psd`` files one package for the directory;
            # ``library/<X>.psd`` files one package for the file.
            package = tail[0] if len(tail) > 1 else _stem(tail[0])
        if not package:
            return None
        return Role(SCREEN if segment == SCREENS_DIRECTORY else LIBRARY, package)
    return None

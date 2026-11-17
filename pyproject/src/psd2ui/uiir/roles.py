"""What a PSD document is, decided by where it sits (design 2026-11-16 §1).

A document used to say what it was with a ``#screen`` or ``#lib`` marker on a
group, which made the two things a reader needs -- type and package -- properties
of a layer name.  They are properties of the file instead, and there are three
rules and no more:

* ``library/<X>/`` -- every PSD in that directory is one library package ``X``
  (the files share a package; the file name names nothing);
* ``library/<X>.psd`` -- one library package ``X``;
* ``screens/<X>.psd`` -- one interface package ``X`` holding one screen ``X``;
* ``screens/<X>/<Y>.psd`` -- interface package ``X``; the file is the screen
  ``Y`` of that package, so one screen package may hold several screens, one per
  file.  Directories deeper than that are organisational.

The screen's file name names the screen, never the package: a package's screens
are called what the artist called the files (``ShopMain``, ``ShopDetail``), so
nothing in the product is uniformly called ``Screen``.

Anything else is an error: a document outside both conventions could only get a
package by guessing, and the guess would be the silent kind of wrong -- a package
name that looks right in the output and matches nothing in the PSD.

The last convention segment wins, so ``art/library/kit/screens/Shop.psd`` is a
screen: the nearer word is the one the artist wrote about this file.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

#: An interface package: screens, loaded by FairyGUI as one unit.
SCREEN = "screen"
#: A library package: components only, loaded as one unit.
LIBRARY = "library"

SCREENS_DIRECTORY = "screens"
LIBRARY_DIRECTORY = "library"

_SUFFIXES = (".psd", ".psb")


@dataclass(frozen=True)
class Role:
    """What a document is, which package it belongs to, and which screen it is.

    *screen* is the name of the interface component the document draws, so it is
    only set for a screen; a library document draws components, not a screen.
    """

    kind: str
    package: str
    screen: str | None = None


def _stem(name: str) -> str:
    """*name* without a PSD suffix; a name that has none is already a stem."""
    lowered = name.lower()
    for suffix in _SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return name


def package_paths(path: str | Path, *, project_root: str | Path) -> tuple[Path, ...]:
    """The files one package is authored as: *path* and its directory siblings.

    A package is the unit of build, so naming one file of a package builds the
    package: a kit authored as a directory of files, or a screen folder holding
    several interfaces, is read whole.  A file placed directly in ``library/`` or
    ``screens/`` is its own package -- its neighbours there are other packages --
    so it reads only itself.

    A directory names the package authored inside it, which is the same set the
    file rule gives.
    """
    target = Path(path)
    if target.is_dir():
        found = sorted(
            candidate
            for candidate in target.iterdir()
            if candidate.is_file() and candidate.suffix.lower() in _SUFFIXES
        )
        if not found:
            raise ValueError(
                f"{target} 里没有 PSD 文件；请指向一个 .psd/.psb 或含它们的包目录"
            )
        return tuple(found)
    root = Path(project_root).resolve()
    try:
        relative = target.resolve().relative_to(root)
    except ValueError:
        return (target,)
    role = role_of(relative)
    if role is None or role.package != relative.parent.name:
        return (target,)
    return tuple(
        sorted(
            candidate.resolve()
            for candidate in target.parent.iterdir()
            if candidate.is_file() and candidate.suffix.lower() in _SUFFIXES
        )
    )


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
            # ``screens/<X>/<Y>.psd`` files the screen ``Y`` under the package
            # ``<X>``; ``screens/<X>.psd`` files the screen ``<X>`` under a
            # package of the same name.
            package = tail[0] if len(tail) > 1 else _stem(tail[0])
            if not package:
                return None
            return Role(SCREEN, package, _stem(tail[-1]))
        # ``library/<X>/Buttons.psd`` files one package for the directory;
        # ``library/<X>.psd`` files one package for the file.
        package = tail[0] if len(tail) > 1 else _stem(tail[0])
        if not package:
            return None
        return Role(LIBRARY, package)
    return None

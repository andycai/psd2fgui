"""Screen identification and the package graph (plan v2 §6.4).

What a document is and which package it belongs to comes from its path, not from
a marker: ``screens/<X>.psd`` is the interface package ``X``, ``screens/<X>/<Y>.psd``
is the screen ``Y`` of that package, and ``library/...`` is a library package.
:mod:`psd2ui.uiir.roles` holds the rules; this module turns the answer into the
scope a document has.

A screen spans its document's whole canvas, and a package may hold several
screens -- one file each, each named after its file.  What the two kinds differ
in is what the generator writes: an interface package gets one component per
screen at its root, a library package holds components and pictures only.
Packages no longer nest, so there is nothing to say about a marker inside another
one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from psd2ui.uiir import diagnostics, identity, roles

SCREEN_PACKAGE = roles.SCREEN
LIBRARY_PACKAGE = roles.LIBRARY


@dataclass
class Screen:
    """One screen of a package, spanning its document's whole canvas."""

    name: str
    package: str
    doc_key: str
    layer_uid: str
    bbox: tuple[int, int, int, int]
    #: ``path`` -- the package is the document the path names.  Kept in the
    #: record because a reader of ``uiir.json`` needs to know what decided the
    #: scope, and a future rule would have to say something else here.
    source: str = "path"
    #: ``screen`` for an interface package (it gets a ``Screen`` component),
    #: ``library`` for a component package (it does not).
    kind: str = SCREEN_PACKAGE

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "name": self.name,
            "package": self.package,
            "document": self.doc_key,
            "source": self.source,
            "uid": self.layer_uid,
            "bbox": list(self.bbox),
            "kind": self.kind,
        }
        return record


@dataclass
class Package:
    """One FGUI package in the graph, with its kind and its dependencies."""

    name: str
    kind: str
    screens: list[str] = field(default_factory=list)
    dependencies: set[str] = field(default_factory=set)

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "dependencies": sorted(self.dependencies),
        }
        if self.screens:
            record["screens"] = list(self.screens)
        return record


def identify(
    psd: Any,
    *,
    role: roles.Role | None,
    doc_key: str,
    uid_doc: str | None = None,
    diags: diagnostics.Diagnostics,
) -> list[Screen]:
    """The document's package, or a finding when its path declares none.

    A document that matches neither convention gets an error and no package: the
    only alternative would be to invent a name, and an invented name is the kind
    of wrong that looks right in the output and matches nothing in the PSD.  The
    error is what makes the run fail, so the empty list is never delivered
    silently.

    *uid_doc* is the segment the canvas uid is built from; a kit passes its
    package name so that splitting the kit across files keeps every id it hands
    out.
    """
    if role is None:
        diags.error(
            "PACKAGE_PATH",
            "PSD 不在约定目录下，无法确定它的包；放到 `library/<包名>/`、"
            "`library/<包名>.psd`、`screens/<包名>.psd` 或 "
            "`screens/<包名>/<文件>.psd`",
            doc_key,
        )
        return []
    width, height = psd.size
    return [
        Screen(
            # The file names the screen; only a screen beside no directory borrows
            # the package's name, because there the two are the same word.
            name=role.screen or role.package,
            package=role.package,
            doc_key=doc_key,
            layer_uid=identity.canvas_uid(uid_doc or doc_key),
            bbox=(0, 0, width, height),
            kind=role.kind,
        )
    ]


def screen_packages(screens: Iterable[Screen]) -> dict[str, Package]:
    """One package per package name, listing every screen it holds.

    A package arrives once per document: ``screens/<X>/`` files several screens
    under one package, so the screens accumulate instead of the last one
    replacing the others.  A name claimed by two kinds is kept as the first kind
    seen because :func:`check_names` reports it -- inventing a second package here
    would be the guess that function exists to refuse.
    """
    packages: dict[str, Package] = {}
    for screen in screens:
        package = packages.get(screen.package)
        if package is None:
            package = packages[screen.package] = Package(
                name=screen.package, kind=screen.kind
            )
        elif package.kind != screen.kind:
            continue
        if screen.kind == SCREEN_PACKAGE:
            package.screens.append(screen.name)
    return packages


def check_names(
    screen_list: Iterable[Screen], diags: diagnostics.Diagnostics
) -> None:
    """Report two packages that would share one name (§6.4).

    Called on the screens, not on the package dict: the dict is keyed by name,
    so a collision would already have been silently merged by then.

    A library package legitimately arrives several times -- one kit may span
    several files under ``library/<name>/`` and keep one package (§2.2.3), and
    the ids are what must stay unique there.  A screen package legitimately
    arrives several times too, one screen per file; what may not repeat is a
    *screen* name inside one package, because the name is the component's file
    name and two descriptions with one name would overwrite each other.
    """
    owners: dict[str, set[str]] = {}
    for screen in screen_list:
        owners.setdefault(screen.package, set()).add(screen.kind)
    screen_names: dict[tuple[str, str], int] = {}
    for screen in screen_list:
        if screen.kind == SCREEN_PACKAGE:
            key = (screen.package, screen.name)
            screen_names[key] = screen_names.get(key, 0) + 1
    for name in sorted(owners):
        kinds = owners[name]
        if len(kinds) > 1:
            diags.error(
                "SCREEN_NAME_CONFLICT",
                f"包名 {name} 同时被界面包与库包使用，无法唯一确定包；请给其中一个改名",
                name,
                packages=len(kinds),
            )
    for (package, screen_name) in sorted(screen_names):
        if screen_names[(package, screen_name)] > 1:
            diags.error(
                "SCREEN_NAME_CONFLICT",
                f"包 {package} 里有两份文档都叫界面 {screen_name}，组件文件会互相覆盖；"
                "请给其中一份改名",
                screen_name,
                package=package,
                documents=screen_names[(package, screen_name)],
            )


def allowed_edge(source: str, target: str) -> bool:
    """Whether a dependency from *source* to *target* is inside the scope rules.

    A screen package is a leaf: nothing may depend on it, and it may depend on
    library packages.  Library-to-library edges are allowed; a cycle is caught
    separately, because a cycle is a different defect.
    """
    del source  # only the target decides; kept for a two-argument signature
    return target != SCREEN_PACKAGE


def check_dependencies(
    packages: dict[str, Package], diags: diagnostics.Diagnostics
) -> None:
    """Report dependency edges that point at a screen package."""
    for name in sorted(packages):
        source = packages[name]
        for target_name in sorted(source.dependencies):
            target = packages.get(target_name)
            if target is None:
                continue
            if not allowed_edge(source.kind, target.kind):
                diags.error(
                    "LINK_SCOPE",
                    f"包 {name} 不允许依赖 {target_name}"
                    f"（{source.kind} -> {target.kind}）：界面包不能被依赖",
                    name,
                    dependency=target_name,
                )


def check_cycles(
    packages: dict[str, Package], diags: diagnostics.Diagnostics
) -> None:
    """Depth-first search for a dependency cycle, reported once per cycle."""
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(name: str) -> None:
        state[name] = 1
        stack.append(name)
        for target in sorted(packages[name].dependencies):
            if state.get(target) == 1:
                cycle = [*stack[stack.index(target) :], target]
                diags.error(
                    "LINK_SCOPE",
                    "包依赖成环：" + " -> ".join(cycle),
                    name,
                    cycle=cycle,
                )
            elif state.get(target, 0) == 0 and target in packages:
                visit(target)
        stack.pop()
        state[name] = 2

    for name in sorted(packages):
        if state.get(name, 0) == 0:
            visit(name)

"""Screen identification and the package graph (plan v2 §6.4).

Packages are declared by markers, not by a fixed directory tree.  Any group
carrying ``#screen`` becomes an interface package and any group carrying
``#lib`` becomes a library package; the two differ only in what the generator
writes: an interface package gets a ``Screen`` component at its root, a library
package holds components and pictures only.  Markers may sit at any depth, so
the PSD keeps whatever working hierarchy the artist likes -- unmarked groups are
temporary and are ignored at export.

A document with no marker at all keeps the older ladder so a single-screen file
needs no annotation:

1. artboards -- each one is a screen, named after the artboard;
2. otherwise the whole canvas is one screen, named after the file.

Markers always win over the ladder, because artboards only describe screens and
cannot express a library package.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from psd2ui.uiir import diagnostics, identity, markers

SCREEN_PACKAGE = "screen"
LIBRARY_PACKAGE = "library"

#: The ``source`` a :class:`Screen` carries when a marker declared it.  Named
#: here so a caller can ask "came this package from a marker?" without spelling
#: the strings a second time and drifting from the producer.
MARKER_SOURCES = frozenset({"screen-marker", "lib-marker"})

#: Layer kinds that can carry a package marker.
_PACKAGE_KINDS = frozenset({"group", "artboard"})


@dataclass
class Screen:
    """One package declared by a marker (or by the legacy ladder)."""

    name: str
    package: str
    doc_key: str
    layer_uid: str
    bbox: tuple[int, int, int, int]
    source: str = "canvas"
    #: ``screen`` for an interface package (it gets a ``Screen`` component),
    #: ``library`` for a component package (it does not).
    kind: str = SCREEN_PACKAGE

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "name": self.name,
            "package": self.package,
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


def _children(layer: Any) -> Iterable[Any]:
    return iter(layer)


def declares_packages(layers: Iterable[Any]) -> bool:
    """Whether any layer name carries a package marker.

    The same predicate :func:`_marked_scopes` uses, so "does this document
    declare packages?" and "which packages does it have?" cannot disagree.  A
    marker on a non-group still counts: the document meant to declare a package
    and the marker is what has to be corrected.

    Read before the scopes exist because a caller may need the answer to decide
    how to phrase a finding about the document's name.
    """
    for layer in layers:
        if markers.parse(str(layer.name or "")).is_package_root:
            return True
        if layer.is_group() and declares_packages(_children(layer)):
            return True
    return False


def _marked_scopes(
    psd: Any,
    *,
    doc_key: str,
    uid_of_layer: Any,
    where_of: Any,
    diags: diagnostics.Diagnostics,
) -> tuple[list[Screen], bool]:
    """Every ``#screen`` and ``#lib`` group, in document order, plus a flag.

    The flag is true when the document *declares* a package even if the
    declaration is invalid.  It suppresses the legacy ladder: a typo in a marker
    must not silently become a whole-canvas screen.

    Markers may sit at any depth: the groups above one are working hierarchy and
    are never exported.  Two packages cannot own one subtree, so a marker inside
    another marked group is inert: the group is exported like any other group of
    the outer package, and the marker only produces a warning.  Its own subtree
    is searched, so a marker two levels inside a package is reported as well
    rather than passing silently.
    """
    scopes: list[Screen] = []
    declared = False

    def walk(layers: Iterable[Any], inside: str | None) -> None:
        nonlocal declared
        for layer in layers:
            parsed = markers.parse(layer.name)
            if parsed.is_package_root:
                declared = True
                if inside is not None:
                    # Nesting is decided before anything else about the marker:
                    # nothing reads it, so it cannot be invalid in any way that
                    # would matter.  Descending with the outer package keeps the
                    # warning honest for markers further down.
                    diags.warning(
                        "PACKAGE_NESTED",
                        f"`{layer.name}` 位于包 `{inside}` 内部，导出时按普通组处理；"
                        "标记不生效，内容仍属于外层包",
                        where_of(layer),
                    )
                    walk(_children(layer), inside)
                    continue
                if layer.kind not in _PACKAGE_KINDS:
                    diags.error(
                        "PACKAGE_MARKER_NOT_GROUP",
                        f"`{layer.name}` 带包标记，但它不是组（{layer.kind}）；"
                        "包根必须是组",
                        where_of(layer),
                    )
                    continue
                base = parsed.base.strip()
                if not base:
                    diags.error(
                        "PACKAGE_NAME_EMPTY",
                        f"`{layer.name}` 去掉标记后没有名字，无法映射到 FGUI 包",
                        where_of(layer),
                    )
                    continue
                kind = SCREEN_PACKAGE if parsed.has("screen") else LIBRARY_PACKAGE
                scopes.append(
                    _scope(
                        layer,
                        source=(
                            "screen-marker" if kind == SCREEN_PACKAGE else "lib-marker"
                        ),
                        kind=kind,
                        name=base,
                        doc_key=doc_key,
                        uid_of_layer=uid_of_layer,
                    )
                )
                walk(_children(layer), base)
                continue
            if layer.is_group():
                walk(_children(layer), inside)

    walk(psd, None)
    return scopes, declared


def _scope(
    layer: Any,
    *,
    source: str,
    kind: str,
    doc_key: str,
    uid_of_layer: Any,
    name: str | None = None,
) -> Screen:
    package = name if name is not None else layer.name
    return Screen(
        name=package,
        package=package,
        doc_key=doc_key,
        layer_uid=_uid(doc_key, uid_of_layer, layer),
        bbox=tuple(layer.bbox),
        source=source,
        kind=kind,
    )


def identify(
    psd: Any,
    *,
    doc_key: str,
    file_stem: str,
    uid_of_layer: Any,
    kept: Any = None,
    where_of: Any,
    diags: diagnostics.Diagnostics,
) -> list[Screen]:
    """Return the packages of *psd*: markers first, then the legacy ladder.

    *kept* is accepted for callers that already computed it but is no longer
    consulted: unmarked content outside a package is temporary by rule, not a
    leftover that needs a diagnostic.
    """
    marked, declared = _marked_scopes(
        psd,
        doc_key=doc_key,
        uid_of_layer=uid_of_layer,
        where_of=where_of,
        diags=diags,
    )
    if declared:
        return marked

    artboards = [layer for layer in psd if layer.kind == "artboard"]
    if artboards:
        return [
            Screen(
                name=layer.name,
                package=layer.name,
                doc_key=doc_key,
                layer_uid=_uid(doc_key, uid_of_layer, layer),
                bbox=tuple(layer.bbox),
                source="artboard",
            )
            for layer in artboards
        ]

    width, height = psd.size
    return [
        Screen(
            name=file_stem,
            package=file_stem,
            doc_key=doc_key,
            layer_uid=identity.canvas_uid(doc_key),
            bbox=(0, 0, width, height),
            source="canvas",
        )
    ]


def _uid(doc_key: str, uid_of_layer: Any, layer: Any) -> str:
    node = uid_of_layer.get(id(layer))
    return node or identity.layer_uid(doc_key, layer.layer_id)


def screen_packages(screens: Iterable[Screen]) -> dict[str, Package]:
    """One package per scope, keyed by package name."""
    packages: dict[str, Package] = {}
    for screen in screens:
        is_screen = screen.kind == SCREEN_PACKAGE
        packages[screen.package] = Package(
            name=screen.package,
            kind=screen.kind,
            screens=[screen.name] if is_screen else [],
        )
    return packages


def check_names(
    screen_list: Iterable[Screen], diags: diagnostics.Diagnostics
) -> None:
    """Report two packages that would share one name (§6.4).

    Called on the screens, not on the package dict: the dict is keyed by name,
    so a collision would already have been silently merged by then.
    """
    counts: dict[str, int] = {}
    for screen in screen_list:
        counts[screen.package] = counts.get(screen.package, 0) + 1
    for name in sorted(counts):
        if counts[name] > 1:
            diags.error(
                "SCREEN_NAME_CONFLICT",
                f"包名 {name} 重复，无法唯一确定包；请给包根改名",
                name,
                packages=counts[name],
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

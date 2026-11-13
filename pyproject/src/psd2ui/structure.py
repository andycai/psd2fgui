"""The PSD layout rules of docs/psd-spec.md §2.7, as one implementation.

Two callers need these rules and they must not diverge: the command line
(``scripts/check_psd_structure.py``) and the semantic layer (``psd2ui uiir``).
While they were separate, the same document could pass one check and fail the
other with no way to reconcile the two verdicts -- measured on ``art/screens/ugui-demo.psd``:
the layout check failed with two errors while ``uiir --check`` passed, which is
the "known gap" §2.7 itself warns about.

The rules are stated over a small tree (:class:`Node`) rather than over psd-tools
layers, so a caller that has already parsed a document can be checked without
reopening the file.  :func:`node_from_layer` is the one conversion.

What is checked here is *shape*, not content: which group declares a package
(``#screen`` / ``#lib``), whether its name is unique and usable.  Whether the
pipeline can build a document is a different question, answered by the
diagnostics of :mod:`psd2ui.uiir`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from psd_tools import PSDImage

from psd2ui.uiir import markers

SCHEMA = "psd2ui.structure-check/1"

PSD_SUFFIXES = frozenset({".psd", ".psb"})

#: Directories that never contain deliverable PSDs; a directory scan skips them.
SKIPPED_DIRECTORIES = frozenset(
    {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__"}
)

ERROR_CODES = frozenset(
    {
        "PSD_UNREADABLE",
        # A layer carries #screen / #lib but is not a group: a package needs a
        # group to own its subtree.
        "LAYOUT_PACKAGE_MARKER_NOT_GROUP",
        # One layer claiming to be both an interface and a library package.
        "LAYOUT_PACKAGE_MARKER_CONFLICT",
        # The marker is there but nothing is left to name the package.
        "LAYOUT_PACKAGE_NAME_EMPTY",
        # Two packages with the same name would collide in the FGUI project.
        "LAYOUT_PACKAGE_DUPLICATE",
        "LIBRARY_ID_NOT_SEGMENT",
        "LIBRARY_ID_DUPLICATE",
        "LIBRARY_COMPONENT_EMPTY",
        "LIBRARY_ID_ACROSS_FILES",
    }
)

WARNING_CODES = frozenset(
    {
        # A package marker below another package's subtree: the outer group owns
        # it, so the inner marker does nothing.
        "LAYOUT_PACKAGE_NESTED",
        # A package group with no children exports nothing.
        "LAYOUT_PACKAGE_EMPTY",
        # No marker at all: the document still exports (artboards or the whole
        # canvas), but nothing declares a package explicitly.
        "LAYOUT_NO_PACKAGE",
        "LIBRARY_STATE_MISSING",
        "LIBRARY_NO_COMPONENT",
        "LIBRARY_SLOT_EMPTY",
    }
)

Severity = Literal["error", "warning"]


class AddIssue(Protocol):
    def __call__(self, code: str, message: str, where: str = "") -> None:
        """Record one diagnostic."""


@dataclass(frozen=True)
class Issue:
    """One finding, located at a slash-separated layer path."""

    code: str
    severity: Severity
    message: str
    where: str = ""

    def payload(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "where": self.where,
        }


@dataclass(frozen=True)
class Node:
    """The part of a psd-tools layer that the hierarchy check needs."""

    name: str
    kind: str
    children: tuple[Node, ...] = ()

    @property
    def is_group(self) -> bool:
        return self.kind == "group"


@dataclass
class FileResult:
    path: Path
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def failed(self, *, strict: bool) -> bool:
        return bool(self.errors) or (strict and bool(self.warnings))

    @property
    def status(self) -> str:
        if self.errors:
            return "fail"
        if self.warnings:
            return "warn"
        return "pass"


def node_from_layer(layer: Any) -> Node:
    """Adapt a psd-tools layer; recurse only through groups."""
    children: tuple[Node, ...] = ()
    if layer.is_group():
        children = tuple(node_from_layer(child) for child in layer)
    return Node(name=str(layer.name or ""), kind=str(layer.kind), children=children)


def package_name(raw_name: str) -> str:
    """The FGUI package name: the layer name without its markers."""
    return markers.parse(raw_name).base.strip()


def check_layers(layers: Iterable[Any], *, path: Path | None = None) -> FileResult:
    """Check an already-opened document's layers against the layout rules.

    This is the entry a caller that has parsed the file uses: reopening it to
    check its shape would parse the same bytes twice and could, in principle,
    disagree with what the caller is about to build from.
    """
    top = [node_from_layer(layer) for layer in layers]
    return FileResult(path or Path("<memory>"), check_tree(top))


def check_file(path: Path) -> FileResult:
    """Read *path* and return its package-layout findings."""
    try:
        psd = PSDImage.open(path)
        top = [node_from_layer(layer) for layer in psd]
    except Exception as exc:  # noqa: BLE001 - psd-tools raises unrelated types
        return FileResult(
            path,
            [
                Issue(
                    "PSD_UNREADABLE",
                    "error",
                    f"无法读取 PSD：{type(exc).__name__}: {exc}",
                )
            ],
        )
    return FileResult(path, check_tree(top))


def check_tree(top: Sequence[Node]) -> list[Issue]:
    """Validate package markers anywhere in the tree.

    The layout is no longer fixed: a package is any group carrying ``#screen``
    (interface) or ``#lib`` (library).  Groups without a marker are working
    hierarchy and are ignored at export, so they are not findings.  A marker
    inside another marked group is a warning and nothing more: the group exports
    as an ordinary group of the outer package.
    """
    issues: list[Issue] = []

    def add(code: str, message: str, where: str = "") -> None:
        severity: Severity
        if code in ERROR_CODES:
            severity = "error"
        elif code in WARNING_CODES:
            severity = "warning"
        else:  # pragma: no cover - guards a typo in a call site
            raise ValueError(f"undeclared diagnostic code: {code}")
        issues.append(Issue(code, severity, message, where))

    packages: dict[str, list[str]] = {}
    declared = False

    def walk(nodes: Sequence[Node], inside: str | None, path: str) -> None:
        nonlocal declared
        for node in nodes:
            where = f"{path}/{node.name}" if path else node.name
            parsed = markers.parse(node.name)
            if not parsed.is_package_root:
                if node.kind in {"group", "artboard"}:
                    walk(node.children, inside, where)
                continue
            declared = True
            if inside is not None:
                add(
                    "LAYOUT_PACKAGE_NESTED",
                    f"`{node.name}` 位于包 `{inside}` 内部，按普通组处理；"
                    "标记不生效，内容仍属于外层包",
                    where,
                )
                walk(node.children, inside, where)
                continue
            if node.kind not in {"group", "artboard"}:
                add(
                    "LAYOUT_PACKAGE_MARKER_NOT_GROUP",
                    f"`{node.name}` 带包标记，但它不是组（{node.kind}）；包根必须是组",
                    where,
                )
                continue
            if parsed.has("screen") and parsed.has("lib"):
                add(
                    "LAYOUT_PACKAGE_MARKER_CONFLICT",
                    f"`{node.name}` 同时带 #screen 与 #lib；一个组只能声明一个包",
                    where,
                )
                continue
            package = parsed.base.strip()
            if not package:
                add(
                    "LAYOUT_PACKAGE_NAME_EMPTY",
                    f"`{node.name}` 去掉标记后没有名字，无法映射到 FGUI 包",
                    where,
                )
                continue
            packages.setdefault(package, []).append(where)
            if not node.children:
                add("LAYOUT_PACKAGE_EMPTY", f"包 `{package}` 是空的，导出后没有内容", where)
            walk(node.children, package, where)

    walk(top, None, "")

    if not declared:
        add(
            "LAYOUT_NO_PACKAGE",
            "没有 #screen 或 #lib 组；导出会退化为画板/整画布一个界面包。"
            "需要多个包或组件库包时，给对应的组加标记",
        )

    for name, locations in sorted(packages.items()):
        if len(locations) > 1:
            add(
                "LAYOUT_PACKAGE_DUPLICATE",
                f"包名 `{name}` 重复：{'、'.join(locations)}；包名必须唯一",
            )
    return issues


def check_library_file(path: Path) -> tuple[FileResult, list[str]]:
    """Validate one kit against the library shape rather than the module shape.

    A kit is not a screen document: it holds components, and each component is a
    group whose name is the id a screen references.  The rule for which group is
    a component lives in :mod:`psd2ui.library` and is imported rather than
    restated, because the exporter applies that same rule -- two copies would let
    "component" mean two things and the exported files would stop matching.
    """
    from psd2ui import library as library_module

    try:
        psd = PSDImage.open(path)
        layers = list(psd)
    except Exception as exc:  # noqa: BLE001 - psd-tools raises unrelated types
        return (
            FileResult(
                path,
                [
                    Issue(
                        "PSD_UNREADABLE",
                        "error",
                        f"无法读取 PSD：{type(exc).__name__}: {exc}",
                    )
                ],
            ),
            [],
        )
    issues: list[Issue] = []

    def add(code: str, message: str, where: str = "") -> None:
        severity: Severity
        if code in ERROR_CODES:
            severity = "error"
        elif code in WARNING_CODES:
            severity = "warning"
        else:  # pragma: no cover - guards a typo in a call site
            raise ValueError(f"undeclared diagnostic code: {code}")
        issues.append(Issue(code, severity, message, where))

    # A #lib group declares a package; its direct children are the components
    # (a group or a smart object -- the index decides which, so the checker and
    # the exporter cannot disagree).  A kit saved without markers is still
    # checked whole, so an existing library keeps its component-level
    # diagnostics.
    groups = library_module.lib_groups(layers)
    containers = [(markers.parse(str(group.name or "")).base.strip(), list(group)) for group in groups]
    if not containers:
        containers = [("", layers)]
    entries: list[library_module.ComponentEntry] = []
    for package, children in containers:
        found, problems = library_module.components_of(
            children, package=package, file=str(path)
        )
        entries.extend(found)
        for note in problems:
            add("LIBRARY_ID_DUPLICATE", note)
    if not entries:
        add(
            "LIBRARY_NO_COMPONENT",
            "库里没有可导出的组件。组件是 #lib 组的直接子节点（一个组或一个智能对象一个组件 id）。",
        )
    for entry in entries:
        if not library_module.is_segment_safe_id(entry.id):
            add(
                "LIBRARY_ID_NOT_SEGMENT",
                f"组件 id 不能直接当文件名：{entry.id}"
                "（id 会变成 <id>.psd，必须是单个可见路径段）",
                entry.id,
            )
        if entry.size[0] <= 0 or entry.size[1] <= 0:
            add("LIBRARY_COMPONENT_EMPTY", "组件没有像素，导出后是空文件", entry.id)
        missing = entry.missing_states
        if missing:
            add(
                "LIBRARY_STATE_MISSING",
                "组件缺少状态层：" + "、".join("@" + name for name in missing),
                entry.id,
            )
    return FileResult(path, issues), [entry.id for entry in entries]


def report_ids_across_files(pairs: Sequence[tuple[FileResult, Sequence[str]]]) -> list[FileResult]:
    """Flag an id defined in more than one kit.

    A screen references an id, and the exporter writes ``<id>.psd`` per kit, so
    two kits offering the same id would give two component files the same name
    and the link would point at whichever came last.  Reported on every file
    involved, because a reader looking at one kit needs to know.
    """
    owners: dict[str, list[int]] = {}
    for position, (_, ids) in enumerate(pairs):
        for component_id in ids:
            owners.setdefault(component_id, []).append(position)
    results: list[FileResult] = []
    for position, (result, _) in enumerate(pairs):
        shared = sorted(
            component_id
            for component_id, places in owners.items()
            if len(places) > 1 and position in places
        )
        if shared:
            result.issues.append(
                Issue(
                    "LIBRARY_ID_ACROSS_FILES",
                    "error",
                    "组件 id 在多个库里重复定义：" + "、".join(shared),
                )
            )
        results.append(result)
    return results

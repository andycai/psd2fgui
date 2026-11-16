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

What is checked here is *shape*, not content, and since 2026-11-16 the shape of a
document is settled by its path: ``library/`` files are kits, ``screens/`` files
are screens, and a document outside both declares nothing.  Whether the pipeline
can build a document is a different question, answered by the diagnostics of
:mod:`psd2ui.uiir`.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from psd_tools import PSDImage

from psd2ui.uiir import roles

SCHEMA = "psd2ui.structure-check/1"

PSD_SUFFIXES = frozenset({".psd", ".psb"})

#: Directories that never contain deliverable PSDs; a directory scan skips them.
SKIPPED_DIRECTORIES = frozenset(
    {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__"}
)

ERROR_CODES = frozenset(
    {
        "PSD_UNREADABLE",
        # The document's path matches neither convention, so it names no package
        # and there is nothing to export it as.
        "LAYOUT_NO_PACKAGE",
        "LIBRARY_ID_NOT_SEGMENT",
        "LIBRARY_ID_DUPLICATE",
        "LIBRARY_COMPONENT_EMPTY",
        "LIBRARY_ID_ACROSS_FILES",
    }
)

WARNING_CODES = frozenset(
    {
        # A package with nothing to export is a file that was saved too early.
        "LAYOUT_PACKAGE_EMPTY",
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


def check_layers(layers: Iterable[Any], *, path: Path | None = None) -> FileResult:
    """Check an already-opened document's layers against the layout rules.

    This is the entry a caller that has parsed the file uses: reopening it to
    check its shape would parse the same bytes twice and could, in principle,
    disagree with what the caller is about to build from.

    *path* is what decides the role; without one the document declares nothing,
    which is reported rather than assumed away.
    """
    top = [node_from_layer(layer) for layer in layers]
    role = roles.role_of(path) if path is not None else None
    return FileResult(path or Path("<memory>"), check_tree(top, role=role))


def check_file(path: Path) -> FileResult:
    """Read *path* and return its layout findings."""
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
    return FileResult(path, check_tree(top, role=roles.role_of(path)))


def check_tree(top: Sequence[Node], *, role: roles.Role | None) -> list[Issue]:
    """Report what the document's own shape can still say about its package.

    The path convention leaves little: one document is one package, so nothing
    inside it can declare, nest or duplicate one.  Two things remain worth
    saying -- the document names no package at all, or a kit names one and holds
    nothing to put in it -- and both are about the file, not about a layer.
    """
    if role is None:
        return [
            Issue(
                "LAYOUT_NO_PACKAGE",
                "error",
                "PSD 不在约定目录下，无法确定它的包；放到 `library/<包名>/`、"
                "`library/<包名>.psd` 或 `screens/**/<包名>.psd`",
            )
        ]
    if role.kind == roles.LIBRARY and not any(
        node.kind in {"group", "smartobject"} for node in top
    ):
        return [
            Issue(
                "LAYOUT_PACKAGE_EMPTY",
                "warning",
                f"库 `{role.package}` 没有可导出的组件：顶层组或智能对象各是一个组件",
            )
        ]
    return []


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

    # The package comes from the path; which layers are the components is the
    # index's rule -- imported rather than restated, so the checker and the
    # exporter cannot disagree about what a component is.
    role = roles.role_of(path)
    found, problems = library_module.components_of(
        layers, package=role.package if role is not None else "", file=str(path)
    )
    entries = list(found)
    for note in problems:
        add("LIBRARY_ID_DUPLICATE", note)
    if not entries:
        add(
            "LIBRARY_NO_COMPONENT",
            "库里没有可导出的组件。组件是文件的顶层组或智能对象（一个组或一个智能对象一个组件 id）。",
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
    """Flag an id defined in more than one kit, naming both files.

    An id is the name a component is exported under, and the library index is
    keyed by it (``LibraryIndex.components``), so a lookup by id has to find one
    component -- two kits offering the same id would resolve to whichever was
    scanned last.  Reported on every file involved, with the other file named in
    the message: the fix is a person renaming one component, not a prefix (a
    prefix would drift the moment a file moved to another package §4).
    """
    owners: dict[str, list[int]] = {}
    for position, (_, ids) in enumerate(pairs):
        for component_id in ids:
            owners.setdefault(component_id, []).append(position)
    results: list[FileResult] = []
    for position, (result, _) in enumerate(pairs):
        clashes: list[str] = []
        for component_id, places in sorted(owners.items()):
            if position not in places or len(places) < 2:
                continue
            others = "、".join(
                str(pairs[other][0].path) for other in places if other != position
            )
            clashes.append(f"{component_id}（另见 {others}）")
        if clashes:
            result.issues.append(
                Issue(
                    "LIBRARY_ID_ACROSS_FILES",
                    "error",
                    "组件 id 在多个库里重复定义：" + "；".join(clashes),
                )
            )
        results.append(result)
    return results

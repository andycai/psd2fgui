#!/usr/bin/env python3
"""Spec conformance report for one PSD (docs/psd-spec.md §2).

Two checkers already decide the rules and they must not be copied here: the
layout rules of §2.7 live in :mod:`psd2ui.structure`, the parse/link/marker
diagnostics of §2.1–2.5 in :mod:`psd2ui.uiir`.  What this module adds is the one
thing neither of them is: a report for a human about to change a document.

* every finding is tagged with the §2.x clause it violates and with the action
  that clears it, so "what is wrong" and "what do I change" are one list;
* a diagnostic's ``where`` is the pipeline's uid (``doc:layer:3999``), which is
  not something a person can find in the layers panel -- it is resolved back to
  a slash-separated layer path here;
* two clauses of §2 have no diagnostic by design (§2.3.2 a hidden layer without
  a state/keep marker is dropped, §2.5.3 a text layer without engine data
  exports as empty text).  They are reported as **notes**: dropping is the
  documented behaviour, so a note must not fail a run, but a person still has to
  know what will silently disappear.

Usage (from the repository root)::

    uv run --project pyproject python scripts/check_psd_spec.py art/screens/ugui-demo.psd
    uv run --project pyproject python scripts/check_psd_spec.py art/screens/ugui-demo.psd --json
    uv run --project pyproject python scripts/check_psd_spec.py art/screens/ugui-demo.psd --strict

Exit codes: 0 when there is no error (and no warning under --strict), 1 on any
error, 2 on a usage problem.  Notes never change the exit code.

Library PSDs are a different code table (§7.4.1, ``scripts/check_psd_structure.py
--library``); this report covers the interface document rules only.
"""

# pyright: reportMissingImports=false
# The LSP workspace does not load pyproject/.venv for root-level scripts;
# run this file through `uv run --project pyproject` (see the usage section).
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psd2ui import structure
from psd2ui.classify.rules import load_rules
from psd2ui.generate.fgui_ir.mapping import ROLE_TYPES
from psd2ui.uiir import build, markers
from psd2ui.uiir.build import ROLE_MARKERS

SCHEMA = "psd2ui.spec-report/1"

ERROR = "error"
WARNING = "warning"
#: A documented behaviour whose effect is invisible in the product.  Never
#: fails a run: §2.3.2 and §2.5.3 are explicit that dropping is not a violation.
NOTE = "note"


@dataclass(frozen=True)
class Rule:
    """One spec clause: where it is written and what clears it."""

    section: str
    fix: str


#: §2 clauses for the diagnostics of §7.2/§7.3 (``psd2ui.uiir``) and §7.4
#: (``psd2ui.structure``).  Every code either checker can report has an entry;
#: ``scripts/tests/test_check_psd_spec.py`` fails if one is added upstream and
#: not here.  §7.4.1's library codes are out of scope -- they are judged by
#: ``scripts/check_psd_structure.py --library``.
RULES: dict[str, Rule] = {
    # --- layout (§7.4) ----------------------------------------------------
    "PSD_UNREADABLE": Rule("§7.4", "确认文件是完整的 PSD/PSB，必要时在 Photoshop 里重新另存"),
    "LAYOUT_PACKAGE_MARKER_NOT_GROUP": Rule(
        "§2.7.1", "把 #screen / #lib 移到组（或画板）的名字尾部：包根必须是组"
    ),
    "LAYOUT_PACKAGE_MARKER_CONFLICT": Rule(
        "§2.7.4", "同一组只留一个包标记：要界面就留 #screen，要组件库就留 #lib"
    ),
    "LAYOUT_PACKAGE_NAME_EMPTY": Rule(
        "§2.7.2", "标记前补一个包名，例如 `WndShop #screen`、`Common #lib`"
    ),
    "LAYOUT_PACKAGE_DUPLICATE": Rule(
        "§2.7.3", "同一 PSD 内包名（界面包与库包合计）必须唯一：给其中一个包根改名"
    ),
    "LAYOUT_PACKAGE_NESTED": Rule(
        "§2.7.5", "把该组移出外层包；想让它当普通组就删掉内层标记"
    ),
    "LAYOUT_PACKAGE_EMPTY": Rule("§2.7.6", "往包组里放内容，或删掉这个空包组"),
    "LAYOUT_NO_PACKAGE": Rule(
        "§2.7.7", "给界面组名尾加 #screen（组件库加 #lib）；不加也会导出，但会退化成整画布/画板一个界面包"
    ),
    # --- save and layer ids (§2.1) ---------------------------------------
    "LAYER_ID_MISSING": Rule(
        "§2.1.1", "用 Photoshop 打开并另存（保留图层），让每个图层都带上 layer_id"
    ),
    "LAYER_ID_DUPLICATE": Rule(
        "§2.1.2", "图层 layer_id 重复：用 Photoshop 重新另存；仍重复说明是工具补写的，需要重建这些图层"
    ),
    "LAYER_ID_FALLBACK": Rule(
        "§2.1.1", "全部图层都没有 layer_id：用 Photoshop 重新存盘；当前只能按结构路径识别图层"
    ),
    # --- packages (§2.2) --------------------------------------------------
    "PACKAGE_MARKER_NOT_GROUP": Rule(
        "§2.2.1", "把 #screen / #lib 移到组（或画板）的名字尾部：包根必须是组"
    ),
    "PACKAGE_NAME_EMPTY": Rule(
        "§2.2.1", "标记前补一个包名，例如 `WndShop #screen`、`Common #lib`"
    ),
    "SCREEN_NAME_CONFLICT": Rule(
        "§2.2.4", "同一 PSD 内包名（界面包与库包合计）必须唯一：给其中一个包根改名"
    ),
    "LINK_SCOPE": Rule(
        "§2.2", "界面包不能被依赖、包依赖不能成环：组件只放在 #lib 库里，界面包不去依赖别的包"
    ),
    "PACKAGE_NESTED": Rule("§2.2.1a", "把该组移出外层包；想让它当普通组就删掉内层标记"),
    "PACKAGE_CONTENT_IGNORED": Rule(
        "§2.2.1b", "把它们移进对应的 #screen / #lib 组；是临时层就删掉"
    ),
    # --- smart objects and reuse (§2.4) ----------------------------------
    "LINK_MISSING": Rule(
        "§2.4.2", "把被链接的 PSD 放回可解析的位置（相对链接相对所在 PSD 的目录），或在 Photoshop 里重新链接"
    ),
    "LINK_DEPTH": Rule("§2.4.3", "把链接嵌套压到 3 层以内：中间层改为栅格化副本"),
    "LINK_CYCLE": Rule("§2.4.4", "断开链接环：让被链接的文档不再链接回本文件"),    "SO_UNREADABLE": Rule(
        "§2.4.5", "该智能对象的链接读不出来（alias 链接不支持）：在 Photoshop 里重新链接后另存"
    ),
    "SO_OWNER_CONFLICT": Rule(
        "§2.4.6", "同一 unique_id 的两份定义内容不一致：把其中一处换回同一定义，或「通过拷贝新建」成独立组件"
    ),
    "SO_OWNER_MOVED": Rule("§2.4.7", "同一个组件的归属包变了：确认是有意的，然后全量重建一次"),
    "LIB_LOCAL_EDIT": Rule(
        "§2.4.13", "屏幕里的副本与库里的定义不一致：用库里最新的组件替换这一处，或反向更新库"
    ),
    "LIB_UNKNOWN_COMPONENT": Rule(
        "§2.4.13", "库索引里没有这个组件 id：把组件放进 #lib 库并重跑 psd2ui library，或删掉残留的 id"
    ),
    # --- markers (§3) -----------------------------------------------------
    "MARKER_CONFLICT": Rule(
        "§3.2", "同一层只留一个类型标记（#btn/#list/… 互斥，#btn 与 #toggle 例外）；#screen 与 #lib 也只能留一个"
    ),
    "MARKER_DUPLICATE": Rule("§3.2", "同一个标记写了两次、只认第一个：删掉重复的那个"),
    "UNKNOWN_MARKER": Rule("§3.1", "疑似拼错的标记：改成正确的小写 code，或删掉它（名字会原样保留）"),
    "LIST_ITEM_ORPHAN": Rule(
        "§3.2", "把 #item 移到某个 #list 组的直接子层上；没有 #list 就删掉这个不起作用的标记"
    ),
    # --- layers that cannot be exported separately (§2.5) -----------------
    "EFFECT_UNSUPPORTED": Rule(
        "§2.5.1", "把调整层合并/烘焙进它影响的像素层后删掉它；它若不属于任何组，先移进受影响的那一组"
    ),
    "ADJUSTMENT_OVER_STATES": Rule(
        "§2.5", "把调整层移出状态子树，或先把效果烘焙进每个状态层"
    ),
    "BAKED_ADJUSTMENT": Rule(
        "§2.5", "这一整块会被烘焙成一张图：需要单独换图的区域先合并/栅格化其中的调整层与裁剪蒙版"
    ),
    "EFFECT_NOT_PAINTED": Rule(
        "§2.5.2", "该样式在无 Photoshop 的渲染里不出现：用 Photoshop 渲染，或把样式烘焙进像素（栅格化该图层）"
    ),
    # --- identity and configuration (§2.6, §7.3) -------------------------
    "ID_COLLISION": Rule("§4", "生成的 item id 冲突：重命名冲突的图层或调整包名后重跑"),
    "NAME_NOT_IDENTIFIER": Rule(
        "§7.3", "把 PSD 文件名改成 ASCII 标识符，或在 ui_project.json 的 names 里给它指定英文名"
    ),
    "RENDER_FALLBACK": Rule(
        "§7.3", "本次没有 Photoshop：产物按 psd-tools 渲染，非 Stroke 样式会缺（见 EFFECT_NOT_PAINTED）"
    ),
    "BASELINE_STALE": Rule("§7.3", "渲染结果与基线不同：确认这次改动是有意的，再更新基线"),
    "DOC_RENAMED": Rule("§7.3", "PSD 改过名、doc_key 按内容哈希迁移了：确认这是有意的（产物目录名会跟着变）"),
}

#: Clauses §2 promises to report but deliberately gives no diagnostic code.
NOTES: dict[str, Rule] = {
    "HIDDEN_LAYER_DROPPED": Rule(
        "§2.3.2", "隐藏层不会进入产物：要保留就在名字尾部加 #keep，或加 @状态 / @page:名"
    ),
    "TEXT_ENGINE_MISSING": Rule(
        "§2.5.3", "文本层没有 Photoshop 的 text engine data，产物里是空文本：在 Photoshop 里重新输入/改一次字体后另存"
    ),
    "DUPLICATE_COMPONENT_NAME": Rule(
        "§2.4.1",
        "同一个名字对应几份互不关联的定义：选中一处修改不会同步另一处；要么全用普通复制（共享 uid），"
        "要么「通过拷贝新建」后把名字改成不同的，要么把组件搬进 #lib 库由库统一拥有",
    ),
    "ROLE_NAME_WITHOUT_MARKER": Rule(
        "§3.2",
        "名字暗示某个控件，但该层与其祖先都没有角色标记：产物里没有按钮/列表语义（不收集状态、没有 controller）；"
        "要它当控件就用面板写对应标记，否则把名字改成描述内容的词",
    ),
}

LOCAL_CODES = frozenset(NOTES)

#: Words that make a layer name *claim* a control.  Deliberately limited to words
#: that map onto a role marker of §3.2: a name saying "tab" or "icon" claims no
#: role, and inventing advice for it would be the false positive that teaches a
#: reader to ignore the whole code (§3.1 makes the same argument about
#: ``UNKNOWN_MARKER``).  Keys are the role codes, so a code added to §3.2 without
#: words here fails ``test_every_name_hint_maps_to_a_real_role_marker``.
ROLE_NAME_HINTS: dict[str, tuple[str, ...]] = {
    "btn": ("btn", "button", "按钮"),
    "toggle": ("toggle", "checkbox", "勾选", "开关"),
    "list": ("list", "列表"),
    "scroll": ("scroll", "滚动"),
    "input": ("input", "输入框"),
    "combo": ("combo", "dropdown", "下拉"),
    "slider": ("slider", "滑条", "滑块"),
    "loader": ("loader", "加载器"),
    "movie": ("movie", "动画", "序列帧"),
}

#: Photoshop's own suffix for "New Smart Object via Copy" / "Layer via Copy".
#: Stripped so that ``btn_common_28 拷贝`` is recognised as a second definition
#: of ``btn_common_28`` rather than as an unrelated name.
_COPY_SUFFIX = re.compile(r"\s*(?:拷贝|copy)(?:\s+\d+)?$", re.IGNORECASE)

#: Classifier type -> role code, inverted from the mapping the generator already
#: keeps.  Inverting it here rather than writing a table is the same rule as
#: everywhere else: one authority for "which role is which type".
#:
#: ``checkbox`` is its own type in the rules file (§5's ``.tg`` on an ``item`` stem
#: is a *stem override*, so ``DropdownItem.tg`` is a checkbox, not a toggle), but
#: the marker vocabulary has one code for both: §3.2 glosses ``#toggle`` as
#: "开关/勾选组件".  Folding it here keeps a `.tg` layer from being reported as
#: "no role" when §3.2 does give it one.
_TYPE_ROLES: dict[str, str] = {
    type_name: code for code, type_name in ROLE_TYPES.items()
} | {"checkbox": "toggle"}


@dataclass(frozen=True)
class Finding:
    """One report line."""

    code: str
    severity: str
    where: str
    message: str

    @property
    def rule(self) -> Rule:
        table = RULES if self.severity in (ERROR, WARNING) else NOTES
        return table.get(self.code, Rule("§2", "未登记的规范问题：请更新 scripts/check_psd_spec.py 的码表"))

    def payload(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "section": self.rule.section,
            "where": self.where,
            "message": self.message,
        }


@dataclass
class Report:
    path: Path
    issues: list[Finding] = field(default_factory=list)
    notes: list[Finding] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [item for item in self.issues if item.severity == ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [item for item in self.issues if item.severity == WARNING]

    def ok(self, *, strict: bool) -> bool:
        return not self.errors and not (strict and self.warnings)

    def adjustments(self) -> list[Adjustment]:
        """The actionable list: one entry per action, not per code or per layer.

        Two code tables describe the same defect (the pipeline's
        ``PACKAGE_NAME_EMPTY`` and the layout checker's
        ``LAYOUT_PACKAGE_NAME_EMPTY``), so grouping by code would hand a reader
        the same instruction twice.  The action is the grouping key; the codes
        that raised it are carried along instead.
        """
        groups: dict[str, list[Finding]] = {}
        for finding in [*self.issues, *self.notes]:
            groups.setdefault(finding.rule.fix, []).append(finding)
        order = {ERROR: 0, WARNING: 1, NOTE: 2}
        entries = [
            Adjustment(
                fix=fix,
                severity=min((item.severity for item in items), key=lambda k: order[k]),
                sections=tuple(sorted({item.rule.section for item in items})),
                findings=items,
            )
            for fix, items in groups.items()
        ]
        return sorted(
            entries,
            key=lambda entry: (order[entry.severity], entry.sections, entry.fix),
        )


@dataclass(frozen=True)
class Adjustment:
    fix: str
    severity: str
    sections: tuple[str, ...]
    findings: list[Finding]

    @property
    def section(self) -> str:
        return self.sections[0] if self.sections else "§2"


# --- the two clauses only this report decides -----------------------------


def _kept(layer: Any) -> bool:
    """Whether the layer is content on its own -- the rule of §2.3.2.

    Mirrors ``uiir/document.py:_is_kept``; the spec lists the same markers, so a
    divergence here would make this report disagree with the exporter about what
    survives.
    """
    parsed = markers.parse(str(layer.name or ""))
    return bool(
        layer.visible
        or parsed.states
        or parsed.pages
        or parsed.has("keep")
        or parsed.has("screen")
        or parsed.has("lib")
        or parsed.has("comp")
    )


def _has_package(layer: Any) -> bool:
    """Whether the layer declares a package -- the shared rule of §2.2."""
    return markers.parse(str(layer.name or "")).is_package_root


def dropped_hidden(layers: Iterable[Any]) -> list[str]:
    """Hidden subtrees that produce nothing, as slash-separated layer paths.

    Localised to layers inside a declared package (or the whole document when no
    package is declared): content outside every package is already reported by
    ``PACKAGE_CONTENT_IGNORED``, and repeating it here would double-report one
    mistake.  A dropped subtree is named once, not once per child.
    """
    top = list(layers)
    packaged = any(_has_package(layer) for layer in _walk_layers(top))
    kept: dict[int, bool] = {}

    def compute(layer: Any) -> bool:
        child = [compute(child) for child in layer] if layer.is_group() else []
        kept[id(layer)] = _kept(layer) or any(child)
        return kept[id(layer)]

    for layer in top:
        compute(layer)

    found: list[str] = []

    def visit(layer: Any, path: str, in_package: bool) -> None:
        inside = in_package or _has_package(layer)
        if not kept[id(layer)]:
            if inside or not packaged:
                found.append(path)
            return
        if layer.is_group():
            for child in layer:
                visit(child, f"{path}/{child.name}", inside)

    for layer in top:
        visit(layer, str(layer.name), False)
    return found


def _walk_layers(layers: Iterable[Any]) -> Iterable[Any]:
    for layer in layers:
        yield layer
        if layer.is_group():
            yield from _walk_layers(layer)


def missing_text_engine(document: Any) -> list[str]:
    """Exported text layers whose text will come out empty (§2.5.3).

    ``UiNode.text`` is filled by ``parse.text.extract_layer`` and is None exactly
    when the layer carries no engine data, so this reads the pipeline's own
    answer instead of parsing the tagged blocks a second time.
    """
    found = []
    for node in document.iter_nodes():
        if node.kind == "type" and node.text is None:
            found.append(layer_path(document, node.uid))
    return found


def layer_path(document: Any, uid: str) -> str:
    """``uid`` as a layers-panel path, for a reader who has the PSD open."""
    names: list[str] = []
    current: str | None = uid
    while current is not None:
        node = document.nodes.get(current)
        if node is None:  # pragma: no cover - uids come from this document
            break
        names.append(str(node.raw_name))
        current = node.parent
    return "/".join(reversed(names))


def _ancestors(document: Any, node: Any) -> Iterable[Any]:
    current = node
    while current is not None:
        yield current
        current = document.nodes.get(current.parent) if current.parent else None


def role_name_hints(document: Any) -> dict[str, list[str]]:
    """Layers whose name claims a control they do not declare (§3.2).

    Returned per role code, and only for layers that stand for a whole control --
    a group or a smart object.  A pixel, shape or text layer named ``btn_x`` is a
    *piece* of a button (``ButtonTxt``, ``ButtonBule``), and reporting every piece
    of every control made the note a wall of lines on the committed sample:
    29 findings where 7 said something.

    A role marker anywhere up the chain silences the hint: inside a ``#btn`` the
    children are not controls of their own, and the pipeline already collects
    their states.

    The name is read in the order the two languages rank: a v1 suffix (§5) first,
    because it is an explicit declaration and ``DropdownItem.tg`` says *toggle*
    even though the stem contains "dropdown"; then the word list.  A suffix whose
    type has no role marker (``.label``, ``.bg``) declared "not a control", so it
    is not a hint at all.
    """
    suffix_mode = load_rules().suffix_mode
    found: dict[str, list[str]] = {}
    for node in document.iter_nodes():
        if node.kind not in _CONTROL_KINDS:
            continue
        if any(
            step.markers.has(code)
            for step in _ancestors(document, node)
            for code in ROLE_MARKERS
        ):
            continue
        wanted = _declared_role(str(node.raw_name), suffix_mode)
        if wanted is None:
            continue
        found.setdefault(wanted, []).append(layer_path(document, node.uid))
    return found


def _declared_role(name: str, suffix_mode: Any) -> str | None:
    """The role a layer name claims, or None when it claims none."""
    match = suffix_mode.lookup(name)
    if match is not None:
        return _TYPE_ROLES.get(match.type)
    lowered = name.lower()
    return next(
        (
            code
            for code, words in ROLE_NAME_HINTS.items()
            if any(word in lowered for word in words)
        ),
        None,
    )


def _definition_name(name: str) -> str:
    """A layer name without its markers and without Photoshop's copy suffix."""
    base = markers.parse(name).base.strip()
    while True:
        stripped = _COPY_SUFFIX.sub("", base).strip()
        if stripped == base:
            return base
        base = stripped


def duplicate_component_names(document: Any) -> list[tuple[str, tuple[str, ...]]]:
    """Names carried by more than one smart-object definition (§2.4.1).

    Two layers with one name but two ``unique_id``s are two components that will
    not follow each other: editing one leaves the other showing the old artwork.
    Reuse is the same uid placed twice (§2.4.1), so a shared uid is never
    reported -- ``组 18``/``组 19`` are legitimate pairs in the sample.

    Only smart objects the exporter treats as components count.  Two pictures
    that happen to share a name have nothing to keep in sync, and ``按钮合集.psd``
    carries 330 single-placement pictures whose names would otherwise all pair
    up with their copies.
    """
    instances: dict[str, int] = {}
    for node in document.iter_nodes():
        if node.smart is not None:
            instances[node.smart.uid] = instances.get(node.smart.uid, 0) + 1

    groups: dict[str, dict[str, Any]] = {}
    for node in document.iter_nodes():
        if node.smart is None:
            continue
        is_component = build.smart_object_is_component(
            node, instances=instances, known_component_ids=()
        )
        group = groups.setdefault(_definition_name(str(node.raw_name)), {"uids": [], "component": False})
        if node.smart.uid not in group["uids"]:
            group["uids"].append(node.smart.uid)
        group["component"] = group["component"] or is_component

    return sorted(
        (name, tuple(sorted(group["uids"])))
        for name, group in groups.items()
        if len(group["uids"]) > 1 and group["component"]
    )


#: Kinds that can stand for a whole control.  A picture is a piece (§3.2).
_CONTROL_KINDS = frozenset({"group", "smartobject"})


# --- collecting -----------------------------------------------------------


def collect(path: Path, *, project_root: str | Path = ".") -> Report:
    """Run both checkers over *path* and return the report."""
    try:
        built = build.build(path, project_root=project_root)
    except Exception as exc:  # noqa: BLE001 - psd-tools raises unrelated types
        return Report(
            path,
            [Finding("PSD_UNREADABLE", ERROR, "", f"无法读取 PSD：{type(exc).__name__}: {exc}")],
        )

    document = built.documents[0]
    # Readable paths for the pipeline's uid-shaped ``where``; a finding about a
    # package name or a document key keeps its own wording.
    paths = {
        node.uid: layer_path(doc, node.uid)
        for doc in built.documents
        for node in doc.iter_nodes()
    }
    report = Report(path)
    if document.psd is not None:
        for issue in structure.check_layers(document.psd, path=path).issues:
            report.issues.append(Finding(issue.code, issue.severity, issue.where, issue.message))
    for item in built.diagnostics.items:
        where = paths.get(item.where, item.where)
        report.issues.append(Finding(item.code, item.severity, where, item.message))
    if document.psd is not None:
        for dropped in dropped_hidden(document.psd):
            report.notes.append(
                Finding("HIDDEN_LAYER_DROPPED", NOTE, dropped, "隐藏层不会进入产物")
            )
    for empty in missing_text_engine(document):
        report.notes.append(
            Finding("TEXT_ENGINE_MISSING", NOTE, empty, "文本层没有 text engine data，产物里是空文本")
        )
    for code, paths in sorted(role_name_hints(document).items()):
        # Layers, not paths: two copies of one name under one parent are two
        # layers at one location, and counting the deduplicated list would
        # disagree with the names the message lists.
        unique = list(dict.fromkeys(paths))
        report.notes.append(
            Finding(
                "ROLE_NAME_WITHOUT_MARKER",
                NOTE,
                "",
                f"{len(unique)} 处图层的名字暗示 #{code}，但该层与其祖先都没有角色标记；"
                f"产物里没有对应控件的语义（不收集状态）：{_where(unique)}",
            )
        )
    for name, uids in duplicate_component_names(document):
        report.notes.append(
            Finding(
                "DUPLICATE_COMPONENT_NAME",
                NOTE,
                "",
                f"`{name}` 有 {len(uids)} 份互不关联的定义：改一处不会同步另一处",
            )
        )
    return report


# --- rendering ------------------------------------------------------------


def _where(locations: Sequence[str], limit: int = 3) -> str:
    present = list(dict.fromkeys(location for location in locations if location))
    if not present:
        return ""
    shown = "、".join(present[:limit])
    return shown if len(present) <= limit else f"{shown} 等 {len(present)} 处"


def _render_text(report: Report, *, strict: bool) -> str:
    lines = ["PSD 规范报告（docs/psd-spec.md）", "", f"文件  {report.path}"]

    lines.append("")
    if report.issues:
        lines.append(f"规范问题（{len(report.issues)}）")
        for item in report.issues:
            where = f"  @ {item.where}" if item.where else ""
            lines.append(
                f"  {item.severity.upper():7s} {item.rule.section:8s} {item.code}{where}: {item.message}"
            )
    else:
        lines.append("规范问题：无")

    if report.notes:
        lines.append("")
        lines.append(f"提示（{len(report.notes)}，不阻断：规范的默认行为，以及名字与产物不一致的地方）")
        for item in report.notes:
            where = f"  @ {item.where}" if item.where else ""
            lines.append(f"  {item.rule.section:8s} {item.code}{where}: {item.message}")

    entries = report.adjustments()
    lines.append("")
    if entries:
        lines.append(f"需要调整的项目（{len(entries)}）")
        for index, entry in enumerate(entries, start=1):
            locations = _where([finding.where for finding in entry.findings])
            suffix = f"（{locations}）" if locations else ""
            sections = "/".join(entry.sections)
            lines.append(f"  {index}. {sections} {entry.fix}{suffix}")
    else:
        lines.append("需要调整的项目：无")

    errors, warnings = len(report.errors), len(report.warnings)
    verdict = "合规" if report.ok(strict=strict) else "不合规"
    blocked = "（--strict：警告视为失败）" if strict else ""
    lines.append("")
    lines.append(
        f"结论：{verdict} —— 错误 {errors}，警告 {warnings}，提示 {len(report.notes)}{blocked}"
    )
    return "\n".join(lines)


def _render_json(report: Report, *, strict: bool) -> str:
    entries = report.adjustments()
    payload = {
        "schema": SCHEMA,
        "spec": "docs/psd-spec.md",
        "path": str(report.path),
        "strict": strict,
        "ok": report.ok(strict=strict),
        "counts": {
            "errors": len(report.errors),
            "warnings": len(report.warnings),
            "issues": len(report.issues),
            "notes": len(report.notes),
        },
        "issues": [item.payload() for item in report.issues],
        "notes": [item.payload() for item in report.notes],
        "adjustments": [
            {
                "section": entry.section,
                "sections": list(entry.sections),
                "fix": entry.fix,
                "severity": entry.severity,
                "count": len(entry.findings),
                "codes": sorted({item.code for item in entry.findings}),
                "where": [item.where for item in entry.findings if item.where],
            }
            for entry in entries
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "检查一份 PSD 是否符合 docs/psd-spec.md，列出规范问题与需要调整的项目。"
        )
    )
    parser.add_argument("psd", metavar="PSD", help="要检查的 .psd/.psb 文件")
    parser.add_argument("--json", action="store_true", help="输出机器可读的 JSON")
    parser.add_argument(
        "--strict", action="store_true", help="警告也视为失败（退出码 1）"
    )
    parser.add_argument(
        "--project-root",
        default=".",
        metavar="dir",
        help="文档键相对的项目根（默认：当前目录）",
    )
    args = parser.parse_args(argv)

    path = Path(args.psd).expanduser()
    if not path.exists():
        print(f"错误：路径不存在：{args.psd}", file=sys.stderr)
        return 2
    if not path.is_file():
        print(f"错误：只接受单个 PSD/PSB 文件：{args.psd}", file=sys.stderr)
        return 2
    if path.suffix.lower() not in structure.PSD_SUFFIXES:
        print(f"错误：不是 PSD/PSB 文件：{args.psd}", file=sys.stderr)
        return 2

    report = collect(path, project_root=args.project_root)
    if args.json:
        print(_render_json(report, strict=args.strict))
    else:
        print(_render_text(report, strict=args.strict))
    return 0 if report.ok(strict=args.strict) else 1


if __name__ == "__main__":
    raise SystemExit(main())

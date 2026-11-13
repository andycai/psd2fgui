"""The semantic layer tree: what a layer is, not just where it sits (plan v2 §8.2).

The older ``parse.reader`` answers "what is here" for the three existing
backends and deliberately drops hidden layers.  The FGUI layer needs one thing
it cannot provide: hidden state layers (``@down``) are content, so they have to
survive the walk.  It also needs identity instead of traversal-order ids, and the
smart-object reference instead of a ``degraded`` marker.

This module therefore walks the document itself, keeping the same psd-tools
layer objects so pixels and text stay reachable for later stages.
"""

from __future__ import annotations

from collections.abc import Mapping, Iterable, Sequence, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from psd2ui.manifest import sha256_file
from psd_tools.api.layers import AdjustmentLayer

from psd2ui.parse import effects as effect_engine
from psd2ui.parse import text as text_engine
from psd2ui.uiir import diagnostics, flatten, identity, markers, screens, smartobjects
from psd2ui.uiir.screens import Screen, declares_packages

SCHEMA = "psd2ui.uiir/1"

#: Suffix of a state layer (``@up``); such a layer is content even when hidden.
STATE_MARKERS = markers.STATES


@dataclass
class UiNode:
    """One layer, with its stable identity and its parsed name."""

    uid: str
    layer_id: int
    raw_name: str
    name: str
    kind: str
    bbox: tuple[int, int, int, int]
    visible: bool
    opacity: int
    fill_opacity: int
    blend_mode: str
    parent: str | None
    children: list[str]
    markers: markers.Parsed
    depth: int
    fallback: bool = False
    text: dict[str, Any] | None = None
    shape: dict[str, Any] | None = None
    effects: list[str] = field(default_factory=list)
    smart: smartobjects.SmartObjectRef | None = None
    screen: str = ""
    #: The psd-tools layer is kept (and never serialised) so the render stage can
    #: read pixels without walking the document a second time.
    layer: Any = None

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "uid": self.uid,
            "layer_id": self.layer_id,
            "name": self.name,
            "kind": self.kind,
            "bbox": list(self.bbox),
            "visible": self.visible,
            "opacity": self.opacity,
            "fill_opacity": self.fill_opacity,
            "blend_mode": self.blend_mode,
            "parent": self.parent,
            "children": list(self.children),
            "depth": self.depth,
            "markers": self.markers.payload(),
            "screen": self.screen,
        }
        if self.fallback:
            record["identity_fallback"] = True
        if self.text is not None:
            record["text"] = dict(self.text)
        if self.shape is not None:
            record["shape"] = dict(self.shape)
        if self.effects:
            record["effects"] = list(self.effects)
        if self.smart is not None:
            record["smart_object"] = {
                "uid": self.smart.uid,
                "kind": self.smart.kind,
                "component": self.smart.component_id,
                "filename": self.smart.filename,
                "filetype": self.smart.filetype,
                "content_hash": self.smart.content_hash,
                "source_path": self.smart.source_path,
                "depth": self.smart.depth,
            }
        return record


@dataclass
class Document:
    """One parsed PSD: its tree, its screens, its audit and its smart objects."""

    doc_key: str
    path: Path
    source: str
    content_hash: str
    size: tuple[int, int]
    nodes: dict[str, UiNode]
    root: list[str]
    screens: list[Screen]
    layer_audit: identity.LayerIds
    skipped: list[str]
    definitions: list[smartobjects.Definition]
    links: list[smartobjects.SmartObjectRef]
    uids: dict[int, str]
    fallback: bool
    depth: int = 0
    #: Subtreees that must be rasterised whole because they carry adjustment or
    #: clipping layers.  Computed once, in :func:`read_document`, so the asset
    #: slice and the generator cannot disagree about which ones they are.
    flatten: tuple[Any, ...] = ()
    #: The psd-tools document itself, kept so the render stage can read the
    #: stored merged picture without opening the file a second time.  Never
    #: serialised: ``payload`` is a description, this is the source.
    psd: Any = None

    def iter_nodes(self) -> Iterator[UiNode]:
        for uid in self.root:
            yield from self._walk(uid)

    def _walk(self, uid: str) -> Iterator[UiNode]:
        node = self.nodes[uid]
        yield node
        for child in node.children:
            yield from self._walk(child)

    def node_for_layer(self, layer: Any) -> UiNode | None:
        uid = self.uids.get(id(layer))
        return self.nodes.get(uid) if uid else None

    def payload(self) -> dict[str, Any]:
        return {
            "doc_key": self.doc_key,
            "source": self.source,
            "sha256": self.content_hash,
            "size": list(self.size),
            "layer_ids": {
                "hit_rate": self.layer_audit.hit_rate,
                "missing": self.layer_audit.missing,
                "duplicates": sorted(self.layer_audit.duplicates),
                "fallback": self.fallback,
            },
            "root": list(self.root),
            "nodes": {uid: node.payload() for uid, node in sorted(self.nodes.items())},
        }


def _children(layer: Any) -> Iterable[Any]:
    """The layer's children, typed.

    psd-tools types a layer as a single class, so ``iter()`` on it does not
    type-check even though a group yields its children.  The caller has already
    established that this layer is a group (or the document), so the cast is
    stating that fact rather than suppressing it.
    """
    return cast(Iterable[Any], layer)


def _enabled_effects(layer: Any) -> list[str]:
    return [
        type(effect).__name__
        for effect in (layer.effects or ())
        if getattr(effect, "enabled", True)
    ]


def _is_kept(layer: Any, parsed: markers.Parsed) -> bool:
    """Whether a layer contributes content, even when it is hidden."""
    return bool(
        layer.visible
        or parsed.states
        or parsed.pages
        or parsed.has("keep")
        or parsed.has("screen")
        or parsed.has("lib")
        or parsed.has("comp")
    )


def _keep_flags(layers: Iterable[Any], parsed: dict[int, markers.Parsed]) -> dict[int, bool]:
    """Bottom-up: which layers must stay because they or a descendant is content."""
    keep: dict[int, bool] = {}

    def walk(layer: Any) -> bool:
        own = _is_kept(layer, parsed[id(layer)])
        if layer.is_group():
            # Not any(...): short-circuiting would leave later siblings without
            # a computed flag, and they would be skipped by mistake.
            child_flags = [walk(child) for child in layer]
            keep[id(layer)] = own or any(child_flags)
        else:
            keep[id(layer)] = own
        return keep[id(layer)]

    for layer in layers:
        walk(layer)
    return keep


def read_document(
    psd: Any,
    *,
    path: Path,
    project_root: Path,
    diags: diagnostics.Diagnostics,
    explicit_owners: dict[str, str] | None = None,
    names: Mapping[str, str] | None = None,
    depth: int = 0,
) -> Document:
    """Walk *psd* into the semantic tree and audit its identity (§8.3).

    Hidden layers are visited but only kept when they carry state, ``#keep``,
    ``#screen`` or ``#comp``, or contain such a layer -- otherwise a state layer
    hidden behind a collapsed group would vanish from the IR.
    """
    doc = identity.doc_key(path, project_root)
    content_hash = sha256_file(path)
    parsed: dict[int, markers.Parsed] = {}

    def parse_name(layer: Any) -> markers.Parsed:
        if id(layer) not in parsed:
            parsed[id(layer)] = markers.parse(layer.name)
        return parsed[id(layer)]

    for layer in psd.descendants():
        parse_name(layer)

    audit = identity.audit_layer_ids(
        (layer.name, layer.layer_id) for layer in psd.descendants()
    )
    fallback = audit.missing > 0
    if audit.missing == audit.total and audit.total > 0:
        diags.warning(
            "LAYER_ID_FALLBACK",
            f"文档没有任何图层 ID（{audit.total} 层），已全部改用结构路径兜底；"
            "建议用 Photoshop 重新存盘以补齐图层 ID",
            doc,
            layers=audit.total,
        )
    elif audit.missing:
        diags.error(
            "LAYER_ID_MISSING",
            f"{audit.missing}/{audit.total} 个图层缺少图层 ID，无法得到稳定身份；"
            "请用 Photoshop 重新存盘",
            doc,
            missing=audit.missing,
            total=audit.total,
        )
    if audit.duplicates:
        diags.error(
            "LAYER_ID_DUPLICATE",
            f"同一文档内图层 ID 重复：{sorted(audit.duplicates)}；请用 Photoshop 重新存盘",
            doc,
            ids=sorted(audit.duplicates),
        )

    keep = _keep_flags(iter(psd), parsed)
    nodes: dict[str, UiNode] = {}
    root: list[str] = []
    skipped: list[str] = []
    definitions: list[smartobjects.Definition] = []
    links: list[smartobjects.SmartObjectRef] = []
    adjustment_kinds: list[str] = []
    uid_of_layer: dict[int, str] = {}
    used: set[str] = set()

    def make_uid(layer: Any, ancestors: list[str], index: int) -> tuple[str, bool]:
        layer_id = layer.layer_id
        if layer_id >= 0:
            candidate = identity.layer_uid(doc, layer_id)
            used_fallback = False
        else:
            candidate = identity.fallback_uid(doc, ancestors, index)
            used_fallback = True
        if candidate in used:
            # Only reachable for a duplicate layer id (already an error) or a
            # fallback collision; disambiguate in document order instead of
            # letting two nodes share one uid.
            counter = 2
            while f"{candidate}#{counter}" in used:
                counter += 1
            candidate = f"{candidate}#{counter}"
        used.add(candidate)
        return candidate, used_fallback

    def walk(
        layers: Iterable[Any],
        parent: str | None,
        ancestors: list[str],
        in_library: bool = False,
    ) -> None:
        for index, layer in enumerate(layers):
            if not keep.get(id(layer), False):
                skipped.append(layer.name)
                continue
            name = parse_name(layer)
            uid, used_fallback = make_uid(layer, ancestors, index)
            uid_of_layer[id(layer)] = uid
            node = UiNode(
                uid=uid,
                layer_id=layer.layer_id,
                raw_name=layer.name,
                name=name.base or layer.name,
                kind=layer.kind,
                bbox=tuple(layer.bbox),
                visible=bool(layer.visible),
                opacity=int(layer.opacity),
                fill_opacity=int(getattr(layer, "fill_opacity", 255)),
                blend_mode=layer.blend_mode.name.lower(),
                parent=parent,
                children=[],
                markers=name,
                depth=depth,
                fallback=used_fallback,
                effects=_enabled_effects(layer),
                layer=layer,
            )
            if layer.kind == "type":
                node.text = text_engine.extract_layer(layer)
            elif layer.kind == "shape":
                node.shape = {"vector": True, "has_mask": bool(layer.has_vector_mask())}
            elif isinstance(layer, AdjustmentLayer):
                # Not an error and not a picture: an adjustment layer owns no
                # pixels, it changes what lies below it inside its group.  The
                # group is rasterised whole (see psd2ui.uiir.flatten), which is
                # where the effect is captured; exporting this layer on its own
                # produced a fully transparent image -- measured: 38 of 75
                # resources blank in psd/风系养成排行榜.psd.
                adjustment_kinds.append(str(layer.kind))

            # Styles psd-tools cannot draw are reported per layer, always -- not
            # only when a render was requested, because the picture every product
            # gets omits them whether or not anybody asked for a render.
            unpainted = effect_engine.lost(layer)
            if unpainted:
                diags.warning(
                    "EFFECT_NOT_PAINTED",
                    "图层样式无法绘制，产物中不含它："
                    + "、".join(unpainted)
                    + "；需要 Photoshop 才能还原",
                    uid,
                    styles=list(unpainted),
                )

            if name.unknown:
                retired = {
                    token: markers.RETIRED_CODES[token[1:].split("=")[0]]
                    for token in name.unknown
                    if token[1:].split("=")[0] in markers.RETIRED_CODES
                }
                advice = (
                    "；已改名："
                    + "、".join(f"{old} → #{new}" for old, new in sorted(retired.items()))
                    if retired
                    else ""
                )
                diags.warning(
                    "UNKNOWN_MARKER",
                    "无法识别的标记，已按普通名字处理："
                    + "、".join(name.unknown)
                    + advice,
                    uid,
                    tokens=name.unknown,
                    retired=retired,
                )
            if name.duplicates:
                diags.warning(
                    "MARKER_DUPLICATE",
                    "同一标记重复出现，已按第一个处理：" + "、".join(name.duplicates),
                    uid,
                )
            if markers.conflicts(name):
                diags.error(
                    "MARKER_CONFLICT",
                    "同一图层出现两个类型标记："
                    + "、".join(sorted(markers.type_family(name)))
                    + "；请只保留一个",
                    uid,
                )
            if name.has("screen") and name.has("lib"):
                diags.error(
                    "MARKER_CONFLICT",
                    "同一图层不能同时是界面包和组件库包：#screen 与 #lib 只能留一个",
                    uid,
                )
            if name.has("item") and not _owns_list_item(layer):
                # `#item` names a `#list`'s item template, so it only means
                # something on one of that group's direct children.  Reported
                # rather than ignored: the layer still exports as an ordinary
                # component, and a marker that silently does nothing leaves the
                # artist believing the list got a template.
                diags.error(
                    "LIST_ITEM_ORPHAN",
                    "#item 只能放在 #list 组的直接子层上；这个图层会按普通组件导出，"
                    "列表不会得到模板",
                    uid,
                )

            if layer.kind in {"smartobject"}:
                node.smart = smartobjects.read_smart_object(
                    layer,
                    source_dir=path.parent,
                    project_root=project_root,
                    depth=depth,
                    diags=diags,
                    where=uid,
                    in_library=in_library,
                )
                ref = node.smart
                if ref is not None:
                    links.append(ref)
                    if ref.kind in {smartobjects.EMBEDDED, smartobjects.EXTERNAL}:
                        definitions.append(
                            smartobjects.Definition(
                                uid=ref.uid,
                                doc_key=doc,
                                layer_uid=uid,
                                content_hash=ref.content_hash,
                                kind=ref.kind,
                                filetype=ref.filetype,
                                source_path=ref.source_path,
                            )
                        )

            nodes[uid] = node
            if parent is None:
                root.append(uid)
            else:
                nodes[parent].children.append(uid)

            if layer.is_group():
                walk(
                    _children(layer),
                    uid,
                    [*ancestors, identity.slug(node.name) or "group"],
                    # A `#lib` group makes everything below it a library
                    # component, which decides the component id (smartobjects).
                    in_library or name.has("lib"),
                )

    walk(_children(psd), None, [])

    # A project may state the name its products use; without one the file's own
    # stem is the name.  The override exists because renaming a PSD is not always
    # possible, and a Chinese stem cannot be a code identifier.
    package_name = (names or {}).get(doc) or path.stem
    _report_naming(
        doc, path.stem, package_name, diags, declared=declares_packages(psd)
    )

    screen_list = screens.identify(
        psd,
        doc_key=doc,
        file_stem=package_name,
        uid_of_layer=uid_of_layer,
        kept={key for key, value in keep.items() if value},
        where_of=lambda layer: uid_of_layer.get(id(layer), doc),
        diags=diags,
    )
    _assign_screens(screen_list, nodes, root, psd, uid_of_layer)

    try:
        source = path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        source = path.name
    flatten_records = tuple(flatten.plan_document(nodes=nodes, root=root))
    _report_flatten(flatten_records, diags, nodes, root, adjustment_kinds)
    _drop_temporary_findings(screen_list, nodes, diags)
    _warn_unscoped_content(screen_list, nodes, diags)

    return Document(
        doc_key=doc,
        path=path,
        source=source,
        content_hash=content_hash,
        size=tuple(psd.size),
        nodes=nodes,
        root=root,
        screens=screen_list,
        layer_audit=audit,
        skipped=skipped,
        definitions=definitions,
        links=links,
        uids=uid_of_layer,
        fallback=fallback,
        depth=depth,
        flatten=flatten_records,
        psd=psd,
    )


#: What a product name may be: one ASCII path segment that is also an identifier.
_IDENTIFIER_SAFE = __import__("re").compile(r"[A-Za-z0-9_-]+")


def _report_naming(
    doc_key: str,
    stem: str,
    package_name: str,
    diags: diagnostics.Diagnostics,
    *,
    declared: bool = False,
) -> None:
    """Say when a document's name cannot be a code identifier, and what to do.

    Three names exist for one document and only one of them can be written down
    here: the file stem the artist chose, the key the manifest records (a project
    relative path), and the name the products use.  What a reader needs to know is
    whether that last one is usable as an identifier, because a package name is
    also what code generation turns into a class name.

    *declared* says the document names its own packages with ``#screen`` /
    ``#lib``, and then the stem is not a product name at all: the markers are, and
    they are already identifiers.  The stem still reaches the manifest's `doc_key`,
    so the finding stays -- only the reason and the consequence change, because
    telling an artist the FGUI package inherits a name it demonstrably does not
    leave them editing the wrong thing.

    A warning rather than an error: the products build and open either way.  The
    consequence is specific and stated, along with the two ways to resolve it,
    because "invalid name" alone leaves nobody knowing what to change.
    """
    if _IDENTIFIER_SAFE.fullmatch(package_name):
        return
    hint = (
        f"改 PSD 文件名，或在 ui_project.json 的 names 里为 {doc_key!r} 指定 ASCII 名"
    )
    if package_name != stem:
        message = (
            f"ui_project.json 为 {doc_key!r} 指定的名字 {package_name!r} "
            f"不能作为代码标识符（只接受 ASCII 字母数字/_/-）。{hint}"
        )
    elif declared:
        message = (
            f"文档名 {stem!r} 不能作为代码标识符（只接受 ASCII 字母数字/_/-）；"
            f"FGUI 包名来自 `#screen` / `#lib` 组名、不受它影响，"
            f"但它会写进清单的 doc_key。{hint}"
        )
    else:
        message = (
            f"文档名 {stem!r} 不能作为代码标识符（只接受 ASCII 字母数字/_/-）；"
            f"FGUI 包名沿用它，代码生成将需要额外映射。{hint}"
        )
    diags.warning(
        "NAME_NOT_IDENTIFIER",
        message,
        doc_key,
        stem=stem,
        package=package_name,
    )


def _report_flatten(
    records: "Sequence[flatten.Flatten]",
    diags: diagnostics.Diagnostics,
    nodes: "dict[str, Any]",
    root: "list[str]",
    adjustment_kinds: "list[str]",
) -> None:
    """Record every flatten decision, including the ones it refuses to make.

    Three outcomes, deliberately different:

    * a group is rasterised whole -- a **warning**, because the trade is real: the
      group keeps its appearance (measured ΔRGB = 0 against "render the document
      with only this subtree visible"), but the decoration inside it is no longer
      separable in the product;
    * a group carries state artwork too -- an **error**, because flattening would
      merge the states into one picture and splitting the group would change the
      artist's structure.  Neither is done automatically;
    * an adjustment or clipping layer with **no group above it** -- an **error**,
      because its effect applies to everything below it in the document, so
      capturing it would mean flattening the whole screen.  The fix is a move, not
      a bake: put it in the group it belongs to.
    """
    allowed = [record for record in records if record.allowed]
    for record in records:
        if record.allowed:
            if not nodes[record.node_id].visible:
                # Nothing is baked for a hidden group: it hides its own content,
                # so its picture is empty and no picture is written.
                continue
            diags.warning(
                "BAKED_ADJUSTMENT",
                f"子树已整体烘焙为一张图：{record.reason}；"
                "产物中该区域不可再单独换图",
                record.node_id,
                adjustments=list(record.adjustments),
            )
        else:
            diags.error(
                "ADJUSTMENT_OVER_STATES",
                "调整层或裁剪蒙版与状态美术同组：展平会把状态合成一张图。"
                "请把状态层移出该组，或去掉该组的状态标记",
                record.node_id,
                states=list(record.over_states),
            )

    # A leaf with no group above it: its effect cannot be captured by baking any
    # subtree, because that subtree is the whole document.
    orphans = 0
    for uid, node in sorted(nodes.items()):
        if node.layer is None or flatten.requires_own_flatten(node) is None:
            continue
        if any(flatten.inside_nodes(nodes, record.node_id, uid) for record in allowed):
            continue
        orphans += 1
        diags.error(
            "EFFECT_UNSUPPORTED",
            f"{flatten.requires_own_flatten(node)}，且它上面没有可以整体烘焙的组。"
            "请把它放进它所影响的图层所在的组里",
            uid,
            kind=str(getattr(node.layer, "kind", "")),
        )
    # Only when nothing above named the problem: two messages for one defect make
    # a reader look for two defects.
    if not records and adjustment_kinds and not orphans:
        diags.error(
            "EFFECT_UNSUPPORTED",
            "文档含调整层（" + "、".join(sorted(set(adjustment_kinds))) + "），"
            "但它们所在的组没有被识别为可烘焙单元；请把调整层放进它所影响的图层组内",
            "",
            kinds=sorted(set(adjustment_kinds)),
        )


def _covered_by_packages(
    screen_list: Sequence[screens.Screen], nodes: dict[str, UiNode]
) -> set[str]:
    """Every uid a package owns, plus the package roots themselves."""
    covered = {item.layer_uid for item in screen_list}
    covered.update(uid for uid, node in nodes.items() if node.screen)
    covered.update(
        uid for uid, node in nodes.items() if markers.parse(node.name).is_package_root
    )
    return covered


def _is_marker_rung(screen_list: Sequence[screens.Screen]) -> bool:
    """Whether the packages come from markers, not from the canvas rung."""
    return bool(screen_list) and not any(
        item.source in {"canvas", "artboard"} for item in screen_list
    )


def _drop_temporary_findings(
    screen_list: Sequence[screens.Screen],
    nodes: dict[str, UiNode],
    diags: diagnostics.Diagnostics,
) -> None:
    """Temporary layers are ignored at export, so their findings are ignored too.

    Only a document whose packages all come from markers has temporary content:
    the canvas and artboard rungs claim the whole document.  A marked layer keeps
    its findings even when the marker itself is the defect (a marker on a pixel
    layer, a nested marker), because that is the layer the reader has to fix.
    """
    if not _is_marker_rung(screen_list):
        return
    covered = _covered_by_packages(screen_list, nodes)
    diags.drop_where(lambda where: where in nodes and where not in covered)


def _warn_unscoped_content(
    screen_list: Sequence[screens.Screen],
    nodes: dict[str, UiNode],
    diags: diagnostics.Diagnostics,
) -> None:
    """Report content the declared packages do not cover (§2.2.1b).

    Unmarked content is temporary by rule, so this stays a warning -- but a whole
    group left outside the packages is usually a structure mistake, and dropping
    it in silence is the part nobody notices (measured: a screen root and 86
    layers beside it, built as one 307-node screen with no finding at all).
    """
    if not _is_marker_rung(screen_list):
        return
    covered = _covered_by_packages(screen_list, nodes)
    outside = [node.name for uid, node in nodes.items() if uid not in covered]
    if not outside:
        return
    shown = "、".join(outside[:3])
    more = " 等" if len(outside) > 3 else ""
    diags.warning(
        "PACKAGE_CONTENT_IGNORED",
        f"文档声明了包，但有 {len(outside)} 个图层不在任何包内（{shown}{more}）；"
        "导出时会被忽略。要导出就把它们放进 #screen / #lib 组，是临时层就删掉",
        "",
        count=len(outside),
        layers=outside[:10],
    )


def _assign_screens(
    screen_list: list[screens.Screen],
    nodes: dict[str, UiNode],
    root: list[str],
    psd: Any,
    uid_of_layer: dict[int, str],
) -> None:
    for screen in screen_list:
        if screen.source == "canvas":
            members = root
        else:
            node = nodes.get(screen.layer_uid)
            members = node.children if node is not None else []
        for uid in members:
            _tag_screen(uid, nodes, screen.name)


def _tag_screen(uid: str, nodes: dict[str, UiNode], screen: str) -> None:
    node = nodes.get(uid)
    if node is None:
        return
    node.screen = screen
    for child in node.children:
        _tag_screen(child, nodes, screen)


def _owns_list_item(layer: Any) -> bool:
    """Whether *layer*'s parent is a group marked ``#list``.

    Read from the parent layer rather than from the parsed node table: this runs
    while the walk is still building that table.
    """
    parent = getattr(layer, "parent", None)
    if parent is None or not getattr(parent, "is_group", lambda: False)():
        return False
    return markers.parse(str(getattr(parent, "name", "") or "")).has("list")

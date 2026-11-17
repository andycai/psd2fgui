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

import contextlib
from collections.abc import Mapping, Iterable, Sequence, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from psd2ui.manifest import sha256_file
from psd_tools.api.layers import AdjustmentLayer

from psd2ui.parse import effects as effect_engine
from psd2ui.parse import text as text_engine
from psd2ui.uiir import (
    diagnostics,
    flatten,
    identity,
    markers,
    roles,
    screens,
    smartobjects,
)
from psd2ui.uiir.screens import Screen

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
    """Whether a layer contributes content, even when it is hidden.

    ``#comp`` used to be one of these conditions; it is a marker again, but it asks
    for a component rather than for content, so a hidden layer carrying only
    ``#comp`` still exports nothing.  The rest stand: a state layer is content the
    component needs, and ``#keep`` is the one way to say "hidden, but export it"
    -- menus and dialogs ship closable by default.
    """
    return bool(
        layer.visible
        or parsed.states
        or parsed.pages
        or parsed.has("keep")
        or parsed.has("screen")
        or parsed.has("lib")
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


def _report_unknown_markers(
    name: markers.Parsed, uid: str, diags: diagnostics.Diagnostics
) -> None:
    """Report tokens that look like markers but are not, and say why.

    A retired code needs no code to rename it to: a token that used to decide what
    a layer *was* has no replacement now that the document's place and the layer's
    content decide.  What the artist does need to know is that the token is inert.
    """
    retired = {
        token: markers.RETIRED_CODES[token[1:].split("=")[0]]
        for token in name.unknown
        if token[1:].split("=")[0] in markers.RETIRED_CODES
    }
    renames = [
        f"{old} → #{new}" if new else f"{old}（已取消）"
        for old, new in sorted(retired.items())
    ]
    diags.warning(
        "UNKNOWN_MARKER",
        "无法识别的标记，已按普通名字处理："
        + "、".join(name.unknown)
        + ("；已改名：" + "、".join(renames) if renames else ""),
        uid,
        tokens=name.unknown,
        retired=retired,
    )


def recorded_path(path: Path, project_root: Path) -> str:
    """How a report names *path*: project-relative inside, file name outside.

    A manifest must not carry an absolute path -- it would make the same document
    produce different bytes on two machines -- but the name still has to resolve
    back to the document from the working directory, so dropping the directories
    outright is not an option either.  A document outside the project root keeps
    only its file name: nothing inside the checkout can name it portably, and a
    run over a design directory elsewhere is still readable.
    """
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return path.name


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
    ``#screen`` or contain such a layer -- otherwise a state layer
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

    # The path says what the document is and which package it belongs to (§1);
    # everything below reads that one answer instead of re-deriving it.  Only the
    # part inside the project counts, so a project checked out under a directory
    # called ``library`` or ``screens`` cannot adopt documents it never placed.
    # A document outside the root keeps its absolute path: ``--project-root``
    # says where paths are recorded, not where the art lives, and the convention
    # still has to name a package for a PSD opened from elsewhere.
    relative = path.resolve()
    with contextlib.suppress(ValueError):
        relative = relative.relative_to(project_root.resolve())
    role = roles.role_of(relative)
    library_document = role is not None and role.kind == roles.LIBRARY
    # A kit's layers are identified by its *package*, not by its file: splitting
    # one kit into a "performance" file and a "hero" file for Photoshop's sake
    # must not change a single item id, or every scene reference and transition
    # in the editor breaks.  Moving a file to another package is a different
    # component, and a new id there is the correct behaviour.
    uid_doc = role.package if role is not None and library_document else doc

    def make_uid(layer: Any, ancestors: list[str], index: int) -> tuple[str, bool]:
        layer_id = layer.layer_id
        if layer_id >= 0:
            candidate = identity.layer_uid(uid_doc, layer_id)
            used_fallback = False
        else:
            # The fallback uid is structural, so two files of one package with
            # the same shape would produce the same one.  It keeps the document
            # key, and a document without `lyid` is reported anyway.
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
                _report_unknown_markers(name, uid, diags)
            if name.duplicates:
                diags.warning(
                    "MARKER_DUPLICATE",
                    "同一标记重复出现，已按第一个处理：" + "、".join(name.duplicates),
                    uid,
                )
            if markers.conflicts(name):
                families = set(markers.type_family(name))
                if "comp" in name.markers and "group" in name.markers:
                    # `#comp` is deliberately outside the type family -- a role
                    # marker already makes a group a component -- so naming only
                    # the family would report "group" alone and leave the artist
                    # guessing which other marker disagreed.
                    families.add("comp")
                diags.error(
                    "MARKER_CONFLICT",
                    "同一图层出现两个类型标记："
                    + "、".join("#" + code for code in sorted(families))
                    + "；请只保留一个",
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
            if name.has("comp") and not _is_group_layer(layer):
                # `#comp` makes a *group* one component.  On a smart object it
                # would read as "this one file is a component", which is the
                # reading that produced 330 empty descriptions for unmarked
                # copies (2.4.9) -- a smart object's component comes from a role
                # marker, a shared uid or the library index, never from `#comp`.
                diags.error(
                    "COMP_ORPHAN",
                    "#comp 只能放在组上，它让这个组成为一个组件；智能对象按角色标记、"
                    "共享 uid 或库索引成为组件（见 2.4.9），这个图层会按原样导出",
                    uid,
                )
            if name.has("group") and not _is_group_layer(layer):
                # `#group` asks the writer to keep a grouping layer in the
                # product.  A layer that is not a grouping layer has nothing to
                # keep: the marker would read as "leave this one alone" and the
                # artist would believe the block became movable.
                diags.error(
                    "GROUP_ORPHAN",
                    "#group 只能放在组上，它让这个组以高级组的形式保留在产物里；"
                    "这个图层不分组，会按原样导出",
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
                    # A library document makes everything in it a library
                    # component, which decides the component id (smartobjects).
                    in_library or library_document,
                )

    walk(_children(psd), None, [])

    _report_naming(doc, path.stem, role.package if role else path.stem, diags)

    screen_list = screens.identify(
        psd, role=role, doc_key=doc, uid_doc=uid_doc, diags=diags
    )
    _assign_screens(screen_list, nodes, root)

    source = recorded_path(path, project_root)
    flatten_records = tuple(flatten.plan_document(nodes=nodes, root=root))
    _report_flatten(flatten_records, diags, nodes, root, adjustment_kinds)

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
) -> None:
    """Say when a document's name cannot be a code identifier, and what to do.

    Three names exist for one document and only one of them can be written down
    here: the file stem the artist chose, the key the manifest records (a project
    relative path), and the name the products use.  What a reader needs to know is
    whether that last one is usable as an identifier, because a package name is
    also what code generation turns into a class name.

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
    else:
        message = (
            f"文档名 {stem!r} 不能作为代码标识符（只接受 ASCII 字母数字/_/-）；"
            f"FGUI 包名沿用它，生成的 C# 类名会退回 `Package<hash>`，常量表也跟着不可读。{hint}"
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


def _assign_screens(
    screen_list: list[screens.Screen],
    nodes: dict[str, UiNode],
    root: list[str],
) -> None:
    """Tag every node with the package it belongs to.

    One document is one package, so every node of the document carries its name;
    there is no "outside a package" left to tag with nothing.
    """
    for screen in screen_list:
        for uid in root:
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


def _is_group_layer(layer: Any) -> bool:
    """Whether *layer* is a group, read the same way as :func:`_owns_list_item`."""
    return bool(getattr(layer, "is_group", lambda: False)())

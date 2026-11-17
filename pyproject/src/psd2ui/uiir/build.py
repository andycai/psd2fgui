"""The P0 pipeline: preflight, semantic tree, link graph, UI IR, check report.

Order matters and is the plan's §8.1 order minus the stages that belong to later
phases.  The build always writes its artifacts, even when diagnostics block: a
blocked run is exactly when a human wants to open ``diagnostics.json`` and see
which layer is at fault.  The exit code, not the presence of a file, says whether
the run is acceptable.
"""

from __future__ import annotations

import contextlib
import json
from collections import Counter
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psd_tools import PSDImage

from psd2ui import __version__, library, manifest
from psd2ui.ir import serialize
from psd2ui.uiir import config as project_config
from psd2ui.uiir import diagnostics, flatten, identity, roles, screens, smartobjects

IR_SCHEMA = "psd2ui.uiir/1"
IR_NAME = "uiir.json"
DIAGNOSTICS_NAME = "diagnostics.json"
MANIFEST_SCHEMA = "psd2ui.uiir-manifest/1"
MANIFEST_NAME = "manifest.json"
RENDER_DIRNAME = "render"

COMPONENT_PREFIX = "c_"
ELEMENT_PREFIX = "e_"
REFERENCE_PREFIX = "r_"

#: Marker codes that change an element's semantic role without naming it.
ROLE_MARKERS = ("btn", "toggle", "list", "scroll", "input", "combo", "slider", "loader", "movie")

#: The marker that names the slot an element fills on its owning component.
SLOT_MARKER = "slot"

_GROUP_KINDS = frozenset({"group", "artboard"})


@dataclass
class Built:
    """The whole P0 result, ready to serialise."""

    payload: dict[str, Any]
    diagnostics: diagnostics.Diagnostics
    documents: list[Any] = field(default_factory=list)
    #: The documents the run was asked for.  A package authored as several files
    #: has more than one; everything else in ``documents`` was read because one
    #: of these pointed at it.
    roots: list[Any] = field(default_factory=list)
    packages: dict[str, screens.Package] = field(default_factory=dict)
    owners: dict[str, str] = field(default_factory=dict)
    project_root: Path = Path(".")
    renames: list[dict[str, str]] = field(default_factory=list)
    backend: str = "psd_tools"
    #: Set by a gate that is not a per-layer diagnostic (baseline A).  It blocks
    #: the run and stays visible as its own field instead of masquerading as an
    #: error code the diagnostic vocabulary does not contain.
    blocked: bool = False

    @property
    def ok(self) -> bool:
        return not self.diagnostics.has_errors and not self.blocked


def build(
    psd_path: str | Path,
    *,
    project_root: str | Path,
    project_file: str | Path | None = None,
    previous_manifest: Mapping[str, Any] | None = None,
    backend: str = "psd_tools",
    library_index: Any = None,
) -> Built:
    """Run every P0 step and return the IR, the diagnostics and the graph.

    *psd_path* names a package: one file, or the directory that authors it.  A
    file whose directory is the package (``screens/Shop/ShopMain.psd``) reads its
    siblings too, so naming any one file of a package builds the package; a file
    that is its own package (``screens/Setting.psd``) reads only itself.

    *library_index* is the scanned component library (:mod:`psd2ui.library`).
    When given, a component id the library knows is owned by the library's
    package and is resolved by id rather than by uuid, so two screens carrying
    embedded copies of the same component become one component instead of two.
    """
    root = Path(project_root).resolve()
    sources = roles.package_paths(psd_path, project_root=root)
    settings = project_config.load(project_file, project_root=root)
    diags = diagnostics.Diagnostics()

    roots = [
        read_document(
            source,
            project_root=root,
            settings=settings,
            diags=diags,
            depth=0,
        )
        for source in sources
    ]
    linked: list[Any] = []
    library_docs: list[Any] = []
    for document in roots:
        for link in scan_links(
            document, project_root=root, settings=settings, diags=diags
        ):
            if all(link.doc_key != seen.doc_key for seen in linked):
                linked.append(link)
        # Read once per package: a kit pulled in by one screen is a kit for the
        # whole package, and the second screen must not read it again.
        for library_doc in pull_library_documents(
            document,
            library_index,
            project_root=root,
            settings=settings,
            diags=diags,
            already=[*roots, *linked, *library_docs],
        ):
            library_docs.append(library_doc)
    documents = [*roots, *linked, *library_docs]
    # A copied object and its kit original become one uid before anything reads
    # a uid: ownership, the definition key and the instance's reference are all
    # written in terms of one.
    resolved = resolve_copies(documents, library_docs, diags)
    report_uid_conflicts(documents, diags)

    owners, component_packages = ownership(
        documents, settings, diags, library_index=library_index
    )
    report_library_state(documents, library_index, diags)
    # Every library package the run can see, not only the external kits: a run
    # that includes a kit document has to recognise a copy of one of its
    # components wherever the copy sits.
    group_components = library_group_components(documents)
    copies: dict[str, GroupCopy] = {}
    for document in roots:
        copies.update(library_copies(document, group_components, diags))
    packages = package_graph(
        documents,
        roots=roots,
        owner_packages=component_packages,
        diags=diags,
        # Only the packages a copy actually points at: a kit that was read and
        # then matched nothing (a diverged copy, an ambiguous one) is not part of
        # the product -- emitting it would leave a library nobody references.
        extra_library_packages={copy.definition.package for copy in copies.values()},
        group_copies=copies,
    )

    doc_keys = identity.DocKeys()
    for document in documents:
        migrated = doc_keys.register(
            document.doc_key,
            document.source,
            document.content_hash,
            previous_manifest,
        )
        if migrated != document.doc_key:
            diags.warning(
                "DOC_RENAMED",
                f"PSD 文件已改名：{migrated} -> {document.doc_key}，引用按内容哈希迁移",
                document.doc_key,
                **{"from": migrated, "to": document.doc_key},
            )
    # The migration record is the manifest's, not a second summary of it.
    renames = list(doc_keys.renames)
    report_owner_moves(owners, previous_manifest, diags)

    payload = ir_payload(
        documents,
        settings,
        packages,
        owners,
        component_packages,
        diags,
        backend=backend,
        library_index=library_index,
        library_documents=library_docs,
        resolved=resolved,
        group_copies=copies,
        roots=roots,
    )
    return Built(
        payload=payload,
        diagnostics=diags,
        documents=documents,
        roots=roots,
        packages=packages,
        owners=owners,
        renames=renames,
        backend=backend,
        project_root=root,
    )


def read_document(
    path: Path,
    *,
    project_root: Path,
    settings: project_config.ProjectConfig,
    diags: diagnostics.Diagnostics,
    depth: int,
) -> Any:
    """Open *path* and walk it into the semantic tree."""
    from psd2ui.uiir import document as document_module

    try:
        psd = PSDImage.open(path)
    except OSError as error:
        # Portable in the message: it lands in diagnostics.json, a committed
        # artifact that must not carry this machine's absolute paths.
        try:
            shown = path.resolve().relative_to(project_root).as_posix()
        except ValueError:
            shown = path.name
        raise ValueError(f"{shown}: 无法打开 PSD（{error}）") from error
    return document_module.read_document(
        psd,
        path=path,
        project_root=project_root,
        diags=diags,
        explicit_owners=settings.owners,
        names=settings.names,
        depth=depth,
    )


def scan_links(
    root_document: Any,
    *,
    project_root: Path,
    settings: project_config.ProjectConfig,
    diags: diagnostics.Diagnostics,
) -> list[Any]:
    """Follow linked smart objects to their sources, bounded by depth and cycle.

    The root document is scanned by :func:`build`; this walks the *linked*
    documents so ownership can see a uid defined in two files and so a cycle is
    reported instead of recursing forever.
    """
    result: list[Any] = []
    queue: list[tuple[Any, tuple[str, ...]]] = [(root_document, ())]
    seen_paths = {root_document.path.resolve()}
    while queue:
        document, trail = queue.pop(0)
        for link in document.links:
            if link.kind != smartobjects.EXTERNAL or not link.source_path:
                continue
            target = (project_root / link.source_path).resolve()
            if not target.is_relative_to(project_root):
                # relPath is already sandboxed by psd-tools; this keeps the
                # second read on the same side of the boundary.
                diags.error(
                    "LINK_MISSING",
                    f"链接路径越出项目根：{link.source_path}",
                    link.uid,
                    path=link.source_path,
                )
                continue
            ancestor_paths = {Path(item).resolve() for item in trail}
            if target == document.path.resolve():
                diags.error(
                    "LINK_CYCLE",
                    f"链接指向自己：{link.source_path}",
                    link.uid,
                    path=link.source_path,
                )
                continue
            if target in ancestor_paths:
                diags.error(
                    "LINK_CYCLE",
                    "链接文档成环：" + " -> ".join([*trail, str(target)]),
                    link.uid,
                    path=link.source_path,
                )
                continue
            if link.depth + 1 > smartobjects.MAX_DEPTH:
                diags.error(
                    "LINK_DEPTH",
                    f"智能对象嵌套超过 {smartobjects.MAX_DEPTH} 层",
                    link.uid,
                    path=link.source_path,
                )
                continue
            if target in seen_paths:
                continue
            seen_paths.add(target)
            if not target.exists():
                diags.error(
                    "LINK_MISSING",
                    f"链接源不存在：{link.source_path}",
                    link.uid,
                    path=link.source_path,
                )
                continue
            try:
                linked = read_document(
                    target,
                    project_root=project_root,
                    settings=settings,
                    diags=diags,
                    depth=link.depth + 1,
                )
            except ValueError as error:
                diags.error(
                    "SO_UNREADABLE",
                    f"链接的 PSD 无法打开：{error}",
                    link.uid,
                    path=link.source_path,
                )
                continue
            result.append(linked)
            queue.append((linked, (*trail, str(document.path.resolve()))))
    return result


def _entry_for(node: Any, by_hash: Mapping[str, Any], by_id: Mapping[str, Any]) -> Any:
    """The library component a placed object stands for, or None.

    Two keys, in the order their reliability was measured.  The payload hash is
    first: a copy keeps the bytes exactly and gets a new uuid, so the hash is the
    only thing the screen and the kit agree on.  The file name is second: it
    covers a component placed as a linked file, which is the older path, and it
    covers an object whose payload could not be read.
    """
    if node.smart is None:
        return None
    entry = by_hash.get(node.smart.content_hash or "")
    if entry is not None:
        return entry
    component = node.smart.component_id
    return by_id.get(component) if component else None


def pull_library_documents(
    root_document: Any,
    index: Any,
    *,
    project_root: Path,
    settings: project_config.ProjectConfig,
    diags: diagnostics.Diagnostics,
    already: Iterable[Any] = (),
) -> list[Any]:
    """Read the kit documents whose components this screen copied.

    A screen that copies a component out of a kit holds a smart object with a
    *new* uuid (Photoshop assigns one on cross-document copy: measured) and a
    byte-identical payload.  Following that hash back to the kit is what lets the
    run emit the kit's package in the same pass, which is what a cross-package
    reference needs: one package cannot describe another package's component.

    The kit is found through the index's recorded file, not through the link path:
    a copy is not a link, and the artist placed one on purpose.
    """
    if index is None:
        return []
    by_hash = index.by_content_hash()
    by_shape = index.by_shape()
    by_id = index.components
    wanted: dict[str, str] = {}
    for node in root_document.nodes.values():
        entry = _entry_for(node, by_hash, by_id)
        if entry is None and node.kind in _GROUP_KINDS and node.layer is not None:
            # A group copy is recognised by its content, which is what a paste
            # preserves (its uid is reassigned).  The structure is tried too,
            # because a copy whose caption or colour was edited no longer hashes
            # as the kit's component -- and the kit would then never be read, so
            # the difference could not be reported as what it is.
            with contextlib.suppress(Exception):
                entry = by_hash.get(library.group_fingerprint(node.layer))
                if entry is None:
                    for candidate in by_shape.get(library.group_shape(node.layer), ()):
                        wanted.setdefault(candidate.file, candidate.id)
        if entry is not None and entry.file:
            wanted.setdefault(entry.file, entry.id)
    if not wanted:
        return []

    seen = {document.path.resolve() for document in already}
    result: list[Any] = []
    for relative in sorted(wanted):
        target = Path(relative)
        target = target if target.is_absolute() else project_root / target
        target = target.resolve()
        if target in seen or not target.is_file():
            if not target.is_file():
                diags.warning(
                    "LIB_UNKNOWN_COMPONENT",
                    f"库索引记录的组件文件不存在：{relative}；"
                    "该组件无法进入本次产物，请重新运行 psd2ui library",
                    relative,
                )
            continue
        seen.add(target)
        try:
            result.append(
                read_document(
                    target,
                    project_root=project_root,
                    settings=settings,
                    diags=diags,
                    depth=0,
                )
            )
        except ValueError as error:
            diags.error("SO_UNREADABLE", f"库文件无法打开：{error}", relative)
    return result


@dataclass(frozen=True)
class GroupComponent:
    """One kit component drawn as a group, and what a copy of it is matched by.

    *uid* is the definition's node uid inside the kit document; *layer* is the
    psd-tools group itself, kept so a copy that matches only structurally can be
    compared to it.  The caption a designer typed lives in the pixels, and only
    two layers side by side can say whether the difference is a caption or
    artwork.
    """

    package: str
    uid: str
    component_id: str
    states: tuple[str, ...]
    slots: tuple[str, ...]
    layer: Any = field(compare=False, repr=False)


@dataclass(frozen=True)
class GroupCopy:
    """Which kit definition a group in the screen is, and how it was recognised."""

    definition: GroupComponent
    kind: str
    overrides: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GroupComponents:
    """Every group component the run can see, indexed both ways a copy is matched.

    *by_fingerprint* answers "the same content"; *by_shape* answers "the same
    structure", which is a candidate list because two components of one size and
    one tree (the same button in two colours) have one shape between them.
    """

    members: tuple[GroupComponent, ...] = ()
    by_fingerprint: Mapping[str, GroupComponent] = field(default_factory=dict)
    by_shape: Mapping[str, tuple[GroupComponent, ...]] = field(default_factory=dict)

    def packages(self) -> set[str]:
        return {member.package for member in self.members}


def library_copies(
    document: Any,
    components: GroupComponents,
    diags: diagnostics.Diagnostics,
) -> dict[str, GroupCopy]:
    """Which nodes of *document* are copies of a kit's group component.

    Three ways a group in a screen relates to a kit component, all decided from
    content -- a name never makes anything a copy:

    * the content is the same -- :func:`library.group_fingerprint` hits, so the
      group becomes an instance with nothing to override;
    * only captions differ -- :func:`library.group_shape` hits and
      :func:`library.text_differences` names every change as a slot, so the group
      becomes an instance that carries those captions;
    * anything else -- the group stays the screen's own structure.  A structural
      hit whose difference is artwork is reported as ``LIB_COPY_DIVERGED`` rather
      than silently replaced by the kit's artwork: drawing the kit's colours over
      the artist's edit would be a wrong product, not a simplification.

    Computed once per run and passed to both the package graph (a copy creates a
    dependency) and the IR (a copy becomes a reference).  Doing it twice would
    hash every group twice and, worse, let the two answers drift.
    """
    if not components.members:
        return {}
    # A node that is itself a definition of this document is a component, not a
    # copy of one: a kit holding two byte-identical buttons means two components
    # (the artist may be about to make them differ), and reading the second as an
    # instance of the first would silently delete one from the product.
    definitions = {member.uid for member in components.members}
    own = {uid for uid in document.uids.values() if uid in definitions}
    found: dict[str, GroupCopy] = {}
    for node in document.nodes.values():
        if node.kind not in _GROUP_KINDS or node.layer is None:
            continue
        if node.uid in own:
            continue
        with contextlib.suppress(Exception):
            match = _match_copy(node, components, diags)
            if match is not None:
                found[node.uid] = match
    return found


def _match_copy(
    node: Any, components: GroupComponents, diags: diagnostics.Diagnostics
) -> GroupCopy | None:
    """The kit component *node* is a copy of, or None when it is its own group."""
    exact = components.by_fingerprint.get(library.group_fingerprint(node.layer))
    if exact is not None and exact.uid != node.uid:
        # The definition itself matches its own fingerprint; only a *different*
        # node is a copy of it.
        return GroupCopy(exact, library.COPY_IDENTICAL)

    candidates = [
        entry
        for entry in components.by_shape.get(library.group_shape(node.layer), ())
        if entry.uid != node.uid
    ]
    if len(candidates) > 1:
        # Two kit components with one shape (the same button in two colours)
        # cannot be told apart by structure.  The name is a hint and nothing
        # more: it breaks the tie, it never creates an identity.
        candidates = [entry for entry in candidates if entry.component_id == node.name] or candidates
    if len(candidates) > 1:
        diags.warning(
            "LIB_AMBIGUOUS",
            "与库里某个组件的结构完全一致，但库里有多个这样的组件（"
            + "、".join(f"{entry.component_id}@{entry.package}" for entry in candidates)
            + "），无法判断是哪一个；这一处按本地组处理。把库组件做成结构可区分即可消掉这条",
            node.uid,
            candidates=[f"{entry.package}/{entry.component_id}" for entry in candidates],
        )
        return None
    if not candidates:
        return None
    definition = candidates[0]
    overrides = library.text_differences(node.layer, definition.layer)
    if not overrides:
        # None means the difference is a picture or a style -- not a caption.  An
        # empty dict means every layer compared equal, so the content that did
        # differ is not something the diff could read.  Both are "do not silently
        # draw the kit's artwork over this one": an unexplained difference is not
        # a caption override.
        reason = (
            "但差异不只是文字，无法用覆盖表达"
            if overrides is None
            else "但差异读不出来（图层像素或文字记录缺失），无法确认是可以覆盖的文字"
        )
        diags.warning(
            "LIB_COPY_DIVERGED",
            f"与库组件 {definition.component_id}（{definition.package}）结构一致，"
            f"{reason}；这一处按本地组处理。改回库里的美术，或把改动提回库里",
            node.uid,
            component=f"{definition.package}/{definition.component_id}",
        )
        return None
    return GroupCopy(definition, library.COPY_TEXT, overrides)


def _scope_subtree_roots(document: Any, scope: Any) -> list[str]:
    """The top nodes of the package *scope* covers.

    A package used to be a group, so its content started at the group's children.
    A package the document's path names has no group: the whole canvas is the
    package, and its content starts at the top-level layers.
    """
    return list(document.root)


def _scope_children(document: Any, scope: Any) -> list[str]:
    """The nodes a package scope holds, with the kit container rule applied.

    :func:`psd2ui.library.container_children` is the rule; the accesses are the
    node table's, because the exporter walks IR nodes where the index walks PSD
    layers.
    """
    roots = _scope_subtree_roots(document, scope)
    inside = library.container_children(
        roots,
        # Groups only: a smart object inside a kit is a component through its own
        # path (``_define_library_smart_object``), and letting it into this rule
        # would make a wrapper of one group plus one smart object a container.
        is_component=lambda uid: document.nodes[uid].kind in _GROUP_KINDS,
        children=lambda uid: list(document.nodes[uid].children),
    )
    return roots if inside is None else inside


def _descendants(document: Any, uid: str) -> set[str]:
    """Every node below *uid*, the node itself excluded."""
    found: set[str] = set()
    stack = list(document.nodes[uid].children)
    while stack:
        child = stack.pop()
        if child in found:
            continue
        found.add(child)
        node = document.nodes.get(child)
        if node is not None:
            stack.extend(node.children)
    return found


def library_group_components(
    documents: Sequence[Any],
) -> GroupComponents:
    """The group components every library package in *documents* declares.

    A group copy keeps its own uid, so unlike a smart object it cannot be made to
    share the kit's identity by rewriting it.  What the two documents do share is
    the digest :func:`library.group_fingerprint` computes for the same content and
    :func:`library.group_shape` for the same structure, so those are the keys.

    Both an external kit and a library document in the run are read: package
    identity is the document's path (the same rule :func:`definition_packages`
    applies).  Reading only the pulled-in kits left a run that includes a kit's
    own document drawing a duplicate under the screen's package, with the library
    emitted and nothing pointing at it.
    """
    members: list[GroupComponent] = []
    for document in documents:
        for scope in document.screens:
            if scope.kind != screens.LIBRARY_PACKAGE:
                continue
            for child_uid in _scope_children(document, scope):
                child = document.nodes.get(child_uid)
                if child is None or child.kind not in _GROUP_KINDS or child.layer is None:
                    continue
                with contextlib.suppress(Exception):
                    states, slots = library.declarations(child.layer)
                    members.append(
                        GroupComponent(
                            package=scope.package,
                            uid=child.uid,
                            component_id=child.name,
                            states=states,
                            slots=slots,
                            layer=child.layer,
                        )
                    )
    by_fingerprint: dict[str, GroupComponent] = {}
    by_shape: dict[str, list[GroupComponent]] = {}
    for member in members:
        with contextlib.suppress(Exception):
            by_fingerprint.setdefault(library.group_fingerprint(member.layer), member)
            by_shape.setdefault(library.group_shape(member.layer), []).append(member)
    return GroupComponents(
        members=tuple(members),
        by_fingerprint=by_fingerprint,
        by_shape={key: tuple(value) for key, value in by_shape.items()},
    )


def report_uid_conflicts(
    documents: Sequence[Any], diags: diagnostics.Diagnostics
) -> None:
    """Two files of one kit must not hand out the same layer id.

    A kit's layer uid is ``<package>:layer:<id>`` (§4), so splitting one kit
    across files keeps every id it hands out -- and makes the id the *package's*
    rather than the file's.  Two files of one package that both carry layer 7
    would then claim one component, and neither file is wrong on its own, so
    nothing local can notice.  Reported instead of renumbered: the fix is a
    person changing one file's `lyid` (or moving that file into its own package),
    not a suffix that drifts with file order.
    """
    owners: dict[str, list[Any]] = {}
    for document in documents:
        for uid in document.uids.values():
            owners.setdefault(uid, []).append(document)
    for uid, claimants in sorted(owners.items()):
        if len(claimants) < 2:
            continue
        sources = "、".join(claimant.source for claimant in claimants)
        diags.error(
            "LAYER_ID_ACROSS_FILES",
            f"图层 id 冲突：{uid} 同时由 {sources} 定义；同一包内的图层 id 必须唯一，"
            "改掉其中一个文件的 lyid，或把它放进另一个包",
            claimants[0].doc_key,
        )


def resolve_copies(
    documents: Sequence[Any],
    library_documents: Sequence[Any],
    diags: diagnostics.Diagnostics,
) -> list[dict[str, str]]:
    """Make a copy and its kit original one component, keyed by payload hash.

    Rewriting the copied object's uid is the whole mechanism: every later step
    (ownership, the definition key, the instance's reference) is written in terms
    of a uid, so making the two documents share one is what turns a duplication
    into a reference.  The kit's own uid wins, because that is the definition the
    library package is generated from.

    Returns the rewrites, so the report can say how many placements were resolved
    rather than a reader having to diff two runs.
    """
    canonical: dict[str, tuple[str, str]] = {}
    for document in library_documents:
        inside: dict[str, str] = {}
        for scope in document.screens:
            if scope.kind != screens.LIBRARY_PACKAGE:
                continue
            for root_uid in _scope_subtree_roots(document, scope):
                _mark_subtree(document, root_uid, scope.package, inside)
        for node in document.nodes.values():
            if node.smart is None or not node.smart.content_hash:
                continue
            package = inside.get(node.uid)
            if package is None:
                continue
            canonical.setdefault(node.smart.content_hash, (node.smart.uid, package))
    if not canonical:
        return []

    rewrites: list[dict[str, str]] = []
    for document in documents:
        by_uid: dict[str, str] = {}
        for node in document.nodes.values():
            if node.smart is None or not node.smart.content_hash:
                continue
            hit = canonical.get(node.smart.content_hash)
            if hit is None:
                continue
            uid, _package = hit
            if node.smart.uid == uid:
                continue
            by_uid[node.smart.uid] = uid
            rewrites.append(
                {
                    "document": document.doc_key,
                    "node": node.uid,
                    "from": node.smart.uid,
                    "to": uid,
                }
            )
            node.smart.uid = uid
        for definition in document.definitions:
            replacement = by_uid.get(definition.uid)
            if replacement is not None:
                definition.uid = replacement
    return rewrites


def _mark_subtree(document: Any, uid: str, package: str, inside: dict[str, str]) -> None:
    """Record every layer under *uid* as belonging to *package*."""
    node = document.nodes.get(uid)
    if node is None:
        return
    inside[uid] = package
    for child in node.children:
        _mark_subtree(document, child, package, inside)


def definition_packages(documents: list[Any]) -> dict[str, str]:
    """The library package each definition lives in, by component uid.

    Package identity is the document's path, not the definition's position: a
    definition in a library document belongs to that document's package.  A
    definition in a screen document has no library package here and is owned by
    the screen that uses it (see :func:`component_definition_packages`).
    """
    result: dict[str, str] = {}
    for document in documents:
        inside: dict[str, str] = {}
        for scope in document.screens:
            if scope.kind != screens.LIBRARY_PACKAGE:
                continue
            for root_uid in _scope_subtree_roots(document, scope):
                _mark_subtree(document, root_uid, scope.package, inside)
        for definition in document.definitions:
            package = inside.get(definition.layer_uid)
            if package:
                result.setdefault(definition.uid, package)
    return result


def report_library_state(
    documents: list[Any], index: Any, diags: diagnostics.Diagnostics
) -> None:
    """Report how each screen's copy of a component relates to the library.

    Two findings, both non-blocking, and both about the PSD rather than the
    product: the build renders the library's definition either way, so a screen
    whose copy is stale still produces the right picture.  What is wrong is the
    source file, and only a human can decide which screen to re-place.

    The staleness test compares screens against *each other* rather than against
    the library, and that is deliberate.  A placed link stores the whole linked
    file's raster: placing the exported component gives a component-sized raster,
    but placing a kit gives a canvas-sized one (measured: a 120x40 component
    placed from a 200x100 kit arrives as 200x100).  Comparing a screen's payload
    hash with the library's component hash would therefore report every screen
    that placed a kit, which is noise, not a defect.  Two copies of the same
    component must be identical, so comparing them to each other has no false
    positives and catches the symptom that matters: one copy updated, another not.
    """
    if index is None:
        return
    _, divergent = library_owners(documents, index)
    for component, nodes in sorted(divergent.items()):
        screens = sorted({f"{node.screen}:{node.uid}" for node in nodes})
        diags.warning(
            "LIB_LOCAL_EDIT",
            f"组件 {component} 在多个屏幕里的副本内容不一致，至少有一份早于库的改动；"
            "产物按库的当前定义生成，请确认要在哪个屏幕重新放置组件",
            component,
            screens=screens,
        )
    # An embedded copy can now be compared with the library *by id*: the index
    # records the component's own payload hash, so a difference means this copy
    # predates the library's current artwork.  Only embedded copies qualify -- a
    # linked placement stores the whole linked file's raster (measured: a 120x40
    # component placed from a 200x100 kit arrives as 200x100), so its hash is
    # never the component's and comparing it would report every screen that
    # placed a kit.
    stale: dict[str, list[str]] = {}
    for document in documents:
        for node in document.nodes.values():
            if node.smart is None or node.smart.kind != smartobjects.EMBEDDED:
                continue
            entry = index.components.get(node.smart.component_id)
            if entry is None or not entry.content_hash or not node.smart.content_hash:
                continue
            if node.smart.content_hash != entry.content_hash:
                stale.setdefault(entry.id, []).append(f"{document.doc_key}:{node.uid}")
    for component, places in sorted(stale.items()):
        diags.warning(
            "LIB_LOCAL_EDIT",
            f"组件 {component} 的副本与库的当前内容不一致（这份副本早于库的改动）；"
            "本次仍按库的定义生成，请从库里重新复制该组件",
            component,
            nodes=sorted(places),
        )

    known = set(index.components)
    # How many placements each object has.  Needed because the answer to "is this
    # layer a component?" can come from the object itself, in which case the index
    # was never consulted and "treated as a picture" would be a lie.  Measured on
    # the sample corpus: an embedded object placed twice was reported this way
    # while the product kept it as a component with two references.
    instances: dict[str, int] = {}
    for document in documents:
        for node in document.nodes.values():
            if node.smart is not None:
                instances[node.smart.uid] = instances.get(node.smart.uid, 0) + 1
    unknown: dict[str, list[str]] = {}
    for document in documents:
        for node in document.nodes.values():
            if node.smart is None:
                continue
            component = node.smart.component_id
            if not component or component in known:
                continue
            if smart_object_is_component(node, instances=instances, known_component_ids=()):
                # A marker or a shared uid already asked for a component, so this
                # object is not waiting on the library for anything.
                continue
            unknown.setdefault(component, []).append(f"{document.doc_key}:{node.uid}")
    for component, places in sorted(unknown.items()):
        diags.warning(
            "LIB_UNKNOWN_COMPONENT",
            f"屏幕引用的组件 {component} 不在库索引里；本次按图片处理。"
            "补进库之后它会变成可复用组件",
            component,
            nodes=sorted(places),
        )


def library_owners(
    documents: list[Any], index: Any
) -> tuple[dict[str, str], dict[str, list[Any]]]:
    """Resolve each component *id* to the library package that defines it.

    Keyed by id rather than by uid on purpose.  A screen that carries an embedded
    copy of a library component has its own uuid, so uid-based ownership reads two
    screens' copies as two unrelated components; the file name is what both of
    them agree on, and the exporter names the component file after the id.  This
    is also what makes an embedded copy behave like a link: both resolve to the
    library's definition, so the product is the library's current version either
    way.

    Returns the owners it could decide, plus the ids that several screens carry
    with different content, keyed by id.
    """
    owners: dict[str, str] = {}
    divergent: dict[str, list[Any]] = {}
    by_id: dict[str, list[Any]] = {}
    for document in documents:
        for node in document.nodes.values():
            if node.smart is None:
                continue
            component = node.smart.component_id
            if not component:
                continue
            by_id.setdefault(component, []).append((document, node))
            entry = index.components.get(component) if index is not None else None
            if entry is not None:
                owners[component] = entry.package
    for component, places in sorted(by_id.items()):
        hashes = {
            node.smart.content_hash
            for _, node in places
            if node.smart is not None and node.smart.content_hash
        }
        if len(hashes) > 1:
            divergent[component] = [node for _, node in places]
    return owners, divergent


def ownership(
    documents: list[Any],
    settings: project_config.ProjectConfig,
    diags: diagnostics.Diagnostics,
    *,
    library_index: Any = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve every component uid to a package and report conflicting clones.

    When a library index is supplied, a component id the index knows is owned by
    that library package -- the id, not the uid, is what a screen and the library
    agree on.  A definition inside a library document is owned by that package;
    everything else keeps the uid-based rules the earlier plans set.
    """
    definitions: list[smartobjects.Definition] = []
    for document in documents:
        definitions.extend(document.definitions)

    packages = definition_packages(documents)

    for uid, items in sorted(smartobjects.conflicts(definitions).items()):
        diags.error(
            "SO_OWNER_CONFLICT",
            smartobjects.format_conflict(items),
            uid,
            docs=sorted({item.doc_key for item in items}),
        )

    owners, _ = smartobjects.owner_of(
        definitions,
        library_packages=packages,
        explicit=settings.owners,
    )
    component_packages = component_definition_packages(
        documents, owners, packages, diags
    )
    return owners, component_packages


def component_definition_packages(
    documents: list[Any],
    owners: Mapping[str, str],
    library_packages: Mapping[str, str],
    diags: diagnostics.Diagnostics,
) -> dict[str, str]:
    """Where each component is *defined*: a library package or a screen package.

    A uid defined in a library document belongs to that document's package.  An
    embedded definition that no package declares belongs to the first screen
    that uses it (document and screen order decide, so the answer is stable);
    a component used by several screens is written once, in the first one's
    package, and referenced from the others.
    """
    usage: dict[str, set[tuple[str, str]]] = {}
    screen_package: dict[tuple[str, str], str] = {}
    screen_kind: dict[tuple[str, str], str] = {}
    for document in documents:
        for screen in document.screens:
            key = (document.doc_key, screen.name)
            screen_package[key] = screen.package
            screen_kind[key] = screen.kind
        for node in document.nodes.values():
            if node.smart is None or not node.screen:
                continue
            key = (document.doc_key, node.screen)
            if screen_kind.get(key) != screens.SCREEN_PACKAGE:
                continue
            usage.setdefault(node.smart.uid, set()).add(key)

    result: dict[str, str] = {}
    for uid in sorted(owners):
        declared = library_packages.get(uid)
        if declared:
            result[uid] = declared
            continue
        places = sorted(usage.get(uid, set()))
        if not places:
            result[uid] = Path(owners[uid]).stem
            continue
        result[uid] = screen_package[places[0]]
    return result


def package_graph(
    documents: list[Any],
    *,
    roots: Sequence[Any] | None = None,
    owner_packages: Mapping[str, str],
    diags: diagnostics.Diagnostics,
    extra_library_packages: Iterable[str] = (),
    group_copies: Mapping[str, GroupCopy] = {},
) -> dict[str, screens.Package]:
    """Assemble the package graph and validate its edges (§6.4).

    *documents* is everything read; *roots* is what the run was asked for.  The
    packages are the roots' screens: a linked document is content, not a package
    of its own.
    """
    asked = list(roots) if roots is not None else documents[:1]
    packages = screens.screen_packages(
        screen for document in asked for screen in document.screens
    )
    screen_package = {
        (document.doc_key, screen.name): screen.package
        for document in documents
        for screen in document.screens
    }

    # A package that owns a linked definition but is not declared by the root
    # document is a library package: it holds components, never a Screen.
    # `extra_library_packages` carries the ones a *group* component pulled in: a
    # group copy keeps its own uid, so it never appears in the smart-object owner
    # map, and its kit would otherwise be missing from the graph.
    for package in sorted(set(owner_packages.values()) | set(extra_library_packages)):
        packages.setdefault(
            package,
            screens.Package(name=package, kind=screens.LIBRARY_PACKAGE),
        )

    # A group copy is a usage too.  It carries no smart object, so the loop below
    # cannot see it; without this the screen package and its kit would both be
    # emitted with no edge between them.
    for document in asked:
        for node in document.nodes.values():
            if node.uid not in group_copies or not node.screen:
                continue
            target = group_copies[node.uid].definition.package
            source = screen_package.get((document.doc_key, node.screen))
            if source and target != source:
                packages[source].dependencies.add(target)

    # Dependencies come from actual usage, never from a declaration.
    for document in asked:
        for node in document.nodes.values():
            if node.smart is None or not node.screen:
                continue
            target = owner_packages.get(node.smart.uid)
            source = screen_package.get((document.doc_key, node.screen))
            if target and source and target != source:
                packages[source].dependencies.add(target)

    # Names must be unique across the project, not only inside the root
    # document: a linked library declaring a package the root already uses would
    # otherwise be silently merged into it.
    screens.check_names(
        [screen for document in documents for screen in document.screens], diags
    )
    screens.check_dependencies(packages, diags)
    screens.check_cycles(packages, diags)
    return packages


def item_id_map(
    documents: list[Any],
    component_packages: Mapping[str, str],
    diags: diagnostics.Diagnostics,
) -> dict[tuple[str, str], str]:
    """Allocate one collision-free item id per ``(package, uid)`` pair (§8.3).

    Allocation is per package and over the whole set, not per node: two uids in
    one package that hash to the same base must be told apart by the sorted
    counter, and a per-node call cannot see the other one.
    """
    screen_package = {
        (document.doc_key, screen.name): screen.package
        for document in documents
        for screen in document.screens
    }
    members: dict[str, set[str]] = {}
    for screen in documents[0].screens:
        if screen.kind != screens.SCREEN_PACKAGE:
            # A library group is a container, not a component: its children are
            # the components, and they enter allocation through the node walk.
            continue
        # A canvas screen has no layer node, so its uid enters allocation here.
        members.setdefault(screen.package, set()).add(screen.layer_uid)
    for document in documents:
        for node in document.nodes.values():
            package = screen_package.get((document.doc_key, node.screen))
            if package is None:
                continue
            members.setdefault(package, set()).add(node.uid)
            if node.smart is not None:
                # A component is keyed in the package that *defines* it, which
                # may differ from the package its instance lives in.  The
                # instance's own uid names the picture the definition draws, so
                # it is allocated there too rather than left to the unallocated
                # placeholder.
                owner_package = component_packages.get(node.smart.uid, package)
                members.setdefault(owner_package, set()).add(node.smart.uid)
                members.setdefault(owner_package, set()).add(node.uid)
    assigned: dict[tuple[str, str], str] = {}
    for package in sorted(members):
        try:
            items = identity.assign_item_ids(package, members[package])
        except identity.ItemIdCollision as collision:
            # §9.1's ID_COLLISION: the build is blocked, so the IR below is a
            # diagnostic artifact and must not be generated from.
            diags.error(
                "ID_COLLISION",
                "item id 冲突且无法消解；请重命名图层或调整包名后重跑",
                collision.uid,
                package=package,
            )
            continue
        for uid, item in items.items():
            assigned[(package, uid)] = item
    return assigned


def _flatten_summary(documents: Sequence[Any]) -> dict[str, Any]:
    """The report block for every root document, as if they were one document."""
    return flatten.summary(
        record for document in documents for record in (document.flatten or ())
    )


def screen_key(screen: Any) -> str:
    """A screen's key in the IR: its name, qualified by its package when differ.

    A package authored as one file is named after that file, so its single
    screen's name is already the package name and needs no qualifier; a package
    authored as a directory holds several screens, whose names only have to be
    unique inside it, so the package is what keeps two of them apart.
    """
    return screen.name if screen.name == screen.package else f"{screen.package}/{screen.name}"


def _node_package(
    node: Any, document: Any, screen_package: Mapping[tuple[str, str], str]
) -> str | None:
    """The package a node belongs to, or None.

    None has two causes, and neither should invent a package: the node is a
    *package root* (it is already emitted as a component of that package), or it
    lies outside every package and is temporary content the export ignores.
    """
    if node.screen:
        return screen_package.get((document.doc_key, node.screen))
    return None


def smart_object_instances(document: Any) -> dict[str, int]:
    """How many layers place each smart-object uid in *document*.

    Counted over the document rather than per node: a uid placed twice is what
    reuse looks like when the artist did not add a marker, and a per-node answer
    would always be "one".
    """
    counts: Counter[str] = Counter(
        node.smart.uid
        for node in document.nodes.values()
        if node.smart is not None
        and node.smart.kind in {smartobjects.EMBEDDED, smartobjects.EXTERNAL}
    )
    return dict(counts)


def smart_object_is_component(
    node: Any,
    *,
    instances: Mapping[str, int],
    known_component_ids: Container[str],
) -> bool:
    """Whether a smart-object layer is a component use rather than a picture.

    Three things ask for reuse, and each is a promise a picture would break:

    * a role marker -- the artist asked for a control;
    * a uid several layers share -- one definition, many instances, and slicing
      it as N pictures would silently turn one edited artwork into N copies;
    * a component id the library index knows -- the library owns the definition,
      so this layer is an instance of it.

    Everything else is a picture.  Measured on ``psd/new/按钮合集.psd``: 330
    instances, no markers, no shared uid.  Treating them as components produced
    330 empty component descriptions and 0 pictures.  A nine-slice or state
    marker does not ask for a component, so such a layer stays a picture.
    """
    if node.smart is None:
        return False
    if any(node.markers.has(code) for code in ROLE_MARKERS):
        return True
    if instances.get(node.smart.uid, 0) > 1:
        return True
    return bool(node.smart.component_id) and node.smart.component_id in known_component_ids


def _component_definition(node: Any, document: Any, package: str) -> dict[str, Any]:
    """One smart object's definition record, with the picture its body draws.

    The definition is shared by every instance of the uid, so it is described
    once, from the first instance that placed it: that instance's box is the
    only geometry the document offers for the definition.  The role code goes in
    ``role`` rather than in ``kind`` for the same reason every other element
    does it that way -- ``kind`` is what the record *is*, and a ``#btn`` written
    as a kind has no editor element.
    """
    definition: dict[str, Any] = {
        "kind": "component",
        "uid": node.smart.uid,
        "package": package,
        "source": node.smart.source_path or document.source,
        "content_hash": node.smart.content_hash,
        "bbox": list(node.bbox),
        "children": [],
    }
    role = _role_of(node)
    if role != "component":
        definition["role"] = role
    return definition


def ir_payload(
    documents: list[Any],
    settings: project_config.ProjectConfig,
    packages: Mapping[str, screens.Package],
    owners: Mapping[str, str],
    component_packages: Mapping[str, str],
    diags: diagnostics.Diagnostics,
    *,
    backend: str,
    library_index: Any = None,
    library_documents: Sequence[Any] = (),
    resolved: Sequence[Mapping[str, str]] = (),
    group_copies: Mapping[str, GroupCopy] | None = None,
    roots: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """The deterministic UI IR document (§8.2).

    *library_documents* are the kits a screen copied components out of, read in
    this same run so their packages are generated here: one package cannot
    describe another package's component, which is what a cross-package instance
    needs.  *resolved* records the copies that became references, for the report.
    *roots* are the documents the run was asked for; every screen belongs to one.
    """
    root = documents[0]
    screen_roots_documents = list(roots) if roots is not None else documents[:1]
    screen_package = {
        (document.doc_key, screen.name): screen.package
        for document in documents
        for screen in document.screens
    }
    screen_roots = {
        (document.doc_key, screen.layer_uid)
        for document in documents
        for screen in document.screens
        if screen.kind == screens.SCREEN_PACKAGE
    }
    # Every scope owns a subtree, so its own node is structure, not content.
    scope_roots = {
        (document.doc_key, screen.layer_uid)
        for document in documents
        for screen in document.screens
    }

    # The kit documents take part in allocation: an item id is assigned over the
    # whole set of a package's uids, so allocating only the copied ones would give
    # the same component a different id than a standalone kit build gives it.
    copies = (
        group_copies
        if group_copies is not None
        else library_copies(
            screen_roots_documents[0],
            library_group_components(library_documents),
            diags,
        )
    )
    consumed_by_library: set[str] = set()
    ids = item_id_map(
        [*screen_roots_documents, *library_documents], component_packages, diags
    )

    # Reuse is decided per document: a uid placed twice asks for a component, a
    # lone unmarked object is a picture (see smart_object_is_component).
    smart_instances: dict[str, int] = {}
    for document in screen_roots_documents:
        for uid, count in smart_object_instances(document).items():
            smart_instances[uid] = smart_instances.get(uid, 0) + count
    known_component_ids = (
        library_index.components if library_index is not None else {}
    )

    def item(package: str, uid: str) -> str:
        # A uid absent here is already reported as ID_COLLISION; give its key a
        # stable placeholder so the rest of the artifact stays readable.
        return ids.get((package, uid)) or identity.item_id(package, f"{uid}#unallocated")

    components: dict[str, Any] = {}
    elements: dict[str, Any] = {}
    references: dict[str, Any] = {}
    states: dict[str, Any] = {}
    node_key: dict[tuple[str, str], str] = {}

    # A node inside a flattened subtree is described by that subtree's picture.
    # Emitting it as an element as well would put an image in the product with no
    # source to draw, which a generator can only report as a gap.
    flattened_into: dict[str, str] = {}
    for document in screen_roots_documents:
        flattened_into.update(flatten.excluded_nodes(document, document.flatten or ()))

    def package_for(document: Any, node: Any) -> str | None:
        return _node_package(node, document, screen_package)

    # Screen roots are components, not elements; the whole canvas has no node.
    screens_payload: dict[str, Any] = {}
    for document in screen_roots_documents:
        for screen in document.screens:
            if screen.kind != screens.SCREEN_PACKAGE:
                # A library group is a package, not an interface: it gets no
                # Screen component, and its direct children become its components
                # below -- groups here, smart objects through the smart-object
                # path.
                continue
            key = COMPONENT_PREFIX + item(screen.package, screen.layer_uid)
            screens_payload[screen_key(screen)] = {
                "name": screen.name,
                "package": screen.package,
                "document": screen.doc_key,
                "source": document.source,
                "rung": screen.source,
                "root": key,
            }
            components[key] = {
                "kind": "screen",
                "uid": screen.layer_uid,
                "package": screen.package,
                "size": [
                    screen.bbox[2] - screen.bbox[0],
                    screen.bbox[3] - screen.bbox[1],
                ],
                "children": [],
            }
            if (document.doc_key, screen.layer_uid) in screen_roots:
                node = document.nodes.get(screen.layer_uid)
                if node is not None:
                    node_key[(document.doc_key, node.uid)] = key

    # A library package holds components, not a screen.  Its top-level groups are
    # components, so each gets a description; the canvas itself stays structure
    # and gets no display object.  A smart-object child is a component too, and
    # reaches its description through the smart-object branch below.
    component_root_uids = set(screen_roots) | set(scope_roots)
    library_roots: set[tuple[str, str]] = set()

    def _define_library_smart_object(document: Any, node: Any, package: str) -> str:
        """Describe one smart object that a library package declares.

        A kit's component is routinely a smart object rather than a group --
        measured on this repository's two kits, six of six and one of one -- and
        being a top-level node of the library document is what asks for the
        description.  The triggers in :func:`smart_object_is_component` answer a
        different question ("is this *placement* a component use?"); a definition
        does not need one, and requiring it made one file mean two things
        depending on whether the caller passed an index (measured: 0 components
        without ``--library-index``, 6 with it).

        No reference is written: a definition is not a placement, and this
        document places nothing here.
        """
        # Keyed by the *object's* uid, not the layer's: a screen's copy of this
        # component resolves to the same object (see resolve_copies), and the
        # reference path looks the definition up by that key.  Keying by the layer
        # here and by the object there produced two descriptions of one component
        # sharing a uid -- 7 components for a 6-component kit, measured.
        key = COMPONENT_PREFIX + item(package, node.smart.uid)
        if key in components:
            return key
        definition = _component_definition(node, document, package)
        components[key] = definition
        # The body is the picture of the object itself.  A component with no body
        # draws nothing, and the asset slice joins the picture by the node's uid.
        artwork_key = ELEMENT_PREFIX + item(package, node.uid)
        elements[artwork_key] = {
            "kind": "image",
            "uid": node.uid,
            "package": package,
            "bbox": list(node.bbox),
            "visible": True,
        }
        definition["children"].append(artwork_key)
        return key

    for document in [*screen_roots_documents, *library_documents]:
        for scope in document.screens:
            if scope.kind == screens.SCREEN_PACKAGE:
                continue
            for child_uid in _scope_children(document, scope):
                child = document.nodes.get(child_uid)
                if child is None:
                    continue
                if child.kind == "smartobject" and child.smart is not None:
                    if child.smart.kind in {smartobjects.EMBEDDED, smartobjects.EXTERNAL}:
                        key = _define_library_smart_object(
                            document, child, scope.package
                        )
                        node_key[(document.doc_key, child.uid)] = key
                        library_roots.add((document.doc_key, child.uid))
                    continue
                if child.kind not in _GROUP_KINDS:
                    continue
                key = COMPONENT_PREFIX + item(scope.package, child.uid)
                # Same shape as ``_element_kind`` writes for a marked node: the
                # kind is what the record *is* (a component), the role is what the
                # artist asked it to be.  Writing the role code as the kind made a
                # library component marked ``#btn`` unreadable -- measured: the whole
                # button vanished with gap "kind 'btn' 没有对应的编辑器元素".
                kind, extra = _element_kind(child, document)
                components[key] = {
                    "kind": "component" if kind == "group" else kind,
                    **extra,
                    "uid": child.uid,
                    "package": scope.package,
                    "size": [
                        child.bbox[2] - child.bbox[0],
                        child.bbox[3] - child.bbox[1],
                    ],
                    # The component's own origin, so its children can be placed
                    # relative to it: a library group has no screen root to
                    # measure against, and absolute coordinates would displace its
                    # contents.
                    "bbox": list(child.bbox),
                    "children": [],
                }
                node_key[(document.doc_key, child.uid)] = key
                library_roots.add((document.doc_key, child.uid))

    # Every document the run read contributes content, because the kits it
    # pulled in are emitted as packages here (see `library_documents`): a kit's
    # group component needs its children as elements, or its description comes
    # out as an empty `<displayList/>` -- measured on a group component, which
    # draws nothing.
    for document in [*screen_roots_documents, *library_documents]:
        for node in document.nodes.values():
            package = package_for(document, node)
            if package is None:
                # A screen root (already a component) or content outside every
                # screen (already an error).  Neither gets an implemented key.
                continue
            # Computed once, before the chain: the digest decides whether this
            # node is a copy of a kit component, and both the test and the branch
            # need the same answer.
            library_copy = copies.get(node.uid)
            if (document.doc_key, node.uid) in component_root_uids or (
                document.doc_key,
                node.uid,
            ) in library_roots:
                # A scope root or a library component: already described.
                continue
            if (
                node.smart is not None
                and node.smart.kind in {smartobjects.EMBEDDED, smartobjects.EXTERNAL}
                and smart_object_is_component(
                    node,
                    instances=smart_instances,
                    known_component_ids=known_component_ids,
                )
            ):
                component_package = component_packages.get(node.smart.uid, package)
                definition_key = COMPONENT_PREFIX + item(component_package, node.smart.uid)
                definition = components.get(definition_key)
                if definition is None:
                    definition = _component_definition(node, document, component_package)
                    components[definition_key] = definition
                    # A component with no body draws nothing.  Its body is the
                    # picture of the instance that defined it, keyed by that
                    # instance's uid so the asset slice can join it.  The
                    # smart-object record above stays beside the picture: the
                    # structure (uid, hash, link) and the pixels are two
                    # records, not two choices.
                    artwork_key = ELEMENT_PREFIX + item(component_package, node.uid)
                    elements[artwork_key] = {
                        "kind": "image",
                        "uid": node.uid,
                        "package": component_package,
                        "bbox": list(node.bbox),
                        "visible": True,
                    }
                    definition["children"].append(artwork_key)
                key = REFERENCE_PREFIX + item(package, node.uid)
                overrides = _overrides(node, document)
                reference: dict[str, Any] = {
                    "component": definition_key,
                    # The definition's identity, shared by every placement.  The
                    # placement's own uid goes in "instance" below: it is what
                    # tells two copies of one component apart, and without it a
                    # generator can only name both after whichever layer it met
                    # first.
                    "uid": node.smart.uid,
                    "instance": node.uid,
                    "package": package,
                    "bbox": list(node.bbox),
                    "visible": node.visible,
                    "overrides": overrides,
                }
                # What the library says this component offers.  A generator needs
                # it to decide whether a slot must be filled and whether a state
                # set exists at all; recording it here keeps that decision out of
                # the generator's own guessing.
                entry = (
                    library_index.components.get(node.smart.component_id)
                    if library_index is not None
                    else None
                )
                if entry is not None:
                    reference["component_id"] = entry.id
                    reference["slots"] = list(entry.slots)
                    reference["component_states"] = list(entry.states)
                    reference["overridden"] = sorted(overrides)
                    unfilled = [slot for slot in entry.slots if slot not in overrides]
                    if unfilled:
                        # A slot the component declares and this instance leaves
                        # empty is not an error: the component's own artwork shows
                        # through.  It is recorded so a report can list the ones
                        # that still need a caption.
                        reference["unfilled_slots"] = unfilled
                elif node.smart.component_id:
                    reference["component_id"] = node.smart.component_id
                references[key] = reference
                node_key[(document.doc_key, node.uid)] = key
            elif (document.doc_key, node.uid) in screen_roots:
                continue
            elif node.uid in flattened_into:
                # Its appearance is part of the subtree that was rasterised whole.
                continue
            elif node.uid in consumed_by_library:
                # A copy of a library component: the reference above describes it,
                # and its children live in the kit's definition.  Emitting them
                # here would draw the component twice.
                continue
            elif library_copy is not None:
                # A group copy shares no uid with its kit original, so it is
                # matched by content and turned into a reference here.  This is
                # the one place the decision is made; the branch below still owns
                # everything a plain group needs.
                definition = library_copy.definition
                overrides = _overrides(node, document, text=library_copy.overrides)
                key = REFERENCE_PREFIX + item(package, node.uid)
                reference = {
                    "component": COMPONENT_PREFIX + item(definition.package, definition.uid),
                    "uid": definition.uid,
                    "instance": node.uid,
                    "package": package,
                    "bbox": list(node.bbox),
                    "visible": node.visible,
                    "overrides": overrides,
                    # How the copy was recognised: same content, or a caption the
                    # designer retyped.  A generator need not treat the two
                    # differently, but a reader asking "is this really the kit's
                    # component?" gets the answer the build itself used.
                    "match": library_copy.kind,
                    "component_id": definition.component_id,
                    "slots": list(definition.slots),
                    "component_states": list(definition.states),
                    "overridden": sorted(overrides),
                }
                unfilled = [slot for slot in definition.slots if slot not in overrides]
                if unfilled:
                    # Same meaning as on a smart-object instance: the component's
                    # own artwork shows through for a slot this placement leaves
                    # empty.
                    reference["unfilled_slots"] = unfilled
                references[key] = reference
                node_key[(document.doc_key, node.uid)] = key
                consumed_by_library.update(_descendants(document, node.uid))
            else:
                key = ELEMENT_PREFIX + item(package, node.uid)
                kind, extra = _element_kind(node, document)
                if node.uid in {
                    record.node_id
                    for record in (document.flatten or ())
                    if record.allowed
                }:
                    # A flattened subtree is one picture in the product; saying
                    # "group" would tell a generator to look for children it must
                    # not draw.
                    kind = "image"
                    extra = {"baked": True}
                elements[key] = {
                    "kind": kind,
                    "uid": node.uid,
                    "package": package,
                    "bbox": list(node.bbox),
                    "visible": node.visible,
                    **extra,
                }
                if node.effects:
                    elements[key]["effects"] = list(node.effects)
                # A slot is what this element fills on the component instance that
                # owns it, so a generator can lift the caption or the icon onto the
                # instance instead of leaving a fixed picture inside the component.
                slot = node.markers.markers.get(SLOT_MARKER)
                if slot:
                    elements[key]["slot"] = str(slot)
                if node.markers.states or node.markers.pages:
                    record: dict[str, Any] = {"states": list(node.markers.states)}
                    if node.markers.pages:
                        record["pages"] = list(node.markers.pages)
                    states[key] = record
                node_key[(document.doc_key, node.uid)] = key

    # Parent links are attached in a second pass so document order cannot decide
    # whether a parent exists yet.  A group is an element; only screen roots and
    # library components are components, so a child must not silently create one.
    children_of: dict[str, list[str]] = {}
    for document in [*screen_roots_documents, *library_documents]:
        for node in document.nodes.values():
            key = node_key.get((document.doc_key, node.uid))
            if key is None:
                continue
            if node.parent is None:
                if node.screen:
                    screen = next(
                        (item for item in document.screens if item.name == node.screen),
                        None,
                    )
                    if screen is not None:
                        children_of.setdefault(
                            COMPONENT_PREFIX + item(screen.package, screen.layer_uid), []
                        ).append(key)
                continue
            parent = document.nodes.get(node.parent)
            if parent is None:
                continue
            parent_key = node_key.get((document.doc_key, parent.uid))
            if parent_key is not None:
                children_of.setdefault(parent_key, []).append(key)

    for key, children in children_of.items():
        holder = components.get(key) or references.get(key) or elements.get(key)
        if holder is not None:
            holder["children"] = children

    return {
        "schema": IR_SCHEMA,
        "project": {
            "design": list(settings.design),
            # The document canvas, so a library-only file (no screen to read a
            # size from) still gets an editor project shaped like its art.
            "canvas": list(root.size),
            "packages": sorted(packages),
            "backend": backend,
        },
        "screens": dict(sorted(screens_payload.items())),
        "components": dict(sorted(components.items())),
        "elements": dict(sorted(elements.items())),
        "references": dict(sorted(references.items())),
        "states": dict(sorted(states.items())),
        "assets": {},
        # Which subtrees were rasterised whole, and which were refused.  Recorded
        # in the artifact rather than only in the diagnostics because it changes
        # what the product can do: a baked region cannot be swapped per icon.
        "flatten": _flatten_summary(screen_roots_documents),
        "config": settings.payload(),
        "documents": [document.payload() for document in documents],
        "packages": {name: packages[name].payload() for name in sorted(packages)},
    }


def _role_of(node: Any) -> str:
    for code in ROLE_MARKERS:
        if node.markers.has(code):
            return code
    return "component"


def _element_kind(node: Any, document: Any) -> tuple[str, dict[str, Any]]:
    """The semantic kind of one node plus the fields only that kind carries."""
    for code in ROLE_MARKERS:
        if node.markers.has(code):
            extra: dict[str, Any] = {"role": code}
            if code in {"btn", "toggle"}:
                extra["states"] = list(node.markers.states) or _child_states(node, document)
            # A role marker says what the layer *is*, not that it has no content.
            # An `#input` on a type layer is the field's own text: dropping the
            # payload here emptied the component's displayList.
            if node.kind == "type":
                extra["text"] = dict(node.text or {})
            elif node.kind == "shape":
                extra["shape"] = dict(node.shape or {})
            return ("component", extra)
    if node.kind == "type":
        return ("text", {"text": dict(node.text or {})})
    if node.kind == "shape":
        return ("shape", {"shape": dict(node.shape or {})})
    if node.markers.has("item"):
        # A list item template: a component the `#list` owner points at with
        # `defaultItem`.  Flagged rather than made a role, because a role says
        # what a layer *is* in the editor's vocabulary (btn, list, ...) and
        # "item" is a relationship to one owner.
        return ("component", {"component": True, "list_item": True})
    if node.markers.has("comp") and node.kind in _GROUP_KINDS:
        # `#comp` asks for a component of its own: a block built once and placed
        # many times, which is what makes one place's visibility and position
        # control every copy.  Flagged rather than made a role for the same
        # reason as `#item`: it names no control, so there is no editor extension
        # to map it to -- the group's own artwork is what the description draws.
        return ("component", {"component": True})
    if node.markers.has("group") and node.kind in _GROUP_KINDS:
        # `#group` asks for the one group kind that survives publishing: an
        # *advanced* group, which is the only handle that moves or hides a whole
        # block at once.  A plain group is editor-only structure and is written
        # away, so the marker is what opts one block in.
        return ("group", {"group": True})
    if node.kind in _GROUP_KINDS:
        return ("group", {})
    return ("image", {})


def _child_states(node: Any, document: Any) -> list[str]:
    state: set[str] = set()
    for child_uid in node.children:
        child = document.nodes.get(child_uid)
        if child is not None:
            state.update(child.markers.states)
    return sorted(state)


def _overrides(
    node: Any, document: Any, text: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """What this instance shows instead of its component's own artwork (§6.5).

    Two sources, one map: the ``#override=<slot>`` layers beside the placement,
    and the captions the copy was recognised as carrying
    (:func:`psd2ui.library.text_differences`).  A layer wins a clash -- it is the
    explicit instruction, while the diff is an inference from pixels.
    """
    result: dict[str, Any] = dict(text or {})
    for child_uid in node.children:
        child = document.nodes.get(child_uid)
        if child is None:
            continue
        slot = child.markers.markers.get("override")
        if not slot:
            continue
        if child.text:
            result[slot] = child.text.get("text", "")
        else:
            result[slot] = {"asset": child.uid}
    return result


def write(built: Built, out_dir: str | Path) -> dict[str, Any]:
    """Write the IR, diagnostics and manifest, and return the manifest payload."""
    out = Path(out_dir)
    serialize.dump_json(built.payload, out / IR_NAME)
    serialize.dump_json(built.diagnostics.payload(), out / DIAGNOSTICS_NAME)
    manifest_payload = {
        "schema": MANIFEST_SCHEMA,
        "tool": {"name": manifest.TOOL_NAME, "version": __version__},
        "input": manifest.input_record(
            [
                {"source": document.source, "sha256": document.content_hash}
                for document in built.roots
            ]
        ),
        "backend": built.backend,
        "docs": {
            document.doc_key: {
                "path": document.source,
                "sha256": document.content_hash,
            }
            for document in built.documents
        },
        "renames": built.renames,
        "owners": dict(sorted(built.owners.items())),
        "packages": sorted(built.packages),
        "diagnostics": built.diagnostics.counts(),
        # `blocked` exists because BASELINE_STALE is a warning, not an error:
        # without this field a blocked run leaves a manifest that reads clean.
        "blocked": built.blocked,
        "ok": built.ok,
    }
    serialize.dump_json(manifest_payload, out / MANIFEST_NAME)
    return manifest_payload


def read_previous_manifest(out_dir: str | Path) -> dict[str, Any] | None:
    """Read the manifest a previous build left in *out_dir*, if it is readable."""
    path = Path(out_dir) / MANIFEST_NAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def report_owner_moves(
    owners: Mapping[str, str],
    previous: Mapping[str, Any] | None,
    diags: diagnostics.Diagnostics,
) -> None:
    old = dict((previous or {}).get("owners") or {})
    for uid in sorted(owners):
        if uid in old and old[uid] != owners[uid]:
            diags.warning(
                "SO_OWNER_MOVED",
                f"组件所有者从 {old[uid]} 变为 {owners[uid]}，需要一次全量重建",
                uid,
                **{"from": old[uid], "to": owners[uid]},
            )


def summarize(built: Built) -> str:
    """One line per screen and package, for the CLI's summary."""
    all_screens = [
        screen for document in built.roots for screen in document.screens
    ]
    interfaces = [s for s in all_screens if s.kind == screens.SCREEN_PACKAGE]
    nodes = sum(len(document.nodes) for document in built.roots)
    lines = [
        f"{len(interfaces)} 个界面，{len(built.packages)} 个包，"
        f"{nodes} 个节点，{len(built.owners)} 个智能对象",
    ]
    for screen in all_screens:
        lines.append(f"  {screen.name} -> {screen.package} ({screen.source})")
    return "\n".join(lines)


def iter_diagnostics(built: Built) -> Iterable[diagnostics.Diagnostic]:
    return iter(built.diagnostics)




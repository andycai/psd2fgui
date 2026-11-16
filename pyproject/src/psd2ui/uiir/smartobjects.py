"""Smart-object reading, link resolution and component ownership (plan v2 §6).

psd-tools already knows how to read a smart object and how to open a linked file
inside a sandbox, so this module deliberately adds only what psd-tools does not
do: a content hash, a cycle/depth guard and the ownership rule for a uid that is
defined in more than one document.

Nothing here rasterises a smart object or falls back to its canvas composite:
the embedded bytes are the source of truth (§6.1), and an unreadable object is
an error rather than a picture.
"""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psd2ui.library import component_id
from psd2ui.parse import effects
from psd2ui.uiir import diagnostics, markers

#: The plan's limit for nested linked documents (§6.3).
MAX_DEPTH = 3

EMBEDDED = "data"
EXTERNAL = "external"
ALIAS = "alias"
UNREADABLE = "unreadable"

#: The layer styles psd-tools actually paints.  Taken from the renderer's own
#: code, not from whichever classes a sample document happens to use:
#: ``psd_tools.composite`` draws stroke plus the three overlay branches
#: (``_OVERLAY_DRAWS``: color, gradient, pattern).  Measured on ``art/screens/ugui-demo.psd``
#: (§1.3): GradientOverlay is painted (479 distinct colours, per-channel std
#: 14-21) and Stroke adds pixels of its own; DropShadow, InnerShadow, OuterGlow,
#: InnerGlow and BevelEmboss leave the composed picture one flat colour.
#:
#: A missing entry produces a false ``RENDER_FALLBACK`` warning, which is worse
#: than a silent gap: it tells the artist a style was dropped when it was not.
#: PatternOverlay draws nothing when the layer has no pattern to fill with, so it
#: can still look unpainted on a specific layer -- that is the layer, not the
#: backend.
#: The styles psd-tools paints.  Taken from the parse layer, which measures them,
#: so this module and the pixel boundary cannot disagree about what a composite
#: contains.
SUPPORTED_EFFECTS = effects.PAINTED_BY_PSD_TOOLS

_HASH_CHUNK = 65536


@dataclass
class SmartObjectRef:
    """Everything the IR and the report need to know about one instance."""

    uid: str
    unique_id: str
    kind: str
    filename: str = ""
    filetype: str = ""
    content_hash: str = ""
    source_path: str = ""
    #: Absolute path of the file the link resolved to.  Kept out of the IR
    #: payload: `source_path` is the portable, project-relative form.
    source_file: str = ""
    depth: int = 0
    #: The layer the object was placed on, with its markers.  Carried because
    #: inside a library the layer name *is* the component id.
    layer_name: str = ""
    #: Whether the layer sits in a library document (a path under ``library/``).
    #: Decides which of the two names is the identity (see :attr:`component_id`).
    in_library: bool = False

    @property
    def component_id(self) -> str:
        """The component this instance names, as the library index spells it.

        Two names are available and only one is the identity, decided by where the
        object sits:

        * **in a library document** the layer name is the id -- it is the id the
          index records and the exporter writes as the file name, so anything else
          makes the two disagree.  Measured (2026-11-08) on
          ``psd/new/通用按钮库.psd``: the index said ``btn_common_33`` while the
          object's file name was ``btn_common_33#btn.psb``, and every kit component
          was reported as ``LIB_UNKNOWN_COMPONENT``.
        * **a placement inside a screen** keeps the file name: the same component
          is placed on many layers, and a layer name would turn each placement
          into a different component.  Markers are stripped here too, for the same
          reason as above.

        Empty when the object records neither a file nor a name, which is a fact
        about the document rather than an error here.
        """
        if self.in_library and self.layer_name:
            return markers.parse(self.layer_name).base or self.layer_name
        source = self.filename or self.source_path
        if not source:
            return ""
        return markers.parse(component_id(source)).base or component_id(source)


@dataclass
class DocumentScan:
    """The smart objects and links discovered while walking one document."""

    doc_key: str
    definitions: list[SmartObjectRef] = field(default_factory=list)
    links: list[SmartObjectRef] = field(default_factory=list)
    linked_documents: list[str] = field(default_factory=list)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _descriptor_path(descriptor: Any, key: bytes) -> str:
    """Read a string field out of a linked-layer descriptor, or return ''."""
    if descriptor is None:
        return ""
    try:
        item = descriptor[key]
    except (KeyError, TypeError):
        return ""
    value = getattr(item, "value", item)
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return str(value).replace("\x00", "") if value else ""


def _portable(path: Path, project_root: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return path.name


def link_paths(so: Any) -> tuple[str, str]:
    """The ``(relPath, fullPath)`` a linked smart object stored, best effort.

    psd-tools keeps these on the private ``_data`` record; there is no public
    accessor, so the read is defensive and an empty pair is not an error.
    """
    data = getattr(so, "_data", None)
    descriptor = getattr(data, "linked_file", None)
    return _descriptor_path(descriptor, b"relPath"), _descriptor_path(descriptor, b"fullPath")


def _read_bytes(so: Any, source_dir: Path) -> bytes:
    with so.open(external_dir=source_dir) as handle:
        return handle.read()


def read_smart_object(
    layer: Any,
    *,
    source_dir: Path,
    project_root: Path,
    depth: int,
    diags: diagnostics.Diagnostics,
    where: str,
    in_library: bool = False,
) -> SmartObjectRef | None:
    """Read one smart-object layer and record every link failure.

    Returns None only when the layer has no smart object at all; a broken link
    still returns a ref of kind ``unreadable`` so the IR can point at it, while
    the diagnostic blocks the build.

    *in_library* is whether the layer sits in a library document, which
    decides whether the layer name or the file name is the component id
    (:attr:`SmartObjectRef.component_id`).
    """
    layer_name = str(getattr(layer, "name", "") or "")
    try:
        so = layer.smart_object
        unique_id = so.unique_id
        kind = so.kind
    except Exception as error:  # noqa: BLE001 - psd-tools raises several types
        diags.error("SO_UNREADABLE", f"智能对象无法读取：{error}", where)
        return None

    uid = f"so:{unique_id}"
    if kind == ALIAS:
        diags.error("SO_UNREADABLE", "别名智能对象尚不支持，请改用链接智能对象", where)
        return SmartObjectRef(
            uid, unique_id, UNREADABLE, depth=depth,
            layer_name=layer_name, in_library=in_library,
        )
    # Cycles are detected by the document walk (:func:`build.scan_links`): a
    # uid is shared by every instance of one object, so a uid seen recently does
    # not mean a cycle, and treating it as one refused legitimate repeat uses.
    if depth > MAX_DEPTH:
        diags.error("LINK_DEPTH", f"智能对象嵌套超过 {MAX_DEPTH} 层", where)
        return SmartObjectRef(
            uid, unique_id, UNREADABLE, depth=depth,
            layer_name=layer_name, in_library=in_library,
        )

    filename = ""
    with contextlib.suppress(Exception):  # optional psd-tools field
        filename = so.filename

    if kind == EMBEDDED:
        try:
            data = so.data
        except Exception as error:  # noqa: BLE001
            diags.error("SO_UNREADABLE", f"嵌入智能对象无法读取：{error}", where)
            return SmartObjectRef(
            uid, unique_id, UNREADABLE, depth=depth,
            layer_name=layer_name, in_library=in_library,
        )
        return SmartObjectRef(
            uid=uid,
            unique_id=unique_id,
            kind=EMBEDDED,
            filename=filename,
            filetype=bytes(getattr(so._data, "filetype", b"")).decode("ascii", "replace").strip("\x00"),
            content_hash=_sha256_bytes(data),
            depth=depth,
            layer_name=layer_name,
            in_library=in_library,
        )

    # Linked: the target may live anywhere.  A relative path is resolved against
    # the document that carries the link, which is how Photoshop stores it; an
    # absolute path is used as stored.
    rel_path, full_path = link_paths(so)
    candidate = Path(rel_path) if rel_path else Path(full_path or filename)
    target = candidate if candidate.is_absolute() else source_dir / candidate
    try:
        data = _read_bytes(so, source_dir)
    except (OSError, ValueError) as error:
        diags.error(
            "LINK_MISSING",
            f"链接源无法打开：{_portable(target, project_root)}"
            f"（{type(error).__name__}）",
            where,
            # The attempted path is reported relative to the project root so the
            # report is portable and an absolute path is not leaked.
            attempted=[_portable(target, project_root)],
        )
        return SmartObjectRef(
            uid, unique_id, UNREADABLE, filename, depth=depth,
            layer_name=layer_name, in_library=in_library,
        )

    resolved = target.resolve()
    try:
        relative = resolved.relative_to(project_root.resolve()).as_posix()
    except ValueError:
        relative = candidate.as_posix()
    return SmartObjectRef(
        uid=uid,
        unique_id=unique_id,
        kind=EXTERNAL,
        filename=filename,
        filetype=bytes(getattr(so._data, "filetype", b"")).decode("ascii", "replace").strip("\x00"),
        content_hash=_sha256_bytes(data),
        source_path=relative,
        source_file=str(resolved),
        depth=depth,
        layer_name=layer_name,
        in_library=in_library,
    )


@dataclass
class Definition:
    """One document's definition of a component uid."""

    uid: str
    doc_key: str
    layer_uid: str
    content_hash: str
    kind: str
    filetype: str
    source_path: str = ""


def owner_of(
    definitions: Iterable[Definition],
    *,
    library_packages: Mapping[str, str],
    explicit: Mapping[str, str],
) -> tuple[dict[str, str], list[tuple[str, str, str]]]:
    """Decide which package defines each uid (§6.2.1).

    Returns ``(owners, moves)`` where ``moves`` lists
    ``(uid, previous_owner, reason)`` for the caller to compare with the last
    manifest.  The three tiers are applied in the plan's order:

    1. a definition that lives in a library document is defined by that package;
    2. ``owners`` in ``ui_project.json`` may override that for a fork;
    3. otherwise the lexicographically smallest document key wins.
    """
    grouped: dict[str, list[Definition]] = {}
    for definition in definitions:
        grouped.setdefault(definition.uid, []).append(definition)

    owners: dict[str, str] = {}
    for uid in sorted(grouped):
        candidates = grouped[uid]
        library_hits = sorted(
            {
                library_packages[item.uid]
                for item in candidates
                if item.uid in library_packages
            }
        )
        if len(library_hits) > 1:
            # Two library packages claim the same uid; the smallest package wins
            # so that the decision stays deterministic and the conflict is
            # reported by the caller's hash check.
            owners[uid] = library_hits[0]
            continue
        if library_hits:
            owners[uid] = library_hits[0]
            continue
        if uid in explicit:
            owners[uid] = explicit[uid]
            continue
        # The plan's third tier is "smallest docKey", not "first seen".
        owners[uid] = min({item.doc_key for item in candidates})
    return owners, []


def conflicts(definitions: Iterable[Definition]) -> dict[str, list[Definition]]:
    """Uids whose definitions disagree about content or kind (§6.2.1)."""
    grouped: dict[str, list[Definition]] = {}
    for definition in definitions:
        grouped.setdefault(definition.uid, []).append(definition)
    result: dict[str, list[Definition]] = {}
    for uid, items in grouped.items():
        fingerprints = {(item.content_hash, item.kind, item.filetype) for item in items}
        if len(fingerprints) > 1:
            result[uid] = items
    return result


def format_conflict(items: Iterable[Definition]) -> str:
    """The three documented exits from an ownership conflict."""
    locations = ", ".join(sorted(f"{item.doc_key}:{item.layer_uid}" for item in items))
    return (
        f"同一组件在多个位置定义且内容不同：{locations}。"
        "三条出路：改用链接智能对象、在 ui_project.json 的 owners 指定、"
        "或用“通过拷贝新建智能对象”拆成变体"
    )

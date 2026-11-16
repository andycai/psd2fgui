"""Stable identity: layer ids, document keys and FGUI item ids (plan v2 §8.3).

Names are labels; identity is structural.  There are two namespaces and they are
not allowed to merge:

* an *instance* is ``<docKey>:layer:<layer_id>`` (or ``<docKey>:canvas`` for the
  whole-canvas screen), so the same layer keeps its identity across a rename;
* a *component* is ``so:<unique_id>`` with no document key, because "same uuid"
  is exactly the reuse semantics of a smart object.

The one hole in the promise is the document key itself: it is derived from the
PSD's path, so renaming the file changes every uid below it.  That hole is
handled by content hash in :class:`DocKeys`, not by documentation.  A library
document closes its side of the hole by not passing a document key at all: its
uid segment is the package (§4), so splitting a kit across files keeps every id
it hands out, while moving a file to another package deliberately does not.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Chrome it would be wrong to keep in a file name, plus separators.
_SLUG_STRIP = re.compile(r"[^a-z0-9]+")
_HASH_LENGTH = 8
_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def doc_key(psd_path: str | Path, project_root: str | Path) -> str:
    """The document key: path relative to the project root, without suffix.

    POSIX separators are used on every platform so that a uid generated on one
    machine resolves on another.
    """
    path = Path(psd_path).resolve()
    root = Path(project_root).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = Path(path.name)
    return relative.with_suffix("").as_posix()


def slug(name: str) -> str:
    """An ASCII, lower-case, file-name-safe form of *name* (may be empty)."""
    return _SLUG_STRIP.sub("_", name.lower()).strip("_")


def fallback_uid(doc: str, ancestors: Iterable[str], index: int) -> str:
    """The ``path:`` uid used only when the document has no ``lyid`` blocks.

    It is structural and stable between builds, but inserting or deleting a
    sibling shifts the index -- which is why the report marks every use of it.
    """
    chain = "|".join(ancestors)
    digest = hashlib.sha256(chain.encode()).hexdigest()[:_HASH_LENGTH]
    return f"{doc}:path:{digest}:{index}"


def layer_uid(doc: str, layer_id: int) -> str:
    """The instance uid of a layer that has a usable ``layer_id``."""
    return f"{doc}:layer:{layer_id}"


def canvas_uid(doc: str) -> str:
    """The uid of a whole-canvas screen; it cannot collide with a layer uid."""
    return f"{doc}:canvas"


def component_uid(unique_id: str) -> str:
    """The component uid of a smart object, deliberately document-free."""
    return f"so:{unique_id}"


def _base36(value: int) -> str:
    if value == 0:
        return "0"
    digits: list[str] = []
    while value:
        value, remainder = divmod(value, 36)
        digits.append(_BASE36[remainder])
    return "".join(reversed(digits))


def item_id(package: str, uid: str) -> str:
    """The FGUI item id: exactly eight base-36 digits of the uid's digest."""
    digest = hashlib.sha256(f"{package}:{uid}".encode()).digest()
    number = int.from_bytes(digest[:8], "big")
    # Exactly eight digits: the plan fixes the width, and a wider id would make
    # the constant name depend on the hash value rather than on the format.
    return _base36(number).rjust(_HASH_LENGTH, "0")[-_HASH_LENGTH:]


#: How many re-hashes a single uid gets before the collision is declared.
MAX_ITEM_ID_ATTEMPTS = 64


class ItemIdCollision(Exception):
    """No free item id could be found for *uid* inside *package* (§9.1)."""

    def __init__(self, package: str, uid: str) -> None:
        super().__init__(f"{package}: {uid} 无法分配唯一的 item id")
        self.package = package
        self.uid = uid


def assign_item_ids(package: str, uids: Iterable[str]) -> dict[str, str]:
    """Map every uid to a unique, equally wide item id inside *package*.

    Collisions are resolved by re-hashing ``package:uid#attempt`` and skipping
    any id already taken, so an id is never derived by rewriting another id's
    digits: a shared numeric tail would collide across collisions groups and
    with any real hash that lands in the same small range.

    The walk is over the sorted uid set, so the result depends on the set and
    not on document order.  The retry count is bounded, so an adversarially
    non-injective hash cannot loop forever; exhausting it raises
    :class:`ItemIdCollision`, which the caller reports as ``ID_COLLISION``.
    """
    used: set[str] = set()
    assigned: dict[str, str] = {}
    for uid in sorted(set(uids)):
        for attempt in range(MAX_ITEM_ID_ATTEMPTS):
            candidate = item_id(package, uid if attempt == 0 else f"{uid}#{attempt}")
            if candidate not in used:
                used.add(candidate)
                assigned[uid] = candidate
                break
        else:
            raise ItemIdCollision(package, uid)
    return assigned


@dataclass
class LayerIds:
    """The result of auditing ``layer_id`` across one document."""

    uids: dict[int, str] = field(default_factory=dict)
    missing: int = 0
    duplicates: dict[int, list[str]] = field(default_factory=dict)
    fallback: bool = False
    count: int = 0

    @property
    def total(self) -> int:
        return self.count or len(self.uids) + self.missing

    @property
    def hit_rate(self) -> float:
        return 1.0 if self.total == 0 else (self.total - self.missing) / self.total


def audit_layer_ids(entries: Iterable[tuple[str, int]]) -> LayerIds:
    """Audit ``(display path, layer_id)`` pairs from one document.

    ``-1`` is the psd-tools sentinel for "no ``lyid`` block"; it is never turned
    into an identity, because every such layer would share ``<doc>:layer:-1``.
    """
    audit = LayerIds()
    seen: dict[int, list[str]] = {}
    for where, layer_id in entries:
        audit.count += 1
        if layer_id < 0:
            audit.missing += 1
            continue
        seen.setdefault(layer_id, []).append(where)
    audit.uids = {layer_id: f"layer:{layer_id}" for layer_id in seen}
    audit.duplicates = {layer_id: where for layer_id, where in seen.items() if len(where) > 1}
    return audit


@dataclass
class DocKeys:
    """docKey allocation plus the one-hop rename migration (§8.3).

    ``previous`` is the ``docs`` section of an earlier ``manifest.json``.  When a
    key disappears and a new key carries the same content hash, the document was
    renamed: the old key is retired into ``renames`` so code constants and i18n
    keys can be migrated, and ``DOC_RENAMED`` is reported.  A hash miss is a new
    document and gets no migration.
    """

    docs: dict[str, dict[str, str]] = field(default_factory=dict)
    renames: list[dict[str, str]] = field(default_factory=list)

    def register(
        self, key: str, path: str, content_hash: str, previous: Mapping[str, Any] | None
    ) -> str:
        """Register *key* and return the key whose references must be migrated."""
        previous_docs = dict((previous or {}).get("docs") or {})
        old_for_hash = {
            old_key: record
            for old_key, record in previous_docs.items()
            if record.get("sha256") == content_hash and old_key != key
        }
        self.docs[key] = {"path": Path(path).as_posix(), "sha256": content_hash}
        for old_key in sorted(old_for_hash):
            if old_key in self.docs:
                continue
            self.renames.append(
                {"from": old_key, "to": key, "sha256": content_hash, "path": Path(path).as_posix()}
            )
            return old_key
        return key

    def payload(self) -> dict[str, Any]:
        return {"docs": dict(sorted(self.docs.items())), "renames": list(self.renames)}


def short_hash(value: str) -> str:
    """Eight hex digits, used where a uid has to fit in a name."""
    return hashlib.sha256(value.encode()).hexdigest()[:8]

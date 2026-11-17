"""Diagnostic codes, severity and the deterministic report (plan v2 §9.1/§9.2).

A diagnostic is never printed ad hoc: every finding is a record with a code, a
severity, the layer it points at and a Chinese message that names the next
action.  The codes are a closed set, so a report can be diffed between runs and
``--check`` can decide an exit status without parsing prose.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

ERROR = "error"
WARNING = "warning"

#: Blocking codes (plan v2 §9.1).  P0 implements the subset its stages can
#: actually decide; codes whose stage has not landed yet cannot be raised.
ERROR_CODES = frozenset(
    {
        "LINK_MISSING",
        "LINK_CYCLE",
        "LINK_DEPTH",
        "SO_UNREADABLE",
        "SO_OWNER_CONFLICT",
        "LAYER_ID_MISSING",
        "LAYER_ID_DUPLICATE",
        # Two files of one kit claim the same layer id.  A kit's uid is
        # ``<package>:layer:<id>`` so that splitting a kit across files keeps
        # every id it hands out (§4); that also makes the id the package's, and
        # two files carrying layer 7 would each think they own one component.
        "LAYER_ID_ACROSS_FILES",
        "MARKER_CONFLICT",
        "ID_COLLISION",
        "EFFECT_UNSUPPORTED",
        # The document's path matches no convention, so nothing says which
        # package it is.  Guessing a name from the file made the same document
        # land in a different package depending on where it was saved.
        "PACKAGE_PATH",
        "SCREEN_NAME_CONFLICT",
        "LINK_SCOPE",
        # A subtree carries adjustment layers *and* state artwork.  Flattening it
        # would merge the states into one picture, and splitting it would change
        # the artist's structure -- so neither is done automatically.
        "ADJUSTMENT_OVER_STATES",
        # `#item` names the item template of a `#list`, so it belongs on one of
        # that list group's direct children.  Anywhere else it is an instruction
        # with no owner: the layer becomes an ordinary component and the marker
        # does nothing.  An error rather than a warning because the product then
        # silently differs from what the name says.
        "LIST_ITEM_ORPHAN",
        # `#comp` makes a group one component of its own.  On a smart object or a
        # pixel layer it is an instruction with no owner -- those become
        # components through a role marker, a shared uid or the library index
        # (2.4.9), and reading `#comp` there is the rule that once turned 330
        # unmarked copies into 330 empty descriptions.
        "COMP_ORPHAN",
        # `#group` asks the writer to keep a grouping layer in the product.  A
        # layer that groups nothing has nothing to keep, so the marker would
        # leave the artist believing one handle now moves the block.
        "GROUP_ORPHAN",
    }
)

#: Non-blocking codes (plan v2 §9.2).  Every one of them must stay visible.
WARNING_CODES = frozenset(
    {
        # A component's copy inside a screen no longer matches the same
        # component's copy in another screen: one of them predates the library
        # change.  Non-blocking on purpose -- the build still produces the
        # library's current definition, so the product is correct; what is wrong
        # is the PSD, and a human has to decide which screen to re-place.
        "LIB_LOCAL_EDIT",
        # A group in a screen has the structure of a library component but its
        # content differs in more than a caption: artwork, a colour, a size.  The
        # build keeps it as a local group rather than drawing the library's
        # version over the artist's edit -- exporting the kit's pixels here would
        # be a wrong product, and the difference itself is what someone has to
        # decide about (revert it, or move it into the library).
        "LIB_COPY_DIVERGED",
        # A group in a screen has the exact structure of *several* library
        # components (the same button in two colours) and the layer name did not
        # pick one.  Kept as a local group for the same reason: picking one at
        # random would be a guess about which colour the designer meant.
        "LIB_AMBIGUOUS",
        # A component id a screen references is not in the library index.  The
        # screen still builds from its own copy (a picture), so this is a gap to
        # close rather than a blocker.
        "LIB_UNKNOWN_COMPONENT",
        # A subtree was rasterised whole because it carries adjustment layers or
        # clipping masks.  The effect is kept (measured: the group raster equals
        # the document render with only that subtree visible), but the decoration
        # inside it is no longer separable in the product.
        "BAKED_ADJUSTMENT",
        # A layer style the renderer cannot draw, so the picture omits it.  Not
        # an error: the layer is exported and looks like itself minus the style,
        # which is the best a tool without Photoshop can do -- but a reader has to
        # know the product is missing something the design shows.
        "EFFECT_NOT_PAINTED",
        # A document's name cannot be a code identifier.  The products build and
        # open anyway; what it costs is that code generation needs a mapping, and a
        # reader has to know that before the interface reaches a programmer.
        "NAME_NOT_IDENTIFIER",
        "RENDER_FALLBACK",
        "BASELINE_STALE",
        "LAYER_ID_FALLBACK",
        "UNKNOWN_MARKER",
        "MARKER_DUPLICATE",
        "SO_OWNER_MOVED",
        "DOC_RENAMED",
    }
)


@dataclass(frozen=True)
class Diagnostic:
    """One finding, ordered by (severity, code, where) for a stable report."""

    code: str
    severity: str
    message: str
    where: str = ""
    detail: dict[str, Any] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        if self.severity == ERROR and self.code not in ERROR_CODES:
            raise ValueError(f"unknown error code: {self.code}")
        if self.severity == WARNING and self.code not in WARNING_CODES:
            raise ValueError(f"unknown warning code: {self.code}")

    @property
    def blocking(self) -> bool:
        return self.severity == ERROR

    def payload(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "where": self.where,
        }
        if self.detail:
            record["detail"] = self.detail
        return record


class Diagnostics:
    """An append-only collector with deterministic ordering on output."""

    def __init__(self) -> None:
        self._items: list[Diagnostic] = []

    def error(self, code: str, message: str, where: str = "", **detail: Any) -> None:
        self._items.append(Diagnostic(code, ERROR, message, where, detail))

    def warning(self, code: str, message: str, where: str = "", **detail: Any) -> None:
        self._items.append(Diagnostic(code, WARNING, message, where, detail))

    def extend(self, items: Iterable[Diagnostic]) -> None:
        self._items.extend(items)

    def drop_where(self, predicate: Any) -> None:
        """Forget findings whose ``where`` the caller declares irrelevant.

        Used for temporary layers: content outside every package is ignored at
        export, so a finding about it would block a build over something the
        product never contains.
        """
        self._items = [item for item in self._items if not predicate(item.where)]

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self):
        return iter(self.items)

    @property
    def items(self) -> list[Diagnostic]:
        """Sorted, de-duplicated findings -- the report's canonical order."""
        unique = {(item.severity, item.code, item.where, item.message): item for item in self._items}
        return [
            unique[key]
            for key in sorted(unique, key=lambda key: (key[0] != ERROR, key[1], key[2], key[3]))
        ]

    @property
    def has_errors(self) -> bool:
        return any(item.blocking for item in self._items)

    def counts(self) -> dict[str, int]:
        counts = {ERROR: 0, WARNING: 0}
        for item in self._items:
            counts[item.severity] += 1
        return counts

    def payload(self) -> dict[str, Any]:
        return {
            "schema": "psd2ui.diagnostics/1",
            "counts": self.counts(),
            "items": [item.payload() for item in self.items],
        }

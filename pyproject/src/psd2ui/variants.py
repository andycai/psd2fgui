"""IR-level variant transforms (design D-5, contract 7).

Variants decide *nothing* about the design; they are an experiment harness.  The
transforms mutate the parsed IR in memory and never touch the source document,
which is what makes "does this depend on layer naming?" an exact test rather
than an approximation.

Only the name vocabulary is imported eagerly, so `psd2ui --help` stays cheap;
the parsed stage is built through :meth:`Stage.from_psd`.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from itertools import count
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:  # pragma: no cover - avoids an import cycle at runtime
    from psd2ui.parse.reader import LayerTree

VARIANT_NAMES: tuple[str, ...] = (
    "scramble-names",
    "hide-layers",
    "inject-duplicates",
    "swap-fonts",
)

#: Deterministic nonsense vocabulary; three syllables encode indices up to 999
#: uniquely, and the name carries no trace of the layer it replaced.
_SYLLABLES = ("ba", "ke", "ro", "mi", "tu", "za", "ne", "vo", "li", "su")

#: hide-layers drops, and inject-duplicates copies, one node in every step.
_SAMPLE_STEP = 5

#: swap-fonts uses this when a document only has one family.  The name is
#: deliberately not installable, so the swap is always observable downstream.
_SINGLE_FONT_SWAP = "ZZ Variant Sans"


def _nonsense(index: int) -> str:
    return "".join(
        _SYLLABLES[(index // len(_SYLLABLES) ** place) % len(_SYLLABLES)] for place in range(3)
    )


@dataclass
class Stage:
    """The mutable IR a variant acts on: the layer tree plus the node records."""

    tree: LayerTree
    text: dict[str, dict[str, Any]] = field(default_factory=dict)
    effects: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    colors: dict[str, dict[str, Any]] = field(default_factory=dict)
    features: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Clone node -> the node it was copied from, filled in by
    #: :func:`inject_duplicates`.  The IR cannot say "this node is a deliberate
    #: copy of that one", so the provenance lives beside it rather than in it.
    duplicate_sources: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_psd(cls, psd: Any) -> Stage:
        """Parse *psd* into the full IR that variants transform."""
        from psd2ui.parse import effects, pixels, reader, text

        tree = reader.read_layers(psd)
        return cls(
            tree=tree,
            text=text.extract(tree),
            effects=effects.extract(tree),
            colors=pixels.extract_colors(tree),
            features=pixels.extract_features(tree),
        )

    def record_sets(self) -> tuple[dict[str, Any], ...]:
        """The node-keyed record maps that must follow structural changes."""
        return (self.text, self.effects, self.colors, self.features)


def _insert_after(mapping: dict[str, Any], key: str, new_key: str, value: Any) -> None:
    items: list[tuple[str, Any]] = []
    for existing_key, existing_value in mapping.items():
        items.append((existing_key, existing_value))
        if existing_key == key:
            items.append((new_key, value))
    mapping.clear()
    mapping.update(items)


def scramble_names(stage: Stage) -> None:
    """Replace every layer name with a deterministic nonsense word.

    Both visible nodes and skipped-hidden names are replaced, so no original
    name survives anywhere in the artifacts.
    """
    counter = count()
    for node in stage.tree.nodes.values():
        node.name = _nonsense(next(counter))
    stage.tree.skipped_hidden = [_nonsense(next(counter)) for _ in stage.tree.skipped_hidden]
    stage.tree.rebuild_payload()


def hide_layers(stage: Stage) -> None:
    """Drop a deterministic sample of the tree, subtree included."""
    tree = stage.tree
    doomed: list[str] = []
    for index, node in enumerate(tree.nodes.values()):
        if index % _SAMPLE_STEP != _SAMPLE_STEP - 1:
            continue
        doomed.append(node.id)
        doomed.extend(child.id for child in tree.descendants_of(node.id))
    if not doomed:
        return

    # A sampled node can also be a descendant of another sampled node, so the
    # same id may not be dropped (or recorded as skipped) twice.
    removed = set(doomed)
    for node_id in dict.fromkeys(doomed):
        node = tree.nodes.pop(node_id)
        tree.skipped_hidden.append(node.name)
        for records in stage.record_sets():
            records.pop(node_id, None)
    # A clone can itself be sampled for removal, or lose the node it copies;
    # either way the record may not name a node the tree no longer has.
    stage.duplicate_sources = {
        clone_id: source_id
        for clone_id, source_id in stage.duplicate_sources.items()
        if clone_id not in removed and source_id not in removed
    }
    for node in tree.nodes.values():
        node.children = [child for child in node.children if child not in removed]
    tree.root = [node_id for node_id in tree.root if node_id not in removed]
    tree.rebuild_payload()


def inject_duplicates(stage: Stage) -> None:
    """Copy a deterministic sample of the pixel nodes as identical siblings.

    Each clone is recorded in :attr:`Stage.duplicate_sources`, which is what
    lets the stage report tell an intentional duplicate from a stale artifact.
    """
    tree = stage.tree
    targets = [
        node
        for index, node in enumerate(tree.nodes.values())
        if node.kind == "pixel" and index % _SAMPLE_STEP == 0
    ]
    if not targets:
        return

    next_index = max(int(node_id[1:]) for node_id in tree.nodes) + 1
    for target in targets:
        clone_id = f"n{next_index:06d}"
        next_index += 1
        clone = copy.copy(target)
        clone.id = clone_id
        clone.children = []
        _insert_after(tree.nodes, target.id, clone_id, clone)
        stage.duplicate_sources[clone_id] = target.id

        siblings = tree.root if target.parent is None else tree.nodes[target.parent].children
        siblings.insert(siblings.index(target.id) + 1, clone_id)

        for records in stage.record_sets():
            if target.id in records:
                records[clone_id] = copy.deepcopy(records[target.id])
    tree.rebuild_payload()


def swap_fonts(stage: Stage) -> None:
    """Rotate every text layer onto a different family from the document."""
    families = sorted({record["font"] for record in stage.text.values() if record.get("font")})
    if not families:
        return
    if len(families) == 1:
        replacements = {families[0]: _SINGLE_FONT_SWAP}
    else:
        replacements = {
            family: families[(index + 1) % len(families)] for index, family in enumerate(families)
        }
    for record in stage.text.values():
        if record.get("font"):
            record["font"] = replacements[record["font"]]


_TRANSFORMS: dict[str, Callable[[Stage], None]] = {
    "scramble-names": scramble_names,
    "hide-layers": hide_layers,
    "inject-duplicates": inject_duplicates,
    "swap-fonts": swap_fonts,
}


def parse_spec(spec: str | None) -> list[str]:
    """Validate a comma separated variant specification."""
    names: list[str] = []
    for item in (spec or "").split(","):
        name = item.strip()
        if name and name not in names:
            names.append(name)
    unknown = [name for name in names if name not in _TRANSFORMS]
    if unknown:
        raise ValueError(
            f"unknown variant(s): {', '.join(sorted(unknown))}; "
            f"known variants: {', '.join(VARIANT_NAMES)}"
        )
    return names


def apply(spec: str | None, stage: Stage) -> list[str]:
    """Apply the transforms named by *spec*, in order; return what was applied."""
    names = parse_spec(spec)
    for name in names:
        _TRANSFORMS[name](stage)
    return names

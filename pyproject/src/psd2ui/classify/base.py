"""Classifier contract and the shared component-tree construction (contract 1/2).

Both classifiers answer the same question with the same output shape, so the
three downstream generators never see the notion of a *mode* (design D-1).
Nothing here scores anything: every threshold and every decision value is data
loaded by :mod:`psd2ui.classify.rules` (design D-3).  A layer's name is not
part of :class:`IrNode`; names live in :attr:`Ir.names`, which an IR can drop
outright so that "no names" is a property of the data (design D-2).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Collection, Mapping, Protocol, Sequence

from psd2ui.uiir import markers

STAGE = "02-classify"
PARSE_STAGE = "01-parse"

COMPONENT_TREE_SCHEMA = "psd2ui.component-tree/3"
CLASSIFICATION_SCHEMA = "psd2ui.classification/1"
UNKNOWN_SCHEMA = "psd2ui.unknown/1"

#: The ten component types the design allows a verdict to take (contract 2).
COMPONENT_TYPES: tuple[str, ...] = (
    "button",
    "checkbox",
    "container",
    "dropdown",
    "image",
    "input",
    "label",
    "scrollview",
    "slider",
    "toggle",
)

#: Types that carry interaction semantics; a degraded node may not use them.
INTERACTIVE_TYPES = frozenset(COMPONENT_TYPES) - {"image", "container"}

#: The two types a degraded verdict falls back to (design D-4).
FALLBACK_TYPES = ("container", "image")

#: Features a verdict may cite; every one is traceable to the design's
#: structural-signature table (contract 2) and every one is measurable, which
#: is what keeps a rule from silently never firing.  The table's
#: `row_col_constancy` is the artifact's split `row_constancy` /
#: `column_constancy`, and `border_width` is the scalar reduction of
#: `border_widths`.
DECISION_FEATURES = frozenset(
    {
        "aspect_ratio",
        "area_ratio",
        "fill_ratio",
        "corner_radius",
        "border_width",
        "border_widths",
        "row_constancy",
        "column_constancy",
        "child_text_count",
        "child_image_count",
        "child_count",
        "fill_vs_parent_delta",
        "kind",
        "name_hint",
    }
)

#: Measured values that have no meaning for a given node stay None, and a
#: predicate reading None simply does not match (see rules.Predicate.matches).
DEFAULT_MEASURE: dict[str, Any] = {
    "aspect_ratio": None,
    "fill_ratio": None,
    "corner_radius": None,
    "border_widths": None,
    "border_width": None,
    "row_constancy": None,
    "column_constancy": None,
    "child_text_count": 0,
    "child_image_count": 0,
    "child_count": 0,
    "fill_vs_parent_delta": None,
}

_COLOR_CHANNELS = 3
_BYTE = 255.0


@dataclass(frozen=True)
class ClassifyOptions:
    """How a classifier should behave for one run (contract 1).

    `confidence_threshold` stays None unless a caller overrides it: the
    authoritative value is data in the rules file, never a literal in code.
    """

    mode: str
    confidence_threshold: float | None = None
    use_name_hints: bool = False


@dataclass(frozen=True)
class IrNode:
    """One layer as the parse stage recorded it, minus its layer name.

    Names live in :attr:`Ir.names` so that an IR can be copied with every name
    removed outright (design D-2).  A node object that never carried a name
    cannot leak one into a rule.
    """

    id: str
    kind: str
    bbox: tuple[int, int, int, int]
    visible: bool
    opacity: int
    children: tuple[str, ...]


@dataclass(frozen=True)
class Ir:
    """The mode-agnostic parse result the classifiers read."""

    canvas: dict[str, Any]
    nodes: Mapping[str, IrNode]
    root: tuple[str, ...]
    features: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    colors: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    names: Mapping[str, str] = field(default_factory=dict)
    parents: Mapping[str, str] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        # Derived, not passed in: a caller cannot forget it, and every copy
        # taken by blank_names()/scrambled() rebuilds it for its own nodes.
        object.__setattr__(
            self,
            "parents",
            {
                child: node_id
                for node_id, node in self.nodes.items()
                for child in node.children
            },
        )

    def order(self) -> list[str]:
        """Every node id in depth-first pre-order, which is the required order."""
        ordered: list[str] = []
        seen: set[str] = set()
        stack = list(reversed(self.root))
        while stack:
            node_id = stack.pop()
            if node_id in seen:
                continue
            seen.add(node_id)
            ordered.append(node_id)
            node = self.nodes.get(node_id)
            if node is not None:
                stack.extend(reversed(node.children))
        return ordered

    def name_of(self, node_id: str) -> str:
        """The layer name, or an empty string when this IR carries no names."""
        return self.names.get(node_id, "")

    def blank_names(self) -> Ir:
        """A copy that carries no layer name at all (design D-2).

        Deleting the name table -- rather than declining to read it later -- is
        what makes "the automatic classifier ignores names" a property of the
        data instead of a promise about the code.
        """
        return replace(self, names={})

    def scrambled(self) -> Ir:
        """A copy whose layer names are replaced by deterministic nonsense."""
        return replace(
            self,
            names={
                node_id: _nonsense(index) for index, node_id in enumerate(self.order())
            },
        )

    def measure(self, node_id: str) -> dict[str, Any]:
        """The structural signature of one node, ready for predicate evaluation."""
        node = self.nodes[node_id]
        values: dict[str, Any] = dict(DEFAULT_MEASURE)
        record = self.features.get(node_id) or {}
        for key in DEFAULT_MEASURE:
            if record.get(key) is not None:
                values[key] = record[key]
        values["kind"] = node.kind
        values["name_hint"] = self.name_of(node_id)
        values["child_count"] = len(node.children)
        values["area_ratio"] = self._area_ratio(node.bbox)
        if values["aspect_ratio"] is None:
            values["aspect_ratio"] = self._aspect_ratio(node.bbox)
        borders = values["border_widths"]
        if isinstance(borders, Mapping):
            values["border_width"] = max(int(width) for width in borders.values())
        values["fill_vs_parent_delta"] = self._fill_vs_parent_delta(node_id)
        return values

    def _area_ratio(self, bbox: Sequence[int]) -> float:
        width = max(0, bbox[2] - bbox[0])
        height = max(0, bbox[3] - bbox[1])
        canvas = int(self.canvas["width"]) * int(self.canvas["height"])
        return width * height / canvas if canvas else 0.0

    def _fill_vs_parent_delta(self, node_id: str) -> float | None:
        """How far the node's own colour sits from its nearest coloured ancestor."""
        mine = self.colors.get(node_id)
        if mine is None:
            return None
        parent_id = self.parents.get(node_id)
        while parent_id is not None:
            other = self.colors.get(parent_id)
            if other is not None:
                return _color_delta(str(mine.get("color")), str(other.get("color")))
            parent_id = self.parents.get(parent_id)
        return None

    @staticmethod
    def _aspect_ratio(bbox: Sequence[int]) -> float | None:
        left, top, right, bottom = bbox
        height = bottom - top
        return None if height == 0 else (right - left) / height


@dataclass(frozen=True)
class Evidence:
    """One readable reason behind a verdict (contract 2, AC-5)."""

    feature: str
    value: Any
    weight: float

    def as_record(self) -> dict[str, Any]:
        return {"feature": self.feature, "value": self.value, "weight": self.weight}


@dataclass(frozen=True)
class Candidate:
    """The score one component type reached for one node (contract 4)."""

    type: str
    score: float
    rules: tuple[str, ...] = ()

    def as_record(self) -> dict[str, Any]:
        return {"type": self.type, "score": self.score, "rules": list(self.rules)}


@dataclass(frozen=True)
class Verdict:
    """What one classifier decided about one node, and why."""

    node: str
    type: str
    confidence: float
    evidence: tuple[Evidence, ...]
    rule: str
    candidates: tuple[Candidate, ...] = ()
    degraded: bool = False
    guess: str | None = None

    def as_record(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "confidence": self.confidence,
            "evidence": [item.as_record() for item in self.evidence],
            "degraded": self.degraded,
        }

    def report_record(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "confidence": self.confidence,
            "rule": self.rule,
            "degraded": self.degraded,
            "candidates": [candidate.as_record() for candidate in self.candidates],
        }

    def unknown_record(self) -> dict[str, Any]:
        runner_up = None
        if len(self.candidates) > 1:
            second = self.candidates[1]
            runner_up = {"type": second.type, "confidence": second.score}
        return {
            "node": self.node,
            "best_guess": self.guess or self.type,
            "confidence": self.confidence,
            "runner_up": runner_up,
            "degraded_to": self.type,
        }


@dataclass(frozen=True)
class ComponentTree:
    """The unified component tree both classifiers produce (contract 2)."""

    mode: str
    canvas: dict[str, Any]
    nodes: Mapping[str, Mapping[str, Any]]
    root: Sequence[str]
    threshold: float
    verdicts: Mapping[str, Verdict] = field(default_factory=dict)
    #: Node ids this tree added itself rather than read from the IR.  The only
    #: such node is the derived screen root (design contract 2).
    derived_ids: tuple[str, ...] = ()

    def order(self) -> list[str]:
        """The node order this tree encodes: depth-first over root/children."""
        ordered: list[str] = []
        seen: set[str] = set()
        stack = list(reversed(list(self.root)))
        while stack:
            node_id = stack.pop()
            if node_id in seen:
                continue
            seen.add(node_id)
            ordered.append(node_id)
            stack.extend(reversed(list(self.nodes.get(node_id, {}).get("children", ()))))
        return ordered

    def unknown(self) -> tuple[Verdict, ...]:
        """The degraded verdicts, in node order (contract 3)."""
        return tuple(
            self.verdicts[node_id]
            for node_id in self.order()
            if self.verdicts.get(node_id, None) is not None and self.verdicts[node_id].degraded
        )


class Classifier(Protocol):
    """The one interface downstream code depends on (contract 1)."""

    def classify(self, ir: Ir, options: ClassifyOptions) -> ComponentTree: ...


def build_tree(
    ir: Ir,
    mode: str,
    verdicts: Mapping[str, Verdict],
    threshold: float,
    *,
    screen: tuple[IrNode, Verdict] | None = None,
    names: Mapping[str, str] | None = None,
) -> ComponentTree:
    """Assemble the component tree from per-node verdicts.

    The command passes the derived screen root and the display names, so the
    written tree is a single-rooted tree carrying a readable name per node
    (design contract 2).  Omitting them keeps the undecorated intermediate tree
    whose root is still the IR's forest; that shape is never written to disk.
    """
    nodes: dict[str, dict[str, Any]] = {}
    derived_ids: tuple[str, ...] = ()
    if screen is not None:
        root_node, root_verdict = screen
        nodes[root_node.id] = _tree_record(
            root_node,
            root_verdict,
            name=names[root_node.id] if names is not None else "Screen",
            layer="",
            derived=True,
        )
        derived_ids = (root_node.id,)
    for node_id in ir.order():
        node = ir.nodes[node_id]
        nodes[node_id] = _tree_record(
            node,
            verdicts[node_id],
            name=names[node_id] if names is not None else (ir.name_of(node_id) or node_id),
            layer=ir.name_of(node_id),
            derived=False,
        )
    return ComponentTree(
        mode=mode,
        canvas=_canvas_record(ir),
        nodes=nodes,
        root=[screen[0].id] if screen is not None else list(ir.root),
        threshold=threshold,
        verdicts=dict(verdicts),
        derived_ids=derived_ids,
    )


def _tree_record(
    node: IrNode,
    verdict: Verdict,
    *,
    name: str,
    layer: str,
    derived: bool,
) -> dict[str, Any]:
    """One component-tree node record, shared by IR nodes and derived nodes."""
    record: dict[str, Any] = {
        "type": verdict.type,
        "confidence": verdict.confidence,
        "evidence": [item.as_record() for item in verdict.evidence],
        "degraded": verdict.degraded,
        "bbox": list(node.bbox),
        "children": list(node.children),
        "name": name,
        "layer": layer,
        "derived": derived,
    }
    # The ``@state`` markers of the layer name are a fact about the input, not a
    # classification; they ride on the record so the generators can wire button
    # states without re-reading names (the marker language, psd-spec §3, is the
    # single authority for the syntax).
    if layer:
        parsed = markers.parse(layer)
        if parsed.states:
            record["states"] = list(parsed.states)
        slot = parsed.markers.get("slot")
        if slot:
            record["slot"] = slot
    return record


def validate_tree(
    tree: ComponentTree,
    expected_order: Sequence[str],
    expected_nodes: Collection[str] | None = None,
    derived: Sequence[str] = (),
) -> None:
    """Raise unless the tree obeys every structural rule of contract 2.

    *expected_nodes* is the IR's node set; passing it is what catches a node the
    tree silently dropped, which a tree-only check cannot see.  *derived* names
    the nodes the tree added itself, so they are excluded from that comparison
    while still being required to be reachable, container-typed and evidenced.
    """
    derived = tuple(derived)
    names: dict[str, str] = {}
    for node_id, record in tree.nodes.items():
        name = record.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{node_id}: name must be a non-empty string")
        if name in names:
            raise ValueError(
                f"{node_id}: duplicate display name {name!r} (already used by {names[name]})"
            )
        names[name] = node_id
        if record["type"] not in COMPONENT_TYPES:
            raise ValueError(f"{node_id}: unknown component type {record['type']!r}")
        if not record["evidence"]:
            raise ValueError(f"{node_id}: evidence must not be empty")
        for item in record["evidence"]:
            if item["feature"] not in DECISION_FEATURES:
                raise ValueError(f"{node_id}: unknown evidence feature {item['feature']!r}")
        if not 0.0 <= float(record["confidence"]) <= 1.0:
            raise ValueError(f"{node_id}: confidence out of range: {record['confidence']}")
        for state in record.get("states", ()):
            if state not in markers.STATES:
                raise ValueError(f"{node_id}: unknown state {state!r}")
        for child in record["children"]:
            if child not in tree.nodes:
                raise ValueError(f"{node_id}: unknown child {child}")
    if len(tree.root) != 1:
        expected = f" (the derived root {derived[0]!r})" if derived else ""
        raise ValueError(f"tree must have exactly one root{expected}, found {len(tree.root)}")
    for node_id in derived:
        record = tree.nodes.get(node_id)
        if record is None:
            raise ValueError(f"derived node {node_id}: missing from the tree")
        if record["type"] != "container":
            raise ValueError(f"{node_id}: derived node must be a container")
        if not record["evidence"]:
            raise ValueError(f"{node_id}: derived node needs non-empty evidence")
    order = tree.order()
    if sorted(order) != sorted(tree.nodes):
        missing = sorted(set(tree.nodes) - set(order))
        raise ValueError(f"tree nodes are not reachable from root: {', '.join(missing)}")
    if expected_nodes is not None:
        covered = set(tree.nodes) - set(derived)
        if covered != set(expected_nodes):
            missing = sorted(set(expected_nodes) - covered)
            extra = sorted(covered - set(expected_nodes))
            raise ValueError(
                f"tree does not cover the IR: missing {missing}, unexpected {extra}"
            )
    if list(order) != list(derived) + list(expected_order):
        raise ValueError(
            "tree node order must equal the derived nodes followed by the IR "
            f"depth-first order: {order[:8]} != {(list(derived) + list(expected_order))[:8]}"
        )


def load_ir(out_dir: str | Path) -> Ir:
    """Read the parse stage's IR from *out_dir* (read-only consumption)."""
    stage_dir = Path(out_dir) / PARSE_STAGE
    layers_path = stage_dir / "layers.json"
    if not layers_path.is_file():
        raise FileNotFoundError(
            f"no {PARSE_STAGE}/layers.json under {out_dir}: run the parse stage first"
        )
    layers = json.loads(layers_path.read_text(encoding="utf-8"))
    nodes = {
        node_id: IrNode(
            id=node_id,
            kind=str(record["kind"]),
            bbox=tuple(int(value) for value in record["bbox"]),
            visible=bool(record.get("visible", True)),
            opacity=int(record.get("opacity", 255)),
            children=tuple(record.get("children", ())),
        )
        for node_id, record in layers["nodes"].items()
    }
    return Ir(
        canvas=dict(layers["canvas"]),
        nodes=nodes,
        root=tuple(layers["root"]),
        features=_layer_map(stage_dir / "features.json"),
        colors=_layer_map(stage_dir / "colors.json"),
        names={
            node_id: str(record.get("name", ""))
            for node_id, record in layers["nodes"].items()
        },
    )


def _layer_map(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return dict(payload.get("layers", {}))


def _canvas_record(ir: Ir) -> dict[str, Any]:
    return {
        "width": int(ir.canvas["width"]),
        "height": int(ir.canvas["height"]),
        "scale": int(ir.canvas["scale"]),
    }


def _color_delta(one: str, other: str) -> float:
    """Largest per-channel difference between two #RRGGBB colours, in 0..1."""
    left = _rgb(one)
    right = _rgb(other)
    return round(max(abs(a - b) for a, b in zip(left, right)) / _BYTE, 4)


def _rgb(color: str) -> tuple[int, ...]:
    text = color.lstrip("#")
    return tuple(int(text[index : index + 2], 16) for index in range(0, _COLOR_CHANNELS * 2, 2))


def _nonsense(index: int) -> str:
    """A deterministic, content-free layer name for the scramble option."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    return "".join(letters[(index // len(letters) ** place) % len(letters)] for place in range(4))

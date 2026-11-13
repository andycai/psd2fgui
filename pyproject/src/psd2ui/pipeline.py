"""The pipeline: its nodes, the pipelines they compose into, and one run.

A **node** answers one question about the document and owns one artifact
directory: ``parse`` writes ``01-parse``, ``classify`` writes ``02-classify``,
``assets`` writes ``03-assets``, and each target node writes its own stage.  A
node declares what it needs (:attr:`Node.requires`) and how it runs
(:attr:`Node.run`); it implements nothing that belongs to another node.

A **target** is a named pipeline -- the ordered nodes that produce one
deliverable: this repository has exactly one, ``fgui``, a FairyGUI project.  A
run selects one or more targets and executes the union of their nodes in
dependency order, so a node that two targets share runs once.  That is the
whole composition rule: there is no second orchestration path, and a
single-node table is a supported run (the debug subcommands are exactly that).

Three things are deliberately not a node's business:

* the **order** is data (``ORDER``) rather than control flow, so a caller can
  inject a failing table and prove that a failure stops the run and names its
  node;
* the **products' locations** are contract (``TARGETS`` and the ``DEFAULT_*``
  directories), so a node never guesses where its output goes;
* the **selection** -- which nodes this run needs -- is the pipeline's answer,
  not a node's.

A node may be **conditional** (:attr:`Node.gate`).  ``ir`` is: the FairyGUI IR
engine reads ``uiir.json`` while the legacy engine reads the classifier's tree,
so the semantic layer runs only for the target and engine that need it.  A
gated-out node is reported as ``skipped``, never as ``ok``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from psd2ui import manifest
from psd2ui.doc_key import doc_key
from psd2ui.ir import serialize

# One level below the repository root: this package lives in pyproject/src, the
# canonical products (artifacts/, fguiproject/) sit at the repository root above
# it.
REPO_ROOT = Path(__file__).resolve().parents[3]

#: Where a document's intermediate artifacts go when the caller names no
#: directory: ``artifacts/<document key>``, one directory per document.
DEFAULT_ARTIFACTS_ROOT = Path("artifacts")

#: The FairyGUI product location contract 1 fixes for a canonical run, and
#: therefore the label the aggregated manifest names that product by.
DEFAULT_FGUI_PROJECT = Path("fguiproject")

#: The classify mode a flagless build uses, matching that stage's own default.
DEFAULT_MODE = "auto"

#: The deliverable a run can ask for.
ALL_TARGETS: tuple[str, ...] = ("fgui",)

OK = "ok"
SKIPPED = "skipped"

FGUI_STAGE = "06-fgui"

REPORT_NAME = "report.json"

#: The artifact directory of each target's stage, used to tell which targets an
#: output directory holds.  ``ir`` is absent on purpose: it writes its records in
#: the output root, and a run may hold them without holding a target.
_TARGET_STAGES: Mapping[str, str] = {
    "fgui": FGUI_STAGE,
}


def default_out_dir(psd_path: str | Path) -> Path:
    """Where one document's intermediate artifacts go: ``artifacts/<key>``."""
    return DEFAULT_ARTIFACTS_ROOT / doc_key(psd_path)


class NodeFailure(Exception):
    """A node failed; the run stops there.

    Covers both a node that reported a non-zero exit code and one that raised:
    from the caller's point of view they are the same event, and both have to
    name the node, because an unnamed failure cannot be acted on.  The message
    carries the node's artifact directory as well, which is the name a reader
    finds on disk.
    """

    def __init__(
        self, node: Node | str, exit_code: int | None = None, detail: str = ""
    ) -> None:
        label = node.label if isinstance(node, Node) else str(node)
        name = node.name if isinstance(node, Node) else str(node)
        reason = f"exit code {exit_code}" if exit_code is not None else detail or "no detail"
        super().__init__(f"node {label} failed ({reason})")
        self.node = name
        self.label = label
        self.stage = node.stage if isinstance(node, Node) else None
        self.exit_code = exit_code
        self.detail = detail


@dataclass(frozen=True)
class Context:
    """Everything every node of one run needs to know.

    The directories are resolved once, here, so no node has to decide where its
    product goes: ``out`` holds the artifacts, and ``fgui_project`` is the agreed
    location of the one target's product.
    """

    src: Path
    out: Path
    targets: tuple[str, ...] = ALL_TARGETS
    mode: str = DEFAULT_MODE
    variant: str | None = None
    fgui_project: Path = DEFAULT_FGUI_PROJECT
    #: Which FairyGUI generator this run uses: "legacy" reads the classifier's
    #: component tree, "ir" reads uiir.json.  Carried on the context because the
    #: ``ir`` node's gate and that stage's function both read it.
    fgui_engine: str = "auto"
    #: The base every layer uid and FGUI item id is derived from (see
    #: ``uiir.identity.doc_key``).  Changing it renames every identity the run
    #: produces, so it is a project constant rather than a per-run preference --
    #: but it has to be nameable, because a CI run and a developer run must agree.
    project_root: Path = Path(".")
    #: Whether the slice may publish a one-direction border.  Carried on the
    #: context because two nodes read it (``assets`` and ``ir``).
    nineslice_single_axis: bool = False
    #: The scanned component library (``index.json``).  When given, a screen's
    #: copied component resolves to the library package that owns it, which is
    #: what lets the product reference a component instead of duplicating it.
    library_index: Path | None = None

    def selects(self, target: str) -> bool:
        """Whether this run was asked for *target*."""
        return target in self.targets


def context(
    src: str | Path,
    *,
    out: str | Path | None = None,
    targets: Iterable[str] | None = None,
    mode: str = DEFAULT_MODE,
    variant: str | None = None,
    fgui_project: str | Path | None = None,
    fgui_engine: str = "auto",
    project_root: str | Path = ".",
    library_index: str | Path | None = None,
    nineslice_single_axis: bool = False,
) -> Context:
    """Resolve one run's directories and options, applying the conventions.

    Every unset location follows a convention rather than requiring a flag:
    ``artifacts/<key>`` for the artifacts and ``fguiproject`` for the editor
    project.  Naming a target that does not exist is an error here, before
    anything is written.
    """
    selected = tuple(dict.fromkeys(ALL_TARGETS if targets is None else targets))
    unknown = [target for target in selected if target not in ALL_TARGETS]
    if unknown:
        raise ValueError(
            f"unknown target {unknown[0]!r}; known targets: {', '.join(ALL_TARGETS)}"
        )
    return Context(
        src=Path(src),
        out=Path(out) if out is not None else default_out_dir(src),
        targets=selected,
        mode=mode,
        variant=variant,
        fgui_project=(
            Path(fgui_project) if fgui_project is not None else DEFAULT_FGUI_PROJECT
        ),
        fgui_engine=fgui_engine,
        project_root=Path(project_root),
        library_index=Path(library_index) if library_index is not None else None,
        nineslice_single_axis=nineslice_single_axis,
    )


# --- the nodes --------------------------------------------------------------
#
# The node functions are imported inside the calls so that the help output does
# not pay for the PSD or FairyGUI stacks (core D-6).  Each one is a thin
# call into the module that owns that work: a node is a contract, not a second
# implementation.


def _parse(run: Context) -> int:
    from psd2ui.parse.pipeline import run_parse

    return run_parse(run.src, run.out, run.variant)


def _classify(run: Context) -> int:
    from psd2ui.commands.classify import run_classify

    return run_classify(run.out, mode=run.mode)


def _assets(run: Context) -> int:
    from psd2ui.commands.assets import run_assets

    return run_assets(run.out, nineslice_single_axis=run.nineslice_single_axis)


def _ir(run: Context) -> int:
    if run.variant is not None:
        # `--variant` is applied inside the parse node, and the semantic layer is
        # a second walk of the document that does not accept a transform.  It
        # used to be reached from inside the FairyGUI stage, where the mismatch
        # was invisible: the IR described the untransformed document while every
        # other artifact described the variant, and the FairyGUI product was
        # generated from the former.  Refuse instead of producing that mixture.
        raise ValueError(
            "the semantic layer does not accept --variant; run the FairyGUI target "
            "with --engine legacy, or drop --variant"
        )
    from psd2ui.commands.uiir import run_uiir

    return run_uiir(
        psd_path=str(run.src),
        out_dir=run.out,
        project_root=run.project_root,
        library_index=run.library_index,
        assets=True,
        nineslice_single_axis=run.nineslice_single_axis,
    )


def _fgui(run: Context) -> int:
    from psd2ui.commands.fgui import run_fgui

    return run_fgui(str(run.out), str(run.fgui_project), engine=run.fgui_engine)


def ir_required(run: Context) -> bool:
    """Whether this run needs the semantic layer (the ``ir`` node).

    Only the FairyGUI target reads the IR, and only one of its engines does: the
    IR engine, or an ``auto`` engine on a document that declares packages with
    ``#screen``/``#lib``.  The legacy engine reads the classifier's tree, so a
    document without markers never pays for a semantic layer it would not use.
    """
    if not run.selects("fgui") or run.fgui_engine == "legacy":
        return False
    if run.fgui_engine == "ir":
        return True
    from psd2ui.commands.fgui import declares_packages

    return declares_packages(str(run.out), project_root=run.project_root)


@dataclass(frozen=True)
class Node:
    """One step of a pipeline: its artifact directory, its dependencies, its call.

    ``stage`` is the directory the node writes under the output directory, or
    None for a node that writes its records in the output root (``ir`` does: the
    semantic layer is one document-wide record, not a numbered stage).
    """

    name: str
    stage: str | None
    requires: tuple[str, ...]
    run: Callable[[Context], int]
    #: Decides whether this run needs the node at all; None means always.
    gate: Callable[[Context], bool] | None = None

    @property
    def label(self) -> str:
        """How a failure names this node: ``parse (01-parse)``."""
        return f"{self.name} ({self.stage})" if self.stage else self.name


NODES: Mapping[str, Node] = {
    node.name: node
    for node in (
        Node("parse", "01-parse", (), _parse),
        Node("classify", "02-classify", ("parse",), _classify),
        Node("assets", "03-assets", ("parse", "classify"), _assets),
        Node("ir", None, ("parse", "classify"), _ir, gate=ir_required),
        Node("fgui", FGUI_STAGE, ("parse", "classify", "assets"), _fgui),
    )
}

#: The order nodes run in, used to order any set of them.  A node always appears
#: after the nodes it requires, so a caller can read the dependency graph here.
ORDER: tuple[str, ...] = ("parse", "classify", "assets", "ir", "fgui")

#: The pipeline of each target: the nodes that produce that one deliverable.
TARGETS: Mapping[str, tuple[str, ...]] = {
    "fgui": ("parse", "classify", "assets", "ir", "fgui"),
}


def resolve(targets: Iterable[str], nodes: Mapping[str, Node] = NODES) -> tuple[Node, ...]:
    """The ordered nodes that produce *targets*, each once.

    The union of the selected targets' pipelines, in :data:`ORDER`.  A selected
    node whose requirement was not selected is an error rather than an implicit
    extra step: a pipeline that silently grows is not the pipeline the caller
    named.
    """
    selected = tuple(dict.fromkeys(targets))
    unknown = [target for target in selected if target not in TARGETS]
    if unknown:
        raise ValueError(
            f"unknown target {unknown[0]!r}; known targets: {', '.join(TARGETS)}"
        )
    names = {name for target in selected for name in TARGETS[target]}
    ordered = [nodes[name] for name in ORDER if name in names]
    for node in ordered:
        missing = [name for name in node.requires if name not in names]
        if missing:
            raise ValueError(
                f"node {node.name} requires {', '.join(missing)}, which no selected "
                f"target provides"
            )
    return tuple(ordered)


def run(
    request: Context, nodes: Sequence[Node] | None = None
) -> dict[str, str]:
    """Run the pipeline for *request* and return each node's status.

    The pipeline is the nodes of the selected targets, or *nodes* when a caller
    injects a table (the end-to-end tests put a failing node in the middle).
    Raises :class:`NodeFailure` naming the first node that failed, whether it
    reported a non-zero exit code or raised; no later node runs, so a partial
    build is never reported as a whole one.  A gated-out node is recorded as
    ``skipped`` and the run continues.
    """
    table = resolve(request.targets) if nodes is None else tuple(nodes)
    statuses: dict[str, str] = {}
    for node in table:
        if node.gate is not None and not node.gate(request):
            statuses[node.name] = SKIPPED
            continue
        try:
            code = node.run(request)
        except NodeFailure:
            raise
        except Exception as error:  # noqa: BLE001 - re-raised below with the node name
            raise NodeFailure(
                node, detail=f"{type(error).__name__}: {error}"
            ) from error
        if code != 0:
            raise NodeFailure(node, code)
        statuses[node.name] = OK

    manifest.aggregate(request.out)
    # The inventory is scoped to the directory, not to this run, and that is the
    # same scope ``manifest.aggregate`` already uses: both read the stage reports
    # present on disk.  Scoping the inventory to the run alone made the two keys
    # describe different things -- a second build of one target into the same
    # directory produced a manifest whose ``stages`` listed five stages while its
    # ``outputs`` listed one (measured).  A replay (``python -m psd2ui.pipeline``)
    # therefore reaches the same inventory a build would.
    recompose_inventory(
        request.out,
        fgui_project=request.fgui_project,
    )
    return statuses


def run_build(
    psd_path: str | Path,
    out_dir: str | Path,
    *,
    mode: str = DEFAULT_MODE,
    variant: str | None = None,
    targets: Iterable[str] | None = None,
    fgui_project: str | Path | None = None,
    fgui_engine: str = "auto",
    nodes: Sequence[Node] | None = None,
) -> dict[str, str]:
    """Compose the pipeline for *targets* and run it, into *out_dir*.

    The shape batch runs and the variant harnesses call; the CLI goes through
    :func:`run` with a resolved :class:`Context` so that the defaults it prints
    are the defaults it runs.
    """
    request = context(
        psd_path,
        out=out_dir,
        targets=targets,
        mode=mode,
        variant=variant,
        fgui_project=fgui_project,
        fgui_engine=fgui_engine,
    )
    return run(request, nodes)


# --- which targets an output directory holds --------------------------------


def present_targets(out_dir: str | Path) -> tuple[str, ...]:
    """The targets whose stage report exists in *out_dir*, in canonical order.

    Read from the reports rather than from the product directories: a products
    directory can exist from an earlier run, while the report is this run's own
    record of having produced it.
    """
    out = Path(out_dir)
    return tuple(
        target
        for target in ALL_TARGETS
        if (out / _TARGET_STAGES[target] / REPORT_NAME).is_file()
    )


# --- the aggregated manifest's product inventory -----------------------------
#
# manifest.aggregate() stays the sole composer of manifest.json: it is what scans
# the stage reports.  This adds the one derived key the acceptance criteria need,
# and it does so through the same serializer, so the file stays byte-identical
# between runs.
#
# Every value is derived from a stage report rather than from the filesystem.
# That is what makes the inventory reproducible: the determinism check replays a
# build into a scratch directory and sends the FairyGUI project to a scratch
# project root on purpose (pointing it at the real one would delete the products
# being verified), so an inventory derived from where the files happen to be
# could never match.


def _report(out_dir: Path, stage: str) -> Mapping[str, Any]:
    """Read the stage's own report, which is where its products are named."""
    path = Path(out_dir) / stage / REPORT_NAME
    if not path.is_file():
        raise ValueError(f"{stage} left no {REPORT_NAME} at {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{stage}: {path} is not a JSON object")
    return payload


def _text(stage: str, report: Mapping[str, Any], field: str) -> str:
    """A path a stage report is expected to carry, or a clear refusal."""
    value = report.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{stage}: its report has no usable {field!r} path")
    return value


def _relative_name(stage: str, recorded: Any) -> str:
    """A product path a report records relative to its own project root."""
    if not isinstance(recorded, str) or not recorded:
        raise ValueError(f"{stage}: the report records an unusable product name {recorded!r}")
    path = PurePosixPath(recorded)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{stage}: the product name {recorded!r} is not a relative path")
    return path.as_posix()


def project_directory(stage: str, report: Mapping[str, Any], *, field: str = "project") -> str:
    """The directory part of a target the report records as a file.

    The FairyGUI stage records its project description file rather than the
    directory, so the label its products sit under is that file's parent.  A
    parent that climbs out of its own tree (``..``) is reduced to its last
    segment, because the aggregated manifest refuses to name a product outside
    the run; the target then reads as its own directory name, the same way the
    UGUI stage names its project.
    """
    recorded = _text(stage, report, field)
    parent = PurePosixPath(recorded).parent
    if parent == PurePosixPath("."):
        return "."
    if ".." in parent.parts:
        return parent.name or "."
    return parent.as_posix()


def _fgui_products(out_dir: Path, fgui_project: Path) -> list[str]:
    """This stage records the description file against the run directory and its
    package files against the project root, so only the file name is reused."""
    report = _report(out_dir, FGUI_STAGE)
    label = project_directory(FGUI_STAGE, report)
    description = _text(FGUI_STAGE, report, "project")
    recorded = [PurePosixPath(description).name]
    recorded += [entry.get("file") for entry in report.get("components", ())]
    recorded += [entry.get("file") for entry in report.get("resources", ())]
    return [label + "/" + _relative_name(FGUI_STAGE, path) for path in recorded]


def output_inventory(
    out_dir: str | Path,
    *,
    fgui_project: str | Path,
    targets: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    """The targets' products, grouped by target and named for the manifest.

    *targets* defaults to the ones whose stage report this output directory
    holds, so a manifest describes the directory it sits in rather than failing
    on a target it never ran.  Pass a set explicitly only to ask a narrower
    question than the directory answers.
    """
    out = Path(out_dir)
    selected = tuple(targets) if targets is not None else present_targets(out)
    readers: Mapping[str, Callable[[Path], list[str]]] = {
        "fgui": lambda root: _fgui_products(root, Path(fgui_project)),
    }
    grouped = {target: readers[target](out) for target in selected}
    return {target: sorted(set(paths)) for target, paths in grouped.items()}


# --- the aggregated manifest's interface entries ----------------------------
#
# The inventory answers what this run produced; the entries answer where a
# person opens it.  Like the inventory they are read out of the stage reports
# rather than discovered on disk, for the same reproducibility reason.


def _fgui_entry(out_dir: Path, fgui_project: Path) -> dict[str, str]:
    """The main component description a reader opens in the editor."""
    report = _report(out_dir, FGUI_STAGE)
    label = project_directory(FGUI_STAGE, report)
    if "screen" not in report:
        raise ValueError(f"{FGUI_STAGE}: its report has no 'screen' entry at all")
    screen = report["screen"]
    if isinstance(screen, Mapping) and screen.get("component"):
        component = _relative_name(FGUI_STAGE, screen.get("component"))
        return {"kind": "component", "path": label + "/" + component}
    # A library-only document (docs/psd-spec.md §2.7) has no interface by
    # design, so the entry is the first component it did describe.  Raising here
    # would fail a build whose every stage succeeded.
    components = report.get("components") or []
    if components and isinstance(components[0], Mapping):
        component = _relative_name(FGUI_STAGE, components[0].get("file"))
        return {"kind": "component", "path": label + "/" + component}
    raise ValueError(f"{FGUI_STAGE}: its report describes no component")


def output_entries(
    out_dir: str | Path,
    *,
    fgui_project: str | Path,
    targets: Iterable[str] | None = None,
) -> dict[str, dict[str, str]]:
    """The one interface entry of each target, grouped by target.

    Every value comes from the stage's own report, and each path is normalized
    with the same helpers the inventory uses, so an entry and its inventory
    counterpart are the same string and can be cross-checked.  A target whose
    report names no entry raises rather than contributing an empty or invented
    path: a missing entry means that target produced no openable interface,
    which is a defect the manifest must surface.
    """
    out = Path(out_dir)
    selected = tuple(targets) if targets is not None else present_targets(out)
    readers: Mapping[str, Callable[[Path], dict[str, str]]] = {
        "fgui": lambda root: _fgui_entry(root, Path(fgui_project)),
    }
    return {target: readers[target](out) for target in selected}


def recompose_inventory(
    out_dir: str | Path,
    *,
    fgui_project: str | Path,
    targets: Iterable[str] | None = None,
) -> Path:
    """Record the product inventory and interface entries of *out_dir*.

    Separate from :func:`run_build` because the determinism check has to apply it
    to a replay it started stage by stage, and the resulting manifest has to be
    the one a build would have written.
    """
    path = Path(out_dir) / manifest.MANIFEST_NAME
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["outputs"] = output_inventory(
        out_dir,
        fgui_project=fgui_project,
        targets=targets,
    )
    payload["entries"] = output_entries(
        out_dir,
        fgui_project=fgui_project,
        targets=targets,
    )
    return serialize.dump_json(payload, path)


def _main(argv: Sequence[str] | None = None) -> int:
    """Record the inventory and entries of an already-replayed output directory.

    The determinism check runs under a plain interpreter, so it cannot import
    this package; it invokes this module instead and the inventory keeps exactly
    one implementation.
    """
    parser = argparse.ArgumentParser(
        prog="python -m psd2ui.pipeline",
        description="record the product inventory in the aggregated manifest",
    )
    parser.add_argument("out_dir", metavar="output-dir")
    parser.add_argument("fgui_project", metavar="fgui-project-dir")
    args = parser.parse_args(argv)
    recompose_inventory(
        args.out_dir,
        fgui_project=args.fgui_project,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through the CLI above
    raise SystemExit(_main(sys.argv[1:]))

"""Registration of the `reverse` subcommand: a FairyGUI project back to PSD.

The forward pipeline has one entry point because it has one order; the reverse
direction does not.  A caller either restores *one* screen to compare against a
design or exports a whole project as a library, and those are different runs with
different outputs -- so this command takes the selection as an argument rather
than guessing it.

Four things it can add to a run, each off unless asked for, because each costs
something the plain run does not:

``--text-layers``
    writes real type layers through PhotoCraft instead of drawing text as a
    picture.  Needs the editor binary, and is the only path on which text stays
    editable.
``--check``
    reopens every product and compares it with the plan it was written from.
``--compare DIR``
    compares each product's merged image with a reference PSD of the same name.
``--all``
    every component of every package, instead of the ones named by ``--screen``.
``--roundtrip``
    feeds each product back through the forward pipeline and compares the
    rebuilt FairyGUI project with the original.  This is the only check that
    measures the restore with a reader that knows nothing about how it was made.

Every run writes ``report.json`` beside the products.  That report is the point:
a restore that only exits zero leaves the reader unable to tell a missing picture
from a substituted font.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from psd2ui.fgui_read import check as check_module
from psd2ui.fgui_read import compare as compare_module
from psd2ui.fgui_read import flatten, model, psd_write, reader
from psd2ui.fgui_read import plan as plan_module
from psd2ui.fgui_read import report as report_module
from psd2ui.fgui_read import roundtrip as roundtrip_module
from psd2ui.fgui_read import text as text_module

STAGE = "07-reverse"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "reverse",
        help="restore a PSD from a FairyGUI editor project",
        description=(
            "Read a FairyGUI editor project (.fairy plus assets/) and write one "
            "PSD per selected component: layers follow the editor's display tree, "
            "a placement becomes a layer group, and text is either drawn as a "
            "picture or written as a real type layer."
        ),
    )
    parser.add_argument(
        "project",
        metavar="project-dir",
        help="FairyGUI editor project directory holding the .fairy file",
    )
    parser.add_argument(
        "--out",
        required=True,
        metavar="output-dir",
        help=f"artifact directory; products go under <out>/{STAGE}/",
    )
    parser.add_argument(
        "--screen",
        action="append",
        default=[],
        metavar="component",
        help=(
            "component description to restore, e.g. Screen.xml; repeatable. "
            "Ignored with --all"
        ),
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="restore every component of every package instead of named ones",
    )
    parser.add_argument(
        "--text-layers",
        action="store_true",
        help=(
            "write text as editable type layers through PhotoCraft; without it "
            "text is drawn as a picture and needs no external tool"
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="reopen each product and compare it with the plan it came from",
    )
    parser.add_argument(
        "--roundtrip",
        action="store_true",
        help=(
            "feed each product back through the forward pipeline and compare the "
            "rebuilt FairyGUI project with the original; slower, and it needs no "
            "Unity"
        ),
    )
    parser.add_argument(
        "--compare",
        default=None,
        metavar="reference-dir",
        help=(
            "directory holding reference PSDs named after each component; each "
            "product's merged image is compared with it and the residue reported"
        ),
    )
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    if not args.all and not args.screen:
        print(
            "psd2ui reverse: name a component with --screen, or pass --all",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        return run_reverse(
            project=args.project,
            out_dir=args.out,
            screens=tuple(args.screen),
            every=args.all,
            text_layers=args.text_layers,
            verify=args.check,
            roundtrip=args.roundtrip,
            reference=args.compare,
        )
    except (OSError, ValueError, KeyError, reader.ReadingError) as error:
        print(f"psd2ui reverse: {error}", file=sys.stderr)
        return EXIT_FAILED


def run_reverse(
    *,
    project: str | Path,
    out_dir: str | Path,
    screens: tuple[str, ...] = (),
    every: bool = False,
    text_layers: bool = False,
    verify: bool = False,
    roundtrip: bool = False,
    reference: str | Path | None = None,
) -> int:
    """Restore the selected components and write the reports; the exit code.

    One is returned when any component could not be restored *or* when a check
    the caller asked for failed -- both are the same thing to a caller: the
    product is not what was asked for.
    """
    reading = reader.read_project(project)
    stage = Path(out_dir) / STAGE
    stage.mkdir(parents=True, exist_ok=True)

    selected = _select(reading, screens, every)
    if not selected:
        raise ValueError("no component matched the selection")
    if text_layers:
        _require_editor()

    failed: list[str] = []
    reports: list[dict[str, object]] = []

    for package, component in selected:
        target = _product_path(stage, package, component)
        report = _restore_one(
            reading,
            component,
            target,
            stage=stage,
            text_layers=text_layers,
            verify=verify,
            roundtrip=roundtrip,
            reference=Path(reference) if reference is not None else None,
            reference_path=_reference_path(reference, package, component),
        )
        reports.append(report.report())
        if not report.complete:
            failed.append(f"{package.dir}/{component.name}")

    summary = {
        "schema": STAGE + "/1",
        "project": reading.project.id,
        "packages": len(reading.project.packages),
        "restored": len(selected),
        "incomplete": failed,
        "ledger": reading.ledger.report(),
        "components": reports,
    }
    _write_summary(stage / "report.json", summary)

    if failed:
        print(
            "psd2ui reverse: restored with gaps: " + ", ".join(failed),
            file=sys.stderr,
        )
    return EXIT_FAILED if failed else EXIT_OK


def _require_editor() -> None:
    """Fail before any product is written when the editor path is asked for.

    Checked once for the whole run rather than per component: a missing binary is
    the same fact for every product, and discovering it after fifty screens have
    been written would leave a directory half in one format and half in another.
    """
    from psd2ui.fgui_read import photocraft_write

    if not photocraft_write.available():
        raise ValueError(
            "--text-layers needs photocraft-cli on PATH; run without it to draw "
            "text as a picture"
        )


def _select(
    reading: reader.Reading, screens: tuple[str, ...], every: bool
) -> list[tuple[model.Package, model.Component]]:
    """The components to restore, each with the package that owns it.

    A component name is not unique across packages -- the demo project carries two
    ``Screen.xml`` in two packages, of different sizes -- so a name alone cannot
    address one product.  A selection is therefore ``Name.xml`` (every package
    that has one) or ``package/Name.xml`` (exactly that one), and the package
    travels with each result because the product's path is derived from it.
    """
    everything = [
        (package, component)
        for package in reading.project.packages
        for component in package.components
    ]
    if every:
        return everything

    chosen: list[tuple[model.Package, model.Component]] = []
    for wanted in screens:
        head, _, tail = wanted.partition("/")
        package_name, component_name = (head, tail) if tail else (None, head)
        matches = [
            (package, component)
            for package, component in everything
            if component.name == component_name
            and (package_name is None or package.dir == package_name or package.name == package_name)
        ]
        if not matches:
            known = sorted({f"{package.dir}/{component.name}" for package, component in everything})
            raise ValueError(
                f"no component named {wanted!r}; the project has {known[:8]}"
                + (" ..." if len(known) > 8 else "")
            )
        for match in matches:
            if match not in chosen:
                chosen.append(match)
    return chosen


def _product_path(
    stage: Path, package: model.Package, component: model.Component
) -> Path:
    """Where one product goes: ``<stage>/<package>/<component>.psd``.

    The package directory is part of the path because a project may hold two
    components of the same name; a flat layout let the second product overwrite
    the first, which is a silent loss of a whole screen.
    """
    return stage / package.dir / f"{component.name.removesuffix('.xml')}.psd"


def _reference_path(
    reference: str | Path | None, package: model.Package, component: model.Component
) -> Path | None:
    """The reference PSD for one component, in the layout the products use.

    ``<reference>/<package>/<name>.psd`` is tried first, then a flat
    ``<reference>/<name>.psd`` so an unambiguous reference directory (one screen)
    does not have to imitate the package layout.
    """
    if reference is None:
        return None
    base = Path(reference)
    nested = base / package.dir / f"{component.name.removesuffix('.xml')}.psd"
    if nested.is_file():
        return nested
    flat = base / f"{component.name.removesuffix('.xml')}.psd"
    return flat if flat.is_file() else None


def _restore_one(
    reading: reader.Reading,
    component: model.Component,
    target: Path,
    *,
    stage: Path,
    text_layers: bool,
    verify: bool,
    roundtrip: bool,
    reference: Path | None,
    reference_path: Path | None,
) -> report_module.RestoreReport:
    findings = text_module.TextFindings()
    walk = flatten.Findings()
    built = plan_module.build(
        reading,
        component,
        text_mode="layers" if text_layers else "raster",
        text_findings=findings,
        findings=walk,
    )

    written = _write(
        built, component, target, stage=stage, text_layers=text_layers
    )

    problems: list[check_module.Problem] = []
    if verify:
        problems = check_module.check(built, target)

    comparison = None
    if reference is not None and reference_path is not None:
        comparison = compare_module.compare(
            compare_module.composite(reference_path),
            compare_module.composite(target),
            regions=report_module.comparison_regions(built),
        )

    loop: list[roundtrip_module.Difference] = []
    if roundtrip:
        loop = roundtrip_module.compare(
            reading,
            _rebuild(target, stage),
            (f"{_package_dir(reading, component)}/{component.name}",),
            font_fallbacks=findings.fallbacks,
        )

    report = report_module.build_report(
        reading,
        component,
        built,
        written,
        text_findings=findings,
        walk_findings=walk,
        pixels=comparison,
        roundtrip=loop,
    )
    if problems:
        report.problems = tuple(str(problem) for problem in problems)
    return report


def _write(
    built: plan_module.Plan,
    component: model.Component,
    target: Path,
    *,
    stage: Path,
    text_layers: bool,
) -> psd_write.WriteReport:
    """Write one product, through the editor when type layers were asked for."""
    if text_layers:
        from psd2ui.fgui_read import photocraft_write

        return photocraft_write.write(
            built,
            target,
            workdir=stage / ".staging" / component.name.removesuffix(".xml"),
            screen=component.name,
        )
    return psd_write.write_plan(built, target, screen=component.name)


def _rebuild(product: Path, stage: Path) -> reader.Reading:
    """Feed *product* back through the forward chain.

    Wanted nodes are named rather than taken from the front of the pipeline, so
    this stays right if the order changes.  The rebuilt project is written under
    the stage directory, so a run never touches the repository's canonical
    products.
    """
    from psd2ui.pipeline import NODES, context

    root = stage / ".roundtrip" / product.stem
    project = root / "fguiproject"
    # The product is a screen, so it has to sit where a screen sits: the package
    # a document belongs to is decided by its path, and a scratch copy under
    # ``.roundtrip/`` would name no package at all.
    placed = root / "screens" / product.name
    placed.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(product, placed)
    run = context(
        placed,
        out=root / "artifacts",
        targets=("fgui",),
        fgui_project=project,
    )
    wanted = ("ir", "fgui")
    for name in wanted:
        code = NODES[name].run(run)
        if code != 0:
            raise ValueError(f"the rebuild failed at {name} (exit code {code})")
    return reader.read_project(project)


def _package_dir(reading: reader.Reading, component: model.Component) -> str:
    for package in reading.project.packages:
        if package.id == component.package:
            return package.dir
    raise ValueError(f"no package with id {component.package!r}")


def _write_summary(path: Path, payload: dict[str, object]) -> None:
    from psd2ui.ir import serialize

    serialize.dump_json(payload, path)

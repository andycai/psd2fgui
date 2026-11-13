#!/usr/bin/env python3
"""Prove that re-running the pipeline reproduces the artifacts byte for byte.

Usage:
    python3 pyproject/scripts/check_determinism.py <output-dir> [--quick]

Both the stages that get re-run and the files that get compared are derived from
the stage directories that are actually present in <output-dir>, so the command
holds for a pipeline of 1..N stages.

Default mode re-runs **every stage present** (oldest first) and compares every
stage directory plus manifest.json. The source document is read from the
manifest already in <output-dir>, and is passed to the first stage only: the
first stage is the one that ingests the document, later stages consume the
artifacts its predecessors wrote.

--quick re-runs only 01-parse and compares only the files inside 01-parse/.
It deliberately does **not** compare manifest.json. After the manifest became a
cross-stage aggregate, the manifest in <output-dir> describes every stage that
has run, while the temporary manifest describes parse alone; the two are not
comparable, and comparing them would make this command report "不一致" on any
multi-stage output no matter how deterministic the pipeline is.

--full adds the target's product directory to the default comparison, because
the stage directories describe a run while the product is the files that run
generated. The FairyGUI stage is replayed into the location its own report
names -- its products keep their place -- so it is compared as a snapshot taken
before the replay against the files the replay left behind.

--full refuses to run (exit code 2) when a product root is missing, for the same
reason the stage replay refuses: an unverifiable tree must never be reported as
一致.

Stages that need more than --out
--------------------------------

Some stages require further arguments (the target generator takes the directory
its products go to). Those values are read out of the stage's own
committed report by the declarative table STAGE_ARGUMENTS below, so adding a
stage means adding a row, not another branch, and no product location is
hardcoded here.

A stage whose arguments cannot be derived stops the run with exit code 2 naming
the stage and the reason. Skipping it would report "一致" for an output
directory that was never fully reproduced.

Each stage is replayed with its own default options, because the artifact
directory does not record the invocation that produced it. The directory under
test must therefore have been produced by that same default invocation: an
output built with a non-default stage option (for example "classify --mode
suffix") cannot be reproduced by a flagless replay and will be reported as
不一致 even though the pipeline itself is deterministic. Rebuild the directory
through the default entry point before checking it.

The manifest the unified entry point writes also carries the product inventory.
When the reference has one, the replay records it the same way -- through the
package's own inventory step -- so the manifest comparison below stays a real
comparison instead of a difference the replay caused by stopping early.

run.json is never compared: it is telemetry, and the design allows it to change
on every run (D-2).

Neither mode degrades silently: if a stage is present it is re-run in full, and
its files are compared. Skipping missing stages to "make it pass" would report
"一致" for an incomplete output directory, which is the one thing this command
must never do.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]

# The Python project (pyproject.toml, uv.lock, src/) lives one level below the
# repository root, so every uv invocation must name it with --project while the
# working directory stays at the repository root, where the products live.
PY_PROJECT = REPO_ROOT / "pyproject"
MANIFEST_NAME = "manifest.json"
RUN_NAME = "run.json"
QUICK_STAGE = "01-parse"

#: A stage directory is "<ordinal>-<name>"; the name is the subcommand.
STAGE_DIRECTORY = re.compile(r"^\d+-")

#: Never compared: telemetry is allowed to differ between runs.
EXCLUDED_NAMES = frozenset({RUN_NAME})

#: The target's product directory, as design D-4 names it. It sits at the
#: repository root rather than inside the output directory: the output directory
#: describes a run, this is the files the run generated.
PRODUCT_ROOTS: Mapping[str, str] = {
    "fgui": "fguiproject",
}

#: The product directories a replay reuses in place, as paths below the
#: repository root.
SNAPSHOT_ROOTS: tuple[str, ...] = tuple(PRODUCT_ROOTS[target] for target in ("fgui",))

_HASH_CHUNK = 65536

#: The report every stage argument is read from, inside its own stage directory.
REPORT_NAME = "report.json"


class StageArgumentError(Exception):
    """A stage needs an argument that its committed report cannot supply."""

    def __init__(self, stage: str, reason: str) -> None:
        super().__init__(f"{stage}: {reason}")
        self.stage = stage
        self.reason = reason


#: Reads one argument out of a stage report: stage name, report, scratch root.
ArgumentReader = Callable[[str, Mapping[str, Any], Path], str]


class ExtraArgument:
    """One required argument a stage needs beside --out.

    *read* is handed the stage directory name, the stage report and a scratch
    root, and returns the value for *flag*. A plain class rather than a
    dataclass: the tests also load this file by path, and a dataclass would try
    to resolve its own annotations before the module is importable by name.
    """

    __slots__ = ("flag", "read")

    def __init__(self, flag: str, read: ArgumentReader) -> None:
        self.flag = flag
        self.read = read


def _report_path(field: str, *, parent: bool = False) -> ArgumentReader:
    """Read *field* from the report as a path, optionally taking its parent.

    The parent form covers the stages that identify themselves by their project
    description file rather than by the directory the generator is pointed at.
    """

    def read(stage: str, report: Mapping[str, Any], scratch: Path) -> str:
        value = report.get(field)
        if not isinstance(value, str) or not value:
            raise StageArgumentError(stage, f"its report has no usable {field!r} path")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts:
            raise StageArgumentError(stage, f"its {field!r} path is not relative to the repository")
        return str(path.parent) if parent else str(path)

    return read


STAGE_ARGUMENTS: Mapping[str, tuple[ExtraArgument, ...]] = {
    "fgui": (ExtraArgument("--project", _report_path("project", parent=True)),),
}


def target_arguments(reference: Path, scratch: Path) -> dict[str, list[str]]:
    """The extra arguments each present target stage is replayed with."""
    found: dict[str, list[str]] = {}
    for stage in stage_directories(reference):
        command = stage_command(stage.name)
        if command in STAGE_ARGUMENTS:
            found[command] = stage_arguments(stage, scratch)
    return found


def _flagged(arguments: Mapping[str, Sequence[str]], stage: str, flag: str) -> str:
    """The value *stage* was replayed with for *flag*."""
    recorded = list(arguments.get(stage, ()))
    if flag not in recorded:
        raise StageArgumentError(stage, f"its replayed command line has no {flag}")
    return recorded[recorded.index(flag) + 1]


def inventory_argv(out_dir: Path, arguments: Mapping[str, Sequence[str]]) -> list[str]:
    """The command that records the replayed run's product inventory.

    The aggregated manifest carries a product inventory that only the
    orchestration can compose -- it is what knows how each stage names its
    products. A candidate manifest without it would differ from the reference for
    a reason the replay did not cause, so the replay ends the way a build does.
    """
    return [
        uv_executable(),
        "run",
        "--project",
        str(PY_PROJECT),
        "python",
        "-m",
        "psd2ui.pipeline",
        str(out_dir),
        _flagged(arguments, "fgui", "--project"),
    ]


def replay_inventory(
    out_dir: Path, arguments: Mapping[str, Sequence[str]]
) -> str | None:
    """Record the inventory of a replayed run; describe the failure, if any."""
    argv = inventory_argv(out_dir, arguments)
    completed = subprocess.run(argv, cwd=REPO_ROOT, check=False)
    if completed.returncode != 0:
        return f"the product inventory (exit {completed.returncode}: {' '.join(argv)})"
    return None


def uv_executable() -> str:
    """Locate uv, which is what knows how to run the project's console script."""
    found = shutil.which("uv")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "uv"
    if fallback.is_file():
        return str(fallback)
    raise SystemExit("check_determinism: uv was not found on PATH")


def stage_directories(root: Path) -> list[Path]:
    """Every stage directory in *root*, in pipeline order."""
    if not root.is_dir():
        raise SystemExit(f"check_determinism: not a directory: {root}")
    return sorted(
        (path for path in root.iterdir() if path.is_dir() and STAGE_DIRECTORY.match(path.name)),
        key=lambda path: path.name,
    )


def stage_command(stage_dir_name: str) -> str:
    """The subcommand for a stage directory: "03-assets" -> "assets"."""
    return STAGE_DIRECTORY.sub("", stage_dir_name)


def stages_to_rerun(root: Path, *, quick: bool) -> list[Path]:
    """The stage directories this run must reproduce."""
    stages = stage_directories(root)
    if quick:
        return [stage for stage in stages if stage.name == QUICK_STAGE]
    return stages


def comparable_files(root: Path, *, quick: bool) -> dict[str, Path]:
    """Map every artifact that must be identical to its path on disk.

    In quick mode the comparison is narrowed to the single re-run stage and
    manifest.json is left out; see the module docstring for why.
    """
    selected: dict[str, Path] = {}

    if not quick:
        manifest = root / MANIFEST_NAME
        if manifest.is_file():
            selected[MANIFEST_NAME] = manifest

    for stage_dir in stages_to_rerun(root, quick=quick):
        for path in sorted(stage_dir.rglob("*")):
            if path.is_file() and path.name not in EXCLUDED_NAMES:
                selected[str(path.relative_to(root))] = path
    return selected


def compare(reference: Path, candidate: Path, *, quick: bool) -> list[str]:
    """Return the differences between two output trees, if any."""
    left = comparable_files(reference, quick=quick)
    right = comparable_files(candidate, quick=quick)

    problems: list[str] = []
    for name in sorted(set(left) | set(right)):
        if name not in left:
            problems.append(f"absent from {reference}: {name}")
        elif name not in right:
            problems.append(f"absent from {candidate}: {name}")
        elif left[name].read_bytes() != right[name].read_bytes():
            problems.append(f"content differs: {name}")
    return problems


class ProductRootError(Exception):
    """A product directory the full comparison needs is not there."""

    def __init__(self, product_root: str, path: Path) -> None:
        super().__init__(f"{product_root}: no product directory at {path}")
        self.product_root = product_root
        self.path = path


def product_files(root: Path, relative: str) -> dict[str, Path]:
    """Every file below *relative* inside *root*, keyed by its relative name."""
    directory = root / relative
    if not directory.is_dir():
        raise ProductRootError(relative, directory)
    return {
        str(path.relative_to(root)): path
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def product_snapshot(root: Path, roots: Sequence[str]) -> dict[str, str]:
    """Hash every file of every named product root, keyed by root-relative name.

    The hashes are what makes the comparison independent of the replay: whatever
    the run does to those directories, the bytes before and after can be compared
    even when the files themselves are overwritten in place.
    """
    snapshot: dict[str, str] = {}
    for relative in roots:
        for name, path in product_files(root, relative).items():
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(_HASH_CHUNK), b""):
                    digest.update(chunk)
            snapshot[name] = digest.hexdigest()
    return snapshot


def product_differences(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    """The product files that changed, vanished or appeared across the replay."""
    problems: list[str] = []
    for name in sorted(set(before) | set(after)):
        if name not in after:
            problems.append(f"absent from the re-run: {name}")
        elif name not in before:
            problems.append(f"only in the re-run: {name}")
        elif before[name] != after[name]:
            problems.append(f"content differs: {name}")
    return problems


def stage_argv(    subcommand: str,
    out_dir: Path,
    *,
    document: str | None = None,
    extra: Sequence[str] = (),
) -> list[str]:
    """The command line that runs *subcommand* into *out_dir*.

    *document* is the PSD path, and only the stage that ingests the document
    receives it; every later stage reads what its predecessors wrote. *extra*
    carries the arguments the stage needs beside --out.
    """
    argv = [uv_executable(), "run", "--project", str(PY_PROJECT), "psd2ui", subcommand]
    if document is not None:
        argv.append(document)
    argv += ["--out", str(out_dir), *extra]
    return argv


def load_report(stage: Path) -> dict[str, Any]:
    """Read a stage's own report, or explain why its arguments cannot be read."""
    path = stage / REPORT_NAME
    if not path.is_file():
        raise StageArgumentError(stage.name, f"its {REPORT_NAME} is missing")
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        reason = f"its {REPORT_NAME} cannot be read: {error}"
        raise StageArgumentError(stage.name, reason) from error
    if not isinstance(report, dict):
        raise StageArgumentError(stage.name, f"its {REPORT_NAME} is not a JSON object")
    return report


def stage_arguments(stage: Path, scratch: Path) -> list[str]:
    """The extra arguments *stage* requires, read from its committed report.

    Raises StageArgumentError when the stage needs arguments but its report is
    missing or does not carry them.
    """
    required = STAGE_ARGUMENTS.get(stage_command(stage.name), ())
    if not required:
        return []
    report = load_report(stage)
    arguments: list[str] = []
    for argument in required:
        arguments += [argument.flag, argument.read(stage.name, report, scratch)]
    return arguments


def rerun_plan(
    stages: Sequence[Path], psd_path: str, out_dir: Path, scratch: Path
) -> list[list[str]]:
    """The commands that reproduce *stages*, in order, inside *out_dir*.

    Raises StageArgumentError if any stage's arguments cannot be derived.
    """
    return [
        stage_argv(
            stage_command(stage.name),
            out_dir,
            document=psd_path if index == 0 else None,
            extra=stage_arguments(stage, scratch),
        )
        for index, stage in enumerate(stages)
    ]


def rerun(stages: Sequence[Path], psd_path: str, out_dir: Path, scratch: Path) -> str | None:
    """Re-run *stages* into *out_dir*.

    Returns a description of the stage that failed, or None when they all
    succeeded. A stage that cannot be re-run means determinism cannot be proven,
    so the caller must not fall back to comparing what did run.
    """
    plan = rerun_plan(stages, psd_path, out_dir, scratch)
    for stage, argv in zip(stages, plan):
        completed = subprocess.run(argv, cwd=REPO_ROOT, check=False)
        if completed.returncode != 0:
            return f"{stage.name} (exit {completed.returncode}: {' '.join(argv)})"
    return None


def build_parser() -> argparse.ArgumentParser:
    """The command line: an output directory, and at most one comparison level."""
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").splitlines()[0],
        epilog=(
            f"default: re-run every stage present and compare every stage directory plus "
            f"{MANIFEST_NAME}. "
            f"--quick: re-run {QUICK_STAGE} only and compare only {QUICK_STAGE}/, without "
            f"{MANIFEST_NAME} (it aggregates all stages, so it is not comparable against a "
            f"single-stage re-run). "
            f"--full: default, plus the products of "
            f"{', '.join(sorted(PRODUCT_ROOTS.values()))}."
        ),
    )
    parser.add_argument("out_dir", metavar="output-dir", help="output directory to verify")
    level = parser.add_mutually_exclusive_group()
    level.add_argument(
        "--quick",
        action="store_true",
        help=(
            f"re-run {QUICK_STAGE} only and compare only {QUICK_STAGE}/; "
            f"{MANIFEST_NAME} is not comparable here and is therefore skipped"
        ),
    )
    level.add_argument(
        "--full",
        action="store_true",
        help="also compare the product directory: fguiproject",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    reference = Path(args.out_dir).resolve()
    manifest_path = reference / MANIFEST_NAME
    if not manifest_path.is_file():
        print(
            f"check_determinism: {reference} has no {MANIFEST_NAME}; run the pipeline first",
            file=sys.stderr,
        )
        return 2

    stages = stages_to_rerun(reference, quick=args.quick)
    if not stages:
        expected = QUICK_STAGE if args.quick else "any <ordinal>-<stage> directory"
        print(
            f"check_determinism: {reference} has no {expected}; nothing to re-run",
            file=sys.stderr,
        )
        return 2

    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    psd_path = manifest_payload["input"]["path"]
    if psd_path.startswith("-"):
        print(
            f"check_determinism: refusing to pass an option-like path: {psd_path}",
            file=sys.stderr,
        )
        return 2

    before: Mapping[str, str] = {}
    if args.full:
        try:
            before = product_snapshot(REPO_ROOT, SNAPSHOT_ROOTS)
        except ProductRootError as error:
            print(
                f"check_determinism: {error}; determinism cannot be proven for {reference}",
                file=sys.stderr,
            )
            return 2

    with tempfile.TemporaryDirectory(prefix="psd2ui-determinism-") as temporary:
        candidate = Path(temporary) / "artifacts"
        scratch = Path(temporary) / "scratch"
        try:
            failed = rerun(stages, psd_path, candidate, scratch)
        except StageArgumentError as error:
            print(
                f"check_determinism: cannot derive the arguments for {error.stage}: "
                f"{error.reason}; determinism cannot be proven for {reference}",
                file=sys.stderr,
            )
            return 2
        if failed is not None:
            print(
                f"check_determinism: cannot re-run {failed}; "
                f"determinism cannot be proven for {reference}",
                file=sys.stderr,
            )
            return 2
        if not args.quick and "outputs" in manifest_payload:
            # The reference was produced by the unified entry point, so its
            # manifest carries the product inventory that entry point records.
            # The replay has to end the same way or the manifest comparison below
            # would report a difference the replay never caused.
            try:
                failed = replay_inventory(candidate, target_arguments(reference, scratch))
            except StageArgumentError as error:
                print(
                    f"check_determinism: cannot record the product inventory of the "
                    f"re-run ({error.stage}: {error.reason}); determinism cannot be "
                    f"proven for {reference}",
                    file=sys.stderr,
                )
                return 2
            if failed is not None:
                print(
                    f"check_determinism: cannot record {failed}; "
                    f"determinism cannot be proven for {reference}",
                    file=sys.stderr,
                )
                return 2
        problems = compare(reference, candidate, quick=args.quick)
        if args.full:
            problems += product_differences(
                before, product_snapshot(REPO_ROOT, SNAPSHOT_ROOTS)
            )

    if problems:
        print(f"determinism check: 不一致 ({len(problems)} problem(s))", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    checked = len(comparable_files(reference, quick=args.quick))
    if args.full:
        checked += len(product_snapshot(REPO_ROOT, SNAPSHOT_ROOTS))
    replayed = ", ".join(stage.name for stage in stages)
    print(f"determinism check: 一致 ({checked} files byte-identical; re-ran {replayed})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

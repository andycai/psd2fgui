"""Registration of the `uiir` subcommand: the FGUI semantic layer (plan v2 §8).

P0 stops at the UI IR: it parses, resolves links, assigns stable identity, draws
the package graph and reports.  It deliberately does not write a FairyGUI
project -- that is P1 -- so this command can be run in CI on every commit
without touching the editor project.

`--check` means "report only": diagnostics are printed and the exit status is
non-zero when any of them blocks.  Without it the same artifacts are written and
the same verdict decides the exit status, because an ignored error would
otherwise leave a half-valid IR on disk.

Render and baseline verdicts are produced *before* anything is written: they add
their own diagnostics (`RENDER_FALLBACK`, and a blocking `BASELINE_STALE` when
baseline A fails), and a manifest frozen before them would claim a clean run
whose pictures came from the fallback backend.
"""

from __future__ import annotations

import argparse
import sys
import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from psd2ui import structure
from psd2ui.ir import serialize
from psd2ui.uiir import assets as asset_slice
from psd2ui.uiir import build, fidelity, render

#: Where a run parks the previous screen reports while it writes its own.  The
#: leading dot and the suffix keep it out of the way of anything a user would name.
SCREEN_STASH = ".screen.previous"

#: The layout report, kept beside the IR.  A separate file rather than more
#: entries in diagnostics.json: §7.2/§7.3 and §7.4 are separate closed sets.
LAYOUT_NAME = "spec.json"

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_USAGE = 2


def _read_library(path: str | Path | None) -> Any:
    """The library index, or None when the caller named none.

    A named-but-unreadable index is an error rather than a silent None: the caller
    asked for library awareness, and quietly building without it would give a
    different component graph than the one they asked to see.
    """
    if path is None:
        return None
    from psd2ui import library

    return library.load(path)


class UsageError(Exception):
    """A value the user supplied is wrong (unknown screen, bad name for a file).

    It is decided against the parsed document, so it cannot be checked by the
    argument parser; it still deserves the usage exit code, because nothing about
    the build is wrong.
    """


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "uiir",
        help="build the zero-naming UI IR and its package graph",
        description=(
            "Parse a PSD into the FGUI semantic layer: stable identity, smart "
            "object links, screens and packages, plus the diagnostics that "
            "decide whether the result may be generated from."
        ),
    )
    parser.add_argument("psd_path", metavar="psd-path", help="path to the source .psd file")
    parser.add_argument(
        "--out",
        default=None,
        metavar="output-dir",
        help="artifact directory; required unless --check is given (--check writes nothing)",
    )
    parser.add_argument(
        "--project",
        default=None,
        metavar="ui_project.json",
        help="optional project configuration; defaults are used when absent",
    )
    parser.add_argument(
        "--library-index",
        default=None,
        metavar="index.json",
        help=(
            "component library index written by `psd2ui library`; when given, a "
            "component id the index knows is owned by that library package and is "
            "resolved by id rather than by uuid, so screens carrying copies of the "
            "same component share one definition"
        ),
    )
    parser.add_argument(
        "--project-root",
        default=".",
        metavar="dir",
        help="repository root the document keys are relative to (default: cwd)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="report diagnostics and exit status without writing artifacts "
        "(cannot be combined with --render, a baseline or --screen)",
    )
    parser.add_argument(
        "--backend",
        choices=(render.PSD_TOOLS, render.PHOTOSHOP),
        default="psd_tools",
        help="requested renderer; a missing Photoshop is reported as RENDER_FALLBACK",
    )
    parser.add_argument(
        "--strict-structure",
        action="store_true",
        help=(
            "make the layout findings of docs/psd-spec.md §2.7 block the run; "
            "without it they are reported and the exit status follows the "
            "pipeline diagnostics alone"
        ),
    )
    parser.add_argument(
        "--nineslice-single-axis",
        action="store_true",
        help=(
            "with --assets, also publish a border that is safe for one stretch "
            "direction only (a zero inset on the other); the asset then must not "
            "be resized along that axis"
        ),
    )
    parser.add_argument(
        "--assets",
        action="store_true",
        help=(
            "export one PNG per distinct picture and record the slice in "
            "uiir.json's assets block; hidden state artwork (@down/@over, #keep) "
            "is included, because that is how a state layer is drawn"
        ),
    )
    parser.add_argument(
        "--render",
        action="store_true",
        help="export one PNG per layer and write render/render.json",
    )
    parser.add_argument(
        "--baseline-a",
        default=None,
        metavar="dir",
        help="previous render directory for the blocking same-backend baseline",
    )
    parser.add_argument(
        "--baseline-b",
        default=None,
        metavar="dir",
        help="Photoshop render directory for the non-blocking drift report",
    )
    parser.add_argument(
        "--screen",
        action="append",
        default=[],
        dest="screens",
        metavar="name=path",
        help=(
            "compare one screen with a picture of the generated screen at the design "
            "resolution (PNG), and write screen/<name>.json plus <name>-diff.png.  "
            "The truth is the merged picture the PSD stores, so this needs no "
            "Photoshop; the value psd_tools re-renders the canvas with psd-tools "
            "instead of reading a picture, and exports no per-layer PNG"
        ),
    )
    parser.add_argument(
        "--screen-threshold",
        type=int,
        default=fidelity.DEFAULT_THRESHOLD,
        metavar="0-255",
        help=(
            "per-channel delta above which a pixel counts as different "
            f"(default: {fidelity.DEFAULT_THRESHOLD}; the report also carries the curve)"
        ),
    )
    parser.set_defaults(handler=_run)


def parse_screens(values: Iterable[str]) -> tuple[dict[str, str], str | None]:
    """``["demo=shot.png"]`` -> ``{"demo": "shot.png"}``, or a usage problem."""
    screens: dict[str, str] = {}
    for value in values:
        name, separator, target = value.partition("=")
        if not separator or not name or not target:
            return {}, f"--screen 需要 <界面名>=<png 路径> 或 <界面名>=psd_tools；收到：{value}"
        if name in screens:
            return {}, f"--screen 重复给出了界面 {name}"
        screens[name] = target
    return screens, None


def _run(args: argparse.Namespace) -> int:
    # Optional flags read through their defaults, in one place.  A caller that
    # builds a namespace by hand -- several tests do, to pin one flag's effect --
    # predates any flag added later, and failing on the absent attribute would
    # report a test fixture's age as a defect of the command.
    args.assets = getattr(args, "assets", False)
    args.nineslice_single_axis = getattr(args, "nineslice_single_axis", False)
    args.library_index = getattr(args, "library_index", None)
    args.strict_structure = getattr(args, "strict_structure", False)
    if not args.check and not args.out:
        print("psd2ui uiir: 需要 --out（或 --check 只检查）", file=sys.stderr)
        return EXIT_USAGE
    if args.check and args.out:
        # --check promises "write nothing"; --out asks for a directory.  Silently
        # ignoring one of them is the ambiguity R2-4 was about, one level up.
        print(
            "psd2ui uiir: --check 与 --out 互斥；只检查时不要给输出目录",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if args.check and (args.render or args.baseline_a or args.baseline_b or args.screens):
        # Refusing beats silently dropping them: the same command would then
        # return 0 under --check and 1 without it.
        print(
            "psd2ui uiir: --check 不能与 --render/--baseline-a/--baseline-b/--screen 同用；"
            "请给出 --out 并去掉 --check",
            file=sys.stderr,
        )
        return EXIT_USAGE
    screens, problem = parse_screens(args.screens)
    if problem:
        print(f"psd2ui uiir: {problem}", file=sys.stderr)
        return EXIT_USAGE
    if not 0 <= args.screen_threshold <= 255:
        # Range first: it is the more specific complaint, and reporting "only with
        # --screen" for an out-of-range number sends the user looking at the wrong
        # flag.
        print("psd2ui uiir: --screen-threshold 必须在 0-255 之间", file=sys.stderr)
        return EXIT_USAGE
    if args.screen_threshold != fidelity.DEFAULT_THRESHOLD and not screens:
        # Same rule as --check: a flag that would be silently ignored is a usage
        # error, not a no-op, or the user cannot tell whether it took effect.
        print("psd2ui uiir: --screen-threshold 只能与 --screen 同用", file=sys.stderr)
        return EXIT_USAGE
    try:
        return run_uiir(
            psd_path=args.psd_path,
            out_dir=args.out,
            project_file=args.project,
            project_root=args.project_root,
            library_index=args.library_index,
            check_only=args.check,
            backend=args.backend,
            render_layers=args.render,
            assets=args.assets,
            nineslice_single_axis=args.nineslice_single_axis,
            strict_structure=args.strict_structure,
            baseline_a=args.baseline_a,
            baseline_b=args.baseline_b,
            screens=screens,
            threshold=args.screen_threshold,
        )
    except UsageError as error:
        print(f"psd2ui uiir: {error}", file=sys.stderr)
        return EXIT_USAGE
    except (OSError, ValueError) as error:
        print(f"psd2ui uiir: {error}", file=sys.stderr)
        return EXIT_BLOCKED


def run_uiir(
    *,
    psd_path: str | Path,
    out_dir: str | Path | None,
    project_file: str | Path | None = None,
    project_root: str | Path = ".",
    library_index: str | Path | None = None,
    check_only: bool = False,
    backend: str = "psd_tools",
    render_layers: bool = False,
    assets: bool = False,
    nineslice_single_axis: bool = False,
    strict_structure: bool = False,
    baseline_a: str | Path | None = None,
    baseline_b: str | Path | None = None,
    screens: Mapping[str, str] | None = None,
    threshold: int = fidelity.DEFAULT_THRESHOLD,
) -> int:
    """Build the IR, write it when asked, and return the exit status."""
    if check_only and (screens or render_layers or assets or baseline_a or baseline_b):
        # Same rule as the CLI flag parser: a switch that would be silently
        # dropped is a usage error, or the caller cannot tell whether it ran.
        raise UsageError(
            "--check 不能与 --assets/--screen/--render/基线同用；请给出输出目录并去掉只检查"
        )
    previous = None if out_dir is None else build.read_previous_manifest(out_dir)
    result = build.build(
        psd_path,
        project_root=project_root,
        project_file=project_file,
        previous_manifest=previous,
        backend=backend,
        library_index=_read_library(library_index),
    )
    written_to = None if check_only else out_dir
    # Decided once, before any file is written, and the decoded candidates are kept
    # so the comparison measures the bytes that passed this check.
    decoded = (
        require_screens(result.documents[0], screens)
        if screens and written_to is not None
        else {}
    )
    if written_to is not None:
        out = Path(written_to)
        # The first thing that can refuse is decided before any file is written:
        # a document with no merged picture has no whole-screen truth, and saying
        # so after a full per-layer render would leave a directory that is neither
        # this run nor the last one.
        picture = require_merged_picture(result.documents[0]) if screens else None
        # Park the previous run's reports before writing anything, and restore them
        # if this run fails: a rename is cheap and either works or refuses now,
        # while deleting early destroys the evidence a failed run would leave
        # behind and deleting late leaves a half-this-run directory when it fails.
        clear_screen_reports(out)
        try:
            # A screen comparison needs the merged picture and nothing else, so it
            # does not trigger the per-layer export: 38 PNGs nobody asked for is
            # not a cost a report should carry.
            # Sliced before the IR is written, so the artifact and the files it
            # names cannot disagree about what exists.
            if assets:
                # Every document the run read, not only the root: a kit pulled
                # in to resolve a copied component needs its pictures too, or the
                # library's components are structure with nothing to draw.
                result.payload["assets"] = asset_slice.slice_documents(
                    result.documents, out, allow_single_axis=nineslice_single_axis
                )
            rendered = None
            if render_layers or baseline_a or baseline_b:
                rendered = _render(
                    result,
                    out,
                    backend=backend,
                    baseline_a=baseline_a,
                    baseline_b=baseline_b,
                    picture=picture,
                )
            if screens:
                if rendered is not None:
                    reference = require_reference(rendered.reference, "渲染阶段")
                    reference_dir = build.RENDER_DIRNAME
                else:
                    reference = _reference(result, out, picture)
                    reference_dir = "screen"
                _screens(
                    result,
                    out,
                    screens,
                    reference=reference,
                    reference_dir=reference_dir,
                    picture=picture,
                    decoded=decoded,
                    threshold=threshold,
                )
        except BaseException:
            restore_stashed_reports(out)
            raise
        # Outside the rollback: this is cleanup of the *previous* run, and its
        # failure must not turn a successful run into a failed one -- rolling back
        # here would delete this run's reports and put the old ones back.
        try:
            drop_stashed_reports(out)
        except ValueError as error:
            # No promise that the next run fixes it: this failure is usually
            # permissions or a held handle, which recurs.
            print(f"提示：{error}；若持续出现请手动删除该目录", file=sys.stderr)

    for item in build.iter_diagnostics(result):
        marker = "错误" if item.blocking else "警告"
        where = f" [{item.where}]" if item.where else ""
        print(f"{marker} {item.code}{where}: {item.message}", file=sys.stderr)
    print(build.summarize(result), file=sys.stderr)

    # The layout rules are a different question from "can this be built", so they
    # are answered separately and labelled: the same document can be buildable and
    # not production-ready.  Reported always, blocking only on request, because
    # the committed sample is buildable by design and fails these rules.
    layout = _layout_findings(result.documents[0])
    _report_layout(layout, strict=strict_structure)
    if written_to is not None:
        build.write(result, written_to)
        serialize.dump_json(
            {
                "schema": structure.SCHEMA,
                "strict": strict_structure,
                "files": [
                    {
                        "path": str(Path(psd_path)),
                        "status": layout.status,
                        "ok": not layout.failed(strict=strict_structure),
                        "issues": [issue.payload() for issue in layout.issues],
                    }
                ],
                "summary": {
                    "files": 1,
                    "passed": 0 if layout.failed(strict=strict_structure) else 1,
                    "failed": 1 if layout.failed(strict=strict_structure) else 0,
                    "errors": len(layout.errors),
                    "warnings": len(layout.warnings),
                },
            },
            Path(written_to) / LAYOUT_NAME,
        )
    if strict_structure and layout.failed(strict=True):
        return EXIT_BLOCKED
    return EXIT_OK if result.ok else EXIT_BLOCKED


def _layout_findings(document: Any) -> "structure.FileResult":
    """The §2.7 findings for a document this run already parsed."""
    psd = getattr(document, "psd", None)
    if psd is None:
        return structure.FileResult(Path(document.source))
    return structure.check_layers(psd, path=Path(document.source))


def _report_layout(finding: "structure.FileResult", *, strict: bool) -> None:
    """Print the layout verdict as its own section, never mixed with the above."""
    if not finding.issues:
        print("规范检查（docs/psd-spec.md §2.7）：通过", file=sys.stderr)
        return
    blocked = "（阻断：--strict-structure）" if strict else "（不阻断：加 --strict-structure）"
    print(
        f"规范检查（docs/psd-spec.md §2.7）：{len(finding.errors)} 错误、"
        f"{len(finding.warnings)} 警告{blocked}",
        file=sys.stderr,
    )
    for issue in finding.issues:
        where = f" [{issue.where}]" if issue.where else ""
        print(f"  {issue.severity} {issue.code}{where}: {issue.message}", file=sys.stderr)


def _render(
    result: build.Built,
    out: Path,
    *,
    backend: str,
    baseline_a: str | Path | None,
    baseline_b: str | Path | None,
    picture: Any = None,
) -> render.RenderResult:
    """Render, then fold every verdict back into the report before it is written."""
    from psd2ui.ir import serialize

    rendered = render.render(
        result.documents[0],
        out / build.RENDER_DIRNAME,
        backend=backend,
        diags=result.diagnostics,
        picture=picture,
    )
    # The manifest must name the backend that produced the pixels, not the one
    # that was asked for: a silent fallback would mislabel every later cache key.
    result.backend = rendered.backend
    result.payload["project"]["backend"] = rendered.backend
    if baseline_a:
        verdict = render.compare_same_backend(baseline_a, rendered)
        serialize.dump_json(verdict, out / "baseline-a.json")
        if not verdict["passed"]:
            result.blocked = True
            result.diagnostics.warning(
                "BASELINE_STALE",
                "基线 A 未通过，本次构建不可交付："
                f"{len(verdict['offenders'])} 个图层超差，"
                f"{len(verdict['missing_layers'])} 个缺失，"
                f"{len(verdict['added_layers'])} 个新增",
                result.documents[0].doc_key,
                offenders=[item["uid"] for item in verdict["offenders"][:10]],
            )
    if baseline_b:
        report = render.compare_backends(baseline_b, rendered)
        serialize.dump_json(report, out / "baseline-b.json")
    return rendered


def require_merged_picture(document: Any) -> Any:
    """The merged picture, refused before anything is written when there is none.

    Returns the decoded picture so the caller can hand it to both the export and
    the comparison: decoding it three times cost a quarter of a comparison run.
    """
    from psd2ui.uiir import fidelity

    picture = fidelity.preview_picture(document.psd)
    if picture is None:
        raise ValueError(
            "该 PSD 没有合并预览图（Photoshop 存盘时未开启“最大兼容”），无法得到整屏真值"
        )
    return picture


def require_screens(
    document: Any, screens: Mapping[str, str]
) -> dict[str, tuple[fidelity.Candidate, Any]]:
    """Refuse a bad ``--screen`` value before anything is written, and keep the pixels.

    Everything a user can get wrong about the argument is decided here, up front:
    a name the document does not have, a name that cannot be a file name, a
    candidate picture that is missing, unreadable, deeper than 8 bits per channel,
    or not the screen's size.  Refusing after the render would leave an artifact
    directory that is half this run and half the previous one, and the size
    mismatch in particular is cheap to see now and impossible to explain later.

    Each candidate's decoded picture and fingerprint come back out so the
    comparison measures and names *these* bytes: opening the path again for either
    would leave a window in which the file changes between being judged and being
    measured, and a 16-bit replacement slipping in there reproduces exactly the
    false "99% difference" this check exists to stop.
    """
    from psd2ui.uiir import fidelity

    decoded: dict[str, tuple[fidelity.Candidate, Any]] = {}

    known = {screen.name: screen for screen in document.screens}
    unknown = sorted(set(screens) - set(known))
    if unknown:
        raise UsageError(
            "没有名为 " + "、".join(unknown) + " 的界面；本文件有：" + "、".join(sorted(known))
            + "（只支持入口 PSD 的界面；链接文档里的界面不在 --screen 范围内）"
        )
    for name, source in sorted(screens.items()):
        if Path(name).name != name or name in {".", ".."}:
            raise UsageError(f"界面名不能用作文件名：{name}")
        if source == fidelity.PSD_TOOLS:
            continue
        path = Path(source)
        if not path.is_file():
            raise UsageError(f"候选截图不存在：{source}")
        box = fidelity.crop_box(document, known[name])
        width, height = box[2] - box[0], box[3] - box[1]
        try:
            # One call for "judge the bit depth, then decode fully": the two steps
            # share an ordering requirement that an API split makes easy to break.
            candidate, image = fidelity.open_candidate(path)
        except fidelity.CandidateUnreadable as error:
            # Pillow's message is English and mentions neither the flag nor the
            # argument; this one says what to fix.
            raise UsageError(f"候选截图无法读取：{source}（{error}）") from error
        if candidate.problem:
            raise UsageError(
                f"候选截图不符合比对前提：{source} 的{candidate.problem}；"
                "请导出 8 位 sRGB（RGB/RGBA/灰度），不做自动换算"
            )
        if candidate.size != (width, height):
            actual = candidate.size
            # Reported here rather than after the render, and never scaled: a
            # resized comparison would turn a geometry error into a colour one.
            raise ValueError(
                f"候选图尺寸与界面不一致：界面 {width}x{height}，候选 {actual[0]}x{actual[1]}；"
                "请按设计分辨率重新截图，不做缩放比对"
            )
        decoded[name] = (candidate, image)
    return decoded


def _candidate_record(
    source: str,
    root: Path,
    *,
    mode: str = "",
    size: tuple[int, int] | None = None,
    sha256: str = "",
) -> dict[str, Any]:
    """Where the candidate picture came from, recorded portably.

    A path relative to the project root is what a committed artifact may carry;
    anything outside it degrades to the file name, like every other report here.
    """
    if source == fidelity.PSD_TOOLS:
        # The renderer version rides along: a release that starts painting a style
        # would move this candidate's number, and a report that does not name it
        # cannot be reproduced.
        record: dict[str, Any] = {
            "source": fidelity.PSD_TOOLS,
            "renderer_version": fidelity.renderer_version(),
        }
        if size is not None:
            record["size"] = list(size)
        return record
    path = Path(source)
    try:
        shown = path.resolve().relative_to(root.resolve()).as_posix()
        base = "project"
    except ValueError:
        # Outside the project the report cannot name a portable path, so it says
        # so instead of claiming `project` for a bare file name.
        shown = path.name
        base = "none"
    # `sha256` comes from the bytes that were measured.  The fallback to hashing
    # the path is gone on purpose: it is the exact failure this guards against, and
    # it would name a file the numbers never described, silently.
    if not sha256:
        raise ValueError(f"候选 {shown} 缺少测量时的 sha256，无法写出可信的报告")
    record = {"source": "file", "file": shown, "base": base, "sha256": sha256}
    if mode:
        record["mode"] = mode
    if size is not None:
        record["size"] = list(size)
    return record


def clear_screen_reports(out: Path) -> None:
    """Take the previous run's screen reports out of the way, before any writing.

    Two things have to be true at once, and they pull in opposite directions:

    * a report whose truth picture is about to be replaced must not survive;
    * a run that fails must not have destroyed the previous run's evidence.

    Both hold if the *rename* happens first and the delete happens after the
    writing succeeded: a rename either works (the reports are out of the way, and
    can be restored if the rest fails) or fails cheaply, before anything was
    written.  Deleting first and hoping the rest works is what left a directory
    that was half this run and half the last one.
    """
    directory = out / "screen"
    # `exists()` is False for a dangling symlink, and leaving one in place makes
    # every later run fail on `mkdir` -- the same "leftover blocks everything"
    # shape this function exists to prevent, one level out.
    if not directory.exists() and not directory.is_symlink():
        return
    stash = out / SCREEN_STASH
    # Separate the two failures so the message names the path that actually
    # failed: a leftover stash can be a symlink or a plain file, which `rmtree`
    # refuses, and reporting the `screen/` path for that sends the reader to the
    # wrong place.
    if stash.exists() or stash.is_symlink():
        try:
            _remove(stash)
        except OSError as error:
            raise ValueError(f"无法删除上一轮的暂存目录：{stash}（{error}）") from error
    try:
        directory.rename(stash)
    except OSError as error:
        raise ValueError(f"无法清理上一轮的界面报告：{directory}（{error}）") from error


def _remove(path: Path) -> None:
    """Delete a file, a symlink or a directory tree -- whatever is at *path*."""
    if path.is_symlink() or not path.is_dir():
        path.unlink()
    else:
        shutil.rmtree(path)


def drop_stashed_reports(out: Path) -> None:
    """Delete the previous run's reports once this run has written its own."""
    stash = out / SCREEN_STASH
    if not stash.exists() and not stash.is_symlink():
        return
    try:
        _remove(stash)
    except OSError as error:
        raise ValueError(f"无法删除上一轮的界面报告：{stash}（{error}）") from error


def restore_stashed_reports(out: Path) -> None:
    """Put the previous run's reports back after a failure, so nothing is lost."""
    stash = out / SCREEN_STASH
    directory = out / "screen"
    # Same predicate as `clear_screen_reports`: a dangling symlink is a stash this
    # run parked, and `exists()` alone would skip restoring it.
    if not stash.exists() and not stash.is_symlink():
        return
    try:
        # `_remove`, like the other two: a plain `rmtree` refuses a symlink and the
        # failure would be swallowed below, leaving the stash neither restored nor
        # cleaned.
        if directory.exists() or directory.is_symlink():
            _remove(directory)
        stash.rename(directory)
    except OSError:
        # Best effort: the caller is already reporting a failure, and a second
        # exception would replace the real reason with this one.
        pass


def require_reference(reference: fidelity.Reference | None, stage: str) -> fidelity.Reference:
    """A missing reference after the picture was proven to exist is a bug, not input.

    Raised as ``ValueError`` so the CLI reports one Chinese line instead of a
    traceback: ``_run`` prints it and returns the blocked exit code.
    """
    if reference is None:
        raise ValueError(f"{stage}没有写出整屏真值（内部不变量被破坏）")
    return reference


def _reference(result: build.Built, out: Path, picture: Any) -> fidelity.Reference:
    """Export the merged picture a screen comparison reads, under ``screen/``.

    A comparison run that did not ask for pixels writes its truth next to its own
    reports, never into ``render/``: that directory belongs to ``--render``, and
    overwriting ``render/reference.png`` while leaving ``render/render.json`` and
    ``render/layers/`` from the previous document is exactly the mixed directory
    this repository refuses to leave behind.
    """
    document = result.documents[0]
    return require_reference(
        fidelity.export_reference(document.psd, out / "screen", picture=picture),
        "导出阶段",
    )


def _screens(
    result: build.Built,
    out: Path,
    screens: Mapping[str, str],
    *,
    reference: fidelity.Reference,
    reference_dir: str,
    picture: Any,
    decoded: Mapping[str, tuple[fidelity.Candidate, Any]],
    threshold: int,
) -> None:
    """Compare each requested screen with the picture of its generated screen.

    The truth is the merge Photoshop stored, so this needs no Photoshop of its
    own; what it measures is how far a product (or a re-render) is from the
    design.  Attribution is a layer-box operation, so the report names where the
    drift is and which styles live there -- a lead, not a verdict.

    Both pictures are passed in rather than decoded here: ``picture`` because the
    caller has to prove the document has one before anything is written, and
    ``decoded`` because the candidate that gets measured must be the one that
    passed the bit-depth check.
    """
    from psd2ui.ir import serialize

    document = result.documents[0]
    by_name = {screen.name: screen for screen in document.screens}

    for name, source in sorted(screens.items()):
        if source != fidelity.PSD_TOOLS and name not in decoded:
            raise RuntimeError(f"界面 {name} 的候选图没有通过校验就被拿去比对了")
        screen = by_name[name]
        box = fidelity.crop_box(document, screen)
        truth = picture.crop(box)
        if source == fidelity.PSD_TOOLS:
            picture_of_screen = fidelity.psd_tools_screen(document.psd).crop(box)
            candidate_record = _candidate_record(
                source, result.project_root, mode=picture_of_screen.mode,
                size=picture_of_screen.size,
            )
        else:
            # The picture and the fingerprint that were judged, not a second read.
            inspected, picture_of_screen = decoded[name]
            candidate_record = _candidate_record(
                source, result.project_root, mode=picture_of_screen.mode,
                size=picture_of_screen.size, sha256=inspected.sha256,
            )
        report = fidelity.compare(
            truth, picture_of_screen, fidelity.screen_regions(document, screen), threshold=threshold
        )
        diff_name = f"screen/{name}-diff.png"
        payload = {
            "schema": fidelity.SCREEN_SCHEMA,
            "screen": name,
            "reference": {
                **reference.payload(),
                "file": f"{reference_dir}/{reference.file}",
                "crop": list(box),
            },
            "candidate": candidate_record,
            "diff_map": diff_name,
            # Every path in this report is relative to a base.  `reference` and
            # `diff_map` live in this artifact directory; the candidate is the file
            # the user named, whose own `base` field says whether its `file` is a
            # project-relative path or a bare name (outside the project).
            "bases": {"reference": "artifacts", "diff_map": "artifacts"},
            **report,
        }
        serialize.dump_json(payload, out / "screen" / f"{name}.json")
        fidelity.diff_map(truth, picture_of_screen, threshold).save(
            out / diff_name, format="PNG", compress_level=fidelity.PNG_COMPRESS_LEVEL
        )
        print(fidelity.summarize(payload, screen=name), file=sys.stderr)




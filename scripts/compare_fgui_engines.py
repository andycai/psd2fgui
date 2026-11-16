#!/usr/bin/env python3
"""Compare what the two FairyGUI engines produce from one PSD.

Two generators exist at once: the legacy one reads the classifier's component
tree, the IR one reads ``uiir.json``.  They are meant to differ -- that is why
both are kept -- but a difference nobody has written down is indistinguishable
from a defect, so this script produces the list.

What it reports, per engine: the component and resource counts, every gap the IR
engine recorded, and the descriptors of the files each wrote.  It does *not*
compare pixels or claim one is better: which engine is right for a document
depends on whether that document uses the zero-naming vocabulary, and the script
says so instead of picking.

Usage (from the repository root)::

    uv run --project pyproject python scripts/compare_fgui_engines.py art/screens/ugui-demo.psd

Exit codes: 0 the comparison ran (differences are the output, not a failure),
1 a run failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA = "psd2ui.fgui-engine-comparison/1"


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, cwd=REPO_ROOT)


def _summary(out_dir: Path) -> dict[str, Any]:
    """What one engine's run produced, read from its report and its files."""
    report_path = out_dir / "06-fgui" / "report.json"
    if not report_path.is_file():
        raise ValueError(f"{report_path} was not written")
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        # A report this script cannot read is a completed step whose result is
        # unusable; saying so beats a traceback from the JSON decoder.
        raise ValueError(f"{report_path} is unreadable: {error}") from error
    package_dir = None
    component_files = sorted(p.name for p in out_dir.rglob("*.xml"))
    project = report.get("project")
    if isinstance(project, str):
        package_dir = Path(project).parent.as_posix()
    return {
        "engine": report.get("engine", "legacy"),
        "package": report.get("package"),
        "components": len(report.get("components") or ()),
        "resources": len(report.get("resources") or ()),
        "component_files": component_files,
        "gaps": report.get("gaps") or [],
        "state_notes": report.get("state_notes") or [],
        "unfilled_slots": report.get("unfilled_slots") or [],
        "design_size": report.get("design_size"),
        "project_dir": package_dir,
    }


def compare(psd_path: Path, work_root: Path) -> dict[str, Any]:
    """Run both engines on the same document and describe what each produced."""
    document = psd_path.resolve()
    legacy_out = work_root / "legacy"
    ir_out = work_root / "ir"

    steps: list[dict[str, Any]] = []
    for label, argv in (
        (
            "parse",
            ["uv", "run", "--project", "pyproject", "psd2ui", "parse", str(document),
             "--out", str(legacy_out)],
        ),
        (
            "classify",
            ["uv", "run", "--project", "pyproject", "psd2ui", "classify",
             "--out", str(legacy_out)],
        ),
        (
            "assets",
            ["uv", "run", "--project", "pyproject", "psd2ui", "assets",
             "--out", str(legacy_out)],
        ),
        (
            "fgui-legacy",
            ["uv", "run", "--project", "pyproject", "psd2ui", "fgui",
             "--out", str(legacy_out), "--project", str(work_root / "fgui-legacy"),
             "--engine", "legacy"],
        ),
        (
            "uiir",
            ["uv", "run", "--project", "pyproject", "psd2ui", "uiir", str(document),
             "--out", str(ir_out), "--assets"],
        ),
        (
            "fgui-ir",
            ["uv", "run", "--project", "pyproject", "psd2ui", "fgui", "--out",
             str(ir_out), "--project", str(work_root / "fgui-ir"), "--engine", "ir"],
        ),
    ):
        completed = _run(argv)
        steps.append(
            {
                "step": label,
                "ok": completed.returncode == 0,
                "exit": completed.returncode,
                "stderr": completed.stderr.strip()[-400:],
            }
        )
        if completed.returncode != 0:
            return {"schema": SCHEMA, "document": str(document), "steps": steps, "failed": label}

    legacy = _summary(legacy_out)
    ir = _summary(ir_out)
    differences: list[str] = []
    if legacy["components"] != ir["components"]:
        differences.append(
            f"组件数不同：legacy {legacy['components']}，ir {ir['components']}"
        )
    if legacy["resources"] != ir["resources"]:
        differences.append(
            f"资源数不同：legacy {legacy['resources']}，ir {ir['resources']}"
        )
    if legacy["design_size"] != ir["design_size"]:
        differences.append(
            f"设计分辨率不同：legacy {legacy['design_size']}，ir {ir['design_size']}"
        )
    if ir["gaps"]:
        differences.append(
            f"ir 记录了 {len(ir['gaps'])} 个无法表达的元素（legacy 会画出它们或缺省）"
        )
    if ir["state_notes"]:
        differences.append(f"ir 记录了 {len(ir['state_notes'])} 个状态缺口")
    return {
        "schema": SCHEMA,
        "document": str(document),
        "steps": steps,
        "legacy": legacy,
        "ir": ir,
        "differences": differences,
        # The honest conclusion: the two engines answer different questions.
        "note": (
            "两者不是同一件事的两种实现：legacy 按分类器的组件树生成（会读 v1 后缀），"
            "ir 按零命名语义生成（不读 v1 后缀，靠 #btn/#toggle 等标记与智能对象）。"
            "差异本身不是缺陷；缺陷是某一侧的产物与它自己的输入不符。"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="compare_fgui_engines.py",
        description="Run both FairyGUI engines on one PSD and report the differences.",
    )
    parser.add_argument("psd_path", metavar="psd-path")
    parser.add_argument(
        "--json", action="store_true", help="print the comparison as JSON"
    )
    parser.add_argument(
        "--keep", default=None, metavar="dir", help="write both runs here instead of a temp dir"
    )
    args = parser.parse_args(argv)

    document = Path(args.psd_path)
    if not document.is_file():
        print(f"compare_fgui_engines.py: {document} does not exist", file=sys.stderr)
        return 2

    work_root = Path(args.keep).resolve() if args.keep else Path(tempfile.mkdtemp(prefix="fgui-compare-"))
    try:
        result = compare(document, work_root)
    except (OSError, ValueError) as error:
        print(f"compare_fgui_engines.py: {error}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"document: {result['document']}")
        for step in result["steps"]:
            mark = "ok  " if step["ok"] else "FAIL"
            print(f"  {mark} {step['step']}")
            if not step["ok"]:
                print(f"       {step['stderr']}")
        if result.get("failed"):
            return 1
        for engine in ("legacy", "ir"):
            side = result[engine]
            print(
                f"  {engine}: {side['components']} components, "
                f"{side['resources']} resources, design {side['design_size']}"
            )
        if result["differences"]:
            print("差异：")
            for line in result["differences"]:
                print(f"  - {line}")
        else:
            print("差异：无")
        print(f"说明：{result['note']}")
        if not args.keep:
            # Cleanup of a scratch directory must not turn a completed comparison
            # into an exception; a leftover temp dir is harmless.
            try:
                shutil.rmtree(work_root, ignore_errors=True)
            except OSError as error:
                print(
                    f"compare_fgui_engines.py: could not remove {work_root}: {error}",
                    file=sys.stderr,
                )
    return 1 if result.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())

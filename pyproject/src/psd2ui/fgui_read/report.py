"""What a restore run did, stated as numbers a caller can check.

A restore is worth nothing if "it worked" means the process exited zero: the run
has to say how many layers it wrote, what it could not draw, which fonts it had to
substitute and whether the product still differs from the source design.  Those
are four different questions and the report keeps them apart, because a reader who
sees one number cannot tell a missing picture from a wrong typeface.

The report is also what a later run diffs: it holds no timestamps and no absolute
paths, so two runs of the same project produce the same bytes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from psd2ui.fgui_read import compare as compare_module
from psd2ui.fgui_read import flatten, model, reader
from psd2ui.fgui_read import plan as plan_module
from psd2ui.fgui_read import text as text_module
from psd2ui.fgui_read.psd_write import WriteReport
from psd2ui.ir import serialize

SCHEMA = "psd2ui.fgui-restore/1"


@dataclass
class RestoreReport:
    """One component's restore, as the numbers that describe it."""

    component: str
    package: str
    size: tuple[int, int]
    plan: plan_module.Plan
    written: WriteReport
    text_findings: text_module.TextFindings = field(default_factory=text_module.TextFindings)
    walk_findings: flatten.Findings = field(default_factory=flatten.Findings)
    ledger: reader.Ledger = field(default_factory=reader.Ledger)
    #: The pixel comparison, when the caller had something to compare with.
    pixels: compare_module.Comparison | None = None
    #: What a structural check found, when one was run.  Kept apart from the
    #: metrics above because these are defects, not facts about the source.
    problems: tuple[str, ...] = ()
    #: Where the project rebuilt from this product disagrees with the original.
    #: A font substitution the restore itself reported is listed here as its own
    #: kind rather than hidden, so a reader can tell it from a layout defect.
    roundtrip: Sequence[object] = ()

    def report(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "component": self.component,
            "package": self.package,
            "size": list(self.size),
            "written": self.written.report(),
            "plan": self.plan.report(),
            "text": self.text_findings.report(),
            "walk": self.walk_findings.report(),
            "ledger": self.ledger.report(),
            "pixels": self.pixels.report() if self.pixels is not None else None,
            "problems": list(self.problems),
            "roundtrip": [str(item) for item in self.roundtrip],
        }

    @property
    def complete(self) -> bool:
        """Whether the product draws everything the source does.

        A run is complete when nothing was left undrawn and no element was
        skipped for a missing resource or component.  A font substitution and a
        pixel difference do *not* make it incomplete -- they are stated, and a
        caller decides whether they matter.
        """
        return not (
            self.plan.undrawn
            or self.written.unreadable
            or self.walk_findings.missing_resource
            or self.walk_findings.missing_component
            or self.problems
        )


def build_report(
    reading: reader.Reading,
    component: model.Component,
    plan: plan_module.Plan,
    written: WriteReport,
    *,
    text_findings: text_module.TextFindings | None = None,
    walk_findings: flatten.Findings | None = None,
    pixels: compare_module.Comparison | None = None,
    roundtrip: Sequence[object] | None = None,
) -> RestoreReport:
    return RestoreReport(
        component=component.name,
        package=component.package,
        size=component.size,
        plan=plan,
        written=written,
        text_findings=text_findings or text_module.TextFindings(),
        walk_findings=walk_findings or flatten.Findings(),
        ledger=reading.ledger,
        pixels=pixels,
        roundtrip=tuple(roundtrip or ()),
    )


def comparison_regions(
    plan: plan_module.Plan,
) -> dict[str, list[tuple[int, int, int, int]]]:
    """Where a pixel comparison cannot hold the product to the reference.

    Two kinds of region qualify, for different reasons: an element this restore
    does not draw, and text.  Text is drawn, but from a substituted face whenever
    the design's font is not installed, so its ink can differ even when the
    restore is right; masking it is what keeps the residue meaningful.
    """
    grouped: dict[str, list[tuple[int, int, int, int]]] = {}
    if plan.undrawn_regions:
        reason = "; ".join(sorted(plan.undrawn)) or "undrawn"
        grouped[reason] = [
            (rect.x, rect.y, rect.width, rect.height) for rect in plan.undrawn_regions
        ]
    if plan.text_regions:
        grouped["text"] = [
            (rect.x, rect.y, rect.width, rect.height) for rect in plan.text_regions
        ]
    return grouped


def write(path: str | Path, report: RestoreReport) -> Path:
    """Write the report's JSON beside the product.

    Through the pipeline's single JSON writer, so key order and float formatting
    match every other artifact this repository produces.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return serialize.dump_json(report.report(), target)

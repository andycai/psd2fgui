"""Write a layer plan through PhotoCraft, so text stays editable text.

psd-tools cannot create a type layer (measured on 1.19.0: ``create_pixel_layer``
and ``create_group`` exist, ``TypeLayer.text`` has no setter), so a PSD whose
text is still text has to be written by a real editor.  PhotoCraft is one, and it
is driven over its headless session protocol: one JSON line per request, one
reply per request, which is what lets a command's result (a layer id) feed the
next command.

Measured facts this module is built on, each checked against the tool rather than
its documentation:

* ``doc.place`` centres a picture and **scales it down when it is larger than the
  canvas** (a 300x200 picture on a 100x80 document came back at 33.3%).  The
  writer therefore always asks for ``scale: 100`` and translates instead.
* a placed picture is a **smart object**, and ``layer.smartObjects.rasterize`` is
  refused in automation ("uses ambient filesystem paths"); ``layer.rasterize.layer``
  is the allowed equivalent, and it replaces the layer with a *new* id.  The
  writer re-reads that id before renaming.
* the document always keeps at least one layer, so the backdrop ``doc.new``
  creates is deleted only after the first real layer exists.
* a text layer's ink box is what the reply reports, so alignment is achieved by
  translating the finished layer instead of by guessing the editor's metrics.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psd2ui.fgui_read import plan as plan_module
from psd2ui.fgui_read import text as text_module
from psd2ui.fgui_read.psd_write import WriteReport

#: The executable this writer drives.  Named once so a caller can point at a
#: different build without editing the module.
PHOTOCRAFT = "photocraft-cli"

#: Longest a single request may take before the writer gives up on it.  The
#: session answers each request synchronously, so a hang is a hang.
TIMEOUT = 300


class EditorUnavailable(Exception):
    """PhotoCraft cannot be started, or refused a request."""


class Session:
    """One headless PhotoCraft session, spoken to over stdio.

    Every automation path is confined to the two roots given here, which is why a
    caller passes a staging directory rather than the real project: the editor
    then cannot read or write anything outside the run.
    """

    def __init__(self, read_root: Path, write_root: Path) -> None:
        self.read_root = read_root
        self.write_root = write_root
        self._next = 0
        try:
            self._process = subprocess.Popen(
                [
                    PHOTOCRAFT,
                    "serve",
                    "--automation-read-root",
                    str(read_root),
                    "--automation-write-root",
                    str(write_root),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise EditorUnavailable(f"{PHOTOCRAFT} cannot be started: {exc}") from exc

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Send one request and return its result, raising on a refusal."""
        assert self._process.stdin is not None
        assert self._process.stdout is not None
        self._next += 1
        request = {"id": self._next, "method": method, "params": params or {}}
        try:
            self._process.stdin.write(json.dumps(request) + "\n")
            self._process.stdin.flush()
            line = self._process.stdout.readline()
        except OSError as exc:
            raise EditorUnavailable(f"{PHOTOCRAFT} stopped answering: {exc}") from exc
        if not line:
            raise EditorUnavailable(f"{PHOTOCRAFT} closed the session during {method}")
        try:
            reply = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EditorUnavailable(
                f"{method}: the session answered with something that is not JSON: {line[:120]!r}"
            ) from exc
        if not reply.get("ok"):
            raise EditorUnavailable(f"{method}: {reply.get('error', 'no reason given')}")
        return reply.get("result")

    def execute(self, command: str, params: dict[str, Any] | None = None) -> Any:
        return self.call("engine.execute", {"command": command, "params": params or {}})

    def close(self) -> None:
        if self._process.stdin is not None:
            self._process.stdin.close()
        self._process.wait(timeout=30)


@dataclass
class EditorReport(WriteReport):
    """A write report plus the one thing only this writer can do."""

    text_layers: int = 0
    smart_objects: int = 0
    #: Text whose ink had to be moved after creation, counted per alignment.
    realigned: dict[str, int] = field(default_factory=dict)

    def report(self) -> dict[str, object]:
        base = super().report()
        return base | {
            "textLayers": self.text_layers,
            "smartObjects": self.smart_objects,
            "realigned": dict(sorted(self.realigned.items())),
        }


def write(
    built: plan_module.Plan,
    out: str | Path,
    *,
    workdir: Path,
    screen: str,
) -> EditorReport:
    """Write *built* to *out* through PhotoCraft.

    The plan already holds finished bitmaps, so the only files the editor has to
    read are the ones this writer stages: *workdir* is both the staging directory
    and the session's read root, which keeps the editor unable to reach anything
    else.  The written file's directory is the write root.
    """
    report = EditorReport(screen=screen, size=built.size, states=dict(built.states))
    workdir.mkdir(parents=True, exist_ok=True)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    staging = workdir.resolve()
    session = Session(staging, Path(out).parent.resolve())
    try:
        _write_document(session, built, report, staging)
        started = session.call("doc.save", {"path": str(Path(out).resolve())})
        if not started:
            raise EditorUnavailable(f"{PHOTOCRAFT} did not save {out}")
    finally:
        session.close()
    return report


def _write_document(
    session: Session,
    built: plan_module.Plan,
    report: EditorReport,
    workdir: Path,
) -> None:
    session.call("doc.new", {"width": built.size[0], "height": built.size[1], "background": "#ffffff"})
    backdrop: int | None = 2
    for layer in built.layers:
        written = _layer(session, layer, report, workdir)
        if written is not None and backdrop is not None:
            # The backdrop exists so the document is never empty; the product
            # must not carry a white rectangle over the design.
            session.execute("layer.delete", {"layer": backdrop})
            backdrop = None


def _layer(
    session: Session,
    layer: plan_module.Layer,
    report: EditorReport,
    workdir: Path,
) -> int | None:
    if isinstance(layer, plan_module.Group):
        members: list[int] = []
        for child in layer.children:
            written = _layer(session, child, report, workdir)
            if written is not None:
                members.append(written)
        if not members:
            return None
        grouped = _group(session, members, layer.name, report)
        if grouped is None:
            return None
        _state(session, grouped, layer, report)
        return grouped

    if isinstance(layer, plan_module.TextLayer):
        return _text(session, layer, report)

    return _picture(session, layer, report, workdir)


def _picture(
    session: Session,
    layer: plan_module.Picture,
    report: EditorReport,
    workdir: Path,
) -> int | None:
    staged = workdir / f"layer-{abs(hash((layer.name, layer.left, layer.top))) :x}.png"
    layer.image.save(staged)
    placed = session.call("doc.place", {"path": str(staged), "scale": 100})
    current = round(_number(placed["layer"]))
    if placed.get("smartObject"):
        rasterized = session.execute("layer.rasterize.layer", {"layer": current})
        current = round(_number(rasterized["layer"]))
        report.smart_objects += 1
    box = _bounds(session, current)
    _translate(session, current, layer.left - box[0], layer.top - box[1])
    session.execute("layer.setProps", {"layer": current, "name": layer.name})
    report.layers += 1
    _state(session, current, layer, report)
    return current


def _text(
    session: Session,
    layer: plan_module.TextLayer,
    report: EditorReport,
) -> int | None:
    style = layer.style
    current = round(_number(_create_text(session, layer)))
    if style.stroke_color is not None and style.stroke_size > 0:
        session.execute(
            "layer.layerStyle.stroke",
            {
                "layer": current,
                "size": style.stroke_size,
                "position": "outside",
                "color": _hex(style.stroke_color),
            },
        )
    if style.shadow_color is not None:
        session.execute(
            "layer.layerStyle.dropShadow",
            {
                "layer": current,
                "color": _hex(style.shadow_color),
                "angle": 90,
                "distance": abs(style.shadow_offset[1]) or 1,
                "size": max(1, style.size * 0.08),
            },
        )
    box = _bounds(session, current)
    left, top = _aligned(layer, box, report)
    _translate(session, current, left - box[0], top - box[1])
    report.layers += 1
    report.text_layers += 1
    _state(session, current, layer, report)
    return current


def _group(
    session: Session, members: list[int], name: str, report: EditorReport
) -> int | None:
    """Collect already-created layers into a group.

    Measured: ``layer.new.group`` followed by ``layer.moveTo`` reports the layers
    as moved but writes them outside the group -- the saved file has an empty
    folder and the members as siblings.  Selecting the members and calling
    ``layer.groupLayers`` nests them for real, with the group's bounds computed
    from its contents instead of staying ``0,0,0,0``.  Selecting in the order the
    members were created keeps the display list's stacking.
    """
    first = members[0]
    session.execute("layer.select", {"layer": first, "mode": "replace"})
    for member in members[1:]:
        session.execute("layer.select", {"layer": member, "mode": "add"})
    result = session.execute("layer.groupLayers", {"name": name})
    layer_id = result.get("layer") if isinstance(result, dict) else None
    if layer_id is None:
        return None
    report.groups += 1
    return round(_number(layer_id))


def _create_text(session: Session, layer: plan_module.TextLayer) -> object:
    """Create the type layer, as paragraph text when the design declares a box.

    A display object with ``autoSize="none"`` is a fixed box whose content wraps;
    the editor expresses that as paragraph text (``box``), and as point text
    (``x``/``y``, anchored on the baseline) otherwise.  Creating every text as
    point text was measured to be wrong twice over: the layer's ink does not
    follow the declared box, and a wrapped design came out on one line.

    Measured limit: the reply's ``bounds`` is the layer's ink extents either way,
    so the *declared* box is not recoverable from the product.  That is why the
    round trip tolerates a text box changing by the glyph-metric difference.
    """
    style = layer.style
    character = {
        "text": style.text,
        "font": style.font.family,
        "size": style.size,
        "color": _hex(style.color),
        "name": layer.name,
    }
    if style.wraps:
        params = character | {
            "box": [layer.left, layer.top, layer.size[0], layer.size[1]],
            "align": style.align,
        }
    else:
        params = character | {"x": layer.left, "y": layer.top}
    return session.execute("type.create", params)["layer"]


def _aligned(
    layer: plan_module.TextLayer, box: list[float], report: EditorReport
) -> tuple[float, float]:
    """Where the ink box belongs inside the placed rect.

    The editor reports the ink box of the text it just made, so the alignment the
    display object asks for is reached by arithmetic on that box rather than by
    predicting the editor's line metrics.  A rect smaller than the ink is left
    alone: shrinking the type would misrepresent the design more than overflowing.

    ``TextStyle`` normalises the editor's ``vAlign="middle"`` to ``"center"``, the
    same word it uses for horizontal centring, so both axes are tested for
    ``"center"`` -- looking for ``"middle"`` here matches nothing.
    """
    rect = (layer.left, layer.top, layer.size[0], layer.size[1])
    width = box[2] - box[0]
    height = box[3] - box[1]
    left = rect[0]
    if layer.style.align == "center":
        left = rect[0] + (rect[2] - width) / 2
    elif layer.style.align == "right":
        left = rect[0] + rect[2] - width
    top = rect[1]
    if layer.style.valign == "center":
        top = rect[1] + (rect[3] - height) / 2
    elif layer.style.valign == "bottom":
        top = rect[1] + rect[3] - height
    if left != rect[0] or top != rect[1]:
        key = f"{layer.style.align}/{layer.style.valign}"
        report.realigned[key] = report.realigned.get(key, 0) + 1
    return round(left), round(top)


def _state(
    session: Session, layer_id: int, source: plan_module.Layer, report: EditorReport
) -> None:
    props: dict[str, Any] = {}
    if not source.visible:
        props["visible"] = False
        report.hidden += 1
    if source.opacity != 255:
        props["opacity"] = round(source.opacity / 255, 4)
    if props:
        session.execute("layer.setProps", {"layer": layer_id, "name": source.name} | props)


def _bounds(session: Session, layer_id: int) -> list[float]:
    """A layer's ink box as corners ``[x0, y0, x1, y1]``.

    Two replies describe a box and they do **not** agree on the format, measured
    on 0.16.0: ``doc.inspect`` reports ``[x, y, width, height]`` while
    ``engine.execute`` of ``type.create`` reports corners ``[x0, y0, x1, y1]``.
    Reading the inspect form as corners made every centred text jump by
    half a width (a 164-wide text moved 226px), which the closed-loop comparison
    caught and nothing else would have.

    Corners are what this module returns so that layout arithmetic has one shape
    to work with; the conversion from the inspect form happens here and nowhere
    else.
    """
    info = session.call("doc.inspect", {})
    for entry in _layers(info):
        if round(_number(entry.get("id", -1))) == layer_id and entry.get("bounds"):
            x, y, width, height = (_number(value) for value in entry["bounds"])
            return [x, y, x + width, y + height]
    raise EditorUnavailable(f"the editor did not report bounds for layer {layer_id}")


def _layers(info: Any) -> list[dict[str, Any]]:
    if not isinstance(info, dict):
        return []
    found: list[dict[str, Any]] = []
    for key in ("layers", "children", "displayList"):
        value = info.get(key)
        if isinstance(value, list):
            for entry in value:
                if isinstance(entry, dict):
                    found.append(entry)
                    found.extend(_layers(entry))
    return found


def _translate(session: Session, layer_id: int, dx: float, dy: float) -> None:
    if abs(dx) < 0.5 and abs(dy) < 0.5:
        return
    session.execute(
        "layer.translate",
        {"layer": layer_id, "dx": round(dx), "dy": round(dy)},
    )


def _number(value: object) -> float:
    """A numeric field of a session reply.

    The protocol carries numbers for ids and boxes, so anything else means the
    reply's shape changed; saying so is better than guessing a zero, which would
    silently shift a layer to the origin.
    """
    if isinstance(value, int | float):
        # Already a number: the JSON reply carried it, so nothing is parsed here.
        return value if isinstance(value, float) else value + 0.0
    raise EditorUnavailable(f"expected a number from {PHOTOCRAFT}, found {value!r}")


def _hex(colour: tuple[int, int, int, int]) -> str:
    return f"#{colour[0]:02x}{colour[1]:02x}{colour[2]:02x}"


def available() -> bool:
    """Whether the editor this writer needs is on PATH."""
    from shutil import which

    return which(PHOTOCRAFT) is not None


__all__ = ["EditorReport", "EditorUnavailable", "PHOTOCRAFT", "Session", "available", "write"]


def text_findings(*args: Any, **kwargs: Any) -> text_module.TextFindings:  # pragma: no cover
    """Kept so a caller can build the findings this writer's plan needs."""
    return text_module.TextFindings(*args, **kwargs)

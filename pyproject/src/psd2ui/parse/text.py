"""Text engine data extraction (design contract 3, REQ-3).

The style of a text layer does not live in its text-type field.  It lives in the
Photoshop text engine data reached through tagged blocks, and the font is an
*index* into the engine's FontSet.  Fill colours there are normalised to 0..1.
"""

from __future__ import annotations

from typing import Any

from psd_tools.constants import Tag

from psd2ui.parse.reader import LayerTree
from psd2ui.parse.values import as_number

SCHEMA = "psd2ui.text/1"

#: Photoshop stores point sizes at 1/100 pt precision in the UI and 1/100000 in
#: the engine data; the design documents use two decimals (e.g. 66.67).
FONT_SIZE_DIGITS = 2


def engine_data(layer: Any) -> dict[str, Any] | None:
    """Return the parsed Photoshop text engine data of *layer*, if it has any."""
    blocks = layer.tagged_blocks
    if blocks is None:
        return None
    setting = blocks.get_data(Tag.TYPE_TOOL_OBJECT_SETTING)
    if setting is None:
        return None
    # RawData.value is the parsed EngineData; .parse() returns nothing useful.
    return setting.text_data[b"EngineData"].value


def _first_style(engine: dict[str, Any]) -> dict[str, Any]:
    runs = engine["EngineDict"]["StyleRun"]["RunArray"]
    return runs[0]["StyleSheet"]["StyleSheetData"]


def _font_name(engine: dict[str, Any], style: dict[str, Any]) -> str:
    index = style.get("Font")
    fonts = engine.get("ResourceDict", {}).get("FontSet") or []
    if index is None or not 0 <= int(as_number(index)) < len(fonts):
        return ""
    return fonts[int(as_number(index))]["Name"].value


def _hex_color(color: dict[str, Any] | None) -> str | None:
    """Convert an engine-data colour to `#RRGGBB`.

    Engine-data fill colours are *ARGB* tuples normalised to 0..1 (this is also
    how psd-tools reads them), so the alpha has to be dropped before the three
    colour channels are scaled.  Verified against the composited layer: the
    Shadow text renders as #FFC087.
    """
    if not color:
        return None
    values = color.get("Values") or []
    if len(values) < 4:
        return None
    channels = [max(0, min(255, round(channel * 255))) for channel in values[1:4]]
    return "#" + "".join(f"{channel:02X}" for channel in channels)


def _align(engine: dict[str, Any]) -> str | None:
    """The paragraph justification as left/center/right/justify, or None.

    The engine data stores Photoshop's ``Justification`` number
    (``psd_tools.constants.Justification``: 0 left, 1 right, 2 center,
    3+ justified variants); a document that never set one -- the common
    single-run label -- carries no key at all.
    """
    try:
        justification = engine["EngineDict"]["ParagraphRun"]["RunArray"][0][
            "ParagraphSheet"
        ]["Properties"]["Justification"]
    except (KeyError, IndexError, TypeError):
        return None
    if justification == 1:
        return "right"
    if justification == 2:
        return "center"
    if justification in (3, 4, 5, 6, 7):
        return "justify"
    return None


def extract_layer(layer: Any) -> dict[str, Any] | None:
    """One text-layer record, or None when the layer carries no engine data.

    Public because the FGUI semantic layer reads the same fields without going
    through :class:`LayerTree`: its tree keeps hidden state layers.
    """
    engine = engine_data(layer)
    if engine is None:
        return None
    style = _first_style(engine)
    record: dict[str, Any] = {
        "text": layer.text,
        "font": _font_name(engine, style),
        "font_size": round(float(as_number(style.get("FontSize"))), FONT_SIZE_DIGITS),
        "fill_color": _hex_color(style.get("FillColor")),
        "tracking": as_number(style.get("Tracking")),
        "leading": as_number(style.get("Leading")),
    }
    # The paragraph style and a partial layer opacity are facts the editors
    # need to keep the text looking the way the document drew it.
    align = _align(engine)
    if align is not None:
        record["align"] = align
    if layer.opacity < 255:
        record["opacity"] = int(layer.opacity)
    return record


def extract(tree: LayerTree) -> dict[str, dict[str, Any]]:
    """Return one record per text layer, keyed by IR node id."""
    records: dict[str, dict[str, Any]] = {}
    for node in tree.nodes.values():
        if node.kind != "type":
            continue
        record = extract_layer(node.layer)
        if record is not None:
            records[node.id] = record
    return records


def build_payload(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Wrap extracted records into the on-disk text artifact."""
    return {"schema": SCHEMA, "layers": records}

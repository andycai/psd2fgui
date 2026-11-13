"""Layer style extraction (design contract 4, REQ-4).

Effects are read from the layer's descriptor block.  Every parameter the IR
records is taken verbatim from that descriptor; gradient overlays keep *all*
their colour stops rather than just the first and last.
"""

from __future__ import annotations

import re
from typing import Any

from psd2ui.parse.reader import LayerTree
from psd2ui.parse.values import as_number

SCHEMA = "psd2ui.effects/1"

#: The layer styles psd-tools actually paints.  This is the single statement of
#: that fact: the renderer's fallback report and the pixel boundary both read it,
#: and two copies would let one of them claim a style is drawn while the other
#: says it was lost.
#:
#: Measured on art/screens/ugui-demo.psd by comparing each effect-bearing layer's own pixels
#: with its composite: a painted style either widens the opaque area (Stroke:
#: 7690 -> 17497 px) or replaces the single flat colour with many (GradientOverlay:
#: 1 -> 479 distinct colours).  DropShadow, InnerShadow, InnerGlow, OuterGlow and
#: BevelEmboss leave both numbers unchanged -- the composed picture is identical to
#: the layer's own, so they are not drawn at all rather than drawn imprecisely.
PAINTED_BY_PSD_TOOLS = frozenset(
    {"Stroke", "ColorOverlay", "GradientOverlay", "PatternOverlay"}
)

#: Photoshop effect class name -> IR effect type.
_TYPE_NAMES = {
    "DropShadow": "drop_shadow",
    "InnerShadow": "inner_shadow",
    "Stroke": "stroke",
    "InnerGlow": "inner_glow",
    "OuterGlow": "outer_glow",
    "BevelEmboss": "bevel_emboss",
    "GradientOverlay": "gradient_overlay",
}

_RGB_KEYS = (b"Rd  ", b"Grn ", b"Bl  ")

#: Gradient stop positions are stored as 0..4096 and midpoints as 0..100.
_STOP_SCALE = 4096.0
_MIDPOINT_SCALE = 100.0
_PERCENT_SCALE = 100.0


def _value(descriptor: Any, key: bytes, default: Any = None) -> Any:
    return descriptor[key] if key in descriptor else default


def _hex_color(color: Any) -> str | None:
    """Convert a 0..255 descriptor colour to `#RRGGBB`."""
    if not color:
        return None
    channels = [max(0, min(255, round(float(color[key])))) for key in _RGB_KEYS]
    return "#" + "".join(f"{channel:02X}" for channel in channels)


def _ratio(descriptor: Any, key: bytes, scale: float, default: float = 0.0) -> float:
    value = _value(descriptor, key)
    return default if value is None else as_number(value) / scale


def gradient_stops(descriptor: Any) -> list[dict[str, Any]]:
    """Return every colour stop of a gradient descriptor, in document order."""
    return [
        {
            "position": as_number(stop[b"Lctn"]) / _STOP_SCALE,
            "color": _hex_color(stop[b"Clr "]),
            "midpoint": as_number(stop[b"Mdpn"]) / _MIDPOINT_SCALE,
        }
        for stop in descriptor[b"Clrs"]
    ]


def _fallback_type_name(class_name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", class_name).lower()


def _parameters(effect_type: str, descriptor: Any) -> dict[str, Any]:
    if effect_type in ("drop_shadow", "inner_shadow"):
        return {
            "angle": as_number(_value(descriptor, b"lagl")),
            "distance": as_number(_value(descriptor, b"Dstn")),
            "size": as_number(_value(descriptor, b"blur")),
            "color": _hex_color(_value(descriptor, b"Clr ")),
            "opacity": _ratio(descriptor, b"Opct", _PERCENT_SCALE),
        }
    if effect_type in ("inner_glow", "outer_glow"):
        return {
            "size": as_number(_value(descriptor, b"blur")),
            "color": _hex_color(_value(descriptor, b"Clr ")),
            "opacity": _ratio(descriptor, b"Opct", _PERCENT_SCALE),
        }
    if effect_type == "stroke":
        return {
            "size": as_number(_value(descriptor, b"Sz  ")),
            "position": _value(descriptor, b"PntT").enum.decode("ascii"),
            "color": _hex_color(_value(descriptor, b"Clr ")),
            "opacity": _ratio(descriptor, b"Opct", _PERCENT_SCALE),
        }
    if effect_type == "bevel_emboss":
        return {
            "angle": as_number(_value(descriptor, b"lagl")),
            "altitude": as_number(_value(descriptor, b"Lald")),
            "depth": as_number(_value(descriptor, b"srgR")),
            "size": as_number(_value(descriptor, b"blur")),
            "highlight_color": _hex_color(_value(descriptor, b"hglC")),
            "shadow_color": _hex_color(_value(descriptor, b"sdwC")),
        }
    if effect_type == "gradient_overlay":
        return {
            "angle": as_number(_value(descriptor, b"Angl")),
            "stops": gradient_stops(_value(descriptor, b"Grad")),
            "opacity": _ratio(descriptor, b"Opct", _PERCENT_SCALE),
        }
    return {}


def _record(effect: Any) -> dict[str, Any]:
    descriptor = effect.descriptor
    effect_type = _TYPE_NAMES.get(type(effect).__name__, _fallback_type_name(type(effect).__name__))
    record: dict[str, Any] = {
        "type": effect_type,
        "enabled": bool(_value(descriptor, b"enab", True)),
    }
    record.update(_parameters(effect_type, descriptor))
    return record


def enabled(layer: Any) -> list[str]:
    """The class names of *layer*'s enabled styles, in the order it stores them."""
    return [
        type(effect).__name__
        for effect in (getattr(layer, "effects", None) or ())
        if getattr(effect, "enabled", True)
    ]


def painted(layer: Any) -> tuple[str, ...]:
    """The enabled styles psd-tools will draw into a composite of *layer*."""
    return tuple(name for name in enabled(layer) if name in PAINTED_BY_PSD_TOOLS)


def lost(layer: Any) -> tuple[str, ...]:
    """The enabled styles psd-tools cannot draw, so a composite of it omits them.

    Reported rather than approximated: the product has no equivalent for a drop
    shadow or a bevel, and inventing one would put a plausible-looking edge where
    the design has none.  A reader has to know the picture is missing something.
    """
    return tuple(name for name in enabled(layer) if name not in PAINTED_BY_PSD_TOOLS)


def extract(tree: LayerTree) -> dict[str, list[dict[str, Any]]]:
    """Return the effect list of every styled layer, keyed by IR node id."""
    records: dict[str, list[dict[str, Any]]] = {}
    for node in tree.nodes.values():
        layer_effects = node.layer.effects
        if not layer_effects:
            continue
        records[node.id] = [_record(effect) for effect in layer_effects]
    return records


def build_payload(records: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Wrap extracted records into the on-disk effects artifact."""
    return {"schema": SCHEMA, "layers": records}

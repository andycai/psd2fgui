"""The design resolution both generators derive from one place (REQ-5, AC-5).

The document is the authority: a 720x1440 screen authored at 720x1440 must be
built at 720x1440, not at whatever number happened to be typed into a generator
default.  These tests pin the conversion and the one failure mode that matters --
a tree that carries no usable canvas.
"""

from __future__ import annotations

import pytest

from psd2ui.ir import canvas as canvas_module


def test_the_design_resolution_is_the_tree_canvas():
    tree = {"canvas": {"width": 720, "height": 1440, "scale": 2}}

    assert canvas_module.design_resolution(tree) == (720, 1440)


def test_the_scale_factor_is_not_the_resolution():
    """`scale` is the PSD's pixel density, not a multiplier on the canvas."""
    tree = {"canvas": {"width": 760, "height": 1334, "scale": 3}}

    assert canvas_module.design_resolution(tree) == (760, 1334)


def test_a_canvas_without_positive_integers_is_refused():
    for canvas in ({}, {"width": 0, "height": 10}, {"width": 10}, {"width": "10", "height": 10}):
        with pytest.raises(ValueError, match="canvas"):
            canvas_module.design_resolution({"canvas": canvas})


def test_a_tree_without_a_canvas_is_refused():
    with pytest.raises(ValueError, match="canvas"):
        canvas_module.design_resolution({"nodes": {}})

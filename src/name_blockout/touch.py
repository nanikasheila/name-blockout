# SPDX-License-Identifier: GPL-3.0-or-later
"""漫画のタッチ: how the development is drawn in pen and tone (look.touch), as the author sets it.

A background is drawn in one hand: the lines' weight, the screen tones' steps, and whether a shadow is a tone
(a screen laid on it) or a hatching (parallel strokes of the finest pen). The author picks these in words
(look.touch); the tool turns them into numbers here, the same for every panel of a work:

  - lines: "fine" / "normal" / "bold": the deepest boundary's line (lines.W_MAX_MM) times LINE_WEIGHT; the finest
    pen (0.15 mm) stays the finest;
  - toneStep: 5 or 10 (%): the steps a tone is finished in (finish.py);
  - shade: "tone" (a shadow is a deeper tone), "hatch" (its own tone, hatched over in the finest pen), or "both";
  - hatchDeg: the hatching's slant on the paper (degrees from the horizontal, counter-clockwise), and hatchMm its
    pitch (mm between strokes).

Leaves keep their shade as tone (natural-by-shade) and the far band is never hatched (far-without-lines).
"""

from __future__ import annotations

import math

import numpy as np

from .lines import W_MIN_MM

LINE_WEIGHT = {"fine": 0.7, "normal": 1.0, "bold": 1.4}
TONE_STEP_PCT = (5, 10)
SHADES = ("tone", "hatch", "both")
#: The hatching's strokes: the finest pen, this far apart on the paper (mm), at this slant (degrees).
HATCH_MM = 0.6
HATCH_MM_RANGE = (0.3, 2.0)
HATCH_DEG = 45.0

DEFAULT = {"lines": "normal", "toneStep": 5, "shade": "tone", "hatchDeg": HATCH_DEG, "hatchMm": HATCH_MM}


def touch_of(look: dict | None, work: dict | None = None) -> tuple[dict, list[dict]]:
    """The touch in numbers (the work's, work.touch, with the panel's own look.touch over it, item by item), and what
    was taken by default (as the plan's assumptions, when the author set some of it: a touch not set at all is the
    tool's usual one, nothing to ask)."""
    given = {**((work or {}).get("touch") or {}), **((look or {}).get("touch") or {})}
    out, assumed = dict(DEFAULT), []
    for key, value in DEFAULT.items():
        if key in given:
            out[key] = given[key]
        elif given:
            assumed.append({"path": f"look.touch.{key}", "value": value, "by": "tool", "note": "タッチのこの項目が決まっていないので既定"})
    if out["lines"] not in LINE_WEIGHT:
        out["lines"] = DEFAULT["lines"]
    if out["toneStep"] not in TONE_STEP_PCT:
        out["toneStep"] = DEFAULT["toneStep"]
    if out["shade"] not in SHADES:
        out["shade"] = DEFAULT["shade"]
    out["hatchMm"] = min(max(float(out["hatchMm"]), HATCH_MM_RANGE[0]), HATCH_MM_RANGE[1])
    out["hatchDeg"] = float(out["hatchDeg"]) % 180.0
    out["lineWeight"] = LINE_WEIGHT[out["lines"]]
    return out, assumed


def tone_steps(step_pct: int) -> tuple[float, ...]:
    """The tones (density 0 … 1) every step_pct %."""
    n = round(100 / step_pct)
    return tuple(round(i * step_pct / 100.0, 2) for i in range(n + 1))


def hatching(shape: tuple[int, int], px_per_mm: float, deg: float = HATCH_DEG, pitch_mm: float = HATCH_MM) -> np.ndarray:
    """Parallel strokes of the finest pen over the whole picture (ink 0–1, the strokes' edges smooth over a pixel),
    `pitch_mm` apart, slanting `deg` on the paper (y down: a positive slant rises to the right)."""
    h, w = shape
    period = pitch_mm * px_per_mm
    half = W_MIN_MM * px_per_mm / 2.0
    a = math.radians(deg)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    # Distance across the strokes (their normal), wrapped to the nearest stroke.
    across = x * math.sin(a) + y * math.cos(a)
    off = np.abs((across % period) - period / 2.0)
    dist = period / 2.0 - off
    return np.clip(half + 0.5 - dist, 0.0, 1.0).astype(np.float32)

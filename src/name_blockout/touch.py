# SPDX-License-Identifier: GPL-3.0-or-later
"""漫画のタッチ: how the development is drawn in pen and tone (look.touch), as the author sets it.

A background is drawn in one hand: the lines' weight, the screen tones' steps, and whether a shadow is a tone
(a screen laid on it) or a hatching (parallel strokes of the finest pen). The author picks these in words
(look.touch); the tool turns them into numbers here, the same for every panel of a work:

  - lines: "fine" / "normal" / "bold": the deepest boundary's line (lines.W_MAX_MM) times LINE_WEIGHT; the finest
    pen (0.15 mm) stays the finest;
  - tones: "screen" (the few screen tones a manga background is toned in: SCREEN_TONES, 10 %, 30 % and 50 %, with
    white and ベタ) or "steps" (every toneStep %);
  - toneStep: 5 or 10 (%): the steps a tone is finished in with tones "steps" (finish.py);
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
TONES = ("screen", "steps")
#: The screen tones (density) a background is toned in with tones "screen": three greys between white and ベタ. (r2's
#: critics: "six or seven greys, 115/140/153/179/204/217, a render's, not a manga's: two or three tones, white and
#: black".)
SCREEN_TONES = (0.0, 0.1, 0.3, 0.5, 1.0)
SHADES = ("tone", "hatch", "both")
#: The hatching's strokes: the finest pen, this far apart on the paper (mm), at this slant (degrees).
HATCH_MM = 0.6
HATCH_MM_RANGE = (0.3, 2.0)
HATCH_DEG = 45.0

#: The screen tones' dots in the finished picture: lines per inch (0: flat greys, as the tone layer has them). A
#: manga's tones are dots (r3: "no halftone dots: a grey render, not a page"); the tone layer stays grey for CSP's
#: own tone to be laid on it.
DOTS_LPI = (0, 50, 60, 70, 85)
DOTS_DEG = 45.0
DEFAULT = {
    "lines": "normal",
    "tones": "screen",
    "toneStep": 5,
    # (The author, 2026-12-02: a shadow is its tone with the near shadows hatched over it, "トーン＋近景の影にハッチ",
    # after every critic of the finish said "no hatching: a 3DCG's dots".)
    "shade": "both",
    "hatchDeg": HATCH_DEG,
    "hatchMm": HATCH_MM,
    "dotsLpi": 60,
}


#: Trials of the touch the author has not taken (off unless the instruction turns them on; never asked about, never
#: assumed): to see whether a criterion holds a picture's score down before asking the author to change it (r37: the
#: critics' most frequent complaints, every round, ran against natural-by-shade and the white room floor).
#:   - naturalOutline: the crowns a model's own leaves make (a kit's plants) get the finest line just inside their
#:     edge (finish.leaf_outline; measured 2026-12-08: taken six times of six, the score as before);
#:   - floorTone: a room's floor keeps its one light grey (no white paper beyond its cast shadows).
#:   - leafOwn (2026-12-08): every crown's leaves each as the light finds them, no masses drawn over them and no gap
#:     between them closed (a kit's plants are drawn so without it: develop.py; this is for the others' too).
TRIALS = ("naturalOutline", "floorTone", "leafOwn")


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
    if out["tones"] not in TONES:
        out["tones"] = DEFAULT["tones"]
    if out["dotsLpi"] not in DOTS_LPI:
        out["dotsLpi"] = DEFAULT["dotsLpi"]
    if out["shade"] not in SHADES:
        out["shade"] = DEFAULT["shade"]
    out["hatchMm"] = min(max(float(out["hatchMm"]), HATCH_MM_RANGE[0]), HATCH_MM_RANGE[1])
    out["hatchDeg"] = float(out["hatchDeg"]) % 180.0
    out["lineWeight"] = LINE_WEIGHT[out["lines"]]
    # (Whether the author set the slant: if not, the shadows are hatched along the way they fall, develop.)
    out["hatchGiven"] = "hatchDeg" in given
    out["hatchMmGiven"] = "hatchMm" in given
    for key in TRIALS:
        out[key] = bool(given.get(key, False))
    return out, assumed


#: Hatching over a screen tone's dots, when the author set neither its pitch nor its slant: at least this many of the
#: dots' periods apart, and at least HATCH_DOTS_OFF_DEG off the dots' rows (every 45° from DOTS_DEG: the grid's rows
#: and its diagonals). Strokes about a dot's period apart at the dots' slant beat with them into a grey moiré (r35
#: 3804 3845 3850 3811 3827: "the 50 % dots, 0.43 mm, under hatching 0.5 mm apart: an interference of grey grain
#: over 111×45 mm, neither a line nor a face"; "a screen and a hatching on one face, a muddy pattern").
HATCH_DOTS_PITCH = 2.4
HATCH_DOTS_OFF_DEG = 15.0


def hatch_over_dots(deg: float, pitch_mm: float, dpi: float, lpi: float, deg_given: bool = False, pitch_given: bool = False):
    """The hatching's slant and pitch (mm) kept clear of the screen's dots (`lpi` at `dpi`; 0: flat greys): a pitch
    at least HATCH_DOTS_PITCH dot periods, a slant HATCH_DOTS_OFF_DEG off the dots' rows; what the author set stays."""
    if not lpi:
        return deg, pitch_mm
    period_mm = 25.4 / lpi
    if not pitch_given:
        pitch_mm = min(max(pitch_mm, HATCH_DOTS_PITCH * period_mm), HATCH_MM_RANGE[1])
    if not deg_given:
        off = (deg - DOTS_DEG) % 45.0
        if off < HATCH_DOTS_OFF_DEG:
            deg = deg + (HATCH_DOTS_OFF_DEG - off)
        elif off > 45.0 - HATCH_DOTS_OFF_DEG:
            deg = deg - (off - (45.0 - HATCH_DOTS_OFF_DEG))
    return deg % 180.0, pitch_mm


def tones_of(touch: dict) -> tuple[float, ...]:
    """The tones (density 0 … 1) a touch finishes the picture in."""
    return SCREEN_TONES if touch.get("tones", DEFAULT["tones"]) == "screen" else tone_steps(touch["toneStep"])


def tone_steps(step_pct: int) -> tuple[float, ...]:
    """The tones (density 0 … 1) every step_pct %."""
    n = round(100 / step_pct)
    return tuple(round(i * step_pct / 100.0, 2) for i in range(n + 1))


#: A hatching stroke at least this wide (px): the finest pen's 0.15 mm is 1.8 px at 300 dpi, and turned to black or
#: nothing it came out 1 px in places (r22: "the hatching's strokes 1 px, 0.085 mm", 4–11 % of three pictures'
#: line pixels, which print drops).
HATCH_LEAST_PX = 2.5


def hatching(shape: tuple[int, int], px_per_mm: float, deg: float = HATCH_DEG, pitch_mm: float = HATCH_MM) -> np.ndarray:
    """Parallel strokes of the finest pen over the whole picture (ink 0–1, the strokes' edges smooth over a pixel),
    `pitch_mm` apart, slanting `deg` on the paper (y down: a positive slant rises to the right)."""
    h, w = shape
    period = pitch_mm * px_per_mm
    half = max(W_MIN_MM * px_per_mm, HATCH_LEAST_PX) / 2.0
    a = math.radians(deg)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    # Distance across the strokes (their normal), wrapped to the nearest stroke.
    across = x * math.sin(a) + y * math.cos(a)
    off = np.abs((across % period) - period / 2.0)
    dist = period / 2.0 - off
    return np.clip(half + 0.5 - dist, 0.0, 1.0).astype(np.float32)


def screen_dots(density: np.ndarray, dpi: float, lpi: float, deg: float = DOTS_DEG) -> np.ndarray:
    """A screen tone's dots for each density (0 white … 1 black): ink 0 or 1, round dots on a grid `lpi` lines per
    inch slanting `deg`, each dot's area its density (they join into a chequer at 50 % and into black with white
    holes beyond), as a printed tone is."""
    h, w = density.shape
    period = dpi / lpi
    a = math.radians(deg)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32) + 0.5
    u = (x * math.cos(a) + y * math.sin(a)) * (2.0 * math.pi / period)
    v = (-x * math.sin(a) + y * math.cos(a)) * (2.0 * math.pi / period)
    # The spot function (−1 at the cells' corners … 1 at their middles): a dot grows from each middle.
    spot = (np.cos(u) + np.cos(v)) / 2.0
    # The share of a cell above a level of the spot function, as a level: that share is inked.
    level = np.interp(1.0 - density, _SPOT_SHARE, _SPOT_LEVELS)
    return (spot > level).astype(np.float32)


def _spot_table() -> tuple[np.ndarray, np.ndarray]:
    g = np.linspace(0.0, 2.0 * math.pi, 256, endpoint=False)
    gu, gv = np.meshgrid(g, g)
    values = np.sort(((np.cos(gu) + np.cos(gv)) / 2.0).ravel())
    shares = np.linspace(0.0, 1.0, 33)
    levels = np.quantile(values, shares)
    # share s of the cell lies BELOW levels[s]: ink above it covers 1 − s.
    return shares, levels


_SPOT_SHARE, _SPOT_LEVELS = _spot_table()

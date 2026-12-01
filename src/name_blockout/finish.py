# SPDX-License-Identifier: GPL-3.0-or-later
"""仕上げのトーン: the development's tones as a manga's, not a render's.

A render's tones come out in a hundred greys: a contact shade sampled with noise into ragged bands, a haze graded
smoothly into the distance, pixels speckled where a few samples disagree. A manga background is toned in steps (a
screen tone is 10 %, 20 %, 30 %…), each step a clean area with a clean edge, and the marks that are drawn on purpose
(a floor's joints, wood's grain, a lawn's blades, a crown's leaves) drawn over them.

So the tones are finished in two parts (numbers only; develop.py calls in here):

  - the masses: each pixel's tone with the small marks taken out (the median round it), snapped to the nearest step
    (TONE_STEPS), each step's edge cleaned (each pixel takes the step most of those round it have: no ramp of
    steps across an edge, as a blur would leave);
  - the marks: where a pixel differs from its tone and from those round it by at least MARK (a mark drawn on
    purpose, not a tooth of a ragged edge) it keeps
    its own tone, snapped to a step too (a few pixels scattered are specks of noise, and go); where a mark is not
    wanted (`marks` off: a far crown, whose leaves would be specks of a pixel), the mass alone.
"""

from __future__ import annotations

import numpy as np

from .lines import fragments

#: The steps a tone takes (density: 0 white … 1 black), as screen tones go: every 5 % (the materials' own tones,
#: materials.py, are on them).
TONE_STEPS = tuple(round(i * 0.05, 2) for i in range(21))
#: A pixel this much denser or lighter than its mass is a mark drawn on purpose.
MARK = 0.12
#: How far round a pixel (px) the steps it may be a tooth of are looked for.
TOOTH_R = 2
#: …and is one of at least this many pixels of marks joined together, or it is a speck.
MARK_LEAST = 6
#: How far round a pixel its mass is taken (each a 3 × 3 median, this many times), and its step's edge cleaned
#: (px round it, one pass each).
MASS_PASSES = 2
EDGE_RS = (2, 1)


def _shifted(a: np.ndarray, r: int = 1) -> np.ndarray:
    """The (2r+1)² copies of a, each moved by one of the offsets round a pixel (the picture's edge repeated)."""
    p = np.pad(a, r, mode="edge")
    h, w = a.shape
    return np.stack([p[r + dy : r + dy + h, r + dx : r + dx + w] for dy in range(-r, r + 1) for dx in range(-r, r + 1)])


def median3(a: np.ndarray) -> np.ndarray:
    return np.median(_shifted(a, 1), axis=0).astype(a.dtype)


def box_count(mask: np.ndarray, r: int) -> np.ndarray:
    """How many of the (2r+1)² pixels round each pixel are set."""
    p = np.pad(mask.astype(np.int32), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    h, w = mask.shape
    return c[k : k + h, k : k + w] - c[0:h, k : k + w] - c[k : k + h, 0:w] + c[0:h, 0:w]


def blur(a: np.ndarray, r: int, passes: int = 2) -> np.ndarray:
    """A soft blur (a box of 2r+1, `passes` times: near a gaussian)."""
    out = a.astype(np.float32)
    k = (2 * r + 1) ** 2
    for _ in range(passes):
        p = np.pad(out, r + 1, mode="edge")
        c = p.cumsum(0).cumsum(1)
        n = 2 * r + 1
        h, w = a.shape
        out = (c[n : n + h, n : n + w] - c[0:h, n : n + w] - c[n : n + h, 0:w] + c[0:h, 0:w]) / k
    return out


def nearest_gap(d: np.ndarray, out: np.ndarray, r: int) -> np.ndarray:
    """How far each pixel's density is from the nearest of the finished tones within r of it."""
    p = np.pad(out, r, mode="edge")
    h, w = d.shape
    gap = np.full(d.shape, np.inf, dtype=np.float32)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            np.minimum(gap, np.abs(d - p[r + dy : r + dy + h, r + dx : r + dx + w]), out=gap)
    return gap


def to_steps(density: np.ndarray, steps=TONE_STEPS) -> np.ndarray:
    """Each density's nearest step (its index)."""
    s = np.asarray(steps, dtype=np.float32)
    return np.abs(density[..., None] - s).argmin(axis=-1).astype(np.uint8)


def clean_edges(index: np.ndarray, r: int = 1) -> np.ndarray:
    """Each pixel takes the step most of the pixels round it have (a ragged edge made clean, a speck taken out)."""
    best = index.copy()
    most = np.zeros(index.shape, dtype=np.int32)
    for k in np.unique(index):
        n = box_count(index == k, r)
        better = n > most
        best[better] = k
        most[better] = n[better]
    return best


def finish_tones(density: np.ndarray, shown: np.ndarray, marks: np.ndarray | None = None, steps=TONE_STEPS) -> tuple[np.ndarray, dict]:
    """The tones in steps: `density` 0 white … 1 black, `shown` where the picture has something (the sky left as
    it is), `marks` where marks drawn on purpose are kept (None: everywhere). Returns the densities and a report
    (how many greys before and after, how many pixels were marks)."""
    d = np.clip(density, 0.0, 1.0).astype(np.float32)
    mass = d
    for _ in range(MASS_PASSES):
        mass = median3(mass)
    # Each pixel's step, then each step's edge made clean: the step most of those round it have (wider first, then
    # close), so an edge runs smoothly between two steps (no ramp of steps between them, as a blur would leave).
    index = to_steps(mass, steps)
    for r in EDGE_RS:
        index = clean_edges(index, r)
    s = np.asarray(steps, dtype=np.float32)
    out = s[index]
    # A mark stands out of the tones round it: a pixel as dense as a step within TOOTH_R of it is a tooth of that
    # step's ragged edge (cleaned away above), not a mark.
    mark = (np.abs(d - out) >= MARK) & (nearest_gap(d, out, TOOTH_R) >= MARK / 2)
    if marks is not None:
        mark &= marks
    # A mark of a few pixels on its own is a speck of the render's noise, not a mark: a line, a joint, a tuft of
    # leaves drawn on purpose is MARK_LEAST pixels at least, joined.
    mark &= ~fragments(mark, MARK_LEAST)
    out[mark] = s[to_steps(d[mark], steps)]
    out = np.where(shown, out, d)
    report = {
        "greysBefore": int(np.unique(np.round(d[shown] * 255)).size) if shown.any() else 0,
        "greysAfter": int(np.unique(np.round(out[shown] * 255)).size) if shown.any() else 0,
        "markShare": round(float(mark[shown].mean()) if shown.any() else 0.0, 4),
    }
    return out, report

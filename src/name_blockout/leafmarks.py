"""The leaves of a crown, a hedge, a bush: tufts of leaves along the edges of its tones.

A crown's tones (develop.py: white, tones and black by its clumps) give its light and its shade in masses, and
masses with smooth edges read as rocks, not as leaves. A tuft is a rosette of a few pointed leaves, a few
millimetres across on the paper, of the tone of the mass it stands in: inside its mass it does not show, and where
it crosses into the next mass, or past the crown's rim, the edge between them becomes leaves. (One tuft in a few
is a step lighter than its mass: single leaves catching the light.) No line is drawn: a natural thing is told by
its shade.

Tufts of white alone over a crown's tones were tried (r21) and read as "white star flowers, confetti, snow": a
leaf is told by the edge of a mass, not by a mark of its own.

The tufts stand at fixed spots of the place (a grid over x, y and z, one tuft a cell at most), so the same tree
has the same tufts from any camera, and the same instruction gives the same picture. Blender-free: from the
picture's passes (which pixels show leaves, where they lie, how far off)."""

from __future__ import annotations

import math

import numpy as np

from .groundmarks import _hash

#: A tuft is about this wide on the paper (mm), and in the scene no smaller and no larger than this (m). (Two
#: evaluators who knew nothing of the pictures, of a target's trees: "tufts of leaves 3–5 mm on the paper".)
TUFT_MM = 2.8
TUFT_M = (0.5, 1.6)
#: Smaller than this on the paper (mm) a tuft is not drawn: a far tree keeps its tones alone.
SMALLEST_MM = 1.4
#: The grid's finest cell (m; it doubles with a tuft's width), and the share of cells that carry a tuft.
CELL_M = 0.4
KEEP = 0.85
#: A tuft is about this many cells wide: the tufts lie over one another, as leaves do.
TUFTS_OVER = 2.2
#: A tuft's leaves (how many, at the least and the most), a leaf's length (in the tuft's half width) and its width
#: (a share of its length), how far its direction strays from an even fan (a share of the angle between two).
LEAVES = (4, 7)
LEAF_LONG = (0.55, 1.0)
LEAF_WIDE = 0.42
LEAF_STRAY = 0.35


def tufts(leaf: np.ndarray, place: np.ndarray, distance: np.ndarray, per: np.ndarray, px_per_mm: float) -> list[dict]:
    """Where the tufts stand: for each, its pixel (`px`: across, down), its half width on the picture (`radiusPx`)
    and in the scene (`radiusM`), its distance and its cell's number. Far ones first.

    `leaf`: the pixels that show leaves; `place`: where each pixel's surface lies (m: x, y, z); `distance`: how far
    off (m); `per`: the metres a pixel shows across at each pixel."""
    rows, cols = np.nonzero(leaf & (distance > 0.0) & (per > 0.0))
    if not len(rows):
        return []
    at = place[rows, cols].astype(np.float64)
    each = per[rows, cols].astype(np.float64)
    wide = np.clip(TUFT_MM * px_per_mm * each, *TUFT_M)
    level = np.clip(np.rint(np.log2(wide / (TUFTS_OVER * CELL_M))), 0, 3).astype(np.int64)
    size = CELL_M * np.exp2(level)
    cell = [np.floor(at[:, k] / size).astype(np.int64) for k in range(3)]
    kept = _hash(level, *cell, salt=11) < KEEP
    off = np.zeros(len(rows))
    for k in range(3):
        spot = (cell[k] + 0.2 + 0.6 * _hash(level, *cell, salt=12 + k)) * size
        off += (at[:, k] - spot) ** 2
    rows, cols, wide, each, off = rows[kept], cols[kept], wide[kept], each[kept], off[kept]
    keys = np.stack([level[kept], *(c[kept] for c in cell)], axis=1)
    if not len(rows):
        return []
    # One pixel a cell: the nearest to its spot.
    order = np.lexsort((off, keys[:, 3], keys[:, 2], keys[:, 1], keys[:, 0]))
    keys, rows, cols, wide, each = keys[order], rows[order], cols[order], wide[order], each[order]
    first = np.ones(len(rows), dtype=bool)
    first[1:] = (keys[1:] != keys[:-1]).any(axis=1)
    out = []
    for r, c, key, w, m in zip(rows[first], cols[first], keys[first], wide[first], each[first]):
        radius = w / m / 2.0
        if 2.0 * radius < SMALLEST_MM * px_per_mm:
            continue
        out.append(
            {
                "px": (int(c), int(r)),
                "radiusPx": round(float(radius), 2),
                "radiusM": round(float(w) / 2.0, 3),
                "distanceM": round(float(distance[r, c]), 2),
                "cell": tuple(int(v) for v in key),
            }
        )
    out.sort(key=lambda t: (-t["distanceM"], t["cell"]))
    return out


def draw(
    found: list[dict], values: list[float | None], distance: np.ndarray, leaf: np.ndarray | None = None, rim: float | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """The tufts on a picture the size of `distance`: which pixels a tuft's leaves cover, and the density (0 white
    – 1 black) of each of those. `values`: each tuft's density (None: not drawn). A tuft does not cover what
    stands nearer than it (a roof before the tree), and does reach over what lies behind (the sky, a far house): a
    crown's rim is leaves. With `leaf` (the pixels that show leaves) and `rim`, a tuft lighter than `rim` is `rim`
    where it reaches past the leaves: a white leaf over a white sky would be no rim at all."""
    h, w = distance.shape
    cover = np.zeros((h, w), dtype=bool)
    density = np.zeros((h, w), dtype=np.float32)
    for tuft, value in zip(found, values):
        if value is None:
            continue
        (cx, cy), radius = tuft["px"], tuft["radiusPx"]
        x0, x1 = max(0, int(cx - radius - 1)), min(w, int(cx + radius + 2))
        y0, y1 = max(0, int(cy - radius - 1)), min(h, int(cy + radius + 2))
        if x0 >= x1 or y0 >= y1:
            continue
        key = [np.asarray(v) for v in tuft["cell"]]
        n = LEAVES[0] + min(int(float(_hash(*key, salt=21)) * (LEAVES[1] - LEAVES[0] + 1)), LEAVES[1] - LEAVES[0])
        turn = 2.0 * math.pi * float(_hash(*key, salt=22))
        yy, xx = np.mgrid[y0:y1, x0:x1]
        dx, dy = xx - cx, yy - cy
        inked = np.zeros(dx.shape, dtype=bool)
        for i in range(n):
            stray = float(_hash(*key, np.asarray(i), salt=23)) - 0.5
            angle = turn + 2.0 * math.pi * (i + LEAF_STRAY * stray) / n
            long = radius * (LEAF_LONG[0] + (LEAF_LONG[1] - LEAF_LONG[0]) * float(_hash(*key, np.asarray(i), salt=24)))
            along = dx * math.cos(angle) + dy * math.sin(angle)
            across = -dx * math.sin(angle) + dy * math.cos(angle)
            # Pointed at both ends, widest in its middle.
            half = long * LEAF_WIDE / 2.0 * np.sin(math.pi * np.clip(along / max(long, 1e-6), 0.0, 1.0)) ** 0.7
            inked |= (along >= 0.0) & (along <= long) & (np.abs(across) <= half)
        behind = distance[y0:y1, x0:x1]
        inked &= (behind <= 0.0) | (behind >= tuft["distanceM"] - 1.5 * tuft["radiusM"])
        cover[y0:y1, x0:x1] |= inked
        if leaf is not None and rim is not None and value < rim:
            density[y0:y1, x0:x1][inked] = np.where(leaf[y0:y1, x0:x1][inked], value, rim)
        else:
            density[y0:y1, x0:x1][inked] = value
    return cover, density

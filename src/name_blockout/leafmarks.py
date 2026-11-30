"""The leaves of a crown, a hedge, a bush: tufts of small leaves, each leaf with its shade under it.

A crown's tones (develop.py: white, tones and black by its clumps) give its light and its shade in masses, and
masses alone read as rocks, not as leaves. A tuft is a handful of small leaves (each pointed at both ends, a
millimetre or so long on the paper) scattered about a spot, the leaves of the tone their spot's light gives them,
and under each leaf its shade, a little down the picture: the black between the leaves is what tells them apart.
No line is drawn: a natural thing is told by its shade.

Tried and left out. r21: rosettes of a few long leaves, white alone, over the tones: "white star flowers,
confetti, snow". r22: the same rosettes of the tone of the mass each stood in, so that only the edges between
masses were leaves: "star cut-outs, broccoli": the masses stayed flat greys with round edges, and a leaf as long
as its tuft is a star.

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
#: A tuft's leaves: how many (at the least and the most), how far from the tuft's middle a leaf's own middle lies
#: (in the tuft's half width, at the most), a leaf's length (in the tuft's half width) and its width (a share of
#: its length), and how far it turns from pointing straight out of the tuft (radians, either way).
LEAVES = (9, 14)
LEAF_OUT = 0.8
LEAF_LONG = (0.38, 0.62)
LEAF_WIDE = 0.62
LEAF_TURN = 0.7
#: One leaf in this many is its tuft's lighter tone (a leaf turned to the light among its neighbours).
LIGHTER_ONE = 3
#: A leaf's shade lies under it, this far down the picture (in the tuft's half width), a pixel wider than the leaf
#: on each side. (At 0.22 and wider by 0.06 of the tuft's half width, r23, two evaluators who knew nothing of the
#: picture: "too much black": a crown's sunny side 52% black where a target's is 33%.)
SHADE_DOWN = 0.12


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


def _leaves(tuft: dict) -> list[tuple[float, float, float, float, float, bool]]:
    """A tuft's leaves, each an ellipse on the picture: its middle (px, from the tuft's), its half length and half
    width (px), its direction (radians), and whether it is one of the lighter ones."""
    key = [np.asarray(v) for v in tuft["cell"]]
    radius = tuft["radiusPx"]
    n = LEAVES[0] + min(int(float(_hash(*key, salt=21)) * (LEAVES[1] - LEAVES[0] + 1)), LEAVES[1] - LEAVES[0])
    turn = 2.0 * math.pi * float(_hash(*key, salt=22))
    out = []
    for i in range(n):
        h = [float(_hash(*key, np.asarray(i), salt=23 + k)) for k in range(5)]
        # (Evenly round the tuft, by the golden angle; farther out the later ones.)
        angle = turn + 2.399963 * i + (h[0] - 0.5) * 0.6
        off = radius * LEAF_OUT * math.sqrt((i + h[1]) / n)
        long = radius * (LEAF_LONG[0] + (LEAF_LONG[1] - LEAF_LONG[0]) * h[2]) / 2.0
        facing = angle + (h[3] - 0.5) * 2.0 * LEAF_TURN
        out.append((off * math.cos(angle), off * math.sin(angle), long, long * LEAF_WIDE, facing, h[4] < 1.0 / LIGHTER_ONE))
    return out


def draw(
    found: list[dict], values: list[dict | None], distance: np.ndarray, leaf: np.ndarray | None = None, rim: float | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """The tufts on a picture the size of `distance`: which pixels a tuft covers, and the density (0 white – 1
    black) of each of those. `values`: for each tuft (None: not drawn) the density of its leaves (`leaf`), of its
    lighter leaves (`light`) and of the shade under its leaves (`shade`; None: no shade). A tuft does not cover
    what stands nearer than it (a roof before the tree). A leaf whose middle lies on the leaves (`leaf`: the pixels
    that show leaves) is drawn whole, its tip reaching over what lies behind (the sky, a far house): a crown's rim
    is leaves. A leaf whose middle lies off them is not drawn: without the shade between them such leaves were a
    pale blur round the crown (r24, two evaluators who knew nothing of the picture: "a white fringe round the
    crowns"). The shade stays on the leaves. With `rim`, a leaf lighter than `rim` is `rim` where it reaches past
    the leaves: a white leaf over a white sky would be no rim at all."""
    h, w = distance.shape
    cover = np.zeros((h, w), dtype=bool)
    density = np.zeros((h, w), dtype=np.float32)
    for tuft, value in zip(found, values):
        if value is None:
            continue
        (cx, cy), radius = tuft["px"], tuft["radiusPx"]
        down = SHADE_DOWN * radius
        x0, x1 = max(0, int(cx - radius - 2)), min(w, int(cx + radius + 3))
        y0, y1 = max(0, int(cy - radius - 2)), min(h, int(cy + radius + down + 3))
        if x0 >= x1 or y0 >= y1:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        behind = distance[y0:y1, x0:x1]
        free = (behind <= 0.0) | (behind >= tuft["distanceM"] - 1.5 * tuft["radiusM"])
        on_leaf = leaf[y0:y1, x0:x1] if leaf is not None else np.ones(free.shape, dtype=bool)
        wider = 1.0
        marks = _leaves(tuft)
        tones = np.full(free.shape, -1.0, dtype=np.float32)
        for under in (True, False) if value.get("shade") is not None else (False,):
            for mx, my, long, wide, facing, lighter in marks:
                # A leaf grows on the crown: one whose middle lies off the leaves is not drawn.
                px, py = int(round(cx + mx)) - x0, int(round(cy + my)) - y0
                if not (0 <= py < on_leaf.shape[0] and 0 <= px < on_leaf.shape[1] and on_leaf[py, px]):
                    continue
                dx, dy = xx - (cx + mx), yy - (cy + my + (down if under else 0.0))
                along = dx * math.cos(facing) + dy * math.sin(facing)
                across = -dx * math.sin(facing) + dy * math.cos(facing)
                more = wider if under else 0.0
                # Pointed at both ends, widest in its middle.
                inked = np.abs(across) <= (wide + more) * (1.0 - (along / (long + more)) ** 2)
                if under:
                    tones[inked & on_leaf] = value["shade"]
                else:
                    tone = value["light"] if lighter else value["leaf"]
                    if rim is not None and tone < rim:
                        tones[inked] = np.where(on_leaf[inked], tone, rim)
                    else:
                        tones[inked] = tone
        inked = (tones >= 0.0) & free
        cover[y0:y1, x0:x1] |= inked
        density[y0:y1, x0:x1][inked] = tones[inked]
    return cover, density

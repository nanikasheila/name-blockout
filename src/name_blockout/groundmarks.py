"""The texture of a ground that is a lawn or bare soil: short blades on a lawn, dots on soil.

A lawn and bare soil have tones of their own (materials.py: 芝, 土), and a tone alone is a flat grey: a lawn
reads as a lawn by the short strokes of its grass, scattered all over it, in the near and middle ground. (Paving
has its joints, a road its white lines.) A mark is no boundary: it is drawn with the finest pen.

The marks stand at fixed spots of the place (a grid over its x and y, thinned with distance), so the same lawn
has the same blades from any camera, and the same instruction gives the same picture. Blender-free: from the
picture's passes (which ground each pixel shows, where it lies, how far off)."""

from __future__ import annotations

import math

import numpy as np

#: What the ground-kind pass says at a pixel (a face attribute's value): none, a lawn, bare soil.
KIND_CODES = {"草": 0.25, "土": 0.5}
#: The grid's cell near the camera (m): one mark a cell at most.
CELL_M = 0.1
#: A mark to about every GAP_MM × GAP_MM of the paper (mm), at most (KEEP). (Measured on a target picture: a lawn
#: in the light shows a third of its paper inked, 0.33; its tone gives 0.25 of that, its blades the rest.)
GAP_MM = 0.6
#: (0.4 while the tufts were 0.5 mm at the most: with them up to BLADE_MM's larger, as much ink as before.)
#: The share of cells that carry a mark where the cells are widest (the rest stay empty: a lawn's marks are not
#: a pattern); a quarter of it where they are narrowest.
KEEP = 0.9
#: A mark stands within this share of its cell from its spot, or not at all (its spot is hidden).
NEAR_SPOT = 0.2
#: A tuft's height (m), and what it may show as on the paper (mm): smaller, the marks end.
BLADE_M = (0.2, 0.3)
BLADE_MM = (0.25, 1.2)
#: (r20: "grass marks 0.7–0.85 mm the same size and spacing from the bottom up, no perspective", up to 0.5 mm
#: before: near tufts as big as they show up to 1.2 mm, shrinking and thinning with distance as things do.)
#: A tuft's blades, side by side (from one point they would make an arrowhead): one to BLADES_MOST of them, each
#: standing up to BLADE_ASIDE of the tuft's height to either side, leaning up to BLADE_LEAN degrees from upright
#: (outward the farther aside, LEAN_JITTER either way) and BLADE_SHARE of the tuft's height tall; the first one
#: full height. No two tufts alike: one sign laid all over reads as a wallpaper, not as grass.
#: Beyond the foreground the marks thin out: at n times its distance, 1/n**THIN as many to the paper.
THIN = 2.0
#: A lawn's marks stand in patches, and between the patches the lawn is bare: patches this wide (m); the share of
#: the marks from a noise's lowest (below 0: none) to its highest. (Two evaluators who knew nothing of the
#: picture, of marks spread evenly, and of marks from 0.2 to 1.6 of them: "one sign laid all over like a
#: wallpaper", "a stamp every 3–4 mm".)
PATCH_M = 2.5
PATCH = (-1.2, 3.0)
#: …and shrink: a tuft's most on the paper (BLADE_MM's larger) is 1/n**SHRINK of it there. (Slower than things
#: shrink: at twice the foreground a tuft half as tall is a dot, and a lawn of dots reads as gravel.)
SHRINK = 1.0
#: …and within the foreground too, from the nearest marks (their NEAREST_PERCENTILE distance): a street's
#: foreground is 20 m at the least, and a lawn 5–20 m off had every tuft at BLADE_MM's larger (r24: "the tufts
#: 16 px tall at the back and at the front alike, no perspective", 1389 of them). A tuft twice as far as the
#: nearest is half as tall on the paper, at most.
NEAREST_PERCENTILE = 5.0
#: (r23–r28, tufts of up to four blades, 0.7 mm tall at the most, one to every 0.62 mm, in patches from none to
#: three times as many: every round "the same ハ-shaped stamp, a symbol". Now one or two short blades, leaning
#: more, two and a half times as many to the paper: a hatching of short strokes, as a pen
#: draws a lawn, not a sign for grass.)
BLADES_MOST = 2
BLADE_ASIDE = 0.5
BLADE_LEAN = 35.0
BLADE_SHARE = (0.45, 0.9)
LEAN_JITTER = 8.0
#: The marks a picture gets at the most, the nearest: a lawn is told by its tone, its blades in the front of it
#: only, as a pen draws a lawn (r25: "short strokes 1–2 px wide spread evenly over 45 % of the picture, 1249 specks
#: under 30 px", "keep the blades to the lawn's near edge, none beyond 25 m, 150 specks a panel at the most"; a tuft
#: is one or two blades).
MARKS_MOST = 120
#: …those within this many times the nearest mark's distance, thinned evenly to MARKS_MOST (a trial with the 75
#: nearest alone: one fringe of blades along the picture's lower edge, 3.0–3.3 m off).
MARKS_BAND = 1.6
#: A dot of soil: as wide as this many pen widths; this many to a mark, within a blade's height of each other.
DOT_WIDTHS = 1.3
DOTS = 3


def _hash(*ints: np.ndarray, salt: int) -> np.ndarray:
    """A number in 0–1 for each cell (its whole-number coordinates), the same on every machine."""
    h = np.full(np.shape(ints[0]), np.uint64((0x9E3779B97F4A7C15 + salt * 0x632BE59BD9B4E019) & 0xFFFFFFFFFFFFFFFF), dtype=np.uint64)
    with np.errstate(over="ignore"):
        for v in ints:
            h ^= (
                np.asarray(v).astype(np.int64).astype(np.uint64) + np.uint64(0x9E3779B97F4A7C15) + (h << np.uint64(6)) + (h >> np.uint64(2))
            )
            h *= np.uint64(0xBF58476D1CE4E5B9)
            h ^= h >> np.uint64(31)
    return (h >> np.uint64(11)).astype(np.float64) / float(1 << 53)


def _patches(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """A number in 0–1 changing smoothly over the plane (about one up and down to a unit), fixed to the place."""
    iu, iv = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    fu, fv = u - iu, v - iv
    fu, fv = fu * fu * (3.0 - 2.0 * fu), fv * fv * (3.0 - 2.0 * fv)
    a, b = _hash(iu, iv, salt=7), _hash(iu + 1, iv, salt=7)
    c, d = _hash(iu, iv + 1, salt=7), _hash(iu + 1, iv + 1, salt=7)
    return (a + (b - a) * fu) * (1.0 - fv) + (c + (d - c) * fu) * fv


def spots(
    kind: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    distance: np.ndarray,
    px_per_mm: float,
    reach: float,
    skip: np.ndarray | None = None,
    near: float | None = None,
) -> list[dict]:
    """Where the marks stand: for each, its pixel (`px`: across, down), its spot of the ground (`atM`), its
    distance, how many metres a pixel shows there across (`mPerPx`), its kind (草, 土) and its cell's number (for
    the blades' leans).

    `kind`: each pixel's ground (KIND_CODES' values; anything else is no ground to mark); `x`, `y`: where on the
    place each pixel's surface lies (m); `distance`: how far off (m); `reach`: marks end there; `skip`: pixels to
    leave alone (a street of the town laid over the land); `near`: how far off the picture's foreground is (m):
    farther than that the marks thin out and shrink (THIN, `draw`), so a lawn recedes instead of hanging like a
    wallpaper (each mark's `farther`: its distance in foregrounds, 1 at the least)."""
    h, w = kind.shape
    out: list[dict] = []
    farther = np.maximum(distance / near, 1.0) if near else np.ones_like(distance)
    for name, code in KIND_CODES.items():
        on = (np.abs(kind - code) < 0.05) & (distance > 0.0) & (distance <= reach)
        if skip is not None:
            on &= ~skip
        if not on.any():
            continue
        # Metres a pixel shows across and up the picture, from the pass itself (no camera needed): a lawn seen
        # flat to the eye shows many metres to a pixel's row.
        across = np.hypot(np.gradient(x, axis=1), np.gradient(y, axis=1))
        up = np.hypot(np.gradient(x, axis=0), np.gradient(y, axis=0))
        gap = GAP_MM * px_per_mm
        # The cell (m) that gives a mark to every gap × gap of the paper here: where the ground lies flat to the
        # eye its rows close up and its marks stand wider apart across, as many to the paper all the same.
        need = np.sqrt(across * up) * gap
        level = np.clip(np.ceil(np.log2(np.maximum(need, 1e-6) / CELL_M)), 0, 12).astype(np.int64)
        size = CELL_M * np.exp2(level)
        ix, iy = np.floor(x / size).astype(np.int64), np.floor(y / size).astype(np.int64)
        # A cell is up to twice as wide as its marks' gap asks (the grid doubles): the wider, the more of its
        # cells carry a mark, so the marks are as dense on the paper all over (no step where the grid doubles).
        # A lawn is not even: thick in patches and thin in others (PATCH_M wide), the same patches from any camera.
        thick = np.maximum(PATCH[0] + (PATCH[1] - PATCH[0]) * _patches(x / PATCH_M, y / PATCH_M), 0.0)
        kept = _hash(level, ix, iy, salt=1) < KEEP * thick * (size / np.maximum(need, 1e-6)) ** 2 / 4.0 / farther**THIN
        # The cell's spot, and each pixel's distance from it.
        sx = (ix + 0.15 + 0.7 * _hash(level, ix, iy, salt=2)) * size
        sy = (iy + 0.15 + 0.7 * _hash(level, ix, iy, salt=3)) * size
        off = np.hypot(x - sx, y - sy)
        rows, cols = np.nonzero(on & kept & (off < NEAR_SPOT * size))
        if not len(rows):
            continue
        # One pixel a cell: the nearest to its spot.
        keys = np.stack([level[rows, cols], ix[rows, cols], iy[rows, cols]], axis=1)
        order = np.lexsort((off[rows, cols], keys[:, 2], keys[:, 1], keys[:, 0]))
        keys, rows, cols = keys[order], rows[order], cols[order]
        first = np.ones(len(rows), dtype=bool)
        first[1:] = (keys[1:] != keys[:-1]).any(axis=1)
        for r, c, key in zip(rows[first], cols[first], keys[first]):
            per = float(across[r, c])
            if per <= 0.0 or not (BLADE_MM[0] * px_per_mm <= BLADE_M[1] / per):
                continue  # too small on the paper to be a blade
            out.append(
                {
                    "px": (int(c), int(r)),
                    "atM": (round(float(sx[r, c]), 3), round(float(sy[r, c]), 3)),
                    "distanceM": round(float(distance[r, c]), 2),
                    "mPerPx": per,
                    "farther": round(float(farther[r, c]), 3),
                    "kind": name,
                    "cell": tuple(int(v) for v in key),
                }
            )
    out.sort(key=lambda s: (s["kind"], s["cell"]))
    return out


def nearest(marks: list[dict], most: int = MARKS_MOST, band: float = MARKS_BAND) -> list[dict]:
    """The marks within `band` times the nearest one's distance, `most` of them at the most (every so many, by
    distance: as thick near as far within the band), in their order."""
    if not marks:
        return marks
    first = min(m["distanceM"] for m in marks)
    inside = [i for i, m in enumerate(marks) if m["distanceM"] <= first * band]
    if len(inside) > most:
        ranked = sorted(inside, key=lambda i: (marks[i]["distanceM"], i))
        inside = [ranked[int(k * len(ranked) / most)] for k in range(most)]
    kept = set(inside)
    return [m for i, m in enumerate(marks) if i in kept]


def laid_streets(kind: np.ndarray, x: np.ndarray, y: np.ndarray, streets: list[dict], lines: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    """Where a street is laid over a lawn or bare soil (a town's street carried on over a place's land: the place
    has no road there): the pixels that show it, and how much of each a white line covers (0–1).

    `kind`, `x`, `y` as for `spots`; `streets` and `lines`: strips along the place's axes (axis "X" or "Y", atM:
    the strip's middle across, fromM and toM along, widthM)."""
    marked = np.zeros(kind.shape, dtype=bool)
    for code in KIND_CODES.values():
        marked |= np.abs(kind - code) < 0.05

    def inside(strip: dict):
        along, across = (x, y) if strip["axis"] == "X" else (y, x)
        a0, a1 = sorted((strip["fromM"], strip["toM"]))
        return across - strip["atM"], (along >= a0) & (along <= a1)

    on = np.zeros(kind.shape, dtype=bool)
    for street in streets:
        off, within = inside(street)
        on |= within & (np.abs(off) <= street["widthM"] / 2.0)
    on &= marked
    cover = np.zeros(kind.shape, dtype=np.float32)
    if not on.any():
        return on, cover
    # Metres a pixel shows across each strip (along x for a strip along Y, along y for one along X): a line
    # narrower than a pixel covers its share of it.
    per = {"X": np.hypot(np.gradient(y, axis=0), np.gradient(y, axis=1)), "Y": np.hypot(np.gradient(x, axis=0), np.gradient(x, axis=1))}
    for line in lines:
        off, within = inside(line)
        g = np.maximum(per[line["axis"]], 1e-6)
        half = line["widthM"] / 2.0
        share = (np.minimum(off + g / 2.0, half) - np.maximum(off - g / 2.0, -half)) / g
        cover = np.maximum(cover, np.where(within & on, np.clip(share, 0.0, 1.0), 0.0).astype(np.float32))
    return on, cover


def _stamp(ink: np.ndarray, cx: float, cy: float, radius: float) -> None:
    h, w = ink.shape
    x0, x1 = max(0, int(cx - radius - 1)), min(w, int(cx + radius + 2))
    y0, y1 = max(0, int(cy - radius - 1)), min(h, int(cy + radius + 2))
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    cover = np.clip(radius + 0.5 - np.hypot(xx - cx, yy - cy), 0.0, 1.0)
    np.maximum(ink[y0:y1, x0:x1], cover, out=ink[y0:y1, x0:x1])


def draw(marks: list[dict], on: np.ndarray, px_per_mm: float, pen_mm: float) -> np.ndarray:
    """The marks as ink (0–1) on a picture the size of `on` (the pixels that show a ground to mark): each tuft
    a few strokes of the finest pen side by side, upward from its spot; each mark of soil a few dots a pen's width
    across. A mark that would run over anything else (a thing standing by its spot, a path's edge) is left out:
    a mark is not to be mistaken for a part of a thing."""
    ink = np.zeros(on.shape, dtype=np.float32)
    h, w = on.shape
    radius = pen_mm * px_per_mm / 2.0
    nearest = float(np.percentile([m["distanceM"] for m in marks], NEAREST_PERCENTILE)) if marks else 0.0

    def clear(px: float, py: float) -> bool:
        c, r = int(round(px)), int(round(py))
        return 0 <= c < w and 0 <= r < h and bool(on[r, c])

    for mark in marks:
        (cx, cy), per, cell = mark["px"], mark["mPerPx"], mark["cell"]
        key = [np.asarray(v) for v in cell]
        tall = BLADE_M[0] + (BLADE_M[1] - BLADE_M[0]) * float(_hash(*key, salt=4))
        # As tall as it shows, at most BLADE_MM's larger at the nearest marks and less the farther (as things
        # shrink with distance: from the nearest, and from the foreground); none where that is under its smaller.
        farther = max(mark.get("farther", 1.0), mark.get("distanceM", 0.0) / nearest if nearest > 0 else 1.0)
        most = BLADE_MM[1] / farther**SHRINK
        if most < BLADE_MM[0]:
            continue  # so far off a tuft would be a dot: the lawn's tone alone there (r24: "the far lawn tone only")
        tall_px = min(max(tall / per, BLADE_MM[0] * px_per_mm), most * px_per_mm)
        stamps: list[tuple[float, float, float]] = []
        if mark["kind"] == "土":
            for i in range(DOTS):
                a = 2 * math.pi * float(_hash(*key, salt=10 + i))
                d = tall_px * (0.3 + 0.7 * float(_hash(*key, salt=20 + i)))
                stamps.append((cx + d * math.cos(a), cy + 0.4 * d * math.sin(a), radius * DOT_WIDTHS))
        else:
            for i in range(1 + min(BLADES_MOST - 1, int(BLADES_MOST * float(_hash(*key, salt=5))))):
                aside, share = 0.0, 1.0
                if i:
                    aside = BLADE_ASIDE * (2.0 * float(_hash(*key, salt=40 + i)) - 1.0)
                    share = BLADE_SHARE[0] + (BLADE_SHARE[1] - BLADE_SHARE[0]) * float(_hash(*key, salt=50 + i))
                lean = BLADE_LEAN * aside / BLADE_ASIDE + LEAN_JITTER * (2.0 * float(_hash(*key, salt=30 + i)) - 1.0)
                dx, dy = math.sin(math.radians(lean)), -math.cos(math.radians(lean))
                steps = max(2, int(tall_px * share * 2))
                for s in range(steps + 1):
                    t = tall_px * share * s / steps
                    stamps.append((cx + aside * tall_px + dx * t, cy + dy * t, radius))
        if all(clear(px, py) for px, py, _ in stamps):
            for px, py, r in stamps:
                _stamp(ink, px, py, r)
            mark["drawn"] = True
    return ink


def counts(marks: list[dict]) -> dict:
    """How many marks of each kind, and how far off they go (for the check: numbers, not looks)."""
    out: dict = {}
    for name in KIND_CODES:
        mine = [m for m in marks if m["kind"] == name and m.get("drawn")]
        if mine:
            out[name] = {"marks": len(mine), "fromM": min(m["distanceM"] for m in mine), "toM": max(m["distanceM"] for m in mine)}
    return out

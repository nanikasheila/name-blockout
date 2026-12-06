# SPDX-License-Identifier: GPL-3.0-or-later
"""The development's lines: a line is a boundary, and as thick as the boundary is deep.

The author's rule for a manga background's finish:

- a line stands for a boundary, between a thing and what is behind it or between two faces of a thing;
- the deeper the boundary, the thicker the line; a shallow one (a fold in a surface, a thing's foot on the ground) is
  thin;
- near things are told by their lines; in the middle distance things are told by their tones (the shapes left white
  or toned: negative space), and far away lines are all but gone;
- natural things (a tree, a bush) are told by their shade rather than by an outline: they get no line of their own,
  only the finest in the near band;
- hatching and the like (a floor's joints) are not these lines: they are drawn apart (develop.py).

How deep a boundary is, is measured as the eye sees depth: by the difference of 1/distance on its two sides (as
parallax), against the picture's own deepest boundaries (the deepest twentieth of them count 1: a room's sofa before
its wall, a lot's gatepost before the sky, a house seen from a hill before the land behind it). Beyond the picture's
foreground a boundary counts less again, by the square of its distance (the middle distance is told by tones, not
lines: a tree twice the foreground off against the sky gets half the line of one in the foreground).
So one rule gives all three: a near thing against a far wall gets a thick line; the same thing's foot on the ground
a thin one; a gatepost a few foregrounds off the finest, and a tree 200 m off against the sky none.

A line is black, and no thinner than a pen's finest (0.15 mm): a boundary too shallow for that gets no line at all
(never a paler one: a grey hair is neither a line nor a tone, and breaks into dots in print). A thing's outline
(where it stands before another surface, however little behind) is never left out near by: it gets at least the
finest line, so a stone on the ground keeps a closed outline.

Where the lines thin out, the tones take over (`tone_floor`): a standing thing in the middle distance is never left
white on a white ground.

All of it works on pictures (numpy arrays, rows from the top), with no Blender: develop.py renders the depths and
normals and calls in here.
"""

from __future__ import annotations

import math

import numpy as np

from .far import FAR_M, NEAR_M

#: The thickest line (the deepest boundary) and the thinnest (a pen's finest), in mm on the page. A boundary whose
#: depth asks for less than W_DROP_MM gets no line (it is told by the tones on its two sides); from there up to
#: W_MIN_MM it gets the finest. Every line is black.
W_MAX_MM = 0.6
W_MIN_MM = 0.15
W_DROP_MM = 0.1
#: The finest line a print keeps whole once the picture is black and white: 2 pixels at 300 dpi (0.17 mm). A
#: 0.15 mm line is 1.8 pixels there and comes out 1 pixel (0.085 mm) on a slant, or dotted (r6: a panel all 1 pixel,
#: a wall's edge a row of dots). Coarser pictures (a preview) keep W_MIN_MM.
PRINT_LEAST_MM = 0.17
PRINT_LEAST_PX = 2.0
#: A thing's line is no wider than this share of the thing's own width where it is drawn (a wire, an aerial's ring:
#: thinner than the line its depth asks for), and no thinner than the finest.
THIN_SHARE = 0.5
#: A piece of line shorter than this (mm on the page) and joined to no other is a fragment (one lump of a crown
#: just showing before another, a boundary flickering round what is drawn): not a line.
FRAGMENT_MM = 1.0
#: Beyond this (m) nothing gets a line, however deep its boundary or however far the foreground: the far band is
#: told by tones alone (a city 2 km off seen from a tower is not a grid of outlined boxes).
NO_LINE_M = 2.0 * FAR_M
#: …or this many foregrounds, when the foreground itself is beyond the far band (scales: nothing nearer).
NO_LINE_FOREGROUNDS = 2.0


def no_line_m(d_ref: float) -> float:
    """Beyond this (m) no line: NO_LINE_M, or NO_LINE_FOREGROUNDS foregrounds when the foreground is that far."""
    return max(NO_LINE_M, NO_LINE_FOREGROUNDS * d_ref)


#: Two faces fold if their normals differ by more than this.
FOLD_MIN_DEG = 30.0
#: The foreground's distance and the deepest boundaries' are kept within these (m): nearer, a boundary is as deep
#: as it gets; from the far band on nothing is deep.
D_REF_MIN = 1.5
D_REF_MAX = FAR_M
#: However near the nearest things are, the foreground counts as reaching at least this far (m): what is counted in
#: foregrounds (a boundary's fade, an outline's and a fold's reach, the tones' floor, the texture lines' and the
#: leaves' reach) is counted from here. (r28: a street seen from beside a car had its foreground 5 m off, so the
#: houses 25–50 m down the street, 5–10 foregrounds, were pale shapes with no line and no window; in a target they
#: are drawn in fine lines, windows and all, and only from 80 m or so does the air take them.)
FOREGROUND_MIN_M = 20.0
#: Indoors the same, a room's size: a room's far wall 6–8 m off is its middle distance, not its foreground (r1 of the
#: production check: with the street's 20 m every boundary in a living room counted as near, and the bookshelf on the
#: far wall got lines as thick as the chair before it).
FOREGROUND_MIN_INDOOR_M = 2.0
#: …and no farther than this (m): a room's foreground is where a pen draws its near things, whatever is nearest the
#: camera (r27: a hall seen from its corner, the nearest thing 6.7 m off, had its near band to 13.4 m: the far
#: wall's window frames 7.5–11 m off drawn 0.68–0.85 mm, as thick as a chair before one; the critics asked for the
#: bands near up to 4 m, middle 4–8 m, far beyond, and the far wall's frames 0.17 mm or less).
FOREGROUND_MOST_INDOOR_M = 4.0
#: Boundaries deeper than this share of their distance are clear ones: the nearest of them tell where the
#: picture's foreground is, the deepest how deep its boundaries get.
D_REF_GAP = 0.05
D_REF_PERCENTILE = 5.0
DEEPEST_PERCENTILE = 95.0
#: Beyond this many foregrounds off a boundary counts less: × (FADE_FROM × foreground / distance) ^ FADE_POWER.
#: (With the square, a house's eaves 2.4 foregrounds off were still drawn 0.25 mm wide: by the cube they are the
#: finest line from 2.2 foregrounds on.)
FADE_FROM = 1.0
FADE_POWER = 3.0
#: …and indoors by the square (r15: "the middle and far bands null, every line near: the desks 5–6 m off as thick
#: as the chair's inner lines", "the outline and the joints 0.17–0.25 mm, ratio 1.1" in rooms 2–8 m deep: with the
#: cube a thing twice the foreground off was already the finest. A room's depth is a few foregrounds; by the square
#: a thing there gets half the line of one in front: 0.4–0.5 mm near, 0.2–0.25 mm in the middle).
FADE_POWER_INDOOR = 2.0
#: Where one surface stands before another by more than this share of its distance, it is a thing's outline (not a
#: curved surface's own turn): it counts at least as a fold in the foreground, up to OUTLINE_REACH foregrounds off
#: (as far as a floor's joints are drawn: an outline matters more than a joint), then less with distance. So does
#: the edge of a soft thing (a bush on the ground: no fold, hardly a gap) against what is not soft.
OUTLINE_GAP = 0.01
OUTLINE_REACH = 4.0
#: A joint is no outline: where a surface's neighbour one pixel on lies in the same plane (normals within
#: JOINT_DEG) and less than JOINT_M behind it (a floor's tiles or boards, a wall's panels, a crack between them), the
#: boundary is drawn as a fold (the finest, fading as a fold does), not held as a thing's outline. (r9: the floor's
#: joints were drawn as thick as the outlines of the tables and shelves standing on it, 0.17–0.25 mm.)
JOINT_DEG = 10.0
JOINT_M = 0.1
#: The tones take over from the lines (tone_floor) from this many foregrounds off, evenly with distance.
TONE_FROM = 2.0
#: Width = W_MAX × depth^GAMMA (the square root: a boundary a quarter as deep gets half the width, so the middle
#: depths keep some weight, as a pen's three or four sizes).
GAMMA = 0.5
#: The finest line's depth: a joint's (a floor's tiles, a wall's panels), a natural thing's in the near band, a
#: thing's outline far off.
FINEST_DEPTH = (W_MIN_MM / W_MAX_MM) ** (1.0 / GAMMA)
#: A fold between two faces (no depth between them: a room's corner, a box's edge), at the foreground's distance: a
#: pen size over a joint's (r11: "the floor's joints and the wall's corner with the floor all 0.17 mm"; a room's
#: structure is drawn over its texture). Farther off it counts less, as its distance grows.
FOLD_MM = 0.22
FOLD_DEPTH = (FOLD_MM / W_MAX_MM) ** (1.0 / GAMMA)
#: A thing's outline in the foreground, however shallow (a desk before the floor it stands on): a pen size over a
#: fold's (r4: "the outlines and a floor's joints all 2 px: 63–91 % of the lines' pixels 0.17–0.25 mm"; the outline
#: 0.3–0.4 mm, a fold 0.15–0.2 mm. r15: "the outline at least 3 × a joint's": a joint prints 0.17 mm. r20, at 0.35:
#: "near, middle and far medians all 0.17–0.22 mm", asked "the near things' outline 0.4–0.5 mm").
OUTLINE_MM = 0.45
#: The widest a line may be at a distance: the foreground over the distance to this power, as a boundary's depth
#: (W_MAX_MM at the foreground; twice the foreground off 0.21 mm, three times the finest).
LINE_CAP_POWER = 3.0
#: …and in a room by the square, as its boundaries fade (FADE_POWER_INDOOR): a room is a few foregrounds deep, and
#: by the cube a desk three foregrounds off had the finest line round it (r24: "the middle band's lines all 0.169
#: mm, 95 % at 0.169–0.208 mm" in seven rooms, "the outline and a shelf's divisions the same width, a CAD drawing";
#: they asked the middle outlines 0.25–0.3 mm). By the square, twice the foreground off 0.3 mm, three times 0.2 mm:
#: still the finest over most of a room's middle band, which runs to OUTLINE_REACH foregrounds (r31: "the middle
#: band's outlines 0.169–0.187 mm, as thin as the joints", five panels). By the power 1.5: twice 0.36 mm, three times
#: 0.26 mm, four times 0.21 mm, then the finest by eight.
LINE_CAP_POWER_INDOOR = 1.5
OUTLINE_DEPTH = (OUTLINE_MM / W_MAX_MM) ** (1.0 / GAMMA)
#: A boundary pixel with fewer than this many boundary pixels in the 5 × 5 round it is a speck (a face smaller
#: than a pixel), not a line.
SPECK_UNDER = 4
#: Where the lines have thinned out (far beyond the foreground), a standing thing's lit faces are at least this
#: dense a tone: its shape reads against the white ground and sky without a line round it.
MID_TONE = 0.18

_SHIFTS = ((0, 1), (0, -1), (1, 0), (-1, 0))


def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """a[y + dy, x + dx] at [y, x], the picture's edge repeated."""
    pad = [(max(-dy, 0), max(dy, 0)), (max(-dx, 0), max(dx, 0))] + [(0, 0)] * (a.ndim - 2)
    p = np.pad(a, pad, mode="edge")
    h, w = a.shape[:2]
    y0, x0 = max(dy, 0), max(dx, 0)
    return p[y0 : y0 + h, x0 : x0 + w]


def _grow_round(mask: np.ndarray, r: int) -> np.ndarray:
    """`mask` grown by r pixels, a step at a time, by turns across and square: an octagon, near a circle (a square's
    corners would stand out as steps on a plant's outline: a T12 trial)."""
    out = mask
    for i in range(r):
        grown = out.copy()
        for dy, dx in _SHIFTS:
            grown |= _shift(out, dy, dx)
        if i % 2:
            for dy, dx in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                grown |= _shift(out, dy, dx)
        out = grown
    return out


def natural_mass(natural: np.ndarray, r: int) -> np.ndarray:
    """A plant's leaves as the mass a pen draws: its gaps narrower than about 2r pixels closed (grown by r, then
    shrunk by r, round)."""
    if r <= 0:
        return natural
    return ~_grow_round(~_grow_round(natural, r), r)


def mass_outline(massed: np.ndarray, r: int, hole_px: int, width: int) -> np.ndarray:
    """The outer edge (`width` pixels in) of a plant's mass as a pen draws it round a crown: its gaps narrower than
    about 2r closed, its holes under `hole_px` pixels filled, its steps rounded off (opened by r), so no line rings a
    gap between leaves or a sky hole in the crown."""
    if not massed.any():
        return np.zeros_like(massed)
    m = natural_mass(massed, r)
    m |= fragments(~m, hole_px)
    m = _grow_round(~_grow_round(~m, r), r)
    return m & _grow_round(~m, width)


#: A plant's mass: its leaves with the gaps between them narrower than this (mm on the page) closed. Only that
#: mass's edge gets the plant's finest line, and a texture line behind the plant is hidden across its gaps too
#: (r19 3780: the office's pot plant had every leaf against the wall outlined and the window's frame drawn through
#: its gaps: "every leaf outlined, a noise"; a tree is told by its shade, its outline only round its mass).
NATURAL_MASS_MM = 1.5


def scales(
    z: np.ndarray, thing: np.ndarray, gap: np.ndarray, least: float = FOREGROUND_MIN_M, most: float | None = None
) -> tuple[float, float]:
    """The picture's foreground distance (m: where its nearest clear boundaries are) and the distance a thing
    against the sky would be at to make the picture's deepest boundaries (1 / their jump of 1/z): the first kept
    within `least` (FOREGROUND_MIN_M; indoors FOREGROUND_MIN_INDOOR_M)–D_REF_MAX, the second within
    D_REF_MIN–D_REF_MAX (a room's foreground no farther than FOREGROUND_MOST_INDOOR_M). `gap`: each pixel's jump of
    1/z."""
    clear = thing & (gap * z > D_REF_GAP)
    if clear.any():
        near = float(np.percentile(z[clear], D_REF_PERCENTILE))
        deepest = 1.0 / max(float(np.percentile(gap[clear], DEEPEST_PERCENTILE)), 1e-6)
    else:
        near = deepest = float(np.percentile(z[thing], D_REF_PERCENTILE)) if thing.any() else D_REF_MAX
    if near > D_REF_MAX:
        # Nothing nearer than the far band (a building seen from a kilometre off, the picture's subject): its
        # nearest things are its foreground, and drawn as such (r11: a headquarters 1.2 km off, the panel's
        # subject, without one line).
        return float(near), float(max(near, deepest))
    if most is None:
        most = FOREGROUND_MOST_INDOOR_M if least < FOREGROUND_MIN_M else D_REF_MAX
    return (float(min(most, max(least, near))), float(min(D_REF_MAX, max(D_REF_MIN, deepest))))


def line_fade(z: np.ndarray, thing: np.ndarray, d_ref: float, power: float = FADE_POWER) -> np.ndarray:
    """How much a boundary's depth counts at each pixel's distance: 1 up to FADE_FROM foregrounds off, then less by
    the distance's `power` (FADE_POWER; indoors FADE_POWER_INDOOR) (0 on the sky)."""
    near = np.minimum(1.0, FADE_FROM * d_ref / np.maximum(z, 1e-3))
    return np.where(thing, near**power, 0.0).astype(np.float32)


def tone_floor(z: np.ndarray, standing: np.ndarray, d_ref: float) -> np.ndarray:
    """The least tone density each pixel should show: where the lines have thinned out with distance, a standing
    thing (`standing`: not the ground, a floor or a roof's top, not the far band's layers) gets up to MID_TONE, so
    its shape is told by its tone against the white round it; 0 elsewhere. (From TONE_FROM foregrounds off, evenly:
    the things just behind the foreground keep their white faces.)"""
    lines_left = np.minimum(1.0, TONE_FROM * d_ref / np.maximum(z, 1e-3))
    return np.where(standing, MID_TONE * (1.0 - lines_left), 0.0).astype(np.float32)


def _count(mask: np.ndarray, r: int) -> np.ndarray:
    """How many of the (2r+1)² pixels round each pixel are set."""
    padded = np.pad(mask.astype(np.int32), r + 1, mode="constant")
    total = padded.cumsum(0).cumsum(1)
    n = 2 * r + 1
    h, w = mask.shape
    return total[n : n + h, n : n + w] - total[0:h, n : n + w] - total[n : n + h, 0:w] + total[0:h, 0:w]


#: The texture lines (joints, boards) end where they cover this share of what lies at their distance: closer, they
#: are a net, not a floor's joints (a 1 m floor at 0.17 mm: tiles 4 mm across on the paper).
TEXTURE_CROWDED = 0.08
#: …measured in steps of distance this much farther each (a share), each holding at least TEXTURE_CROWD_LEAST of the
#: picture, two steps running.
TEXTURE_CROWD_STEP = 0.15
TEXTURE_CROWD_LEAST = 0.01


#: A floor (its normal's z at least this) counts its joints' crowding apart from the walls'.
JOINT_FLOOR_NZ = 0.9


def crowded_from(textured: np.ndarray, distance: np.ndarray, seen: np.ndarray, width: float = 1.0) -> float:
    """The nearest distance (m) from which the texture lines (`textured`, each pixel `width` pixels of ink across)
    cover more than TEXTURE_CROWDED of what is seen (`seen`) at that distance, step by step outward; inf when they
    never do."""
    d = distance[seen & np.isfinite(distance) & (distance > 0)]
    if d.size == 0:
        return math.inf
    lo, hi = float(d.min()), float(d.max())
    edges = [lo]
    while edges[-1] < hi:
        edges.append(edges[-1] * (1.0 + TEXTURE_CROWD_STEP))
    edges = np.asarray(edges)
    where = seen & np.isfinite(distance)
    step = np.digitize(distance[where], edges)
    counts = np.bincount(step, minlength=len(edges) + 1)
    inked = np.bincount(step, weights=textured[where].astype(np.float64) * width, minlength=len(edges) + 1)
    least = TEXTURE_CROWD_LEAST * seen.size
    steps = [k for k in range(1, len(edges) + 1) if counts[k] >= least]
    # (Two steps running: one line across a thin step at the picture's edge is no net.)
    for a, b in zip(steps, steps[1:], strict=False):
        if inked[a] / counts[a] > TEXTURE_CROWDED and inked[b] / counts[b] > TEXTURE_CROWDED:
            return float(edges[a - 1])
    return math.inf


def boundary_depths(
    z: np.ndarray,
    thing: np.ndarray,
    normal: np.ndarray | None = None,
    soft: np.ndarray | None = None,
    d_ref: float | None = None,
    deepest: float | None = None,
    ground: np.ndarray | None = None,
    natural: np.ndarray | None = None,
    least: float = FOREGROUND_MIN_M,
    joints: dict | None = None,
    fade_power: float = FADE_POWER,
    mass_px: int = 0,
    most: float | None = None,
    room_folds: np.ndarray | None = None,
) -> tuple[np.ndarray, float, float]:
    """How deep the boundary at each pixel is (0: none … 1: the deepest), marked on the boundary's near side; the
    foreground distance (`d_ref`) and the deepest boundaries' distance (`deepest`) used.

    `z`: each pixel's depth from the camera (m); `thing`: where there is a surface (not the sky); `room_folds`: see
    boundary_lines; `normal`: each
    pixel's surface normal (unit, 3 values) for the folds; `soft`: surfaces whose folds are not drawn (a crown's
    lumps, a louvre's slats); `ground`: the ground's surfaces (a lot, a lawn: their far end against the sky is a
    horizon); `natural`: natural things (a tree, a bush: told by their shade, not by an outline)."""
    q = np.where(thing, 1.0 / np.maximum(z, 1e-3), 0.0).astype(np.float32)
    gap = np.zeros_like(q)
    solid = np.zeros_like(q)  # the same, before things only (not before the sky)
    apart = np.zeros_like(q)  # the same, but for joints (a neighbour in the same plane just behind)
    joint_cos = math.cos(math.radians(JOINT_DEG))
    for dy, dx in _SHIFTS:
        behind = _shift(q, dy, dx)
        before = _shift(q, -dy, -dx)
        # A plane's 1/z runs evenly across the picture: what this pixel's surface would be one pixel on is taken
        # off, so a floor running away from the eye is no boundary.
        jump = np.where(thing, np.maximum(np.minimum(q - behind, 2 * q - before - behind), 0.0), 0.0)
        gap = np.maximum(gap, jump)
        solid = np.maximum(solid, np.where(_shift(thing, dy, dx), jump, 0.0))
        if normal is not None:
            flush = _shift(thing, dy, dx) & ((normal * _shift(normal, dy, dx)).sum(axis=-1) > joint_cos) & (_shift(z, dy, dx) - z < JOINT_M)
            apart = np.maximum(apart, np.where(flush, 0.0, jump))
        else:
            apart = gap
    # At the picture's edge there is no pixel before to tell a surface's slope by: no boundary is marked there.
    gap[0, :] = gap[-1, :] = 0.0
    gap[:, 0] = gap[:, -1] = 0.0
    if d_ref is None or deepest is None:
        found = scales(z, thing, gap, least, most)
        d_ref = found[0] if d_ref is None else d_ref
        deepest = found[1] if deepest is None else deepest
    if ground is not None:
        # Beyond the foreground, where the ground ends against the sky is a horizon, not a thing's outline: told
        # by the white ground under the sky or the backdrop's tones, with no line.
        horizon = thing & ground & (z > TONE_FROM * d_ref)
        gap = np.where(horizon, solid, gap)
        apart = np.where(horizon, np.minimum(apart, solid), apart)
    depth = np.minimum(1.0, gap * deepest) * line_fade(z, thing, d_ref, fade_power)
    # A thing's outline, however shallow: at least the finest line, up to OUTLINE_REACH foregrounds off.
    outline = thing & (apart * np.maximum(z, 1e-3) > OUTLINE_GAP)
    if soft is not None:
        # A soft thing (a crown, a bush) has no folds to end it: where it meets what is not soft (the ground it
        # sits on, the wall behind it, the sky) is its outline, unless that other surface stands before it.
        bush = thing & soft
        for dy, dx in _SHIFTS:
            other = _shift(q, dy, dx)
            outline |= bush & ~_shift(bush, dy, dx) & ((other - q) * np.maximum(z, 1e-3) <= OUTLINE_GAP)
    joint = thing & ~outline & (gap * np.maximum(z, 1e-3) > OUTLINE_GAP)
    if joints is not None:
        joints["mask"] = joint
        joints["outline"] = outline
    # A thing's outline is a pen size over a fold's in the foreground (OUTLINE_MM), down to the finest with distance:
    # by one power less than a boundary's depth fades (outdoors by the square; in a room by the distance itself, so
    # a thing in the room's middle distance keeps an outline a size over the joints', r19: "near, middle and far all
    # 0.169 mm" in rooms 4–8 m deep: by the square a desk two foregrounds off had the finest line already).
    near = np.minimum(1.0, q * d_ref)
    held = np.maximum(OUTLINE_DEPTH * near ** max(1.0, fade_power - 1.0), FINEST_DEPTH * np.minimum(1.0, q * d_ref * OUTLINE_REACH))
    depth = np.maximum(depth, np.where(outline, held, 0.0))
    if normal is not None:
        cos_min = math.cos(math.radians(FOLD_MIN_DEG))
        hard = thing if soft is None else thing & ~soft
        fold = np.zeros(q.shape, dtype=bool)
        nearest = np.zeros_like(q)
        for dy, dx in ((0, 1), (1, 0)):
            other = _shift(normal, dy, dx)
            both = hard & _shift(hard, dy, dx)
            bent = both & ((normal * other).sum(axis=-1) < cos_min)
            fold |= bent
            nearest = np.maximum(nearest, np.where(bent, np.maximum(q, _shift(q, dy, dx)), 0.0))
        # (A fold fades by the square beyond the foreground: in the middle distance a thing is its outline only.)
        # A room's own folds (the corner of two walls, a wall's foot on the floor) keep the finest line as far as
        # an outline keeps its weight (OUTLINE_REACH): by the square alone they were gone three foregrounds off
        # (r32: "the tone tells the faces apart, the line drawing has no line there", the far corner and the wall's
        # foot in two rooms; r30 the same in three).
        faded = FOLD_DEPTH * np.minimum(1.0, nearest * d_ref) ** 2
        if room_folds is not None:
            faded = np.where(room_folds, np.maximum(faded, FINEST_DEPTH * np.minimum(1.0, nearest * d_ref * OUTLINE_REACH)), faded)
        depth = np.maximum(depth, np.where(fold, faded, 0.0))
        # A joint is drawn with the finest line: never more (its own gap counts nothing), less with distance.
        depth = np.where(joint, FINEST_DEPTH * np.minimum(1.0, q * d_ref) ** 2, depth)
    # However deep its boundary, a line is no wider than its distance allows: from the foreground on, by the
    # LINE_CAP_POWER of the foreground over the distance (in a room LINE_CAP_POWER_INDOOR; at least the finest line). The near things' lines are then
    # the widest, the middle distance's thinner and the far's the finest. (r21: "middle 0.273 mm over near 0.195
    # mm", "far 0.20 mm as wide as the middle 0.193 mm": a thing in the middle distance against a far wall had a deeper
    # boundary than the near things against the floor they stand on.)
    cap_power = LINE_CAP_POWER_INDOOR if fade_power <= FADE_POWER_INDOOR else LINE_CAP_POWER
    depth = np.minimum(depth, np.maximum(np.minimum(1.0, q * d_ref) ** cap_power, FINEST_DEPTH))
    if natural is not None:
        # A natural thing is told by its shade, not by a line round it: none of its boundaries get a line, not even
        # its mass's edge (r17: "every leaf and twig outlined in 0.17 mm"; r20, its mass outlined: "closed outlines
        # round the leaves, white inside, white cut-outs", four panels; the author: "trees by their shade, not their
        # outline"). Its shade and the light side's tone tell it from what is behind (develop's leaf masses).
        depth = np.where(thing & natural, 0.0, depth)
    depth[depth < 1e-3] = 0.0  # rounding on an even plane
    depth[(depth > 0) & (_count(depth > 0, 2) < SPECK_UNDER)] = 0.0
    return depth.astype(np.float32), d_ref, deepest


def fold_mm() -> float:
    """The finest line's width (a joint's at the foreground's distance; mm on the page): Freestyle's lines'."""
    return W_MAX_MM * FINEST_DEPTH**GAMMA


def finest_px(px_per_mm: float, by: int = 1) -> float:
    """The finest line in pixels of a picture drawn `by` times as large: W_MIN_MM, and no thinner than a print keeps
    (PRINT_LEAST_PX at the picture's own size, when PRINT_LEAST_MM is that many pixels or more)."""
    least = PRINT_LEAST_PX if PRINT_LEAST_MM * px_per_mm >= PRINT_LEAST_PX else 0.0
    return max(W_MIN_MM * px_per_mm, least) * by


def widths(depth: np.ndarray, px_per_mm: float, weight: float = 1.0, by: int = 1) -> np.ndarray:
    """Each boundary pixel's line width in pixels (0: no line) of a picture drawn `by` times as large (`px_per_mm`
    its own): as its depth asks, no thinner than the finest (finest_px), and none where the depth asks for under
    W_DROP_MM; `weight`: the touch's (touch.py), on the deepest line."""
    mm = W_MAX_MM * weight * np.power(depth, GAMMA, dtype=np.float32)
    return np.where(mm >= W_DROP_MM, np.maximum(mm * px_per_mm * by, finest_px(px_per_mm, by)), 0.0).astype(np.float32)


def thickness(z: np.ndarray, thing: np.ndarray, reach: int) -> np.ndarray:
    """How many pixels wide the surface at each pixel is, across the rows or down the columns (the narrower), counted
    up to `reach` each way (2 × reach + 1: that wide or wider). One surface runs on while its distance changes by
    under D_REF_GAP from pixel to pixel; a thing going off the picture's edge is taken to go on."""
    q = np.where(thing, 1.0 / np.maximum(z, 1e-3), 0.0).astype(np.float32)
    best = np.full(q.shape, np.inf, dtype=np.float32)
    for dy, dx in ((0, 1), (1, 0)):
        run = np.ones(q.shape, dtype=np.float32)
        for sy, sx in ((dy, dx), (-dy, -dx)):
            other = _shift(q, sy, sx)
            link = thing & _shift(thing, sy, sx) & (np.abs(q - other) <= D_REF_GAP * np.maximum(q, other))
            alive = link
            for k in range(1, reach + 1):
                run += alive
                if k < reach:
                    alive = alive & _shift(link, sy * k, sx * k)
        best = np.minimum(best, run)
    return best


def no_wider_than_the_thing(width: np.ndarray, z: np.ndarray, thing: np.ndarray, finest: float) -> np.ndarray:
    """The widths, each no more than THIN_SHARE of its thing's own width there (and no less than `finest`, the
    finest line in pixels): a wire or an aerial's ring is not drawn thicker than it is."""
    top = float(width.max()) if width.size else 0.0
    if top <= finest:
        return width
    wide = thickness(z, thing, int(math.ceil(top / THIN_SHARE)))
    return np.where(width > 0, np.minimum(width, np.maximum(finest, THIN_SHARE * wide)), 0.0).astype(np.float32)


#: A line's piece left shorter than this (mm) where a nearer thing took the rest of it goes too (r27: "the house's
#: lines behind the tree cut into 10–40 px dashes and short strokes, a bundle of lines that mean nothing", "the
#: branches' lines dotted in 1–3 mm bits", 3796 3804; r22 the same).
CUT_PIECE_MM = 3.0


def cut_pieces(mask: np.ndarray, cut: np.ndarray, under: int) -> np.ndarray:
    """Where `mask`'s pieces with fewer than `under` pixels (fragments) touch `cut` (where a nearer thing took a
    line): what is left of a line round a tree's leaves, not a line of its own."""
    small = fragments(mask, under)
    if not small.any() or not cut.any():
        return np.zeros_like(mask)

    def spread(a: np.ndarray) -> np.ndarray:
        out = a.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy or dx:
                    out |= _shift(a, dy, dx)
        return out

    got = small & spread(cut)
    while True:
        more = small & spread(got)
        if (more == got).all():
            return got
        got = more


def fragments(mask: np.ndarray, under: int) -> np.ndarray:
    """Where `mask`'s pieces (pixels joined side to side or corner to corner) have fewer than `under` pixels."""
    h, w = mask.shape
    if under <= 1 or not mask.any():
        return np.zeros((h, w), dtype=bool)
    label = np.where(mask, np.arange(1, h * w + 1, dtype=np.int32).reshape(h, w), 0)

    def round_it(a: np.ndarray, pick) -> np.ndarray:
        rows = a.copy()
        pick(rows[:, 1:], a[:, :-1], out=rows[:, 1:])
        pick(rows[:, :-1], a[:, 1:], out=rows[:, :-1])
        both = rows.copy()
        pick(both[1:], rows[:-1], out=both[1:])
        pick(both[:-1], rows[1:], out=both[:-1])
        return both

    # Each pixel takes the largest number within `under` steps along its piece: a piece smaller than that ends up
    # with one number all over; a larger one is still changing somewhere, and is no fragment whatever its counts.
    for _ in range(under):
        label = np.where(mask, round_it(label, np.maximum), 0)
    lowest = round_it(np.where(mask, label, np.iinfo(np.int32).max), np.minimum)
    unsettled = mask & ((round_it(label, np.maximum) != label) | (lowest != label))
    still = np.zeros(h * w + 2, dtype=bool)
    still[label[unsettled]] = True
    counts = np.bincount(label.ravel(), minlength=h * w + 2)
    return mask & (counts[label] < under) & ~still[label]


def stroke(width: np.ndarray) -> np.ndarray:
    """The ink (0–1) of black lines `width` pixels wide centred on the pixels where width > 0: round, their edges
    smooth; a line thinner than a pixel covers that share of its pixel (the picture is too coarse for it)."""
    half = width / 2.0
    ink = np.where((width > 0) & (width < 1), width, 0.0).astype(np.float32)
    wide = width >= 1
    v = np.where(wide, half, -np.inf).astype(np.float32)
    top = float(half.max()) if half.size else 0.0
    if top >= 0.5:
        # Each pixel's best (half width − distance) over the line pixels round it (a chamfer: 1 along the rows and
        # columns, √2 across), so a line is as wide as its own boundary is deep.
        steps = [(dy, dx, np.float32(1.0)) for dy, dx in _SHIFTS]
        steps += [(dy, dx, np.float32(math.sqrt(2.0))) for dy, dx in ((1, 1), (1, -1), (-1, 1), (-1, -1))]
        h, w = width.shape
        for _ in range(int(math.ceil(top + 0.5))):
            best = v.copy()
            for dy, dx, cost in steps:
                to = (slice(max(-dy, 0), h - max(dy, 0)), slice(max(-dx, 0), w - max(dx, 0)))
                frm = (slice(max(dy, 0), h - max(-dy, 0)), slice(max(dx, 0), w - max(-dx, 0)))
                np.maximum(best[to], v[frm] - cost, out=best[to])
            v = best
        ink = np.maximum(ink, np.clip(v + 0.5, 0.0, 1.0))
    return ink


def shrink(ink: np.ndarray, by: int) -> np.ndarray:
    """A picture drawn `by` times as large, brought down (each pixel the mean of its by × by)."""
    if by == 1:
        return ink
    h, w = ink.shape[0] // by, ink.shape[1] // by
    return ink[: h * by, : w * by].reshape(h, by, w, by).mean(axis=(1, 3)).astype(np.float32)


def boundary_lines(
    z: np.ndarray,
    thing: np.ndarray,
    normal: np.ndarray | None,
    soft: np.ndarray | None,
    px_per_mm: float,
    by: int = 1,
    d_ref: float | None = None,
    deepest: float | None = None,
    flat: np.ndarray | None = None,
    ground: np.ndarray | None = None,
    natural: np.ndarray | None = None,
    weight: float = 1.0,
    least: float = FOREGROUND_MIN_M,
    fade_power: float = FADE_POWER,
    room_folds: np.ndarray | None = None,
) -> tuple[np.ndarray, dict]:
    """The lines' ink (0–1) at the picture's size, from passes drawn `by` times as large; and what was measured
    (the foreground distance, the deepest boundaries' distance, the share of the picture inked and the lines'
    widths, by band). `flat`: surfaces that get no lines of their own (the far band's layers: flat tones);
    `ground`: the ground's surfaces (no line where they end against the sky far off); `natural`: natural things
    (trees, bushes: no outline of their own beyond the near band); `least`: the nearest the foreground is counted
    (FOREGROUND_MIN_M outdoors, FOREGROUND_MIN_INDOOR_M in a room); `fade_power`: how lines thin beyond the
    foreground (FADE_POWER outdoors, FADE_POWER_INDOOR in a room); `room_folds`: a room's big surfaces (its walls,
    floor and ceiling), whose folds keep the finest line to OUTLINE_REACH foregrounds."""
    lined = thing if flat is None else thing & ~flat
    if d_ref is None or deepest is None:
        # The picture's scales from the things that are lined (a backdrop's skyline is not its foreground).
        found = boundary_depths(z, lined, ground=ground, least=least)[1:]
        d_ref = found[0] if d_ref is None else d_ref
        deepest = found[1] if deepest is None else deepest
    joints: dict = {}
    mass_px = int(round(NATURAL_MASS_MM * px_per_mm * by / 2))
    depth, d_ref, deepest = boundary_depths(
        z, thing, normal, soft, d_ref, deepest, ground, natural, least, joints, fade_power, mass_px, room_folds=room_folds
    )
    if flat is not None:
        depth[flat] = 0.0
    depth[z > no_line_m(d_ref)] = 0.0
    # A floor's joints end where they close up into a net (crowded_from): each marked pixel a finest line's width.
    joint = joints.get("mask")
    crowd = math.inf
    if joint is not None and normal is not None:
        marked = joint & (depth > 0)
        up = normal[..., 2] > JOINT_FLOOR_NZ
        for part in (up, ~up):
            found = crowded_from(marked, z, thing & part, finest_px(px_per_mm, by))
            if math.isfinite(found):
                depth[marked & part & (z >= found)] = 0.0
                crowd = min(crowd, found)
    width = widths(depth, px_per_mm, weight, by)
    width = no_wider_than_the_thing(width, z, thing, finest_px(px_per_mm, by))
    width[fragments(width > 0, int(round(FRAGMENT_MM * px_per_mm * by)))] = 0.0
    drawn = stroke(width)
    # The widths told apart: a thing's lines (its outline, its folds) and a surface's joints (a floor's tiles, a
    # wall's panels: drawn apart, as hatching is, the finest; the author's rule). Counted together the joints' many
    # finest pixels hid the outlines' widths in the report (r19: "near 0.169 mm" where the outlines were 0.35).
    joint_px = joint if joint is not None else np.zeros(width.shape, dtype=bool)
    bands = room_bands(d_ref) if least < FOREGROUND_MIN_M else None
    mm = width / (px_per_mm * by)
    info = {
        "foregroundM": round(d_ref, 2),
        "jointsCrowdedM": round(crowd, 2) if math.isfinite(crowd) else None,
        "deepestM": round(deepest, 2),
        "inkShare": round(float(drawn.mean()), 4),
        "bands": bands_report(width, z, thing, bands),
        "widthsMm": widths_report(np.where(joint_px, 0.0, mm), z, bands),
        "jointsMm": widths_report(np.where(joint_px, mm, 0.0), z, bands),
        # (Of those, the things' outlines alone: their folds are the finest lines a near thing has, and the many
        # folds of a room's furniture made the near band's median the finest, r19 trial.)
        "outlinesMm": widths_report(np.where(joints.get("outline", np.zeros(width.shape, dtype=bool)) & ~joint_px, mm, 0.0), z, bands),
    }
    # Where the nearest things are, unclamped (the foreground counts from FOREGROUND_MIN_M outdoors): the near shadows
    # are hatched round them only (develop.hatch_reach).
    info["nearestM"] = round(
        d_ref if least < FOREGROUND_MIN_M else boundary_depths(z, lined, ground=ground, least=D_REF_MIN, most=D_REF_MAX)[1], 2
    )
    if least < FOREGROUND_MIN_M:
        info["bandsM"] = {k: [round(lo, 2), round(hi, 2) if math.isfinite(hi) else None] for k, (lo, hi) in room_bands(d_ref).items()}
    return shrink(drawn, by), info


#: A distance band with under this share of the picture in it is left out of the reports.
BAND_MIN_SHARE = 0.002


#: A room's bands, in foregrounds (r16: every room's report said "middle and far: none" since the street's bands
#: are 25 and 250 m; the evaluators read it as "every line drawn as near" in rooms 4–9 m deep, though the desks at
#: the back are drawn thinner): near up to ROOM_BANDS[0] foregrounds, middle up to ROOM_BANDS[1] (OUTLINE_REACH,
#: as far as an outline keeps its weight), far beyond.
ROOM_BANDS = (2.0, OUTLINE_REACH)


def _bands() -> dict:
    return {"near": (0.0, NEAR_M), "middle": (NEAR_M, FAR_M), "far": (FAR_M, math.inf)}


def room_bands(d_ref: float) -> dict:
    """The distance bands of a room (m) for its foreground `d_ref`."""
    a, b = (k * d_ref for k in ROOM_BANDS)
    return {"near": (0.0, a), "middle": (a, b), "far": (b, math.inf)}


def widths_report(mm: np.ndarray, z: np.ndarray, bands: dict | None = None) -> dict:
    """The lines' widths (mm: the median and the 95th percentile) in each distance band (`bands`: a room's,
    room_bands; else the street's), for checking that near and deep boundaries get the thick lines."""
    out = {}
    for name, (lo, hi) in (bands or _bands()).items():
        band = (z >= lo) & (z < hi)
        got = mm[(mm > 0) & band]
        out[name] = [round(float(np.percentile(got, q)), 3) for q in (50, 95)] if got.size and band.mean() >= BAND_MIN_SHARE else None
    return out


def bands_report(width: np.ndarray, z: np.ndarray, thing: np.ndarray, bands: dict | None = None) -> dict:
    """How much of each distance band is inked by its own boundaries' lines (near: up to 25 m; middle: up to 250 m;
    far: beyond): the lines' area (each boundary pixel's width) over the band's, for checking that lines thin out
    with distance. (A near thing's line before a far backdrop is the near band's.)"""
    out = {}
    area = width
    for name, (lo, hi) in (bands or _bands()).items():
        where = thing & (z >= lo) & (z < hi)
        # A band with next to nothing in it (a sliver at the picture's edge) tells nothing.
        out[name] = round(min(1.0, float(area[where].sum() / where.sum())), 4) if where.mean() >= BAND_MIN_SHARE else None
    return out


#: The texture lines (Freestyle's) carry their distance from the camera in their colour, so a line Freestyle draws
#: through a nearer surface can be told and taken out (r4: a stair's edge 5 m off ran down across a wall 2.5 m off;
#: Freestyle judges a long edge's visibility once for all of it). Distances up to DIST_CODE_M, coded on a log scale
#: in DIST_KNOTS pieces (the same pieces both ways: exact).
DIST_CODE_M = 1000.0
DIST_KNOTS_M = np.concatenate(([0.0], np.geomspace(0.1, DIST_CODE_M, 31)))
DIST_CODES = np.log1p(DIST_KNOTS_M) / math.log1p(DIST_CODE_M)
#: A line is behind the surface it is drawn over when farther than the farthest surface within a pixel of it by this
#: share and these metres (a fold drawn on its own surface, or along the edge before a farther one, is not). Wide:
#: Freestyle takes a long edge's distance between its ends as it runs across the picture, not as it runs away, and
#: a lot's joint 26 m off comes out up to 20 % farther (8-bit steps add 4 %).
HIDDEN_SHARE = 0.25
HIDDEN_M = 0.3
#: …but over a plant left out of the texture lines' pass (it has no lines of its own: every stroke over it is
#: another thing's) by only this share and these metres (r15: a window's frame 1 m behind a houseplant 4.5 m off
#: was drawn across its leaves, within the wide margin).
HIDDEN_TIGHT_SHARE = 0.06
HIDDEN_TIGHT_M = 0.08


def distance_of(code: np.ndarray) -> np.ndarray:
    """A texture line's distance from the camera (m) from its colour's code (0–1, linear light)."""
    return np.interp(code, DIST_CODES, DIST_KNOTS_M)


def hidden_strokes(
    rgba: np.ndarray, z: np.ndarray, cos: np.ndarray, seen: np.ndarray, tight: np.ndarray | None = None, mass_px: int = 1
) -> np.ndarray:
    """Where a texture line (`rgba` as stored: sRGB, its colour its distance's code) lies behind the surface it is
    drawn over: `z` each pixel's surface depth (m along the view), `cos` each pixel's ray's cosine to the view
    (distance × cos = depth), `seen` where there is a surface (elsewhere nothing is in front); `tight`: where the
    surface is one with no strokes of its own (a plant left out of the pass): there by HIDDEN_TIGHT_*, and across
    its gaps up to `mass_px` pixels from it (natural_mass: a line behind a plant is not drawn between its leaves)."""
    c = np.clip(rgba[..., 0].astype(np.float64), 0.0, 1.0)
    code = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    depth = distance_of(code) * cos
    far = np.where(seen, z, np.inf).astype(np.float64)
    nearby = far.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            nearby = np.maximum(nearby, np.roll(np.roll(far, dy, axis=0), dx, axis=1))
    behind = depth > nearby * (1.0 + HIDDEN_SHARE) + HIDDEN_M
    if tight is not None:
        # (The nearest surface round the pixel, not the farthest: a stroke along a plant's edge is over the plant.)
        own = np.where(seen & tight, z, np.inf).astype(np.float64)
        close = own.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                close = np.minimum(close, np.roll(np.roll(own, dy, axis=0), dx, axis=1))
        if mass_px > 1:
            # Across the gaps of its mass: the plant's nearest depth within mass_px, where its mass closes over.
            gaps = natural_mass(seen & tight, mass_px) & ~(seen & tight)
            spread = close.copy()
            for _ in range(mass_px):
                for axis in (0, 1):
                    spread = np.minimum(spread, np.minimum(np.roll(spread, 1, axis=axis), np.roll(spread, -1, axis=axis)))
            close = np.where(gaps, spread, close)
        behind |= np.isfinite(close) & (depth > close * (1.0 + HIDDEN_TIGHT_SHARE) + HIDDEN_TIGHT_M)
    return (rgba[..., 3] > 0.02) & behind

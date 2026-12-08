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

import math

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


def box_sum(a: np.ndarray, r: int) -> np.ndarray:
    """The sum of the (2r+1)² values round each pixel."""
    p = np.pad(a.astype(np.float64), r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    h, w = a.shape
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


#: With a few screen tones (a wide gap below black), a density is ベタ only from here: a deep cast shadow (0.8) is the
#: densest grey, not a black the picture did not mean.
BLACK_FROM = 0.9


def to_steps(density: np.ndarray, steps=TONE_STEPS) -> np.ndarray:
    """Each density's nearest step (its index); where black is a wide step over the greys, black only from
    BLACK_FROM."""
    s = np.asarray(steps, dtype=np.float32)
    nearest = np.abs(density[..., None] - s).argmin(axis=-1).astype(np.uint8)
    if s.size > 2 and s[-1] >= 1.0 and s[-1] - s[-2] > 0.2:
        greys = np.abs(density[..., None] - s[:-1]).argmin(axis=-1).astype(np.uint8)
        nearest = np.where(density >= BLACK_FROM, np.uint8(s.size - 1), greys)
    return nearest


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


def surface_mode(index: np.ndarray, keys: np.ndarray, where: np.ndarray) -> np.ndarray:
    """Each surface's pixels (`keys`, where `where`) given the step most of them have: one screen tone to a face."""
    out = index.copy()
    if not where.any():
        return out
    _, inverse = np.unique(keys[where], return_inverse=True)
    n = int(index.max()) + 1
    counts = np.bincount(inverse * n + index[where].astype(np.int64), minlength=(inverse.max() + 1) * n)
    out[where] = counts.reshape(-1, n).argmax(axis=1)[inverse].astype(index.dtype)
    return out


def finish_tones(
    density: np.ndarray,
    shown: np.ndarray,
    marks: np.ndarray | None = None,
    steps=TONE_STEPS,
    keys: np.ndarray | None = None,
    apart: np.ndarray | None = None,
) -> tuple[np.ndarray, dict]:
    """The tones in steps: `density` 0 white … 1 black, `shown` where the picture has something (the sky left as
    it is), `marks` where marks drawn on purpose are kept (None: everywhere), `keys` each pixel's surface (≥ 0; a
    face's tone is the step most of it has, as a screen tone is laid on a face: none where < 0), `apart` what keeps
    its own values whatever the picture's greys come to (a model's leaves in their three values: neither counted
    among the picture's greys or its white, nor lightened with them). Returns the densities and a report (how many
    greys before and after, how many pixels were marks)."""
    d = np.clip(density, 0.0, 1.0).astype(np.float32)
    mass = d
    for _ in range(MASS_PASSES):
        mass = median3(mass)
    # Each pixel's step, then each step's edge made clean: the step most of those round it have (wider first, then
    # close), so an edge runs smoothly between two steps (no ramp of steps between them, as a blur would leave).
    index = to_steps(mass, steps)
    own = index
    for r in EDGE_RS:
        index = clean_edges(index, r)
    lightened = 0
    if keys is not None:
        # (A face's step from its own pixels, as they were before the edges were cleaned: seen in pieces between a
        # tree's leaves, its pieces took the leaves' steps there, and the wall's tone changed with how the leaves
        # in front of it were drawn. 2026-12-08, the garden: a near wall toned or white, a window's glass dense or
        # white, by the leaves' black alone.)
        faces = shown & (keys >= 0)
        index = np.where(faces, surface_mode(own, keys, faces), index)
    s = np.asarray(steps, dtype=np.float32)
    out = s[index]
    # A mark stands out of the tones round it: a pixel as dense as a step within TOOTH_R of it is a tooth of that
    # step's ragged edge (cleaned away above), not a mark.
    # (With a few screen tones, a mark is two of their steps off its face's tone: one step off is the texture's grain.)
    least = max(MARK, 2 * float(np.diff(s).min())) if s.size > 1 else MARK
    mark = (np.abs(d - out) >= least) & (nearest_gap(d, out, TOOTH_R) >= least / 2)
    if marks is not None:
        mark &= marks
    # A mark of a few pixels on its own is a speck of the render's noise, not a mark: a line, a joint, a tuft of
    # leaves drawn on purpose is MARK_LEAST pixels at least, joined.
    mark &= ~fragments(mark, MARK_LEAST)
    marked = to_steps(d[mark], steps)
    if keys is not None:
        # Lighter all together (the marks with their faces: a mark is told against its face's own step).
        if apart is None or not apart.any():
            index, lightened = lighten(index, shown, len(steps))
        else:
            # (Counted as the picture's black is. 2026-12-08, the garden: with a third of the picture a tree's leaves,
            # their shade's tone took the darkest grey over MOST_DARK and every grey went a step lighter, "the far
            # houses' windows blots with no edge, the walls in shade gone", two readers of three for the leaves
            # kept apart.)
            counted = index.copy()
            counted[apart] = len(steps) - 1
            counted, lightened = lighten(counted, shown, len(steps))
            index = np.where(apart, index, counted)
        out = s[index]
        marked = np.where((marked >= 1) & (marked <= len(steps) - 2), np.maximum(marked.astype(np.int64) - lightened, 0), marked)
    out[mark] = s[marked]
    out = np.where(shown, out, d)
    report = {
        "greysBefore": int(np.unique(np.round(d[shown] * 255)).size) if shown.any() else 0,
        "greysAfter": int(np.unique(np.round(out[shown] * 255)).size) if shown.any() else 0,
        "markShare": round(float(mark[shown].mean()) if shown.any() else 0.0, 4),
        "lightened": lightened,
    }
    return out, report


#: A manga's background is mostly paper: the darkest grey on at most this share of the picture, white on at least
#: this share (r3: 50 % tone over 60–100 % of six panels, "no white anywhere", "a grey photograph").
MOST_DARK = 0.25
LEAST_WHITE = 0.3
#: The lightest grey is left white only where it covers at most this share of the picture.
LIGHTEST_MOST = 0.5


def lighten(index: np.ndarray, shown: np.ndarray, n: int) -> tuple[np.ndarray, int]:
    """Lighter tones for a picture that is mostly grey: the greys all a step lighter when the darkest grey covers
    more than MOST_DARK of it, then the lightest grey left white when white covers less than LEAST_WHITE (each
    face keeps its order; black stays). Returns the steps and how many steps the greys were lightened."""
    if n < 4 or not shown.any():
        return index, 0
    out = index.copy()
    total = float(shown.sum())
    k = 0
    grey = (out >= 1) & (out <= n - 2)
    if float((shown & (out == n - 2)).sum()) / total > MOST_DARK and grey.any():
        out[grey] -= 1
        k = 1
    if float((shown & (out == 0)).sum()) / total < LEAST_WHITE:
        greys = out[shown & (out >= 1) & (out <= n - 2)]
        # (Only when another grey is left, and the lightest is not most of the picture: a close wall all one
        # grey stays grey, r4: p2 コマ4 came out white paper.)
        if np.unique(greys).size >= 2 and float((shown & (out == greys.min())).sum()) / total <= LIGHTEST_MOST:
            out[out == greys.min()] = 0
    return out, k


#: One screen tone over more than this share of the picture reads as a grey sheet, not a place (r6: one 30 % tone
#: over 92 %, 70 % and 62 % of three panels, "a grey page", the sunlit ground as grey as the walls in shade).
ONE_TONE_MOST = 0.4


def spread_tones(
    out: np.ndarray, shown: np.ndarray, lit_flat: np.ndarray, distance: np.ndarray, steps=TONE_STEPS, faces: np.ndarray | None = None
) -> tuple[np.ndarray, float]:
    """A picture whose one grey covers more than ONE_TONE_MOST of it (`shown`) told apart: that grey's lit floors and
    grounds (`lit_flat`) a step lighter (white from the lightest grey: the paper is a sunlit ground's tone), then,
    if it still covers too much, its farther part (by `distance`, the part over the limit) a step lighter too, the
    air between; the darker greys first, so what they give the lighter is told apart in turn. Black stays black.
    `faces` (an id for each pixel's face): the farther part goes face by face, farthest (by its middle distance)
    first, never part of a face (r7: a classroom's one ceiling cut 3 m off into 10 % and white along a straight
    line across the picture). Returns the densities and the largest grey's share after."""
    n = len(steps)
    total = float(shown.sum())
    if n < 3 or total == 0:
        return out, 0.0
    s = np.asarray(steps, dtype=np.float32)
    index = to_steps(out, steps).astype(np.int64)
    res = out.copy()
    # Darkest grey first: what is lightened from it is told against the lighter greys in turn (the lightest's excess
    # goes to the paper).
    # (A pixel goes one step at most: a lawn lightened is still a lawn, not paper.)
    moved = np.zeros(index.shape, dtype=bool)
    for k in range(n - 2, 0, -1):
        on = shown & (index == k)
        if float(on.sum()) <= ONE_TONE_MOST * total:
            continue
        free = on & ~moved
        move = free & lit_flat
        index[move] = k - 1
        moved |= move
        free &= ~move
        over = int((on & ~move).sum() - ONE_TONE_MOST * total)
        if over > 0:
            at = np.flatnonzero(free)
            if faces is None:
                far = at[np.argsort(-distance.ravel()[at], kind="stable")[:over]]
            else:
                by_face = at[np.argsort(faces.ravel()[at], kind="stable")]
                _, starts = np.unique(faces.ravel()[by_face], return_index=True)
                groups = [g for g in np.split(by_face, starts[1:]) if g.size]  # (none free: nothing to move)
                groups.sort(key=lambda g: -float(np.median(distance.ravel()[g])))
                sizes = np.cumsum([g.size for g in groups])
                far = np.concatenate(groups[: int(np.searchsorted(sizes, over)) + 1]) if groups else at
            index.ravel()[far] = k - 1
            moved.ravel()[far] = True
    changed = shown & (to_steps(out, steps).astype(np.int64) != index)
    res[changed] = s[index[changed]]
    shares = [float((shown & (index == k)).sum()) / total for k in range(1, n - 1)]
    return res, max(shares, default=0.0)


#: Under a room's lamps (look.light.key interior), a face out of their light is this much denser than lit (the
#: finer steps of a touch), or the next screen tone over its own.
LAMP_SHADE = 0.1


def lamp_shade(lit: np.ndarray, steps=TONE_STEPS, screen: bool = False) -> np.ndarray:
    """The densities of a room's faces out of its lamps' light: each a step over its own lit density (`lit`), not
    the material's tone in the sun's shadow. A room is lit all round by its lamps and the light off its walls: a
    wall turned from them is a shade of its own white, a shelf of its own wood (r7: under the ceiling's light every
    upright face fell to the shadow's 30 %, the walls, the shelves, the pots and the sashes one grey). Black stays."""
    if not screen:
        return np.where(lit >= 1.0, lit, np.minimum(lit + LAMP_SHADE, 1.0)).astype(lit.dtype)
    s = np.asarray(steps, dtype=np.float32)
    index = to_steps(lit, steps).astype(np.int64)
    black = index == s.size - 1
    return np.where(black, s[-1], s[np.minimum(index + 1, s.size - 2)]).astype(lit.dtype)


#: A picture more than this share in shadow has no sunlit side to tell its shadows against (an overcast street, a
#: room in the shade): its shadows are not set apart.
SHADOW_APART_MOST = 0.8


def shadow_apart(
    out: np.ndarray, shadow: np.ndarray, lit: np.ndarray, where: np.ndarray, steps=TONE_STEPS, lightened: int = 0
) -> np.ndarray:
    """A shadow a screen tone darker than its surface in the light (r4: "the same dots in and out of the shadow; a
    shadow on white paper stays white"). `out` the finished densities, `shadow` where the light does not reach,
    `lit` each pixel's density lit (its material's tone, before finishing), `where` the pixels this is for (not
    leaves, not the far band), `lightened` how many steps finish_tones lightened the greys. A shadow pixel is at
    least a step over its lit tone's step (black stays black; never black from a grey)."""
    n = len(steps)
    shown = where & shadow
    if n < 3 or not shown.any() or float(shown.sum()) > SHADOW_APART_MOST * float(where.sum()):
        return out
    s = np.asarray(steps, dtype=np.float32)
    own = to_steps(lit[shown], steps).astype(np.int64)
    own = np.where((own >= 1) & (own <= n - 2), np.maximum(own - lightened, 0), own)
    least = np.minimum(own + 1, n - 2)
    now = to_steps(out[shown], steps).astype(np.int64)
    keep = (now >= n - 1) | (own >= n - 1)
    res = out.copy()
    res[shown] = np.where(keep, out[shown], s[np.maximum(now, least)])
    return res


def shade_after(
    out: np.ndarray,
    shadow: np.ndarray,
    where: np.ndarray,
    keys: np.ndarray,
    things: np.ndarray,
    steps=TONE_STEPS,
    paper: bool = True,
) -> np.ndarray:
    """The last word on a shadow, after every lightening of the greys (`out` the finished densities): each shadow
    pixel (`shadow`, of `where`) a screen tone over its own surface lit as finished (`keys`, the lit pixels of the
    same face), else over its thing's lit faces (`things`: a sofa's side over its lit seat), else the lightest grey
    (a shadow on the paper). Black stays black; a shadow never goes black from a grey. (r23: the budgets that keep
    a picture mostly paper took a wall's and a sofa's shadow back to their lit tone, "the shadow layer does not
    reach the finish: 230 in the shadow and out of it", three groups of critics; the 影 layer 25–41 % of four rooms,
    their finish one 10 % over 60–71 %.)"""
    n = len(steps)
    shown = where & shadow
    if n < 3 or not shown.any() or float(shown.sum()) > SHADOW_APART_MOST * float(where.sum()):
        return out
    s = np.asarray(steps, dtype=np.float32)
    index = to_steps(out, steps).astype(np.int64)
    lit = where & ~shadow & (index <= n - 2)

    def lit_step(group: np.ndarray) -> np.ndarray:
        # Each shadow pixel's group's lit step (the mean of its lit pixels' steps, rounded), -1 where it has none.
        got = np.full(int(shown.sum()), -1, dtype=np.int64)
        if not lit.any():
            return got
        ids, inverse = np.unique(group[lit], return_inverse=True)
        mean = np.bincount(inverse, weights=index[lit].astype(np.float64)) / np.bincount(inverse)
        at = np.searchsorted(ids, group[shown])
        found = (at < ids.size) & (ids[np.minimum(at, ids.size - 1)] == group[shown])
        got[found] = np.round(mean[at[found]]).astype(np.int64)
        return got

    own = lit_step(keys)
    thing = lit_step(things)
    base = np.where(own >= 0, own, np.where(thing >= 0, thing, 0 if paper else -1))
    now = index[shown]
    least = np.minimum(base + 1, n - 2)
    res = out.copy()
    res[shown] = np.where((now >= n - 1) | (base < 0), out[shown], s[np.maximum(now, least)])
    return res


def value_steps(base: np.ndarray, shade: np.ndarray, n: int, upright: np.ndarray | bool = True) -> np.ndarray:
    """One table for a picture's values, in steps of `n` tones (0 white … n-1 black): a face lit is its material's
    own tone (`base`), but a pale paint standing upright (`upright`: a wall, a cupboard's side) is the paper; its
    shade and its cast shadow (`shade`) a step over lit. Black stays black, and a shade is never black from a grey.
    (r23: the light and the shade the same dots in three groups of critics, one 10 % over 60–71 % of four rooms,
    after seven rounds of lightening budgets on top of each other: the values from one rule instead. T33: every
    lit face a step lighter left a room's floor and a lawn white paper, 84–91 % of three pictures.)"""
    black = base >= n - 1
    lit = np.where(black, base, np.where(upright & (base == 1), 0, base))
    return np.where(black, base, np.where(shade, np.minimum(lit + 1, n - 2), lit)).astype(np.int64)


#: A room's floor in one grey on more than this share of the picture is the paper beyond the shadows things cast on
#: it (r24: "the floor one 10 % from the front to the back", 44–70 % of seven rooms in four groups of critics, "a 3DCG
#: floor"). Its grey kept anywhere else had a shape no pen gives it: r25 within a square round each thing ("staircase-
#: shaped white cut-outs"), r26 within 8 mm straight down the page ("a band always 94 px high under a thing's lower
#: edge"), r27 near things in the model ("the edge a wavy curve, an occlusion's blur screened: 61 % of the floor's
#: grey outside any cast shadow", 3862 3794 3793). The cast shadows (hatched or toned) and the joints tell the floor.
FLOOR_TONED_MOST = 0.3


def floor_edges(out: np.ndarray, floor: np.ndarray, shown: np.ndarray, steps=TONE_STEPS) -> np.ndarray:
    """A room's floor (`floor`, out of the cast shadows) whose lightest grey covers over FLOOR_TONED_MOST of the
    picture (`shown`): that grey the paper. A floor under the share keeps its one flat grey; darker greys and black
    stay."""
    total = float(shown.sum())
    if len(steps) < 3 or total == 0:
        return out
    grey = floor & shown & (to_steps(out, steps) == 1)
    if float(grey.sum()) <= FLOOR_TONED_MOST * total:
        return out
    res = out.copy()
    res[grey] = float(steps[0])
    return res


#: A surface's normal is told apart in this many steps per axis (a room's six walls, a roof's slopes: each its own).
SURFACE_BINS = 8


def surface_keys(ids: np.ndarray, normals: np.ndarray, bins: int = SURFACE_BINS) -> np.ndarray:
    """Each pixel's surface (one thing's faces turned one way) as a number: `ids` a number per thing (0–1, as a
    render's Object Info gives it), `normals` each pixel's unit normal (3 values)."""
    q = np.clip(np.round((normals + 1.0) * bins / 2.0), 0, bins).astype(np.int64)
    n = bins + 1
    turned = (q[..., 0] * n + q[..., 1]) * n + q[..., 2]
    return np.round(ids.astype(np.float64) * 1e6).astype(np.int64) * n**3 + turned


#: A surface over this share of the picture is one of a room's big faces (a wall, the floor, the ceiling).
BIG_FACE_SHARE = 0.02


def big_faces(keys: np.ndarray, where: np.ndarray, share: float = BIG_FACE_SHARE) -> np.ndarray:
    """The pixels (`where`) of the surfaces (`keys`) over `share` of the picture: a room's walls, floor and ceiling."""
    inside = where & (keys >= 0)
    out = np.zeros(keys.shape, dtype=bool)
    if not inside.any():
        return out
    ids, counts = np.unique(keys[inside], return_counts=True)
    out[inside] = np.isin(keys[inside], ids[counts > share * keys.size])
    return out


def by_surface(values: np.ndarray, keys: np.ndarray, where: np.ndarray) -> np.ndarray:
    """`values` with each surface's pixels (`keys`, where `where`) given the surface's mean: one tone to a face, as
    a manga tones a wall (not a render's grading across it, which cut into steps comes out as curved bands)."""
    out = values.astype(np.float32).copy()
    if not where.any():
        return out
    _, inverse = np.unique(keys[where], return_inverse=True)
    sums = np.bincount(inverse, weights=values[where].astype(np.float64))
    counts = np.bincount(inverse)
    out[where] = (sums / counts)[inverse].astype(np.float32)
    return out


#: A room's floor (an upward face at least this share of the picture) is not left the paper's white under its lamps:
#: it takes the lightest tone, as the walls square on are white and those turned a tone or two (r9: four rooms of
#: seven with a white floor of 1–5 % ink under walls in 30 %, "the floor the lightest thing in the picture, the
#: balance upside down"; the critics asked for 5–10 %).
FLOOR_SHARE = 0.08
FLOOR_WHITE_LEAST = 0.15


def room_floor(out: np.ndarray, up: np.ndarray, keys: np.ndarray, shown: np.ndarray, steps=TONE_STEPS) -> np.ndarray:
    """`out` (densities) with the white of each upward face (`up`, by its surface `keys`) covering at least
    FLOOR_SHARE of the picture (`shown`) given the lightest tone; a top smaller than that (a table's, a shelf's) and
    what is toned already as they were; none of it if less than FLOOR_WHITE_LEAST of the picture would be left white."""
    total = float(shown.sum())
    where = up & shown
    if total == 0 or not where.any():
        return out
    ids, inverse, counts = np.unique(keys[where], return_inverse=True, return_counts=True)
    big = np.zeros(where.shape, dtype=bool)
    big[where] = (counts / total >= FLOOR_SHARE)[inverse]
    s = np.asarray(steps, dtype=np.float32)
    index = to_steps(out, steps)
    white = big & (index == 0)
    # …never leaving the picture no white (r10: with the floor toned, the lightest tone covered 52–69 % of six rooms,
    # "no white left"): with less than FLOOR_WHITE_LEAST of it white then, the floor stays white. (Not "that tone
    # over ONE_TONE_MOST": a room's floor is often half of it, and with its walls white it stayed white, r20 "the
    # floor's empty white squares 25 %", seven rooms.)
    if float(((index == 0) & shown & ~white).sum()) < FLOOR_WHITE_LEAST * total:
        return out
    res = out.copy()
    res[white] = s[1]
    return res


#: A picture's greys together on at most this share of it: a manga background is mostly paper, its middle distance
#: the negative space (r19: a room's walls toned by how they turn alone, 50–64 % of five panels in tone, the near
#: wall and the far one the same 230, "the middle walls and the ceiling white, tone on 25–35 %, on the near shades
#: and the materials").
TONE_MOST = 0.35
#: …and no face gone white that leaves them on less than this share (T19: a room's one big wall went white at once,
#: from 63 % of greys to 13 %, the near wall paper with the far things toned).
TONE_LEAST = 0.25


def tone_budget(
    out: np.ndarray,
    shown: np.ndarray,
    distance: np.ndarray,
    faces: np.ndarray,
    near_m: float,
    steps=TONE_STEPS,
    most: float = TONE_MOST,
    least: float = TONE_LEAST,
) -> tuple[np.ndarray, float]:
    """A picture whose greys (not its black) cover more than `most` of it (`shown`): its faces beyond `near_m` (m,
    by each face's middle distance) a step lighter, face by face, farthest first, until the greys gone white make up
    the excess (a face lightened from a darker grey stays grey: the near and the far told a step apart on the way);
    a face whose going white would leave the greys on less than `least` of it is passed over.
    Each face one step at most; the near band, black and what has no face (`faces` < 0: leaves, the far band) as
    they were. Returns the densities and the greys' share after."""
    n = len(steps)
    total = float(shown.sum())
    if n < 3 or total == 0:
        return out, 0.0
    index = to_steps(out, steps).astype(np.int64)
    grey = shown & (index >= 1) & (index <= n - 2)
    over = int(grey.sum() - most * total)
    if over <= 0:
        return out, float(grey.sum()) / total
    at = np.flatnonzero(grey & (faces >= 0))
    by_face = at[np.argsort(faces.ravel()[at], kind="stable")]
    _, starts = np.unique(faces.ravel()[by_face], return_index=True)
    groups = [g for g in np.split(by_face, starts[1:]) if float(np.median(distance.ravel()[g])) > near_m]
    groups.sort(key=lambda g: -float(np.median(distance.ravel()[g])))
    s = np.asarray(steps, dtype=np.float32)
    res = out.copy()
    flat = res.ravel()
    idx = index.ravel()
    room = int(grey.sum() - least * total)
    for g in groups:
        if over <= 0:
            break
        k = idx[g] - 1
        whitened = int((k == 0).sum())
        if whitened > room:
            continue
        flat[g] = s[k]
        over -= whitened
        room -= whitened
    after = (shown & (to_steps(res, steps) >= 1) & (to_steps(res, steps) <= n - 2)).sum()
    return res, float(after) / total


#: The deepest shade (where a thing all but closes over a surface: under a sofa, inside a shelf, behind a door left
#: ajar) is ベタ: what a surface keeps of the sky over it, within the contact pass's reach, under this.
BETA_GAP = 0.3
#: …but never more of the picture than this (the darkest of those, then).
BETA_MOST = 0.12


def deepest_shade(open_sky: np.ndarray, where: np.ndarray, under: float = BETA_GAP, most: float = BETA_MOST) -> np.ndarray:
    """Where a picture's ベタ goes: the surfaces (in `where`: in shadow, not leaves, not the far band) that keep less
    than `under` of the sky over them, the darkest `most` of the picture at most. (A background with no black has
    nothing to hold the page together: the critics of r1 counted 0 % black in 20 panels of 22.)"""
    dark = where & (open_sky < under)
    limit = int(most * dark.size)
    if dark.sum() > limit:
        # The darkest `limit` of them (ties taken in the picture's order).
        at = np.flatnonzero(dark)
        keep = at[np.argsort(open_sky.ravel()[at], kind="stable")[:limit]]
        dark = np.zeros_like(dark)
        dark.ravel()[keep] = True
    return dark


#: A wall's ベタ is all of its shade or none: a wall (a shelf's back, a cupboard's inside) whose deepest shade is this
#: share of its shade is black all over it, else none of it. (r2: "black bells and hourglasses in the shelves,
#: across the boards: the books' shadows, not a shelf's dark".)
BETA_SURFACE = 0.5
#: On a floor or a top, ベタ only where a thing closes over it this much (under a sofa, not the foot of a corner of
#: two walls: r2 "a black triangle with white axes in it, at the foot of the walls").
BETA_GAP_FLAT = 0.2
#: …in masses at least this wide (mm on the paper): a sliver of black is a speck.
BETA_LEAST_MM = 1.0
#: …and no piece of it smaller than this square (mm on the paper).
BETA_PIECE_MM = 2.0
#: A standing face's black at least this wide (mm on the paper): a long thin face (a skirting board, a ledge) in its
#: shade is a black band across the room, read as a heavy line through the people before it (r36: "the skirting a
#: black band 3.0–3.4 mm across the picture, at the chests and waists of the two figures", 3794). Its line tells it.
BETA_STANDING_LEAST_MM = 4.0


def whole_beta(
    beta: np.ndarray,
    open_sky: np.ndarray,
    keys: np.ndarray,
    upright: np.ndarray,
    where: np.ndarray,
    px_per_mm: float,
    flat_under: float = BETA_GAP_FLAT,
) -> np.ndarray:
    """ベタ in the shapes a pen fills: on a standing surface (`upright`) all of the surface's shade (`where`) or none
    of it (BETA_SURFACE); on a floor or a top where a thing closes over it (`flat_under`: BETA_GAP_FLAT), in masses
    at least BETA_LEAST_MM wide."""
    walls = where & upright
    share = by_surface(beta.astype(np.float32), keys, walls)
    standing = walls & (share >= BETA_SURFACE)
    flat = beta & ~upright & (open_sky < flat_under)
    r = max(1, round(BETA_LEAST_MM * px_per_mm / 2))
    # A standing face's black no narrower than a floor's either (r27: "a rug's thin side black, a 12 px (1 mm) line
    # 2.4 times the near outlines, the strongest black in the picture", 3811 3831): a thin face is told by its line.
    # (A standing face's, no narrower than BETA_STANDING_LEAST_MM.)
    rs = max(r, round(BETA_STANDING_LEAST_MM * px_per_mm / 2))
    # (Measured with its pinholes closed: a lit speck in a chair's back makes no thin face of it.)
    out = (_grow(_erode(flat, r), r) & flat) | (_grow(_erode(_erode(_grow(standing, r), r), rs), rs) & standing)
    # The black's ragged edges and pinholes closed up on the things it is on (r27: "a chair's curved back a jagged
    # black, its edge in steps, white squares in it", 3794: lit specks of a curved face in its shade).
    if out.any():
        thing = keys // (SURFACE_BINS + 1) ** 3
        out |= _erode(_grow(out, r), r) & np.isin(thing, np.unique(thing[out]))
    # (No piece left under BETA_PIECE_MM² of the paper: a thin diagonal shade opened by a square leaves a row of
    # black squares at its ends, r19 "jagged steps, lumps of black where no edge is", 3811.)
    out &= ~fragments(out, round((BETA_PIECE_MM * px_per_mm) ** 2))
    return out


#: A picture's black at least this share, where it has shade deep enough for it: with less, the depth asked of a
#: shade for ベタ is eased by steps (BETA_EASED) until it is reached. (r9: four rooms of seven 0–0.5 % black, "white
#: and tones alone, flat and greyish: no black to hold the page"; the critics asked for 3–10 %, in the deepest dark.)
BETA_LEAST_SHARE = 0.03
#: The steps (what a surface keeps of the sky over it: standing, flat) tried, deepest first.
BETA_EASED = ((BETA_GAP, BETA_GAP_FLAT), (0.4, 0.3), (0.5, 0.4))


def picture_beta(
    open_sky: np.ndarray,
    keys: np.ndarray,
    upright: np.ndarray,
    where: np.ndarray,
    px_per_mm: float,
    least: float = BETA_LEAST_SHARE,
    faces: bool = False,
) -> tuple[np.ndarray, float]:
    """The picture's ベタ (deepest_shade, in whole_beta's shapes), eased step by step (BETA_EASED) while it covers
    less than `least` of the picture; and how much of the sky a surface kept that got it (the step used). With
    `faces` (a room under its lamps), still too little: its darkest faces in shade too (darkest_faces; 1.0 used)."""
    beta = np.zeros_like(where)
    used = BETA_EASED[0][0]
    for under, flat_under in BETA_EASED:
        found = whole_beta(deepest_shade(open_sky, where, under), open_sky, keys, upright, where, px_per_mm, flat_under)
        if found.sum() > beta.sum():
            beta, used = found, under
        if beta.mean() >= least:
            break
    if faces and beta.mean() < least * BETA_FACES_UNDER:
        # Nothing closes over a surface (a high room, open to its windows): its darkest faces in shade, whole.
        faces = darkest_faces(open_sky, keys, where & ~beta, least - float(beta.mean()), px_per_mm)
        if faces.any():
            beta, used = beta | faces, 1.0
    return beta, used


#: With under this share of `least` black from the shade that closes over surfaces, the darkest faces in shade are
#: black, whole, in a room under its lamps (outdoors a street's paving in shade is no ベタ) (r11: four rooms of an office, a high ceiling and a glass wall, 0 % black, "the deepest tone 50 %:
#: nothing holds the picture"; the critics asked for 3–8 %, on the near things' sides in shade).
BETA_FACES_UNDER = 1 / 3
#: …each a face this share of the picture at most (a wall in shade is no ベタ: a desk's side, a pillar's are), and
#: at least BETA_LEAST_MM across both ways (no slivers).
BETA_FACE_MOST = 0.06


def darkest_faces(open_sky: np.ndarray, keys: np.ndarray, where: np.ndarray, want: float, px_per_mm: float) -> np.ndarray:
    """Each thing's (`keys`: surface_keys) shade (`where`) whole, the things least open to the sky first, black until
    they cover `want` of the picture: each no more than BETA_FACE_MOST of it, none narrower than BETA_LEAST_MM. (A
    thing's, not a face's: a round thing's shaded side is many faces, one black stripe each, r12.)"""
    out = np.zeros_like(where)
    if want <= 0 or not where.any():
        return out
    total = where.size
    keys = keys // (SURFACE_BINS + 1) ** 3
    ids, inverse = np.unique(keys[where], return_inverse=True)
    counts = np.bincount(inverse)
    depth = np.bincount(inverse, weights=open_sky[where].astype(np.float64)) / counts
    r = max(1, round(BETA_LEAST_MM * px_per_mm / 2))
    got = 0
    for i in np.argsort(depth):
        if counts[i] > BETA_FACE_MOST * total or counts[i] < (2 * r) ** 2 * 4 or ids[i] < 0:
            continue
        face = where & (keys == ids[i])
        # (No thinner than a standing face's black: BETA_STANDING_LEAST_MM, its pinholes closed. r36 3794: the
        # skirting, the room's darkest thing, a black band 3 mm high across the picture.)
        rs = max(r, round(BETA_STANDING_LEAST_MM * px_per_mm / 2))
        face = _grow(_erode(_erode(_grow(face, r), r), rs), rs) & face
        if not face.any():
            continue
        out |= face
        got += int(face.sum())
        if got >= want * total:
            break
    return out


def _erode(mask: np.ndarray, r: int) -> np.ndarray:
    return box_count(~mask, r) == 0


def _grow(mask: np.ndarray, r: int) -> np.ndarray:
    return box_count(mask, r) > 0


#: A thing's own black (a black car, a screen that is off, dark paint) behind a rough's head or a balloon is this
#: screen tone there instead (r17: "the black stand right behind the aunt's face, 82 % of her head's box black"; the
#: picture's own ベタ already keeps clear of them).
CLEAR_DARK = 0.5


def lighten_clear(density: np.ndarray, clear: np.ndarray, where: np.ndarray) -> np.ndarray:
    """`density` (0 white … 1 black) with its black inside `clear` (and `where`) made CLEAR_DARK."""
    out = density.copy()
    out[clear & where & (density >= 0.98)] = CLEAR_DARK
    return out


#: A surface this share of it or more inside the heads' and balloons' boxes is cleared whole (finish.whole_clear).
CLEAR_SURFACE_SHARE = 0.02


def whole_clear(clear: np.ndarray, keys: np.ndarray, where: np.ndarray, least: float = CLEAR_SURFACE_SHARE) -> np.ndarray:
    """The surfaces (`keys`, where `where`) that `clear` (clear_of's boxes) takes CLEAR_SURFACE_SHARE of, whole: a
    black thing behind a head is cleared in its own shape, not cut by the head's box (r30: "square grey patches on the
    black van, edges straight, nothing to do with its body", 3804 3850, two groups of critics)."""
    out = np.zeros_like(clear)
    inside = where & (keys >= 0)
    if not (inside & clear).any():
        return out
    ids, inverse = np.unique(keys[inside], return_inverse=True)
    counts = np.bincount(inverse)
    hit = np.bincount(inverse, weights=clear[inside].astype(np.float64))
    taken = ids[hit >= np.maximum(1.0, least * counts)]
    out[inside] = np.isin(keys[inside], taken)
    return out


#: In a room, a thing's own black (a dark desk's front, a dark shelf) is ベタ on the faces mostly in its shade only
#: (under this share of a face's pixels lit); on its lit faces it is the dense screen tone (CLEAR_DARK). (r31: "a
#: dark material's faces one sheet of ベタ, only a 1–2 px white rim left: the darkest two places in the picture are
#: a desk and a shelf in the middle distance, stronger than where the chief stands", 3786; "the near thing 65 % ベタ,
#: no lines in it, a chair or a desk cannot be told", 3780.)
LIT_BLACK_SHADE_UNDER = 0.5


def lit_black(own_black: np.ndarray, shade: np.ndarray, keys: np.ndarray, under: float = LIT_BLACK_SHADE_UNDER) -> np.ndarray:
    """The surfaces (`keys`) of a thing's own black (`own_black`) with under `under` of their pixels in `shade`,
    whole: its lit faces."""
    out = np.zeros_like(own_black)
    inside = own_black & (keys >= 0)
    if not inside.any():
        return out
    ids, inverse = np.unique(keys[inside], return_inverse=True)
    counts = np.bincount(inverse)
    shaded = np.bincount(inverse, weights=shade[inside].astype(np.float64))
    out[inside] = np.isin(keys[inside], ids[shaded < under * counts])
    return out


def clear_of(shape: tuple[int, int], boxes) -> np.ndarray:
    """The pixels inside `boxes` (x0, y0, x1, y1 px): the rough's heads and the balloons, where no ベタ goes (r2: "a
    black box behind the face, 21 % of the head's box black: it fights the figure's outline")."""
    out = np.zeros(shape, dtype=bool)
    h, w = shape
    for x0, y0, x1, y1 in boxes or []:
        a, b = max(0, int(x0)), max(0, int(y0))
        c, d = min(w, int(np.ceil(x1))), min(h, int(np.ceil(y1)))
        if c > a and d > b:
            out[b:d, a:c] = True
    return out


def near_lines(ink: np.ndarray, r: int) -> np.ndarray:
    """The pixels within r of a line (`ink` > 0): where a contact's shade is drawn, as a band along the line where
    two things meet (not a soft blot spread over a wall)."""
    return box_count(ink > 0.0, r) > 0


#: A plant's black at most this share of it: its deepest shade (the core under its clumps), not every face turned
#: down (r9: the low-poly pot plants of a room 14–44 % black, "rocks, crystals", behind the people's faces).
LEAF_BLACK_MOST = 0.1
#: A leaf's black in pieces smaller than this square (mm on the paper) is a speck of the render, not a shade: it
#: takes its shade's tone (r11: a crown 25–50 m off "a render cut at a threshold", black flecks of 1–5 mm all over
#: it, 17 % of its tone; one black under a clump, not a scatter). r17: still "a scatter of black chips, 2079 of 2326
#: pieces under 30 px (2.5 mm)" in two gardens: a pen's black under a clump is at least 2 mm across.
LEAF_BLACK_LEAST_MM = 2.0


#: …and first gathered: each leaf pixel black as most of those within this (mm on the paper) are, so a scatter of
#: chips becomes the few masses under the clumps a pen draws, or goes (r19: "black specks over the grey, the
#: clumps' form and the light's side unreadable, a render's noise in two values", two gardens and a pot plant).
LEAF_BLACK_GATHER_MM = 0.6


def leaf_black_masses(
    black: np.ndarray, px_per_mm: float, least_mm: float = LEAF_BLACK_LEAST_MM, leaves: np.ndarray | None = None
) -> np.ndarray:
    """The leaves' black gathered into masses (within `leaves`, when given: LEAF_BLACK_GATHER_MM) and with its specks
    taken out: the pieces at least `least_mm` square on the paper."""
    if leaves is not None:
        r = max(1, round(LEAF_BLACK_GATHER_MM * px_per_mm))
        black = leaves & (box_count(black, r) * 2 > (2 * r + 1) ** 2)
    return black & ~fragments(black, round((least_mm * px_per_mm) ** 2))


#: Leaves as masses (leaf_masses): their edges made clean over these widths (mm on the paper, widest first), and
#: no piece of white, tone or black under LEAF_PIECE_MM square (r21: "make one mass at least 3 mm across, so that
#: no specks are left").
LEAF_MASS_MM = (2.0, 1.0)
LEAF_PIECE_MM = 3.0
#: (1.2 and 0.6 mm in r22: "the leaves a mottle of 128 and 230, white and grey dots of 0.1–0.5 mm", three gardens.)
#: A crown's holes narrower than twice this (mm on the paper), where what shows through is farther than its leaves,
#: are leaves too (leaf_gaps): its masses run over them, and the lines behind it end at its edge (r22: "the edge of
#: the building behind the tree left as a broken line of 2–10 mm over it", "the shape of the clump unreadable").
LEAF_CLOSE_MM = 1.2
#: …and a crown's wider holes and notches, up to twice this across, where what shows is farther than its leaves:
#: the gaps the leaf cards leave and the steps of their edges (r28 3780: "square white holes of 3×4.5 mm in the
#: plant, its top edge in 10–20 px steps").
LEAF_HOLE_MM = 3.0


def leaf_gaps(leaves: np.ndarray, distance: np.ndarray, px_per_mm: float, close_mm: float = LEAF_CLOSE_MM) -> np.ndarray:
    """The small holes in the leaves (closed over `close_mm`) where what shows is farther off than the leaves round
    it: taken into the crown."""
    if not leaves.any():
        return np.zeros_like(leaves)
    r = max(1, round(close_mm * px_per_mm))
    grown = box_count(leaves, r) > 0
    closed = box_count(~grown, r) == 0
    n = box_count(leaves, 2 * r)
    near = box_sum(np.where(leaves, np.nan_to_num(distance, posinf=0.0), 0.0), 2 * r) / np.maximum(n, 1)
    return closed & ~leaves & (n > 0) & ~(distance <= near)


#: A crown's light side as a pen gives it: the leaves' own light gathered over LEAF_LIGHT_GATHER_MM (mm on the
#: paper) and, by LEAF_TOP_WEIGHT, how open each leaf is above it (the share of the LEAF_TOP_MM over it that is no
#: crown): a clump lit on its top, its shade under it. The light leaf by leaf is the cards' render, a mottle of round
#: blots with no side to them (r36 r37, every round: "the leaves a camouflage of 128 and 230 blots 50–150 px across,
#: the light's side unreadable", 3796 3804 3818 3831).
LEAF_LIGHT_GATHER_MM = 2.5
LEAF_TOP_MM = 8.0
LEAF_TOP_WEIGHT = 0.5
#: …and the crown's lit share between these.
LEAF_LIT_SHARE = (0.35, 0.65)


def leaf_light(facing: np.ndarray, massed: np.ndarray, px_per_mm: float) -> np.ndarray:
    """The crown's (`massed`) light side from its leaves' light (`facing`) and how open each is above it."""
    if not massed.any():
        return facing & massed
    r = max(1, round(LEAF_LIGHT_GATHER_MM * px_per_mm))
    lit = box_count(facing & massed, r) / np.maximum(box_count(massed, r), 1)
    t = max(1, round(LEAF_TOP_MM * px_per_mm))
    h, w = massed.shape
    c = np.concatenate([np.zeros((t + 1, w)), np.cumsum(massed.astype(np.float64), axis=0)], axis=0)
    above = (c[t : t + h] - c[0:h]) / t
    # (Across a little too: a leaf's neighbours' cover, not its own column's alone.)
    q = max(1, r // 2)
    k = np.concatenate([np.zeros((h, 1)), np.cumsum(np.pad(above, ((0, 0), (q, q)), mode="edge"), axis=1)], axis=1)
    above = (k[:, 2 * q + 1 : 2 * q + 1 + w] - k[:, 0:w]) / (2 * q + 1)
    score = (1.0 - LEAF_TOP_WEIGHT) * lit + LEAF_TOP_WEIGHT * (1.0 - above)
    # (As much of the crown lit as its leaves are, but no less nor more than LEAF_LIT_SHARE: a crown the sun reaches
    # all over keeps a shade under it, one in the shade a lit top.)
    share = min(max(float(lit[massed].mean()), LEAF_LIT_SHARE[0]), LEAF_LIT_SHARE[1])
    bar = float(np.quantile(score[massed], 1.0 - share))
    return massed & (score > bar)


#: A kit's plant's own leaves in the sun, in three values by the light on them, gathered over this far round each (mm
#: on the paper: a tuft's width, not a leaf's): the lightest value where it is over LEAF_EACH_LIT, black where it is
#: under LEAF_EACH_BLACK, the shade's tone between.
#: (2026-12-08, pairs differing in the leaves alone, three fresh readers each time. In two values (in the sun the
#: lightest, out of it black: two thirds and one third of a crown, the shade's tone on 0.5 % of it) a tree on a white
#: lawn was "black blots on white, the crown's edge lost in the ground", "a worm-eaten pattern". In three (a third, a
#: half, a fifth of that crown): "the crown's mass and place can be read", six readers of six on the place kept
#: aside, two of three on the garden the tool was tuned on, the third for the two values there: "white, tone and
#: black part the crown from the grey roofs". Either way "the trees are redrawn": no tuft has an edge.)
LEAF_EACH_GATHER_MM = 0.35
LEAF_EACH_LIT = 0.5
LEAF_EACH_BLACK = 0.3


def leaf_each(masses: np.ndarray, own: np.ndarray, light: np.ndarray, px_per_mm: float) -> np.ndarray:
    """`masses` (leaf_masses' three values) with the leaves in `own` drawn as the light finds them (`light`: the
    render's, 0 dark … 1 lit), tuft by tuft: the lightest value (0), the shade's tone (1) or black (2) by
    LEAF_EACH_LIT and LEAF_EACH_BLACK. Nothing of them is gathered into a mass and no gap between them is closed: a
    model's own leaves, between which its trunk and boughs show."""
    if not own.any():
        return masses
    r = max(1, round(LEAF_EACH_GATHER_MM * px_per_mm))
    gathered = box_sum(np.where(own, light, 0.0).astype(np.float64), r) / np.maximum(box_count(own, r), 1)
    value = np.where(gathered > LEAF_EACH_LIT, 0, np.where(gathered < LEAF_EACH_BLACK, 2, 1))
    return np.where(own, value, masses)


#: A trial (touch.TRIALS naturalOutline; not the author's standard, which draws a plant by its shade): the outer
#: edge of a model's own leaves as a pen would ring a crown. The leaves softened by this (mm on the page, a
#: gaussian's sigma) and cut at this level are the crown; its pieces and its holes under this square (mm) are not
#: ringed.
#: (2026-12-08, three readers, two pictures, pairs differing in this line alone: the ringed one all six times, by
#: 1–2 of 3, "the tree parts from the building and the roof", "five shrubs can be counted"; the score 3 as before:
#: "an amoeba's edge, not a tuft's", "the trunk and boughs are not read".)
LEAF_OUTLINE_SOFT_MM = 0.35
LEAF_OUTLINE_LEVEL = 0.4
LEAF_OUTLINE_LEAST_MM = 1.5


def soft(a: np.ndarray, sigma: float) -> np.ndarray:
    """`a` under a gaussian of `sigma` pixels (to three sigmas, the picture's edge carried on)."""
    r = max(1, math.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / max(sigma, 1e-6)) ** 2)
    k /= k.sum()
    out = a.astype(np.float32)
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (r, r)
        p = np.pad(out, pad, mode="edge")
        n = out.shape[axis]
        out = sum(w * np.take(p, np.arange(i, i + n), axis=axis) for i, w in enumerate(k.astype(np.float32)))
    return out


def leaf_outline(own: np.ndarray, px_per_mm: float, width: int) -> np.ndarray:
    """Where a line `width` pixels wide runs just inside the edge of the crowns a model's `own` leaves make
    (LEAF_OUTLINE_*): round a crown, not round each leaf, a stray leaf or a gap between leaves."""
    if not own.any():
        return np.zeros_like(own)
    crown = soft(own, LEAF_OUTLINE_SOFT_MM * px_per_mm) > LEAF_OUTLINE_LEVEL
    least = round((LEAF_OUTLINE_LEAST_MM * px_per_mm) ** 2)
    crown |= fragments(~crown, least)
    crown &= ~fragments(crown, least)
    return crown & (box_count(~crown, max(1, width)) > 0)


def leaf_masses(
    white: np.ndarray,
    black: np.ndarray,
    region: np.ndarray,
    px_per_mm: float,
    depth: np.ndarray | None = None,
    black_most: float = LEAF_BLACK_MOST,
) -> np.ndarray:
    """Leaves in three values (0 the light side, 1 the shade's tone, 2 black; 3 outside `region`) as the masses a
    pen draws: shade_masses over LEAF_MASS_MM, and each piece under LEAF_PIECE_MM square taken into the tone (a
    piece of tone that small into the white round it)."""
    rs = tuple(max(1, round(mm * px_per_mm)) for mm in LEAF_MASS_MM)
    index = shade_masses(white, black, region, rs=rs, depth=depth, black_most=black_most)
    least = round((LEAF_PIECE_MM * px_per_mm) ** 2)
    for k, into in ((2, 1), (0, 1), (1, 0)):
        piece = index == k
        index[piece & fragments(piece, least)] = into
    return index


def shade_masses(
    white: np.ndarray, black: np.ndarray, region: np.ndarray, rs=(3, 2), depth: np.ndarray | None = None, black_most: float = 1.0
) -> np.ndarray:
    """A plant told by its shade in three values (0 white, 1 its shade's tone, 2 black) as clean masses: each pixel
    of `region` takes the value most of those round it have (a mosaic of leaves the size of a few pixels, which r1's
    critics read as "a render's noise cut into steps", made into the clumps a pen would draw). With `depth` (lower:
    deeper in shade, as the contact pass gives it), the black is kept to `black_most` of the region, its deepest."""
    if depth is not None and region.any():
        candidates = black & region
        most = int(black_most * region.sum())
        if candidates.sum() > most:
            kept = np.zeros_like(candidates)
            if most > 0:
                at = np.flatnonzero(candidates)
                kept.ravel()[at[np.argsort(depth.ravel()[at], kind="stable")[:most]]] = True
            black = kept
    index = np.where(black, 2, np.where(white, 0, 1)).astype(np.uint8)
    index[~region] = 3
    for r in rs:
        cleaned = clean_edges(index, r)
        index = np.where(region & (cleaned < 3), cleaned, index)
    return index


#: Seen from a room by day, what shows through a window with no pane (the sky, the ground far below) is the daylight's
#: white with the slanting streaks a manga draws on glass: pairs of bands this wide (mm on the paper, the wide one
#: first), this far apart, every WINDOW_STREAK_EVERY_MM along the picture, slanting this much across per unit down
#: (r31–r33 3793, 3794, 3787: "the glass is pure white, nothing outside, no reflection", three groups).
#: One band to a pane's width, no wider than 3 mm (r35 3793 3794: "two or three bands to a window, 3.4–7.6 mm wide,
#: the same angle everywhere: one to a window, 3 mm at most"): a wide band and a hairline beside it, every 45 mm.
WINDOW_STREAK_MM = (3.0, 0.8)
WINDOW_STREAK_APART_MM = 1.5
WINDOW_STREAK_EVERY_MM = 45.0
WINDOW_STREAK_SLANT = 0.6
#: …starting this far along (mm), so that a pane at the picture's left edge does not begin with a band.
WINDOW_STREAK_FROM_MM = 12.0


def window_streaks(view: np.ndarray, px_per_mm: float) -> np.ndarray:
    """The pixels of `view` (what shows through a room's windows) in the glass's slanting streaks."""
    h, w = view.shape
    y, x = np.mgrid[0:h, 0:w]
    along = (x + (h - y) * WINDOW_STREAK_SLANT) / px_per_mm - WINDOW_STREAK_FROM_MM
    phase = np.mod(along, WINDOW_STREAK_EVERY_MM)
    wide, narrow = WINDOW_STREAK_MM
    start = wide + WINDOW_STREAK_APART_MM
    band = (phase < wide) | ((phase >= start) & (phase < start + narrow))
    return view & band

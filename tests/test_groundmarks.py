"""A lawn's blades and bare soil's dots (groundmarks.py): Blender-free, from the picture's passes."""

from __future__ import annotations

import math

import numpy as np

from name_blockout.groundmarks import BLADE_MM, CELL_M, GAP_MM, KIND_CODES, NEAR_SPOT, draw, laid_streets, spots

PX_PER_MM = 300 / 25.4


def passes(cam=(0.0, -30.0, 12.0), pitch=25.0, w=1200, h=700, f=1300.0):
    """A flat ground (z = 0) seen from `cam`, looking along +Y and down by `pitch`: where each pixel's ground lies
    (x, y), how far off along the view, and whether it shows ground at all."""
    p = math.radians(pitch)
    cols, rows = np.meshgrid(np.arange(w) - w / 2 + 0.5, np.arange(h) - h / 2 + 0.5)
    dy = f * math.cos(p) - rows * math.sin(p)
    dz = -f * math.sin(p) - rows * math.cos(p)
    t = np.where(dz < 0, -cam[2] / np.minimum(dz, -1e-9), np.inf)
    seen = np.isfinite(t) & (t * f < 5000)
    x, y = np.where(seen, cam[0] + t * cols, 0.0), np.where(seen, cam[1] + t * dy, 0.0)
    return x, y, np.where(seen, t * f, 0.0), seen


def lawn_soil_paving(x, y, seen):
    """A lawn left of x = 0, bare soil right of it beyond y = 10, paving before that."""
    kind = np.where(seen & (x < 0), KIND_CODES["草"], 0.0)
    return np.where(seen & (x >= 0) & (y > 10), KIND_CODES["土"], kind)


def lawn_halves(kind, distance, reach=80.0):
    """The lawn's pixels within reach, its far half and its near half (rows of the picture)."""
    lawn = (np.abs(kind - KIND_CODES["草"]) < 0.05) & (distance > 0) & (distance <= reach)
    rows = np.nonzero(lawn.any(axis=1))[0]
    middle = (rows.min() + rows.max()) // 2
    return lawn, slice(rows.min(), middle), slice(middle, rows.max() + 1)


def test_a_lawn_has_its_marks_in_patches_and_is_bare_between_them():
    from name_blockout.groundmarks import PATCH, PATCH_M, _patches

    u, v = np.meshgrid(np.linspace(0.0, 40.0, 400), np.linspace(0.0, 40.0, 400))
    thick = np.maximum(PATCH[0] + (PATCH[1] - PATCH[0]) * _patches(u / PATCH_M, v / PATCH_M), 0.0)
    # A fifth to a half of a lawn bare, the patches thick; as many marks over all as an even lawn's.
    assert 0.15 < (thick == 0.0).mean() < 0.5 and thick.max() > 2.0 and 0.7 < thick.mean() < 1.1, ((thick == 0.0).mean(), thick.mean())
    assert np.abs(np.diff(thick, axis=1)).max() < 0.3  # no step from a patch to the next
    assert np.array_equal(thick, np.maximum(PATCH[0] + (PATCH[1] - PATCH[0]) * _patches(u / PATCH_M, v / PATCH_M), 0.0))
    # In a picture: stretches of the lawn without a mark, far wider than the marks stand apart.
    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    marks = [m for m in spots(kind, x, y, distance, PX_PER_MM, 80.0) if m["kind"] == "草"]
    at = np.array([m["atM"] for m in marks])
    lawn = (np.abs(kind - KIND_CODES["草"]) < 0.05) & (distance > 0) & (distance <= 80.0)
    cells = {(int(a // 1.0), int(b // 1.0)) for a, b in at}
    every = {(int(a // 1.0), int(b // 1.0)) for a, b in zip(x[lawn][::50], y[lawn][::50])}
    assert 0.1 < len(every - cells) / len(every) < 0.6, len(every - cells) / len(every)


def test_marks_stand_all_over_a_lawn_and_soil_as_dense_near_and_far_and_nowhere_else(monkeypatch):
    import name_blockout.groundmarks as groundmarks

    monkeypatch.setattr(groundmarks, "PATCH", (1.0, 1.0))  # an even lawn (its patches: the test above)
    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    marks = spots(kind, x, y, distance, PX_PER_MM, 80.0)
    assert {m["kind"] for m in marks} == {"草", "土"}
    for m in marks:
        c, r = m["px"]
        assert abs(kind[r, c] - KIND_CODES[m["kind"]]) < 0.01  # on its own ground, never on the paving
        assert 0 < m["distanceM"] <= 80.0
        # …at its cell's spot of the place (the nearest pixel to it).
        size = CELL_M * 2 ** m["cell"][0]
        # (atM is written to the millimetre.)
        assert math.hypot(x[r, c] - m["atM"][0], y[r, c] - m["atM"][1]) < NEAR_SPOT * size + 0.001
    # A texture, not a pattern: about a mark to every few gap × gap of the paper, as many far off as near by
    # (looking down, and along the ground, where its rows close up).
    for cam, pitch in (((0.0, -30.0, 12.0), 25.0), ((0.0, -30.0, 1.6), 3.0)):
        x, y, distance, seen = passes(cam=cam, pitch=pitch)
        kind = lawn_soil_paving(x, y, seen)
        at = np.array([m["px"] for m in spots(kind, x, y, distance, PX_PER_MM, 80.0) if m["kind"] == "草"])
        lawn, far, near = lawn_halves(kind, distance)
        per_mm2 = [((at[:, 1] >= half.start) & (at[:, 1] < half.stop)).sum() / lawn[half].sum() * PX_PER_MM**2 for half in (far, near)]
        assert all(0.1 / GAP_MM**2 < n < 0.4 / GAP_MM**2 for n in per_mm2), per_mm2
        assert max(per_mm2) < 1.3 * min(per_mm2), per_mm2
    # The same passes give the same marks.
    assert spots(kind, x, y, distance, PX_PER_MM, 80.0) == spots(kind, x, y, distance, PX_PER_MM, 80.0)


def test_marks_thin_out_and_shrink_beyond_the_foreground():
    """With the foreground's distance given, a lawn recedes: fewer marks to the paper the farther, and shorter
    ones (never under the smallest); within the foreground nothing changes."""
    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    lawn, far, near = lawn_halves(kind, distance)
    foreground = float(distance[lawn].min())
    marks = [m for m in spots(kind, x, y, distance, PX_PER_MM, 80.0, near=foreground) if m["kind"] == "草"]
    at = np.array([m["px"] for m in marks])
    per_mm2 = [((at[:, 1] >= half.start) & (at[:, 1] < half.stop)).sum() / lawn[half].sum() * PX_PER_MM**2 for half in (far, near)]
    assert per_mm2[0] < 0.75 * per_mm2[1], per_mm2
    assert all(m["farther"] >= 1.0 for m in marks) and max(m["farther"] for m in marks) > 1.5
    # A far mark's ink is less than a near one's (drawn alone, on a ground all its own).
    on = np.ones_like(seen)
    h, w = seen.shape
    inner = [m for m in marks if 40 < m["px"][0] < w - 40 and 40 < m["px"][1] < h - 40]
    nearest, farthest = min(inner, key=lambda m: m["farther"]), max(inner, key=lambda m: m["farther"])
    tall = []
    for m in (nearest, farthest):
        rows = np.nonzero(draw([dict(m)], on, PX_PER_MM, 0.15).any(axis=1))[0]
        tall.append((rows.max() - rows.min() + 1) / PX_PER_MM)
    assert tall[1] < tall[0] <= BLADE_MM[1] + 0.3 and tall[1] >= BLADE_MM[0] * 0.5, tall
    # Nothing nearer than the foreground: the same marks as without it.
    assert [m["px"] for m in spots(kind, x, y, distance, PX_PER_MM, 80.0, near=1e6)] == [
        m["px"] for m in spots(kind, x, y, distance, PX_PER_MM, 80.0)
    ]


def test_marks_end_with_the_texture_and_keep_off_what_is_laid_over_the_ground():
    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    far = max(m["distanceM"] for m in spots(kind, x, y, distance, PX_PER_MM, 80.0))
    near = spots(kind, x, y, distance, PX_PER_MM, 30.0)
    assert near and far > 40.0 and max(m["distanceM"] for m in near) <= 30.0
    # A street laid over the lawn (x −12 to −6): none on it, the rest as before.
    street = (x > -12.0) & (x < -6.0)
    kept = spots(kind, x, y, distance, PX_PER_MM, 80.0, skip=street)
    assert kept and not any(-12.0 < x[r, c] < -6.0 for (c, r) in (m["px"] for m in kept))
    # No ground to mark: no marks.
    assert spots(np.zeros_like(kind), x, y, distance, PX_PER_MM, 80.0) == []


def test_marks_belong_to_the_place_not_to_the_camera():
    """From a camera a little to the side, a cell that carries a mark carries it at the same spot of the lawn."""
    a = passes()
    b = passes(cam=(4.0, -31.0, 12.0))
    one = {m["cell"]: m["atM"] for m in spots(lawn_soil_paving(a[0], a[1], a[3]), a[0], a[1], a[2], PX_PER_MM, 80.0)}
    two = {m["cell"]: m["atM"] for m in spots(lawn_soil_paving(b[0], b[1], b[3]), b[0], b[1], b[2], PX_PER_MM, 80.0)}
    shared = set(one) & set(two)
    assert len(shared) > 10 and all(one[c] == two[c] for c in shared)


def test_a_mark_is_a_few_strokes_of_the_finest_pen_and_none_runs_over_a_thing():
    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    marks = spots(kind, x, y, distance, PX_PER_MM, 80.0)
    on = kind > 0.05
    # A thing stands on the lawn (a box's pixels are no ground): the marks by its foot are left out.
    c, r = next(m["px"] for m in marks if m["kind"] == "草")
    on[r - 14 : r - 2, c - 30 : c + 30] = False
    ink = draw(marks, on, PX_PER_MM, 0.15)
    drawn = [m for m in marks if m.get("drawn")]
    assert 0 < len(drawn) < len(marks)
    # A stroke's centre never lies off the ground: off it, only the rim of a stroke beside it.
    assert ink.max() == 1.0 and ink[~on].sum() < 0.001 * ink.sum()
    # Black strokes, a pen's width, none taller than a tuft may be on the paper; together they ink about a tenth
    # of the lawn (with its tone, the third a lawn shows), near and far alike.
    lawn, far, near = lawn_halves(kind, distance)
    shares = [float((ink[half][lawn[half]] > 0.5).mean()) for half in (far, near)]
    assert all(0.06 < s < 0.14 for s in shares), shares
    one = draw([dict(marks[0])], np.ones_like(on), PX_PER_MM, 0.15)
    rows = np.nonzero((one > 0.5).any(axis=1))[0]
    assert 0 < len(rows) < 1.2 * BLADE_MM[1] * PX_PER_MM + 2


def test_a_street_laid_over_a_lawn_takes_its_pixels_and_its_white_lines_are_as_wide_as_they_show():
    from name_blockout.town import STREET_LINE_IN_M, STREET_LINE_M, street_lines

    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    # A street along Y through the lawn (x −14 to −6), another along X running into its left edge at y 20 to 25.
    streets = [
        {"axis": "Y", "atM": -10.0, "fromM": -40.0, "toM": 200.0, "widthM": 8.0},
        {"axis": "X", "atM": 22.5, "fromM": -80.0, "toM": -10.0, "widthM": 5.0},
    ]
    lines = street_lines(streets)
    # Two lines along the first street, 0.6 m in from its edges; the left one stops for the street that runs in.
    left = sorted((line["fromM"], line["toM"]) for line in lines if line["axis"] == "Y" and line["atM"] < -10.0)
    right = [(line["fromM"], line["toM"]) for line in lines if line["axis"] == "Y" and line["atM"] > -10.0]
    assert left == [(-40.0, 20.0), (25.0, 200.0)] and right == [(-40.0, 200.0)]
    assert {round(abs(line["atM"] + 10.0), 3) for line in lines if line["axis"] == "Y"} == {4.0 - STREET_LINE_IN_M}
    assert all(line["widthM"] == STREET_LINE_M for line in lines)
    # The second street's own lines stop where it runs into the first.
    assert all(line["toM"] <= -14.0 for line in lines if line["axis"] == "X")

    on, cover = laid_streets(kind, x, y, streets, lines)
    lawn = np.abs(kind - KIND_CODES["草"]) < 0.05
    assert on.any() and not (on & ~lawn).any()  # only where the land under it is a lawn (or soil), not on paving
    assert not on[lawn & (x > -5.9)].any() and on[lawn & (np.abs(x + 10.0) < 3.9) & (y < 190.0)].all()
    # A line shows as wide as it is: near the camera fully white a few pixels across, far off a share of a pixel.
    near = (y < -5.0) & on
    assert cover[near].max() > 0.99 and cover[on & (np.abs(x + 10.0) < 3.0)].max() == 0.0
    # (Looking along the ground: its far rows show metres to a pixel.)
    x, y, distance, seen = passes(cam=(0.0, -30.0, 1.6), pitch=3.0, w=400, h=300, f=300.0)
    on, cover = laid_streets(lawn_soil_paving(x, y, seen), x, y, streets, lines)
    row = next(r for r in np.nonzero(on.any(axis=1))[0] if 100.0 < y[r, 200] < 190.0)  # far off
    m_per_px = abs(x[row, 201] - x[row, 200])
    assert m_per_px > 2 * STREET_LINE_M and 0.0 < cover[row].max() <= STREET_LINE_M / m_per_px + 0.05, (m_per_px, cover[row].max())
    # No street: nothing laid.
    assert not laid_streets(kind, x, y, [], [])[0].any()


def test_within_the_foreground_a_tuft_shrinks_from_the_nearest_marks():
    """A lawn all within the street's 20 m foreground (r24: every tuft as tall at the back as at the front): a tuft
    drawn with marks half as far off is shorter than drawn alone, never under the smallest."""
    x, y, distance, seen = passes()
    kind = lawn_soil_paving(x, y, seen)
    marks = [m for m in spots(kind, x, y, distance, PX_PER_MM, 80.0) if m["kind"] == "草"]
    assert all(m["farther"] == 1.0 for m in marks)
    h, w = seen.shape
    on = np.ones_like(seen)
    inner = [m for m in marks if 40 < m["px"][0] < w - 40 and 40 < m["px"][1] < h - 40]
    # A tuft that shows larger than BLADE_MM's larger (the nearest of them), and marks three times nearer.
    far = min(inner, key=lambda m: m["distanceM"])
    near = dict(far, px=(w - 5, h - 5), distanceM=far["distanceM"] / 3.0)
    fx, fy = far["px"]

    def tall(ink):
        rows = np.nonzero(ink[:, max(0, fx - 30) : fx + 30][: fy + 5].any(axis=1))[0]
        return (rows.max() - rows.min() + 1) / PX_PER_MM

    alone = tall(draw([dict(far)], on, PX_PER_MM, 0.15))
    among = tall(draw([dict(far)] + [dict(near)] * 20, on, PX_PER_MM, 0.15))
    assert among < 0.75 * alone and among >= BLADE_MM[0] * 0.5, (alone, among)


def test_a_picture_keeps_its_nearest_marks_only():
    from name_blockout.groundmarks import MARKS_BAND, MARKS_MOST, nearest

    # Marks from 2 m to 12 m off, many: none beyond MARKS_BAND × 2 m, MARKS_MOST at the most, spread over the band.
    marks = [{"distanceM": 2.0 + 10.0 * k / 3000, "px": (k, 0)} for k in range(3000, -1, -1)]
    kept = nearest(marks)
    far = [m["distanceM"] for m in kept]
    assert len(kept) == MARKS_MOST
    assert max(far) <= 2.0 * MARKS_BAND and max(far) > 2.0 * MARKS_BAND - 0.1 and min(far) == 2.0
    # In their order, and all of them when few and near.
    assert far == sorted(far, reverse=True)
    few = [{"distanceM": 2.0}, {"distanceM": 2.5}, {"distanceM": 9.0}]
    assert nearest(few) == few[:2]

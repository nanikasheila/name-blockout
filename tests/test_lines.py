# SPDX-License-Identifier: GPL-3.0-or-later
"""The development's lines: as thick as their boundary is deep."""

import numpy as np
from pytest import approx

from name_blockout.lines import (
    FADE_FROM,
    FADE_POWER,
    FADE_POWER_INDOOR,
    FINEST_DEPTH,
    FOREGROUND_MIN_INDOOR_M,
    FOREGROUND_MIN_M,
    FOREGROUND_MOST_INDOOR_M,
    LINE_CAP_POWER,
    LINE_CAP_POWER_INDOOR,
    MID_TONE,
    OUTLINE_DEPTH,
    OUTLINE_MM,
    OUTLINE_REACH,
    TONE_FROM,
    W_DROP_MM,
    W_MAX_MM,
    W_MIN_MM,
    boundary_depths,
    boundary_lines,
    cut_pieces,
    fragments,
    no_wider_than_the_thing,
    scales,
    stroke,
    thickness,
    tone_floor,
    widths,
)


def _scene(h=60, w=120):
    """A wall 20 m off; before it a box 4 m off (left) and a box 12 m off (right); a floor running away below."""
    z = np.full((h, w), 20.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    normal = np.zeros((h, w, 3), dtype=np.float32)
    normal[..., 1] = -1.0  # facing the camera
    z[10:40, 10:40] = 4.0
    z[10:40, 70:100] = 12.0
    # The floor: 1/z even down the rows (a plane), from the wall's 20 m to 2 m at the bottom.
    rows = np.arange(45, h)
    q = np.linspace(1 / 20.0, 1 / 2.0, len(rows), dtype=np.float32)
    z[45:] = (1.0 / q)[:, None]
    normal[45:] = (0.0, 0.0, 1.0)
    return z, thing, normal


def test_a_deeper_boundary_gets_a_thicker_line():
    z, thing, normal = _scene()
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=4.0, deepest=4.0)
    near, mid = depth[20, 10], depth[20, 70]
    assert near > mid > 0  # 4 m before 20 m is deeper than 12 m before 20 m
    # …and the farther box (3 foregrounds off) counts less again by its distance, squared; but as a thing's outline
    # it is never less than a fold there.
    faded = (1 / 12 - 1 / 20) * 4 * (FADE_FROM * 4 / 12) ** FADE_POWER
    assert faded < FINEST_DEPTH and abs(near - (1 / 4 - 1 / 20) * 4) < 1e-3 and abs(mid - FINEST_DEPTH) < 1e-4
    assert depth[20, 9] == 0 and depth[20, 25] == 0  # the far side of the boundary, and inside the box
    w = widths(depth, 600 / 25.4)
    # The near box's outline is several times as thick as the farther one's (the pen's finest).
    assert w[20, 10] > 1.8 * w[20, 70] > 0


def test_a_floor_running_away_is_no_boundary_and_the_sky_is_the_deepest():
    z, thing, normal = _scene()
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=4.0, deepest=4.0)
    assert depth[46:, 5].max() < 0.01  # the floor's own slope
    thing[:10] = False  # the sky over the wall
    z[10:40, 10:40] = 4.0
    thing[5:40, 10:40] = True
    z[5:40, 10:40] = 4.0  # the near box stands up into the sky
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=4.0, deepest=4.0)
    assert depth[5, 20] == 1.0  # a foreground thing against the sky
    assert depth[9, 60] < 0.25  # the wall 20 m off against the sky: shallow, seen from a 4 m foreground


def test_far_things_get_almost_no_line():
    h, w = 60, 100
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    thing[10:30, 10:30] = True
    z[10:30, 10:30] = 200.0  # a tree 200 m off against the sky
    thing[10:50, 50:90] = True
    z[10:50, 50:90] = 5.0  # a thing 5 m off
    ink, info = boundary_lines(z, thing, None, None, 600 / 25.4, d_ref=5.0, deepest=5.0)
    assert ink[10, 20] == 0.0 and ink[10, 60] == 1.0
    assert info["bands"]["middle"] == 0.0 and info["bands"]["near"] > 0.1
    assert info["widthsMm"]["near"][0] == W_MAX_MM and info["widthsMm"]["middle"] is None


def test_a_rooms_report_counts_its_bands_by_the_room_not_the_street():
    # A desk 2 m off and another 6 m off against a wall 8.5 m off, in a room (the foreground counted from 2 m).
    h, w = 60, 120
    z = np.full((h, w), 8.5, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    z[20:50, 10:40] = 2.0
    z[30:50, 70:100] = 6.0
    _ink, info = boundary_lines(
        z, thing, None, None, 300 / 25.4, d_ref=2.0, deepest=8.5, least=FOREGROUND_MIN_INDOOR_M, fade_power=FADE_POWER_INDOOR
    )
    assert info["bandsM"] == {"near": [0.0, 4.0], "middle": [4.0, 8.0], "far": [8.0, None]}
    near, middle = info["widthsMm"]["near"], info["widthsMm"]["middle"]
    assert near is not None and middle is not None and middle[1] < near[1]
    # Outdoors the street's bands, as before: the same picture is all near.
    _ink, out = boundary_lines(z, thing, None, None, 300 / 25.4, d_ref=2.0, deepest=8.5)
    assert "bandsM" not in out and out["widthsMm"]["middle"] is None


def test_beyond_the_foreground_a_boundary_counts_less_and_tones_take_over():
    h, w = 40, 200
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    for i, metres in enumerate((5.0, 10.0, 20.0, 40.0, 80.0)):  # the same post against the sky, farther and farther
        thing[10:30, 10 + 40 * i : 30 + 40 * i] = True
        z[10:30, 10 + 40 * i : 30 + 40 * i] = metres
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=5.0, deepest=5.0)
    got = [float(depth[20, 10 + 40 * i]) for i in range(5)]
    # 1/distance, and beyond the foreground again by the distance's FADE_POWER: twice as far, a sixteenth as deep,
    # which is less than an outline counts (the finest line).
    assert (
        got[0] == 1.0
        and 0.5 * 0.5**FADE_POWER <= FINEST_DEPTH + 1e-9
        and abs(got[1] - max(FINEST_DEPTH, min(OUTLINE_DEPTH * 0.25, 0.5**LINE_CAP_POWER))) < 1e-4
    )
    near, *_ = boundary_depths(z, thing, None, None, d_ref=8.0, deepest=5.0)
    # (Or the outline it holds, by one power less: OUTLINE_DEPTH × 0.8².)
    assert abs(float(near[20, 50]) - max(0.5 * 0.8**FADE_POWER, OUTLINE_DEPTH * 0.8 ** (FADE_POWER - 1))) < 1e-3
    # Farther still it is its outline that counts: the finest line up to OUTLINE_REACH foregrounds, then less.
    assert abs(got[2] - FINEST_DEPTH) < 1e-4 and abs(got[4] - FINEST_DEPTH * OUTLINE_REACH * 5 / 80) < 1e-5
    mm = widths(depth, 1.0)
    # 10 m: its outline's hold (two foregrounds off: a quarter of OUTLINE_MM's depth); 20 m and 40 m: the finest
    # (black, never a paler hair); 80 m: none. A little beyond the foreground (10 m with the foreground at 8 m): a
    # thinner line.
    assert mm[20, 10] == W_MAX_MM and W_MIN_MM < widths(near, 1.0)[20, 50] < W_MAX_MM
    assert (
        mm[20, 50] == approx(max(W_MIN_MM, min(OUTLINE_MM / 2, W_MAX_MM * 0.5 ** (LINE_CAP_POWER / 2))))
        and mm[20, 90] == mm[20, 130] == W_MIN_MM
        and W_MAX_MM * got[4] ** 0.5 < W_DROP_MM
        and mm[20, 170] == 0
    )
    # …and there the tone takes over: the far post is toned, the near one left as it is; the ground never.
    floor = tone_floor(z, thing, 5.0)
    assert floor[20, 20] == 0 and abs(floor[20, 180] - MID_TONE * (1 - TONE_FROM * 5 / 80)) < 1e-4 and floor[5, 180] == 0


def test_a_small_thing_s_outline_is_closed_however_shallow():
    """A stone on the ground seen from above: the ground behind its top is hardly farther than the stone, yet it is
    a thing before another surface, and its outline is drawn all the way round: in the foreground a pen size over a
    fold's (OUTLINE_MM at the foreground's distance, less by the square of how much farther)."""
    h, w = 60, 60
    z = np.full((h, w), 40.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    z[20:40, 20:40] = 39.0  # 2.5 % nearer than the ground behind it
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=35.0, deepest=100.0)
    rim = [depth[20, 30], depth[39, 30], depth[30, 20], depth[30, 39]]
    held = OUTLINE_DEPTH * (35.0 / 39.0) ** 2
    assert all(abs(d - held) < 1e-4 for d in rim) and held > FINEST_DEPTH
    assert all(abs(v - OUTLINE_MM * 35.0 / 39.0) < 1e-3 for v in (widths(depth, 1.0)[20, 30], widths(depth, 1.0)[30, 39]))
    # A surface turning away a little (under 1 % of its distance from pixel to pixel) is no outline.
    z[20:40, 20:40] = 39.8
    assert boundary_depths(z, thing, None, None, d_ref=35.0, deepest=100.0)[0].max() < FINEST_DEPTH / 2


def test_a_bush_on_the_ground_has_its_outline_though_nothing_is_behind_it():
    """A bush (soft: no folds) sitting on the ground: the ground round it is as far as the bush is, so there is no
    gap to tell it by; where it meets the ground is its outline all the same, on the bush's side."""
    h, w = 60, 60
    z = np.full((h, w), 40.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    soft = np.zeros((h, w), dtype=bool)
    soft[20:40, 20:40] = True
    z[20:40, 20:40] = 39.9  # a quarter of 1 % nearer
    normal = np.zeros((h, w, 3), dtype=np.float32)
    normal[..., 2] = 1.0
    depth, *_ = boundary_depths(z, thing, normal, soft, d_ref=35.0, deepest=100.0)
    rim = [depth[20, 30], depth[39, 30], depth[30, 20], depth[30, 39]]
    assert all(abs(d - OUTLINE_DEPTH * (35.0 / 39.9) ** 2) < 1e-4 for d in rim)
    assert depth[19, 30] == 0.0 and depth[30, 30] == 0.0  # not on the ground's side, not inside
    # A post before the bush: the edge is the post's (its own outline), not the bush's.
    z[:, 28:32] = 30.0
    soft[:, 28:32] = False
    depth, *_ = boundary_depths(z, thing, normal, soft, d_ref=35.0, deepest=100.0)
    assert depth[30, 27] == 0.0 and depth[30, 32] == 0.0 and depth[30, 28] > 0.0 and depth[30, 31] > 0.0
    # Without the soft pass nothing tells the bush from the ground.
    z[:, 28:32] = 40.0
    z[20:40, 20:40] = 39.9
    assert boundary_depths(z, thing, normal, None, d_ref=35.0, deepest=100.0)[0].max() < FINEST_DEPTH / 2


def test_a_natural_thing_has_no_outline_of_its_own_beyond_the_near_band():
    """A tree before the sky and a house before it, 40 m off: the house keeps its line, the tree is told by its
    tones (the author: natural things by their shade rather than an outline), near or far (r20: "no outline round a
    natural thing")."""
    h, w = 60, 120
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    natural = np.zeros((h, w), dtype=bool)
    thing[10:50, 10:50] = natural[10:50, 10:50] = True  # the tree
    thing[10:50, 70:110] = True  # the house
    for near, tree_depth in ((40.0, 0.0), (10.0, 0.0)):
        z[thing] = near
        depth, *_ = boundary_depths(z, thing, None, None, d_ref=near, deepest=near, natural=natural)
        assert depth[10, 30] == approx(tree_depth) and depth[30, 10] == approx(tree_depth)
        assert depth[10, 90] == 1.0
    # A house before a tree: the boundary is the house's, and stays.
    z[thing] = 40.0
    thing[:, 50:70] = natural[:, 50:70] = True
    z[:, 50:70] = 60.0
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=40.0, deepest=60.0, natural=natural)
    assert depth[30, 70] > 0.0 and depth[30, 49] == 0.0 and depth[30, 50] == 0.0


def test_a_crown_is_lined_round_its_silhouette_never_between_its_own_leaves():
    """A crown 8 m off against the sky, a clump of its leaves standing 1 m before the rest: the clump's edge
    within the crown gets no line, nor the crown's edge against the sky (its shade tells it)."""
    h, w = 60, 60
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    thing[10:50, 10:50] = True
    z[10:50, 10:50] = 8.0
    z[20:35, 20:35] = 7.0  # the clump nearer
    natural = thing.copy()
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=8.0, deepest=8.0, natural=natural)
    assert depth[34, 27] == 0.0 and depth[27, 34] == 0.0  # the clump's edge, inside the crown
    assert depth[10, 30] == 0.0  # the crown against the sky


def test_a_thing_thinner_than_its_line_is_drawn_with_the_finest():
    """A wire 3 pixels wide before the sky, in the foreground: its boundary is as deep as any, but a line 0.5 mm
    wide on each side would make it three times as thick as it is. It gets the finest line; a wide thing beside it
    keeps its own."""
    h, w = 80, 120
    px = 600 / 25.4
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    thing[5:75, 20:23] = True  # the wire
    thing[5:75, 50:110] = True  # a wall
    z[thing] = 5.0
    width = widths(boundary_depths(z, thing, None, None, d_ref=5.0, deepest=5.0)[0], px)
    assert width[40, 20] == approx(W_MAX_MM * px) and width[40, 50] == approx(W_MAX_MM * px)
    capped = no_wider_than_the_thing(width, z, thing, W_MIN_MM * px)
    assert capped[40, 20] == approx(W_MIN_MM * px) and capped[40, 22] == approx(W_MIN_MM * px)
    assert capped[40, 50] == approx(W_MAX_MM * px) and capped[5, 80] == approx(W_MAX_MM * px)
    assert thickness(z, thing, 10)[40, 21] == 3 and thickness(z, thing, 10)[40, 80] == 21
    ink, _ = boundary_lines(z, thing, None, None, px, d_ref=5.0, deepest=5.0)
    assert ink[40, 14:29].sum() < 8  # the wire and its lines: about 3 + 3.5 pixels, not 3 + 12


def test_a_short_piece_of_line_joined_to_nothing_is_dropped():
    mask = np.zeros((60, 80), dtype=bool)
    mask[10, 5:70] = True  # a line
    mask[11:16, 40] = True  # a short branch joined to it
    mask[30, 10:15] = True  # a dash alone
    mask[31, 15] = True  # … joined at a corner: one piece of 6
    mask[40:52, 60] = True  # a piece of 12
    gone = fragments(mask, 12)
    assert gone[30, 10:15].all() and gone[31, 15] and gone.sum() == 6
    assert fragments(mask, 13).sum() == 18 and not fragments(mask, 1).any()
    # In a picture: a bit 0.2 mm across standing before the rest (one lump of a crown just showing) leaves no ink.
    z = np.full((60, 80), 30.0, dtype=np.float32)
    thing = np.ones((60, 80), dtype=bool)
    z[20:24, 30:34] = 25.0
    assert widths(boundary_depths(z, thing, None, None, d_ref=25.0, deepest=30.0)[0], 600 / 25.4).max() > 0
    ink, _ = boundary_lines(z, thing, None, None, 600 / 25.4, d_ref=25.0, deepest=30.0)
    assert ink.max() == 0.0


def test_the_far_band_s_layers_get_no_lines_and_are_not_the_foreground():
    h, w = 40, 80
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    thing[10:30, 10:70] = True
    z[10:30, 10:70] = 120.0  # a skyline against the sky, alone in the picture
    flat = thing.copy()
    ink, info = boundary_lines(z, thing, None, None, 600 / 25.4, flat=flat)
    assert ink.max() == 0.0
    ink, info = boundary_lines(z, thing, None, None, 600 / 25.4)  # the same as a thing: the picture's foreground
    assert ink[10, 40] == 1.0 and info["foregroundM"] == 120.0


def test_a_fold_is_a_thin_line_that_fades_with_distance():
    z, thing, normal = _scene()
    depth, *_ = boundary_depths(z, thing, normal, None, d_ref=4.0, deepest=4.0)
    # The wall's foot on the floor: a fold, no depth; thin beside the near box's outline.
    foot = depth[44, 55]
    assert 0 < foot < 0.02 and foot < depth[20, 10] / 5
    # A speck (one pixel of another normal: a face smaller than a pixel) is no line.
    speck = normal.copy()
    speck[50, 60] = (1.0, 0.0, 0.0)
    assert boundary_depths(z, thing, speck, None, d_ref=4.0, deepest=4.0)[0][48:53, 58:63].max() == 0
    # The same fold seen nearer counts more.
    z2 = z / 5.0
    assert boundary_depths(z2, thing, normal, None, d_ref=4.0, deepest=4.0)[0][44, 55] > 3 * foot
    # A soft surface (a crown) has no folds drawn.
    soft = np.zeros(thing.shape, dtype=bool)
    soft[40:50] = True
    assert boundary_depths(z, thing, normal, soft, d_ref=4.0, deepest=4.0)[0][44, 55] == 0


def test_a_floor_s_joint_is_a_fold_not_an_outline():
    """A floor of two slabs 3 m off, the far one 6 cm behind (a joint): the joint gets a fold's line, not the outline
    a box standing on the floor gets."""
    h, w = 60, 60
    z = np.full((h, w), 3.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    normal = np.zeros((h, w, 3), dtype=np.float32)
    normal[..., 2] = 1.0
    z[:30] = 3.06  # the far slab, just behind
    depth, *_ = boundary_depths(z, thing, normal, None, d_ref=2.0, deepest=2.0)
    assert abs(depth[30, 30] - FINEST_DEPTH * (2.0 / 3.0) ** 2) < 1e-4
    # A box 0.5 m before it, facing the eye: its outline is held as a thing's.
    z[10:20, 10:20] = 2.5
    normal[10:20, 10:20] = (0.0, -1.0, 0.0)
    depth, *_ = boundary_depths(z, thing, normal, None, d_ref=2.0, deepest=2.0)
    assert depth[15, 10] > 2 * depth[30, 30]


def test_stroke_widths_round_and_smooth():
    width = np.zeros((41, 41), dtype=np.float32)
    width[20, 5:36] = 7.0  # a line 7 px wide
    ink = stroke(width)
    column = ink[:, 20]
    assert 6.0 <= column.sum() <= 8.0 and column[20] == 1.0 and column[10] == 0.0
    thin = np.zeros((9, 9), dtype=np.float32)
    thin[4, :] = 0.4
    assert abs(stroke(thin)[4, 4] - 0.4) < 1e-6 and stroke(thin)[3, 4] == 0.0
    # A thinner line beside it: black across its own width, no wider.
    width[30, 5:36] = 3.0
    ink = stroke(width)
    assert ink[20, 20] == 1.0 and ink[22, 20] == 1.0 and ink[30, 20] == 1.0 and ink[31, 20] == 1.0 and ink[33, 20] == 0.0


def test_a_line_is_black_and_no_thinner_than_the_finest_or_not_there():
    """No pale hairs: every depth gives a line of at least the pen's finest, or none."""
    depth = np.linspace(0.0, 1.0, 2001, dtype=np.float32)[None, :]
    mm = widths(depth, 1.0)
    assert set(np.unique(mm[(mm > 0) & (mm < W_MIN_MM)])) == set()
    assert mm[0, 0] == 0 and mm[0, -1] == W_MAX_MM and (np.diff(mm[0]) >= 0).all()
    # A fold at the foreground is the finest line.
    from name_blockout.lines import FINEST_DEPTH, fold_mm

    assert abs(fold_mm() - W_MIN_MM) < 1e-9 and widths(np.array([[FINEST_DEPTH]], dtype=np.float32), 1.0)[0, 0] == W_MIN_MM


def test_the_foreground_is_found_from_the_nearest_clear_boundaries():
    z, thing, normal = _scene()
    _, d_ref, deepest = boundary_depths(z * 10, thing, normal, None)
    assert 35 <= d_ref <= 45
    # The deepest boundaries here: the near box before the wall (1/40 − 1/200: as a thing 50 m off against the sky).
    assert 45 <= deepest <= 55
    # However near the nearest thing is (the box 4 m off), the foreground reaches FOREGROUND_MIN_M: a house 30 m down
    # a street keeps its lines though one stands beside a car. How deep the deepest boundaries are is as found.
    _, d_ref, deepest = boundary_depths(z, thing, normal, None)
    assert d_ref == FOREGROUND_MIN_M and 4.5 <= deepest <= 5.5
    far = z.copy()
    far[10:40, 70:100] = 30.0
    far[far == 20.0] = 60.0
    kept, _, _ = boundary_depths(far, thing, normal, None)
    assert kept[10:40, 70].max() >= FINEST_DEPTH * 0.99


def test_a_room_s_deepest_boundary_is_as_thick_as_a_lot_s():
    """Indoors nothing stands against the sky: the sofa before its wall is the picture's deepest boundary, and gets
    the thick line; so does a far-off picture's with nothing nearer (its nearest things are its foreground: r11, a
    headquarters 1.2 km off, the panel's subject, had no line when nothing was deep from the far band on)."""
    z = np.full((40, 80), 6.0, dtype=np.float32)
    thing = np.ones((40, 80), dtype=bool)
    z[10:30, 20:60] = 4.5
    depth, _, deepest = boundary_depths(z, thing)
    assert depth[10, 40] > 0.9
    # Seen from a hill the same holds (a house before the land behind it), up to the far band: there nothing is deep.
    depth, _, deepest = boundary_depths(z * 10, thing)
    assert depth[10, 40] > 0.9
    depth, _, deepest = boundary_depths(z * 1000, thing)
    assert deepest >= 4500.0 and depth[10, 40] > 0.9


def test_a_far_horizon_is_no_line_but_a_thing_s_top_against_the_sky_is():
    """Where the ground ends against the sky beyond the foreground no line is drawn; a thing's level top there (a
    gatepost's cap) keeps its outline, and so does the ground's end near by or before a thing."""
    h, w = 60, 120
    thing = np.zeros((h, w), dtype=bool)
    z = np.full((h, w), 1.0, dtype=np.float32)
    ground = np.zeros((h, w), dtype=bool)
    for x0, metres, is_ground in ((5, 4.0, True), (35, 40.0, True), (65, 40.0, True), (95, 40.0, False)):
        thing[20:50, x0 : x0 + 20] = True
        z[20:50, x0 : x0 + 20] = metres
        ground[20:50, x0 : x0 + 20] = is_ground
    # Behind the third: a thing still farther (a hill).
    thing[10:20, 65:85] = True
    z[10:20, 65:85] = 200.0
    depth, *_ = boundary_depths(z, thing, None, None, d_ref=4.0, deepest=40.0, ground=ground)
    assert depth[20, 15] > 0.9  # the ground's end near by
    assert depth[20, 45] == 0  # the far ground's end against the sky: a horizon
    assert depth[20, 75] > 0  # the far ground's end before the hill
    assert depth[20, 105] > 0  # a far thing's top against the sky


def test_a_texture_line_behind_a_nearer_surface_is_hidden():
    import math

    from name_blockout.lines import DIST_CODE_M, distance_of, hidden_strokes

    def coded(d):
        code = math.log1p(d) / math.log1p(DIST_CODE_M)
        # (Approximately: the knots are dense, and the test's distances lie at no knot's far side.)
        return 1.055 * code ** (1 / 2.4) - 0.055

    h, w = 10, 30
    z = np.full((h, w), 5.0, dtype=np.float32)
    z[:, 10:20] = 2.5  # a wall before the rest
    rgba = np.zeros((h, w, 4), dtype=np.float32)
    rgba[:, 5, :3] = coded(5.0)  # on the far surface: drawn
    rgba[:, 15, :3] = coded(5.0)  # behind the wall: hidden
    rgba[:, 18, :3] = coded(2.5)  # on the wall: drawn
    rgba[:, 20, :3] = coded(5.0)  # along the wall's edge, on the far side: drawn
    rgba[:, (5, 15, 18, 20), 3] = 1.0
    hidden = hidden_strokes(rgba, z, np.ones((h, w)), np.ones((h, w), dtype=bool))
    assert hidden[:, 15].all() and not hidden[:, (5, 18, 20)].any() and hidden.sum() == h
    assert abs(float(distance_of(np.array([math.log1p(7.0) / math.log1p(DIST_CODE_M)]))[0]) - 7.0) < 0.1


def test_a_window_frame_a_metre_behind_a_plant_is_not_drawn_over_its_leaves():
    """A plant is left out of the texture lines' pass: a stroke over it is another thing's. A window's frame 1 m
    behind a houseplant 4.5 m off lies within the wide margin (25 % and 0.3 m) but not the plant's (r15, 3807)."""
    import math

    from name_blockout.lines import DIST_CODE_M, hidden_strokes

    def coded(d):
        code = math.log1p(d) / math.log1p(DIST_CODE_M)
        return 1.055 * code ** (1 / 2.4) - 0.055

    h, w = 10, 30
    z = np.full((h, w), 5.5, dtype=np.float32)
    z[:, 10:20] = 4.5  # the plant's leaves before the window
    plant = np.zeros((h, w), dtype=bool)
    plant[:, 10:20] = True
    rgba = np.zeros((h, w, 4), dtype=np.float32)
    rgba[:, (5, 15), :3] = coded(5.5)  # the frame: beside the plant, and behind it
    rgba[:, 25, :3] = coded(5.5)
    rgba[:, (5, 15, 25), 3] = 1.0
    cos, seen = np.ones((h, w)), np.ones((h, w), dtype=bool)
    assert not hidden_strokes(rgba, z, cos, seen).any()  # the wide margin alone keeps it
    hidden = hidden_strokes(rgba, z, cos, seen, plant)
    assert hidden[:, 15].all() and not hidden[:, (5, 25)].any()
    # A gap of 3 pixels between its leaves, the frame showing through: hidden too across the plant's mass, not beside.
    z[:, 14:17] = 5.5
    plant[:, 14:17] = False
    assert not hidden_strokes(rgba, z, cos, seen, plant)[:, 15].any()
    hidden = hidden_strokes(rgba, z, cos, seen, plant, mass_px=2)
    assert hidden[2:-2, 15].all() and not hidden[:, (5, 25)].any()


def test_the_finest_line_is_two_pixels_at_print_resolution():
    """At 300 dpi the finest line is 2 pixels (0.17 mm), not 1.8 that a slant cuts to 1 or a row of dots; a coarser
    picture keeps W_MIN_MM. Drawn 3 times as large, 6."""
    from name_blockout.lines import finest_px

    print_px = 300 / 25.4
    depth = np.array([[FINEST_DEPTH]], dtype=np.float32)
    assert widths(depth, print_px)[0, 0] == 2.0 and widths(depth, print_px, by=3)[0, 0] == 6.0
    assert abs(finest_px(60 / 25.4) - W_MIN_MM * 60 / 25.4) < 1e-6


def test_a_subject_a_kilometre_off_with_nothing_nearer_is_lined():
    """r11: a headquarters 1.2 km off, the panel's subject, nothing nearer: its outline is drawn (it is the
    foreground); beside a thing 5 m off it would be the far band, unlined."""
    h, w = 60, 100
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    thing[10:50, 20:80] = True
    z[10:50, 20:80] = 1200.0
    ink, info = boundary_lines(z, thing, None, None, 300 / 25.4)
    assert info["foregroundM"] == approx(1200.0) and ink[10, 50] > 0.0
    z2, thing2 = z.copy(), thing.copy()
    thing2[52:60, 0:100] = True
    z2[52:60, 0:100] = 5.0
    ink2, info2 = boundary_lines(z2, thing2, None, None, 300 / 25.4)
    assert info2["foregroundM"] < 250.0 and ink2[10, 50] == 0.0


def test_a_rooms_corner_is_drawn_over_its_floors_joints():
    """r11: the floor's joints and the wall's corner with the floor were all 0.17 mm. A fold (the wall meeting the
    floor) at the foreground gets FOLD_MM, a pen size over a joint's finest line."""
    from name_blockout.lines import FINEST_DEPTH, FOLD_DEPTH, FOLD_MM

    z, thing, normal = _scene()
    depth, _, _ = boundary_depths(z, thing, normal, None, d_ref=20.0, deepest=20.0)
    corner = depth[44:46, 45:65].max()
    assert corner == approx(FOLD_DEPTH, rel=1e-3) and FOLD_DEPTH > FINEST_DEPTH
    assert widths(np.array([[FOLD_DEPTH]], dtype=np.float32), 1.0)[0, 0] == approx(FOLD_MM)


def test_in_a_room_a_thing_two_foregrounds_off_keeps_an_outline_a_size_over_the_finest():
    """In a room an outline fades by the distance itself (outdoors by its square): a stone 2.5 % before the wall
    behind it, two foregrounds off, keeps a line between the finest and the foreground's outline."""
    h, w = 60, 60
    z = np.full((h, w), 4.1, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    z[20:40, 20:40] = 4.0
    room, *_ = boundary_depths(z, thing, None, None, d_ref=2.0, deepest=100.0, fade_power=FADE_POWER_INDOOR)
    street, *_ = boundary_depths(z, thing, None, None, d_ref=2.0, deepest=100.0, fade_power=FADE_POWER)
    assert (
        abs(float(room[20, 30]) - min(OUTLINE_DEPTH * 0.5, 0.5**LINE_CAP_POWER_INDOOR)) < 1e-4
        and abs(float(street[20, 30]) - max(FINEST_DEPTH, min(OUTLINE_DEPTH * 0.25, 0.5**LINE_CAP_POWER))) < 1e-4
    )
    assert widths(room, 1.0)[20, 30] == approx(min(OUTLINE_MM * 0.5**0.5, W_MAX_MM * 0.5 ** (LINE_CAP_POWER_INDOOR / 2)))
    # (r24: the middle band's outlines 0.25–0.3 mm, not the finest.)
    assert widths(room, 1.0)[20, 30] >= 0.25


def test_the_report_tells_a_things_lines_apart_from_a_floors_joints():
    """A floor of tiles (joints: flush, a hair apart) under a box: the joints are reported apart (jointsMm), so the
    box's outline is what widthsMm tells."""
    h, w = 80, 80
    z = np.full((h, w), 3.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    normal = np.zeros((h, w, 3), dtype=np.float32)
    normal[..., 2] = 1.0
    for c in range(5, 80, 10):
        z[:, c] += 0.05  # a joint's groove: flush, 5 cm deep
    z[30:50, 30:50] = 2.0
    normal[30:50, 30:50] = (0.0, -1.0, 0.0)
    _ink, info = boundary_lines(
        z, thing, normal, None, 300 / 25.4, d_ref=2.0, deepest=3.0, least=FOREGROUND_MIN_INDOOR_M, fade_power=FADE_POWER_INDOOR
    )
    near, joints, outlines = info["widthsMm"]["near"], info["jointsMm"]["near"], info["outlinesMm"]["near"]
    assert joints is not None and near is not None and near[0] > joints[0] and outlines is not None and outlines[0] >= near[0]


def test_a_plant_has_no_line_round_its_mass_nor_its_leaves():
    """A pot plant before a wall: five leaves (strips) with gaps of 2 pixels between them. No line round a leaf, nor
    round the mass they close into (r20: "closed outlines round the leaves, white cut-outs"); the wall behind gets
    none from the plant either."""
    from name_blockout.lines import natural_mass

    h, w = 60, 60
    z = np.full((h, w), 6.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    natural = np.zeros((h, w), dtype=bool)
    for c in range(15, 45, 6):
        natural[15:45, c : c + 4] = True
        z[15:45, c : c + 4] = 3.0
    massed, *_ = boundary_depths(z, thing, None, None, d_ref=2.0, deepest=6.0, natural=natural, fade_power=FADE_POWER_INDOOR, mass_px=2)
    assert natural_mass(natural, 2)[30, 19] and not natural[30, 19]  # the gap between two leaves closes
    assert not (massed[10:50, 10:50] > 0).any()


def test_a_room_s_foreground_is_no_farther_than_a_pen_s_near():
    """r27: a hall whose nearest thing stood 6.7 m off had its near band to 13.4 m, the far wall's frames as thick
    as a chair's; a room's foreground is FOREGROUND_MOST_INDOOR_M at most (the street's is not)."""
    z = np.full((40, 40), 9.0, dtype=np.float32)
    z[:, 20:] = 6.7
    thing = np.ones((40, 40), dtype=bool)
    gap = np.zeros((40, 40), dtype=np.float32)
    gap[:, 19:21] = 1 / 6.7 - 1 / 9.0
    assert scales(z, thing, gap, FOREGROUND_MIN_INDOOR_M)[0] == FOREGROUND_MOST_INDOOR_M
    assert scales(z * 4, thing, gap / 4, FOREGROUND_MIN_M)[0] == approx(26.8)


def test_the_short_ends_a_nearer_thing_left_of_a_line_go():
    """r27: a house's lines behind a tree left in 10–40 px dashes; a short line of its own, apart from the tree, stays,
    as does a long one the tree cuts."""
    mask = np.zeros((40, 80), dtype=bool)
    cut = np.zeros((40, 80), dtype=bool)
    cut[:, 30:34] = True  # the crown took the line here
    mask[10, 22:30] = True  # a dash left against it: goes
    mask[10, 34:39] = True  # …and on its other side: goes
    mask[20, 0:30] = True  # a long line ending at the crown: stays
    mask[30, 50:56] = True  # a short line of its own: stays
    got = cut_pieces(mask, cut, 10)
    assert got[10, 22:30].all() and got[10, 34:39].all()
    assert not got[20].any() and not got[30].any()


def test_the_nearest_things_are_told_apart_from_the_foreground_s_least():
    """Outdoors the foreground counts from FOREGROUND_MIN_M; the nearest things' own distance is told too (the near
    shadows are hatched round them only, r29 3804)."""
    h, w = 40, 80
    z = np.full((h, w), 1.0, dtype=np.float32)
    thing = np.zeros((h, w), dtype=bool)
    thing[10:30, 10:70] = True
    z[10:30, 10:70] = 6.0  # a van 6 m off against the sky
    _ink, info = boundary_lines(z, thing, None, None, 600 / 25.4)
    assert info["foregroundM"] == 20.0 and info["nearestM"] == 6.0


def test_a_rooms_far_corner_keeps_the_finest_line():
    """r32: the far corner of two walls and a wall's foot had no line three foregrounds off, toned apart only."""
    import numpy as np

    from name_blockout.lines import FINEST_DEPTH, boundary_depths

    h, w = 40, 60
    z = np.full((h, w), 12.0, dtype=np.float32)
    thing = np.ones((h, w), dtype=bool)
    normal = np.zeros((h, w, 3), dtype=np.float32)
    normal[:, :30] = (1.0, 0.0, 0.0)
    normal[:, 30:] = (0.0, -1.0, 0.0)  # two walls meeting at x = 30, 12 m off, 3 foregrounds of 4 m
    kw = dict(d_ref=4.0, deepest=1.0, least=0.5, fade_power=2.0)
    plain = boundary_depths(z, thing, normal, **kw)[0]
    room = boundary_depths(z, thing, normal, room_folds=thing, **kw)[0]
    assert plain[20, 29:31].max() < FINEST_DEPTH
    assert room[20, 29:31].max() >= FINEST_DEPTH - 1e-6


def test_the_walls_of_a_window_wall_count_as_a_wall():
    """r32 3793: open windows in a classroom's wall let a person be set outside it."""
    from name_blockout.locate import walled

    assert walled(lambda h: True)
    assert walled(lambda h: h < 0.5 or h > 2.0)  # under the sill and over the window's head
    assert not walled(lambda h: h < 0.8)  # a desk across the way
    assert not walled(lambda h: False)


def test_a_trial_plant_outline_rings_the_crown_not_its_gaps():
    """r38 trial (touch naturalOutline): the outline of the crown's mass, not of every gap and hole in it."""
    from name_blockout.lines import mass_outline

    m = np.zeros((80, 80), dtype=bool)
    m[10:70, 10:70] = True
    m[30:34, 30:34] = False  # a hole of sky
    m[40:41, 10:60] = False  # a gap between leaves
    edge = mass_outline(m, 3, 200, 2)
    assert edge[10, 40] and edge[11, 40] and not edge[12, 40]
    assert not edge[32, 32] and not edge[40, 30]

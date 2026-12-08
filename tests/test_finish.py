# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
import pytest

from name_blockout import finish as F
from name_blockout.touch import SCREEN_TONES as SCREEN


def test_tones_come_out_in_steps_with_clean_edges():
    """A render's tones (a smooth haze, a contact band with a ragged edge, speckles) come out as a few steps; a
    mark drawn on purpose (a joint a pixel wide) stays; where marks are not wanted, the mass alone."""
    rng = np.random.default_rng(3)
    h, w = 60, 80
    d = np.tile(np.linspace(0.0, 0.35, w, dtype=np.float32), (h, 1))  # a haze across
    ragged = 40 + rng.integers(-2, 3, size=w)  # a contact band below a ragged edge
    for x in range(w):
        d[ragged[x] :, x] += 0.2
    speck = rng.random((h, w)) < 0.02
    d[speck] = 0.9  # render noise
    d[:, 20] = np.clip(d[:, 20] + 0.4, 0, 1)  # a joint, drawn on purpose
    shown = np.ones((h, w), dtype=bool)
    out, report = F.finish_tones(d, shown)
    assert report["greysBefore"] > 30 and report["greysAfter"] <= len(F.TONE_STEPS)
    assert set(np.unique(out)) <= set(np.float32(F.TONE_STEPS))
    # The specks are gone (bar those on the joint or touching it: a speck beside a line is a piece of the line), the
    # joint is kept.
    away = speck.copy()
    away[:, 18:23] = False
    assert (out[away] < 0.85).all()
    assert (out[5:35, 20] - out[5:35, 25] >= 0.3).all()

    # The contact band's edge runs smoothly (where it crosses the middle of its two tones, column by column): it
    # changes row far less often than the ragged one did.
    def edge(o, x):
        mid = (np.median(o[25:33, x]) + np.median(o[50:58, x])) / 2
        return 33 + int(np.argmax(o[33:58, x] >= mid))

    rows = [edge(out, x) for x in range(30, 79)]
    changes = sum(a != b for a, b in zip(rows, rows[1:]))
    before = sum(a != b for a, b in zip(ragged[30:79], ragged[31:79]))
    assert changes <= before / 2, (changes, before)
    # Without marks: the joint goes with the specks.
    plain, _ = F.finish_tones(d, shown, marks=np.zeros_like(shown))
    assert (plain[5:35, 20] - plain[5:35, 25] < 0.15).all()


def test_blur_and_counts():
    a = np.zeros((9, 9), dtype=np.float32)
    a[4, 4] = 1.0
    b = F.blur(a, 1, passes=1)
    assert abs(b.sum() - 1.0) < 1e-5 and abs(b[3, 3] - 1 / 9) < 1e-6
    assert F.box_count(a > 0, 1)[4, 4] == 1 and F.box_count(np.ones((5, 5), bool), 1)[2, 2] == 9


def test_one_tone_to_a_surface():
    """A wall's tone from its distance is the wall's mean: no grading across it to be cut into curved bands."""
    from name_blockout.finish import by_surface, surface_keys

    ids = np.zeros((10, 20), dtype=np.float32)
    ids[:, 10:] = 0.37
    normals = np.zeros((10, 20, 3), dtype=np.float32)
    normals[..., 0] = 1.0
    normals[:, 15:] = (0.0, 0.0, 1.0)  # the second thing's top
    distance = np.tile(np.linspace(2.0, 8.0, 20, dtype=np.float32), (10, 1))
    keys = surface_keys(ids, normals)
    out = by_surface(distance, keys, np.ones_like(ids, dtype=bool))
    assert len(np.unique(out)) == 3
    assert abs(out[0, 0] - distance[0, :10].mean()) < 1e-5 and abs(out[5, 12] - distance[0, 10:15].mean()) < 1e-5


def test_the_deepest_shade_is_beta_but_not_most_of_the_picture():
    from name_blockout.finish import BETA_MOST, deepest_shade

    open_sky = np.ones((100, 100), dtype=np.float32)
    open_sky[80:, :] = 0.1  # under a sofa: a fifth of the picture
    open_sky[:10, :10] = 0.2  # inside a shelf
    beta = deepest_shade(open_sky, np.ones_like(open_sky, dtype=bool))
    assert 0 < beta.mean() <= BETA_MOST + 1e-6 and not beta[:10, :10].any()
    assert not deepest_shade(open_sky, np.zeros_like(beta)).any()


def test_a_contact_shade_is_a_band_along_the_line():
    from name_blockout.finish import near_lines

    ink = np.zeros((20, 20), dtype=np.float32)
    ink[10, :] = 1.0
    band = near_lines(ink, 2)
    assert band[8:13].all() and not band[:8].any() and not band[13:].any()


def test_a_plant_in_three_values_as_clean_masses():
    from name_blockout.finish import shade_masses

    rng = np.random.default_rng(3)
    region = np.zeros((40, 40), dtype=bool)
    region[5:35, 5:35] = True
    white = np.zeros_like(region)
    white[5:20, 5:35] = rng.random((15, 30)) < 0.8  # the lit top, speckled
    black = np.zeros_like(region)
    black[25:35, 5:35] = rng.random((10, 30)) < 0.8  # the shade under it
    masses = shade_masses(white, black, region)
    assert set(np.unique(masses[region])) <= {0, 1, 2} and (masses[~region] == 3).all()
    assert (masses[8:17, 8:32] == 0).all() and (masses[28:33, 8:32] == 2).all()
    # Its black kept to its deepest tenth (r9: low-poly pot plants 14–44 % black, "rocks"): the rest its tone.
    depth = np.tile(np.linspace(1.0, 0.0, 40, dtype=np.float32)[:, None], (1, 40))  # deeper toward the bottom
    capped = shade_masses(white, black, region, depth=depth, black_most=0.1)
    share = (capped[region] == 2).mean()
    assert 0.03 < share <= 0.11 and (capped[32:35, 5:35] == 2).mean() > 0.7 and (capped[5:31] != 2).all(), share


def test_screen_tones_keep_a_deep_shadow_grey():
    # With the few screen tones, a deep cast shadow (0.8) is the densest grey, black only from BLACK_FROM.
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    d = np.array([0.04, 0.12, 0.35, 0.8, 0.95], dtype=np.float32)
    assert [steps[i] for i in F.to_steps(d, steps)] == [0.0, 0.1, 0.3, 0.5, 1.0]
    # Every 5 %: the nearest as before.
    assert F.TONE_STEPS[F.to_steps(np.array([0.8], dtype=np.float32))[0]] == 0.8


def test_a_walls_beta_is_all_of_its_shade_or_none():
    h, w = 20, 40
    keys = np.zeros((h, w), dtype=np.int64)
    keys[:, 20:] = 1  # two walls
    upright = np.ones((h, w), dtype=bool)
    where = np.ones((h, w), dtype=bool)
    beta = np.zeros((h, w), dtype=bool)
    beta[:, :14] = True  # most of the left wall: black all over it
    beta[5:9, 25:28] = True  # a blot on the right wall: none
    sky = np.zeros((h, w), dtype=np.float32)
    out = F.whole_beta(beta, sky, keys, upright, where, 4.0)
    assert out[:, :20].all() and not out[:, 20:].any()


def test_a_floors_beta_is_only_under_a_thing_and_no_sliver():
    h, w = 30, 30
    keys = np.zeros((h, w), dtype=np.int64)
    upright = np.zeros((h, w), dtype=bool)
    where = np.ones((h, w), dtype=bool)
    sky = np.full((h, w), 0.25, dtype=np.float32)  # the foot of a corner of two walls
    sky[10:20, 10:20] = 0.05  # under a sofa
    beta = np.ones((h, w), dtype=bool)
    beta[0, :] = True
    out = F.whole_beta(beta, sky, keys, upright, where, 4.0)
    assert out[10:20, 10:20].all() and out.sum() == 100
    sliver = np.zeros((h, w), dtype=bool)
    sliver[5, 2:28] = True
    assert not F.whole_beta(sliver, np.zeros((h, w), dtype=np.float32), keys, upright, where, 4.0).any()
    # A speck that a square opening keeps (5 px across, 1.25 mm) but under BETA_PIECE_MM² goes too.
    diagonal = np.zeros((h, w), dtype=bool)
    diagonal[3:8, 3:8] = True
    assert not F.whole_beta(diagonal, np.zeros((h, w), dtype=np.float32), keys, upright, where, 4.0).any()


def test_a_thin_standing_face_gets_no_beta_and_a_black_s_pinholes_close():
    """r27: a rug's side 1 mm high was a black line, the picture's strongest; a chair's back black with white
    squares in it."""
    h, w = 40, 60
    keys = np.zeros((h, w), dtype=np.int64)
    keys[:, 30:] = 1
    upright = np.ones((h, w), dtype=bool)
    where = np.zeros((h, w), dtype=bool)
    sky = np.zeros((h, w), dtype=np.float32)
    where[20:23, :30] = True  # the rug's side in shade: 3 px (0.75 mm) high
    where[5:35, 35:55] = True  # the chair's back in shade…
    where[18:20, 44:46] = False  # …with a lit speck in it
    beta = where.copy()
    out = F.whole_beta(beta, sky, keys, upright, where, 4.0)
    assert not out[:, :30].any()
    assert out[5:35, 35:55].all()
    # A skirting in its shade, 3.25 mm high (13 px) right across the picture: no black band (r36 3794).
    where2 = np.zeros((h, w), dtype=bool)
    where2[10:23, :] = True
    assert not F.whole_beta(where2.copy(), sky, np.zeros((h, w), dtype=np.int64), upright, where2, 4.0).any()


def test_a_picture_with_no_deep_dark_eases_its_beta_to_its_deepest():
    """A room with nothing closing over its floor (r9: 0 % black): the shade under a low shelf (0.25 of the sky)
    becomes its ベタ, eased a step; a picture with ベタ enough keeps it as it is."""
    h, w = 40, 40
    keys = np.zeros((h, w), dtype=np.int64)
    upright = np.zeros((h, w), dtype=bool)
    where = np.ones((h, w), dtype=bool)
    sky = np.full((h, w), 0.8, dtype=np.float32)
    sky[24:30, 10:30] = 0.25  # under a low shelf
    beta, under = F.picture_beta(sky, keys, upright, where, 4.0)
    assert beta[24:30, 10:30].all() and beta.sum() == 120 and under == 0.4
    sky[24:30, 10:30] = 0.1  # under a sofa: the first step
    beta, under = F.picture_beta(sky, keys, upright, where, 4.0)
    assert beta[24:30, 10:30].all() and under == F.BETA_GAP
    sky[:] = 0.9  # nothing dark: none
    assert not F.picture_beta(sky, keys, upright, where, 4.0)[0].any()


def test_a_room_s_floor_takes_the_lightest_tone_but_a_table_top_stays_white():
    h, w = 40, 40
    out = np.zeros((h, w), dtype=np.float32)
    out[:10] = 0.3  # a wall turned
    keys = np.zeros((h, w), dtype=np.int64)
    keys[28:] = 1  # the floor
    keys[30:33, 10:20] = 2  # a table's top
    up = keys > 0
    shown = np.ones((h, w), dtype=bool)
    res = F.room_floor(out, up, keys, shown, (0.0, 0.1, 0.3, 0.5, 1.0))
    assert (res[28:30] == 0.1).all() and (res[30:33, 10:20] == 0.0).all() and (res[:10] == 0.3).all()
    assert (res[10:28] == 0.0).all()  # not upward: as it was
    # A room already mostly in the lightest tone: its floor stays white (r10: 52–69 % of six rooms one 10 % sheet).
    out[:26] = 0.1
    assert (F.room_floor(out, up, keys, shown, (0.0, 0.1, 0.3, 0.5, 1.0))[28:30] == 0.0).all()
    # A floor half the picture under white walls takes it (r20: "empty white squares 25 %" on seven rooms' floors).
    out[:] = 0.0
    half = np.zeros((h, w), dtype=np.int64)
    half[20:] = 1
    assert (F.room_floor(out, half > 0, half, shown, (0.0, 0.1, 0.3, 0.5, 1.0))[20:] == 0.1).all()


def test_no_beta_in_a_head_or_a_balloon():
    out = F.clear_of((10, 10), [[2, 2, 5.5, 4], [8, 8, 20, 20]])
    assert out[2:4, 2:6].all() and out[8:, 8:].all() and out.sum() == 8 + 4


def test_a_faces_screen_tone_is_the_one_most_of_it_has():
    # A wall's grain snapped between 10 % and 30 % comes out a camouflage: the face takes the tone most of it has.
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    rng = np.random.default_rng(1)
    d = np.full((40, 40), 0.24, dtype=np.float32) + rng.normal(0, 0.06, (40, 40)).astype(np.float32)
    keys = np.zeros((40, 40), dtype=np.int64)
    keys[:, 20:] = 1
    d[:, 20:] = 0.5
    out, _ = F.finish_tones(d, np.ones((40, 40), dtype=bool), None, steps, keys)
    assert np.unique(out[:, :20]).size == 1 and np.unique(out[:, 20:]).size == 1
    # (Half the picture at the darkest grey and no white: a step lighter, the lighter face white.)
    assert np.allclose(np.unique(out), [0.0, 0.3]) and out[0, 0] < out[0, 39]


def test_a_mostly_grey_picture_is_made_lighter():
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    shown = np.ones((10, 10), bool)
    # 70 % at the darkest grey, 20 % at 30 %, 10 % black: every grey a step lighter, the lightest left white.
    index = np.full((10, 10), 3, dtype=np.uint8)
    index[:2] = 2
    index[9] = 4
    out, k = F.lighten(index, shown, len(steps))
    assert k == 1
    assert (out[2:9] == 2).all() and (out[:2] == 0).all() and (out[9] == 4).all()
    # A picture with white and little dark is left as it is.
    index = np.zeros((10, 10), dtype=np.uint8)
    index[:2] = 3
    out, k = F.lighten(index, shown, len(steps))
    assert k == 0 and (out == index).all()


def test_a_close_wall_all_one_grey_stays_grey():
    # One grey over the whole picture: a step lighter, but not white paper (r4: p2 コマ4 drew nothing).
    index = np.full((10, 10), 3, dtype=np.uint8)
    out, k = F.lighten(index, np.ones((10, 10), bool), 5)
    assert k == 1 and (out == 2).all()


def test_a_shadow_is_a_tone_over_its_surface_lit():
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    h, w = 10, 20
    out = np.zeros((h, w), dtype=np.float32)
    out[:, 10:] = 0.3  # a 30 % wall, half in shadow but finished the same
    lit = out.copy()
    shadow = np.zeros((h, w), dtype=bool)
    shadow[5:, :] = True
    where = np.ones((h, w), dtype=bool)
    got = F.shadow_apart(out, shadow, lit, where, steps)
    # White paper in shadow: 10 %; the 30 % wall in shadow: 50 %; the lit halves as they were.
    assert (got[5:, :10] == np.float32(0.1)).all() and (got[5:, 10:] == np.float32(0.5)).all()
    assert (got[:5] == out[:5]).all()
    # Lightened a step: the wall's own step is 10 %, its shadow 30 %. Black stays black, and nothing turns black.
    out[5:, 15:] = 1.0
    got = F.shadow_apart(out, shadow, lit, where, steps, lightened=1)
    assert (got[5:, 10:15] == np.float32(0.3)).all() and (got[5:, 15:] == 1.0).all()
    # Most of the picture in shadow (overcast): left as it is.
    assert (F.shadow_apart(out, np.ones_like(shadow), lit, where, steps) == out).all()


def test_one_grey_over_most_of_the_picture_is_told_apart():
    """A 30 % tone over the whole picture (a grey sheet): its sunlit ground goes white, then its far half a step
    lighter, so the 30 % covers ONE_TONE_MOST; black stays."""
    from name_blockout.finish import ONE_TONE_MOST, spread_tones

    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    out = np.full((10, 10), 0.3, dtype=np.float32)
    out[0, :] = 1.0
    shown = np.ones((10, 10), dtype=bool)
    lit_flat = np.zeros((10, 10), dtype=bool)
    lit_flat[8:, :] = True
    distance = np.tile(np.arange(10, 0, -1, dtype=np.float32)[:, None], (1, 10))
    res, share = spread_tones(out, shown, lit_flat, distance, steps)
    assert (res[8:] == 0.1).all() and (res[0] == 1.0).all()
    assert (res[1] == 0.1).all() and (res[7] == 0.3).all() and abs((res == 0.3).mean() - ONE_TONE_MOST) < 1e-6
    # (One step at most: the lightened ground is not taken on to the paper, so the lighter grey may then cover more.)
    assert share <= 0.5 + 1e-6
    # By faces: one face (rows 1–5, a ceiling) running from far to near goes whole or not at all, never cut along a
    # line of its distance (r7: a classroom's ceiling 10 % near the eye and white past 3 m).
    faces = np.zeros((10, 10), dtype=np.int64)
    faces[1:6] = 1
    faces[6:8] = 2
    res, _ = spread_tones(out, shown, lit_flat, distance, steps, faces=faces)
    assert len(set(res[1:6].ravel().tolist())) == 1 and len(set(res[6:8].ravel().tolist())) == 1
    assert (res[1:6] == 0.1).all() and (res[6:8] == 0.3).all()  # the farther face lighter
    # Under the limit: as it was.
    out[:6] = 0.0
    assert (spread_tones(out, shown, lit_flat, distance, steps)[0] == out).all()


def test_under_a_rooms_lamps_a_face_in_shade_is_a_step_over_its_own_tone():
    # r7: under the ceiling's light the walls, shelves, pots and sashes all fell to the shadow's 30 %.
    from name_blockout.finish import LAMP_SHADE, lamp_shade

    screen = (0.0, 0.1, 0.3, 0.5, 1.0)
    lit = np.array([0.0, 0.1, 0.15, 0.3, 1.0], dtype=np.float32)  # white wall, cloth, metal, wood, black paint
    assert lamp_shade(lit, screen, screen=True).tolist() == pytest.approx([0.1, 0.3, 0.3, 0.5, 1.0])
    assert len(set(lamp_shade(lit, screen, screen=True).tolist())) == 4  # not one grey
    assert lamp_shade(lit).tolist() == pytest.approx([LAMP_SHADE, 0.2, 0.25, 0.4, 1.0])


def test_a_leafs_black_specks_go_its_masses_stay():
    """At 10 px a mm: a 2 × 2 mm black under a clump stays, a 0.4 mm fleck goes."""
    black = np.zeros((60, 60), dtype=bool)
    black[5:25, 5:25] = True
    black[40:44, 40:44] = True
    kept = F.leaf_black_masses(black, 10.0)
    assert kept[5:25, 5:25].all() and not kept[40:44, 40:44].any()


def test_a_room_with_nothing_closing_over_its_surfaces_gets_its_darkest_faces_black():
    """r11: an office with a high ceiling had 0 % black; its darkest faces in shade, whole, are its ベタ."""
    from name_blockout.finish import BETA_LEAST_SHARE, SURFACE_BINS, picture_beta

    h, w = 200, 300
    keys = np.zeros((h, w), dtype=np.int64)
    one = (SURFACE_BINS + 1) ** 3  # one thing's surfaces: its number times this, plus its faces' turns
    open_sky = np.full((h, w), 0.8, dtype=np.float32)
    upright = np.ones((h, w), dtype=bool)
    where = np.zeros((h, w), dtype=bool)
    # A desk's side in shade (5 % of the picture), a pillar's (2 %), a wall in shade (40 %): all open to the sky.
    keys[20:80, 20:45] = one
    keys[20:80, 45:70] = one + 5  # the desk's side turned another way: the same thing
    open_sky[20:80, 20:70] = 0.6
    keys[100:160, 200:220] = 2 * one
    open_sky[100:160, 200:220] = 0.65
    keys[:, 230:] = 3 * one
    where |= keys > 0
    beta, under = picture_beta(open_sky, keys, upright, where, 4.0, faces=True)
    assert under == 1.0 and beta.mean() >= BETA_LEAST_SHARE
    assert beta[20:80, 20:70].all() and not beta[:, 230:].any()
    # The darkest of all a skirting, 3 mm high across the picture: no black band of it (r36 3794).
    keys[185:197, :200] = 4 * one
    open_sky[185:197, :200] = 0.3
    where |= keys > 0
    beta, _ = picture_beta(open_sky, keys, upright, where, 4.0, faces=True)
    assert not beta[185:197].any() and beta[20:80, 20:70].all()
    # Nothing in shade, or outdoors (a street's paving in shade): none.
    assert not picture_beta(open_sky, keys, upright, np.zeros_like(where), 4.0, faces=True)[0].any()
    assert not picture_beta(open_sky, keys, upright, where, 4.0)[0].any()


def test_a_things_own_black_behind_a_head_is_a_tone_there():
    density = np.ones((10, 10), dtype=np.float32)
    density[:, 5:] = 0.3
    clear = F.clear_of(density.shape, [[0, 0, 3, 3]])
    out = F.lighten_clear(density, clear, np.ones_like(clear))
    assert out[1, 1] == F.CLEAR_DARK and out[8, 1] == 1.0 and out[1, 6] == 0.3


def test_a_black_thing_behind_a_head_is_cleared_in_its_own_shape():
    """r30: square grey patches on a black van where the rough's heads are. The van's side (one surface) is cleared
    whole; a surface the box only grazes (under CLEAR_SURFACE_SHARE of it) and one outside the box are kept."""
    keys = np.full((40, 40), -1, dtype=np.int64)
    keys[10:30, 0:30] = 1  # the van's side
    keys[30:40, 0:40] = 2  # the road, black too, the box over a corner of it
    keys[0:10, 30:40] = 3  # far off
    black = keys >= 0
    clear = F.clear_of(keys.shape, [[5, 5, 12, 31]])
    whole = F.whole_clear(clear, keys, black)
    assert whole[10:30, 0:30].all()
    assert not whole[30:40].any() and not whole[0:10, 30:40].any()
    out = F.lighten_clear(np.ones((40, 40), dtype=np.float32), whole, black)
    assert (out[10:30, 0:30] == F.CLEAR_DARK).all() and out[35, 35] == 1.0


def test_a_scatter_of_leaf_black_is_gathered_into_masses():
    """At 10 px a mm: 2 px black chips over a clump (two in three black, with white chips between) are gathered:
    where they are dense, one mass; a thin scatter (one chip in nine) goes."""
    leaves = np.ones((80, 80), dtype=bool)
    black = np.zeros((80, 80), dtype=bool)
    chips = np.random.default_rng(0).random((20, 20)) < 0.67
    black[:40, :40] = np.kron(chips, np.ones((2, 2), dtype=bool))
    for y in range(45, 80, 6):
        for x in range(45, 80, 6):
            black[y : y + 2, x : x + 2] = True
    kept = F.leaf_black_masses(black, 10.0, leaves=leaves)
    assert kept[10:30, 10:30].mean() > 0.9 and not kept[50:75, 50:75].any()
    # Not beyond the leaves.
    leaves[:, 20:] = False
    assert not F.leaf_black_masses(black, 10.0, leaves=leaves)[:, 20:].any()


def test_leaves_come_out_as_masses_at_least_three_millimetres_square():
    """At 10 px a mm: a crown whose light side, shade and black are a mosaic of 1–3 px chips comes out as the masses
    a pen draws: no piece of white, tone or black under LEAF_PIECE_MM square; the light side mostly light, the shade
    side mostly the tone, black no more than LEAF_BLACK_MOST of the crown."""
    rng = np.random.default_rng(1)
    h, w = 120, 120
    region = np.zeros((h, w), dtype=bool)
    region[10:110, 10:110] = True
    noise = rng.random((h, w))
    white = region & (((np.arange(w) < 60)[None, :] & (noise < 0.7)) | (noise < 0.1))
    black = region & ~white & (np.arange(h) > 90)[:, None] & (noise > 0.6)
    depth = np.tile(np.linspace(1.0, 0.0, h, dtype=np.float32)[:, None], (1, w))
    index = F.leaf_masses(white, black, region, 10.0, depth=depth)
    assert (index[~region] == 3).all()
    least = round((F.LEAF_PIECE_MM * 10.0) ** 2)
    from name_blockout.lines import fragments

    for k in (0, 1, 2):
        piece = index == k
        assert not (piece & fragments(piece, least)).any(), k
    assert (index[15:105, 15:55] == 0).mean() > 0.8
    assert (index[15:85, 65:105] == 1).mean() > 0.8
    assert (index[region] == 2).mean() <= F.LEAF_BLACK_MOST + 1e-6


def test_a_model_s_own_leaves_are_in_three_values_by_the_light_tuft_by_tuft():
    """A kit's plant's leaves (a model's own, cut to their shapes) are not gathered into masses: where the light on
    them is over LEAF_EACH_LIT the lightest value, under LEAF_EACH_BLACK black, the shade's tone between, the light
    taken tuft by tuft (a dark leaf among lit ones is of their tuft); the other leaves keep their masses
    (2026-12-08: in two values, the lightest and black, a tree on a white lawn read as "black blots on white")."""
    px_per_mm = 300 / 25.4
    r = max(1, round(F.LEAF_EACH_GATHER_MM * px_per_mm))
    h, w = 40, 90
    own = np.zeros((h, w), dtype=bool)
    own[5:35, 5:85] = True
    own[::7, :] = False  # gaps between the leaves: left as they are
    light = np.zeros((h, w), dtype=np.float32)
    light[:, :30] = 0.8  # a tuft in the sun,
    light[:, 30:60] = 0.4  # one turned from it,
    light[:, 60:] = 0.1  # one in the crown's depth
    light[20, 15] = 0.0  # a dark leaf among the lit ones
    masses = np.where(own, 1, 3)
    masses[2, 2] = 2  # another plant's mass: kept
    out = F.leaf_each(masses, own, light, px_per_mm)
    assert (out[~own] == masses[~own]).all()
    inner = np.zeros_like(own)
    inner[:, r:-r] = own[:, r:-r]
    assert (out[:, 5 : 30 - r][own[:, 5 : 30 - r]] == 0).all() and out[20, 15] == 0
    assert (out[:, 30 + r : 60 - r][own[:, 30 + r : 60 - r]] == 1).all()
    assert (out[:, 60 + r :][own[:, 60 + r :]] == 2).all()
    assert F.leaf_each(masses, np.zeros_like(own), light, px_per_mm) is masses


def test_a_face_seen_between_leaves_keeps_its_own_tone():
    """A wall seen in strips 2 px wide between a tree's black leaves: its tone is the step its own pixels have, not
    the leaves' round them (2026-12-08: a near wall's tone changed with how the leaves in front of it were drawn)."""
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    h, w = 60, 120
    d = np.zeros((h, w), dtype=np.float32)
    keys = np.zeros((h, w), dtype=np.int64)
    wall = np.zeros((h, w), dtype=bool)
    wall[:, 60:] = True
    leaves = wall & ((np.arange(w) % 6) < 4)[None, :]
    d[wall], keys[wall] = 0.3, 1
    d[leaves], keys[leaves] = 1.0, -1
    # (No marks kept: a mark is given back its own step afterwards, which would hide what the face was given.)
    out, _ = F.finish_tones(d, np.ones((h, w), dtype=bool), np.zeros((h, w), dtype=bool), steps, keys)
    assert np.allclose(out[wall & ~leaves], 0.3)
    assert np.allclose(out[leaves], 1.0)


def test_leaves_kept_apart_do_not_make_the_picture_lighter():
    """A third of a picture a tree's leaves in their three values: their shade's tone is not counted among the
    picture's greys (with it the darkest grey is over MOST_DARK, and every wall goes a step lighter: 2026-12-08, "the
    far houses' windows blots with no edge"), and they keep their own values."""
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    h, w = 60, 100
    d = np.zeros((h, w), dtype=np.float32)
    keys = np.zeros((h, w), dtype=np.int64)
    d[:, 35:45], keys[:, 35:45] = 0.3, 1  # a wall in the light,
    d[:, 45:67], keys[:, 45:67] = 0.5, 2  # one in the shade: a fifth of the picture
    leaves = np.zeros((h, w), dtype=bool)
    leaves[:, 67:] = True
    d[:, 67:78], d[:, 78:90], d[:, 90:] = 0.1, 0.5, 1.0
    keys[leaves] = -1
    shown = np.ones((h, w), dtype=bool)
    counted, report = F.finish_tones(d, shown, None, steps, keys)
    assert report["lightened"] == 1 and np.allclose(counted[30, 55], 0.3)
    out, report = F.finish_tones(d, shown, None, steps, keys, apart=leaves)
    assert report["lightened"] == 0
    assert np.allclose(out[30, 40], 0.3) and np.allclose(out[30, 55], 0.5)
    assert np.allclose(out[30, 72], 0.1) and np.allclose(out[30, 84], 0.5) and np.allclose(out[30, 95], 1.0)


def test_tone_budget_lightens_the_far_faces_first():
    from name_blockout.finish import TONE_STEPS, tone_budget

    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    out = np.zeros((10, 10), dtype=np.float32)
    faces = np.zeros((10, 10), dtype=np.int64)
    dist = np.zeros((10, 10), dtype=np.float32)
    # Near wall (rows 0-1) 0.3, middle wall (rows 2-4) 0.1, far wall (rows 5-6) 0.3, black (row 7), paper (8-9).
    out[0:2], faces[0:2], dist[0:2] = 0.3, 1, 1.0
    out[2:5], faces[2:5], dist[2:5] = 0.1, 2, 4.0
    out[5:7], faces[5:7], dist[5:7] = 0.3, 3, 6.0
    out[7], faces[7], dist[7] = 1.0, 4, 5.0
    shown = np.ones((10, 10), dtype=bool)
    got, share = tone_budget(out, shown, dist, faces, near_m=2.0, steps=steps, most=0.4)
    # Greys were 70 %: the far wall a step lighter (still grey), then the middle wall white; the near wall and the
    # black as they were.
    assert np.allclose(got[5:7], 0.1) and np.allclose(got[2:5], 0.0)
    assert np.allclose(got[0:2], 0.3) and np.allclose(got[7], 1.0)
    assert share == 0.4
    # Under the budget, nothing moves; a face with no face id (-1) never does.
    same, _ = tone_budget(got, shown, dist, faces, near_m=2.0, steps=steps, most=0.4)
    assert np.array_equal(same, got)
    faces[2:5] = -1
    kept, _ = tone_budget(out, shown, dist, faces, near_m=2.0, steps=steps, most=0.4)
    assert np.allclose(kept[2:5], 0.1)
    assert len(TONE_STEPS) > 3
    # A face whose going white would leave too little grey is passed over (the next one goes instead).
    faces[2:5] = 2
    out[5:7] = 0.1
    passed, share = tone_budget(out, shown, dist, faces, near_m=2.0, steps=steps, most=0.4, least=0.35)
    assert np.allclose(passed[5:7], 0.0) and np.allclose(passed[2:5], 0.1) and share == 0.5


def test_small_holes_in_a_crown_showing_what_is_behind_it_are_of_the_crown():
    from name_blockout.finish import leaf_gaps

    leaves = np.zeros((60, 60), dtype=bool)
    leaves[10:50, 10:50] = True
    leaves[28:31, 28:31] = False  # a hole 3 px across
    leaves[10:50, 40:42] = False  # a slit 2 px wide
    distance = np.full((60, 60), 5.0)
    distance[~leaves] = 30.0
    distance[20:23, 40:42] = 2.0  # a twig in front, in the slit
    gaps = leaf_gaps(leaves, distance, px_per_mm=2.0, close_mm=1.0)
    assert gaps[28:31, 28:31].all() and gaps[30:40, 40:42].all()
    assert not gaps[20:23, 40:42].any()  # nearer than the leaves: not behind them
    assert not gaps[:8].any() and not gaps[52:].any()  # round the crown, not in it


def test_a_crown_s_wider_holes_the_leaf_cards_leave_are_of_it_too():
    from name_blockout.finish import LEAF_CLOSE_MM, LEAF_HOLE_MM, leaf_gaps

    # 10 px to the mm: a crown 40 mm across with a hole 3 × 4.5 mm (r28 3780) and a notch 4 mm wide and 1.5 mm deep in its top.
    leaves = np.zeros((600, 600), dtype=bool)
    leaves[100:500, 100:500] = True
    leaves[250:295, 250:280] = False
    leaves[100:115, 300:340] = False
    distance = np.full(leaves.shape, 5.0)
    distance[~leaves] = 30.0
    small = leaf_gaps(leaves, distance, px_per_mm=10.0, close_mm=LEAF_CLOSE_MM)
    wide = leaf_gaps(leaves, distance, px_per_mm=10.0, close_mm=LEAF_HOLE_MM)
    assert not small[250:295, 250:280].any() and wide[250:295, 250:280].all()
    assert wide[105:115, 305:335].all()
    # Not past the crown's edge.
    assert not wide[:95].any() and not wide[:, 505:].any()


def test_a_shadow_is_a_tone_over_its_face_lit_after_every_lightening():
    steps = (0.0, 0.1, 0.3, 0.5, 1.0)
    out = np.zeros((4, 6), dtype=np.float32)
    out[:, :3] = 0.1  # a face lit at 10 %, its shadow brought back to 10 % by a budget
    keys = np.zeros((4, 6), dtype=np.int64)
    keys[:, 3:] = 1  # a sofa's side, all in shade, of the same thing as a lit top
    keys[0, 3:] = 2
    things = np.where(keys == 0, 0, 1)
    out[0, 3:] = 0.3  # the top, lit at 30 %
    out[1:, 3:] = 0.3
    shadow = np.zeros((4, 6), dtype=bool)
    shadow[2:, :3] = True
    shadow[1:, 3:] = True
    where = np.ones((4, 6), dtype=bool)
    got = F.shade_after(out, shadow, where, keys, things, steps)
    assert np.allclose(got[2:, :3], 0.3)  # its own face lit is 10 %
    assert np.allclose(got[:2, :3], 0.1)
    assert np.allclose(got[1:, 3:], 0.5)  # its thing's lit top is 30 %
    # A shadow on a white face is the lightest grey; one on a face with no lit part of its own or its thing's too,
    # on the paper, but not in a room (paper False).
    lone = np.zeros((2, 2), dtype=np.float32)
    dark = np.ones((2, 2), dtype=bool)
    ids = np.zeros((2, 2), dtype=np.int64)
    few = np.zeros((2, 2), dtype=bool)
    few[0, 0] = True
    assert np.allclose(F.shade_after(lone, few, dark, ids, ids, steps), [[0.1, 0.0], [0.0, 0.0]])
    assert np.allclose(F.shade_after(lone, dark, dark, ids, ids, steps), lone)  # all shadow: SHADOW_APART_MOST
    half = np.zeros((2, 2), dtype=bool)
    half[0] = True
    other = np.array([[1, 1], [2, 2]])
    assert np.allclose(F.shade_after(lone, half, dark, other, other, steps)[0], 0.1)
    assert np.allclose(F.shade_after(lone, half, dark, other, other, steps, paper=False)[0], 0.0)


def test_one_table_gives_a_face_lit_its_material_and_its_shade_a_step_over():
    base = np.array([0, 1, 2, 3, 4, 0, 1, 2, 3, 4])
    shade = np.array([False] * 5 + [True] * 5)
    got = F.value_steps(base, shade, 5)
    # Lit: its material's tone, a pale upright paint the paper; black black.
    assert got[:5].tolist() == [0, 0, 2, 3, 4]
    # In shade: a step over lit, never black from a grey.
    assert got[5:].tolist() == [1, 1, 3, 3, 4]
    # A pale floor or lawn lit keeps its tone.
    assert F.value_steps(base, shade, 5, upright=False)[:5].tolist() == [0, 1, 2, 3, 4]


def test_a_room_floor_in_one_grey_is_the_paper_beyond_its_cast_shadows():
    # A 200 × 200 floor in 10 % (its cast shadows already taken out of `floor`), a desk 20 px square in its middle:
    # over FLOOR_TONED_MOST of the picture grey, so all of it the paper; the desk's own tone stays. (r27: the grey
    # kept near the desk had a wavy, blurred edge.)
    out = np.full((200, 200), 0.1, dtype=np.float32)
    floor = np.ones((200, 200), dtype=bool)
    floor[90:110, 90:110] = False
    out[~floor] = 0.5
    shown = np.ones((200, 200), dtype=bool)
    got = F.floor_edges(out, floor, shown, steps=SCREEN)
    assert (got[floor] == 0.0).all()
    assert (got[~floor] == np.float32(0.5)).all()


def test_a_room_floor_mostly_paper_already_is_left_as_it_is():
    out = np.zeros((100, 100), dtype=np.float32)
    out[:20] = 0.1
    floor = np.ones((100, 100), dtype=bool)
    shown = np.ones((100, 100), dtype=bool)
    assert (F.floor_edges(out, floor, shown, steps=SCREEN) == out).all()


def test_a_dark_things_lit_faces_in_a_room_are_a_dense_tone():
    """r31 3786: a dark desk's front and shelf one sheet of ベタ, the darkest in the picture; its shade side stays."""
    from name_blockout.finish import lit_black

    keys = np.full((10, 10), -1, dtype=np.int64)
    keys[0:5, 0:5] = 1  # the desk's lit front
    keys[5:10, 0:5] = 2  # its side in the shade
    own_black = keys >= 0
    shade = np.zeros((10, 10), dtype=bool)
    shade[5:10, 0:5] = True
    shade[0:2, 0:5] = True  # a strip of shade over the front: still mostly lit
    got = lit_black(own_black, shade, keys)
    assert got[0:5, 0:5].all() and not got[5:10].any()
    assert not lit_black(np.zeros((10, 10), dtype=bool), shade, keys).any()


def test_a_rooms_big_faces_are_its_walls_floor_and_ceiling():
    from name_blockout.finish import big_faces

    keys = np.zeros((10, 10), dtype=np.int64)
    keys[0, 0] = 5  # a small thing's face
    got = big_faces(keys, np.ones((10, 10), dtype=bool))
    assert got[5, 5] and not got[0, 0]


def test_a_windows_view_is_white_with_slanting_streaks():
    view = np.zeros((400, 600), dtype=bool)
    view[50:350, 100:500] = True
    streaks = F.window_streaks(view, 4.0)
    share = streaks[view].mean()
    # A band of 3 mm and a hairline of 0.8 mm every 45 mm: under a tenth of the glass.
    assert 0.04 < share < 0.12
    assert not streaks[~view].any()
    # They slant: a band's pixels in one row are not in the same columns a hundred rows down.
    assert (streaks[100] != streaks[200]).any()


def test_a_crowns_light_side_is_its_top_not_a_mottle():
    """r36 r37: leaves a camouflage of round blots, the light's side unreadable. A clump lit on its top, shaded under."""
    h, w = 120, 60
    massed = np.zeros((h, w), dtype=bool)
    massed[20:100, 5:55] = True
    rng = np.random.default_rng(1)
    facing = massed & (rng.random((h, w)) < 0.5)  # the cards' light: a scatter, no side to it
    lit = F.leaf_light(facing, massed, 4.0)
    top, bottom = lit[20:32, 10:50].mean(), lit[60:100, 10:50].mean()
    assert top > 0.8 and bottom < 0.1
    # A side the light reaches (most of its leaves lit) stays lit all down.
    sunny = massed.copy()
    sunny[:, 30:] = facing[:, 30:]
    lit = F.leaf_light(sunny, massed, 4.0)
    assert lit[60:100, 8:22].mean() > 0.9
    assert not lit[~massed].any()


def test_a_trial_outline_rings_the_crown_its_leaves_make_not_each_leaf():
    """2026-12-08 trial (touch naturalOutline): one line just inside the edge of the crown a model's own leaves
    make; none round a leaf alone, a stray tuft under 1.5 mm square or a gap between the leaves."""
    px = 12.0  # 300 dpi
    rng = np.random.default_rng(3)
    yy, xx = np.mgrid[0:300, 0:400]
    disc = (yy - 150) ** 2 + (xx - 150) ** 2 < 100**2
    own = disc & (rng.random((300, 400)) < 0.7)  # leaves with gaps between them
    own[140:148, 140:148] = False  # a gap in the crown, 0.7 mm
    own[40:48, 340:348] = True  # a stray tuft, 0.7 mm
    edge = F.leaf_outline(own, px, 2)
    assert edge.any()
    r = np.hypot(yy - 150, xx - 150)
    assert r[edge].min() > 90 and r[edge].max() < 104  # the crown's rim alone
    assert not edge[30:60, 330:360].any()  # no ring round the stray tuft
    # A closed ring: every direction from the crown's middle meets it, two pixels deep.
    turn = np.round(np.degrees(np.arctan2(yy - 150, xx - 150)) / 5)
    assert len(np.unique(turn[edge])) == len(np.unique(turn))
    assert 1.5 < edge.sum() / (2 * np.pi * 97) < 3.5
    assert not F.leaf_outline(np.zeros((20, 20), dtype=bool), px, 2).any()


def test_soft_is_a_gaussian_that_keeps_the_sum_and_the_edge():
    a = np.zeros((41, 41))
    a[20, 20] = 1.0
    out = F.soft(a, 3.0)
    assert abs(out.sum() - 1.0) < 1e-3 and out[20, 20] == out.max()
    assert abs(out[20, 23] / out[20, 20] - np.exp(-0.5)) < 1e-3  # one sigma off
    assert np.allclose(F.soft(np.ones((9, 9)), 2.0), 1.0, atol=1e-5)

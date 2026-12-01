# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np

from name_blockout import finish as F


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

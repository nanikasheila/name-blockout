"""Tufts of leaves over a crown's tones: where they stand and what they cover (synthetic passes only)."""

import numpy as np

from name_blockout.leafmarks import SMALLEST_MM, TUFT_MM, draw, tufts

PX_PER_MM = 300 / 25.4


def _crown(distance_m: float = 30.0, radius_m: float = 2.5, size: int = 400):
    """A ball of leaves seen from `distance_m`: the passes a picture of it would give (a pixel shows 1.5 cm at
    30 m)."""
    per_m = distance_m * 0.0005
    yy, xx = np.mgrid[0:size, 0:size]
    u, v = (xx - size / 2) * per_m, (size / 2 - yy) * per_m
    leaf = np.hypot(u, v) < radius_m
    toward = np.sqrt(np.maximum(radius_m**2 - u**2 - v**2, 0.0))
    place = np.stack([u, distance_m - toward, v + 4.0], axis=-1)
    distance = np.where(leaf, distance_m - toward, 0.0)
    return leaf, place, distance, np.full(leaf.shape, per_m)


def test_tufts_stand_at_fixed_spots_a_few_millimetres_wide():
    leaf, place, distance, per = _crown()
    found = tufts(leaf, place, distance, per, PX_PER_MM)
    assert len(found) > 30
    assert found == tufts(leaf, place, distance, per, PX_PER_MM)  # the same passes, the same tufts
    assert len({t["cell"] for t in found}) == len(found)  # one a cell
    assert all(leaf[t["px"][1], t["px"][0]] for t in found)
    # About TUFT_MM wide on the paper, the far ones first.
    wide = [2 * t["radiusPx"] / PX_PER_MM for t in found]
    assert max(abs(w - TUFT_MM) for w in wide) < 0.3, (min(wide), max(wide))
    assert [t["distanceM"] for t in found] == sorted((t["distanceM"] for t in found), reverse=True)
    # The same tree from three times as far: its tufts as wide on the paper, so fewer of them, at the spots of a
    # grid twice as wide.
    leaf2, place2, distance2, per2 = _crown(distance_m=90.0, size=200)
    far = tufts(leaf2, place2, distance2, per2, PX_PER_MM)
    assert 0 < len(far) < len(found)
    assert {t["cell"][0] for t in found} == {0} and {t["cell"][0] for t in far} == {1}


def test_far_off_a_tuft_is_too_small_to_draw():
    leaf, place, distance, per = _crown(distance_m=600.0, radius_m=40.0)
    # (A tuft is 1.6 m at the most: under SMALLEST_MM where a pixel shows 30 cm.)
    assert 1.6 / 0.3 / PX_PER_MM < SMALLEST_MM
    assert tufts(leaf, place, distance, per, PX_PER_MM) == []


def test_a_tuft_reaches_over_the_sky_and_not_over_a_nearer_thing():
    leaf, place, distance, per = _crown()
    found = tufts(leaf, place, distance, per, PX_PER_MM)
    # A roof before the crown's left half, 5 m nearer.
    distance = distance.copy()
    distance[:, :150] = 24.0
    values = [0.0 if i % 2 else 0.3 for i in range(len(found))]
    cover, density = draw(found, values, distance)
    assert cover.any() and not cover[:, :150].any()
    assert (cover & ~leaf).sum() > 50  # past the crown's rim, over the sky
    assert 0.2 < cover[leaf & (distance > 24.5)].mean() < 0.95  # leaves, and the tones between them
    assert {round(float(v), 2) for v in density[cover]} == {0.0, 0.3}
    # A tuft that is not drawn covers nothing.
    none, _ = draw(found, [None] * len(found), distance)
    assert not none.any()


def test_a_light_tuft_is_a_shade_past_its_crowns_rim():
    leaf, place, distance, per = _crown()
    found = tufts(leaf, place, distance, per, PX_PER_MM)
    cover, density = draw(found, [0.0] * len(found), distance, leaf, 0.3)
    past = cover & ~leaf
    assert past.sum() > 50 and {round(float(v), 2) for v in density[past]} == {0.3}
    assert {round(float(v), 2) for v in density[cover & leaf]} == {0.0}
    # A tuft denser than that keeps its tone past the rim.
    cover, density = draw(found, [0.7] * len(found), distance, leaf, 0.3)
    assert {round(float(v), 2) for v in density[cover]} == {0.7}

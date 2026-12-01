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

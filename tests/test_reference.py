# SPDX-License-Identifier: GPL-3.0-or-later
"""The fixed reference pictures' numbers (NBW4.7), on made-up pictures."""

import numpy as np

from name_blockout import reference


def _picture(black_rows: int = 30) -> np.ndarray:
    lum = np.ones((90, 90))
    lum[:black_rows, :30] = 0.0  # black in the top-left cell
    lum[60:, 60:] = 0.5  # tone in the bottom-right
    return lum


def test_the_same_picture_has_not_moved():
    assert reference.moved(reference.numbers(_picture()), reference.numbers(_picture())) == []


def test_a_cell_that_lost_its_black_is_named_with_from_and_to():
    was, now = reference.numbers(_picture()), reference.numbers(_picture(black_rows=15))
    changes = reference.moved(now, was)
    assert {"where": "上段・左", "measure": "dark", "from": 1.0, "to": 0.5} in changes
    # The largest first; the whole picture's black moved too (1/9 to 1/18).
    assert abs(changes[0]["to"] - changes[0]["from"]) == 0.5
    assert any(m["where"] == "全体" and m["measure"] == "dark" for m in changes)
    assert "上段・左の黒 100.0% → 50.0%" in reference.words("panel1", changes)


def test_a_share_inside_the_allowance_is_the_same_picture():
    was = reference.numbers(_picture())
    now = reference.numbers(_picture())
    now["grid"]["tone"][2][2] -= reference.CELL_MOVES * 0.9
    now["dark"] += reference.WHOLE_MOVES * 0.9
    assert reference.moved(now, was) == []

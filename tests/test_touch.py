# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np

from name_blockout import touch as T
from name_blockout.lines import W_MAX_MM, W_MIN_MM, widths


def test_touch_in_numbers_with_defaults():
    t, assumed = T.touch_of(None)
    assert (t["lines"], t["toneStep"], t["shade"], t["lineWeight"]) == ("normal", 5, "both", 1.0) and assumed == []
    t, assumed = T.touch_of({"touch": {"lines": "bold", "shade": "hatch", "hatchMm": 9}})
    assert t["lineWeight"] == 1.4 and t["shade"] == "hatch" and t["hatchMm"] == 2.0
    paths = [a["path"] for a in assumed]
    assert "look.touch.toneStep" in paths and "look.touch.lines" not in paths
    # The work's touch, the panel's over it item by item.
    t, _ = T.touch_of({"touch": {"lines": "fine"}}, {"touch": {"lines": "bold", "shade": "both"}})
    assert (t["lines"], t["shade"]) == ("fine", "both")
    # A word the tool does not know is taken as the default.
    t = T.touch_of({"touch": {"lines": "thick", "toneStep": 7}})[0]
    assert (t["lines"], t["toneStep"]) == ("normal", 5)
    # Whether the author set the hatching's slant (if not, it runs the way the shadows fall).
    assert not T.touch_of(None)[0]["hatchGiven"] and T.touch_of({"touch": {"hatchDeg": 30}})[0]["hatchGiven"]


def test_steps_and_weight():
    assert T.tone_steps(10) == tuple(round(i / 10, 2) for i in range(11)) and len(T.tone_steps(5)) == 21
    depth = np.array([1.0, 0.0001], dtype=np.float32)
    # The deepest line grows with the weight; the finest pen stays the finest.
    assert abs(widths(depth, 1.0, 1.4)[0] - 1.4 * W_MAX_MM) < 1e-6 and widths(depth, 1.0, 0.7)[0] >= W_MIN_MM


def test_hatching_is_parallel_strokes_of_the_finest_pen():
    px_per_mm = 300 / 25.4
    ink = T.hatching((200, 200), px_per_mm, 45.0, 0.6)
    # Its share of the paper: the pen's width (at least HATCH_LEAST_PX: no 1 px strokes) over the pitch.
    assert abs(float(ink.mean()) - max(W_MIN_MM, T.HATCH_LEAST_PX / px_per_mm) / 0.6) < 0.03
    # Rising to the right at 45°: a stroke through a pixel runs on one up and one to the right.
    y, x = np.argwhere(ink > 0.99)[50]
    assert ink[y - 1, x + 1] > 0.99 and ink[y + 1, x - 1] > 0.99
    # Level strokes at 0°: a row is all ink or all paper (near enough).
    flat = T.hatching((60, 60), px_per_mm, 0.0, 0.6)
    assert (flat.std(axis=1) < 1e-5).all() and flat[:, 0].max() > 0.99


def test_a_background_is_toned_in_a_few_screen_tones():
    t = T.touch_of(None)[0]
    assert t["tones"] == "screen" and T.tones_of(t) == T.SCREEN_TONES
    steps = T.touch_of({"touch": {"tones": "steps", "toneStep": 10}})[0]
    assert T.tones_of(steps) == T.tone_steps(10)
    assert T.touch_of({"touch": {"tones": "dots"}})[0]["tones"] == "screen"


def test_screen_dots_ink_their_density():
    # A screen tone's dots cover as much of the paper as the tone's density, white and black left as they are.
    for d in (0.0, 0.1, 0.3, 0.5, 1.0):
        ink = T.screen_dots(np.full((240, 240), d, dtype=np.float32), 300, 60)
        assert abs(float(ink.mean()) - d) < 0.02
        assert set(np.unique(ink).tolist()) <= {0.0, 1.0}
    # 10 %: dots apart (most of a cell white), not a flat grey.
    ink = T.screen_dots(np.full((100, 100), 0.1, dtype=np.float32), 300, 60)
    assert 0.05 < float(ink.mean()) < 0.15
    assert T.touch_of(None)[0]["dotsLpi"] == 60 and T.touch_of({"touch": {"dotsLpi": 33}})[0]["dotsLpi"] == 60


def test_hatching_keeps_clear_of_the_screen_s_dots():
    # 60 lpi dots are 0.42 mm apart at 45°: a 0.6 mm hatching at 40° would beat with them.
    deg, pitch = T.hatch_over_dots(40.0, 0.6, 300, 60)
    assert pitch >= T.HATCH_DOTS_PITCH * 25.4 / 60 - 1e-9
    off = (deg - T.DOTS_DEG) % 45.0
    assert T.HATCH_DOTS_OFF_DEG - 1e-9 <= off <= 45.0 - T.HATCH_DOTS_OFF_DEG + 1e-9
    # What the author set stays, and flat greys (no dots) change nothing.
    assert T.hatch_over_dots(40.0, 0.6, 300, 60, deg_given=True, pitch_given=True) == (40.0, 0.6)
    assert T.hatch_over_dots(40.0, 0.6, 300, 0) == (40.0, 0.6)
    t, _ = T.touch_of({"touch": {"hatchMm": 0.8}})
    assert t["hatchMmGiven"] and not t["hatchGiven"]


def test_trials_are_off_unless_turned_on_and_never_assumed():
    """r37: trials to see whether a criterion holds the score down (touch.TRIALS), not the author's touch."""
    from name_blockout.touch import TRIALS, touch_of

    out, assumed = touch_of({"touch": {"lines": "bold"}})
    assert all(out[k] is False for k in TRIALS)
    assert not any(a["path"].split(".")[-1] in TRIALS for a in assumed)
    out, _ = touch_of(None, {"touch": {"naturalOutline": True, "floorTone": True, "leafOwn": True}})
    assert out["naturalOutline"] and out["floorTone"] and out["leafOwn"]

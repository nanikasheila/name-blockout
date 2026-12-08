# SPDX-License-Identifier: GPL-3.0-or-later
"""The light from words: the sun where it is at that time and place, the weather, and the side it lights."""

import math

import numpy as np
import pytest

from name_blockout.look import (
    day_of_year,
    heading_azimuth,
    key_of,
    lighting,
    norths_for_key,
    solar_hour,
    sun_at,
    sunrise_sunset,
    world_direction,
)
from name_blockout.materials import LIBRARY, assign, guess
from name_blockout.requirement import effective, get_path, set_path

TOKYO = 35.68


def test_sun_at_the_equinox():
    day = day_of_year("03-21")
    az, el = sun_at(TOKYO, day, 12.0)
    assert az == pytest.approx(180.0, abs=0.5) and el == pytest.approx(90 - TOKYO, abs=1.0)
    rise, set_ = sunrise_sunset(TOKYO, day)
    assert rise == pytest.approx(6.0, abs=0.1) and set_ == pytest.approx(18.0, abs=0.1)
    az, el = sun_at(TOKYO, day, rise + 2)
    assert 90 < az < 130 and 15 < el < 30  # east-south-east, low


def test_seasons_and_words():
    summer, winter = day_of_year("2026-06-21"), day_of_year("12-22")
    assert sun_at(TOKYO, summer, 12)[1] > 75 and sun_at(TOKYO, winter, 12)[1] < 32
    assert solar_hour("noon", TOKYO, summer) == 12.0
    assert solar_hour("night", TOKYO, summer) is None
    evening = solar_hour("evening", TOKYO, winter)
    assert 0 < sun_at(TOKYO, winter, evening)[1] < 12
    assert sun_at(TOKYO, winter, solar_hour("dusk", TOKYO, winter))[1] < 0


def test_world_direction_and_sides():
    # North +Y: the sun at azimuth 90 (east) is +X.
    assert world_direction(90, 0, "+Y") == pytest.approx((1, 0, 0), abs=1e-9)
    assert world_direction(180, 0, "+X") == pytest.approx((-1, 0, 0), abs=1e-9)
    assert world_direction(0, 90, "+Y")[2] == pytest.approx(1.0)
    # A camera looking north (heading 90 = +Y): the sun in the south lights what it sees from the front.
    assert heading_azimuth(90.0, "+Y") == pytest.approx(0.0)
    assert key_of(180.0, 90.0, "+Y") == "front"
    assert key_of(0.0, 90.0, "+Y") == "back"
    assert key_of(90.0, 90.0, "+Y") == "side-right"
    assert key_of(270.0, 90.0, "+Y") == "side-left"
    # The north that puts the sun (south) behind the subject.
    for north in norths_for_key("back", 90.0, 180.0)[:1]:
        assert key_of(180.0, 90.0, north) == "back"


def test_lighting_words_and_assumptions():
    light, assumed = lighting({"timeOfDay": "evening", "weather": "cloudy"}, 0.0)
    assert light["sun"]["strength"] > 0 and light["sun"]["angleDeg"] > 1
    assert {a["path"] for a in assumed} == {"look.location", "look.date", "look.north"}
    d = light["sun"]["direction"]
    assert math.hypot(*d) == pytest.approx(1.0, abs=1e-5)
    light, _ = lighting({"timeOfDay": "noon", "weather": "overcast"}, 0.0)
    assert light["sun"]["strength"] == 0.0
    light, _ = lighting({"timeOfDay": "night"}, 0.0)
    assert light["sun"] is None and light["sky"]["strength"] < 0.1
    # No time: the light where the author says, relative to the camera.
    light, _ = lighting({"light": {"key": "back"}}, 30.0)
    assert light["sun"]["side"] == "back" and key_of(light["sun"]["azimuthDeg"], 30.0, "+Y") == "back"


def test_materials_assigned_and_guessed():
    shot = {
        "objects": [{"id": "a", "label": "倉庫"}, {"id": "b", "label": "黒いバン"}, {"id": "c", "label": "なにか"}],
        "look": {"materials": [{"target": "a", "material": "コンクリート"}]},
    }
    mats, assumed = assign(shot)
    assert mats["a"]["name"] == "コンクリート" and mats["b"]["beta"] and mats["c"]["name"] == "白壁"
    assert mats["ground"]["name"] == "白地"
    assert {a["path"] for a in assumed} == {"look.materials/b", "look.materials/c", "look.materials/ground"}
    assert guess("給水塔の上") == "コンクリート" and guess("???") is None
    assert all(0 <= m.tone <= m.shadowTone <= 1 for m in LIBRARY.values())


def test_answers_reach_lists():
    shot = {"objects": [{"id": "a", "label": "倉庫"}], "far": [{"kind": "panorama"}], "look": {}}
    assert set_path(shot, "look.materials/a", "木") and shot["look"]["materials"] == [{"target": "a", "material": "木"}]
    assert get_path(shot, "look.materials/a") == "木"
    assert set_path(shot, "look.materials/a", "金属") and shot["look"]["materials"] == [{"target": "a", "material": "金属"}]
    assert set_path(shot, "far/0/asset", "曇り空") and shot["far"][0]["asset"] == "曇り空"
    out, replaced = effective({"objects": shot["objects"]}, {"look.materials/a": "木", "look.north": "+X"})
    assert out["look"] == {"materials": [{"target": "a", "material": "木"}], "north": "+X"} and replaced == []


def test_indoors_the_light_is_the_room_s():
    from name_blockout.look import setting_of

    shot = {"objects": [{"id": "o1", "label": "ソファ"}], "look": {"timeOfDay": "evening"}}
    setting, assumed = setting_of(shot)
    assert setting == "indoor" and assumed["path"] == "look.setting" and "ソファ" in assumed["note"]
    light, notes = lighting(shot["look"], 90.0, setting)
    assert light["setting"] == "indoor" and light["sun"]["side"] == "interior" and light["sun"]["strength"] > 0
    # (Soft, but not so soft that a chair's shadow on the floor is a blob: r12.)
    assert light["sun"]["elevationDeg"] == 80.0 and 5 < light["sun"]["angleDeg"] <= 12
    assert [n["path"] for n in notes] == ["look.weather", "look.light.key"]
    # Through a window: low, from the left of the view; none at night.
    window, _ = lighting({"timeOfDay": "noon", "light": {"key": "window"}}, 90.0, "indoor")
    assert window["sun"]["elevationDeg"] == 20.0 and window["sun"]["side"] == "window"
    assert window["sun"]["direction"][0] < -0.9  # looking along +Y, the light comes from the left (−X)
    night, _ = lighting({"timeOfDay": "night", "light": {"key": "window"}}, 90.0, "indoor")
    assert night["sun"]["strength"] == 0.0 and night["sky"]["strength"] == 0.0
    # Said outdoors, it stays outdoors.
    assert setting_of({"objects": [{"id": "o1", "label": "ソファ"}], "look": {"setting": "outdoor"}}) == ("outdoor", None)
    floor, _ = assign(shot, "indoor")
    assert floor["ground"]["name"] == "白地" and floor["o1"]["name"] == "布"


def test_glass_is_dark_from_outside_by_day_and_light_from_inside():
    from name_blockout.materials import seen

    glass, wall = LIBRARY["ガラス"].as_dict(), LIBRARY["白壁"].as_dict()
    outside = seen(glass, "outdoor", "afternoon")
    # A dark tone (well over the library's 0.3 in the light), darker in the shade, never a solid black: the bars show.
    assert 0.45 <= outside["tone"] < outside["shadowTone"] <= 0.65
    inside = seen(glass, "indoor", "noon")
    assert inside["shadowTone"] <= 0.2
    assert seen(glass, "outdoor", "night") == glass and seen(wall, "outdoor", "afternoon") == wall
    assert glass == LIBRARY["ガラス"].as_dict()  # the library's own entry is not changed


def test_wood_in_a_room_is_light_and_a_screen_tone_deeper_in_the_lamps_shade():
    from name_blockout.finish import lamp_shade
    from name_blockout.materials import seen
    from name_blockout.touch import SCREEN_TONES

    wood, board = LIBRARY["木"].as_dict(), LIBRARY["黒い塗装"].as_dict()
    inside = seen(wood, "indoor", "noon")
    assert seen(wood, "outdoor", "noon") == wood  # a fence outdoors as before
    shaded = lamp_shade(np.array([inside["tone"], 0.68], dtype=np.float32), SCREEN_TONES, screen=True)
    # The chair's back out of the lamps' light 30 %, a painted blackboard 50 %: told apart (r16: both 50 %).
    assert shaded[0] == pytest.approx(0.3) and shaded[1] == pytest.approx(0.5)
    assert seen(board, "indoor", "noon") == board


def test_a_ground_keeps_what_it_is_made_of_and_a_cast_shadow_is_deeper_under_a_clear_sky():
    from name_blockout.materials import CAST_DEEPER, GROUND_AS, cast_deeper, guess_part

    # A lot's lawn, paving and road by the names of its materials; each with a tone of its own, a lawn's and a
    # road's well over paving's.
    assert [GROUND_AS.get(guess_part("site_ground", n)) for n in ("grass", "pave", "asphalt", "plaster")] == [
        "芝",
        "敷石",
        "アスファルト",
        None,
    ]
    assert LIBRARY["敷石"].tone < LIBRARY["芝"].tone < LIBRARY["アスファルト"].tone and LIBRARY["白線"].tone == 0.0
    # In screen tones a lawn in the sun is the lightest grey, a step under its own shadow and two under a road: a
    # building's shadow on it shows (2026-12-09: at the road's neighbouring tone the shadow sank into the lawn).
    from name_blockout.finish import to_steps
    from name_blockout.touch import SCREEN_TONES

    lawn, shade, road = (
        int(to_steps(np.array([v], dtype=np.float32), SCREEN_TONES)[0])
        for v in (LIBRARY["芝"].tone, LIBRARY["芝"].shadowTone, LIBRARY["アスファルト"].tone)
    )
    assert (lawn, road) == (1, 3) and lawn < shade
    # A classroom's blackboard is its ベタ, whatever grey it was modelled in.
    assert {guess_part("cl_room", n) for n in ("blackboard", "chalkboard_frame", "黒板")} == {"黒い塗装"}
    assert LIBRARY["黒い塗装"].beta
    # A screen that is off, a television, a monitor: black glass; a screen that is on stays as its words say.
    assert {guess_part(n, "") for n in ("screen2_off", "tv", "monitor.001", "television")} == {"黒い塗装"}
    assert guess_part("screen2_on", "") != "黒い塗装" and guess_part("tv_stand", "") != "黒い塗装"
    # Under a clear sky outdoors a cast shadow is denser than a thing's own shade; not indoors, nor with no sun.
    sun = {"strength": 4.0, "direction": [0, -0.7, 0.7]}
    assert cast_deeper({"setting": "outdoor", "weather": "clear", "sun": sun}) == CAST_DEEPER > 0.2
    assert cast_deeper({"setting": "indoor", "weather": "clear", "sun": sun}) == 0.0
    assert cast_deeper({"setting": "outdoor", "weather": "overcast", "sun": {**sun, "strength": 0.0}}) == 0.0
    assert cast_deeper({"setting": "outdoor", "weather": "clear", "sun": None}) == 0.0


def test_glass_mirrors_what_is_before_it_by_day_from_outside_only():
    from name_blockout.materials import GLASS_MIRROR, GLASS_MIRROR_BASE, mirrors

    glass, wall = LIBRARY["ガラス"].as_dict(), LIBRARY["白壁"].as_dict()
    assert mirrors(glass, "outdoor", "afternoon") and mirrors(glass, None, None)
    assert not mirrors(glass, "indoor", "noon") and not mirrors(glass, "outdoor", "night")
    assert not mirrors(wall, "outdoor", "afternoon") and not mirrors({**glass, "beta": True}, "outdoor", "noon")
    # A dark pane giving back a share of what it mirrors: the sky's white comes out a middle tone, never white.
    assert GLASS_MIRROR_BASE > 0.8 and 0.3 <= GLASS_MIRROR <= 0.5

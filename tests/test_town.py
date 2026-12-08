# SPDX-License-Identifier: GPL-3.0-or-later
"""What lies round a place: a town from a seed, anchored to the world, and only beyond the place."""

import copy
import json
import math
from pathlib import Path

import pytest

from name_blockout.camera import fit_camera
from name_blockout.checks import check_shot
from name_blockout.far import NEAR_M
from name_blockout.instruction import read_instruction, schema_problems
from name_blockout.materials import NATURAL_MATERIALS, guess_part, natural_parts
from name_blockout.plan import build_plan
from name_blockout.requirement import effective
from name_blockout.top import build_top, to_svg, top_words
from name_blockout.town import (
    BLOCK_DEEP_M,
    LOT_MAX_M,
    OUTLINE_CLEAR_M,
    REACH_M,
    STREET_M,
    WALL_THICK_M,
    WIRE_REACH_M,
    beyond,
    off_outline,
    outline,
    place_reach,
    rect,
    seen_reach,
    through_outline,
    town,
    town_words,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "develop" / "指示.json"


def looking_down(position=(-20.0, -22.0, 15.0), **around):
    """The develop example's shot, looked down on from a roof's height (the horizon above the panel)."""
    data = copy.deepcopy(read_instruction(EXAMPLE))
    shot = data["shots"][0]
    shot["frame"] = {"boxMm": [17, 17, 110, 77], "dpi": 150, "shapeMm": [[20, 20], [107, 20], [107, 74], [20, 74]]}
    shot["ruler"] = {"points": 2, "horizonMm": [[20, -23], [107, -23]], "vanishingMm": [[150, -23], [-40, -23]]}
    shot["camera"] = {"heightM": position[2], "positionM": list(position), "lensMm": 37}
    shot["figures"] = []
    if around:
        shot["surroundings"] = around
    return data, shot


def test_looking_down_the_picture_ends_on_the_ground():
    _, shot = looking_down()
    assert 30 < seen_reach(fit_camera(shot)) < REACH_M
    level = read_instruction(EXAMPLE)["shots"][0]
    assert seen_reach(fit_camera(level)) == REACH_M  # the horizon is in the picture


def test_the_same_seed_is_the_same_town_and_another_seed_another():
    _, shot = looking_down()
    camera = fit_camera(shot)
    a, b, c = town(camera, {"seed": 4}), town(camera, {"seed": 4}), town(camera, {"seed": 5})
    assert a == b and json.dumps(a, ensure_ascii=False)
    assert [h["centreM"] for h in a["houses"]] != [h["centreM"] for h in c["houses"]]
    assert len(a["houses"]) > 5 and a["poles"] and a["trees"]
    # None in the near band: what stands near is the author's to draw.
    at = camera.position[:2]
    assert min(math.hypot(x - at[0], y - at[1]) for h in a["houses"] for x, y in rect(h)) > NEAR_M
    # Nearest first, all within reach and within what the picture looks toward.
    assert [h["distanceM"] for h in a["houses"]] == sorted(h["distanceM"] for h in a["houses"])
    assert a["houses"][-1]["distanceM"] <= a["reachM"]


def test_the_town_stays_where_it_is_when_the_camera_moves():
    """A house is the same house from another camera (the town is anchored to the world, not to the view)."""
    _, shot = looking_down()
    _, moved = looking_down(position=(-26.0, -18.0, 17.0))
    a = {h["id"]: h for h in town(fit_camera(shot), {"seed": 4})["houses"]}
    b = {h["id"]: h for h in town(fit_camera(moved), {"seed": 4})["houses"]}
    both = set(a) & set(b)
    assert len(both) > 5
    for ident in both:
        assert {k: v for k, v in a[ident].items() if k != "distanceM"} == {k: v for k, v in b[ident].items() if k != "distanceM"}


def test_houses_stand_on_their_plots_clear_of_each_other_and_of_the_streets():
    _, shot = looking_down()
    made = town(fit_camera(shot), {"seed": 4, "reachM": 150})
    boxes = [(min(x for x, _ in r), min(y for _, y in r), max(x for x, _ in r), max(y for _, y in r)) for r in map(rect, made["houses"])]
    for i, (ax0, ay0, ax1, ay1) in enumerate(boxes):
        for bx0, by0, bx1, by1 in boxes[i + 1 :]:
            assert ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0
        # A street runs along X every BLOCK_DEEP_M (its middle on the line): no house reaches into it.
        row = math.floor(ay0 / BLOCK_DEEP_M)
        assert ay0 >= row * BLOCK_DEEP_M + STREET_M / 2 and ay1 <= (row + 1) * BLOCK_DEEP_M - STREET_M / 2
    for house in made["houses"]:
        assert house["sizeM"][2] >= 3.0 and house["roof"] in ("gable", "hip", "flat") and house["front"] in ("-Y", "+Y")
        assert house["ridge"] in ("along", "across")


def test_the_town_is_a_japanese_residential_quarter():
    """What tells a reader the story is set in Japan: narrow streets walled on both sides, plots close together,
    hipped and gable roofs with a lower roof here and there, balconies, cars in their car spaces, flats with
    balconies, utility poles in the street's edge and the wires between them."""
    _, shot = looking_down()
    camera = fit_camera(shot)
    made = town(camera, {"seed": 4, "reachM": 200})
    assert STREET_M <= 6.0 and "日本の住宅街" in town_words(made)
    houses = [h for h in made["houses"] if h["kind"] == "house"]
    flats = [h for h in made["houses"] if h["kind"] == "flats"]
    assert {h["roof"] for h in houses} == {"gable", "hip", "flat"}
    assert sum(h["roof"] == "hip" for h in houses) > len(houses) / 4
    # A lower roof (下屋): the upper storey on a part of the ground floor, at its back.
    lower = [h for h in houses if h.get("upper")]
    assert len(lower) > len(houses) / 5
    assert all(h["floors"] == 2 and h["upper"]["sizeM"][0] < h["sizeM"][0] and h["upper"]["sizeM"][1] <= h["sizeM"][1] for h in lower)
    assert sum(bool(h.get("balcony")) for h in houses) > len(houses) / 3
    assert flats and all(f["roof"] == "flat" and f["floors"] >= 2 and f["units"] >= 2 for f in flats)
    # Houses stand close: next to their neighbours across a wall, a metre or two off.
    widths = sorted(h["sizeM"][0] for h in houses)
    assert 5.5 < widths[len(widths) // 2] < 10.0
    # Walls along the plots' boundaries (square to the streets), gateposts, hedges, cars nose to their street.
    assert len(made["walls"]) > len(made["houses"]) and made["posts"] and made["hedges"] and made["cars"]
    for wall in made["walls"] + made["hedges"]:
        (x0, y0), (x1, y1) = wall["fromM"], wall["toM"]
        assert (x0 == x1) != (y0 == y1) and 0.3 < wall["heightM"] < 2.0
    assert {c["front"] for c in made["cars"]} <= {"-Y", "+Y"} and {c["kind"] for c in made["cars"]} <= {
        "kei",
        "compact",
        "minivan",
        "sedan",
    }
    at = camera.position[:2]
    for item in made["posts"] + made["cars"] + made["trees"] + made["poles"]:
        assert math.hypot(item["centreM"][0] - at[0], item["centreM"][1] - at[1]) > NEAR_M
    # Poles stand in the street at its edge, before the walls; a wire hangs between two poles that are both there.
    lines = [st["atM"] for st in made["streets"] if st["axis"] == "X"]
    for pole in made["poles"]:
        off = min(abs(pole["centreM"][1] - line) for line in lines)
        assert STREET_M / 2 - 0.5 < off < STREET_M / 2
    ids = {p["id"] for p in made["poles"]}
    assert made["wires"] and all(set(w["poles"]) <= ids for w in made["wires"])
    for wire in made["wires"]:
        middle = [(wire["fromM"][i] + wire["toM"][i]) / 2 for i in (0, 1)]
        assert math.hypot(middle[0] - at[0], middle[1] - at[1]) <= WIRE_REACH_M
    # Without one of its poles a wire is gone; walls and cars among the place's things too.
    place = [(x, y) for x in (0.0, 40.0) for y in (0.0, 40.0)]
    kept = beyond(made, place, at)
    left = {p["id"] for p in kept["poles"]}
    assert len(kept["wires"]) < len(made["wires"]) and all(set(w["poles"]) <= left for w in kept["wires"])
    hull = outline(place)
    for wall in kept["walls"] + kept["hedges"]:
        assert off_outline(hull, *wall["fromM"]) > WALL_THICK_M and off_outline(hull, *wall["toM"]) > WALL_THICK_M
    for car in kept["cars"]:
        assert off_outline(hull, *car["centreM"][:2]) > WALL_THICK_M


def test_a_street_runs_where_the_place_s_road_does_and_along_either_axis():
    """`street`: one of the town's streets through a given line (the place's own road carried on), along X or Y."""
    _, shot = looking_down()
    camera = fit_camera(shot)
    plain = town(camera, {"seed": 4, "reachM": 150})
    moved = town(camera, {"seed": 4, "reachM": 150, "street": {"axis": "X", "atM": -18.5}})
    assert plain["street"] == {"axis": "X", "atM": 0.0, "widthM": STREET_M} and moved["street"] == {
        "axis": "X",
        "atM": -18.5,
        "widthM": STREET_M,
    }
    lines = [st["atM"] for st in moved["streets"] if st["axis"] == "X"]
    assert -18.5 in lines and all(abs((v + 18.5) / BLOCK_DEEP_M - round((v + 18.5) / BLOCK_DEEP_M)) < 1e-6 for v in lines)
    for house in moved["houses"]:
        ys = [y for _, y in rect(house)]
        assert all(not (min(ys) < line + STREET_M / 2 - 1e-6 and max(ys) > line - STREET_M / 2 + 1e-6) for line in lines)
    assert "y = -18.5 を 1 本が通る" in town_words(moved)
    # As wide as the place's road: the houses and the poles stand off it, and the next street is as much farther.
    wide = town(camera, {"seed": 4, "reachM": 150, "street": {"axis": "X", "atM": -18.5, "widthM": 8.2}})
    assert wide["streetM"] == 8.2 and "幅 8.2 m" in town_words(wide)
    lines = sorted(st["atM"] for st in wide["streets"] if st["axis"] == "X")
    assert -18.5 in lines and lines[1] - lines[0] == pytest.approx(BLOCK_DEEP_M + 8.2 - STREET_M)
    for house in wide["houses"]:
        ys = [y for _, y in rect(house)]
        assert all(not (min(ys) < line + 4.1 - 1e-6 and max(ys) > line - 4.1 + 1e-6) for line in lines)
    # The poles stand in its edge (a quarter metre in), not out in the roadway.
    assert wide["poles"] and all(3.6 < min(abs(p["centreM"][1] - line) for line in lines) < 4.1 for p in wide["poles"])
    # Along Y: the same town turned, its houses fronting ±X, their footprints deep along X.
    turned = town(camera, {"seed": 4, "reachM": 150, "street": {"axis": "Y", "atM": 10.0}})
    assert turned["houses"] and {h["front"] for h in turned["houses"]} <= {"-X", "+X"}
    lines = [st["atM"] for st in turned["streets"] if st["axis"] == "Y"]
    assert 10.0 in lines
    for house in turned["houses"]:
        xs = [x for x, _ in rect(house)]
        assert max(xs) - min(xs) == pytest.approx(house["sizeM"][1])  # its depth lies along X
        assert all(not (min(xs) < line + STREET_M / 2 - 1e-6 and max(xs) > line - STREET_M / 2 + 1e-6) for line in lines)
    # The cross streets too are clear of houses.
    for made in (moved, turned):
        main = made["street"]["axis"]
        for st in made["streets"]:
            if st["axis"] == main:
                continue
            for house in made["houses"]:
                r = rect(house)
                along = [q[0] if main == "X" else q[1] for q in r]
                across = [q[1] if main == "X" else q[0] for q in r]
                inside_row = min(across) > st["fromM"] and max(across) < st["toM"]
                assert not (inside_row and min(along) < st["atM"] + STREET_M / 2 - 1e-6 and max(along) > st["atM"] - STREET_M / 2 + 1e-6)


def test_a_potted_plant_s_pot_is_not_a_natural_part():
    assert natural_parts(["concrete", "plant", "trunk"]) == [False, True, True]
    # A trunk and its bark are bark (no board's grain on a living tree), and bark is a plant's own.
    assert guess_part("trunk") == guess_part("tree_bark") == "樹皮" and "樹皮" in NATURAL_MATERIALS
    assert natural_parts(["leaf", "bark", "Material.001"]) == [True, True, True]
    assert natural_parts(["stone"]) == [True]  # a rock has no leaves: all of it is the natural thing
    assert natural_parts(["leaves", "metal"]) == [True, False]


def test_only_what_is_beyond_the_place_is_kept():
    _, shot = looking_down()
    camera = fit_camera(shot)
    origin = camera.position[:2]
    made = town(camera, {"seed": 4})
    place = [(x, y) for x in (-6.0, 0.0, 6.0) for y in (-2.0, 4.0, 10.0)]  # a house and its garden's things
    kept = beyond(made, place, origin)
    far = place_reach(place, origin)
    assert 0 < len(kept["houses"]) < len(made["houses"])
    assert kept["dropped"]["houses"] == len(made["houses"]) - len(kept["houses"])
    for house in kept["houses"]:
        for x, y in rect(house):
            a = int(math.floor(math.degrees(math.atan2(y - origin[1], x - origin[0])))) % 360
            if a in far:
                assert math.hypot(x - origin[0], y - origin[1]) > far[a] + STREET_M
    # Nor among the place's things: a yard behind a long wall is the place's, though it lies beyond the wall.
    wall = [(x, -14.0) for x in range(-60, 61, 5)]
    yard = beyond(made, place + wall, origin)
    hull = outline(place + wall)
    assert (-60.0, -14.0) in hull and (60.0, -14.0) in hull and (0.0, 4.0) not in hull
    assert off_outline(hull, 30.0, -5.0) < 0 < off_outline(hull, 30.0, 30.0)
    assert yard["houses"] and len(yard["houses"]) < len(kept["houses"])
    for item in (
        [q for h in yard["houses"] for q in rect(h)] + [t["centreM"] for t in yard["trees"]] + [p["centreM"] for p in yard["poles"]]
    ):
        assert off_outline(hull, item[0], item[1]) > OUTLINE_CLEAR_M
    assert off_outline([(0.0, 0.0), (10.0, 0.0)], 5.0, 3.0) == 3.0 and off_outline([], 1.0, 1.0) == math.inf
    # Nothing on the place's own ground either, however far it goes.
    lot = (-30.0, -30.0, 30.0, 30.0)
    off = beyond(made, place, origin, grounds=[lot])
    assert len(off["houses"]) <= len(kept["houses"])
    for item in [q for h in off["houses"] for q in rect(h)] + [t["centreM"] for t in off["trees"]] + [p["centreM"] for p in off["poles"]]:
        assert not (lot[0] < item[0] < lot[2] and lot[1] < item[1] < lot[3])
    # A ground out to the horizon is the land the place was modelled on, not its lot: the town stands on it.
    land = (-150.0, -150.0, 150.0, 150.0)
    assert max(land[2] - land[0], land[3] - land[1]) > LOT_MAX_M
    assert beyond(made, place, origin, grounds=[land])["houses"] == kept["houses"]
    assert "家" in town_words(kept) and "入りませんでした" in town_words({**kept, "houses": []})


def test_across_the_street_from_the_place_the_town_comes_near_and_a_plot_s_things_go_with_its_house():
    """Standing in the street before a place (a house and its wall on the street's far side), looking along the
    street: the plots on the street's near side are not behind the place from the camera, so their houses stand
    there as near as the near band lets them; beyond the place's own stretch of the far side the town carries on."""
    data, shot = looking_down()
    shot["ruler"] = {"points": 2, "horizonMm": [[20, 52], [107, 52]], "vanishingMm": [[70, 52], [-900, 52]]}
    shot["camera"] = {"heightM": 1.6, "positionM": [-40, -17.5, 1.6], "lensMm": 32}
    camera = fit_camera(shot)
    origin = camera.position[:2]
    made = town(camera, {"seed": 4, "street": {"axis": "X", "atM": -17.0}})
    # The place: north of the street (its wall along the street's edge, y −14.5), from x −30 to 60.
    place = [(x, y) for x in range(-30, 61, 5) for y in (-14.5, 0.0, 14.0)]
    hull = outline(place)
    assert through_outline(hull, origin, 0.0) == 0.0  # along the street: past the place
    assert through_outline(hull, origin, 20.0) > 90.0  # into the place and out at its far end
    assert through_outline(hull, (0.0, 0.0), 0.0) == pytest.approx(60.0)  # from inside it
    kept = beyond(made, place, origin)
    south = [h for h in kept["houses"] if h["centreM"][1] < -19.5]
    assert south and min(h["distanceM"] for h in south) < 45.0
    for house in kept["houses"]:
        assert all(off_outline(hull, x, y) > OUTLINE_CLEAR_M for x, y in rect(house))
    # Walls line the street's near side before those houses.
    assert any(w["fromM"][1] == w["toM"][1] and -19.7 < w["fromM"][1] < -19.4 for w in kept["walls"])
    # What stood on a dropped house's plot is gone with it; a car park's cars stand by themselves.
    there = {h["id"] for h in kept["houses"]}
    gone = {h["id"] for h in made["houses"]} - there
    assert gone
    for kind in ("walls", "hedges", "posts", "cars", "trees"):
        assert all(item["of"] is None or item["of"] in there for item in kept[kind]), kind
        assert any(item["of"] in gone for item in made[kind]), kind
    assert any(car["of"] is None for car in made["cars"])
    # The place's kerb runs along the street's near edge too, as far as the neighbours' walls do: a kept house
    # keeps its walls, gateposts and car, a wall's thickness off the kerb (not a street's width beyond it).
    kerb = [(float(x), -19.3) for x in range(-30, 61, 5)]
    lined = beyond(made, place + kerb, origin)
    edge = outline(place + kerb)
    near = [h for h in lined["houses"] if -34.0 < h["centreM"][1] < -19.5 and -30.0 < h["centreM"][0] < 60.0]
    assert near
    for house in near:
        for kind in ("walls", "hedges", "posts", "cars", "trees"):
            mine = [item for item in made[kind] if item["of"] == house["id"]]
            assert [item for item in lined[kind] if item["of"] == house["id"]] == mine, (house["id"], kind)
    assert any(-19.7 < w["fromM"][1] < -19.4 and w["of"] in {h["id"] for h in near} for w in lined["walls"])
    for wall in lined["walls"]:
        assert off_outline(edge, *wall["fromM"]) > WALL_THICK_M and off_outline(edge, *wall["toM"]) > WALL_THICK_M


def test_the_plan_lays_the_town_clear_of_the_author_s_things_and_the_top_view_shows_it():
    data, shot = looking_down(kind="town", seed=4)
    assert schema_problems(data) == []
    plan = build_plan(data, shot, EXAMPLE)
    around = plan["surroundings"]
    assert around["kind"] == "town" and around["houses"]
    origin = plan["camera"]["positionM"][:2]
    reach = max(math.hypot(o["placed"]["centreM"][0] - origin[0], o["placed"]["centreM"][1] - origin[1]) for o in plan["objects"])
    assert around["houses"][0]["distanceM"] > 0 and around["dropped"]["houses"] >= 0
    top = build_top(plan)
    assert len(top["surroundings"]["houses"]) == len(around["houses"])
    assert any(line.startswith("まわりは市街地") for line in top_words(top))
    svg = to_svg(top)
    assert svg.count('fill="#f3ead8"') == len(around["houses"])
    assert svg.count('stroke="#ece7dc"') == len(around["streets"]) > 0  # the streets' lines, to lay on the place's road
    # The drawing reaches the town's nearest houses.
    assert top["reachM"] >= min(around["houses"][0]["distanceM"], reach)
    # No surroundings: none in the plan, none on the drawing.
    data, shot = looking_down()
    plan = build_plan(data, shot, EXAMPLE)
    assert plan["surroundings"] is None and build_top(plan)["surroundings"] is None


def test_a_look_down_without_surroundings_is_asked_and_an_unknown_kind_is_an_error():
    data, shot = looking_down()
    found = {f["code"]: f for f in check_shot(data, shot)}
    asked = found["surroundings.open"]
    assert asked["level"] == "info" and [o["set"] for o in asked["question"]["options"]] == [
        {"surroundings.kind": "town"},
        {"surroundings.kind": "open"},
    ]
    # The answer fills the instruction, and the town is planned from it.
    answered, _ = effective(shot, asked["question"]["options"][0]["set"])
    assert answered["surroundings"] == {"kind": "town"} and build_plan(data, answered, EXAMPLE)["surroundings"]["houses"]
    for kind in ("town", "open"):
        data, shot = looking_down(kind=kind)
        assert "surroundings.open" not in {f["code"] for f in check_shot(data, shot)}
    # At eye level the horizon is in the picture and the far layers are what lies beyond: not asked.
    level = read_instruction(EXAMPLE)
    assert "surroundings.open" not in {f["code"] for f in check_shot(level, level["shots"][0])}
    data, shot = looking_down(kind="village")
    assert schema_problems(data)
    assert "surroundings.kind" in {f["code"] for f in check_shot(data, shot)}


def in_a_place(tmp_path, around=None, **own):
    """looking_down() in a place whose 素材.json says what lies round it (`around`)."""
    data, shot = looking_down(**own)
    folder = tmp_path / "素材"
    folder.mkdir(exist_ok=True)
    place = {"name": "家", "kind": "place", "file": "house.blend", "license": "CC0-1.0"}
    if around is not None:
        place["surroundings"] = around
    (folder / "素材.json").write_text(json.dumps({"assets": [place]}, ensure_ascii=False), encoding="utf-8")
    data["folders"] = {"assets": str(folder)}
    shot["place"] = {"asset": "家"}
    return data, shot


def test_a_place_s_surroundings_are_every_outdoor_panel_s_that_names_none(tmp_path):
    # The set-up's 22 panels named no surroundings (name-studio writes none), and looking down on the house drew one
    # flat tone to the picture's edges: said once in the place's 素材.json, the town is round every panel of it.
    said = {"kind": "town", "seed": 4, "street": {"axis": "X", "atM": -17.0}}
    data, shot = in_a_place(tmp_path, said)
    plan = build_plan(data, shot, EXAMPLE)
    assert plan["surroundings"]["houses"] and plan["surroundings"]["street"]["atM"] == -17.0
    noted = [a for a in plan["assumptions"] if a["path"] == "surroundings"]
    assert len(noted) == 1 and noted[0]["value"] == said and "家" in noted[0]["note"]
    # ...and the question is not asked of each panel.
    assert "surroundings.open" not in {f["code"] for f in check_shot(data, shot, tmp_path)}
    # The panel's own word wins (open: nothing round it), with no assumption made.
    data, shot = in_a_place(tmp_path, said, kind="open")
    plan = build_plan(data, shot, EXAMPLE)
    assert plan["surroundings"] is None and not [a for a in plan["assumptions"] if a["path"] == "surroundings"]
    # Indoors the far layers show through the windows, as before.
    data, shot = in_a_place(tmp_path, said)
    shot.setdefault("look", {})["setting"] = "indoor"
    assert build_plan(data, shot, EXAMPLE)["surroundings"] is None
    # A place that says nothing: asked, as before; a kind nobody knows builds nothing.
    data, shot = in_a_place(tmp_path)
    assert build_plan(data, shot, EXAMPLE)["surroundings"] is None
    assert "surroundings.open" in {f["code"] for f in check_shot(data, shot, tmp_path)}
    data, shot = in_a_place(tmp_path, {"kind": "village"})
    assert build_plan(data, shot, EXAMPLE)["surroundings"] is None


def test_a_places_road_has_a_line_and_a_gutter_along_each_edge():
    """A place's own road (its asphalt faces from above, two that share a side one road) carries a white line and
    a gutter of slabs along each long edge; a drive or a car space has none."""
    from name_blockout.town import GUTTER_M, GUTTER_SLAB_M, STREET_LINE_IN_M, STREET_LINE_M, joined_roads, roadside

    # A street of 24 × 6 m in two faces, and a drive of 3 × 5 m off it at another height.
    faces = [(-12.0, -9.0, 0.0, -3.0, 0.1), (0.0, -9.0, 12.0, -3.0, 0.1), (2.0, -3.0, 5.0, 2.0, 0.3)]
    assert sorted(joined_roads(faces)) == [(-12.0, -9.0, 12.0, -3.0, 0.1), (2.0, -3.0, 5.0, 2.0, 0.3)]
    sides = roadside(faces)
    assert [(q["axis"], q["fromM"], q["toM"], q["widthM"], q["zM"]) for q in sides["lines"]] == [("X", -12.0, 12.0, STREET_LINE_M, 0.1)] * 2
    assert [q["atM"] for q in sides["lines"]] == [
        round(-9.0 + STREET_LINE_IN_M + STREET_LINE_M / 2, 3),
        round(-3.0 - STREET_LINE_IN_M - STREET_LINE_M / 2, 3),
    ]
    # The gutters: 40 slabs a side, end to end, inside the road's edges, clear of the lines.
    assert len(sides["slabs"]) == 2 * round(24.0 / GUTTER_SLAB_M)
    near = [q for q in sides["slabs"] if q["atM"] < -6.0]
    assert near[0]["fromM"] == -12.0 and near[-1]["toM"] == 12.0 and all(a["toM"] == b["fromM"] for a, b in zip(near, near[1:]))
    assert {q["atM"] for q in sides["slabs"]} == {-9.0 + GUTTER_M / 2, -3.0 - GUTTER_M / 2} and GUTTER_M <= STREET_LINE_IN_M
    # A road along Y; a lane too narrow, a patch too short: nothing.
    assert {q["axis"] for q in roadside([(0.0, 0.0, 6.0, 30.0, 0.0)])["lines"]} == {"Y"}
    assert roadside([(0.0, 0.0, 3.0, 30.0, 0.0), (0.0, 0.0, 6.0, 8.0, 0.0)]) == {"lines": [], "slabs": []}

# SPDX-License-Identifier: GPL-3.0-or-later
"""The Blockout plan: boxes fill what was marked, figures stand where drawn, the ground reaches them."""

import json
from pathlib import Path

from name_blockout.instruction import read_instruction
from name_blockout.plan import build_plan

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "two-point" / "指示.json"


def plan():
    data = read_instruction(EXAMPLE)
    return build_plan(data, data["shots"][0], EXAMPLE)


def test_boxes_fill_their_ranges():
    p = plan()
    for obj in p["objects"]:
        assert obj["placed"]["iou"] > 0.98, obj


def test_box_for_the_second_point_runs_along_its_axis():
    p = plan()
    by_id = {o["id"]: o for o in p["objects"]}
    assert by_id["o1"]["placed"]["along"] == "X" and by_id["o2"]["placed"]["along"] == "Y"


def test_figure_feet_where_drawn():
    p = plan()
    fig = p["figures"][0]["placed"]
    assert abs(fig["boxPx"][3] - fig["targetPx"][3]) < 2


def test_ground_reaches_the_farthest_thing():
    p = plan()
    reach = max(max(abs(o["placed"]["centreM"][0]), abs(o["placed"]["centreM"][1])) for o in p["objects"])
    rings = p["ground"]["rings"]
    assert rings[-1]["extentM"] >= reach
    assert all(b["spacingM"] == 4 * a["spacingM"] for a, b in zip(rings, rings[1:]))
    # Each ring ends on the next ring's cells, so no faces overlap (Freestyle warns of edges twice).
    assert all(abs(a["extentM"] / b["spacingM"] - round(a["extentM"] / b["spacingM"])) < 1e-9 for a, b in zip(rings, rings[1:]))


def test_plan_is_json_and_deterministic():
    a, b = plan(), plan()
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_usual_size_keeps_a_sofa_a_sofa():
    data = read_instruction(EXAMPLE)
    shot = data["shots"][0]
    shot["objects"][1]["label"] = "ソファ"
    p = build_plan(data, shot, EXAMPLE)
    w, d, h = next(o for o in p["objects"] if o["id"] == "o2")["placed"]["sizeM"]
    assert 0.25 < h / w < 0.8


def test_a_building_looked_up_at_keeps_a_building_s_size():
    """Its range ends above the eye level (the foot is not in it): the usual size says how far it stands, instead
    of the range's bottom pushing it kilometres off and making it kilometres tall."""
    path = EXAMPLE.parents[1] / "three-point" / "指示.json"
    data = read_instruction(path)
    p = build_plan(data, data["shots"][0], path)
    tower = p["objects"][0]
    assert tower["footless"] and 20 < tower["placed"]["sizeM"][2] < 45 and tower["distanceM"] < 60, tower
    assert tower["placed"]["iou"] > 0.98
    box, target = tower["placed"]["boxPx"], tower["placed"]["targetPx"]
    assert all(abs(a - b) < 8 for a, b in zip(box[:3], target[:3])) and box[3] > target[3]
    assert any("足もとがコマに出ていない" in n for n in p["notes"])


def test_a_development_is_drawn_at_300_dpi_whatever_the_instruction_s_dpi():
    """A name written out at 150 dpi: the Blockout's preview keeps to it, the development draws its box at 300 dpi
    (a 0.1 mm line is under a pixel at 150) and says so; the targets stay in the instruction's pixels."""
    from name_blockout.plan import build_develop_plan

    data = read_instruction(EXAMPLE)
    shot = json.loads(json.dumps(data["shots"][0]))
    shot["frame"] = {**shot["frame"], "dpi": 150}
    shot["frame"].pop("sizePx", None)
    preview = build_plan(data, shot, EXAMPLE, 300)
    assert preview["render"]["dpi"] == 150
    develop = build_develop_plan(data, shot, EXAMPLE)
    assert develop["frame"]["dpi"] == 150 and develop["render"]["dpi"] == 300
    assert all(abs(a - 2 * b) <= 1 for a, b in zip(develop["render"]["sizePx"], develop["frame"]["sizePx"]))
    assert develop["targets"]["sizePx"] == develop["frame"]["sizePx"]
    assert any("150" in n and "300dpi で描きます" in n for n in develop["notes"])
    # At the instruction's own dpi or under it nothing is said.
    assert not any("dpi で描きます" in n for n in build_develop_plan(data, data["shots"][0], EXAMPLE)["notes"])


def test_default_far_out_of_a_room_is_a_town():
    from name_blockout.plan import default_far

    shot = {"id": "p1", "objects": [{"kind": "tree"}]}
    assert default_far(shot)[0]["kind"] == "trees"
    # Out of a room's windows: a town's skyline (the author names the room, not what its windows look on).
    assert [layer["kind"] for layer in default_far(shot, indoor=True)] == ["skyline"]
    assert default_far(shot, indoor=True) == default_far(shot, indoor=True)


def test_a_towns_cars_take_the_kits_models(tmp_path):
    """A town's cars are given the kit's models (a minivan a van's, the rest a car's), each credited once; with no
    kit, or none of the kind, the town is as it was (the tool's own car)."""
    from name_blockout.assets import read_assets
    from name_blockout.plan import town_models

    kit = tmp_path / "kit"
    kit.mkdir()
    things = [
        {"name": "kit:sedan", "file": "sedan.glb", "kinds": ["car"], "sizeM": [2.55, 1.5, 1.3], "turnDeg": 90, "license": "CC0-1.0"},
        {"name": "kit:van", "file": "van.glb", "kinds": ["van"], "sizeM": [2.75, 1.5, 1.35], "turnDeg": 90, "license": "CC0-1.0"},
    ]
    (kit / "素材.json").write_text(json.dumps({"assets": things}), encoding="utf-8")
    cars = [
        {"centreM": [0, 0, 0], "sizeM": [1.75, 4.6, 1.45], "kind": "sedan", "front": "-Y"},
        {"centreM": [5, 0, 0], "sizeM": [1.75, 4.7, 1.85], "kind": "minivan", "front": "+Y"},
        {"centreM": [9, 0, 0], "sizeM": [1.48, 3.4, 1.72], "kind": "kei", "front": "+Y"},
    ]
    town = {"kind": "town", "houses": [], "cars": cars}
    made, models = town_models(town, read_assets(kit)[0])
    assert [c["asset"]["name"] for c in made["cars"]] == ["kit:sedan", "kit:van", "kit:sedan"]
    assert made["cars"][0]["asset"]["file"] == str(kit / "sedan.glb") and made["cars"][0]["asset"]["turnDeg"] == 90.0
    assert [m.name for m in models] == ["kit:sedan", "kit:van"] and "asset" not in cars[0]
    assert town_models(town, []) == (town, [])
    only_vans, models = town_models(town, [a for a in read_assets(kit)[0] if a.name == "kit:van"])
    assert ["asset" in c for c in only_vans["cars"]] == [False, True, False] and len(models) == 1

# SPDX-License-Identifier: GPL-3.0-or-later
import json
from types import SimpleNamespace

import numpy as np
from conftest import needs_blender, shot_from_camera, true_camera

from name_blockout import locate as L
from name_blockout.checks import check_shot, guess_places


def test_areas_from_the_note_or_the_list():
    note = "ライト風の家。居間 x -7..5 / y -4.5..4.5（西壁に画面）、玄関ドアは (7.3, -4.6)。書斎 x 6..9 / y 0..3"
    areas = L.areas_of(SimpleNamespace(note=note, areas=()))
    assert areas == [{"name": "居間", "boxM": [-7.0, -4.5, 5.0, 4.5]}, {"name": "書斎", "boxM": [6.0, 0.0, 9.0, 3.0]}]
    given = SimpleNamespace(note=note, areas=({"name": "台所", "boxM": [0, 0, 2, 3]},))
    assert L.areas_of(given) == [{"name": "台所", "boxM": [0.0, 0.0, 2.0, 3.0]}]
    # A particle after the name is not part of it; a box without a name is the place's own.
    assert L.areas_of(SimpleNamespace(name="局長室", note="局長室は x -6..14 / y 0..10・天井 4.2m", areas=()))[0]["name"] == "局長室"
    assert L.areas_of(SimpleNamespace(name="教室", note="教室。x 0..8 / y 0..9・天井 3.0m", areas=())) == [
        {"name": "教室", "boxM": [0.0, 0.0, 8.0, 9.0]}
    ]
    inside = L.area_filter("居間", areas)
    assert inside((0, 0)) and not inside((-6.9, 0)) and not inside((7, 1))
    outside = L.area_filter(L.OUTSIDE, areas)
    assert outside((20, 20)) and not outside((0, 0))
    assert L.area_filter("台所", areas) is None and L.area_filter(None, areas) is None


def test_a_wall_in_front_of_the_lens_scores_below_a_room_in_view():
    n = 40
    rows = np.repeat(np.linspace(0.05, 0.95, 5), 8)
    below = rows > 0.45
    room = (np.linspace(2.5, 9.0, n), np.arange(n) % 7, np.where(below, 1.0, 0.0))
    wall = (np.full(n, 0.5), np.zeros(n, dtype=int), np.zeros(n))
    void = (np.full(n, np.inf), np.full(n, -1), np.zeros(n))
    s_room, parts = L.score_view(*room, rows, below)
    s_wall, _ = L.score_view(*wall, rows, below)
    s_void, _ = L.score_view(*void, rows, below)
    assert s_room > s_void > s_wall
    assert parts["blocked"] == 0 and parts["fillGround"] == 1.0
    # A crown 3 m off filling most of the picture (not a step in front of the lens: still a screen, not a place).
    crown = (np.where(rows < 0.9, 3.0, 8.0), np.where(rows < 0.9, 3, np.arange(n) % 7), np.where(rows < 0.9, 0.0, 1.0))
    s_crown, cparts = L.score_view(*crown, rows, below)
    assert cparts["screen"] >= 0.75 and parts["screen"] < L.SCREEN_SHARE and s_crown < s_room - 2.0, (s_crown, s_room)
    # …a bush's top (facing up) 3 m off is a screen too, when it is not a floor (r6: a bush over 70 % of a garden).
    bush = (np.where(rows < 0.9, 3.0, 8.0), np.where(rows < 0.9, 3, 0), np.ones(n))
    s_bush, bparts = L.score_view(*bush, rows, below, frozenset({0}))
    assert bparts["screen"] >= 0.75 and s_bush < s_room - 2.0
    # A picture of floor (r6: "the floor takes most of it, the place does not come across") below one of the room's
    # walls and things beyond its floor.
    floor = (np.linspace(2.5, 9.0, n), np.zeros(n, dtype=int), np.ones(n))
    s_floor, fparts = L.score_view(*floor, rows, below, frozenset({0}))
    s_room2, rparts = L.score_view(*room, rows, below, frozenset({0}))
    assert fparts["floor"] == 1.0 and fparts["standing"] == 0 and rparts["standing"] > 0.3 and s_floor < s_room2 - 1.5


def test_a_picture_that_sees_into_the_room_scores_over_one_of_things_within_reach():
    """r14 3811: from beside the sofa, everything 1.8–2.4 m off (no blocked, no close: it scored as a room)."""
    n = 40
    rows = np.repeat(np.linspace(0.05, 0.95, 5), 8)
    below = rows > 0.45
    nz = np.where(below, 1.0, 0.0)
    near = (np.linspace(1.8, 2.4, n), np.arange(n) % 2, nz)
    across = (np.linspace(1.8, 7.0, n), np.arange(n) % 2, nz)
    s_near, near_parts = L.score_view(*near, rows, below)
    s_across, across_parts = L.score_view(*across, rows, below)
    assert near_parts["deep"] == 0.0 and across_parts["deep"] >= L.DEEP_ENOUGH and s_across > s_near + 1.0


def test_grid_stays_bounded_on_a_large_place():
    assert len(L.grid((-2000, -2000, 2000, 2000))) <= L.MAX_SPOTS * 1.05
    assert len(L.grid((0, 0, 3, 3), 1.0)) == 9


def test_places_ranked_by_the_shots_words():
    places = [SimpleNamespace(name=n) for n in ("叔母の家", "NEKTAR局長室", "教室")]
    shot = {"id": "a", "page": 2, "intent": {"pageMemo": "過去。情報局長がニイに話す"}}
    assert guess_places({"shots": [shot]}, shot, places)[0] == "NEKTAR局長室"
    shot = {"id": "b", "page": 6, "intent": {"pageMemo": "叔母がエイコに結果を告げる"}}
    assert guess_places({"shots": [shot]}, shot, places)[0] == "叔母の家"
    # The scene's words count too, and the shot before it on the same page.
    before = {"id": "c", "page": 4, "place": {"asset": "教室"}}
    shot = {"id": "d", "page": 4, "intent": {"dialogue": ["おはようございます"]}}
    assert guess_places({"shots": [before, shot]}, shot, places)[0] == "教室"


def _room_blend(folder):
    """A room (6 × 6 m, walls 2.6 m, a ceiling, a flat roof over it at 3 m) on a lawn, its note naming the room."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("離れ")
    bpy.context.scene.collection.children.link(coll)
    boxes = {
        "lawn": ((0, 0, -0.05), (40, 40, 0.1)),
        "floor": ((3, 3, 0.05), (6, 6, 0.1)),
        "wall_s": ((3, 0, 1.3), (6, 0.2, 2.6)),
        "wall_n": ((3, 6, 1.3), (6, 0.2, 2.6)),
        "wall_w": ((0, 3, 1.3), (0.2, 6, 2.6)),
        "wall_e": ((6, 3, 1.3), (0.2, 6, 2.6)),
        "ceiling": ((3, 3, 2.65), (6, 6, 0.1)),
        "roof": ((3, 3, 3.0), (7, 7, 0.2)),
        "sofa": ((1.5, 4.5, 0.4), (2.0, 0.9, 0.8)),
        "table": ((3.5, 3.0, 0.35), (1.2, 0.8, 0.7)),
        "shed": ((-8, -6, 1.0), (3, 2, 2.0)),
    }
    for name, (c, size) in boxes.items():
        mesh = bpy.data.meshes.new(name)
        hx, hy, hz = (v / 2 for v in size)
        verts = [(c[0] + sx * hx, c[1] + sy * hy, c[2] + sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
        coll.objects.link(bpy.data.objects.new(name, mesh))
    bpy.data.objects["lawn"]["nb_ground"] = True
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "room.blend"))
    (folder / "素材.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "name": "離れ",
                        "kind": "place",
                        "file": "room.blend",
                        "license": "own",
                        "note": "離れ。居間 x 0..6 / y 0..6・天井 2.6m",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _shot(tmp_path):
    from name_blockout.instruction import frame_of

    f = frame_of({"boxMm": [10.0, 20.0, 210.0, 120.0], "dpi": 100.0})
    w, h = f.width, f.height
    truth = true_camera(w, h, 520.0, 35.0, 0.0, 0.0, (w / 2, h / 2))
    shot = shot_from_camera(truth, 2)
    shot.update({"id": "p1", "label": "p1 コマ1", "place": {"asset": "離れ"}})
    data = {
        "format": "name-blockout/instruction",
        "formatVersion": 1,
        "work": {"title": "t", "paperMm": [257, 364]},
        "folders": {"assets": "素材"},
        "shots": [shot],
    }
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data, shot


@needs_blender
def test_the_camera_finds_its_spot_in_the_place(tmp_path):
    """No position given: the tool finds one (inside the room when asked, never on the roof or in a wall), the axis
    with it, and says they are its guesses; the check asks which room."""
    from name_blockout.blender.locate import fill_spot

    _room_blend(tmp_path / "素材")
    data, shot = _shot(tmp_path)
    questions = [f.get("question") for f in check_shot(data, shot, tmp_path) if f["code"] == "place.position"]
    assert questions and [o["label"] for o in questions[0]["options"]][:2] == ["居間", "外（居間の外）"]

    inside = {**shot, "camera": {"spot": "居間"}}
    out, found = fill_spot(data, inside, tmp_path / "指示.json")
    x, y, z = out["camera"]["positionM"]
    assert 0.35 <= x <= 5.65 and 0.35 <= y <= 5.65, out["camera"]
    assert abs(z - (0.1 + 1.5)) < 0.02 and found["floorM"] == 0.1
    assert len(out["place"]["axes"]) == 2
    paths = [a["path"] for a in out["requirement"]["assumptions"]]
    assert paths == ["look.setting", "camera.positionM", "place.axes", "camera.heightM"]
    assert out["look"]["setting"] == "indoor"

    # Never standing on a thing's top: not on the table (its top at 0.7 m) nor on the sofa's seat, a room's floor
    # runs on round the spot.
    import bpy

    from name_blockout.blender.locate import Place

    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "素材" / "room.blend"))
    place = Place([o for o in bpy.data.objects if o.type == "MESH"])
    on_table, on_sofa = ({round(z, 2) for z, _ in place.floors(x, y, 1.5)} for x, y in ((3.5, 3.0), (1.5, 4.5)))
    assert 0.7 not in on_table and 0.8 not in on_sofa, (on_table, on_sofa)
    assert 0.1 in {round(z, 2) for z, _ in place.floors(4.5, 1.5, 1.5)}

    anywhere, _ = fill_spot(data, shot, tmp_path / "指示.json")
    assert anywhere["camera"]["positionM"][2] < 2.0  # never up on the roof (3.1 m)
    outside, _ = fill_spot(data, {**shot, "camera": {"spot": "外", "heightM": 1.2}}, tmp_path / "指示.json")
    ox, oy, oz = outside["camera"]["positionM"]
    assert not (0 <= ox <= 6 and 0 <= oy <= 6) and abs(oz - 1.2) < 0.02
    assert outside["look"]["setting"] == "outdoor"
    # The author's own answers stand: a position given is not searched for.
    given, none = fill_spot(data, {**shot, "camera": {"positionM": [3, 3, 1.5]}}, tmp_path / "指示.json")
    assert none is None and given["camera"]["positionM"] == [3, 3, 1.5] and given["look"]["setting"] == "indoor"
    said = {**shot, "camera": {"positionM": [3, 3, 1.5]}, "look": {"setting": "outdoor"}}
    assert fill_spot(data, said, tmp_path / "指示.json") == (said, None)

    # No ruler, no spot, only a height over the roof (r6: 「上から見ると…」 at 229 m looked level at the sky): it
    # looks down on the place, the place in the picture's middle, a three-point ruler as the tool's guess.
    from name_blockout.camera import fit_camera

    high = {k: v for k, v in shot.items() if k != "ruler"}
    high["camera"] = {"heightM": 40.0}
    out, found = fill_spot(data, high, tmp_path / "指示.json")
    assert out["ruler"]["points"] == 3 and out["camera"]["positionM"][2] == 40.0 and out["place"]["axes"] == ["+X", "+Y"]
    cam = fit_camera(out)
    assert cam.mode == "tilt" and 20.0 < cam.tilt_deg <= 65.0
    ex, ey, ez = out["camera"]["positionM"]
    assert ex < 0 and ey < 0  # from the side the things face (−Y), turned between the axes
    assert "見下ろす" in found["words"] and "ruler" in [a["path"] for a in out["requirement"]["assumptions"]]
    # …but a height under the roof (3.1 m) is not one to look down from: as it was.
    low = {**high, "camera": {"heightM": 1.5}}
    assert fill_spot(data, low, tmp_path / "指示.json") == (low, None)


def test_a_shot_without_a_place_takes_its_scenes():
    scene = {"scene": {"title": "叔母の家から出発"}}
    data = {
        "shots": [
            {"id": "a", "intent": scene, "place": {"asset": "叔母の家"}},
            {"id": "b", "intent": scene, "place": {"asset": "叔母の家"}},
            {"id": "c", "intent": {"scene": {"title": "別"}}, "place": {"asset": "教室"}},
            {"id": "d", "intent": scene},
            {"id": "e", "intent": {"scene": {"title": "誰もいない"}}},
        ]
    }
    shot, note = L.scene_place(data, data["shots"][3])
    assert shot["place"]["asset"] == "叔母の家" and "叔母の家から出発" in note
    assert shot["requirement"]["assumptions"][-1]["path"] == "place.asset"
    assert "place" not in data["shots"][3]
    # Its own place, or no scene with one: as it is.
    assert L.scene_place(data, data["shots"][0]) == (data["shots"][0], None)
    assert L.scene_place(data, data["shots"][4]) == (data["shots"][4], None)


def test_a_spot_moved_is_said_in_numbers():
    spot = L.Spot((0.9, 4.65, 2.7), ["+X"], 1.0)
    words = L.moved_words([-1.1, 4.9, 2.5], spot, [L.THROUGH_WALL])
    assert "(-1.1, 4.9, 2.5)" in words and "(0.9, 4.7, 2.7)" in words and L.THROUGH_WALL in words
    assert L.box_gap([0, 0, 8, 9], (-1.1, 4.9)) == (1.1, 0.0) and L.box_gap([0, 0, 8, 9], (3, 3)) == (0.0, 0.0)


def test_the_figures_say_the_eye_height():
    import json
    from pathlib import Path

    from name_blockout.locate import STAND_LEAST_M, figure_eye, figure_heights
    from name_blockout.people import PERSON_M

    data = json.loads((Path(__file__).parent.parent / "examples" / "two-point" / "指示.json").read_text(encoding="utf-8"))
    shot = data["shots"][0]
    shot["camera"]["positionM"] = [0.0, -8.0, 1.5]
    (name, h), *_ = figure_heights(shot, 0.0)
    assert name == "人" and 0.5 < h < 4.0
    # A person comes out as tall as the eye is high over the floor: the eye at the height that makes them 1.6 m
    # (too tall, or too small with no word seating them: they stand); none when they are a standing person's size.
    for eye in (1.5 * 1.6 / h * 2.0, 1.5 * 1.6 / h * 1.5, 1.5 * 1.6 / h * 0.5, 1.5 * 1.6 / h * 0.7):
        shot["camera"]["positionM"][2] = eye
        got = figure_heights(shot, 0.0)[0][1]
        fixed = figure_eye(shot, 0.0)
        if STAND_LEAST_M <= got <= PERSON_M[1]:
            assert fixed is None
        else:
            assert fixed is not None and abs(fixed[0] - eye * 1.6 / got) < 1e-6 and "立った人" in fixed[1]
    # The words seat them: a person 1.1 m tall is a sitting one; under PERSON_M's least the eye goes to a sitting one's 1.2 m.
    shot.setdefault("intent", {})["brief"] = "ソファに座って話す"
    shot["camera"]["positionM"][2] = 1.5 * 1.1 / h
    assert figure_eye(shot, 0.0) is None
    shot["camera"]["positionM"][2] = 1.5 * 0.5 / h
    got = figure_heights(shot, 0.0)[0][1]
    fixed = figure_eye(shot, 0.0)
    assert fixed is not None and abs(fixed[0] - 1.5 * 0.5 / h * 1.2 / got) < 1e-6 and "座った人" in fixed[1]
    # A figure sitting or cut by the frame says nothing; nor does one whose feet are hidden (twice a person's size).
    shot["figures"][0]["pose"] = "sit"
    assert figure_heights(shot, 0.0) == [] or all(n != "人" for n, _ in figure_heights(shot, 0.0))


def test_a_places_note_sets_down_a_thing_it_does_not_model():
    """「…にバンを停める（中心 (13.2, -17.45)）」: the van, where and at what angle; 素材.json `things` first."""
    from types import SimpleNamespace

    from name_blockout.locate import things_of

    note = "下の段（z=-1.4）へ下り、斜め 38° の車路にバンを停める（中心 (13.2, -17.45)）。居間 x -7..5 / y -4.5..4.5"
    assert things_of(SimpleNamespace(note=note, things=())) == [
        {"name": "バン", "kind": "van", "positionM": [13.2, -17.45], "turnDeg": 38.0}
    ]
    given = SimpleNamespace(note=note, things=({"name": "軽トラ", "positionM": [1.0, 2.0, 0.5]},))
    assert things_of(given)[0]["kind"] == "truck" and things_of(given)[0]["positionM"] == [1.0, 2.0, 0.5]
    # A centre with nothing the tool can shape before it is not a thing.
    assert things_of(SimpleNamespace(note="池がある（中心 (1, 2)）", things=())) == []


@needs_blender
def test_the_thing_the_lines_name_is_set_down_and_the_camera_shows_it(tmp_path):
    """The lines ask for the van; the place's note parks it east of the room: the tool puts it there (on the lawn,
    at the note's angle), and the spot it finds has the van in the picture, not hidden behind the room. Said not to
    be in the picture: nothing is set down."""
    from name_blockout.blender.locate import fill_spot
    from name_blockout.camera import fit_camera
    from name_blockout.requirement import set_path

    _room_blend(tmp_path / "素材")
    listing = json.loads((tmp_path / "素材" / "素材.json").read_text(encoding="utf-8"))
    listing["assets"][0]["note"] += "。東の庭に、斜め 30° にバンを停める（中心 (14, 3)）"
    (tmp_path / "素材" / "素材.json").write_text(json.dumps(listing, ensure_ascii=False), encoding="utf-8")
    data, shot = _shot(tmp_path)
    shot = {**shot, "camera": {"spot": "外"}, "intent": {"dialogue": ["ニイ「早く乗ってください」"]}}
    data["work"]["worldBrief"] = "逃亡用バン：EV。黒。"

    out, found = fill_spot(data, shot, tmp_path / "指示.json")
    van = next(o for o in out["objects"] if o["id"] == "named-van")
    assert van["positionM"][:2] == [14.0, 3.0] and abs(van["positionM"][2]) < 0.01 and van["turnDeg"] == 30.0
    assert "バン" in found["words"]
    cam = fit_camera(out)
    cam.position = tuple(out["camera"]["positionM"])
    q = cam.project((14.0, 3.0, 0.95))
    assert q is not None and 0 <= q[0] <= cam.width and 0 <= q[1] <= cam.height, (out["camera"], q)

    declined = json.loads(json.dumps(shot))
    set_path(declined, "objects/+van", False)
    out, _ = fill_spot(data, declined, tmp_path / "指示.json")
    assert not any(o["id"] == "named-van" for o in out.get("objects") or [])


@needs_blender
def test_a_room_open_on_three_sides_is_still_indoors(tmp_path):
    """A room whose window wall and door leave three sides open (no wall met that way): under its ceiling, in a room
    the place's note names, the camera is indoors (r6: a director's office came out outdoor, the sun on the desk)."""
    import bpy

    from name_blockout.blender.locate import fill_spot

    _room_blend(tmp_path / "素材")
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "素材" / "room.blend"))
    for name in ("wall_n", "wall_w", "wall_e"):
        bpy.data.objects.remove(bpy.data.objects[name])
    bpy.ops.wm.save_as_mainfile(filepath=str(tmp_path / "素材" / "room.blend"))
    data, shot = _shot(tmp_path)
    given, _ = fill_spot(data, {**shot, "camera": {"positionM": [3, 3, 1.6]}}, tmp_path / "指示.json")
    assert given["look"]["setting"] == "indoor"
    # Out from under it, on the lawn: outdoor.
    out, _ = fill_spot(data, {**shot, "camera": {"positionM": [-10, 3, 1.5], "keep": True}}, tmp_path / "指示.json")
    assert out["look"]["setting"] == "outdoor"


@needs_blender
def test_a_subject_is_shown_as_tall_as_the_rough_draws_it_and_not_behind_a_wall(tmp_path):
    """subject_score: of two spots that both show the shed, the one that draws it as tall as the rough does scores
    better (r7: a van twice the rough's size); a spot whose sight of it is blocked (four of its five points behind
    the room) worse than one in the open."""
    import bpy
    from mathutils import Vector

    from name_blockout.blender.locate import Place, subject_score
    from name_blockout.camera import fit_camera

    _room_blend(tmp_path / "素材")
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "素材" / "room.blend"))
    place = Place([o for o in bpy.data.objects if o.type == "MESH"])
    _data, shot = _shot(tmp_path)
    cam = fit_camera({**shot, "place": {"asset": "離れ", "axes": ["+X"]}})
    shed = (-8.0, -6.0, 1.0)

    def tall_at(at):
        held = __import__("dataclasses").replace(cam, position=at)
        top, foot = held.project((shed[0], shed[1], 2.0)), held.project((shed[0], shed[1], 0.0))
        return foot[1] - top[1], held.project(shed)

    far_at = Vector((-20.0, -6.0, 1.5))
    near_at = Vector((-14.0, -6.0, 1.5))
    tall, at_px = tall_at(far_at[:])
    sub = [{"at": shed, "half": (1.5, 1.0), "target": None, "tall": tall, "weight": 1.0}]
    far, said = subject_score(cam, place, far_at, sub)
    near, _ = subject_score(cam, place, near_at, sub)
    assert said["subjectsSeen"] == 1 and said["subjectsHidden"] == 0 and far > near + 0.3, (far, near)
    # Behind the room (its walls between the camera and the shed): hidden.
    behind_cam = fit_camera({**shot, "place": {"asset": "離れ", "axes": ["-X"]}})
    blocked, said = subject_score(behind_cam, place, Vector((12.0, 4.0, 1.5)), [{**sub[0], "tall": None}])
    assert said["subjectsHidden"] >= 0.6 or said["subjectsSeen"] == 0, said
    # Outside (camera.spot 外), the place itself is a subject beside a thing set down at it (r9: a spot by the van
    # showed none of the house).
    from name_blockout.blender.locate import subjects_of

    outside = {**shot, "camera": {"spot": "外"}, "objects": [{"id": "van", "label": "バン", "positionM": [4.0, -6.0, 0.0]}]}
    subjects = subjects_of(outside, [o for o in bpy.data.objects if o.type == "MESH"])
    assert len(subjects) == 2 and subjects[0]["weight"] == 1.0 and subjects[1]["weight"] < 1.0, subjects
    # A range as large as the picture (no rough of it): neither a target nor a height.
    from name_blockout.instruction import frame_of

    frame = frame_of(shot["frame"])
    whole = {
        **outside,
        "objects": [
            {**outside["objects"][0], "shapeMm": [frame.box[:2], [frame.box[2], frame.box[1]], frame.box[2:], [frame.box[0], frame.box[3]]]}
        ],
    }
    first = subjects_of(whole, [o for o in bpy.data.objects if o.type == "MESH"])[0]
    assert first["target"] is None and first["tall"] is None


@needs_blender
def test_an_eye_at_the_foot_of_a_step_as_high_as_itself_is_a_ledge():
    """r11: an eye 1.5 m over the lower drive was 0.1 m over the garden's top 0.5 m off: no one draws from there."""
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    from name_blockout.blender.locate import Place

    bpy.ops.wm.read_factory_settings(use_empty=True)
    meshes = []
    for name, z, x0, x1 in (("drive", -1.4, -20.0, 20.0), ("garden", 0.0, 0.5, 20.0)):
        bm = bmesh.new()
        bmesh.ops.create_grid(
            bm,
            x_segments=1,
            y_segments=1,
            size=0.5,
            matrix=Matrix.Translation(((x0 + x1) / 2, 0.0, z)) @ Matrix.Diagonal((x1 - x0, 40.0, 1.0, 1.0)),
        )
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        o = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(o)
        meshes.append(o)
    place = Place(meshes)
    assert place.ledge(Vector((0.0, 0.0, 0.1)))  # on the drive, by the garden's edge
    assert not place.ledge(Vector((-5.0, 0.0, 0.1)))  # on the drive, away from it
    assert not place.ledge(Vector((5.0, 0.0, 1.5)))  # on the garden
    # A window's sill in one mesh with the room's floor is no step: a top 0.2 m deep, 0.55 m under the eye.
    bm = bmesh.new()
    bmesh.ops.create_grid(
        bm, x_segments=1, y_segments=1, size=0.5, matrix=Matrix.Translation((0.0, 50.0, 0.0)) @ Matrix.Diagonal((8.0, 6.0, 1.0, 1.0))
    )
    bmesh.ops.create_grid(
        bm, x_segments=1, y_segments=1, size=0.5, matrix=Matrix.Translation((0.0, 46.9, 0.8)) @ Matrix.Diagonal((3.0, 0.2, 1.0, 1.0))
    )
    mesh = bpy.data.meshes.new("shell")
    bm.to_mesh(mesh)
    shell = bpy.data.objects.new("shell", mesh)
    bpy.context.scene.collection.objects.link(shell)
    room = Place([shell])
    assert room.floorlike == [True]
    assert not room.ledge(Vector((0.0, 47.7, 1.35)))


def test_a_place_objects_english_name_says_its_kind():
    from name_blockout.checks import named_things
    from name_blockout.locate import place_kind

    assert place_kind("screen2_on") == "tv" and place_kind("site2_stairs") == "stairs" and place_kind("glass_openable") is None
    assert place_kind("テレビ台") == "tv"
    shot = {"intent": {"scene": {"title": "局長の連絡"}, "dialogue": []}}
    assert ("tv", "画面") in named_things({}, shot)
    assert ("tv", "画面") not in named_things({}, {"intent": {"dialogue": ["叔母「こんにちは」"]}})


def test_an_eye_over_the_beams_of_a_room_comes_down_under_them():
    """r11: a high angle's eye at 3.9 m in a living room with beams at 2.35 m saw the beams' and the lamps' tops."""
    import bmesh
    import bpy
    from mathutils import Vector

    from name_blockout.blender.locate import Place

    bpy.ops.wm.read_factory_settings(use_empty=True)
    meshes = []

    def box(name, lo, hi):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        for v in bm.verts:
            v.co = Vector([lo[i] + (v.co[i] + 0.5) * (hi[i] - lo[i]) for i in range(3)])
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        o = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(o)
        meshes.append(o)

    # A room 10 m square, 5 m high, a beam across it 2.35–2.55 m.
    box("floor", (-5, -5, -0.2), (5, 5, 0.0))
    box("roof", (-5, -5, 5.0), (5, 5, 5.2))
    for name, lo, hi in (("wall_n", (-5, 5, 0), (5, 5.2, 5)), ("wall_s", (-5, -5.2, 0), (5, -5, 5))):
        box(name, lo, hi)
    for name, lo, hi in (("wall_e", (5, -5, 0), (5.2, 5, 5)), ("wall_w", (-5.2, -5, 0), (-5, 5, 5))):
        box(name, lo, hi)
    box("beam", (-5, -0.1, 2.35), (5, 0.1, 2.55))
    place = Place(meshes)
    assert abs(place.hanging_under(Vector((0.0, 1.0, 3.9))) - 2.35) < 1e-4
    eye = place.eye(0.0, 1.0, 0.0, 3.9)
    assert abs(eye.z - 2.15) < 1e-4 and place.hanging_under(eye) is None
    # Away from the beam (over 3 m), or under it already: as it is.
    assert place.hanging_under(Vector((0.0, 4.0, 3.9))) is None
    assert place.eye(0.0, 1.0, 0.0, 1.5).z == 1.5
    # The ceiling itself, over an eye the tool lifts (r31: eyes at 2.95 and 3.0 m under a 3.0 m ceiling): found
    # when looked for over the eye too.
    assert place.hanging_under(Vector((0.0, 4.0, 2.01))) is None
    assert abs(place.hanging_under(Vector((0.0, 4.0, 2.01)), 3.0) - 5.0) < 1e-4


def test_heads_seen_over_the_eye_level_put_the_eye_under_them(monkeypatch):
    """r12: a classroom's eye at 1.5 m, its people's heads seen 31–44° up: they could stand nowhere."""
    import json
    import math
    from pathlib import Path

    import name_blockout.people as people_mod
    from name_blockout.camera import fit_camera
    from name_blockout.locate import HEAD_NEAR_M, HEAD_TOP_M, heads_eye

    data = json.loads((Path(__file__).parent.parent / "examples" / "two-point" / "指示.json").read_text(encoding="utf-8"))
    shot = data["shots"][0]
    shot["camera"]["positionM"] = [0.0, -8.0, 1.5]
    cam = fit_camera(shot)
    w, h = cam.width, cam.height
    # A head at the picture's top edge, cut at the bottom (no feet).
    person = people_mod.Person(id="r1", box=(w * 0.4, 0.0, w * 0.6, h), feet=None, head=(w * 0.4, 0.0, w * 0.6, h * 0.2))
    monkeypatch.setattr(people_mod, "people_of", lambda *_a, **_k: [person])
    r = cam.ray((w * 0.5, 0.0))
    up = math.atan2(r[2], math.hypot(r[0], r[1]))
    assert up > 0
    got = heads_eye(shot, 1.5)
    most = HEAD_TOP_M["stand"] - HEAD_NEAR_M * math.tan(up)
    assert most < 1.5 - 0.05
    assert got is not None and abs(got[0] - max(0.3, most)) < 1e-6 and "アイレベルより上" in got[1]
    # Under it already: nothing to say.
    assert heads_eye(shot, max(0.3, most) - 0.1) is None


def test_heads_seen_under_the_eye_level_put_the_eye_over_them(monkeypatch):
    """r30: four rooms' eyes at 1.5 m, their rough's people's heads seen 13–28° down, "the rough draws the camera over
    their heads". A person with no feet, its shoulders SHOULDER_M across, says how far it stands and so the eye."""
    import json
    import math
    from pathlib import Path

    import name_blockout.people as people_mod
    from name_blockout.camera import fit_camera
    from name_blockout.locate import FIGURE_EYE_RANGE, HEAD_TOP_M, heads_eye, shoulders_far

    data = json.loads((Path(__file__).parent.parent / "examples" / "two-point" / "指示.json").read_text(encoding="utf-8"))
    shot = data["shots"][0]
    shot["camera"]["positionM"] = [0.0, -8.0, 1.5]
    cam = fit_camera(shot)
    w, h = cam.width, cam.height
    low = None
    for y in range(int(h) - 1, 0, -1):
        r = cam.ray((w * 0.5, y))
        if math.atan2(r[2], math.hypot(r[0], r[1])) < -math.radians(8):
            low = y
            break
    assert low is not None
    box = (w * 0.45, low * 0.9, w * 0.55, h)
    person = people_mod.Person(id="r1", box=box, feet=None, head=(box[0], box[1], box[2], box[1] + 0.2 * (h - box[1])))
    monkeypatch.setattr(people_mod, "people_of", lambda *_a, **_k: [person])
    r = cam.ray(((box[0] + box[2]) / 2, box[1]))
    down = -math.atan2(r[2], math.hypot(r[0], r[1]))
    want = min(HEAD_TOP_M["stand"] + shoulders_far(cam, box) * math.sin(down), FIGURE_EYE_RANGE[1])
    got = heads_eye(shot, 1.5)
    assert got is not None and abs(got[0] - want) < 1e-6 and "アイレベルより下" in got[1]
    # Over them already: nothing to say.
    assert heads_eye(shot, want) is None


def test_feet_outside_the_eyes_room_count_against_a_spot():
    inside, _ = L.feet_score(2, 0, 2)
    half_out, parts = L.feet_score(1, 0, 2, outside=1)
    assert half_out < inside and parts["feetOutside"] == 0.5
    # As much as feet on a thing: a person past the glass is no more right than one on a sofa.
    assert L.feet_score(1, 0, 2, outside=1)[0] == L.feet_score(1, 1, 2)[0]
    assert "feetOutside" not in L.feet_score(2, 0, 2)[1]


@needs_blender
def test_a_camera_does_not_stand_on_a_table():
    """r20–r22: 3811 and 3802's cameras stood over a round table and a desk, the eye measured from its top."""
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    from name_blockout.blender.locate import Place

    bpy.ops.wm.read_factory_settings(use_empty=True)
    meshes = []
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=5.0)
    floor = bpy.data.meshes.new("floor")
    bm.to_mesh(floor)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0.0, 0.0, 0.375)) @ Matrix.Diagonal((1.6, 1.0, 0.75, 1.0)))
    table = bpy.data.meshes.new("table")
    bm.to_mesh(table)
    for name, mesh in (("floor", floor), ("table", table)):
        o = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(o)
        meshes.append(o)
    place = Place(meshes)
    assert place.on_thing(Vector((0.0, 0.0, 1.5)), 0.0)  # over the table's middle
    assert place.on_thing(Vector((0.9, 0.0, 1.5)), 0.0)  # its edge, under the body
    assert not place.on_thing(Vector((2.0, 0.0, 1.5)), 0.0)  # beside it, on the floor

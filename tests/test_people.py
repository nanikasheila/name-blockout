# SPDX-License-Identifier: GPL-3.0-or-later
import math

import pytest
from conftest import needs_blender, shot_from_camera, true_camera

from name_blockout import people as P
from name_blockout.instruction import frame_of

FRAME = {"boxMm": [10.0, 20.0, 210.0, 120.0], "dpi": 100.0}


def test_people_from_the_rough():
    """A group standing in the panel has its feet at its bottom's middle; one cut by the panel's lower edge has none;
    a small mark is no person; a balloon's hand-written words are not either, nor its outline drawn round it."""
    shot = {
        "frame": FRAME,
        "rough": {
            "groupsMm": [
                [150, 40, 170, 100],  # standing: feet at (160, 100) mm
                [40, 60, 70, 120],  # cut by the lower edge
                [100, 50, 103, 53],  # a mark
                [181, 26, 189, 54],  # words in the balloon
                [15, 25, 200, 115],  # the whole rough, people and background together
                [110, 30, 145, 50],  # a line of words written by hand (wider than tall)
                [120, 30, 121, 90],  # a line
                [176, 22, 194, 70],  # a balloon's outline drawn round its typed words
            ]
        },
        "balloons": [{"boxMm": [180, 25, 190, 55]}],
    }
    frame = frame_of(FRAME)
    people = P.people_of(shot, frame)
    assert [p.id for p in people] == ["r1", "r2"]
    feet = frame.px((160, 100))
    assert people[0].feet == (round(feet[0], 6), round(feet[1], 6)) or math.dist(people[0].feet, feet) < 1e-6
    assert people[1].feet is None
    # The head: the top 30 % of the group.
    x0, y0, x1, y1 = people[0].head
    assert abs((y1 - y0) - 0.3 * (people[0].box[3] - people[0].box[1])) < 1e-6
    assert len(people[0].head_points()) == P.HEAD_RAYS[0] * P.HEAD_RAYS[1]


def test_a_figure_is_a_person_size():
    """The ray through a figure's top, over its feet, tells how tall it is: a figure drawn 3 m off stood on a floor 6
    m off is a giant; on the lawn outside the window, a tower."""
    eye = (0.0, 0.0, 1.5)
    # Feet 3 m ahead, the top ray rising to 1.65 m there.
    top = (1.0, 0.0, 0.05)
    assert abs(P.height_over(eye, (3.0, 0.0, 0.0), top) - 1.65) < 1e-6 and P.a_person(1.65)
    assert P.height_over(eye, (6.0, 0.0, 0.0), top) > 1.75
    assert not P.a_person(P.height_over(eye, (86.0, 0.0, 0.0), top))
    words = P.people_words([{"id": "r1", "heightM": 5.8}])
    assert "大きさが場所と合わない" in words and "5.8" in words
    hidden = P.people_words([{"id": "r2", "feetM": [1, 1, 0], "headCovered": 0.0, "bodyCovered": 0.7, "bodyInFront": ["wall"]}])
    assert "体の 70%" in hidden and "wall" in hidden


def test_room_for_a_person():
    # A chair 0.2 m from the feet is in the room; one 0.5 m off is not; a shelf above the head is not.
    assert P.in_room((0, 0), (0.2, -0.2, 0.0), (0.6, 0.2, 0.9), 0.0)
    assert not P.in_room((0, 0), (0.5, -0.2, 0.0), (0.9, 0.2, 0.9), 0.0)
    assert not P.in_room((0, 0), (-0.2, -0.2, 1.8), (0.2, 0.2, 2.2), 0.0)
    assert P.movable((0, 0, 0), (2.0, 0.9, 0.8)) and not P.movable((0, 0, 0), (6.0, 0.2, 2.6))
    words = P.people_words([{"id": "r1", "feetM": [1.5, 4.5, 0.1], "moved": ["sofa（1 個）"], "headCovered": 0.4, "inFront": ["table"]}])
    assert "sofa" in words and "table" in words and words.startswith("ラフの人物")


@needs_blender
def test_the_sofa_under_a_standing_person_is_taken_out(tmp_path):
    """The rough's person stands where the place has a sofa: the sofa goes (said so), the floor stays."""
    import bpy
    from test_locate import _room_blend

    from name_blockout.blender.people import make_room
    from name_blockout.camera import fit_camera

    _room_blend(tmp_path / "素材")
    frame = frame_of(FRAME)
    w, h = frame.width, frame.height
    truth = true_camera(w, h, 520.0, 35.0, 0.0, 0.0, (w / 2, h / 2))
    shot = shot_from_camera(truth, 2)
    sofa = (1.5, 4.5, 0.1)
    for axes in (["+X", "+Y"], ["+Y", "-X"], ["-X", "-Y"], ["-Y", "+X"]):
        shot.update({"camera": {"positionM": [5.6, 5.6, 1.2]}, "place": {"asset": "離れ", "axes": axes}})
        cam = fit_camera(shot)
        q = cam.project(sofa)
        if q and 0 < q[0] < w and 0 < q[1] < h * 0.9:
            break
    else:
        raise AssertionError("the sofa is not in view")
    top = frame.mm((q[0], q[1] - 0.4 * h))
    feet = frame.mm(q)
    shot["rough"] = {"groupsMm": [[feet[0] - 6, top[1], feet[0] + 6, feet[1]]]}
    place = [o for o in bpy.data.objects if o.type == "MESH"]
    found = make_room({}, {"place": place}, shot)
    assert len(found) == 1 and found[0]["id"] == "r1", found
    assert found[0].get("onThing") == "sofa", found
    assert found[0]["moved"] == ["sofa（1 個）"]
    assert abs(found[0]["feetM"][2] - 0.1) < 1e-3
    assert len(bpy.data.objects["sofa"].data.vertices) == 0
    assert len(bpy.data.objects["floor"].data.vertices) == 8


@needs_blender
def test_many_desk_tops_are_no_ground():
    """A classroom's desks in one mesh (36 tops 0.6 × 0.45 m, 1.1 × 0.95 m apart) are not a ground; a lot is."""
    from name_blockout.blender.scene import largest_patch

    tops = [(1.1 * i, 0.95 * j, 1.1 * i + 0.6, 0.95 * j + 0.45) for i in range(6) for j in range(6)]
    assert largest_patch(tops, (0, 0, 6.1, 5.2)) < 1.0
    tiles = [(x, y, x + 1, y + 1) for x in range(5) for y in range(5)]  # a terrace laid in 1 m tiles
    assert abs(largest_patch(tiles, (0, 0, 5, 5)) - 25.0) < 1.0


def test_a_note_written_in_the_panel_is_no_person():
    # r2 (panel3796): a note in a row of three groups, the widest a line of words; one letter of it alone is narrow
    # enough to be a figure, and was read as a person 6.3 m tall.
    row = [[217.09, 80.77, 242.07, 95.21], [199.92, 81.55, 212.41, 98.72], [158.74, 83.5, 192.87, 101.32]]
    assert P.writing(row) == {0, 1, 2}
    # Two people side by side, one tall and one sitting, next to a wide thing that is not as tall: people.
    people = [[10.0, 10.0, 20.0, 40.0], [22.0, 25.0, 32.0, 40.0], [34.0, 30.0, 80.0, 40.0]]
    assert P.writing(people) == {2}


@needs_blender
def test_a_movable_thing_before_a_face_is_taken_out(tmp_path):
    """r7: a chair's back over a seated girl's face in three classroom panels. A movable thing between the eye and
    the head of the rough's person goes (said so); the walls stay."""
    import bpy
    from test_locate import _room_blend

    from name_blockout.blender.people import make_room
    from name_blockout.camera import fit_camera

    _room_blend(tmp_path / "素材")
    frame = frame_of(FRAME)
    w, h = frame.width, frame.height
    truth = true_camera(w, h, 520.0, 35.0, 0.0, 0.0, (w / 2, h / 2))
    shot = shot_from_camera(truth, 2)
    feet_at = (1.5, 4.5, 0.1)
    for axes in (["+X", "+Y"], ["+Y", "-X"], ["-X", "-Y"], ["-Y", "+X"]):
        shot.update({"camera": {"positionM": [5.6, 5.6, 1.2]}, "place": {"asset": "離れ", "axes": axes}})
        cam = fit_camera(shot)
        q = cam.project(feet_at)
        if q and 0 < q[0] < w and 0 < q[1] < h * 0.9:
            break
    head = cam.project((1.5, 4.5, 1.7))
    shot["rough"] = {"groupsMm": [[frame.mm(q)[0] - 6, frame.mm(head)[1], frame.mm(q)[0] + 6, frame.mm(q)[1]]]}
    # A screen (1.9 m tall, small enough to move) halfway from the eye to the person.
    mid = ((5.6 + 1.5) / 2, (5.6 + 4.5) / 2)
    mesh = bpy.data.meshes.new("partition")
    verts = [(mid[0] + sx * 0.3, mid[1] + sy * 0.3, 0.1 + sz * 1.9) for sx in (-1, 1) for sy in (-1, 1) for sz in (0, 1)]
    mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("partition", mesh))
    bpy.context.view_layer.update()
    place = [o for o in bpy.data.objects if o.type == "MESH"]
    found = make_room({}, {"place": place}, shot)
    assert "partition（1 個、顔の前）" in found[0]["moved"], found
    assert len(bpy.data.objects["partition"].data.vertices) == 0
    assert found[0]["headCovered"] == 0.0 and len(bpy.data.objects["wall_n"].data.vertices) == 8
    # A pot plant behind the head (r9: dark leaves behind a face, not in the rough): taken out too; a table there
    # would stay.
    away = (1.5 - 5.6, 4.5 - 5.6)
    n = math.hypot(*away)
    at = (1.5 + away[0] / n * 0.9, 4.5 + away[1] / n * 0.9)
    mesh = bpy.data.meshes.new("pot_plant")
    verts = [(at[0] + sx * 0.3, at[1] + sy * 0.3, 0.1 + sz * 2.0) for sx in (-1, 1) for sy in (-1, 1) for sz in (0, 1)]
    mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("pot_plant", mesh))
    bpy.context.view_layer.update()
    found = make_room({}, {"place": [o for o in bpy.data.objects if o.type == "MESH"]}, shot)
    assert "pot_plant（1 個、顔の後ろ）" in found[0]["moved"], found
    assert "頭のまわり" in P.people_words([{"id": "r1", "moved": ["pot_plant（1 個、顔の後ろ）"]}])
    # A low pot plant behind the body (under the head: r13, a big pot plant over a standing man's legs): taken out
    # within PLANT_BEHIND_M of the feet, kept farther off.
    for name, back in (("low_plant", 0.9), ("far_plant", 3.5)):
        at = (1.5 + away[0] / n * back, 4.5 + away[1] / n * back)
        mesh = bpy.data.meshes.new(name)
        verts = [(at[0] + sx * 0.3, at[1] + sy * 0.3, 0.1 + sz * 0.9) for sx in (-1, 1) for sy in (-1, 1) for sz in (0, 1)]
        mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, mesh))
    bpy.context.view_layer.update()
    found = make_room({}, {"place": [o for o in bpy.data.objects if o.type == "MESH"]}, shot)
    assert len(bpy.data.objects["low_plant"].data.vertices) == 0, found
    assert len(bpy.data.objects["far_plant"].data.vertices) == 8, found


@needs_blender
def test_a_figure_cut_by_the_panel_has_its_near_clutter_taken_out(tmp_path):
    """r11: a chair's back and a box where two close figures (no feet: cut by the panel's lower edge) are drawn. A
    movable thing the rays through such a figure's head meet within CUT_FIGURE_REACH_M goes."""
    import bpy
    from mathutils import Vector
    from test_locate import _room_blend

    from name_blockout.blender.people import make_room
    from name_blockout.camera import fit_camera

    _room_blend(tmp_path / "素材")
    frame = frame_of(FRAME)
    w, h = frame.width, frame.height
    truth = true_camera(w, h, 520.0, 35.0, 0.0, 0.0, (w / 2, h / 2))
    shot = shot_from_camera(truth, 2)
    sofa = (1.5, 4.5, 0.1)
    for axes in (["+X", "+Y"], ["+Y", "-X"], ["-X", "-Y"], ["-Y", "+X"]):
        shot.update({"camera": {"positionM": [5.6, 5.6, 1.2]}, "place": {"asset": "離れ", "axes": axes}})
        cam = fit_camera(shot)
        q = cam.project(sofa)
        if q and 0 < q[0] < w and 0 < q[1] < h * 0.9:
            break
    # A bust: from 40 % of the panel's height down to its lower edge, in its middle.
    x0, y0 = frame.mm((w * 0.42, h * 0.4))
    x1, y1 = frame.mm((w * 0.58, h))
    shot["rough"] = {"groupsMm": [[x0, y0, x1, y1]]}
    # A small screen 2.5 m along the ray through the head.
    head = Vector(cam.ray((w * 0.5, h * 0.45))).normalized()
    mid = Vector(cam.position) + head * 2.5
    mesh = bpy.data.meshes.new("screen")
    verts = [(mid.x + sx * 0.3, mid.y + sy * 0.3, mid.z - 0.8 + sz * 1.2) for sx in (-1, 1) for sy in (-1, 1) for sz in (0, 1)]
    mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("screen", mesh))
    bpy.context.view_layer.update()
    place = [o for o in bpy.data.objects if o.type == "MESH"]
    found = make_room({}, {"place": place}, shot)
    assert any(m.startswith("screen") for m in found[0].get("moved", [])), found
    assert len(bpy.data.objects["screen"].data.vertices) == 0


@needs_blender
def test_a_wall_or_a_hidden_glass_wall_keeps_feet_on_its_own_side():
    import bmesh
    import bpy
    from mathutils import Vector

    from name_blockout.blender.locate import Place, hidden_tree
    from name_blockout.blender.people import _walled

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("家")
    bpy.context.scene.collection.children.link(coll)

    def box(name, lo, hi):
        bm = bmesh.new()
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r["verts"]:
            v.co = Vector([(lo[k] + hi[k]) / 2 + v.co[k] * (hi[k] - lo[k]) for k in range(3)])
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        obj = bpy.data.objects.new(name, mesh)
        coll.objects.link(obj)
        return obj

    box("floor", (-10, -10, -0.1), (10, 10, 0.0))
    box("desk", (2.0, -1.0, 0.0), (2.6, 1.0, 0.75))
    # A glass wall at x = 4, from the floor to 2.5 m, that the file hides from its renders (kept aside: nb_hidden).
    glass = box("glass_wall", (4.0, -10, 0.0), (4.02, 10, 2.5))
    glass.hide_render = True
    coll["nb_hidden"] = ["glass_wall"]
    coll.objects.unlink(glass)
    bpy.context.view_layer.update()
    eye = Vector((0.0, 0.0, 1.5))
    hidden = hidden_tree()
    # Past the desk: in the room. Past the glass: outside it, however it is hidden.
    assert not _walled(eye, Vector((3.2, 0.0, 0.0)), 0.0, hidden)
    assert _walled(eye, Vector((6.0, 0.0, 0.0)), 0.0, hidden)
    assert not _walled(eye, Vector((6.0, 0.0, 0.0)), 0.0, None)
    place = Place([o for o in coll.all_objects if o.type == "MESH"])
    assert place.walled_off(eye, Vector((6.0, 0.5, 0.0))) and not place.walled_off(eye, Vector((3.2, 0.5, 0.0)))


def test_a_plants_pot_is_the_small_thing_under_its_foot():
    from name_blockout.people import pot_under

    plant = ((2.8, -4.2, 0.45), (3.7, -3.3, 1.4))
    assert pot_under((3.0, -4.0, 0.0), (3.5, -3.5, 0.45), *plant)  # the pot it stands in
    assert not pot_under((1.0, -6.0, 0.0), (5.0, -2.0, 0.45), *plant)  # a low table far wider than it
    assert not pot_under((3.0, -4.0, 0.0), (3.5, -3.5, 0.1), *plant)  # a mat on the floor, well under its foot
    assert not pot_under((5.0, -4.0, 0.0), (5.4, -3.6, 0.45), *plant)  # another pot beside it


def test_a_figure_with_no_feet_stands_where_its_head_is_a_person_s_height():
    from name_blockout.people import BODY_M, GUESS_MOST_M, cut_feet

    eye = (0.0, 0.0, 2.24)
    # A ray 20° down: the head at BODY_M over the floor (z 0) (2.24 − 1.6) / tan 20° = 1.76 m off.
    import math

    ray = (math.cos(math.radians(20)), 0.0, -math.sin(math.radians(20)))
    x, y, z = cut_feet(eye, ray, 0.0)
    assert abs(x - (2.24 - BODY_M) / math.tan(math.radians(20))) < 1e-6 and y == 0.0 and z == 0.0
    # Level or up: no guess; nor beyond GUESS_MOST_M.
    assert cut_feet(eye, (1.0, 0.0, 0.0), 0.0) is None
    assert cut_feet((0.0, 0.0, 1.5), ray, 0.0) is None
    shallow = (1.0, 0.0, -0.001)
    assert cut_feet(eye, shallow, 0.0) is None and (2.24 - BODY_M) / 0.001 > GUESS_MOST_M
    # Seated (SIT_BODY_M): farther than a standing one by the same head, at the desk and not before it (r34 3794:
    # two seated pupils' circles over their desk and chair).
    from name_blockout.people import SIT_BODY_M, people_of

    sat = cut_feet(eye, ray, 0.0, SIT_BODY_M)
    assert abs(sat[0] - (2.24 - SIT_BODY_M) / math.tan(math.radians(20))) < 1e-6 and sat[0] > x
    from name_blockout.instruction import frame_of

    frame = frame_of({"boxMm": [0, 0, 100, 60], "dpi": 100})
    shot = {"rough": {"people": [{"boxMm": [10, 5, 30, 50], "feet": False, "sit": True}, {"boxMm": [50, 5, 70, 55]}]}}
    assert [(p.sit, p.feet is None) for p in people_of(shot, frame)] == [(True, True), (False, False)]


def test_a_figure_cut_by_the_panel_s_top_has_no_head_to_go_by():
    from name_blockout.people import head_cut

    assert head_cut((10.0, 0.0, 200.0, 900.0), 946.0) and head_cut((10.0, 20.0, 200.0, 900.0), 946.0)
    assert not head_cut((600.0, 613.0, 900.0, 946.0), 946.0)


@needs_blender
def test_a_movable_thing_filling_the_panel_right_before_the_eye_is_taken_out(tmp_path):
    """r26 3811: a sofa's back 1.9 m before the eye over a third of the panel, in no rough. A movable thing that near
    filling NEAR_CLUTTER_SHARE of the panel goes (said so), when there is a rough; the walls stay; with no rough,
    nothing goes."""
    import bpy
    from mathutils import Vector
    from test_locate import _room_blend

    from name_blockout.blender.people import clear_near
    from name_blockout.camera import fit_camera

    _room_blend(tmp_path / "素材")
    frame = frame_of(FRAME)
    w, h = frame.width, frame.height
    truth = true_camera(w, h, 520.0, 35.0, 0.0, 0.0, (w / 2, h / 2))
    shot = shot_from_camera(truth, 2)
    shot.update({"camera": {"positionM": [5.6, 5.6, 1.2]}, "place": {"asset": "離れ", "axes": ["-X", "-Y"]}})
    cam = fit_camera(shot)
    # A screen 1 m wide and 1.9 m tall, 1.2 m along the view from the eye.
    ahead = Vector(cam.ray((w / 2, h / 2))).normalized()
    mid = Vector(cam.position) + ahead * 1.2
    mesh = bpy.data.meshes.new("screen")
    verts = [(mid.x + sx * 0.5, mid.y + sy * 0.5, 0.1 + sz * 1.9) for sx in (-1, 1) for sy in (-1, 1) for sz in (0, 1)]
    mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    bpy.context.scene.collection.objects.link(bpy.data.objects.new("screen", mesh))
    bpy.context.view_layer.update()
    place = [o for o in bpy.data.objects if o.type == "MESH"]
    assert clear_near({}, {"place": place}, shot) == []  # no rough: as it is
    assert len(bpy.data.objects["screen"].data.vertices) == 8
    shot["rough"] = {"groupsMm": [[10.0, 10.0, 20.0, 40.0]]}
    said = clear_near({}, {"place": place}, shot)
    assert len(said) == 1 and said[0].startswith("screen（カメラの前"), said
    assert len(bpy.data.objects["screen"].data.vertices) == 0
    assert all(len(bpy.data.objects[n].data.vertices) == 8 for n in ("wall_n", "floor"))


def test_the_people_someone_who_read_the_rough_gave_come_first():
    """When the rough's lines touch (people, desks and the border one group, r29: nobody found in 14 panels of 21),
    the boxes a reader of the rough gave are the people; an empty list is a rough with nobody in it."""
    shot = {
        "frame": FRAME,
        "rough": {
            "groupsMm": [[15, 25, 200, 115]],
            "people": [{"boxMm": [150, 40, 170, 100]}, {"boxMm": [40, 60, 70, 125]}],
        },
    }
    frame = frame_of(FRAME)
    assert P.people_of({**shot, "rough": {"groupsMm": [[15, 25, 200, 115]]}}, frame) == []
    people = P.people_of(shot, frame)
    assert [p.id for p in people] == ["r1", "r2"]
    assert math.dist(people[0].feet, frame.px((160, 100))) < 1e-6
    assert people[1].feet is None  # cut by the panel's lower edge (its box reaches past it)
    assert people[1].box[3] == frame.height
    assert P.people_of({**shot, "rough": {"groupsMm": [[150, 40, 170, 100]], "people": []}}, frame) == []
    # Feet a desk hides: no feet, though the box ends inside the panel.
    behind = P.people_of({**shot, "rough": {"people": [{"boxMm": [150, 40, 170, 80], "feet": False}]}}, frame)
    assert len(behind) == 1 and behind[0].feet is None


def test_a_thing_resting_on_a_taken_one_goes_with_it():
    """r30 3862: two desks taken out of a person's way, a bag left floating at 0.65–0.9 m over the floor."""
    from name_blockout.people import rests_on

    desk = ((6.4, 5.7, 0.0), (7.1, 6.3, 0.72))
    assert rests_on((6.6, 5.9, 0.72), (6.85, 6.1, 0.97), *desk)
    # Beside it, or over it but not on it (a lamp hanging over the desk): it stays.
    assert not rests_on((7.3, 5.9, 0.72), (7.5, 6.1, 0.97), *desk)
    assert not rests_on((6.6, 5.9, 1.6), (6.85, 6.1, 1.9), *desk)


def test_the_desk_a_seated_figure_is_at_stays():
    """r32 3862: the desks before a seated pupil were taken out as things before its face."""
    from name_blockout.people import own_place

    guess = (6.4, 7.3, 0.0)
    assert own_place((5.9, 6.8, 0.0), (6.5, 7.2, 0.75), guess)  # its desk
    assert not own_place((3.0, 6.8, 0.0), (3.6, 7.2, 0.75), guess)  # a desk 2.8 m off
    assert not own_place((5.9, 6.8, 0.0), (6.5, 7.2, 1.8), guess)  # a tall shelf beside it
    assert not own_place((5.9, 6.8, 0.0), (6.5, 7.2, 0.75), None)


@needs_blender
def test_a_spot_past_an_open_wall_comes_back_into_the_room(tmp_path):
    """r33 3793: the window wall has no pane, so the wall test's rays pass; the spot past it has no roof over it."""
    import bpy
    from mathutils import Vector
    from test_locate import _room_blend

    from name_blockout.blender.people import _into_the_room, _left_the_room

    _room_blend(tmp_path)
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "room.blend"))
    # The west wall gone (all open, as a wall of windows with no panes), and the roof's eaves past it.
    bpy.data.objects.remove(bpy.data.objects["wall_w"])
    bpy.data.objects.remove(bpy.data.objects["roof"])
    bpy.context.view_layer.update()
    eye = Vector((4.0, 2.0, 1.5))
    out = Vector((-1.5, 2.0, 0.1))
    assert _left_the_room(eye, out, 0.1)
    assert not _left_the_room(eye, Vector((1.0, 2.0, 0.1)), 0.1)
    spot = _into_the_room(eye, out, 0.1)
    assert spot is not None and 0.0 < spot[0] < 0.5 and abs(spot[1] - 2.0) < 1e-6


def test_a_seated_figure_is_guessed_on_the_nearest_chair_not_on_the_desk():
    desk = ((0.93, 1.98, 0.0), (1.57, 2.42, 0.71))
    chairs = [((1.05, 1.54, 0.0), (1.45, 1.94, 0.8)), ((1.05, 2.49, 0.0), (1.45, 2.89, 0.8))]
    # Guessed 0.13 m from the desk's middle: the chair behind it, 0.37 m off, not the one 0.58 m off.
    seat = P.nearest_seat([desk, *chairs], (1.223, 2.321), 0.0)
    assert seat == pytest.approx((1.25, 2.69, 0.0))
    assert not P.seat_like(*desk, 0.0) and P.seat_like(*chairs[0], 0.0)
    # A seat taken goes to the next one; none within reach, none.
    assert P.nearest_seat(chairs, (1.223, 2.321), 0.0, taken=[seat]) == pytest.approx((1.25, 1.74, 0.0))
    assert P.nearest_seat(chairs, (5.0, 5.0), 0.0) is None
    # As far as 2 m (r36 3793: 1.5 m from the window wall to the chair), but only where the figure is drawn.
    assert P.nearest_seat(chairs, (1.25, 0.2), 0.0) == pytest.approx((1.25, 1.74, 0.0))
    assert P.nearest_seat(chairs, (1.25, 0.8), 0.0, keep=lambda mid: mid[1] > 2.0) == pytest.approx((1.25, 2.69, 0.0))
    assert P.nearest_seat(chairs, (1.25, 0.8), 0.0, keep=lambda mid: False) is None

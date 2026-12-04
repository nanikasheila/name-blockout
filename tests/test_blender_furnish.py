# SPDX-License-Identifier: GPL-3.0-or-later
"""A place's boxes of furniture replaced by the kit's models, and the kit's models added (blender/furnish.py), on
synthetic meshes only."""

from conftest import needs_blender


@needs_blender
def test_a_wall_of_cupboards_is_replaced_and_models_are_added_on_the_floor_not_the_ceiling(tmp_path):
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    from name_blockout.blender.furnish import furnish

    bpy.ops.wm.read_factory_settings(use_empty=True)
    # The kit's model: a cupboard 0.4 × 0.25 × 0.85 m, standing on its file's origin, written to its own file.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, 0, 0.5)) @ Matrix.Diagonal((0.4, 0.25, 0.85, 1.0)))
    mesh = bpy.data.meshes.new("cupboard")
    bm.to_mesh(mesh)
    cupboard = bpy.data.objects.new("cupboard", mesh)
    bpy.data.libraries.write(str(tmp_path / "cupboard.blend"), {cupboard}, fake_user=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # The place: a room 20 × 10 × 4.2 m (floor and ceiling), and its furniture: a wall of cupboards 6 m long as one
    # box. Each mesh moved off by its object, as a place's file may keep it (its points at +1000, the object at −1000).
    coll = bpy.data.collections.new("place")
    bpy.context.scene.collection.children.link(coll)
    objs = []
    for name, boxes in (
        ("room", (((4.0, 5.0, -0.1), (20.0, 10.0, 0.2)), ((4.0, 5.0, 4.3), (20.0, 10.0, 0.2)))),
        ("furniture", (((10.0, 0.225, 1.2), (6.0, 0.45, 2.4)),)),
    ):
        bm = bmesh.new()
        for (x, y, z), size in boxes:
            bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((x + 1000.0, y, z)) @ Matrix.Diagonal((*size, 1.0)))
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        obj = bpy.data.objects.new(name, mesh)
        obj.location.x = -1000.0
        coll.objects.link(obj)
        objs.append(obj)
    room, furniture = objs
    model = {"name": "kit:cupboard", "file": str(tmp_path / "cupboard.blend"), "objects": ["cupboard"], "sizeM": [0.4, 0.25, 0.85]}
    entries = [
        {"kit": "kit:cupboard", "atM": [7.375, 0.225], "sizeM": [0.75, 0.45, 0.8], "model": model},
        {"kit": "kit:cupboard", "atM": [8.125, 0.225, 0.8], "sizeM": [0.75, 0.45, 0.8], "add": True, "model": model},
        {"kit": "kit:cupboard", "atM": [2.0, 5.0], "add": True, "model": model},
    ]
    done = furnish(coll, entries)
    assert [d["replaced"] for d in done] == [True, False, False]
    # The wall of cupboards went (6 m long: a thing, not a wall of the room); the room's floor and ceiling stay.
    assert [round(v, 2) for v in done[0]["boxM"][0]] == [7.0, 0.0, 0.0] and round(done[0]["boxM"][1][0], 2) == 13.0
    assert len(furniture.data.polygons) == 0 and len(room.data.polygons) == 12
    bpy.context.view_layer.update()

    def box(n):
        objs = [o for o in coll.all_objects if o.name.startswith(f"NB_furnish_{n}_") and o.type == "MESH"]
        pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
        return [round(min(p[k] for p in pts), 3) for k in range(3)], [round(max(p[k] for p in pts), 3) for k in range(3)]

    # Each fills the box the note gives, where it says; the one added without a height stands on the floor (0), not
    # on the ceiling's top (4.4).
    assert box(0) == ([7.0, 0.0, 0.0], [7.75, 0.45, 0.8])
    assert box(1) == ([7.75, 0.0, 0.8], [8.5, 0.45, 1.6])
    lo, hi = box(2)
    assert lo[2] == 0.0 and abs(hi[2] - 0.85) < 1e-3


@needs_blender
def test_things_standing_on_one_rug_are_each_their_own_piece():
    import bmesh
    import bpy
    from mathutils import Matrix

    from name_blockout.blender.people import pieces

    bpy.ops.wm.read_factory_settings(use_empty=True)
    # A rug 6 × 2.6 m, 1 cm thick, and on it a sofa (a seat and its back, touching: one thing) and a chair.
    bm = bmesh.new()
    for (x, y, z), size in (
        ((0.0, 0.0, 0.005), (6.0, 2.6, 0.01)),
        ((-1.0, 0.5, 0.25), (2.4, 0.9, 0.5)),
        ((-1.0, 0.9, 0.6), (2.4, 0.2, 0.4)),
        ((2.0, -0.5, 0.4), (0.8, 0.8, 0.8)),
        # …and a plant on the chair: two flat leaves, touching each other and the chair (a leaf is flat, not a rug).
        ((2.0, -0.5, 0.805), (0.3, 0.2, 0.01)),
        ((2.25, -0.5, 0.815), (0.3, 0.2, 0.01)),
    ):
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((x, y, z)) @ Matrix.Diagonal((*size, 1.0)))
    mesh = bpy.data.meshes.new("furniture")
    bm.to_mesh(mesh)
    obj = bpy.data.objects.new("furniture", mesh)
    bpy.context.scene.collection.objects.link(obj)
    found = sorted((round(p["max"].x - p["min"].x, 2), round(p["max"].z - p["min"].z, 2)) for p in pieces(obj))
    # Not one 6 m piece: the rug, the sofa (2.4 m, its back joined to its seat) and the chair with its leaves, each
    # apart.
    assert found == [(0.8, 0.82), (2.4, 0.8), (6.0, 0.01)]

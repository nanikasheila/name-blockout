# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
from conftest import needs_blender

from name_blockout import walldress as W


def _wall(length_m: float, height_m: float = 2.6, key: int = 0) -> W.Wall:
    return W.Wall(free=np.ones((int(height_m / W.CELL_M), int(length_m / W.CELL_M)), dtype=bool), key=key)


def test_a_long_bare_wall_gets_a_thing_every_few_metres_and_one_clock_in_the_room():
    walls = [_wall(8.0, key=1), _wall(5.0, key=2)]
    hung = W.arrange(walls, "school")
    clocks = [h for h in hung if h.kind.startswith("clock")]
    assert len(clocks) == 1 and clocks[0].wall == 0  # on the widest wall
    on_long = [h for h in hung if h.wall == 0 and not h.kind.startswith("clock")]
    assert len(on_long) == int(8.0 // W.HUNG_EVERY_M)
    assert all(h.kind in ("notice", "picture") for h in on_long)
    # None overlaps another on the same wall.
    for a in hung:
        for b in hung:
            if a is not b and a.wall == b.wall:
                apart_u = abs(a.u - b.u) >= (a.width + b.width) / 2
                apart_v = abs(a.v - b.v) >= (a.height + b.height) / 2
                assert apart_u or apart_v


def test_nothing_hangs_where_the_wall_is_not_bare():
    wall = _wall(3.0)
    wall.free[:, :] = False
    wall.free[:, 10:13] = True  # a strip too narrow for anything
    assert W.arrange([wall], "office") == []


def test_a_window_in_the_middle_leaves_room_on_its_sides():
    wall = _wall(6.0)
    wall.free[9:22, 20:40] = False  # a window 2 m wide, 0.9–2.2 m up
    hung = [h for h in W.arrange([wall], "home") if not h.kind.startswith("clock")]
    assert hung
    for h in hung:
        assert h.u + h.width / 2 <= 2.0 + 1e-6 or h.u - h.width / 2 >= 4.0 - 1e-6


def test_the_same_walls_are_dressed_the_same():
    walls = [_wall(7.0, key=5), _wall(4.0, key=9)]
    assert W.arrange(walls, "home") == W.arrange([_wall(7.0, key=5), _wall(4.0, key=9)], "home")


def test_skirting_runs_along_the_floor_where_the_wall_is_bare_and_sockets_sit_in_it():
    wall = _wall(8.0, key=3)
    wall.free[:, 30:40] = False  # a door 1 m wide
    strips = W.skirting([wall])
    runs = [s for s in strips if s.kind == "skirting"]
    assert [(s.u0, s.u1) for s in runs] == [(0.0, 3.0), (4.0, 8.0)]
    sockets = [s for s in strips if s.kind == "socket"]
    assert sockets and all(0.0 < s.u0 < 3.0 or 4.0 < s.u0 < 8.0 for s in sockets)
    assert all(abs(s.v - W.SOCKET_AT_M) < 1e-9 for s in sockets)


def test_a_short_run_gets_no_skirting():
    wall = _wall(0.3)
    assert W.skirting([wall]) == []


@needs_blender
def test_a_rooms_walls_are_dressed_and_a_wall_under_the_sky_is_not():
    import json

    import bmesh
    import bpy
    from mathutils import Vector

    from name_blockout.blender.walldress import dress_walls, find_walls

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("教室")
    bpy.context.scene.collection.children.link(coll)

    def box(name, lo, hi, inward=False):
        bm = bmesh.new()
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r["verts"]:
            v.co = Vector([(lo[k] + hi[k]) / 2 + v.co[k] * (hi[k] - lo[k]) for k in range(3)])
        if inward:
            bmesh.ops.reverse_faces(bm, faces=bm.faces)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        obj = bpy.data.objects.new(name, mesh)
        coll.objects.link(obj)
        return obj

    # A room 8 × 6 m, 2.8 m high, seen from inside (its faces look in), a shelf 2 m long against its north wall,
    # and a garden wall outside it under the sky.
    box("room", (0.0, 0.0, 0.0), (8.0, 6.0, 2.8), inward=True)
    box("shelf", (1.0, 5.6, 0.0), (3.0, 6.0, 2.0))
    box("garden_wall", (12.0, 0.0, 0.0), (12.2, 6.0, 2.0))
    box("garden", (10.0, -2.0, -0.1), (16.0, 8.0, 0.0))
    bpy.context.view_layer.update()
    meshes = [o for o in coll.objects]
    walls = find_walls(meshes, (4.0, 3.0, 1.5))
    normals = sorted((round(w["normal"].x), round(w["normal"].y)) for w in walls)
    assert normals == [(-1, 0), (0, -1), (0, 1), (1, 0)], normals  # the room's four, not the garden wall's
    north = next(w for w in walls if round(w["normal"].y) == -1)
    # Before the shelf (x 1–3 m, up to 2 m) the north wall is not bare; above it and beside it, it is.
    us = [w["along"].dot(Vector((x, 6.0, 0.0))) - w["along"].dot(north["origin"]) for x in (2.0, 5.0) for w in [north]]
    col_shelf, col_bare = (int(u / 0.1) for u in us)
    assert not north["free"][10, col_shelf] and north["free"][22, col_shelf] and north["free"][10, col_bare]
    done = dress_walls(coll, (4.0, 3.0, 1.5), ("教室",))
    kinds = [d["kind"] for d in done]
    assert kinds.count("clock") == 1 and "notice" in kinds and "socket" in kinds, kinds
    assert json.loads(coll["nb_wall_things"]) == done
    things = [o for o in coll.objects if o.name.startswith("NB_wall_")]
    assert things and all(0.0 <= o.matrix_world.translation.x <= 8.0 for o in things)
    # Each hangs on its wall, within the room (not inside the wall or out in the air).
    for o in things:
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        assert all(-0.01 <= p.x <= 8.01 and -0.01 <= p.y <= 6.01 and 0.0 <= p.z <= 2.8 for p in pts), o.name

# SPDX-License-Identifier: GPL-3.0-or-later
"""The things on a room's walls (walldress.py chooses; here the walls are found, their bare surface measured and
the things made).

A wall is a group of the place's faces standing upright in one plane, at least WALL_AREA_M2 and WALL_HIGH_M high,
with a ceiling over the room before it and a floor under it (a house's outer wall under its eaves is not one: the
room side has a ceiling a metre out too). Its bare surface is measured in cells: a cell is free where a ray from
FRONT_M before the wall meets the wall itself there first (nothing stands before it, and it is no window or door).
"""

from __future__ import annotations

import json
import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from .. import props as PR
from .. import walldress as W

#: A face stands upright when its normal's z is under this.
UPRIGHT_NZ = 0.05
WALL_AREA_M2 = 2.0
WALL_HIGH_M = 1.8
#: Rays from this far before the wall (m) to tell its bare surface (from inside a cupboard set flush against the
#: wall, a nearer ray would meet the wall behind it).
FRONT_M = 0.8
#: A cell is not bare where something stands out of the wall across it, met this far before the wall (m): farther
#: out than what is hung on a wall is thick.
PROUD_M = 0.06
#: Walls farther than this from the eye (m) are not dressed (a large house's far rooms).
REACH_M = 25.0
#: The room before a wall: a ceiling over these points before it (m out), at most CEILING_M over the floor.
ROOM_OUT_M = (0.5, 1.0)
CEILING_M = 5.0
#: A wall reaches within this (m) of its room's floor and ceiling.
FULL_SLACK_M = 0.3
#: How thick each thing stands out of the wall (m).
DEPTH = {
    "notice": 0.02,
    "notice_small": 0.02,
    "picture": 0.03,
    "picture_small": 0.03,
    "calendar": 0.004,
    "clock": 0.04,
    "clock_small": 0.04,
}
#: The materials made for them, named so that materials.py tells their tones (paper white, a cork board and a
#: frame wood, a clock's rim black).
MATS = {"paper": "nb_wall_paper", "wood": "nb_wall_wood", "cork": "nb_wall_cork", "black": "nb_wall_黒い塗装"}


#: A doorway with nothing of the place within this (m) behind it gets a door, shut: a place made of one room shows,
#: through its doorway, the far skyline and the bare ground the tool sets round it (r40, three readers: "the tones in
#: the doorway: the next room or a window, not to be told"; 2026-12-08, the door alone against the same picture:
#: three of three, "a shut door at a glance").
DOOR_BEYOND_M = 4.0
DOOR_THICK_M = 0.04


def _plane_groups(meshes) -> dict:
    groups: dict = {}
    for o in meshes:
        m = o.matrix_world
        turn = m.to_3x3()
        for poly in o.data.polygons:
            n = (turn @ poly.normal).normalized()
            if abs(n.z) >= UPRIGHT_NZ or poly.area < 0.01:
                continue
            c = m @ poly.center
            ang = round(math.degrees(math.atan2(n.y, n.x))) % 360
            nh = Vector((math.cos(math.radians(ang)), math.sin(math.radians(ang)), 0.0))
            d = round(nh.dot(c) / 0.02)
            key = (ang, d)
            g = groups.setdefault(key, {"area": 0.0, "pts": [], "objects": set()})
            g["objects"].add(o.name)
            sc = m.to_scale()
            g["area"] += poly.area * abs(sc.x * sc.y * sc.z) ** (2.0 / 3.0)
            g["pts"] += [m @ o.data.vertices[i].co for i in poly.vertices]
    return groups


def _hit(scene, dg, origin, direction, dist):
    ok, loc, normal, index, obj, _m = scene.ray_cast(dg, origin, direction, distance=dist)
    return (loc, normal, index, obj) if ok else None


def _glassy(obj, index) -> bool:
    try:
        slot = obj.material_slots[obj.data.polygons[index].material_index].material
    except (IndexError, AttributeError):
        return False
    name = (slot.name if slot else "").lower()
    return any(w in name for w in ("glass", "window", "ガラス", "窓"))


def find_walls(meshes, eye) -> list[dict]:
    """The room walls among `meshes` near the eye: {origin (floor, u = 0), along, normal, free, key}."""
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    up, down = Vector((0.0, 0.0, 1.0)), Vector((0.0, 0.0, -1.0))
    walls = []
    for (ang, d), g in sorted(_plane_groups(meshes).items()):
        pts = g["pts"]
        zs = [p.z for p in pts]
        if g["area"] < WALL_AREA_M2 or max(zs) - min(zs) < WALL_HIGH_M:
            continue
        n = Vector((math.cos(math.radians(ang)), math.sin(math.radians(ang)), 0.0))
        along = Vector((-n.y, n.x, 0.0))
        us = [along.dot(p) for p in pts]
        u0, u1 = min(us), max(us)
        base = n * (d * 0.02)
        mid = base + along * ((u0 + u1) / 2)
        floor = None
        ok = True
        for out in ROOM_OUT_M:
            p = mid + n * out
            p.z = min(zs) + 1.5
            under = _hit(scene, dg, p, down, 3.0)
            over = _hit(scene, dg, p, up, CEILING_M)
            if under is None or over is None or under[1].z < 0.7:
                ok = False
                break
            floor = under[0].z if floor is None else max(floor, under[0].z)
        if not ok or floor is None:
            continue
        if eye is not None and (Vector(eye).xy - mid.xy).length > REACH_M + (u1 - u0) / 2:
            continue
        top = max(zs)
        over = _hit(scene, dg, Vector((mid.x + n.x * 0.5, mid.y + n.y * 0.5, floor + 0.1)), up, CEILING_M)
        if over is not None:
            # (A wall runs from the floor to the ceiling: a shelf's front, a cupboard's side, does not.)
            if top < over[0].z - FULL_SLACK_M or min(zs) > floor + FULL_SLACK_M:
                continue
            top = min(top, over[0].z)
        nu = int((u1 - u0) / W.CELL_M)
        nv = int((top - floor - 0.05) / W.CELL_M)
        if nu < 3 or nv < 3:
            continue
        free = np.zeros((nv, nu), dtype=bool)
        gone = np.zeros((nv, nu), dtype=bool)
        for iv in range(nv):
            z = floor + (iv + 0.5) * W.CELL_M
            for iu in range(nu):
                q = base + along * (u0 + (iu + 0.5) * W.CELL_M)
                q.z = z
                h = _hit(scene, dg, q + n * FRONT_M, -n, FRONT_M + 0.05)
                if h is None:
                    gone[iv, iu] = _hit(scene, dg, q + n * FRONT_M, -n, FRONT_M + DOOR_BEYOND_M) is None
                    continue
                loc, normal, index, obj = h
                # (The wall's own face, looking into the room: not the back of a cupboard the ray set out inside.)
                if obj.name in g["objects"] and abs((loc - q).dot(n)) < 0.02 and normal.dot(n) > 0.9 and not _glassy(obj, index):
                    # (And nothing thin stands out of the wall between this ray and the next: a shelf's board, a
                    # rail. 2026-12-08: a café's shelves 4 cm thick lay between the rows of rays, and a clock was
                    # hung through one.)
                    # (Within the cell: its edge may lie on the floor or on the next wall.)
                    half = W.CELL_M / 2 - 0.002
                    low, side = q + n * PROUD_M - up * half, q + n * PROUD_M - along * half
                    free[iv, iu] = _hit(scene, dg, low, up, 2 * half) is None and _hit(scene, dg, side, along, 2 * half) is None
        origin = base + along * u0
        origin.z = floor
        walls.append({"origin": origin, "along": along, "normal": n, "free": free, "gone": gone, "key": int(abs(ang * 31 + d))})
    return walls


def _material(kind: str):
    name = MATS[kind]
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    return mat


def _box(name: str, coll, frame: Matrix, centre, size, mat, turn: float = 0.0) -> object:
    """A box in the wall's frame (x along, y up, z out of the wall): its middle and size there, turned `turn`
    degrees on the wall."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if turn:
        bmesh.ops.rotate(bm, cent=(0.0, 0.0, 0.0), matrix=Matrix.Rotation(math.radians(turn), 3, "Z"), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector(centre), verts=bm.verts)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    coll.objects.link(obj)
    obj.matrix_world = frame
    obj.data.materials.append(mat)
    return obj


def _disc(name: str, coll, frame: Matrix, centre, radius, depth, mat) -> object:
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=radius, radius2=radius, depth=depth)
    bmesh.ops.translate(bm, vec=Vector(centre), verts=bm.verts)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    coll.objects.link(obj)
    obj.matrix_world = frame
    obj.data.materials.append(mat)
    return obj


def _frame(wall: dict) -> Matrix:
    a, n = wall["along"], wall["normal"]
    up = Vector((0.0, 0.0, 1.0))
    basis = Matrix((a, up, n)).transposed().to_4x4()
    return Matrix.Translation(wall["origin"]) @ basis


def make(coll, walls: list[dict], hung: list[W.Hung], strips: list[W.Strip]) -> list[dict]:
    """The things, as meshes in `coll`."""
    done = []
    paper, wood, cork, black = (_material(k) for k in ("paper", "wood", "cork", "black"))
    for n, h in enumerate(hung):
        f = _frame(walls[h.wall])
        dz = DEPTH[h.kind]
        name = f"NB_wall_{h.kind}_{n}"
        if h.kind.startswith("notice"):
            _box(name, coll, f, (h.u, h.v, dz / 2), (h.width, h.height, dz), cork)
            # Its frame, and its papers: sheets of a few sizes pinned askew, one over another's corner. (A bare board
            # with one or two sheets square on it read as "a plate, of what not to be told", three readers of three;
            # with these, "a notice board", three of three, 2026-12-08.)
            rim = 0.03
            for k, (x, y, w, t) in enumerate(
                (
                    (0.0, h.height / 2 - rim / 2, h.width, rim),
                    (0.0, -h.height / 2 + rim / 2, h.width, rim),
                    (-h.width / 2 + rim / 2, 0.0, rim, h.height),
                    (h.width / 2 - rim / 2, 0.0, rim, h.height),
                )
            ):
                _box(f"{name}_rim{k}", coll, f, (h.u + x, h.v + y, dz / 2 + 0.004), (w, t, dz + 0.008), wood)
            sx, sy = (h.width - 2 * rim) / 0.84, (h.height - 2 * rim) / 0.54
            sheets = (
                (-0.27, 0.06, 0.21, 0.297, -3.0),
                (-0.02, -0.05, 0.297, 0.21, 2.0),
                (0.27, 0.1, 0.15, 0.2, 5.0),
                (0.3, -0.13, 0.13, 0.09, -4.0),
            )
            for k, (x, y, w, t, turn) in enumerate(sheets):
                if (k + n) % 4 == 3 or t > h.height - 2 * rim - 0.04:
                    continue
                _box(
                    f"{name}_paper{k}",
                    coll,
                    f,
                    (h.u + x * sx, h.v + y * sy, dz + 0.002 + 0.003 * k),
                    (w, t, 0.003),
                    paper,
                    turn if (k + n) % 2 else -turn,
                )
        elif h.kind.startswith("picture"):
            _box(name, coll, f, (h.u, h.v, dz / 2), (h.width, h.height, dz), wood)
            _box(f"{name}_inner", coll, f, (h.u, h.v, dz + 0.002), (h.width - 0.1, h.height - 0.1, 0.004), paper)
        elif h.kind == "calendar":
            _box(name, coll, f, (h.u, h.v, dz / 2), (h.width, h.height, dz), paper)
            _box(f"{name}_top", coll, f, (h.u, h.v + h.height / 2 - 0.06, dz + 0.001), (h.width, 0.12, 0.003), wood)
        elif h.kind.startswith("clock"):
            r = h.width / 2
            # (A disc's axis is its z: out of the wall in the wall's frame.)
            _disc(name, coll, f, (h.u, h.v, dz / 2), r, dz, black)
            _disc(f"{name}_face", coll, f, (h.u, h.v, dz + 0.002), r * 0.86, 0.004, paper)
            _box(f"{name}_hour", coll, f, (h.u + r * 0.22, h.v + r * 0.1, dz + 0.006), (r * 0.5, r * 0.07, 0.004), black)
            _box(f"{name}_minute", coll, f, (h.u - r * 0.05, h.v + r * 0.32, dz + 0.007), (r * 0.06, r * 0.66, 0.004), black)
        done.append({"kind": h.kind, "label": W.LABELS[h.kind], "wall": h.wall, "uM": h.u, "vM": h.v})
    for i, wall in enumerate(walls):
        f = _frame(wall)
        for k, (u0, nu, nv) in enumerate(W.doorways(wall["gone"])):
            wide, high = nu * W.CELL_M, nv * W.CELL_M
            mid = (u0 + nu / 2) * W.CELL_M
            name = f"NB_wall_door_{i}_{k}"
            # The leaf, just inside the opening, and its lever a metre up, by the edge the wall's place tells.
            _box(name, coll, f, (mid, high / 2, -0.01 - DOOR_THICK_M / 2), (wide, high, DOOR_THICK_M), wood)
            side = 1.0 if wall["key"] % 2 else -1.0
            _box(f"{name}_lever", coll, f, (mid + side * (wide / 2 - 0.12), 1.0, 0.015), (0.13, 0.025, 0.05), black)
            done.append({"kind": "door", "label": W.LABELS["door"], "wall": i, "uM": round(mid, 3), "vM": round(high / 2, 3)})
    for n, s in enumerate(strips):
        f = _frame(walls[s.wall])
        name = f"NB_wall_{s.kind}_{n}"
        if s.kind == "skirting":
            _box(name, coll, f, ((s.u0 + s.u1) / 2, s.v, 0.006), (s.u1 - s.u0, s.height, 0.012), wood)
        else:
            _box(name, coll, f, ((s.u0 + s.u1) / 2, s.v, 0.004), (s.u1 - s.u0, s.height, 0.008), paper)
            done.append({"kind": s.kind, "label": W.LABELS[s.kind], "wall": s.wall, "uM": round((s.u0 + s.u1) / 2, 3), "vM": s.v})
    return done


def dress_walls(coll, camera_at=None, words=()) -> list[dict]:
    """On the place's room walls (in `coll`), the things that hang there. Returns what was made where."""
    meshes = [o for o in coll.all_objects if o.type == "MESH" and not o.hide_render and o.data.polygons]
    if not meshes:
        return []
    bpy.context.view_layer.update()
    walls = find_walls(meshes, camera_at)
    if not walls:
        return []
    room = PR.room_kind([*words, *(o.name for o in meshes), *(c.name for c in coll.children_recursive), coll.name])
    spans = [W.Wall(free=w["free"], key=w["key"]) for w in walls]
    hung = W.arrange(spans, room)
    strips = W.skirting(spans)
    done = make(coll, walls, hung, strips)
    coll["nb_wall_things"] = json.dumps(done, ensure_ascii=False)
    return done

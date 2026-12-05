# SPDX-License-Identifier: GPL-3.0-or-later
"""The small things of use set on a place's desks and tables (props.py chooses; here the desks' tops are found
and the kit's models read and set down).

A desk is a place's mesh whose name says a desk or a table (locate.place_kind); its tops are its faces looking up
at a desk's height (props.TOP_HEIGHT_M over its foot), each group of them joined edge to edge one top (a row of
desks in one mesh is many tops). A top faces its nearest chair (a person sits there), else the camera.
"""

from __future__ import annotations

import math
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

from .. import props as PR
from ..locate import place_kind

#: A face looks up when its normal's z is at least this.
UP_NZ = 0.95


def _tops(o) -> list[tuple[Vector, Vector]]:
    """A desk mesh's tops: (lo, hi) of each group of faces looking up at a desk's height (world, m)."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    m = o.matrix_world
    turn = m.to_3x3()
    foot = min((m @ v.co).z for v in bm.verts) if bm.verts else 0.0
    lo_h, hi_h = PR.TOP_HEIGHT_M
    up = set()
    for f in bm.faces:
        n = (turn @ f.normal).normalized()
        z = (m @ f.calc_center_median()).z - foot
        if n.z >= UP_NZ and lo_h <= z <= hi_h:
            up.add(f.index)
    bm.faces.ensure_lookup_table()
    out, seen = [], set()
    for i in sorted(up):
        if i in seen:
            continue
        stack, group = [bm.faces[i]], []
        seen.add(i)
        while stack:
            f = stack.pop()
            group.append(f)
            for e in f.edges:
                for g in e.link_faces:
                    if g.index in up and g.index not in seen:
                        seen.add(g.index)
                        stack.append(g)
        pts = [m @ v.co for f in group for v in f.verts]
        out.append((Vector([min(p[k] for p in pts) for k in range(3)]), Vector([max(p[k] for p in pts) for k in range(3)])))
    bm.free()
    return out


def _centre(o) -> Vector:
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return sum(pts, Vector()) / len(pts)


def _model(entry: dict, cache: dict) -> list:
    """The model's mesh objects, read once (not in the scene), standing on its own ground at its own middle."""
    key = entry["file"]
    if key not in cache:
        from .scene import _append

        parts = [
            o
            for o in _append(Path(entry["file"]), entry.get("collection") or entry["name"], entry.get("objects") or ())
            if o.type == "MESH"
        ]
        cache[key] = parts
    return cache[key]


def dress_desks(coll, models: list[dict], camera_at=None, words=()) -> list[dict]:
    """On the place's desks (in `coll`), the kit's small things (`models`: its prop_* entries). Returns what was set
    down where ({kind, model, centreM})."""
    if not models:
        return []
    by_kind = {}
    for entry in models:
        for k in entry.get("kinds") or []:
            if k in PR.PROP_WIDTH_M and k not in by_kind:
                by_kind[k] = entry
    meshes = [o for o in coll.all_objects if o.type == "MESH"]
    desks = [o for o in meshes if place_kind(o.name) == "table"]
    if not desks:
        return []
    chairs = [_centre(o) for o in meshes if place_kind(o.name) == "chair"]
    room = PR.room_kind([*words, *(o.name for o in meshes), *(c.name for c in coll.children_recursive), coll.name])
    tops = []
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for o in desks:
        for lo, hi, taken in PR.own_tops([(tuple(lo), tuple(hi)) for lo, hi in _tops(o)]):
            lo, hi = Vector(lo), Vector(hi)
            centre = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z))
            # (Covered: a desk's shelf under its top, a cupboard's board.)
            if scene.ray_cast(depsgraph, centre + Vector((0.0, 0.0, 1e-3)), Vector((0.0, 0.0, 1.0)), distance=PR.TOP_CLEAR_M)[0]:
                continue
            toward = min(chairs, key=lambda c: (c.xy - centre.xy).length) if chairs else None
            if toward is None or (toward.xy - centre.xy).length > 2.0:
                toward = Vector(camera_at) if camera_at is not None else centre + Vector((0.0, -1.0, 0.0))
            d = toward.xy - centre.xy
            d = d.normalized() if d.length > 1e-6 else Vector((0.0, -1.0))
            tops.append(PR.Top(centre=tuple(centre), size=(hi.x - lo.x, hi.y - lo.y), front=(d.x, d.y), taken=tuple(taken)))
    placed = PR.arrange(tops, room, set(by_kind))
    cache: dict = {}
    done = []
    for n, p in enumerate(placed):
        entry = by_kind[p.kind]
        parts = _model(entry, cache)
        if not parts:
            continue
        points = [q.matrix_basis @ Vector(c) for q in parts for c in q.bound_box]
        lo = Vector([min(q[k] for q in points) for k in range(3)])
        hi = Vector([max(q[k] for q in points) for k in range(3)])
        base = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
        k = p.width / max(hi.x - lo.x, hi.y - lo.y, 1e-6)
        holder = bpy.data.objects.new(f"NB_prop_{n}", None)
        coll.objects.link(holder)
        holder.matrix_world = (
            Matrix.Translation(Vector(p.centre))
            @ Matrix.Rotation(math.radians(p.turn_deg), 4, "Z")
            @ Matrix.Scale(k, 4)
            @ Matrix.Translation(-base)
        )
        for i, q in enumerate(parts):
            copy = q.copy()
            coll.objects.link(copy)
            copy.parent = holder
            copy.matrix_parent_inverse = Matrix.Identity(4)
            # (A name that says no kind: a screen on a desk is not the place's screen the words name.)
            copy.name = f"NB_small_{n}_{i}"
            copy["nb_prop"] = entry["name"]
            copy["nb_label"] = PR.LABELS[p.kind]
        done.append({"kind": p.kind, "model": entry["name"], "centreM": list(p.centre)})
    for objects in cache.values():
        for q in objects:
            mesh = q.data
            bpy.data.objects.remove(q)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    return done

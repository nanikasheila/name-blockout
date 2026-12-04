# SPDX-License-Identifier: GPL-3.0-or-later
"""A place's furnishings: its own boxes of furniture replaced by the kit's models, and the kit's models added to it,
as its 素材.json `furnish` says (assets.Asset.furnish; plan.place_furnish gives each its kit model's file).

A place made quickly has its chairs, desks and sofas as boxes (r17: "the chair a board on a box, the sofa boxes
with no cushions, the desk a top on two boxes": 38 of the evaluators' points on the 素材). The kit's models (CC0,
each one's licence recorded: docs/assets.md) stand in for them where the place's note says, the same in every panel
of the place (NB12). Which model stands where is the place's note's: written from the words of the work, or from a
picture made to show what the room holds (the author, 2026-12-04: an image made before the detailed modelling).
"""

from __future__ import annotations

import math
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from .people import _delete, pieces

#: A piece of the place's mesh this big at the most (m, across and up) is a thing that can be taken out (a wall
#: of cupboards 6 m long is one; a room's wall or floor, taller or wider, is not).
PIECE_MOST_M = (8.0, 2.6)


def _model(entry: dict, cache: dict) -> list:
    key = (entry["file"], tuple(entry.get("objects") or ()))
    if key not in cache:
        from .scene import _append

        cache[key] = [
            o
            for o in _append(Path(entry["file"]), entry.get("collection") or entry["name"], entry.get("objects") or ())
            if o.type == "MESH"
        ]
    return cache[key]


def _piece_at(meshes, xy, cache: dict):
    """The smallest movable piece of the place's meshes whose footprint holds `xy`: (mesh, piece) or None."""
    best = None
    for obj in meshes:
        if obj.name not in cache:
            cache[obj.name] = pieces(obj)
        for p in cache[obj.name]:
            lo, hi = p["min"], p["max"]
            if max(hi.x - lo.x, hi.y - lo.y) > PIECE_MOST_M[0] or hi.z - lo.z > PIECE_MOST_M[1]:
                continue
            if not (lo.x <= xy[0] <= hi.x and lo.y <= xy[1] <= hi.y):
                continue
            area = (hi.x - lo.x) * (hi.y - lo.y)
            if best is None or area < best[2]:
                best = (obj, p, area)
    return None if best is None else best[:2]


def furnish(coll, entries: list[dict]) -> list[dict]:
    """In the place's collection `coll`, each furnishing set down (`entries`: plan.place_furnish). Returns what was
    done ({kit, atM, boxM, replaced})."""
    if not entries:
        return []
    meshes = [o for o in coll.all_objects if o.type == "MESH" and not o.get("nb_kit_plant") and not o.hide_render]
    bpy.context.view_layer.update()
    cache: dict = {}
    models: dict = {}
    done = []
    for n, f in enumerate(entries):
        parts = _model(f["model"], models)
        if not parts:
            continue
        x, y = f["atM"][:2]
        found = None if f.get("add") else _piece_at(meshes, (x, y), cache)
        # The model as it stands in its file, turned to face −Y (the kit's turnDeg), then as the note turns it.
        turn = math.radians(float(f["model"].get("turnDeg") or 0.0) + float(f.get("turnDeg") or 0.0))
        rot = Matrix.Rotation(turn, 4, "Z")
        points = [rot @ (q.matrix_basis @ Vector(c)) for q in parts for c in q.bound_box]
        lo = Vector([min(q[k] for q in points) for k in range(3)])
        hi = Vector([max(q[k] for q in points) for k in range(3)])
        size = hi - lo
        want = f.get("sizeM")
        if found is not None:
            obj, piece = found
            plo, phi = piece["min"], piece["max"]
            if want:
                # The box the note gives, where it says (on the taken-out thing's floor unless a height is given).
                k = Vector([want[j] / max(size[j], 1e-6) for j in range(3)])
                at = Vector((x, y, float(f["atM"][2]) if len(f["atM"]) > 2 else plo.z))
            else:
                # Its box's footprint and height, the model shrunk or grown evenly to fit within it.
                k = Vector([min((phi[j] - plo[j]) / max(size[j], 1e-6) for j in range(3))] * 3)
                at = Vector(((plo.x + phi.x) / 2, (plo.y + phi.y) / 2, plo.z))
            _delete(obj, piece["verts"])
            cache.pop(obj.name, None)
            box = [list(plo), list(phi)]
        else:
            z = float(f["atM"][2]) if len(f["atM"]) > 2 else _floor_under(x, y)
            at = Vector((x, y, z))
            if want:
                k = Vector([want[j] / max(size[j], 1e-6) for j in range(3)])
            else:
                # Added: as big as the kit says (its sizeM), on the floor under the spot (or at the height given).
                kit = f["model"].get("sizeM") or list(size)
                k = Vector([max(kit) / max(max(size), 1e-6)] * 3)
            box = None
        base = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
        holder = bpy.data.objects.new(f"NB_furnish_{n}", None)
        coll.objects.link(holder)
        holder.matrix_world = Matrix.Translation(at) @ Matrix.Diagonal((*k, 1.0)) @ Matrix.Translation(-base) @ rot
        for i, q in enumerate(parts):
            copy = q.copy()
            coll.objects.link(copy)
            copy.parent = holder
            copy.matrix_parent_inverse = Matrix.Identity(4)
            # (Its kit name kept in its own: a desk is a desk to the small things set on it, props.py.)
            copy.name = f"NB_furnish_{n}_{i}_{f['kit'].removeprefix('kit:')}"
            copy["nb_furnish"] = f["kit"]
        bpy.context.view_layer.update()
        done.append({"kit": f["kit"], "atM": [round(v, 3) for v in f["atM"]], "boxM": box, "replaced": found is not None})
    for objects in models.values():
        for q in objects:
            mesh = q.data
            bpy.data.objects.remove(q)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    return done


def _floor_under(x: float, y: float) -> float:
    """The floor under (x, y): the lowest upward surface looking down from 5 m (0 when none). The lowest, not the
    first: from above a room the first is its ceiling (r18: cupboards set on the office's ceiling, 4.4 m up)."""
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    z, floor = 5.0, None
    for _ in range(32):
        hit, loc, normal, *_ = scene.ray_cast(depsgraph, Vector((x, y, z)), Vector((0.0, 0.0, -1.0)))
        if not hit:
            break
        if normal.z >= 0.7:
            floor = float(loc.z)
        z = float(loc.z) - 1e-3
    return floor if floor is not None else 0.0

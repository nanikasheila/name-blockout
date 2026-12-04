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


#: The boxes of furniture the tool tells by their size (m: the longer side across, the shorter, the height), when the
#: place's 素材.json says nothing of its furniture: what a quick place makes of a sofa, an armchair, a chair, a table
#: and a low table. A seat has its back (its top higher on one side: SEAT_BACK) and faces away from it.
ROLES = {
    "sofa": ((1.4, 3.6), (0.65, 1.2), (0.55, 1.05)),
    "armchair": ((0.6, 1.15), (0.6, 1.15), (0.55, 1.05)),
    "chair": ((0.35, 0.8), (0.35, 0.8), (0.75, 1.55)),
    "table": ((0.55, 2.6), (0.4, 1.3), (0.65, 0.86)),
    "low_table": ((0.6, 1.8), (0.45, 1.4), (0.28, 0.52)),
}
SEATS = ("sofa", "armchair", "chair")
#: A seat's back: its points in the top fifth of its height lie this far (a share of the half width) to one side.
SEAT_BACK = 0.3
#: A box of furniture is a few boxes (8 points each), up to this many: a model with more is the place's own detail.
BOXES_MOST = 24
#: …standing on the floor (its foot within this of the floor under its middle, m).
ON_FLOOR_M = 0.05


def _roles(lo, hi) -> list[str]:
    """The kinds of furniture a box this size may be (ROLES), in ROLES' order."""
    across, deep = sorted((hi.x - lo.x, hi.y - lo.y), reverse=True)
    tall = hi.z - lo.z
    return [r for r, ((a0, a1), (d0, d1), (h0, h1)) in ROLES.items() if a0 <= across <= a1 and d0 <= deep <= d1 and h0 <= tall <= h1]


def _facing(points, lo, hi) -> tuple[float, float] | None:
    """Which way a seat faces (a unit step on X or Y): away from its back, the side its top points lean to."""
    top = [p for p in points if p.z >= lo.z + 0.8 * (hi.z - lo.z)]
    if not top:
        return None
    half = ((hi.x - lo.x) / 2, (hi.y - lo.y) / 2)
    mid = ((hi.x + lo.x) / 2, (hi.y + lo.y) / 2)
    off = [(sum(p[k] for p in top) / len(top) - mid[k]) / max(half[k], 1e-6) for k in (0, 1)]
    k = 0 if abs(off[0]) >= abs(off[1]) else 1
    if abs(off[k]) < SEAT_BACK:
        return None
    return (-math.copysign(1.0, off[0]), 0.0) if k == 0 else (0.0, -math.copysign(1.0, off[1]))


def auto_entries(coll, models: dict) -> list[dict]:
    """The place's boxes of furniture told by their size (ROLES), each with the kit's model for it (`models`:
    plan.furnish_kit) in its box, facing as it faces: furnish() entries."""
    meshes = [
        o for o in coll.all_objects if o.type == "MESH" and not o.get("nb_kit_plant") and not o.get("nb_natural") and not o.hide_render
    ]
    bpy.context.view_layer.update()
    out = []
    for obj in meshes:
        mw = obj.matrix_world
        for piece in pieces(obj):
            n = len(piece["verts"])
            if n % 8 or n > 8 * BOXES_MOST:
                continue
            lo, hi = piece["min"], piece["max"]
            roles = [r for r in _roles(lo, hi) if r in models]
            if not roles:
                continue
            mid = ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2)
            if not _stands(lo, hi):
                continue
            # A seat has its back (and faces away from it; a sofa's back runs along its long side); a table has none.
            facing = _facing([mw @ obj.data.vertices[i].co for i in piece["verts"]], lo, hi)
            if facing is not None and facing[0] != 0.0 and hi.x - lo.x >= hi.y - lo.y:
                roles = [r for r in roles if r != "sofa"]
            if facing is not None and facing[1] != 0.0 and hi.y - lo.y > hi.x - lo.x:
                roles = [r for r in roles if r != "sofa"]
            role = next((r for r in roles if (r in SEATS) == (facing is not None)), None)
            if role is None:
                continue
            if facing is not None:
                turn = math.degrees(math.atan2(facing[0], -facing[1]))
            else:
                # A table lies as its box does: the model's long side along the box's (not stretched across it).
                kit = models[role].get("sizeM") or [1.0, 1.0, 1.0]
                turn = 90.0 if (kit[0] >= kit[1]) != (hi.x - lo.x >= hi.y - lo.y) else 0.0
            out.append(
                {
                    "kit": models[role]["name"],
                    "atM": [round(mid[0], 3), round(mid[1], 3)],
                    "turnDeg": round(turn, 1),
                    "sizeM": [round(hi.x - lo.x, 3), round(hi.y - lo.y, 3), round(hi.z - lo.z, 3)],
                    "model": models[role],
                    "note": role,
                }
            )
    return out


def _stands(lo, hi) -> bool:
    """Whether a thing in the box lo–hi stands on a floor: an upward surface within ON_FLOOR_M under its foot just
    beside it, on any side (not a box hung on a wall; beside it, as under it the ray meets its own bottom first,
    on the floor's very plane)."""
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mx, my = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2
    for x, y in ((lo.x - 0.05, my), (hi.x + 0.05, my), (mx, lo.y - 0.05), (mx, hi.y + 0.05)):
        hit, _loc, normal, *_ = scene.ray_cast(depsgraph, Vector((x, y, lo.z + 0.01)), Vector((0.0, 0.0, -1.0)), distance=ON_FLOOR_M + 0.02)
        if hit and normal.z >= 0.7:
            return True
    return False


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

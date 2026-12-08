# SPDX-License-Identifier: GPL-3.0-or-later
"""A place's balls of leaves (and its trees' trunks) replaced by the kit's plants (plants.py chooses; here the
meshes are read, cut and set down).

Each model is read once (its near or its far objects), its leaves cut out of their cards (cards.py), and set down
as copies that share its meshes: a garden of thirty trees reads four files.
"""

from __future__ import annotations

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

from ..materials import DEFAULT, FOLIAGE, guess_part
from ..plants import Piece, choose, gather, in_the_way, indoor
from . import cards

#: A kit plant's slot that is not its leaves (cut out of cards) and whose name says no material: its wood.
WOOD = "樹皮"


def _islands(bm) -> list[list]:
    seen = set()
    out = []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack = [f]
        seen.add(f.index)
        faces = []
        while stack:
            g = stack.pop()
            faces.append(g)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        stack.append(h)
        out.append(faces)
    return out


def _read(entry: dict, far: bool, cache: dict) -> list:
    """The model's objects (its far ones when `far`), read once and cut; not in the scene."""
    names = tuple(entry.get("objectsFar") if far and entry.get("objectsFar") else entry.get("objects") or ())
    key = (entry["file"], names)
    if key not in cache:
        with bpy.data.libraries.load(str(entry["file"]), link=False) as (src, dst):
            dst.objects = [n for n in src.objects if not names or n in names]
        objects = [o for o in dst.objects if o is not None and o.type == "MESH"]
        cards.cut_all(objects)
        cache[key] = objects
    return cache[key]


def mark_kit_plant(obj, dapple: bool) -> None:
    """A kit plant's meshes as a place's are marked (scene.add_place): its cut slots leaves, the rest its wood;
    natural all through (drawn by its shade); its leaves leaves and foliage (no lines inside)."""
    from .scene import mark_foliage, mark_leaves

    cut = set(obj.get("nb_cut_slots") or [])
    names = [s.material.name if s.material else "" for s in obj.material_slots] or [""]
    guessed = []
    for i, n in enumerate(names):
        g = "草" if i in cut else guess_part(obj.name, n)
        guessed.append(g if g in FOLIAGE or g == WOOD or i in cut else (WOOD if g in (DEFAULT, "白壁") else g))
    obj["nb_place_materials"] = guessed
    obj["nb_place_painted"] = [-1.0] * len(guessed)
    obj["nb_natural"] = True
    obj["nb_natural_slots"] = [True] * len(guessed)
    leafy = [guessed[min(p.material_index, len(guessed) - 1)] in FOLIAGE for p in obj.data.polygons]
    if any(leafy):
        mark_leaves(obj, leafy, dapple=dapple)
        mark_foliage(obj, leafy)


def replace_plants(coll, models: list[dict], camera_at=None) -> list[dict]:
    """In the place's collection, each mesh's balls of leaves (and its trees' trunks) gathered into plants and
    each replaced by the kit model chosen for it. Returns what was set down where ({model, kind, boxM, scale: how many times
    its own size}); a plant the camera stands in is taken out (model None,
    out "camera")."""
    if not models:
        return []
    # (Each mesh read where it stands: a place's file may keep a mesh moved off by its object (the office's at
    # x −1000, its points at +1000), and a matrix_world not yet brought up to date is the file's own. r18: the
    # office's pot plants were set down 1000 m off, and only their pots showed.)
    bpy.context.view_layer.update()
    cache: dict = {}
    done = []
    for o in [o for o in coll.all_objects if o.type == "MESH"]:
        slots = [s.material.name if s.material else "" for s in o.material_slots] or [""]
        groups = [c.name for c in o.users_collection]
        leafy_slot = [guess_part(o.name, n, *groups) in FOLIAGE for n in slots]
        if not any(leafy_slot):
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.faces.ensure_lookup_table()
        islands = _islands(bm)
        to_world = o.matrix_world
        pieces = []
        for i, faces in enumerate(islands):
            pts = [to_world @ v.co for v in {v for f in faces for v in f.verts}]
            lo = tuple(min(p[k] for p in pts) for k in range(3))
            hi = tuple(max(p[k] for p in pts) for k in range(3))
            leafy = all(leafy_slot[min(f.material_index, len(leafy_slot) - 1)] for f in faces)
            pieces.append(Piece(index=i, lo=lo, hi=hi, leafy=leafy))
        plants = gather(pieces, indoor=indoor([o.name, *groups]))
        gone = []
        for plant in plants:
            if in_the_way(plant, camera_at):
                # (The camera stands in it: taken out, nothing set down in its stead.)
                gone += [f for i in plant.pieces for f in islands[i]]
                done.append({"model": None, "kind": plant.kind, "in": o.name, "boxM": [list(plant.lo), list(plant.hi)], "out": "camera"})
                continue
            choice = choose(plant, models, camera_at)
            if choice is None:
                continue
            parts = _read(choice.model, choice.far, cache)
            if not parts:
                continue
            # (Where each stands in its file, by its own transform: never in a scene, its matrix_world is stale.)
            points = [p.matrix_basis @ Vector(c) for p in parts for c in p.bound_box]
            lo = Vector([min(q[k] for q in points) for k in range(3)])
            hi = Vector([max(q[k] for q in points) for k in range(3)])
            base = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
            sx, sy, sz = choice.scale
            # (Scaled on the plant's own sides after the turn: a quarter turn swapped the model's sides.)
            holder = bpy.data.objects.new(f"NB_plant_{o.name}_{len(done)}", None)
            coll.objects.link(holder)
            holder.matrix_world = (
                Matrix.Translation(Vector(plant.centre))
                @ Matrix.Diagonal((sx, sy, sz, 1.0))
                @ Matrix.Rotation(choice.quarter_turns * math.pi / 2, 4, "Z")
                @ Matrix.Translation(-base)
            )
            for p in parts:
                copy = p.copy()
                coll.objects.link(copy)
                copy.parent = holder
                copy.matrix_parent_inverse = Matrix.Identity(4)
                copy["nb_kit_plant"] = choice.model["name"]
                # (A model's own leaves, cut to their shapes: drawn each as the light finds it, develop.py.)
                copy["nb_own_leaves"] = 1.0
                copy["nb_label"] = {"tree": "木", "bush": "植え込み", "houseplant": "観葉植物"}[plant.kind]
                mark_kit_plant(copy, dapple=plant.kind == "tree")
            gone += [f for i in plant.pieces for f in islands[i]]
            done.append(
                {
                    "model": choice.model["name"],
                    "kind": plant.kind,
                    "in": o.name,
                    "boxM": [list(plant.lo), list(plant.hi)],
                    "scale": round(min(choice.scale), 2),
                }
            )
        if gone:
            if o.data.users > 1:
                o.data = o.data.copy()
            bmesh.ops.delete(bm, geom=gone, context="FACES")
            loose = [v for v in bm.verts if not v.link_faces]
            if loose:
                bmesh.ops.delete(bm, geom=loose, context="VERTS")
            bm.to_mesh(o.data)
            o.data.update()
            if not o.data.polygons:
                # (All its pieces were plants: nothing of it is left.)
                for c in list(o.users_collection):
                    c.objects.unlink(o)
        bm.free()
    for objects in cache.values():
        for p in objects:
            mesh = p.data
            bpy.data.objects.remove(p)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    return done

# SPDX-License-Identifier: GPL-3.0-or-later
"""Room for the rough's people in the built scene (runs inside Blender; the rules are in people.py)."""

from __future__ import annotations

import bmesh
import bpy
from mathutils import Matrix, Vector

from .. import people as P
from ..camera import CameraError, fit_camera
from ..instruction import frame_of

#: A surface facing up this much is one to stand on; a floor is one this large across (m²), or the ground.
UP_NZ = 0.7
FLOOR_AREA_M2 = 6.0
#: Pieces of one mesh whose boxes come this close (m) are one thing (a desk's top and its legs).
TOUCH_M = 0.02
#: …but a flat thing as wide as a rug (no taller than FLAT_M, at least FLAT_WIDE_M across) joins nothing by
#: touching: the sofa, the chairs and the table standing on one rug are each their own thing (the aunt's living
#: room: one rug made its suite one 7.75 m piece, too big to take out or to be one piece of furniture). A leaf is
#: flat too, but small: a plant's leaves still make one plant (a trial without the width: a calathea taken from
#: behind a head leaf by leaf, the rest of it and its pot left).
FLAT_M = 0.03
FLAT_WIDE_M = 1.0


def _rug(p: dict) -> bool:
    lo, hi = p["min"], p["max"]
    return hi.z - lo.z <= FLAT_M and max(hi.x - lo.x, hi.y - lo.y) >= FLAT_WIDE_M


def _box(points) -> tuple[Vector, Vector]:
    xs, ys, zs = zip(*points)
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def _world_box(obj) -> tuple[Vector, Vector]:
    return _box([(obj.matrix_world @ Vector(c))[:] for c in obj.bound_box])


def floorlike(obj) -> bool:
    lo, hi = _world_box(obj)
    return bool(obj.get("nb_ground")) or (hi.x - lo.x) * (hi.y - lo.y) >= FLOOR_AREA_M2


def _find(parent, i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def pieces(obj) -> list[dict]:
    """A mesh's things: its loose parts, those whose boxes touch taken together (a desk with its legs), each with its
    vertices and its box in the world."""
    mesh = obj.data
    n = len(mesh.vertices)
    if n == 0:
        return []
    if obj.get("nb_kit_plant"):
        # A kit's plant is one thing, its leaves no things of their own (and a tree's leaves are hundreds of thousands
        # of loose cards: counted one by one, a room of the house under 13 such trees did not come out in an hour,
        # 2026-12-08).
        lo, hi = _world_box(obj)
        return [{"verts": range(n), "min": lo, "max": hi}]
    parent = list(range(n))
    for e in mesh.edges:
        a, b = _find(parent, e.vertices[0]), _find(parent, e.vertices[1])
        if a != b:
            parent[a] = b
    islands: dict[int, list[int]] = {}
    for i in range(n):
        islands.setdefault(_find(parent, i), []).append(i)
    m = obj.matrix_world
    parts = []
    for verts in islands.values():
        lo, hi = _box([(m @ mesh.vertices[i].co)[:] for i in verts])
        parts.append({"verts": verts, "min": lo, "max": hi})
    # Parts whose boxes touch are one thing.
    k = len(parts)
    group = list(range(k))
    order = sorted(range(k), key=lambda i: parts[i]["min"].x)
    for ai, a in enumerate(order):
        pa = parts[a]
        if _rug(pa):
            continue
        for b in order[ai + 1 :]:
            pb = parts[b]
            if pb["min"].x > pa["max"].x + TOUCH_M:
                break
            if _rug(pb):
                continue
            if all(pb["min"][j] <= pa["max"][j] + TOUCH_M and pa["min"][j] <= pb["max"][j] + TOUCH_M for j in (1, 2)):
                ra, rb = _find(group, a), _find(group, b)
                if ra != rb:
                    group[ra] = rb
    merged: dict[int, dict] = {}
    for i, p in enumerate(parts):
        g = merged.setdefault(_find(group, i), {"verts": [], "min": p["min"].copy(), "max": p["max"].copy()})
        g["verts"] += p["verts"]
        for j in range(3):
            g["min"][j] = min(g["min"][j], p["min"][j])
            g["max"][j] = max(g["max"][j], p["max"][j])
    return list(merged.values())


def _hits(origin: Vector, direction: Vector, most: int = 8):
    """What a ray meets, nearest first: (distance, object, the surface's normal facing the ray, location)."""
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    out, travelled, start = [], 0.0, origin.copy()
    for _ in range(most):
        ok, loc, normal, _i, obj, _m = scene.ray_cast(depsgraph, start, direction)
        if not ok:
            break
        travelled += (loc - start).length
        n = normal if normal.dot(direction) < 0 else -normal
        out.append((travelled, obj, n, loc))
        start = loc + direction * 1e-3
        travelled += 1e-3
    return out


def _walled(eye: Vector, at: Vector, floor_z: float, hidden=None) -> bool:
    """Whether a wall or a glass wall stands between the eye's spot and `at` (on a floor): something across the way at
    a knee's, a waist's and a head's height over the higher floor, all three, or under a window and over it
    (locate.walled)."""
    from .. import locate as L

    flat = Vector((at.x - eye.x, at.y - eye.y, 0.0))
    if flat.length < 2 * L.WALL_SLACK_M:
        return False
    way = flat.normalized()
    base = max(at.z, floor_z)
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    reach = flat.length - L.WALL_SLACK_M

    def blocked(h: float) -> bool:
        origin = Vector((eye.x, eye.y, base + h))
        return bool(scene.ray_cast(depsgraph, origin, way, distance=reach)[0]) or (
            hidden is not None and hidden.ray_cast(origin, way, reach)[0] is not None
        )

    return L.walled(blocked)


#: A spot is under a roof when something stands over it within this (m) of a head's height over its floor.
COVER_M = 10.0


def _covered(at: Vector, floor_z: float, hidden=None) -> bool:
    """Whether something stands over `at` (a ceiling, a roof) within COVER_M above a head's height over the floor."""
    origin = Vector((at.x, at.y, floor_z + 1.0))
    up = Vector((0.0, 0.0, 1.0))
    scene = bpy.context.scene
    if scene.ray_cast(bpy.context.evaluated_depsgraph_get(), origin, up, distance=COVER_M)[0]:
        return True
    return hidden is not None and hidden.ray_cast(origin, up, COVER_M)[0] is not None


#: Steps (m) back toward the eye when a figure's spot is out of the room (_into_the_room).
INTO_STEP_M = 0.1


def _into_the_room(eye: Vector, at: Vector, floor_z: float, hidden=None):
    """The spot on the way from the eye's foot to `at` farthest from the eye still in its room (_left_the_room), less
    a wall's slack; None when there is none."""
    from .. import locate as L

    foot = Vector((eye.x, eye.y, at.z))
    way = at - foot
    length = way.length
    if length < 1e-6:
        return None
    way /= length
    d = length - INTO_STEP_M
    while d > 2 * L.WALL_SLACK_M:
        spot = foot + way * d
        if not _left_the_room(eye, spot, floor_z, hidden):
            return list((foot + way * max(0.0, d - L.WALL_SLACK_M))[:])
        d -= INTO_STEP_M
    return None


def _left_the_room(eye: Vector, at: Vector, floor_z: float, hidden=None) -> bool:
    """Whether `at` is out of the room the eye is in: past its wall (_walled), or with no roof over it where the eye
    has one (a window with no pane lets the wall test's rays through: r31–r33 3793, a figure's spot 1.3 m out past
    the classroom's open windows, "standing outside the glass", two groups of critics three rounds running)."""
    if _walled(eye, at, floor_z, hidden):
        return True
    return _covered(eye, floor_z, hidden) and not _covered(at, floor_z, hidden)


#: Words in a mesh's or its materials' names that make it a plant (a pot plant, a bush).
PLANT_WORDS = ("plant", "leaf", "leaves", "foliage", "bush", "shrub", "fern", "ivy", "植", "葉", "観葉")


def plantlike(obj) -> bool:
    """Whether a place's mesh is a plant, by its name or its materials' names."""
    if obj.get("nb_kit_plant"):
        return True
    names = [obj.name] + [s.material.name for s in obj.material_slots if s.material]
    return any(w in n.lower() for n in names for w in PLANT_WORDS)


def _name(obj) -> str:
    head, dot, tail = obj.name.rpartition(".")
    return head if dot and tail.isdigit() else obj.name


def _delete(obj, verts: list[int]) -> None:
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in verts], context="VERTS")
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def _copy_piece(obj, verts: list[int], offset: Vector, name: str):
    """A copy of one piece of a mesh (its `verts`), moved by `offset` (world m), in the same collections."""
    new = obj.copy()
    new.data = obj.data.copy()
    new.name = name
    keep = set(verts)
    _delete(new, [i for i in range(len(new.data.vertices)) if i not in keep])
    new.matrix_world = Matrix.Translation(offset) @ obj.matrix_world
    for col in obj.users_collection:
        col.objects.link(new)
    return new


def _clear_of_walls(at: Vector, half: float) -> Vector:
    """`at` (a seat's middle at its seat's height) moved off what stands within `half` of it across (a wall, a
    window's sill), each way along the floor."""
    out = at.copy()
    for d in (Vector((1.0, 0.0, 0.0)), Vector((-1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector((0.0, -1.0, 0.0))):
        hits = _hits(out, d, 1)
        if hits and hits[0][0] < half + P.SEAT_WALL_M:
            out -= d * (half + P.SEAT_WALL_M - hits[0][0])
    return out


def _seat_under(place, cache: dict, at, floor_z: float, ident: str):
    """A copy of the place's seat nearest to `at` (any distance) set at `at` on the floor, clear of the walls: its
    middle and its name; None if the place has no seat."""
    best = None
    for obj in place:
        if obj.name not in bpy.data.objects:
            continue
        if obj.name not in cache:
            cache[obj.name] = pieces(obj)
        for p in cache[obj.name]:
            if not P.seat_like(p["min"], p["max"], floor_z):
                continue
            mid = ((p["min"][0] + p["max"][0]) / 2.0, (p["min"][1] + p["max"][1]) / 2.0)
            d = (mid[0] - at[0]) ** 2 + (mid[1] - at[1]) ** 2
            if best is None or d < best[0]:
                best = (d, obj, p, mid)
    if best is None:
        return None
    _d, obj, p, mid = best
    half = max(p["max"][0] - p["min"][0], p["max"][1] - p["min"][1]) / 2.0
    there = _clear_of_walls(Vector((at[0], at[1], floor_z + P.SEAT_PROBE_M)), half)
    name = f"NB_seat_{ident}"
    _copy_piece(obj, p["verts"], Vector((there.x - mid[0], there.y - mid[1], floor_z - p["min"][2])), name)
    bpy.context.view_layer.update()
    return (there.x, there.y, floor_z), f"{_name(obj)} の写し"


def _kit_siblings_gone(obj) -> list[tuple]:
    """A kit's plant is several meshes under one holder: the rest of it goes too (hidden), and their boxes."""
    if not obj.get("nb_kit_plant") or obj.parent is None:
        return []
    out = []
    for sib in obj.parent.children:
        if sib is obj or sib.type != "MESH" or sib.hide_render:
            continue
        lo, hi = _box([(sib.matrix_world @ Vector(c))[:] for c in sib.bound_box])
        out.append((lo, hi))
        sib.hide_render = True
    return out


def _take_resting(place, cache: dict, taken: list[tuple]) -> list[str]:
    """Take out the movable things resting on the taken ones (people.rests_on: a bag on a desk taken out), and those
    resting on them; what went, for the notes."""
    said = []
    while taken:
        more = []
        for obj in place:
            if obj.name not in bpy.data.objects:
                continue
            if obj.name not in cache:
                cache[obj.name] = pieces(obj)
            on = [
                p
                for p in cache[obj.name]
                if P.movable(p["min"], p["max"]) and any(P.rests_on(p["min"], p["max"], lo, hi) for lo, hi in taken)
            ]
            if on:
                _delete(obj, [i for p in on for i in p["verts"]])
                cache.pop(obj.name)
                bpy.context.view_layer.update()
                said.append(f"{_name(obj)}（{len(on)} 個、上に載っていた）")
                more += [(p["min"], p["max"]) for p in on]
        taken = more
    return said


def make_room(plan: dict, built: dict, shot: dict, named=()) -> list[dict]:
    """Take the place's movable things out of the rough's people's room; what was moved, what a head is behind, and
    where the feet are (the top view shows them). The author's own things stay, and the place's things of the kinds
    the words name (`named`: the screen a call is on, r12 試し: a figure before the wall took the screen off it)."""
    from ..locate import place_kind

    frame = frame_of(shot["frame"])
    persons = P.people_of(shot, frame)
    place = [o for o in built.get("place") or [] if o.type == "MESH" and not o.hide_render and place_kind(o.name) not in set(named)]
    if not persons or not place:
        return []
    try:
        cam = fit_camera(shot)
    except CameraError:
        return []
    if cam is None:
        return []
    eye = Vector(cam.position)
    from .locate import hidden_tree

    hidden = hidden_tree()
    cache: dict[str, list[dict]] = {}
    found = []
    seats: list[tuple] = []
    for person in persons:
        entry: dict = {"id": person.id, "boxPx": [round(v, 1) for v in person.box]}
        feet_d = None
        taken: list[tuple] = []
        if person.feet is not None:
            direction = Vector(cam.ray(person.feet)).normalized()
            top = Vector(cam.ray(((person.box[0] + person.box[2]) / 2, person.box[1]))).normalized()
            hits = _hits(eye, direction, 16)
            floors = [(d, o, n, loc) for d, o, n, loc in hits if n.z >= UP_NZ and floorlike(o)]
            # (Not past a wall or a glass wall: a figure drawn small is not a person on the terrace beyond the
            # glass, r12 3831; its size is the drawing's own.)
            floors = [f for f in floors if not _walled(eye, f[3], floors[0][3].z, hidden)]
            # The floor where the figure is a person's size (the first such along the ray).
            floor = next((f for f in floors if P.a_person(P.height_over(eye, f[3], top))), None)
            if floors and floor is None:
                entry["heightM"] = round(P.height_over(eye, floors[0][3], top), 2)
            if floor is not None:
                entry["heightM"] = round(P.height_over(eye, floor[3], top), 2)
                feet_d, _o, _n, at = floor
                entry["feetM"] = [round(at.x, 3), round(at.y, 3), round(at.z, 3)]
                moved = []
                for obj in place:
                    if obj.name not in cache:
                        cache[obj.name] = pieces(obj)
                    gone = [
                        p for p in cache[obj.name] if P.movable(p["min"], p["max"]) and P.in_room((at.x, at.y), p["min"], p["max"], at.z)
                    ]
                    under = [p for p in gone if P.in_room((at.x, at.y), p["min"], p["max"], at.z, room=0.0)]
                    if under and "onThing" not in entry:
                        entry["onThing"] = _name(obj)
                    if gone:
                        _delete(obj, [i for p in gone for i in p["verts"]])
                        cache.pop(obj.name)
                        bpy.context.view_layer.update()
                        moved.append(f"{_name(obj)}（{len(gone)} 個）")
                        taken += [(p["min"], p["max"]) for p in gone]
                moved += _take_resting(place, cache, taken)
                if moved:
                    entry["moved"] = moved
        if person.feet is None:
            # Where a figure with no feet stands, by its head (people.cut_feet), on the floor under the eye: for the
            # top view.
            below = [h for h in _hits(eye, Vector((0.0, 0.0, -1.0)), 4) if h[2].z >= UP_NZ and floorlike(h[1])]
            top = Vector(cam.ray(((person.box[0] + person.box[2]) / 2, person.box[1]))).normalized()
            # (Not when its head is cut by the panel's top too: the box's top is the frame's, not the head's; nor
            # past a wall or a glass wall. r26: two figures cut at the top and the waist placed 8.8 m off, out past
            # the living room's glass, "the people stand outside", three groups of critics.)
            # (A seated one by a seated head's height: SIT_BODY_M.)
            body = P.SIT_BODY_M if person.sit else P.BODY_M
            guess = P.cut_feet(eye, top, below[0][3].z, body) if below and not P.head_cut(person.box, frame.height) else None
            if guess is not None and _left_the_room(eye, Vector(guess), below[0][3].z, hidden):
                # Back toward the eye, into the room: as far as it goes, a wall's slack short of the way out.
                guess = _into_the_room(eye, Vector(guess), below[0][3].z, hidden)
                if guess is not None:
                    entry["intoRoom"] = True
            if guess is not None and person.sit:
                # On the nearest seat (people.nearest_seat), not on a desk or in the aisle.
                boxes = []
                for obj in place:
                    if obj.name in bpy.data.objects:
                        if obj.name not in cache:
                            cache[obj.name] = pieces(obj)
                        boxes += [(p["min"], p["max"]) for p in cache[obj.name]]
                # (Where the figure is drawn: the seated head over the seat within the figure's box's width of it,
                # and in the picture.)
                floor_z, box = below[0][3].z, person.box
                wide = box[2] - box[0]

                def drawn_there(mid, floor_z=floor_z, box=box, wide=wide):
                    q = cam.project((mid[0], mid[1], floor_z + P.SIT_BODY_M))
                    return q is not None and box[0] - wide <= q[0] <= box[2] + wide and 0.0 <= q[0] <= frame.width

                seat = P.nearest_seat(boxes, guess, floor_z, taken=seats, keep=drawn_there)
                if seat is not None:
                    guess = seat
                    seats.append(seat)
                    entry["onSeat"] = True
                else:
                    # None where it sits: one of the place's own seats (the nearest anywhere) brought under it, as
                    # the rough draws a chair under a seated figure (r36–r39 3793 3807: "seated, with no chair or
                    # desk anywhere near", four groups).
                    brought = _seat_under(place, cache, guess, floor_z, person.id)
                    if brought is not None:
                        guess, entry["seatAdded"] = brought
                        seats.append(guess)
            if guess is not None:
                entry["guessM"] = [round(v, 3) for v in guess]
                if person.sit:
                    entry["sit"] = True
        # A movable thing between the eye and a head (a chair's back over a face, r7: three classroom panels) goes
        # too, and a plant seen where the head is, before or behind it (r9: a pot plant's dark leaves behind a face
        # in four panels, none of them in the rough); the rest that stands before it is told.
        before: dict[str, list[dict]] = {}
        # (A figure with no feet, cut by the panel's edge: near the eye; what its head and body meet near it goes.)
        # (A standing figure's body too: r13 "a plant stand and a big pot plant in the middle, over the standing
        # man and the legs of the one in front", three panels of one room.)
        heads = person.head_points()
        rays = heads + person.body_points()
        for n, q in enumerate(rays):
            hits = _hits(eye, Vector(cam.ray(q)).normalized(), 1)
            if not hits or floorlike(hits[0][1]):
                continue
            obj, at = hits[0][1], hits[0][3]
            in_front = feet_d is not None and hits[0][0] < feet_d - P.IN_FRONT_M
            close = person.feet is None and hits[0][0] <= P.CUT_FIGURE_REACH_M
            # A plant where the head is, before or behind it; where the body is, before it or just behind.
            plant = plantlike(obj) and (n < len(heads) or feet_d is None or hits[0][0] < feet_d + P.PLANT_BEHIND_M)
            if not (in_front or close or plant):
                continue
            if obj not in place:
                continue
            if obj.name not in cache:
                cache[obj.name] = pieces(obj)
            for piece in cache[obj.name]:
                lo, hi = piece["min"], piece["max"]
                if all(lo[k] - TOUCH_M <= at[k] <= hi[k] + TOUCH_M for k in range(3)) and P.movable(lo, hi):
                    if not plantlike(obj) and P.own_place(lo, hi, entry.get("guessM")):
                        break
                    if all(piece is not g for g in before.setdefault(obj.name, [])):
                        before[obj.name].append(piece)
                    break
        plants_gone = []
        lifted: list[tuple] = []
        for name, gone in before.items():
            obj = bpy.data.objects[name]
            _delete(obj, [i for p in gone for i in p["verts"]])
            cache.pop(name)
            bpy.context.view_layer.update()
            entry.setdefault("moved", []).append(f"{_name(obj)}（{len(gone)} 個、顔の{'後ろ' if plantlike(obj) else '前'}）")
            lifted += [(p["min"], p["max"]) for p in gone]
            if plantlike(obj):
                plants_gone += [(p["min"], p["max"]) for p in gone]
                plants_gone += _kit_siblings_gone(obj)
        for lo, hi in plants_gone:
            # Its pot goes with it (r16: "a white flat-topped cylinder where the next panel has a calathea": the
            # plant taken from before a head, its pot left standing, in two panels of one room).
            # (Any of the place's meshes but the kit's plants: a place may keep its pots in the same mesh as its
            # balls of leaves, the office's nk_furn, r18 3786: the plant taken from behind a head, its pot left.)
            for obj in place:
                if obj.name not in bpy.data.objects or obj.get("nb_kit_plant"):
                    continue
                if obj.name not in cache:
                    cache[obj.name] = pieces(obj)
                pots = [q for q in cache[obj.name] if P.pot_under(q["min"], q["max"], lo, hi)]
                if pots:
                    _delete(obj, [i for q in pots for i in q["verts"]])
                    cache.pop(obj.name)
                    bpy.context.view_layer.update()
                    entry.setdefault("moved", []).append(f"{_name(obj)}（鉢 {len(pots)} 個）")
        # What rested on them, once they are all out (r31 3862: taken one object at a time, a bag on a desk went
        # with the desk while the desk's own pieces, from the mesh as it was, were still to go).
        if lifted:
            entry["moved"] += _take_resting(place, cache, lifted)
        # A head behind things nearer than the feet.
        if feet_d is not None:
            covered, names = 0, set()
            points = person.head_points()
            for q in points:
                hits = _hits(eye, Vector(cam.ray(q)).normalized(), 1)
                if hits and hits[0][0] < feet_d - P.IN_FRONT_M and not floorlike(hits[0][1]):
                    covered += 1
                    names.add(_name(hits[0][1]))
            entry["headCovered"] = round(covered / len(points), 3)
            entry["inFront"] = sorted(names)
            covered, names = 0, set()
            points = person.body_points()
            for q in points:
                hits = _hits(eye, Vector(cam.ray(q)).normalized(), 1)
                if hits and hits[0][0] < feet_d - P.IN_FRONT_M and not floorlike(hits[0][1]):
                    covered += 1
                    names.add(_name(hits[0][1]))
            entry["bodyCovered"] = round(covered / len(points), 3)
            entry["bodyInFront"] = sorted(names)
        found.append(entry)
    return found


def clear_near(plan: dict, built: dict, shot: dict, named=()) -> list[str]:
    """Take out the place's movable things right before the eye that fill much of the panel (people.NEAR_CLUTTER_M,
    NEAR_CLUTTER_SHARE), when the shot has a rough; what was taken out, for the notes. The author's own things stay,
    and the kinds the words name."""
    from ..locate import place_kind

    if not (shot.get("rough") or {}).get("groupsMm"):
        return []
    place = [o for o in built.get("place") or [] if o.type == "MESH" and not o.hide_render and place_kind(o.name) not in set(named)]
    if not place:
        return []
    try:
        cam = fit_camera(shot)
    except CameraError:
        return []
    if cam is None:
        return []
    frame = frame_of(shot["frame"])
    eye = Vector(cam.position)
    n = P.NEAR_CLUTTER_RAYS
    counts: dict[tuple[str, int], int] = {}
    cache: dict[str, list[dict]] = {}
    for i in range(n):
        for j in range(n):
            q = ((i + 0.5) / n * frame.width, (j + 0.5) / n * frame.height)
            hits = _hits(eye, Vector(cam.ray(q)).normalized(), 1)
            if not hits or hits[0][0] > P.NEAR_CLUTTER_M or floorlike(hits[0][1]) or hits[0][1] not in place:
                continue
            obj, at = hits[0][1], hits[0][3]
            if obj.name not in cache:
                cache[obj.name] = pieces(obj)
            for k, piece in enumerate(cache[obj.name]):
                lo, hi = piece["min"], piece["max"]
                if all(lo[a] - TOUCH_M <= at[a] <= hi[a] + TOUCH_M for a in range(3)) and P.movable(lo, hi):
                    counts[(obj.name, k)] = counts.get((obj.name, k), 0) + 1
                    break
    gone: dict[str, list[dict]] = {}
    said = []
    for (name, k), c in sorted(counts.items(), key=lambda kv: -kv[1]):
        if c < P.NEAR_CLUTTER_SHARE * n * n:
            continue
        gone.setdefault(name, []).append(cache[name][k])
        said.append(f"{_name(bpy.data.objects[name])}（カメラの前、コマの {round(100 * c / (n * n))}%）")
    for name, ps in gone.items():
        _delete(bpy.data.objects[name], [i for p in ps for i in p["verts"]])
    if gone:
        bpy.context.view_layer.update()
    return said

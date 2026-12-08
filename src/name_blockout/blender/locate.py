# SPDX-License-Identifier: GPL-3.0-or-later
"""Cast the rays for locate.py (runs inside Blender): where in a place a panel's camera stands."""

from __future__ import annotations

import dataclasses
import heapq
import math

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .. import locate as L
from ..camera import CameraError, aim_down, aim_ruler, fit_camera
from ..instruction import frame_of
from ..people import people_of

UP = Vector((0.0, 0.0, 1.0))
DOWN = Vector((0.0, 0.0, -1.0))
#: How many floors one spot may stand on (a house over a garden over a drive).
MOST_FLOORS = 5
#: A mesh this large across (m²) is a floor people stand on (or one marked as the ground).
FLOOR_AREA_M2 = 6.0
#: A surface to stand on runs on at the same height this far (m) each way round the spot: a table's or a desk's
#: top does not (nor a sofa's seat), a room's floor does.
STAND_WIDE_M = 0.6
STAND_LEVEL_M = 0.05


def hidden_tree(meshes=()) -> BVHTree | None:
    """The meshes a place's file hides from its renders (scene.add_place keeps their names: nb_hidden), and those of
    `meshes` hidden, as one tree: none when there are none."""
    objs = [o for o in meshes if o.type == "MESH" and o.hide_render]
    for c in bpy.data.collections:
        objs += [o for n in c.get("nb_hidden") or [] if (o := bpy.data.objects.get(n)) is not None and o.type == "MESH"]
    verts, polys = [], []
    for o in {o.name: o for o in objs}.values():
        m = o.matrix_world
        base = len(verts)
        verts.extend((m @ v.co)[:] for v in o.data.vertices)
        polys.extend([base + i for i in p.vertices] for p in o.data.polygons)
    return BVHTree.FromPolygons(verts, polys, all_triangles=False) if polys else None


class Place:
    """A place's meshes as one tree of triangles, each triangle knowing its object."""

    def __init__(self, meshes):
        verts, polys, owner = [], [], []
        depsgraph = bpy.context.evaluated_depsgraph_get()
        for k, o in enumerate(meshes):
            if o.type != "MESH" or o.hide_render:
                continue
            ev = o.evaluated_get(depsgraph)
            mesh = ev.to_mesh()
            m = o.matrix_world
            base = len(verts)
            verts.extend((m @ v.co)[:] for v in mesh.vertices)
            for p in mesh.polygons:
                polys.append([base + i for i in p.vertices])
                owner.append(k)
            ev.to_mesh_clear()
        self.owner = owner
        # Which meshes are floors (the ground, or as large across as a room's floor): people stand on them.
        self.floorlike = []
        for o in meshes:
            if o.type != "MESH":
                self.floorlike.append(False)
                continue
            box = [(o.matrix_world @ Vector(c)) for c in o.bound_box]
            wide = (max(v.x for v in box) - min(v.x for v in box)) * (max(v.y for v in box) - min(v.y for v in box))
            self.floorlike.append(bool(o.get("nb_ground")) or wide >= FLOOR_AREA_M2)
        self.floor_things = frozenset(i for i, f in enumerate(self.floorlike) if f)
        from .people import plantlike

        # (A plant's leaves hang over nothing a person stands under.)
        self.plants = frozenset(i for i, o in enumerate(meshes) if o.type == "MESH" and plantlike(o))
        self.tree = BVHTree.FromPolygons(verts, polys, all_triangles=False) if polys else None
        # (With what is hidden from the picture too: a glass wall the file hides is still a wall to walk into.)
        self.hidden = hidden_tree(meshes)
        xyz = np.array(verts, dtype=float) if verts else np.zeros((1, 3))
        self.low = xyz.min(axis=0)
        self.high = xyz.max(axis=0)
        # The extent to search: where the place's things stand (its grounds can reach far beyond them).
        things = [o for o in meshes if o.type == "MESH" and not o.get("nb_ground")]
        pts = []
        for o in things:
            pts += [(o.matrix_world @ Vector(c))[:2] for c in o.bound_box]
        p = np.array(pts) if pts else xyz[:, :2]
        self.bounds = (float(p[:, 0].min()) - 1.0, float(p[:, 1].min()) - 1.0, float(p[:, 0].max()) + 1.0, float(p[:, 1].max()) + 1.0)

    def cast(self, origin, direction, far=L.NOTHING_M):
        loc, normal, index, dist = self.tree.ray_cast(origin, direction, far)
        if loc is None:
            return math.inf, -1, 0.0
        n = normal if normal.dot(direction) < 0 else -normal
        return dist, self.owner[index] if index is not None and index < len(self.owner) else -1, n.z

    def floors(self, x: float, y: float, height: float, most: int = MOST_FLOORS) -> list[tuple[float, bool]]:
        """The surfaces to stand on at (x, y), from the top: facing up, with room for the eye over them; each with
        whether something covers it (a ceiling: indoors)."""
        out = []
        top = self.high[2] + 1.0
        origin = Vector((x, y, top))
        above = math.inf
        for _ in range(12):
            loc, normal, _index, dist = self.tree.ray_cast(origin, DOWN, top - self.low[2] + 2.0)
            if loc is None:
                break
            z = loc.z
            n = normal if normal.dot(DOWN) < 0 else -normal
            if n.z >= L.STAND_NZ and above - z >= height + L.HEAD_M and self.wide(x, y, z):
                out.append((z, math.isfinite(above)))
                if len(out) >= most:
                    break
            above = z
            origin = Vector((x, y, z - 1e-3))
        return out

    def wide(self, x: float, y: float, z: float) -> bool:
        """Whether the surface at height z under (x, y) runs on STAND_WIDE_M each way (a floor, not a thing's top)."""
        for dx, dy in ((STAND_WIDE_M, 0.0), (-STAND_WIDE_M, 0.0), (0.0, STAND_WIDE_M), (0.0, -STAND_WIDE_M)):
            origin = Vector((x + dx, y + dy, z + STAND_LEVEL_M))
            loc, normal, _index, _dist = self.tree.ray_cast(origin, DOWN, 2 * STAND_LEVEL_M)
            if loc is None or abs(normal.z) < L.STAND_NZ:
                return False
        return True

    def over_slab(self, at: Vector) -> tuple[float, float] | None:
        """(the ceiling's underside, the floor of the room under it) when the eye at `at` is over a ceiling (a slab with
        a room under it, locate.ABOVE_CEILING); None when it is not."""
        loc, normal, _i, dist = self.tree.ray_cast(at, DOWN, L.EYE_OVER_SLAB_M)
        if loc is None or abs(normal.z) < L.STAND_NZ:
            return None
        inside, back, _i, _d = self.tree.ray_cast(loc + DOWN * 1e-3, DOWN, L.SLAB_M)
        # Going on down from its top, the slab's underside is met from inside (its normal turned the ray's way).
        if inside is None or back.dot(DOWN) <= 0.0:
            return None
        under = [z for z, _ in self.floors(at.x, at.y, 0.0, 12) if z <= inside.z - L.ROOM_UNDER_M]
        return (inside.z, max(under)) if under else None

    def hanging_under(self, at: Vector, over: float = 0.0) -> float | None:
        """The lowest underside of a thing hanging from a ceiling under the eye at `at` (locate.ABOVE_HANGING), indoors;
        None when there is none (or nothing is over the eye). `over`: up to this much (m) over the eye too (the
        ceiling itself, for an eye the tool lifts)."""
        if not indoors(self, at):
            return None
        under = [z for z, _ in self.floors(at.x, at.y, 0.0, 12) if z <= at.z]
        if not under or at.z - max(under) <= L.HANG_FROM_M:
            return None
        start = max(under) + L.HANG_FROM_M
        lows = []
        for r in (0.0, L.HANG_REACH_M / 3, 2 * L.HANG_REACH_M / 3, L.HANG_REACH_M):
            for k in range(8 if r else 1):
                a = k * math.pi / 4
                origin = Vector((at.x + r * math.cos(a), at.y + r * math.sin(a), start))
                loc, normal, index, _d = self.tree.ray_cast(origin, UP, at.z + over - start)
                # (A face looking down, met from under it: not the inside of a solid thing the point is in.)
                if loc is not None and normal.z <= -L.STAND_NZ and self.owner[index] not in self.plants:
                    lows.append(loc.z)
        return min(lows) if lows else None

    def eye(self, x: float, y: float, fz: float, height: float) -> Vector:
        """The eye `height` over the floor at fz, under the things hanging from the ceiling over it (ABOVE_HANGING)."""
        at = Vector((x, y, fz + height))
        if height > L.HANG_FROM_M:
            low = self.hanging_under(at)
            if low is not None:
                at.z = max(fz + L.HANG_FROM_M - L.CEILING_CLEAR_M, low - L.CEILING_CLEAR_M)
        return at

    def ledge(self, at: Vector) -> bool:
        """Whether a floor (the ground, a floor as wide as a room's) round the eye, within LEDGE_REACH_M, has its top less
        than LEDGE_UNDER_M under it (not the floor it stands on: one LEDGE_UNDER_M or more under it)."""
        for k in range(8):
            a = k * math.pi / 4
            origin = Vector((at.x + L.LEDGE_REACH_M * math.cos(a), at.y + L.LEDGE_REACH_M * math.sin(a), at.z))
            loc, normal, index, _d = self.tree.ray_cast(origin, DOWN, L.LEDGE_UNDER_M)
            # (The ground or a floor, not a thing's top: a counter beside the eye is no step.)
            if loc is None or abs(normal.z) < L.STAND_NZ or index is None or not self.floorlike[self.owner[index]]:
                continue
            # (And a top with room to stand on: a room's shell is often one mesh with its floor, and a window's sill
            # or the wall under it is no step. 2026-12-08: an eye 0.7 m from a café's window was moved off for the
            # sill 0.55 m under it.)
            wide = 0
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                beside = Vector((loc.x + dx * L.LEDGE_WIDE_M, loc.y + dy * L.LEDGE_WIDE_M, loc.z + L.LEDGE_LEVEL_M))
                near = self.tree.ray_cast(beside, DOWN, 2 * L.LEDGE_LEVEL_M)
                wide += near[0] is not None and abs(near[1].z) >= L.STAND_NZ
            if wide >= 3:
                return True
        return False

    def walled_off(self, at: Vector, feet: Vector) -> bool:
        """Whether a wall or a glass wall stands between the eye's spot and feet on a floor (seen over it, through
        the glass: r12 3831): what is across the way from one to the other at a person's knee, waist and head over
        the feet's floor, all three (a desk or a sofa is across it at one or two)."""
        flat = Vector((feet.x - at.x, feet.y - at.y, 0.0))
        if flat.length < 2 * L.WALL_SLACK_M:
            return False
        way = flat.normalized()
        # (Over the higher of the two floors: a terrace a step under the room's floor is seen past its glass's sill.)
        under = self.tree.ray_cast(at, DOWN, L.NOTHING_M)[0]
        base = max(feet.z, under.z if under is not None else feet.z)
        reach = flat.length - L.WALL_SLACK_M

        def blocked(h: float) -> bool:
            origin = Vector((at.x, at.y, base + h))
            return self.tree.ray_cast(origin, way, reach)[0] is not None or (
                self.hidden is not None and self.hidden.ray_cast(origin, way, reach)[0] is not None
            )

        return L.walled(blocked)

    def on_thing(self, at: Vector, fz: float) -> bool:
        """Whether the eye at `at`, over its floor at `fz`, stands over a thing (locate.ON_THING_M): no one stands on
        a table to draw a room."""
        r = L.BODY_R_M
        for dx, dy in ((0.0, 0.0), (r, 0.0), (-r, 0.0), (0.0, r), (0.0, -r)):
            origin = Vector((at.x + dx, at.y + dy, at.z))
            loc = self.tree.ray_cast(origin, DOWN, max(0.0, at.z - fz))[0]
            if loc is not None and loc.z > fz + L.ON_THING_M:
                return True
        return False

    def clear(self, at: Vector) -> bool:
        """Nothing within reach of the eye round it."""
        for k in range(8):
            a = k * math.pi / 4
            d = Vector((math.cos(a), math.sin(a), 0.0))
            if self.tree.ray_cast(at, d, L.CLEAR_M)[0] is not None:
                return False
        return True


def things_middle(meshes) -> tuple[float, float, float]:
    """The middle of a place's things (its grounds left out: they can reach far beyond them), in m."""
    pts = []
    for o in meshes:
        if o.type == "MESH" and not o.hide_render and not o.get("nb_ground"):
            pts += [(o.matrix_world @ Vector(c))[:] for c in o.bound_box]
    if not pts:
        pts = [(o.matrix_world @ Vector(c))[:] for o in meshes for c in o.bound_box]
    p = np.array(pts, dtype=float)
    return tuple(float(v) for v in (p.min(axis=0) + p.max(axis=0)) / 2)


#: A thing lower than this share of its width lies flat like a ground (a site's slab, a city's low mass).
SPRAWL_SHARE = 0.02


def things_extent(meshes) -> tuple[tuple[float, float, float], float, float]:
    """A place's things (its grounds left out, and what lies flat and sprawls like one: a site's slab, a city's low
    mass round it): their middle, how far they reach from it across, and their top (m). (r6: a headquarters 720 m
    across in a city mass 3.8 km across was looked at from 6 km off.)"""
    pts = []
    for o in meshes:
        if o.type == "MESH" and not o.hide_render and not o.get("nb_ground"):
            box = [(o.matrix_world @ Vector(c))[:] for c in o.bound_box]
            size = np.ptp(np.array(box, dtype=float), axis=0)
            if size[2] < SPRAWL_SHARE * max(size[0], size[1]):
                continue
            pts += box
    if not pts:
        pts = [(o.matrix_world @ Vector(c))[:] for o in meshes for c in o.bound_box]
    p = np.array(pts, dtype=float)
    middle = (p.min(axis=0) + p.max(axis=0)) / 2
    reach = float(np.hypot(*(p.max(axis=0) - p.min(axis=0))[:2]) / 2)
    return tuple(float(v) for v in middle), reach, float(p[:, 2].max())


def _cameras(shot: dict):
    """The camera for each way the first vanishing point's axis may run (only the author's, when given)."""
    given = (shot.get("place") or {}).get("axes")
    ways = [given] if given else [[a] for a in L.FIRST_AXES]
    out = []
    for axes in ways:
        try:
            cam = fit_camera({**shot, "place": {**(shot.get("place") or {}), "axes": axes}})
        except CameraError:
            continue
        if cam is not None:
            out.append((list(axes), cam))
    return out


def _score(place: Place, at: Vector, rays, feet=()) -> tuple[float, dict]:
    dirs, rows, below = rays
    dist = np.empty(len(dirs))
    things = np.empty(len(dirs), dtype=int)
    nz = np.empty(len(dirs))
    for i, d in enumerate(dirs):
        dist[i], things[i], nz[i] = place.cast(at, Vector(d))
    score, parts = L.score_view(dist, things, nz, rows, below, place.floor_things)
    # The rough's people: their feet on a floor, not on a thing.
    on_floor = on_thing = outside = 0
    for d in feet:
        far, owner, up = place.cast(at, Vector(d))
        if owner < 0 or up < L.STAND_NZ:
            continue
        if place.floorlike[owner]:
            if place.walled_off(at, at + Vector(d).normalized() * far):
                outside += 1
            else:
                on_floor += L.FEET_NEAR_M <= far <= L.FEET_FAR_M
        else:
            on_thing += 1
    extra, feet_parts = L.feet_score(on_floor, on_thing, len(feet), outside)
    return score + extra, {**parts, **feet_parts}


def locate(shot: dict, meshes, areas: list[dict] | None = None, named=()) -> tuple[L.Spot, float, float, bool] | None:
    """The best spot for a shot's camera in a place: (spot, the floor's z, the eye's height, height assumed); within
    the named area the shot gives (camera.spot), when it gives one the place has."""
    place = Place(meshes)
    if place.tree is None:
        return None
    height, assumed = L.eye_height(shot)
    cams = _cameras(shot)
    if not cams:
        return None
    coarse = [(axes, L.picture_rays(cam, *L.COARSE_RAYS)) for axes, cam in cams]
    fine = {tuple(axes): L.picture_rays(cam, *L.FINE_RAYS) for axes, cam in cams}
    held = {tuple(axes): cam for axes, cam in cams}
    subjects = subjects_of(shot, meshes, named)

    def scored(at, axes, rays):
        s, parts = _score(place, at, rays, feet[axes])
        extra, said = subject_score(held[axes], place, at, subjects)
        return s + extra, {**parts, **said}

    # The rough's people's feet, as rays of each camera.
    walkers = [p.feet for p in people_of(shot, frame_of(shot["frame"])) if p.feet is not None] if shot.get("frame") else []
    feet = {tuple(axes): [cam.ray(q) for q in walkers] for axes, cam in cams}
    allowed = L.area_filter((shot.get("camera") or {}).get("spot"), areas or [])
    bounds = place.bounds
    area = next((a for a in areas or [] if a["name"] == (shot.get("camera") or {}).get("spot")), None)
    if area:
        bounds = tuple(area["boxM"])
    spots = [xy for xy in L.grid(bounds, L.REFINE_STEP_M * 2 if area else L.STEP_M) if allowed is None or allowed(xy)]
    floors_at = {xy: place.floors(xy[0], xy[1], height) for xy in spots}
    # The ground from every surface facing up (with no room asked over it): a high eye must not lift it to the roofs.
    ground = L.ground_level([min(z for z, _ in fl) for xy in spots if (fl := place.floors(xy[0], xy[1], 0.0, 12))])

    def standing(floors):
        # Near the place's ground only: a flat roof, or a roof's slab under an overhang, is no place to stand.
        return [z for z, _covered in floors if z <= ground + L.ROOF_ABOVE_M]

    best: list = []
    for xy in spots:
        for fz in standing(floors_at[xy]):
            at = place.eye(xy[0], xy[1], fz, height)
            if not place.clear(at) or (height >= L.LEDGE_UNDER_M and place.ledge(at)) or place.on_thing(at, fz):
                continue
            for axes, rays in coarse:
                s, _ = scored(at, tuple(axes), rays)
                item = (s, xy, fz, tuple(axes))
                if len(best) < L.REFINE:
                    heapq.heappush(best, item)
                elif s > best[0][0]:
                    heapq.heapreplace(best, item)
    if not best:
        return None
    winner = None
    for _, xy, _fz, axes in sorted(best, reverse=True):
        for q in L.around(xy):
            if allowed is not None and not allowed(q):
                continue
            for fz in standing(place.floors(q[0], q[1], height)):
                at = place.eye(q[0], q[1], fz, height)
                if not place.clear(at) or (height >= L.LEDGE_UNDER_M and place.ledge(at)) or place.on_thing(at, fz):
                    continue
                s, parts = scored(at, axes, fine[axes])
                if winner is None or s > winner[0].score:
                    winner = (L.Spot((q[0], q[1], at.z), list(axes), s, parts), fz)
    if winner is None:
        return None
    # (Its height lowered under the beams: the height it has.)
    return winner[0], winner[1], round(winner[0].position[2] - winner[1], 3), assumed


def spot_trouble(place: Place, at: Vector, rays, areas: list[dict]) -> list[str]:
    """Why no one could stand at a spot to draw this picture (none when one could)."""
    why = []
    if place.over_slab(at) is not None:
        why.append(L.ABOVE_CEILING)
    elif place.hanging_under(at) is not None:
        why.append(L.ABOVE_HANGING)
    if not place.clear(at):
        why.append(L.IN_WALL)
    elif place.ledge(at) and not _low_eye(place, at):
        why.append(L.LEDGE)
    if areas and not any(L.inside(a["boxM"], (at.x, at.y)) for a in areas):
        _, parts = _score(place, at, rays)
        if parts["close"] > L.THROUGH_WALL_CLOSE:
            why.append(L.THROUGH_WALL)
    return why


def _low_eye(place: Place, at: Vector) -> bool:
    """An eye asked low over its own floor (under LEDGE_UNDER_M: a worm's eye), which a ledge does not trouble."""
    under = [z for z, _ in place.floors(at.x, at.y, 0.0, 12) if z <= at.z]
    return bool(under) and at.z - max(under) < L.LEDGE_UNDER_M


def repair_spot(shot: dict, place: Place, areas: list[dict]) -> tuple[L.Spot, list[str]] | None:
    """The nearest good spot to the author's (camera.positionM) when theirs is one no one could stand at: the same
    turn (ruler, place.axes) and the same eye height over the floor, within REPAIR_M; None when theirs is fine or
    nothing near is better."""
    if place.tree is None:
        return None
    try:
        cam = fit_camera(shot)
    except CameraError:
        return None
    if cam is None:
        return None
    pos = [float(v) for v in shot["camera"]["positionM"]]
    at = Vector(pos)
    coarse = L.picture_rays(cam, *L.COARSE_RAYS)
    why = spot_trouble(place, at, coarse, areas)
    if not why:
        return None
    slab = place.over_slab(at) if L.ABOVE_CEILING in why else None
    if L.ABOVE_HANGING in why:
        # Under the beams and the lamps, at the same spot.
        low = place.hanging_under(at)
        under = [z for z, _ in place.floors(pos[0], pos[1], 0.0, 12) if z <= pos[2]]
        floor_z = max(under) if under else float(place.low[2])
        pos[2] = max(floor_z + L.HANG_FROM_M - L.CEILING_CLEAR_M, low - L.CEILING_CLEAR_M)
        at = Vector(pos)
        if not spot_trouble(place, at, coarse, areas):
            spot = L.Spot((pos[0], pos[1], pos[2]), list((shot.get("place") or {}).get("axes") or []), 0.0, {})
            return spot, why
    if slab is not None:
        # Over a ceiling: down into the room under it, as high as it lets the eye be.
        ceiling, floor = slab
        at = Vector((pos[0], pos[1], ceiling - L.CEILING_CLEAR_M))
        pos[2] = at.z
        if not spot_trouble(place, at, coarse, areas):
            spot = L.Spot((pos[0], pos[1], pos[2]), list((shot.get("place") or {}).get("axes") or []), 0.0, {})
            return spot, why
        height = at.z - floor
    else:
        under = [z for z, _ in place.floors(pos[0], pos[1], 0.0, 12) if z <= pos[2]]
        floor = max(under) if under else float(place.low[2])
        height = max(0.3, pos[2] - floor)
    # Stay in the room the author meant: the area the spot is in, else the nearest one.
    area = None
    if areas:
        area = min(areas, key=lambda a: math.hypot(*L.box_gap(a["boxM"], pos[:2])))
    best = None
    for q in L.around((pos[0], pos[1]), L.REFINE_STEP_M, L.REPAIR_M):
        d = math.hypot(q[0] - pos[0], q[1] - pos[1])
        if d > L.REPAIR_M or (area is not None and not L.inside(area["boxM"], q, L.CLEAR_M)):
            continue
        floors = [z for z, _ in place.floors(q[0], q[1], height)]
        if not floors:
            continue
        fz = min(floors, key=lambda z: abs(z - floor))
        if abs(fz - floor) > L.ROOF_ABOVE_M:
            continue
        p = Vector((q[0], q[1], fz + height))
        if spot_trouble(place, p, coarse, areas):
            continue
        s, parts = _score(place, p, coarse)
        s -= L.MOVE_COST * d
        if best is None or s > best.score:
            best = L.Spot((q[0], q[1], fz + height), list((shot.get("place") or {}).get("axes") or []), s, parts)
    return (best, why) if best is not None else None


def feet_walled_off(shot: dict, place: Place) -> int:
    """How many of the rough's people stand past a wall or a glass wall from the camera (Place.walled_off)."""
    if not shot.get("frame") or place.tree is None:
        return 0
    try:
        cam = fit_camera(shot)
    except CameraError:
        return 0
    if cam is None:
        return 0
    at = Vector(cam.position)
    n = 0
    for person in people_of(shot, frame_of(shot["frame"])):
        if person.feet is None:
            continue
        d = Vector(cam.ray(person.feet)).normalized()
        far, owner, up = place.cast(at, d)
        if owner >= 0 and up >= L.STAND_NZ and place.floorlike[owner] and place.walled_off(at, at + d * far):
            n += 1
    return n


def figure_spot(shot: dict, place: Place) -> str | None:
    """The spot's eye height (camera.positionM) set to what the rough's people say, when they come out no person's
    size on the floor under it (locate.figure_eye): `shot` changed, with the tool's assumption; the words, or None."""
    pos = [float(v) for v in shot["camera"]["positionM"]]
    under = [z for z, _ in place.floors(pos[0], pos[1], 0.0, 12) if z <= pos[2]]
    floor = max(under) if under else float(place.low[2])
    said = L.figure_eye(shot, floor)
    if said is None:
        return None
    eye, words = said
    # (Under the ceiling and what hangs from it: r30's eyes lifted over the people's heads; a head's room under
    # the ceiling, not the ceiling's face: r31 3793 and 3794, eyes at 2.95 and 3.0 m under a ceiling at 3.0 m,
    # "a camera in the ceiling, where no one could be", two groups of critics.)
    at = place.eye(pos[0], pos[1], floor, eye) if eye > pos[2] - floor else Vector((pos[0], pos[1], floor + eye))
    if eye > pos[2] - floor and eye > L.HANG_FROM_M:
        low = place.hanging_under(Vector((pos[0], pos[1], floor + min(eye, L.HANG_FROM_M + 0.01))), L.FIGURE_EYE_RANGE[1])
        if low is not None and at.z > low - L.FIGURE_HEADROOM_M:
            at.z = max(floor + L.HANG_FROM_M, low - L.FIGURE_HEADROOM_M)
            words += f"（天井・下がった物の {L.FIGURE_HEADROOM_M:.1f} m 下まで: {at.z - floor:.2f}m）"
    new = [round(pos[0], 3), round(pos[1], 3), round(float(at.z), 3)]
    # (Not to a height that sets the people past a wall or a glass wall: r12 3831, the eye lifted from 1.5 m to
    # 2.52 m put two of them on the terrace past the glass. Their size is the drawing's own: a manga's people grow
    # and shrink, the room does not.)
    if feet_walled_off(dict(shot, camera={**shot["camera"], "positionM": new}), place) > feet_walled_off(shot, place):
        return None
    shot["camera"]["positionM"] = new
    shot.setdefault("requirement", {}).setdefault("assumptions", []).append(
        {"path": "camera.positionM", "value": shot["camera"]["positionM"], "by": "tool", "note": words}
    )
    return words


def stage_things(data: dict, shot: dict, asset, meshes, place: Place) -> tuple[dict, list[str]]:
    """The things a place's note sets down (locate.things_of: a van parked on its drive) that the shot's words name,
    or its objects hold with no spot: put where the note says (on the ground under it, at its angle), as the tool's
    assumption. The place's model holding one already, or the author saying it is not in the picture: as it was
    (r6: the van the lines ask for, absent from four panels: the note gives its spot, the model has no van)."""
    import copy

    from ..checks import named_things, thing_box
    from ..instruction import frame_of
    from ..shapes import kind_of
    from ..sizes import usual_size

    noted = L.things_of(asset)
    if not noted:
        return shot, []
    named = {k: w for k, w in named_things(data, shot)}
    loose = {kind_of(o): o for o in shot.get("objects") or [] if not o.get("positionM")}
    modelled = {kind_of({"label": o.name}) for o in meshes}
    unseen = set(shot.get("unseen") or [])
    out, words = None, []
    for t in noted:
        kind = t["kind"]
        if kind in unseen or kind in modelled or (kind not in named and kind not in loose):
            continue
        x, y = t["positionM"][:2]
        if len(t["positionM"]) > 2:
            z = float(t["positionM"][2])
        else:
            under = place.floors(x, y, 0.0, 12)
            open_sky = [z for z, covered in under if not covered]
            z = max(open_sky) if open_sky else (min(z for z, _ in under) if under else 0.0)
        at = [round(float(x), 3), round(float(y), 3), round(float(z), 3)]
        out = out or copy.deepcopy(shot)
        objects = out.setdefault("objects", [])
        held = next((o for o in objects if not o.get("positionM") and kind_of(o) == kind), None)
        if held is None:
            frame = frame_of(out["frame"])
            x0, y0, x1, y1 = thing_box(out, frame) or out["frame"]["boxMm"]
            shape = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
            held = {"id": f"named-{kind}", "label": named.get(kind) or t["name"], "shapeMm": shape}
            size = usual_size(held["label"]) or usual_size(t["name"])
            if size:
                held["sizeM"] = list(size)
            objects.append(held)
        held["positionM"] = at
        if t.get("turnDeg") is not None:
            held["turnDeg"] = float(t["turnDeg"])
        said = (
            f"場所のメモにある「{t['name']}」を ({at[0]:.1f}, {at[1]:.1f}) m、地面 {at[2]:.2f} m"
            + (f"、向き {t['turnDeg']:.0f}°" if t.get("turnDeg") is not None else "")
            + " に置いた（ネームの言葉が名前を出している。写らないなら点検で「写らない」）"
        )
        out.setdefault("requirement", {}).setdefault("assumptions", []).append(
            {"path": f"objects/{held['id']}/positionM", "value": at, "by": "tool", "note": said}
        )
        words.append(said)
    return (out or shot), words


#: A thing's range this share of the picture or more says nothing of where or how tall the rough draws it.
WHOLE_SHARE = 0.6


def subjects_of(shot: dict, meshes, named=()) -> list[dict]:
    """What the picture is of, for choosing the spot: {"at": a world point, "half": how far it reaches across and up
    from it (m), "target": where on the picture the rough puts it or None, "tall": how tall the rough draws it (px)
    or None, "weight"}. The shot's things set down on the top view (positionM), at the middle of their height, where
    its rough draws them; outside the place's buildings (camera.spot 外), the place itself, anywhere in the picture
    (r6: a camera over a house turned to its garden, a van out of four panels that name it), the things or not."""
    from ..instruction import frame_of

    out = []
    frame = frame_of(shot["frame"]) if shot.get("frame") else None
    for o in shot.get("objects") or []:
        if not o.get("positionM"):
            continue
        p = [float(v) for v in o["positionM"]] + [0.0] * (3 - len(o["positionM"]))
        w, _d, h = (float(v) for v in (o.get("sizeM") or [1.0, 1.0, 1.5]))
        target = tall = None
        if frame is not None and o.get("shapeMm"):
            a, b, c, d = frame.px_box(o["shapeMm"])
            if (c - a) * (d - b) < WHOLE_SHARE * frame.width * frame.height:
                target, tall = ((a + c) / 2, (b + d) / 2), d - b
            # (A range the whole picture: no rough of it, put at the place's note (stage_things): neither where nor
            # how tall. r9: a van "as tall as the picture" drew the spot 3 m off it, the house 0 % of the picture.)
        out.append({"at": (p[0], p[1], p[2] + h / 2), "half": (w / 2, h / 2), "target": target, "tall": tall, "weight": 1.0})
    # The things the words name that the place's model holds (its screen, its stairs: locate.place_kind), the largest
    # of each kind: in the picture (r11: the director on the living room's screen, a van and its stairs, out of the
    # picture). A screen the words call in (checks.CALL_WORDS, no 画面 said) weighs less: a hint.
    for kind, word in named:
        held = [o for o in meshes if o.type == "MESH" and not o.hide_render and L.place_kind(o.name) == kind]
        if not held:
            continue
        o = max(held, key=lambda o: _extent(o)[2])
        lo, hi, _ = _extent(o)
        w, d, h = (hi[i] - lo[i] for i in range(3))
        out.append(
            {
                "at": ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2),
                "half": (max(w, d) / 2, h / 2),
                "target": None,
                "tall": None,
                "weight": 0.5 if kind == "tv" and word == "画面" else 1.0,
            }
        )
    # Outside, the place itself too, beside the things set down at it (r9: a van parked on the drive, and a spot
    # 2.9 m off it that showed the van and none of the house: the place 0 % of the picture).
    if (shot.get("camera") or {}).get("spot") == L.OUTSIDE:
        middle, reach, top = things_extent(meshes)
        half_up = max(0.5, (top - (middle[2] - (top - middle[2]))) / 2)
        out.append({"at": middle, "half": (min(reach, 15.0) / 2, half_up), "target": None, "tall": None, "weight": 0.6})
    return out


def _extent(o) -> tuple[list[float], list[float], float]:
    """An object's box in the world (low corner, high corner) and its volume's size (the largest side's area)."""
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    sides = sorted(hi[i] - lo[i] for i in range(3))
    return lo, hi, sides[2] * sides[1]


def subject_score(cam, place: Place, at: Vector, subjects) -> tuple[float, dict]:
    """How well a spot shows the picture's subjects (subjects_of): each in the picture (+1), near where the rough puts
    it and as tall as the rough draws it, not behind something nearer (its middle and four points round it: a house
    behind a hedge's crowns is hidden though a gap shows its middle); out of the picture or hidden, much worse.
    0 with no subjects."""
    if not subjects:
        return 0.0, {}
    seen = 0
    hidden_share = 0.0
    score = 0.0
    held = dataclasses.replace(cam, position=(at.x, at.y, at.z))
    w, h = cam.width, cam.height
    for sub in subjects:
        p, weight = sub["at"], sub["weight"]
        q = held.project(p)
        if q is None or not (-0.02 * w <= q[0] <= 1.02 * w and -0.02 * h <= q[1] <= 1.02 * h):
            score -= SUBJECT_OUT * weight
            continue
        seen += 1
        score += weight
        if sub.get("target") is not None:
            score -= SUBJECT_OFF * weight * math.dist(q, sub["target"]) / cam.longer
        across, up = sub["half"]
        # Its sides and its top and foot in the picture: a subject cut by the frame (r11: a van's back half out of
        # the picture's left edge) is only partly in it.
        way0 = Vector(p) - at
        side0 = way0.cross(UP)
        side0 = side0.normalized() if side0.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        rim = [Vector(p) + side0 * across * k for k in (-1, 1)] + [Vector(p) + UP * up * k for k in (-1, 1)]
        outside = 0
        for point in rim:
            r = held.project(tuple(point))
            outside += r is None or not (0.0 <= r[0] <= w and 0.0 <= r[1] <= h)
        score -= SUBJECT_CUT * weight * outside / len(rim)
        if not sub.get("tall"):
            # No size from the rough: at least SUBJECT_LEAST of the picture's height (r11: a van the words name 46 m
            # off, 7 % of the picture's height).
            top, foot = held.project((p[0], p[1], p[2] + up)), held.project((p[0], p[1], p[2] - up))
            if top is not None and foot is not None:
                tall = abs(foot[1] - top[1])
                if tall < SUBJECT_LEAST * h:
                    score -= SUBJECT_SMALL * weight * min(math.log(SUBJECT_LEAST * h / max(tall, 1.0)), 2.0)
        if sub.get("tall"):
            top, foot = held.project((p[0], p[1], p[2] + up)), held.project((p[0], p[1], p[2] - up))
            if top is not None and foot is not None and abs(foot[1] - top[1]) > 1.0:
                # As tall as the rough draws it (r7: a van drawn twice the rough's size, from 6.5 m off).
                score -= SUBJECT_SIZE * weight * min(abs(math.log(abs(foot[1] - top[1]) / sub["tall"])), 2.0)
        # Its middle, and four points round it across and up (toward the camera's sides and up and down).
        way = Vector(p) - at
        side = way.cross(UP)
        side = side.normalized() if side.length > 1e-6 else Vector((1.0, 0.0, 0.0))
        points = [Vector(p)] + [Vector(p) + side * across * k * 0.6 for k in (-1, 1)] + [Vector(p) + UP * up * k * 0.6 for k in (-1, 1)]
        blocked = 0
        for point in points:
            ray = point - at
            far = ray.length
            if far > 1e-6:
                dist, _thing, _nz = place.cast(at, ray.normalized(), far)
                blocked += dist < far - SUBJECT_REACH_M
        share = blocked / len(points)
        hidden_share += share
        score -= SUBJECT_HIDDEN * weight * share
    return score, {"subjectsSeen": seen, "subjectsHidden": round(hidden_share, 2), "subjects": len(subjects)}


#: A subject out of the picture, hidden behind something nearer than it (by more than its reach), off where the rough
#: puts it (per the picture's longer side).
SUBJECT_OUT = 3.0
#: (Hidden all over; each of its five points hidden, a fifth of it.)
SUBJECT_HIDDEN = 2.5
SUBJECT_REACH_M = 2.5
SUBJECT_OFF = 2.0
#: …and drawn a different size from the rough's (× the log of the ratio, at most twice that).
SUBJECT_SIZE = 1.0
#: A subject's sides cut by the frame (all four out: this much).
SUBJECT_CUT = 1.5
#: A subject the rough gives no size: at least this share of the picture's height, the shortfall counting this
#: much (r14 3804: a van the words name, "早く乗ってください", 29 m off at 13 % of the height behind a gate post: three
#: evaluators' blocker; with 15 % and the size's own weight it cost the spot 0.14).
SUBJECT_LEAST = 0.25
SUBJECT_SMALL = 2.5


#: The second vanishing point's axis for the first's (90° left of it, as camera.py turns the world).
SECOND = {"+X": "+Y", "+Y": "-X", "-X": "-Y", "-Y": "+X"}


def fill_spot(data: dict, shot: dict, instruction_path) -> tuple[dict, dict | None]:
    """A shot in a place whose camera has no position: the place loaded, a spot found (locate), and the shot with
    camera.positionM (and place.axes, the eye's height when not given) as the tool's assumptions. Others as they are."""
    from pathlib import Path

    from ..assets import read_assets
    from ..plan import _place_entry, folder_of, instruction_dir
    from . import scene as bscene

    place = shot.get("place") or {}
    cam_cfg = shot.get("camera") or {}
    look = shot.get("look") or {}
    no_ruler = not (shot.get("ruler") or {}).get("horizonMm")
    if not place.get("asset") or (cam_cfg.get("positionM") and look.get("setting") and cam_cfg.get("keep")):
        return shot, None
    if no_ruler and not cam_cfg.get("positionM") and not cam_cfg.get("heightM"):
        return shot, None
    if not no_ruler:
        try:
            if fit_camera(shot) is None:
                return shot, None
        except CameraError:
            return shot, None
    path = Path(instruction_path).resolve()
    assets_dir = folder_of(data, "assets", instruction_dir(path))
    assets = read_assets(assets_dir)[0] if assets_dir else []
    asset = next((a for a in assets if a.kind == "place" and a.name == place["asset"]), None)
    if asset is None:
        return shot, None
    bscene.reset()
    coll = bscene.add_place(_place_entry(asset, assets_dir, place))
    meshes = [o for o in coll.all_objects if o.type == "MESH"]
    shot, staged = stage_things(data, shot, asset, meshes, Place(meshes))
    said_staged = "。".join(staged)
    found_spot = _fill(data, shot, asset, meshes, place, cam_cfg, look, no_ruler)
    bscene.reset()
    out, told = found_spot
    if staged:
        told = {**(told or {}), "words": "。".join(w for w in (said_staged, (told or {}).get("words")) if w)}
    return out, told


def _fill(data: dict, shot: dict, asset, meshes, place: dict, cam_cfg: dict, look: dict, no_ruler: bool):
    import copy

    if no_ruler and not cam_cfg.get("positionM"):
        # No ruler, no spot, only a height: above the place's things, it looks down on the place; else as it was.
        middle, reach, top = things_extent(meshes)
        if float(cam_cfg["heightM"]) <= top:
            return shot, None
        eye, aimed, words = aim_down(frame_of(shot["frame"]), middle, reach, float(cam_cfg["heightM"]), cam_cfg.get("lensMm"))
        out = copy.deepcopy(shot)
        out["ruler"] = aimed["ruler"]
        out["camera"]["positionM"] = eye
        out.setdefault("place", {})["axes"] = aimed["axes"]
        assumptions = out.setdefault("requirement", {}).setdefault("assumptions", [])
        assumptions.append({"path": "ruler", "value": aimed["ruler"], "by": "tool", "note": words[0]})
        assumptions.append({"path": "camera.positionM", "value": eye, "by": "tool", "note": words[0]})
        _settle_setting(out, Place(meshes), Vector(eye), L.areas_of(asset))
        return out, {"words": words[0]}
    if no_ruler:
        # No ruler, a spot given: the camera looks at the place (its things' middle), as the tool's assumption.
        out = copy.deepcopy(shot)
        aimed, words = aim_ruler(frame_of(shot["frame"]), cam_cfg["positionM"], things_middle(meshes), cam_cfg.get("lensMm"))
        out["ruler"] = aimed["ruler"]
        out.setdefault("place", {})["axes"] = aimed["axes"]
        out.setdefault("requirement", {}).setdefault("assumptions", []).append(
            {"path": "ruler", "value": aimed["ruler"], "by": "tool", "note": words[0]}
        )
        _settle_setting(out, Place(meshes), Vector(cam_cfg["positionM"]), L.areas_of(asset))
        return out, {"words": words[0]}
    if cam_cfg.get("positionM"):
        # The author's spot: whether it is under a roof (indoors) is told by the place; a spot no one could stand
        # at (in a wall, outside the room looking through its wall) is moved to the nearest that one can.
        out = copy.deepcopy(shot)
        where = Place(meshes)
        said = None
        if not cam_cfg.get("keep"):
            eyed = figure_spot(out, where)
            if eyed:
                said = eyed
            moved = repair_spot(out, where, L.areas_of(asset))
            if moved is not None:
                spot, why = moved
                old = [round(float(v), 2) for v in out["camera"]["positionM"]]
                out["camera"]["positionM"] = [round(v, 3) for v in spot.position]
                said = (said + "。" if said else "") + L.moved_words(old, spot, why)
                out.setdefault("requirement", {}).setdefault("assumptions", []).append(
                    {"path": "camera.positionM", "value": out["camera"]["positionM"], "by": "tool", "note": said}
                )
        if not look.get("setting"):
            _settle_setting(out, where, Vector(out["camera"]["positionM"]), L.areas_of(asset))
        return out, ({"spot": None, "words": said} if said else None)
    from ..checks import named_things

    found = locate(shot, meshes, L.areas_of(asset), named_things(data, shot))
    if found is None:
        return shot, None
    spot, floor_z, height, height_assumed = found
    out = copy.deepcopy(shot)
    _settle_setting(out, Place(meshes), Vector(spot.position), L.areas_of(asset))
    out.setdefault("camera", {})["positionM"] = [round(v, 3) for v in spot.position]
    assumptions = out.setdefault("requirement", {}).setdefault("assumptions", [])
    assumptions.append(
        {"path": "camera.positionM", "value": out["camera"]["positionM"], "by": "tool", "note": L.spot_words(spot, floor_z, height)}
    )
    if not place.get("axes"):
        axes = [spot.axes[0], SECOND[spot.axes[0]]]
        out.setdefault("place", {})["axes"] = axes
        assumptions.append(
            {"path": "place.axes", "value": axes, "by": "tool", "note": "消失点 1 の向きの軸（場所の中のカメラの位置と一緒に選んだ）"}
        )
    # The eye's height nobody gave: what the rough's people say, when they come out no person's size at a standing
    # eye (r6: three panels at 1.5 m drew their people 0.7 m tall, the eye level above the panel).
    eyed = figure_spot(out, Place(meshes)) if height_assumed else None
    if eyed:
        height = round(out["camera"]["positionM"][2] - floor_z, 3)
    elif height_assumed:
        assumptions.append(
            {
                "path": "camera.heightM",
                "value": height,
                "by": "tool",
                "note": "カメラの高さが決まっていないので、立った人の目の高さ（床から）",
            }
        )
    words = L.spot_words(spot, floor_z, height) + (f"。{eyed}" if eyed else "")
    asked = L.eye_height(shot)[0]
    if not eyed and height < asked - 1e-3:
        words += f"。{L.ABOVE_HANGING}ので、目の高さを {asked:.2f}m → {height:.2f}m に下げた"
    return out, {"spot": spot.as_dict(), "floorM": round(floor_z, 3), "heightM": height, "words": words}


#: Indoors: something over the eye within this (m), and walls round it in this many of 8 ways within INDOOR_WALLS_M.
INDOOR_ROOF_M = 12.0
INDOOR_WALLS = 5
INDOOR_WALLS_M = 25.0


def indoors(place: Place, at: Vector) -> bool:
    """Whether a spot of a place is indoors: a roof over it and walls round it."""
    if place.tree is None or place.tree.ray_cast(at, UP, INDOOR_ROOF_M)[0] is None:
        return False
    walls = 0
    for k in range(8):
        a = k * math.pi / 4
        if place.tree.ray_cast(at, Vector((math.cos(a), math.sin(a), 0.0)), INDOOR_WALLS_M)[0] is not None:
            walls += 1
    return walls >= INDOOR_WALLS


def _settle_setting(shot: dict, place: Place, at: Vector, areas: list[dict] | None = None) -> None:
    """Indoors or out from the place itself, when the author has not said (look.setting, as the tool's assumption):
    under a roof with walls round it, or under a roof in one of the place's named rooms (its note's areas: r6, a
    director's office with a window wall and a door on two sides came out outdoor, its afternoon sun on the desk)."""
    look = shot.setdefault("look", {})
    if look.get("setting"):
        return
    roofed = place.tree is not None and place.tree.ray_cast(at, UP, INDOOR_ROOF_M)[0] is not None
    in_room = roofed and any(L.inside(a["boxM"], (at.x, at.y)) for a in areas or [])
    value = "indoor" if in_room or indoors(place, at) else "outdoor"
    look["setting"] = value
    shot.setdefault("requirement", {}).setdefault("assumptions", []).append(
        {
            "path": "look.setting",
            "value": value,
            "by": "tool",
            "note": "屋内か屋外か決まっていないので、場所の中のカメラの上に屋根と壁があるから屋内"
            if value == "indoor"
            else "屋内か屋外か決まっていないので、場所の中のカメラの上に屋根がないから屋外",
        }
    )

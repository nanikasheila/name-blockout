# SPDX-License-Identifier: GPL-3.0-or-later
"""Cast the rays for locate.py (runs inside Blender): where in a place a panel's camera stands."""

from __future__ import annotations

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
        self.tree = BVHTree.FromPolygons(verts, polys, all_triangles=False) if polys else None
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
    score, parts = L.score_view(dist, things, nz, rows, below)
    # The rough's people: their feet on a floor, not on a thing.
    on_floor = on_thing = 0
    for d in feet:
        far, owner, up = place.cast(at, Vector(d))
        if owner < 0 or up < L.STAND_NZ:
            continue
        if place.floorlike[owner]:
            on_floor += L.FEET_NEAR_M <= far <= L.FEET_FAR_M
        else:
            on_thing += 1
    extra, feet_parts = L.feet_score(on_floor, on_thing, len(feet))
    return score + extra, {**parts, **feet_parts}


def locate(shot: dict, meshes, areas: list[dict] | None = None) -> tuple[L.Spot, float, float, bool] | None:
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
            at = Vector((xy[0], xy[1], fz + height))
            if not place.clear(at):
                continue
            for axes, rays in coarse:
                s, _ = _score(place, at, rays, feet[tuple(axes)])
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
                at = Vector((q[0], q[1], fz + height))
                if not place.clear(at):
                    continue
                s, parts = _score(place, at, fine[axes], feet[axes])
                if winner is None or s > winner[0].score:
                    winner = (L.Spot((q[0], q[1], fz + height), list(axes), s, parts), fz)
    if winner is None:
        return None
    return winner[0], winner[1], height, assumed


def spot_trouble(place: Place, at: Vector, rays, areas: list[dict]) -> list[str]:
    """Why no one could stand at a spot to draw this picture (none when one could)."""
    why = []
    if place.over_slab(at) is not None:
        why.append(L.ABOVE_CEILING)
    if not place.clear(at):
        why.append(L.IN_WALL)
    if areas and not any(L.inside(a["boxM"], (at.x, at.y)) for a in areas):
        _, parts = _score(place, at, rays)
        if parts["close"] > L.THROUGH_WALL_CLOSE:
            why.append(L.THROUGH_WALL)
    return why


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
    shot["camera"]["positionM"] = [round(pos[0], 3), round(pos[1], 3), round(floor + eye, 3)]
    shot.setdefault("requirement", {}).setdefault("assumptions", []).append(
        {"path": "camera.positionM", "value": shot["camera"]["positionM"], "by": "tool", "note": words}
    )
    return words


#: The second vanishing point's axis for the first's (90° left of it, as camera.py turns the world).
SECOND = {"+X": "+Y", "+Y": "-X", "-X": "-Y", "-Y": "+X"}


def fill_spot(data: dict, shot: dict, instruction_path) -> tuple[dict, dict | None]:
    """A shot in a place whose camera has no position: the place loaded, a spot found (locate), and the shot with
    camera.positionM (and place.axes, the eye's height when not given) as the tool's assumptions. Others as they are."""
    import copy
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
    if no_ruler and not cam_cfg.get("positionM"):
        # No ruler, no spot, only a height: above the place's things, it looks down on the place; else as it was.
        middle, reach, top = things_extent(meshes)
        if float(cam_cfg["heightM"]) <= top:
            bscene.reset()
            return shot, None
        eye, aimed, words = aim_down(frame_of(shot["frame"]), middle, reach, float(cam_cfg["heightM"]), cam_cfg.get("lensMm"))
        out = copy.deepcopy(shot)
        out["ruler"] = aimed["ruler"]
        out["camera"]["positionM"] = eye
        out.setdefault("place", {})["axes"] = aimed["axes"]
        assumptions = out.setdefault("requirement", {}).setdefault("assumptions", [])
        assumptions.append({"path": "ruler", "value": aimed["ruler"], "by": "tool", "note": words[0]})
        assumptions.append({"path": "camera.positionM", "value": eye, "by": "tool", "note": words[0]})
        _settle_setting(out, Place(meshes), Vector(eye))
        bscene.reset()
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
        _settle_setting(out, Place(meshes), Vector(cam_cfg["positionM"]))
        bscene.reset()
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
            _settle_setting(out, where, Vector(out["camera"]["positionM"]))
        bscene.reset()
        return out, ({"spot": None, "words": said} if said else None)
    found = locate(shot, meshes, L.areas_of(asset))
    if found is None:
        bscene.reset()
        return shot, None
    spot, floor_z, height, height_assumed = found
    out = copy.deepcopy(shot)
    _settle_setting(out, Place(meshes), Vector(spot.position))
    bscene.reset()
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
    if height_assumed:
        assumptions.append(
            {
                "path": "camera.heightM",
                "value": height,
                "by": "tool",
                "note": "カメラの高さが決まっていないので、立った人の目の高さ（床から）",
            }
        )
    return out, {"spot": spot.as_dict(), "floorM": round(floor_z, 3), "heightM": height, "words": L.spot_words(spot, floor_z, height)}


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


def _settle_setting(shot: dict, place: Place, at: Vector) -> None:
    """Indoors or out from the place itself, when the author has not said (look.setting, as the tool's assumption)."""
    look = shot.setdefault("look", {})
    if look.get("setting"):
        return
    value = "indoor" if indoors(place, at) else "outdoor"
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

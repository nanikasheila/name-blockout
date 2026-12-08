# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a Blockout plan in Blender (runs inside Blender: bpy).

Everything comes from the plan (plan.py): the camera's lens, shift and
matrix, the ground grid, the place (a .blend collection from 素材), boxes
for things, posts, and simple figures. Nothing is decided here.
"""

from __future__ import annotations

import json
import math
import random
import re
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

from ..far import BANDS, TONE_LIFT
from ..groundmarks import KIND_CODES
from ..lines import W_MIN_MM
from ..materials import (
    CELL_WORDS,
    DEFAULT,
    FINE_WORDS,
    FOLIAGE,
    GROUND_AS,
    NATURAL_MATERIALS,
    NATURAL_WORDS,
    SCREEN_WORDS,
    guess_part,
    natural_parts,
)
from ..plants import FAR_M as PLANT_FAR_M
from ..town import FOOTING_M as TOWN_FOOTING_M
from ..town import HEDGE_THICK_M, WALL_THICK_M, beyond, rect, roadside, street_lines
from ..town import STOREY_M as TOWN_STOREY_M

PREFIX = "NB_"
#: Which light the tones take (from above, in front, a little left of the camera's usual view).
LIGHT = Vector((-0.45, -0.6, 0.66)).normalized()


def reset() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def collection(name: str):
    coll = bpy.data.collections.get(PREFIX + name)
    if coll is None:
        coll = bpy.data.collections.new(PREFIX + name)
        bpy.context.scene.collection.children.link(coll)
    return coll


def set_camera(plan: dict):
    scene = bpy.context.scene
    c = plan["camera"]
    data = bpy.data.cameras.new(PREFIX + "camera")
    data.sensor_fit = "AUTO"
    data.sensor_width = c.get("sensorMm", 36.0)
    data.lens = c["lensMm"]
    data.shift_x = c["shiftX"]
    data.shift_y = c["shiftY"]
    data.clip_start = 0.05
    data.clip_end = 1.0e5
    cam = bpy.data.objects.new(PREFIX + "camera", data)
    collection("camera").objects.link(cam)
    cam.matrix_world = Matrix(c["matrixWorld"])
    scene.camera = cam
    w, h = plan["render"]["sizePx"]
    scene.render.resolution_x, scene.render.resolution_y = w, h
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
    return cam


def band_collection(band: str):
    """Where the things of a distance band go (one Freestyle line set each: their lines get thinner with distance)."""
    return collection("band_" + band)


def tone_material(name: str, base: float = 0.0, flat: float | None = None, lift: float = 0.0):
    """Grey by which way a face looks (three steps), as light from LIGHT; `flat` for one grey; `lift`: lighter (farther)."""
    mat = bpy.data.materials.get(PREFIX + name)
    if mat:
        return mat
    mat = bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emit = nodes.new("ShaderNodeEmission")
    links.new(emit.outputs[0], out.inputs[0])
    if flat is not None:
        emit.inputs["Color"].default_value = (flat, flat, flat, 1.0)
        return mat
    geo = nodes.new("ShaderNodeNewGeometry")
    dot = nodes.new("ShaderNodeVectorMath")
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = LIGHT
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    els = ramp.color_ramp.elements
    steps = [min(0.97, v + lift) for v in (0.58 + base, 0.78 + base, 0.93)]
    els[0].position, els[0].color = 0.0, (steps[0], steps[0], steps[0], 1)
    els[1].position, els[1].color = 0.55, (steps[1], steps[1], steps[1], 1)
    third = els.new(0.8)
    third.color = (steps[2], steps[2], steps[2], 1)
    mapr = nodes.new("ShaderNodeMapRange")
    mapr.inputs["From Min"].default_value = -1.0
    mapr.inputs["From Max"].default_value = 1.0
    links.new(geo.outputs["True Normal"], dot.inputs[0])
    links.new(dot.outputs["Value"], mapr.inputs["Value"])
    links.new(mapr.outputs["Result"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], emit.inputs["Color"])
    return mat


def holdout_material():
    mat = bpy.data.materials.get(PREFIX + "holdout")
    if mat:
        return mat
    mat = bpy.data.materials.new(PREFIX + "holdout")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    hold = nodes.new("ShaderNodeHoldout")
    mat.node_tree.links.new(hold.outputs[0], out.inputs[0])
    return mat


def _mesh_object(name: str, bm: bmesh.types.BMesh, coll, material, mark_all: bool = False):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    if mark_all:
        attr = mesh.attributes.get("freestyle_edge") or mesh.attributes.new("freestyle_edge", "BOOLEAN", "EDGE")
        attr.data.foreach_set("value", [True] * len(mesh.edges))
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    coll.objects.link(obj)
    return obj


def add_ground(ground: dict):
    """Level grids in rings (the plan's), each cell's edges marked so they are drawn: they run to the vanishing points.
    A room's floor is one grid inside its walls (rectM)."""
    z = ground.get("z", 0.0)
    if ground.get("rectM"):
        return _floor_grid(ground["rectM"], ground["spacingM"], z)
    cx, cy = ground.get("centreM", (0.0, 0.0))
    rings = ground.get("rings") or [{"spacingM": ground["spacingM"], "extentM": ground["extentM"]}]
    bm = bmesh.new()
    verts: dict = {}

    def vert(x, y):
        key = (round(x, 6), round(y, 6))
        if key not in verts:
            verts[key] = bm.verts.new((cx + x, cy + y, z))
        return verts[key]

    inner = 0.0
    for ring in rings:
        s = ring["spacingM"]
        n = max(1, int(round(ring["extentM"] / s)))
        for i in range(-n, n):
            for j in range(-n, n):
                x0, y0, x1, y1 = i * s, j * s, (i + 1) * s, (j + 1) * s
                if inner and max(abs(x0), abs(x1)) <= inner + 1e-9 and max(abs(y0), abs(y1)) <= inner + 1e-9:
                    continue
                bm.faces.new((vert(x0, y0), vert(x1, y0), vert(x1, y1), vert(x0, y1)))
        inner = n * s
    material = tone_material("ground", flat=0.95)
    return _mesh_object(PREFIX + "ground", bm, collection("ground"), material, mark_all=True)


def _breaks(start: float, end: float, step: float) -> list[float]:
    """start, end and the multiples of step between (a grid that lines up with the world's, cut at the walls)."""
    out = [start]
    k = math.floor(start / step) + 1
    while k * step < end - 1e-6:
        if k * step > start + 1e-6:
            out.append(k * step)
        k += 1
    return out + [end]


def _floor_grid(rect, spacing: float, z: float):
    x0, y0, x1, y1 = rect
    xs, ys = _breaks(x0, x1, spacing), _breaks(y0, y1, spacing)
    bm = bmesh.new()
    verts = [[bm.verts.new((x, y, z)) for y in ys] for x in xs]
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            bm.faces.new((verts[i][j], verts[i + 1][j], verts[i + 1][j + 1], verts[i][j + 1]))
    material = tone_material("ground", flat=0.95)
    return _mesh_object(PREFIX + "ground", bm, collection("ground"), material, mark_all=True)


def _in_hole(holes, u: float, v: float) -> bool:
    return any(h[0] - 1e-6 <= u <= h[1] + 1e-6 and h[2] - 1e-6 <= v <= h[3] + 1e-6 for h in holes)


def _drawn(holes, length: float, height: float, p, q) -> bool:
    """A wall's edge from p to q (along the wall, up it) is drawn: on the wall's outline, or on a window's."""
    (u_a, v_a), (u_b, v_b) = p, q
    if u_a == u_b and u_a in (0.0, length) or v_a == v_b and v_a in (0.0, height):
        return True
    for h in holes:
        if u_a == u_b and u_a in (h[0], h[1]) and h[2] - 1e-6 <= min(v_a, v_b) and max(v_a, v_b) <= h[3] + 1e-6:
            return True
        if v_a == v_b and v_a in (h[2], h[3]) and h[0] - 1e-6 <= min(u_a, u_b) and max(u_a, u_b) <= h[1] + 1e-6:
            return True
    return False


def add_room(room: dict):
    """The room's walls and ceiling as one mesh facing in, windows cut through (with a reveal as deep as the wall), its
    corners and the windows' edges marked to be drawn. They take light and cast no shadow (the room's light is the
    key's, as the plan sets it); the shadow check looks through them the same way (nb_noshadow)."""
    x0, y0, x1, y1 = room["rectM"]
    height = room["heightM"]
    depth = room.get("revealM", 0.12)
    centre = Vector(((x0 + x1) / 2, (y0 + y1) / 2, height / 2))
    bm = bmesh.new()
    marked: set = set()

    def mark(p, q):
        marked.add(frozenset((tuple(round(c, 4) for c in p.co), tuple(round(c, 4) for c in q.co))))

    ends = {
        "+X": ((x1, y1), (x1, y0)),
        "-X": ((x0, y0), (x0, y1)),
        "+Y": ((x0, y1), (x1, y1)),
        "-Y": ((x1, y0), (x0, y0)),
    }
    outward = {"+X": Vector((1, 0, 0)), "-X": Vector((-1, 0, 0)), "+Y": Vector((0, 1, 0)), "-Y": Vector((0, -1, 0))}
    faces = []
    for side, ((ax, ay), (bx, by)) in ends.items():
        a, b = Vector((ax, ay, 0.0)), Vector((bx, by, 0.0))
        length = (b - a).length
        along = (b - a) / length
        holes = []
        for w in room.get("windows", []):
            if w["side"] != side:
                continue
            u0 = (Vector((*w["fromM"], 0.0)) - a).dot(along)
            u1 = (Vector((*w["toM"], 0.0)) - a).dot(along)
            holes.append((min(u0, u1), max(u0, u1), w["sillM"], w["headM"]))
        us = sorted({0.0, length, *[h[0] for h in holes], *[h[1] for h in holes]})
        vs = sorted({0.0, height, *[h[2] for h in holes], *[h[3] for h in holes]})
        grid = {(i, j): bm.verts.new(a + along * u + Vector((0, 0, v))) for i, u in enumerate(us) for j, v in enumerate(vs)}

        for i in range(len(us) - 1):
            for j in range(len(vs) - 1):
                if _in_hole(holes, (us[i] + us[i + 1]) / 2, (vs[j] + vs[j + 1]) / 2):
                    continue
                corners = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                faces.append(bm.faces.new([grid[c] for c in corners]))
                for k in range(4):
                    p, q = corners[k], corners[(k + 1) % 4]
                    if _drawn(holes, length, height, (us[p[0]], vs[p[1]]), (us[q[0]], vs[q[1]])):
                        mark(grid[p], grid[q])
        # Each window's reveal: the wall's thickness round the hole, its outer edge drawn too.
        out = outward[side] * depth
        for u0, u1, v0, v1 in holes:
            inner = [a + along * u0 + Vector((0, 0, v0)), a + along * u1 + Vector((0, 0, v0))]
            inner += [a + along * u1 + Vector((0, 0, v1)), a + along * u0 + Vector((0, 0, v1))]
            iv = [bm.verts.new(p) for p in inner]
            ov = [bm.verts.new(p + out) for p in inner]
            for k in range(4):
                n = (k + 1) % 4
                faces.append(bm.faces.new((iv[k], iv[n], ov[n], ov[k])))
                mark(ov[k], ov[n])
                mark(iv[k], ov[k])
    top = [bm.verts.new((x, y, height)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    faces.append(bm.faces.new(top))
    for k in range(4):
        mark(top[k], top[(k + 1) % 4])
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    for f in bm.faces:
        f.normal_update()
        if f.normal.dot(centre - f.calc_center_median()) < 0:
            f.normal_flip()
    mesh = bpy.data.meshes.new(PREFIX + "room")
    bm.to_mesh(mesh)
    bm.free()
    attr = mesh.attributes.get("freestyle_edge") or mesh.attributes.new("freestyle_edge", "BOOLEAN", "EDGE")
    values = []
    for e in mesh.edges:
        key = frozenset(tuple(round(c, 4) for c in mesh.vertices[i].co) for i in e.vertices)
        values.append(key in marked)
    attr.data.foreach_set("value", values)
    mesh.materials.append(tone_material("room", lift=0.08))
    obj = bpy.data.objects.new(PREFIX + "room", mesh)
    band_collection("near").objects.link(obj)
    obj.visible_shadow = False
    obj["nb_noshadow"] = True
    return obj


def add_box(name: str, centre, size, along: str, coll, material):
    w, d, h = size
    if along == "Y":
        w, d = d, w
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(w, d, h), verts=bm.verts)
    bmesh.ops.translate(bm, vec=(centre[0], centre[1], centre[2] + h / 2), verts=bm.verts)
    return _mesh_object(name, bm, coll, material)


def add_figure(name: str, centre, height: float, coll, material):
    """A plain mannequin: a body and a head, its feet at `centre` (as tall as `height`)."""
    head_r = height * 0.075
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=height * 0.12, radius2=height * 0.1, depth=height - 2 * head_r)
    bmesh.ops.translate(bm, vec=(0, 0, (height - 2 * head_r) / 2), verts=bm.verts)
    head = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=head_r)
    bmesh.ops.translate(bm, vec=(0, 0, height - head_r), verts=head["verts"])
    bmesh.ops.translate(bm, vec=tuple(centre), verts=bm.verts)
    return _mesh_object(name, bm, coll, material)


def add_skyline(layer: dict, coll, material):
    for i, b in enumerate(layer["boxes"]):
        add_box(f"{PREFIX}skyline_{i}", b["centreM"], b["sizeM"], "X", coll, material)


def add_mountains(layer: dict, coll, material):
    """The ridge, and the lower one before it, each as one strip from the ground up to it; only their outlines are
    drawn (silhouette)."""
    bm = bmesh.new()
    for ridge in (layer["ridge"], layer.get("front") or []):
        top = [bm.verts.new(tuple(p)) for p in ridge]
        foot = [bm.verts.new((p[0], p[1], 0.0)) for p in ridge]
        for i in range(len(top) - 1):
            bm.faces.new((foot[i], foot[i + 1], top[i + 1], top[i]))
    return _mesh_object(PREFIX + "mountains", bm, coll, material)


#: A tree's trunk spreads to twice as wide over this much at its foot (m: the root flare).
TREE_ROOT_M = 0.3


def add_trees(layer: dict, coll, material, trunk_slot: int = 0):
    """The trees in one mesh: a short trunk spreading into its roots at its foot, and a crown of a few lumpy balls
    (broadleaf) or a cone (conifer); the crowns' faces marked so only their outlines are drawn. The trunks' faces
    are of the slot `trunk_slot`."""
    bm = bmesh.new()
    crown_faces = set()
    for t in layer["trees"]:
        h, r = t["heightM"], t["radiusM"]
        x, y, z = t["centreM"]
        trunk = h * {"conifer": 0.18, "bush": 0.05}.get(t.get("form"), 0.3)
        wood = set(bm.faces)
        stem = bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=r * 0.1, radius2=r * 0.08, depth=trunk)
        bmesh.ops.translate(bm, vec=(x, y, z + trunk / 2), verts=stem["verts"])
        if trunk > 3 * TREE_ROOT_M:
            foot = bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=r * 0.2, radius2=r * 0.1, depth=TREE_ROOT_M)
            bmesh.ops.translate(bm, vec=(x, y, z + TREE_ROOT_M / 2), verts=foot["verts"])
        for face in set(bm.faces) - wood:
            face.material_index = trunk_slot
        before = set(bm.faces)
        if t.get("form") == "conifer":
            made = bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=r, radius2=0.0, depth=h - trunk)
            bmesh.ops.translate(bm, vec=(x, y, z + trunk + (h - trunk) / 2), verts=made["verts"])
        else:
            rng = random.Random(t.get("seed", 0))
            # The crown from a little under the trunk's top to the tree's height: a big middle lump and smaller ones
            # round it, overlapping (no gaps to the sky between them or above the trunk).
            crown = h - trunk * 0.8
            middle = z + h - crown / 2
            for i in range(4):
                k = 0.85 if i == 0 else rng.uniform(0.55, 0.7)
                off = 0.0 if i == 0 else 0.4
                centre = Vector((x + rng.uniform(-off, off) * r, y + rng.uniform(-off, off) * r, middle + rng.uniform(-0.15, 0.2) * crown))
                ball = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1.0)
                for v in ball["verts"]:
                    lump = 1.0 + rng.uniform(-0.1, 0.1)
                    v.co = centre + Vector((v.co.x * r * k, v.co.y * r * k, v.co.z * crown * k * 0.5)) * lump
        crown_faces |= set(bm.faces) - before
    bm.faces.index_update()
    marks = [f in crown_faces for f in bm.faces]
    obj = _mesh_object(PREFIX + "trees", bm, coll, material)
    mark_foliage(obj, marks)
    mark_leaves(obj, marks)
    obj["nb_natural"] = True
    return obj


def panorama_world(layer: dict):
    """The 360° image as the world, in greys (its horizon, at the image's middle row, is the camera's horizon), turned
    by turnDeg (counter-clockwise from above). Bright skies are pressed under white (v / (1 + v) · 1.6)."""
    world = bpy.data.worlds.new(PREFIX + "panorama")
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    bg = nodes.get("Background")
    coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Rotation"].default_value = (0.0, 0.0, -math.radians(layer.get("turnDeg", 0.0)))
    tex = nodes.new("ShaderNodeTexEnvironment")
    tex.image = bpy.data.images.load(layer["file"], check_existing=True)
    tex.image.colorspace_settings.name = "Linear Rec.709" if layer["file"].lower().endswith((".hdr", ".exr")) else "sRGB"
    grey = nodes.new("ShaderNodeRGBToBW")
    add = nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    add.inputs[1].default_value = 1.0
    div = nodes.new("ShaderNodeMath")
    div.operation = "DIVIDE"
    mul = nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = 1.6
    links.new(coord.outputs["Generated"], mapping.inputs["Vector"])
    links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
    links.new(tex.outputs["Color"], grey.inputs[0])
    links.new(grey.outputs[0], add.inputs[0])
    links.new(grey.outputs[0], div.inputs[0])
    links.new(add.outputs[0], div.inputs[1])
    links.new(div.outputs[0], mul.inputs[0])
    links.new(mul.outputs[0], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 1.0
    return world


def add_far(far: list[dict]) -> dict:
    """The far layers: made things go with the far band (thin lines, light tones); a panorama becomes a world."""
    coll = band_collection("far")
    material = tone_material("far_layers", lift=TONE_LIFT["far"])
    out = {"panorama": None}
    for layer in far:
        kind = layer["kind"]
        if kind == "panorama":
            out["panorama"] = panorama_world(layer)
        elif kind == "skyline":
            add_skyline(layer, coll, material)
        elif kind == "mountains":
            add_mountains(layer, coll, material)
        elif kind == "trees":
            add_trees(layer, coll, material)
    return out


#: The materials a town's things are made of (the library's names: materials.py), as their meshes' slots.
TOWN_SLOTS = ("白壁", "コンクリート", "木", "瓦", "トタン", "ガラス", "金属", "黒い塗装")
#: A town house: its eaves' overhang, and a window's depth before its wall.
TOWN_EAVE_M = 0.5
TOWN_WINDOW_OUT_M = 0.04
#: A window's frame round its glass (m wide), and how far a curtain is drawn across from each side (a share of the
#: window's half; one of these for each window).
TOWN_FRAME_M = 0.05
TOWN_CURTAINS = (0.0, 0.0, 0.3, 0.45, 0.6, 1.0)
#: A pitched roof's edge is this thick at the eaves (m), a gutter this wide and high along each eave with a
#: downpipe this wide; the ridge's tiles this wide and this high over the roof.
TOWN_EAVE_THICK_M = 0.12
TOWN_GUTTER_M = 0.1
TOWN_PIPE_M = 0.07
TOWN_RIDGE_M = (0.26, 0.1)
#: A house's and a car's small parts (window frames, curtains, gutters and downpipes, a meter's box; round wheels,
#: lamps, mirrors, number plates) are made within this distance of the camera (m): farther off they are under a
#: pen's finest line on the paper, and the lines' pass takes memory for every edge of the town.
TOWN_DETAIL_M = 60.0
#: A lower roof (下屋) rises this much for each metre it runs up to the upper storey's wall, to this at most.
TOWN_LOWER_PITCH = 0.4
TOWN_LOWER_RISE_M = 0.9


#: The ground beyond a place reaches this far each way (m), this far under its lowest point.
FAR_GROUND_M = 20000.0
FAR_GROUND_UNDER_M = 0.05


def add_far_ground(low: float):
    """A level ground at height `low` beyond all that is built (the place, its town: their bounds from above), out to
    FAR_GROUND_M, in the far band (its light tone, no lines): where the grounds end, the land goes on to the horizon.
    (Laid only beyond them, a ring: under them it toned the place's white grounds and hid the town's streets.)"""
    far = bpy.data.collections.get(PREFIX + "band_far")
    shown = set(far.all_objects) if far is not None else set()
    pts = [
        o.matrix_world @ Vector(c)
        for o in bpy.context.scene.objects
        if o.type == "MESH" and o not in shown and not o.get("nb_far_ground")
        for c in o.bound_box
    ]
    if not pts:
        return None
    x0, x1 = min(p.x for p in pts), max(p.x for p in pts)
    y0, y1 = min(p.y for p in pts), max(p.y for p in pts)
    r = FAR_GROUND_M
    bm = bmesh.new()
    inner = [bm.verts.new((x, y, low)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    outer = [bm.verts.new((x, y, low)) for x, y in ((-r, -r), (r, -r), (r, r), (-r, r))]
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((outer[i], outer[j], inner[j], inner[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        if f.normal.z < 0:
            f.normal_flip()
    material = tone_material("far_ground", lift=TONE_LIFT["far"])
    obj = _mesh_object(PREFIX + "far_ground", bm, band_collection("far"), material)
    # (It takes no part in the light's checks and casts nothing: a backdrop.)
    obj.visible_shadow = False
    obj["nb_far_ground"] = True
    return obj


def standing_points(objects, most: int = 3000) -> list[tuple[float, float]]:
    """Where a place's things stand, from above (x, y of their corners, thinned to `most` a mesh): all but its
    grounds (a lot, a lawn, a terrace)."""
    out = []
    for o in objects:
        if o.type != "MESH" or o.get("nb_ground") or not len(o.data.vertices):
            continue
        m = o.matrix_world
        verts = o.data.vertices
        for i in range(0, len(verts), max(1, len(verts) // most)):
            q = m @ verts[i].co
            out.append((q.x, q.y))
    return out


def ground_rects(objects) -> list[tuple[float, float, float, float]]:
    """A place's own grounds (a lot, a lawn, a terrace) from above: each as x0, y0, x1, y1 along the world's axes.
    One that is no rectangle from above (a lot with the street along it in one mesh: its faces looking up cover
    under FLAT_SHARE of the box round it) comes as the rectangles its faces cover (cell_rects), not as that box:
    the box of a lot of 20 × 15 m with its street of 88 × 6 m held the 34 m of land on either side of the lot too,
    and no house of the town stood there ("a wide white ground at the left", 2026-12-08)."""
    out = []
    for o in objects:
        if o.type != "MESH" or not o.get("nb_ground"):
            continue
        mw = o.matrix_world
        corners = [mw @ Vector(c) for c in o.bound_box]
        bounds = (min(q.x for q in corners), min(q.y for q in corners), max(q.x for q in corners), max(q.y for q in corners))
        turn = mw.to_3x3().inverted_safe().transposed()
        boxes = []
        for p in o.data.polygons:
            if (turn @ p.normal).normalized().z > 0.9:
                at = [mw @ o.data.vertices[i].co for i in p.vertices]
                boxes.append((min(c.x for c in at), min(c.y for c in at), max(c.x for c in at), max(c.y for c in at)))
        cells, cell = covered(boxes, bounds)
        box_cells = max(1, math.ceil((bounds[2] - bounds[0]) / cell)) * max(1, math.ceil((bounds[3] - bounds[1]) / cell))
        if len(cells) >= FLAT_SHARE * box_cells:
            out.append(bounds)
        else:
            out.extend(
                (bounds[0] + i0 * cell, bounds[1] + j0 * cell, bounds[0] + i1 * cell, bounds[1] + j1 * cell)
                for i0, j0, i1, j1 in cell_rects(cells)
            )
    return out


def cell_rects(cells) -> list[tuple[int, int, int, int]]:
    """The cells of a grid (i, j) as rectangles (i0, j0, i1, j1, the upper ends past the last cell): each row's
    runs of cells side by side, the same run in the rows after it joined to it."""
    rows: dict[int, list[int]] = {}
    for i, j in cells:
        rows.setdefault(j, []).append(i)
    out, open_runs = [], {}
    for j in sorted(rows):
        runs, start, last = [], None, None
        for i in sorted(rows[j]):
            if start is None or i != last + 1:
                if start is not None:
                    runs.append((start, last + 1))
                start = i
            last = i
        runs.append((start, last + 1))
        # A run goes on from the row before when that row had the same one; the others end there.
        going = {run: open_runs[run] if run in open_runs and open_runs[run][1] == j else (j, j) for run in runs}
        out.extend((i0, j0, i1, j1) for (i0, i1), (j0, j1) in open_runs.items() if (i0, i1) not in going or going[(i0, i1)][0] != j0)
        open_runs = {run: (j0, j + 1) for run, (j0, _) in going.items()}
    out.extend((i0, j0, i1, j1) for (i0, i1), (j0, j1) in open_runs.items())
    return sorted(out)


#: How far under a place's lowest surface the ground round it lies (m): on the same plane as a floor of the place
#: the two would shade each other black.
GROUND_BELOW_PLACE_M = 0.05


def ground_level(place) -> float:
    """The height of the ground round a place (its meshes): just under its lowest surface, never above 0; 0 with no
    place. The light's ground lies there (develop.py), and what stands round the place stands on it."""
    lows = [min((o.matrix_world @ Vector(c)).z for c in o.bound_box) for o in place]
    return min(0.0, min(lows) - GROUND_BELOW_PLACE_M) if lows else 0.0


def ground_height(place):
    """A function giving the height of a place's own ground under a point (x, y): its grounds' highest surface
    there, or None where the place has no ground."""
    # From just over each ground (a ray from far above would lose millimetres to rounding).
    grounds = [
        (o, o.matrix_world.inverted(), max((o.matrix_world @ Vector(c)).z for c in o.bound_box) + 1.0)
        for o in place
        if o.type == "MESH" and o.get("nb_ground")
    ]

    def at(x: float, y: float) -> float | None:
        found = None
        for obj, inverse, over in grounds:
            hit, where, _, _ = obj.ray_cast(inverse @ Vector((x, y, over)), (inverse.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized())
            if hit:
                z = (obj.matrix_world @ where).z
                found = z if found is None else max(found, z)
        return found

    return at


def _frame(centre, front: str = "-Y"):
    """A thing's own frame (x across its front, y from its front to its back, z up from its foot) into the world's:
    its front (its own −Y) turned to `front`, a quarter turn at a time."""
    cx, cy, cz = centre
    (ax, ay), (bx, by) = {"-Y": ((1, 0), (0, 1)), "+X": ((0, 1), (-1, 0)), "+Y": ((-1, 0), (0, -1)), "-X": ((0, -1), (1, 0))}[front]
    return lambda x, y, z: (cx + x * ax + y * bx, cy + x * ay + y * by, cz + z)


def _solid(bm, lo, hi, slot: int, to_world) -> None:
    """A box from corner `lo` to corner `hi` (in a thing's own frame)."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    v = [bm.verts.new(to_world(x, y, z)) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    for a, b, c, d in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
        bm.faces.new((v[a], v[b], v[c], v[d])).material_index = slot


def _hull(bm, points, faces, slot: int, to_world) -> None:
    """A closed shape from its corners (in a thing's own frame) and its faces (each the numbers of its corners)."""
    v = [bm.verts.new(to_world(*q)) for q in points]
    for face in faces:
        bm.faces.new([v[i] for i in face]).material_index = slot


def _town_roof(bm, kind: str, along_x: bool, centre, half, z0: float, rise: float, slot: int, to_world) -> None:
    """A gable (切妻) or hipped (寄棟) roof over the rectangle `half` (x, y) each way from `centre`, its eaves at z0
    and its ridge `rise` above them, along x or along y."""
    (ox, oy), (a, b) = centre, half
    if not along_x:
        a, b = b, a

    def p(u: float, v: float, z: float):
        return (ox + u, oy + v, z) if along_x else (ox + v, oy + u, z)

    top = z0 + rise
    if kind == "hip":
        r = max(a - b, 0.3)  # a square house's roof comes almost to a point (方形)
        points = [p(-a, -b, z0), p(a, -b, z0), p(a, b, z0), p(-a, b, z0), p(-r, 0.0, top), p(r, 0.0, top)]
        faces = ((0, 1, 2, 3), (0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4))
    else:
        r = a
        points = [p(-a, -b, z0), p(-a, b, z0), p(-a, 0.0, top), p(a, -b, z0), p(a, b, z0), p(a, 0.0, top)]
        faces = ((0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5))
    _hull(bm, points, faces, slot, to_world)
    # The ridge's tiles (棟): a low bar along the ridge.
    wide, high = TOWN_RIDGE_M
    ends = p(-r, -wide / 2, top - 0.03), p(r, wide / 2, top + high)
    _solid(bm, tuple(map(min, *ends)), tuple(map(max, *ends)), slot, to_world)


def _town_windows(bm, slot: int, to_world, frame: int | None = None, curtain: int | None = None):
    """A function setting a window on a wall of a box (`box`: its centre's x and y, its width and depth): `face` is
    front, back, left or right, `at` along the wall from its middle. A wide one is a sliding window (引き違い): two
    panes with the frame's upright between them. With `frame` (a slot) the glass sits in a frame of it; with
    `curtain` (a slot) and `drawn` (a share of the window's half), a curtain is drawn that far in from each side."""
    out = TOWN_WINDOW_OUT_M

    def window(box, face: str, at: float, wide: float, z0: float, z1: float, slot: int = slot, drawn: float = 0.0) -> None:
        ox, oy, bw, bd = box

        def put(p0: float, p1: float, q0: float, q1: float, deep: float, of: int) -> None:
            """A slab on the wall: from p0 to p1 along it, from q0 to q1 up it, `deep` out of it."""
            if face == "front":
                _solid(bm, (ox + p0, oy - bd / 2 - deep, q0), (ox + p1, oy - bd / 2, q1), of, to_world)
            elif face == "back":
                _solid(bm, (ox + p0, oy + bd / 2, q0), (ox + p1, oy + bd / 2 + deep, q1), of, to_world)
            elif face == "left":
                _solid(bm, (ox - bw / 2 - deep, oy + p0, q0), (ox - bw / 2, oy + p1, q1), of, to_world)
            else:
                _solid(bm, (ox + bw / 2, oy + p0, q0), (ox + bw / 2 + deep, oy + p1, q1), of, to_world)

        if frame is not None:
            edge = TOWN_FRAME_M
            put(at - wide / 2 - edge, at + wide / 2 + edge, z0 - edge, z1 + edge, out * 0.6, frame)
        panes = [(at - wide / 2, at + wide / 2)] if wide < 1.3 else [(at - wide / 2, at - 0.03), (at + 0.03, at + wide / 2)]
        for p0, p1 in panes:
            put(p0, p1, z0, z1, out, slot)
        if curtain is not None and drawn > 0.0:
            across = wide / 2 * min(drawn, 1.0)
            put(at - wide / 2, at - wide / 2 + across, z0, z1, out + 0.004, curtain)
            put(at + wide / 2 - across, at + wide / 2, z0, z1, out + 0.004, curtain)

    return window


def _town_house(bm, house: dict, detail: bool = True) -> None:
    """One house of a town (town.py) into `bm`, as a Japanese house reads from across the street and from above:
    walls on a footing; a gable, hipped or flat roof with eaves; where the upper storey stands on a part of the
    ground floor, lower roofs (下屋) over the rest; wide sliding windows to the front (to the floor on the ground
    floor, a shutter box over each), few and small ones to the sides; a door under a porch roof, with its step; a
    balcony before the upper storey; an air conditioner's outdoor unit by a side wall."""
    to_world = _frame(house["centreM"], house["front"])
    w, d, h = house["sizeM"]
    wall, top, glass, wood, concrete, metal = (
        TOWN_SLOTS.index(n) for n in (house["wall"], house["top"], "ガラス", "木", "コンクリート", "金属")
    )
    floors = house["floors"]
    flat = house["roof"] == "flat"
    eaves = h - 0.3 if flat else TOWN_FOOTING_M + floors * TOWN_STOREY_M
    z0, z1 = TOWN_FOOTING_M, TOWN_FOOTING_M + TOWN_STOREY_M
    e = TOWN_EAVE_M
    rng = random.Random(house["seed"])
    # (What was added to a house later is of a second run of numbers, so the houses stay the houses they were.)
    more = random.Random(house["seed"] + 7919)
    window = _town_windows(bm, glass, to_world, frame=metal if detail else None, curtain=TOWN_SLOTS.index("白壁") if detail else None)
    ground = (0.0, 0.0, w, d)
    upper = house.get("upper") if floors == 2 else None
    if upper:
        uw, ud = upper["sizeM"]
        ox, oy = upper["side"] * (w - uw) / 2, (d - ud) / 2  # at the ground floor's back, to one side
        top_box = (ox, oy, uw, ud)
        _solid(bm, (-w / 2, -d / 2, 0.0), (w / 2, d / 2, z1), wall, to_world)
        _solid(bm, (ox - uw / 2, oy - ud / 2, z1), (ox + uw / 2, oy + ud / 2, eaves), wall, to_world)
        wedge = ((0, 1, 3, 2), (0, 1, 5, 4), (2, 3, 5, 4), (0, 2, 4), (1, 3, 5))
        # The lower roof beside the upper storey: from the ground floor's eaves up to the upper storey's wall.
        s = -upper["side"]
        outer, inner = s * (w / 2 + e), ox + s * uw / 2
        run = abs(outer - inner)
        if run > e + 0.3:
            z2 = z1 + min(TOWN_LOWER_RISE_M, run * TOWN_LOWER_PITCH)
            y0, y1 = -d / 2 - e, d / 2 + e
            points = [(outer, y0, z1), (outer, y1, z1), (inner, y0, z1), (inner, y1, z1), (inner, y0, z2), (inner, y1, z2)]
            _hull(bm, points, wedge, top, to_world)
        # …and before it.
        outer, inner = -d / 2 - e, oy - ud / 2
        run = inner - outer
        if run > e + 0.3:
            z2 = z1 + min(TOWN_LOWER_RISE_M, run * TOWN_LOWER_PITCH)
            x0, x1 = max(-w / 2 - e, ox - uw / 2 - e), min(w / 2 + e, ox + uw / 2 + e)
            points = [(x0, outer, z1), (x1, outer, z1), (x0, inner, z1), (x1, inner, z1), (x0, inner, z2), (x1, inner, z2)]
            _hull(bm, points, wedge, top, to_world)
    else:
        top_box = ground
        _solid(bm, (-w / 2, -d / 2, 0.0), (w / 2, d / 2, eaves), wall, to_world)
    ox, oy, bw, bd = top_box
    if flat:
        _solid(bm, (-w / 2 - 0.25, -d / 2 - 0.25, eaves), (w / 2 + 0.25, d / 2 + 0.25, h), top, to_world)
    else:
        _town_roof(bm, house["roof"], house["ridge"] == "along", (ox, oy), (bw / 2 + e, bd / 2 + e), eaves, h - eaves, top, to_world)
        # The roof's edge has its thickness; a gutter runs along each eave, and a downpipe from it down a wall's
        # corner (to the ground, or to the lower roof under an upper storey).
        a, b = bw / 2 + e, bd / 2 + e
        _solid(bm, (ox - a, oy - b, eaves - TOWN_EAVE_THICK_M), (ox + a, oy + b, eaves), wall, to_world)
        g, pipe = TOWN_GUTTER_M, TOWN_PIPE_M
        g0, g1 = eaves - TOWN_EAVE_THICK_M - 0.02, eaves - TOWN_EAVE_THICK_M - 0.02 + g
        foot = z1 if upper else 0.05
        if detail and (house["roof"] == "hip" or house["ridge"] == "along"):
            for v0, v1 in ((oy - b - g, oy - b), (oy + b, oy + b + g)):
                _solid(bm, (ox - a, v0, g0), (ox + a, v1, g1), metal, to_world)
            px = ox - bw / 2 + 0.15
            _solid(bm, (px - pipe / 2, oy - bd / 2 - pipe, foot), (px + pipe / 2, oy - bd / 2, g0), metal, to_world)
            _solid(bm, (px - pipe / 2, oy - b, g0 - pipe), (px + pipe / 2, oy - bd / 2, g0), metal, to_world)
        if detail and (house["roof"] == "hip" or house["ridge"] != "along"):
            for u0, u1 in ((ox - a - g, ox - a), (ox + a, ox + a + g)):
                _solid(bm, (u0, oy - b, g0), (u1, oy + b, g1), metal, to_world)
            if house["roof"] != "hip":
                py = oy - bd / 2 + 0.15
                _solid(bm, (ox - bw / 2 - pipe, py - pipe / 2, foot), (ox - bw / 2, py + pipe / 2, g0), metal, to_world)
                _solid(bm, (ox - a, py - pipe / 2, g0 - pipe), (ox - bw / 2, py + pipe / 2, g0), metal, to_world)

    # The ground floor's front: the door under its porch roof, on its step; windows to the floor, a shutter box over each.
    door = house.get("doorM", 0.0)
    _solid(bm, (door - 0.45, -d / 2 - TOWN_WINDOW_OUT_M, z0), (door + 0.45, -d / 2, z0 + 2.0), wood, to_world)
    _solid(bm, (door - 0.8, -d / 2 - 0.9, z0 + 2.2), (door + 0.8, -d / 2, z0 + 2.3), metal, to_world)
    _solid(bm, (door - 0.7, -d / 2 - 0.7, 0.0), (door + 0.7, -d / 2, z0), concrete, to_world)
    n = max(1, int(w // 2.6))
    for i in range(n):
        at = -w / 2 + (i + 0.5) * w / n
        if abs(at - door) < 1.5 or rng.random() < 0.2:
            continue
        window(ground, "front", at, 1.7, z0 + 0.05, z0 + 2.05, drawn=more.choice(TOWN_CURTAINS))
        _solid(bm, (at - 0.9, -d / 2 - 0.1, z0 + 2.12), (at + 0.9, -d / 2, z0 + 2.32), metal, to_world)

    def storey(box, level: float, front: bool) -> None:
        """A storey's windows to the back and the sides (and, with `front`, sill-high ones to the front)."""
        _, _, bw, bd = box
        for face in ("front", "back") if front else ("back",):
            n = max(1, int(bw // 3.2))
            for i in range(n):
                at = -bw / 2 + (i + 0.5) * bw / n
                if face == "front" and balcony and abs(ox + at - balcony["atM"]) < balcony["wM"] / 2 + 0.9:
                    continue
                if rng.random() < 0.75:
                    window(box, face, at, 1.7, level + 0.9, level + 2.0, drawn=more.choice(TOWN_CURTAINS))
                elif face == "back":
                    window(box, face, at, 0.6, level + 1.4, level + 2.0)
        for face in ("left", "right"):
            first = rng.uniform(-bd / 4, bd / 4) if rng.random() < 0.6 else None
            if first is not None:
                window(box, face, first, 0.7, level + 1.0, level + 1.9)
            # (A street often runs along a house's side: a second, wider window on most side walls, toward the
            # wall's other end.)
            if more.random() < 0.7:
                at = (-1 if (first or 0.0) > 0.0 else 1) * bd * 0.33
                window(box, face, at, 1.2, level + 0.9, level + 2.0, drawn=more.choice(TOWN_CURTAINS))

    balcony = house.get("balcony") if floors == 2 else None
    storey(ground, z0, front=False)
    if floors == 2:
        storey(top_box, z1, front=True)
    if balcony:
        # A balcony before the upper storey: its floor, its three low walls (open above), the window behind it.
        at, across, front = balcony["atM"], balcony["wM"], oy - bd / 2
        window(top_box, "front", at - ox, 1.7, z1 + 0.05, z1 + 2.0, drawn=more.choice(TOWN_CURTAINS))
        x0, x1, out = at - across / 2, at + across / 2, front - 1.0
        _solid(bm, (x0, out, z1 - 0.12), (x1, front, z1), wall, to_world)
        _solid(bm, (x0, out, z1), (x1, out + 0.08, z1 + 1.05), wall, to_world)
        _solid(bm, (x0, out + 0.08, z1), (x0 + 0.08, front, z1 + 1.05), wall, to_world)
        _solid(bm, (x1 - 0.08, out + 0.08, z1), (x1, front, z1 + 1.05), wall, to_world)
    if rng.random() < 0.6:
        s = rng.choice((-1, 1))
        y = rng.uniform(-d / 4, d / 4)
        _solid(
            bm, (min(s * w / 2, s * (w / 2 + 0.32)), y - 0.4, 0.05), (max(s * w / 2, s * (w / 2 + 0.32)), y + 0.4, 0.65), metal, to_world
        )
    # The electricity meter's box on a side wall, toward the front.
    s = more.choice((-1, 1))
    y = -d / 2 + more.uniform(0.6, 1.4)
    if detail:
        _solid(
            bm, (min(s * w / 2, s * (w / 2 + 0.12)), y - 0.16, 1.1), (max(s * w / 2, s * (w / 2 + 0.12)), y + 0.16, 1.55), metal, to_world
        )


def _town_flats(bm, house: dict, detail: bool = True) -> None:
    """A block of flats of a town into `bm`: a flat-roofed block; along its front a balcony on every upper floor
    (a low wall, a partition between each two flats) and each flat's window to the floor; along its back the open
    corridor with each flat's door, and the stairs at one end; a penthouse for the stairs on the roof."""
    to_world = _frame(house["centreM"], house["front"])
    w, d, h = house["sizeM"]
    wall, glass, wood, concrete = (TOWN_SLOTS.index(n) for n in (house["wall"], "ガラス", "木", "コンクリート"))
    floors, units = house["floors"], house["units"]
    roof = TOWN_FOOTING_M + floors * TOWN_STOREY_M
    more = random.Random(house["seed"] + 7919)
    window = _town_windows(
        bm, glass, to_world, frame=TOWN_SLOTS.index("金属") if detail else None, curtain=TOWN_SLOTS.index("白壁") if detail else None
    )
    box = (0.0, 0.0, w, d)
    _solid(bm, (-w / 2, -d / 2, 0.0), (w / 2, d / 2, roof), wall, to_world)
    _solid(bm, (-w / 2 - 0.1, -d / 2 - 0.1, roof), (w / 2 + 0.1, d / 2 + 0.1, h), concrete, to_world)
    s = house.get("stairs", 1)
    _solid(bm, (min(s * w / 2, s * (w / 2 - 2.6)), d / 2 - 2.6, h), (max(s * w / 2, s * (w / 2 - 2.6)), d / 2, h + 2.3), wall, to_world)
    _solid(bm, (min(s * w / 2, s * (w / 2 - 2.4)), d / 2, 0.0), (max(s * w / 2, s * (w / 2 - 2.4)), d / 2 + 1.25, roof), wall, to_world)
    each = w / units
    for f in range(floors):
        z = TOWN_FOOTING_M + f * TOWN_STOREY_M
        for k in range(units):
            at = -w / 2 + (k + 0.5) * each
            window(box, "front", at - each * 0.2, 1.7, z + 0.05, z + 2.0, drawn=more.choice(TOWN_CURTAINS))
            if each > 4.6:
                window(box, "front", at + each * 0.25, 0.9, z + 0.9, z + 2.0)
            _solid(bm, (at - 0.42, d / 2, z), (at + 0.42, d / 2 + TOWN_WINDOW_OUT_M, z + 2.0), wood, to_world)
            window(box, "back", at + 1.1, 0.6, z + 1.2, z + 2.0)
        if f == 0:
            continue
        front, back = -d / 2, d / 2
        _solid(bm, (-w / 2 + 0.1, front - 1.1, z - 0.12), (w / 2 - 0.1, front, z), concrete, to_world)
        _solid(bm, (-w / 2 + 0.1, front - 1.1, z), (w / 2 - 0.1, front - 1.02, z + 1.1), wall, to_world)
        for k in range(units + 1):
            at = min(max(-w / 2 + k * each, -w / 2 + 0.13), w / 2 - 0.13)
            _solid(bm, (at - 0.03, front - 1.02, z), (at + 0.03, front, z + (1.1 if k in (0, units) else 1.8)), wall, to_world)
        _solid(bm, (-w / 2, back, z - 0.12), (w / 2, back + 1.25, z), concrete, to_world)
        _solid(bm, (-w / 2, back + 1.17, z), (w / 2, back + 1.25, z + 1.1), wall, to_world)


#: How far a car's windscreen and its rear window lean in to its roof (m), by its kind; a wheel's radius and its
#: hub's, and the corners a wheel is made of.
CAR_LEAN_M = {"kei": (0.3, 0.1), "compact": (0.45, 0.22), "minivan": (0.5, 0.1), "sedan": (0.55, 0.5)}
CAR_WHEEL_M = (0.3, 0.17)
CAR_WHEEL_CORNERS = 12


#: Which way a town's car points (degrees, counter-clockwise from +X), by its front.
CAR_TURN_DEG = {"+X": 0.0, "+Y": 90.0, "-X": 180.0, "-Y": -90.0}


def _car_thing(car: dict, n: int) -> dict:
    """A town's car as a thing for add_thing: its box long side along X, turned nose to its front."""
    w, long, h = car["sizeM"]
    return {
        "id": f"town_car_{n}",
        "label": "車",
        "asset": car["asset"],
        "turnDeg": CAR_TURN_DEG[car["front"]],
        "placed": {"centreM": list(car["centreM"]), "sizeM": [long, w, h], "along": "X"},
    }


def _town_car(bm, car: dict, detail: bool = True) -> None:
    """A parked car of a town into `bm` (its nose to its front): a body; a cabin of glass leaning in to its roof,
    a pillar between the doors on each side; round wheels with their hubs; lamps, number plates and door mirrors.
    Enough to read as a car across a street."""
    to_world = _frame(car["centreM"], car["front"])
    w, long, h = car["sizeM"]
    paint, glass, tyre, metal, white = (TOWN_SLOTS.index(n) for n in (car["paint"], "ガラス", "黒い塗装", "金属", "白壁"))
    hood, tail = {"kei": (0.55, 0.05), "compact": (0.9, 0.15), "minivan": (0.8, 0.05), "sedan": (1.2, 0.9)}[car["kind"]]
    belt = 0.2 + (h - 0.2) * 0.5  # the body's top: the windows' sill
    _solid(bm, (-w / 2, -long / 2, 0.2), (w / 2, long / 2, belt), paint, to_world)
    c0, c1 = -long / 2 + hood, long / 2 - tail
    lean0, lean1 = CAR_LEAN_M[car["kind"]]
    r0, r1 = c0 + lean0, c1 - lean1  # the roof's ends
    low, high, top = w / 2 - 0.06, w / 2 - 0.15, h - 0.07
    box = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    cabin = [
        (-low, c0, belt),
        (low, c0, belt),
        (low, c1, belt),
        (-low, c1, belt),
        (-high, r0, top),
        (high, r0, top),
        (high, r1, top),
        (-high, r1, top),
    ]
    _hull(bm, cabin, box, glass, to_world)
    _solid(bm, (-high - 0.02, r0 - 0.04, top), (high + 0.02, r1 + 0.04, h), paint, to_world)
    middle = (r0 + r1) / 2
    for sx in (-1, 1):
        # The pillar between the doors, leaning in with the glass; the door mirror at the windscreen's foot.
        a, b = sx * (low + 0.01), sx * (high + 0.01)
        pillar = [(a, middle - 0.05, belt), (a, middle + 0.05, belt), (b, middle + 0.05, top), (b, middle - 0.05, top)]
        pillar += [(x - sx * 0.05, y, z) for x, y, z in pillar]
        _hull(bm, pillar, ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)), paint, to_world)
        if not detail:
            # Far off: a wheel is a block.
            for y in (-long / 2 + 0.75, long / 2 - 0.7):
                x0, x1 = sorted((sx * (w / 2 - 0.2), sx * (w / 2 + 0.01)))
                _solid(bm, (x0, y - 0.28, 0.0), (x1, y + 0.28, 0.5), tyre, to_world)
            continue
        x0, x1 = sorted((sx * (w / 2 - 0.02), sx * (w / 2 + 0.14)))
        _solid(bm, (x0, c0 + 0.05, belt), (x1, c0 + 0.17, belt + 0.11), paint, to_world)
        # Lamps at the nose and the tail.
        x0, x1 = sorted((sx * (w / 2 - 0.36), sx * (w / 2 - 0.06)))
        _solid(bm, (x0, -long / 2 - 0.012, belt - 0.24), (x1, -long / 2, belt - 0.1), metal, to_world)
        _solid(bm, (x0, long / 2, belt - 0.24), (x1, long / 2 + 0.012, belt - 0.1), glass, to_world)
        for y in (-long / 2 + 0.75, long / 2 - 0.7):
            for radius, inner, outer, slot in (
                (CAR_WHEEL_M[0], w / 2 - 0.2, w / 2 + 0.01, tyre),
                (CAR_WHEEL_M[1], w / 2 - 0.05, w / 2 + 0.02, metal),
            ):
                rings = [
                    [
                        bm.verts.new(
                            to_world(
                                sx * x,
                                y + radius * math.cos(2 * math.pi * k / CAR_WHEEL_CORNERS),
                                CAR_WHEEL_M[0] + radius * math.sin(2 * math.pi * k / CAR_WHEEL_CORNERS),
                            )
                        )
                        for k in range(CAR_WHEEL_CORNERS)
                    ]
                    for x in (inner, outer)
                ]
                for k in range(CAR_WHEEL_CORNERS):
                    n = (k + 1) % CAR_WHEEL_CORNERS
                    bm.faces.new((rings[0][k], rings[0][n], rings[1][n], rings[1][k])).material_index = slot
                for ring in rings:
                    bm.faces.new(ring).material_index = slot
    if not detail:
        return
    # The number plates.
    _solid(bm, (-0.17, -long / 2 - 0.012, 0.3), (0.17, -long / 2, 0.47), white, to_world)
    _solid(bm, (-0.17, long / 2, 0.42), (0.17, long / 2 + 0.012, 0.59), white, to_world)


def _town_wall(bm, item: dict, thick: float, slot: int = 0) -> None:
    """A boundary wall of a town into `bm`: from one end to the other along one of the world's axes, `thick`."""
    (x0, y0), (x1, y1) = item["fromM"], item["toM"]
    z, t = item.get("baseM", 0.0), thick / 2
    lo = (min(x0, x1) - (t if abs(x1 - x0) < abs(y1 - y0) else 0.0), min(y0, y1) - (t if abs(x1 - x0) >= abs(y1 - y0) else 0.0), z)
    hi = (
        max(x0, x1) + (t if abs(x1 - x0) < abs(y1 - y0) else 0.0),
        max(y0, y1) + (t if abs(x1 - x0) >= abs(y1 - y0) else 0.0),
        z + item["heightM"],
    )
    _solid(bm, lo, hi, slot, lambda x, y, z: (x, y, z))


def _town_hedge(bm, item: dict, thick: float, rng: random.Random) -> None:
    """A hedge of a town into `bm`: a row of trimmed lumps from one end to the other (a natural thing: told by its
    shade, so no two lumps alike)."""
    (x0, y0), (x1, y1) = item["fromM"], item["toM"]
    z, high = item.get("baseM", 0.0), item["heightM"]
    long = math.hypot(x1 - x0, y1 - y0)
    n = max(1, round(long / 1.1))
    along_x = abs(x1 - x0) >= abs(y1 - y0)
    for i in range(n):
        t = (i + 0.5) / n
        half = (long / n * 0.62, thick / 2 * rng.uniform(0.9, 1.15))
        size = Vector((half[0] if along_x else half[1], half[1] if along_x else half[0], high / 2 * rng.uniform(0.92, 1.08)))
        centre = Vector((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z + size.z * 0.96))
        ball = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)
        for v in ball["verts"]:
            lump = 1.0 + rng.uniform(-0.08, 0.08)
            v.co = centre + Vector((v.co.x * size.x, v.co.y * size.y, v.co.z * size.z)) * lump


def _town_pole(bm, pole: dict) -> None:
    """A utility pole of a town into `bm`: its two cross-arms (across its street), now and then a transformer, a
    street lamp on an arm out over the street."""
    x, y, z = pole["centreM"]
    h = pole["heightM"]
    sx, sy = pole.get("streetward") or (0.0, -1.0)
    stem = bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.16, radius2=0.12, depth=h)
    bmesh.ops.translate(bm, vec=(x, y, z + h / 2), verts=stem["verts"])
    for width, at in ((1.8, 0.955), (1.2, 0.84)):
        arm = bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(0.08 + (width - 0.08) * abs(sx), 0.08 + (width - 0.08) * abs(sy), 0.08), verts=arm["verts"])
        bmesh.ops.translate(bm, vec=(x, y, z + h * at), verts=arm["verts"])
    if pole.get("transformer"):
        can = bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=0.27, radius2=0.27, depth=0.8)
        bmesh.ops.translate(bm, vec=(x - sy * 0.42, y + sx * 0.42, z + h * 0.74), verts=can["verts"])
    if pole.get("lamp"):
        arm = bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(0.06 + 1.34 * abs(sx), 0.06 + 1.34 * abs(sy), 0.06), verts=arm["verts"])
        bmesh.ops.translate(bm, vec=(x + sx * 0.7, y + sy * 0.7, z + h * 0.55), verts=arm["verts"])
        head = bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(0.2 + 0.3 * abs(sx), 0.2 + 0.3 * abs(sy), 0.1), verts=head["verts"])
        bmesh.ops.translate(bm, vec=(x + sx * 1.45, y + sy * 1.45, z + h * 0.55 - 0.05), verts=head["verts"])


#: The wires from one pole to the next: how far across from the pole (m, toward its street), how high up it (a
#: share of its height), how much it sags in the middle (m), its own radius (m). Two of the high-voltage wires on
#: the top arm, a low-voltage one on the second, a telephone cable below (a pole carries more: each is drawn as
#: wide as a pen's finest line, and more of them would run together into a band).
TOWN_WIRES = (
    (-0.75, 0.955, 0.45, 0.008),
    (0.75, 0.955, 0.45, 0.008),
    (0.5, 0.84, 0.5, 0.01),
    (-0.2, 0.6, 0.75, 0.02),
)
WIRE_STEPS = 8


def _town_wire(bm, a: dict, b: dict, camera_at, hair: float) -> None:
    """The wires between two poles into `bm`: each a sagging line, as thick as it is, and no thinner than a pen's
    finest line where it is (`hair`: that line's width in metres for each metre from the camera), so a wire is a
    whole line however far off, never a row of dots."""
    sx, sy = a.get("streetward") or (0.0, -1.0)
    eye = Vector(camera_at)
    for across, share, sag, radius in TOWN_WIRES:
        rings = []
        for k in range(WIRE_STEPS + 1):
            t = k / WIRE_STEPS
            p = Vector(
                (
                    a["centreM"][0] + (b["centreM"][0] - a["centreM"][0]) * t + sx * across,
                    a["centreM"][1] + (b["centreM"][1] - a["centreM"][1]) * t + sy * across,
                    (a["centreM"][2] + a["heightM"] * share) * (1 - t)
                    + (b["centreM"][2] + b["heightM"] * share) * t
                    - sag * 4 * t * (1 - t),
                )
            )
            r = max(radius, hair * (p - eye).length / 2)
            rings.append([bm.verts.new(p + Vector(q) * r) for q in ((sx, sy, 0), (0, 0, 1), (-sx, -sy, 0), (0, 0, -1))])
        for r0, r1 in zip(rings, rings[1:]):
            for i in range(4):
                bm.faces.new((r0[i], r0[(i + 1) % 4], r1[(i + 1) % 4], r1[i]))
        bm.faces.new(rings[0])
        bm.faces.new(rings[-1])


def hair_width(plan: dict) -> float:
    """How wide a pen's finest line (lines.W_MIN_MM on the page) is in the scene, in metres for each metre from the
    camera."""
    c = plan["camera"]
    pixel = c.get("sensorMm", 36.0) / (c["lensMm"] * max(plan["render"]["sizePx"]))
    return W_MIN_MM * plan["render"].get("dpi", 300) / 25.4 * pixel


#: A town's street lies this far over the ground round it (m: under a place's own ground, which hides it; where
#: that ground is a lawn or soil the street is laid over it in the picture, develop.py).
STREET_OVER_M = 0.002
STREET_SLOTS = ("アスファルト", "白線")


def _town_streets(bm, streets: list[dict], level: float) -> None:
    """The town's streets as flat faces on the ground: each a strip of asphalt, with its white lines
    (town.street_lines) just over it."""
    for z, slot, strips in ((level + STREET_OVER_M, 0, streets), (level + 2 * STREET_OVER_M, 1, street_lines(streets))):
        for strip in strips:
            half = strip["widthM"] / 2.0
            a0, a1 = sorted((strip["fromM"], strip["toM"]))
            c0, c1 = strip["atM"] - half, strip["atM"] + half
            x0, y0, x1, y1 = (a0, c0, a1, c1) if strip["axis"] == "X" else (c0, a0, c1, a1)
            # Counter-clockwise from above: the face looks up.
            face = bm.faces.new([bm.verts.new((x, y, z)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
            face.material_index = slot


#: What a place's road's sides are made of: its white lines, its gutters' slabs.
ROADSIDE_SLOTS = ("白線", "敷石")


def road_rects(objects) -> list[tuple]:
    """A place's own road from above: x0, y0, x1, y1 and the height of each face of its grounds that looks up and
    is asphalt (as its materials were told, add_place)."""
    out = []
    for o in objects:
        if o.type != "MESH" or not o.get("nb_ground"):
            continue
        guessed = list(o.get("nb_place_materials") or [])
        mw = o.matrix_world
        turn = mw.to_3x3().inverted_safe().transposed()
        for p in o.data.polygons:
            if p.material_index < len(guessed) and guessed[p.material_index] == "アスファルト" and (turn @ p.normal).normalized().z > 0.9:
                at = [mw @ o.data.vertices[i].co for i in p.vertices]
                out.append((min(c.x for c in at), min(c.y for c in at), max(c.x for c in at), max(c.y for c in at), max(c.z for c in at)))
    return out


def add_roadside(objects):
    """The sides of a place's own road (town.roadside: a white line and a gutter of concrete slabs along each edge)
    as one mesh of flat faces just over the road, in the middle band as a town's streets are; None where the place
    has no road."""
    sides = roadside(road_rects(objects))
    if not sides["lines"] and not sides["slabs"]:
        return None
    bm = bmesh.new()
    for slot, over, strips in ((1, STREET_OVER_M, sides["slabs"]), (0, 2 * STREET_OVER_M, sides["lines"])):
        for strip in strips:
            half = strip["widthM"] / 2.0
            a0, a1 = sorted((strip["fromM"], strip["toM"]))
            c0, c1 = strip["atM"] - half, strip["atM"] + half
            x0, y0, x1, y1 = (a0, c0, a1, c1) if strip["axis"] == "X" else (c0, a0, c1, a1)
            z = strip["zM"] + over
            bm.faces.new([bm.verts.new((x, y, z)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]).material_index = slot
    material = tone_material("proxy_middle", lift=TONE_LIFT["middle"])
    obj = _mesh_object(PREFIX + "place_roadside", bm, band_collection("middle"), material)
    obj.data.materials.append(material)
    obj["nb_place_materials"] = list(ROADSIDE_SLOTS)
    # Part of the ground, as a town's streets: no line where it ends, no shadow of its own.
    obj["nb_street"] = True
    obj.visible_shadow = False
    obj["nb_noshadow"] = True
    return obj


def add_surroundings(made: dict, points, camera_at, grounds=(), level: float = 0.0, height=None, hair: float = 0.0) -> tuple[list, dict]:
    """A town round the place (plan's surroundings, town.py): what of it stands beyond the place's things (`points`:
    standing_points) from the camera and off the place's `grounds` (ground_rects), as meshes in the middle band:
    the houses and flats, the boundary walls and gateposts, the parked cars, the utility poles and their wires
    (`hair`: see _town_wire), and the garden trees and hedges (natural things: told by their shade). Each stands
    on the place's ground where it has some under it (`height`: ground_height; a house on the lowest of what its
    corners stand on), else at the height `level` (ground_level). Returns the meshes and the town as kept."""
    kept = beyond(made, points, (camera_at[0], camera_at[1]), grounds=grounds) if points or grounds else made

    def lowest(corners) -> float:
        found = [height(x, y) if height else None for x, y in corners]
        return round(min(level if v is None else v for v in found), 3)

    def stand(item: dict, corners) -> dict:
        return {**item, "centreM": [item["centreM"][0], item["centreM"][1], lowest(corners)]}

    def base(item: dict) -> dict:
        return {**item, "baseM": lowest((item["fromM"], item["toM"]))}

    kept = {
        **kept,
        "levelM": round(level, 3),
        "houses": [stand(h, [*rect(h), h["centreM"][:2]]) for h in kept["houses"]],
        "trees": [stand(t, [t["centreM"][:2]]) for t in kept["trees"]],
        "poles": [stand(q, [q["centreM"][:2]]) for q in kept["poles"]],
        "posts": [stand(q, [q["centreM"][:2]]) for q in kept.get("posts") or []],
        "cars": [stand(q, [q["centreM"][:2]]) for q in kept.get("cars") or []],
        "walls": [base(w) for w in kept.get("walls") or []],
        "hedges": [base(w) for w in kept.get("hedges") or []],
    }
    coll = band_collection("middle")
    material = tone_material("proxy_middle", lift=TONE_LIFT["middle"])
    out = []

    def near(item: dict) -> bool:
        return math.dist(item["centreM"][:2], camera_at[:2]) < TOWN_DETAIL_M

    def made_of(name: str, bm, slots) -> None:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        obj = _mesh_object(PREFIX + name, bm, coll, material)
        for _ in slots[1:]:
            obj.data.materials.append(material)
        obj["nb_place_materials"] = list(slots)
        out.append(obj)

    if kept.get("streets"):
        bm = bmesh.new()
        _town_streets(bm, kept["streets"], level)
        obj = _mesh_object(PREFIX + "town_streets", bm, coll, material)
        obj.data.materials.append(material)
        obj["nb_place_materials"] = list(STREET_SLOTS)
        # Part of the ground: no line where it ends, no shadow of its own on the ground just under it.
        obj["nb_street"] = True
        obj.visible_shadow = False
        obj["nb_noshadow"] = True
        out.append(obj)
    if kept["houses"]:
        bm = bmesh.new()
        for house in kept["houses"]:
            (_town_flats if house.get("kind") == "flats" else _town_house)(bm, house, near(house))
        made_of("town_houses", bm, TOWN_SLOTS)
    if kept["walls"] or kept["posts"]:
        bm = bmesh.new()
        for wall in kept["walls"]:
            _town_wall(bm, wall, WALL_THICK_M)
        for post in kept["posts"]:
            (x, y, z), (w, d, h) = post["centreM"], post["sizeM"]
            _solid(bm, (x - w / 2, y - d / 2, z), (x + w / 2, y + d / 2, z + h), 0, lambda x, y, z: (x, y, z))
        made_of("town_walls", bm, ("コンクリート",))
    if kept["cars"]:
        bm = bmesh.new()
        for n, car in enumerate(kept["cars"]):
            # A near car as the kit's model of one where the plan found one (plan.town_models): the tool's own car is
            # boxes on boxes, and three readers of three took the kit's for the better car (round body, wheel arches).
            parts = add_thing(_car_thing(car, n), camera_at, coll) if car.get("asset") and near(car) else []
            for part in parts:
                part["nb_band"] = "middle"
                if not part.data.materials:
                    part.data.materials.append(material)
                out.append(part)
            if not parts:
                _town_car(bm, car, near(car))
        made_of("town_cars", bm, TOWN_SLOTS)
    if kept["poles"]:
        bm = bmesh.new()
        for pole in kept["poles"]:
            _town_pole(bm, pole)
        made_of("town_poles", bm, ("コンクリート",))
    poles = {p["id"]: p for p in kept["poles"] if "id" in p}
    spans = [w for w in kept.get("wires") or [] if all(i in poles for i in w["poles"])]
    if spans:
        bm = bmesh.new()
        for wire in spans:
            _town_wire(bm, poles[wire["poles"][0]], poles[wire["poles"][1]], camera_at, hair)
        made_of("town_wires", bm, ("黒い塗装",))
        # A wire's shadow is a hair on the ground: not drawn.
        out[-1].visible_shadow = False
        out[-1]["nb_noshadow"] = True
        out[-1]["nb_hairline"] = True
    if kept["trees"]:
        obj = add_trees({"trees": kept["trees"]}, coll, material, trunk_slot=1)
        obj.name = PREFIX + "town_trees"
        obj.data.materials.append(material)
        obj["nb_place_materials"] = ["草", "樹皮"]
        out.append(obj)
    if kept["hedges"]:
        bm = bmesh.new()
        rng = random.Random(kept.get("seed", 0))
        for hedge in kept["hedges"]:
            _town_hedge(bm, hedge, HEDGE_THICK_M, rng)
        made_of("town_hedges", bm, ("草",))
        mark_foliage(out[-1])
        mark_leaves(out[-1], dapple=False)
        out[-1]["nb_natural"] = True
    for obj in out:
        obj["nb_band"] = "middle"
        obj["nb_label"] = "市街地"
    return out, kept


def _append(path: Path, wanted: str, objects=()):
    """A .blend's collection `wanted` (else its object `wanted` and what hangs from it, else all its objects; or, in
    a file of many models, the `objects` named), or a glTF/FBX/OBJ file's objects, appended: the cameras and lights
    left out."""
    if path.suffix.lower() != ".blend":
        return _imported(path)
    with bpy.data.libraries.load(str(path), link=False) as (src, dst):
        if objects:
            dst.objects = [n for n in src.objects if n in objects]
        elif wanted in src.collections:
            dst.collections = [wanted]
        else:
            dst.objects = list(src.objects)
    objects = []
    for c in getattr(dst, "collections", []) or []:
        if c is not None:
            objects += list(c.all_objects)
    loaded = [o for o in getattr(dst, "objects", []) or [] if o is not None]
    chosen = next((o for o in loaded if o.name == wanted), None)
    if chosen is not None:
        loaded = [chosen, *chosen.children_recursive]
    objects += loaded
    return [o for o in dict.fromkeys(objects) if o.type not in ("CAMERA", "LIGHT")]


#: The files a thing's 素材 may be besides a .blend, and how each is read.
IMPORTERS = {
    ".glb": lambda p: bpy.ops.import_scene.gltf(filepath=p),
    ".gltf": lambda p: bpy.ops.import_scene.gltf(filepath=p),
    ".fbx": lambda p: bpy.ops.import_scene.fbx(filepath=p),
    ".obj": lambda p: bpy.ops.wm.obj_import(filepath=p),
}


def _imported(path: Path):
    """A glTF/FBX/OBJ file's objects, read in and taken out of the collections the importer put them in."""
    read = IMPORTERS.get(path.suffix.lower())
    if read is None:
        return []
    before = set(bpy.data.objects)
    read(str(path))
    objects = [o for o in bpy.data.objects if o not in before]
    for o in objects:
        for c in list(o.users_collection):
            c.objects.unlink(o)
    keep = [o for o in objects if o.type not in ("CAMERA", "LIGHT")]
    for o in objects:
        if o not in keep:
            bpy.data.objects.remove(o)
    return keep


def add_thing(obj: dict, camera_at, coll):
    """A thing's 素材 (a .blend) in place of its box: turned so its first side runs along the box's (and its front,
    the 素材's −Y, toward the camera), scaled alike on all sides to fit in the box, standing on the box's bottom.
    Returns its mesh parts (each named as in the 素材)."""
    asset = obj["asset"]
    p = obj["placed"]
    far = math.dist(camera_at[:2], p["centreM"][:2]) > PLANT_FAR_M if camera_at is not None else False
    parts = _append(Path(asset["file"]), asset.get("collection") or asset["name"], asset.get("objectsFar" if far else "objects") or ())
    meshes = [o for o in parts if o.type == "MESH"]
    if not meshes:
        return []
    # A plant's leaves cut out of their cards (a solid sheet in every pass otherwise).
    from .cards import cut_all

    cut_all(meshes)
    for o in parts:
        coll.objects.link(o)
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []
    for o in meshes:
        ev = o.evaluated_get(depsgraph)
        points += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    # (A kit's model turned first to stand as the tool's shapes do: a car's length along X.)
    own_turn = Matrix.Rotation(math.radians(float(asset.get("turnDeg") or 0.0)), 4, "Z")
    points = [own_turn @ q for q in points]
    lo = Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    hi = Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    size = hi - lo
    base = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    w, d, h = p["sizeM"]
    turn = 0.0 if p["along"] == "X" else math.pi / 2
    centre = Vector(p["centreM"])
    front = Matrix.Rotation(turn, 3, "Z") @ Vector((0, -1, 0))
    to_camera = Vector((camera_at[0] - centre.x, camera_at[1] - centre.y, 0.0))
    if front.dot(to_camera) < 0:
        turn += math.pi
    if obj.get("turnDeg") is not None:
        # Turned on the top view (a van parked along a drive at 38°): as given, whichever way the camera is.
        turn = math.radians(obj["turnDeg"])
    k = min(w / max(size.x, 1e-6), d / max(size.y, 1e-6), h / max(size.z, 1e-6))
    holder = bpy.data.objects.new(PREFIX + "thing_" + obj["id"], None)
    coll.objects.link(holder)
    holder.matrix_world = (
        Matrix.Translation(centre) @ Matrix.Rotation(turn, 4, "Z") @ Matrix.Scale(k, 4) @ Matrix.Translation(-base) @ own_turn
    )
    for o in parts:
        if o.parent is None:
            # (Where it stood in its file is kept under the holder: a kit's model is often moved off its origin.)
            o.parent = holder
            o.matrix_parent_inverse = Matrix.Identity(4)
    for o in meshes:
        o["nb_label"] = obj["label"]
        o["nb_part"] = o.name
        # Each material slot as the library material its names say (金属, ガラス, 葉…; none said: the thing's own).
        names = [m.name if m else "" for m in o.data.materials]
        cut = set(o.get("nb_cut_slots") or [])
        o["nb_thing_materials"] = [("草" if i in cut else guess_part(o.name, n)) for i, n in enumerate(names)] or [guess_part(o.name)]
        if cut:
            # (Its leaves: lit in clumps, no lines inside them.)
            leafy = [i in cut for i in [poly.material_index for poly in o.data.polygons]]
            mark_leaves(o, leafy, dapple=False)
            mark_foliage(o, leafy)
        if any(g in FOLIAGE for g in o["nb_thing_materials"]):
            o["nb_natural"] = True
            o["nb_natural_slots"] = natural_parts(names or [o.name])
    return meshes


def _part_mesh(part: dict) -> bmesh.types.BMesh:
    """One part of a shape (shapes.py) as a mesh in the thing's own frame."""
    bm = bmesh.new()
    sx, sy, sz = part["s"]
    kind = part.get("shape", "box")
    if kind == "cylinder":
        # (`taper`: its far end this share as wide: a trunk, a bough.)
        bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=0.5, radius2=0.5 * float(part.get("taper", 1.0)), depth=1.0)
        turn = {"X": Matrix.Rotation(math.pi / 2, 4, "Y"), "Y": Matrix.Rotation(math.pi / 2, 4, "X")}.get(part.get("axis", "Z"))
        if turn is not None:
            bmesh.ops.transform(bm, matrix=turn, verts=bm.verts)

    elif kind == "sphere":
        lumpy = float(part.get("lumpy") or 0.0)
        bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.5)
        if lumpy:
            # A cluster of leaves: each corner pushed in or out a little (seeded), so its outline is uneven.
            rng = random.Random(part.get("seed", 0))
            for v in bm.verts:
                v.co *= 1.0 + rng.uniform(-lumpy, lumpy)
    elif kind == "prism":
        # A gable: its ridge along Y (or X), the triangle's base the part's bottom.
        verts = [
            bm.verts.new(v)
            for v in ((-0.5, -0.5, -0.5), (0.5, -0.5, -0.5), (0.0, -0.5, 0.5), (-0.5, 0.5, -0.5), (0.5, 0.5, -0.5), (0.0, 0.5, 0.5))
        ]
        a0, a1, a2, b0, b1, b2 = verts
        for face in ((a0, a2, a1), (b0, b1, b2), (a0, a1, b1, b0), (a1, a2, b2, b1), (a2, a0, b0, b2)):
            bm.faces.new(face)
        if part.get("ridge") == "X":
            bmesh.ops.transform(bm, matrix=Matrix.Rotation(math.pi / 2, 4, "Z"), verts=bm.verts)
            sx, sy = sx, sy
    else:
        bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
    if part.get("tilt"):
        # A bough: leaning out from the trunk toward `tilt` (by its third number, degrees from upright; 50
        # without one).
        tx, ty, *lean = part["tilt"]
        bmesh.ops.transform(bm, matrix=Matrix.Rotation(math.radians(lean[0] if lean else 50.0), 4, Vector((-ty, tx, 0.0))), verts=bm.verts)
    bmesh.ops.translate(bm, vec=tuple(part["c"]), verts=bm.verts)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def add_shape(obj: dict, camera_at, coll, material):
    """A thing's detailed shape (plan's parts) in place of its box: its front (−Y) toward the camera, turned with the
    box, standing on the box's bottom. Returns its parts' objects (each named and given its material as made)."""
    p = obj["placed"]
    turn = 0.0 if p["along"] == "X" else math.pi / 2
    centre = Vector(p["centreM"])
    front = Matrix.Rotation(turn, 3, "Z") @ Vector((0, -1, 0))
    if front.dot(Vector((camera_at[0] - centre.x, camera_at[1] - centre.y, 0.0))) < 0:
        turn += math.pi
    if obj.get("turnDeg") is not None:
        turn = math.radians(obj["turnDeg"])
    holder = bpy.data.objects.new(PREFIX + "thing_" + obj["id"], None)
    coll.objects.link(holder)
    holder.matrix_world = Matrix.Translation(centre) @ Matrix.Rotation(turn, 4, "Z")
    out = []
    for i, part in enumerate(obj["parts"]):
        piece = _mesh_object(f"{part['name']}.{obj['id']}.{i:03d}", _part_mesh(part), coll, material)
        piece.parent = holder
        piece.matrix_parent_inverse = Matrix.Identity(4)
        piece["nb_label"] = obj["label"]
        piece["nb_part"] = part["name"]
        if part.get("material"):
            piece["nb_material"] = part["material"]
            if part["material"] in FOLIAGE and part.get("shape") == "sphere":
                leafy_clumps(piece, int(part.get("seed", i)))
                mark_foliage(piece)
                mark_leaves(piece, dapple=p["sizeM"][2] >= DAPPLE_FROM_M)
        out.append(piece)
    if any(piece.get("nb_foliage") for piece in out):
        # A tree, a bush: the whole thing (its trunk and boughs too) is a natural thing, told by its shade; a
        # made part of it (a potted plant's pot) keeps its lines.
        for piece in out:
            if piece.get("nb_material", "草") in NATURAL_MATERIALS:
                piece["nb_natural"] = True
    return out


#: Names of a place's stand-ins for people (mannequins the modeller left in): not drawn, the figures are the shot's.
DUMMY_WORDS = ("dummy", "mannequin", "人形", "ダミー")


def _is_dummy(name: str) -> bool:
    low = name.lower()
    return low.startswith("d_") or any(w in low for w in DUMMY_WORDS)


def _hidden(name: str, hide) -> bool:
    return any(name == h or name.startswith(h) for h in hide or [])


#: On a ベタ thing (a black van) the pen draws its folds sharper than this (degrees) in white: its windows' frames, its
#: roof's edge, its doors' seams; a box's corners alone would leave a black lump.
SHARP_ON_BETA_DEG = 35.0
SHARP_MIN_M = 0.08


def mark_sharp(obj) -> None:
    """The edges of a mesh folded sharper than SHARP_ON_BETA_DEG marked to be drawn (Freestyle's edge marks)."""
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    limit = math.radians(SHARP_ON_BETA_DEG)
    # Long folds only: a bolt's or a vent's tiny facets would make thousands of strokes for nothing (and slow
    # Freestyle down several times).
    scale = max(obj.matrix_world.to_scale())
    sharp = [
        e.calc_length() * scale >= SHARP_MIN_M and (e.is_boundary or (len(e.link_faces) == 2 and e.calc_face_angle(0.0) > limit))
        for e in bm.edges
    ]
    bm.free()
    attr = mesh.attributes.get("freestyle_edge") or mesh.attributes.new("freestyle_edge", "BOOLEAN", "EDGE")
    attr.data.foreach_set("value", sharp)


#: A ground's faces of two materials lie against each other when they are within this (m): modelled as separate
#: pieces (a path laid on a lawn, a kerb set against paving), they share no edge.
BORDER_NEAR_M = 0.05


def mark_material_borders(obj) -> int:
    """On a ground (a lot, a terrace), the edges where two materials meet (a lawn against a path, paving against a
    kerb) marked to be drawn: the ground is left white whatever it is made of, so without a line the two would
    run into one. An edge between two faces of different materials; or, where the materials are separate pieces,
    the open edge of one piece lying against a face of another material (the lot's own outer edge, with nothing
    beside it, is not one). Pieces modelled as closed slabs need no mark: their rims are folds, drawn as such.
    Returns how many edges were marked."""
    from mathutils.bvhtree import BVHTree

    mesh = obj.data
    if len(mesh.materials) < 2:
        return 0
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.transform(obj.matrix_world)
    bm.faces.ensure_lookup_table()
    border = [len({f.material_index for f in e.link_faces}) > 1 for e in bm.edges]
    taken: dict[tuple[float, float], list[float]] = {}

    def take(a, b) -> bool:
        """Whether no border is here yet (its middle, within BORDER_NEAR_M in height); if so, now there is."""
        mid = (a + b) / 2
        heights = taken.setdefault((round(mid.x, 2), round(mid.y, 2)), [])
        if any(abs(mid.z - z) <= BORDER_NEAR_M for z in heights):
            return False
        heights.append(mid.z)
        return True

    for e, shared in zip(bm.edges, border):
        if shared:
            take(e.verts[0].co, e.verts[1].co)
    others = {}
    for e in bm.edges:
        if len(e.link_faces) != 1:
            continue
        own = e.link_faces[0].material_index
        if own not in others:
            rest = [f for f in bm.faces if f.material_index != own]
            points = [v.co.copy() for v in bm.verts]
            others[own] = BVHTree.FromPolygons(points, [[v.index for v in f.verts] for f in rest]) if rest else None
        tree = others[own]
        if tree is None:
            continue
        a, b = e.verts[0].co, e.verts[1].co
        # Along its length, not at its ends alone: a corner touching another piece is not an edge lying against it.
        if not all(tree.find_nearest(a.lerp(b, t), BORDER_NEAR_M)[0] is not None for t in (0.25, 0.5, 0.75)):
            continue
        # Two pieces' open edges on the same line (the lawn's and the path's) are one border.
        if take(a, b):
            border[e.index] = True
    bm.free()
    if not any(border):
        return 0
    attr = mesh.attributes.get("freestyle_edge") or mesh.attributes.new("freestyle_edge", "BOOLEAN", "EDGE")
    marks = [False] * len(mesh.edges)
    attr.data.foreach_get("value", marks)
    attr.data.foreach_set("value", [a or b for a, b in zip(marks, border)])
    return sum(border)


#: A solar cell (m²): a slot whose faces are no larger than a few of these has its cells modelled face by face.
CELL_AREA = 0.16 * 0.16


def mark_cells(obj, slots) -> None:
    """A solar panel's material slots (its or its material's name says so: nb_cell_slots). If their faces are the
    cells (small), each face gets its own number (the face attribute nb_cell, 0.1–1) for the joints between them."""
    import zlib

    name = obj.name.lower()
    chosen = [
        i
        for i, m in enumerate(slots)
        if any(w in name for w in CELL_WORDS) or (m is not None and any(w in m.name.lower() for w in CELL_WORDS))
    ]
    if not chosen:
        return
    obj["nb_cell_slots"] = chosen
    mesh = obj.data
    scale = obj.matrix_world.to_scale()
    factor = abs(scale[0] * scale[1] * scale[2]) ** (2 / 3)
    faces = [f for f in mesh.polygons if f.material_index in chosen]
    if not faces:
        return
    # Most of the panel's area in small faces: the cells are modelled (a panel of one face and thin sides is not).
    small = sum(f.area for f in faces if f.area * factor <= 16 * CELL_AREA)
    if small < 0.5 * sum(f.area for f in faces):
        return
    obj["nb_cell_faces"] = True
    attr = mesh.attributes.get("nb_cell") or mesh.attributes.new("nb_cell", "FLOAT", "FACE")
    for f in mesh.polygons:
        attr.data[f.index].value = (
            0.1 + 0.9 * (zlib.crc32(f"{obj.name}:{f.index}".encode()) % 997) / 997 if f.material_index in chosen else 0.0
        )


#: A cluster of leaves gets clumps of leaves scattered over it (Blender's own Essentials node group "Scatter on
#: Surface", CC0, shipped with Blender 5.0 and later: no add-on): each clump CLUMP_SHARE of its plant's least width
#: across (each plant: a piece of the mesh standing apart, the median of them), from CLUMP_RANDOM smaller to as much
#: bigger, as many as cover its leaves CLUMP_COVER times over (CLUMPS_MOST at the most). (r5's critics: "a potted
#: plant outlined as a polygon of 10–12 straight edges", "a tree a lumpy ball, like a rock"; r6: a place's plants all
#: one mesh got a handful of clumps as big as a plant's half.) Without the node group (an older Blender) the
#: clusters stay lumpy balls.
CLUMP_SHARE = 0.3
CLUMP_RANDOM = 0.5
CLUMP_COVER = 1.5
CLUMPS_MOST = 6000
ESSENTIALS = "assets/nodes/geometry_nodes_essentials.blend"
SCATTER = "Scatter on Surface"


def _essential(name: str):
    """A node group of Blender's own Essentials (CC0), loaded once; None when this Blender has none."""
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    path = Path(bpy.utils.system_resource("DATAFILES")) / ESSENTIALS
    if not path.exists():
        return None
    with bpy.data.libraries.load(str(path)) as (src, dst):
        if name not in src.node_groups:
            return None
        dst.node_groups = [name]
    return bpy.data.node_groups.get(name)


def _plant_width(mesh, chosen) -> float | None:
    """The median least width (m) of the pieces of a mesh the chosen faces make, each standing apart (a place's plants
    in one mesh: each its own)."""
    parent = {}

    def root(v):
        while parent.setdefault(v, v) != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for p in chosen:
        vs = list(p.vertices)
        for v in vs[1:]:
            a, b = root(vs[0]), root(v)
            if a != b:
                parent[a] = b
    pieces: dict = {}
    for v in parent:
        co = mesh.vertices[v].co
        lo_hi = pieces.setdefault(root(v), [list(co), list(co)])
        for i in range(3):
            lo_hi[0][i] = min(lo_hi[0][i], co[i])
            lo_hi[1][i] = max(lo_hi[1][i], co[i])
    widths = sorted(min(b - a for a, b in zip(lo, hi)) for lo, hi in pieces.values())
    widths = [w for w in widths if w > 1e-3]
    return widths[len(widths) // 2] if widths else None


def _clump(seed: int):
    """One clump of leaves (a lumpy ball 1 m across, seeded), the thing scattered over a cluster."""
    name = f"{PREFIX}clump.{seed % 8}"
    if name in bpy.data.objects:
        return bpy.data.objects[name]
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.5)
    rng = random.Random(seed % 8)
    for v in bm.verts:
        v.co *= 1.0 + rng.uniform(-0.2, 0.2)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    return bpy.data.objects.new(name, mesh)  # not linked: only its shape is used


def leafy_clumps(obj, seed: int, faces: list[bool] | None = None, slot: int = 0) -> bool:
    """Clumps of leaves over a cluster of leaves (its mesh replaced by the cluster and its clumps, all one): its outline
    a crown's broken edge of rounded clumps, not a ball's. `faces`: only over these (a plant in its pot), the clumps
    in material slot `slot`. False when Blender has no Scatter on Surface."""
    group = _essential(SCATTER)
    if group is None:
        return False
    ids = {it.name: it.identifier for it in group.interface.items_tree if it.item_type == "SOCKET" and it.in_out == "INPUT"}
    mesh = obj.data
    lo = [min(v.co[i] for v in mesh.vertices) for i in range(3)]
    hi = [max(v.co[i] for v in mesh.vertices) for i in range(3)]
    if faces is not None:
        hits = [v for f, v in zip(faces, mesh.polygons) if f]
        if not hits:
            return False
        idx = {i for p in hits for i in p.vertices}
        lo = [min(mesh.vertices[j].co[i] for j in idx) for i in range(3)]
        hi = [max(mesh.vertices[j].co[i] for j in idx) for i in range(3)]
    chosen_faces = [p for p, keep in zip(mesh.polygons, faces or [True] * len(mesh.polygons)) if keep]
    least = _plant_width(mesh, chosen_faces) or max(1e-3, min(h - low for h, low in zip(hi, lo)))
    area = sum(f.area for f in chosen_faces)
    clump = least * CLUMP_SHARE
    before = len(mesh.polygons)
    slots = [poly.material_index for poly in mesh.polygons]
    mod = obj.modifiers.new("leaves", "NODES")
    mod.node_group = group
    inputs = mod.properties.inputs
    if faces is not None:
        chosen = mesh.attributes.get("nb_leafy") or mesh.attributes.new("nb_leafy", "BOOLEAN", "FACE")
        chosen.data.foreach_set("value", [bool(f) for f in faces])
        selection = getattr(inputs, ids["Selection"])
        selection.type = "ATTRIBUTE"
        selection.attribute_name = "nb_leafy"
    for key, value in (
        ("Density Method", "Amount"),
        ("Amount", int(min(CLUMPS_MOST, max(6, round(CLUMP_COVER * area / (0.785 * clump * clump)))))),
        ("Seed", int(seed) % 100000),
        ("Object", _clump(seed)),
        ("Scale", (clump,) * 3),
        ("Randomize", True),
        ("Randomize Scale", CLUMP_RANDOM),
        ("Randomize Rotation", (math.pi, math.pi, math.pi)),
        ("Randomize Seed", int(seed) % 100000),
        ("Keep Surface", True),
        ("Realize Instances", True),
    ):
        getattr(inputs, ids[key]).value = value
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    baked = bpy.data.meshes.new_from_object(evaluated)
    obj.modifiers.remove(mod)
    baked.materials.clear()
    for m in mesh.materials:
        baked.materials.append(m)
    # The cluster's own faces first, as they were (their slots: a join of meshes keeps them only where all have
    # them); the clumps after them, in the leaves' slot.
    baked.polygons.foreach_set("material_index", slots + [slot] * (len(baked.polygons) - before))
    if "nb_leafy" in baked.attributes:
        baked.attributes.remove(baked.attributes["nb_leafy"])
    obj.data = baked
    if mesh.users == 0:  # (a mesh other things share stays theirs)
        bpy.data.meshes.remove(mesh)
    obj["nb_clumps"] = True
    return True


def mark_foliage(obj, faces=None) -> None:
    """The faces of a crown or a bush marked (all, or those `faces` says): they give no lines inside, only their
    outline (render.py)."""
    mesh = obj.data
    attr = mesh.attributes.get("freestyle_face") or mesh.attributes.new("freestyle_face", "BOOLEAN", "FACE")
    attr.data.foreach_set("value", faces if faces is not None else [True] * len(mesh.polygons))
    obj["nb_foliage"] = True


#: A plant lower than this (m) lets no light through: a bush, a clipped hedge is dense, and the sun falls in flecks
#: only through a tree's crown.
DAPPLE_FROM_M = 2.0


def mark_leaves(obj, faces=None, dapple: bool = True) -> None:
    """The faces that are leaves (a crown, a hedge, a bush: all, or those `faces` says), in the face attribute
    nb_leaf: the light breaks on them into clumps (develop.py). In nb_dapple, whether the light falls through
    them in flecks (`dapple`: a tree's crown; not a bush, not a hedge)."""
    mesh = obj.data
    marks = [bool(f) for f in faces] if faces is not None else [True] * len(mesh.polygons)
    attr = mesh.attributes.get("nb_leaf") or mesh.attributes.new("nb_leaf", "FLOAT", "FACE")
    attr.data.foreach_set("value", [1.0 if f else 0.0 for f in marks])
    thin = mesh.attributes.get("nb_dapple") or mesh.attributes.new("nb_dapple", "FLOAT", "FACE")
    thin.data.foreach_set("value", [1.0 if f and dapple else 0.0 for f in marks])
    obj["nb_leaves"] = True


#: A material darker than this (its colour's brightness, 0…1 as shown on the screen) is drawn as ベタ: a black van's
#: paint is about 0.03 in light, 0.19 shown.
DARK_PAINT = 0.25


#: A slot painted darker than this (its colour's luminance, linear 0–1) by its modeller is toned by that paint; lighter
#: ones are white walls. (Linear: a modeller's "dark grey" 0.32 is 0.6 on the screen, a light 30 % tone; a board
#: is a dark one.)
PAINTED_UNDER = 0.8


def painted_tone(brightness: float) -> float:
    """The density (0 white … 1 black) of a slot whose material no word tells, from its modeller's grey: -1 when it
    is light enough to be a white wall."""
    return round(1.0 - brightness, 2) if brightness < PAINTED_UNDER else -1.0


def _brightness(mat, linear: bool = False) -> float:
    """How bright a material's colour shows: the darker of its Principled BSDF's Base Color and its viewport colour
    (a .blend drawn with an emission shader keeps its real colour only in the viewport's); `linear`: as light, not
    as the screen shows it."""
    colours = [mat.diffuse_color]
    if mat.use_nodes and mat.node_tree:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED" and not node.inputs["Base Color"].is_linked:
                colours.append(node.inputs["Base Color"].default_value)
    shown = []
    for c in colours:
        lum = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        shown.append(lum if linear else 12.92 * lum if lum <= 0.0031308 else 1.055 * lum ** (1 / 2.4) - 0.055)
    return min(shown)


#: A thing counts as a ground (a lot, a lawn, a terrace) when its faces looking up cover at least FLAT_AREA m² and
#: at least FLAT_SHARE of the ground it stands on, and it is at most FLAT_HEIGHT m high (its edges, banks and steps
#: included; a house with its floors and roof is not a ground).
FLAT_HEIGHT = 2.0
FLAT_AREA = 12.0
FLAT_SHARE = 0.5
#: …and its top at most this far above the place's lowest surface (a ground lies low; a flat roof is not one).
GROUND_RISE = 3.0
#: A ground that is no rectangle from above (under FLAT_SHARE of the box round it) is this wide (m) at least.
GROUND_WIDE_M = 1.5
FLAT = "白地"
#: What a flat surface keeps: ベタ, glass and water are not ground.
KEEP_ON_FLAT = ("黒い塗装", "ガラス", "水")


def mark_ground_kinds(obj, guessed: list[str]) -> None:
    """Each face of a ground numbered by what it is made of (the face attribute nb_ground_kind: KIND_CODES' values
    for a lawn and bare soil, 0 for the rest), for the marks drawn on it."""
    mesh = obj.data
    codes = [KIND_CODES.get(g, 0.0) for g in guessed] or [0.0]
    attr = mesh.attributes.get("nb_ground_kind") or mesh.attributes.new("nb_ground_kind", "FLOAT", "FACE")
    attr.data.foreach_set("value", [codes[min(p.material_index, len(codes) - 1)] for p in mesh.polygons])
    obj["nb_ground_kinds"] = list(guessed)


def _flat_and_large(obj, lowest: float) -> bool:
    mw = obj.matrix_world
    points = [mw @ Vector(c) for c in obj.bound_box]
    xs, ys, zs = ([p[i] for p in points] for i in range(3))
    footprint = (max(xs) - min(xs)) * (max(ys) - min(ys))
    if max(zs) - min(zs) > FLAT_HEIGHT or max(zs) > lowest + GROUND_RISE or footprint < FLAT_AREA:
        return False
    turn = mw.to_3x3().inverted_safe().transposed()
    scale = abs(mw.to_scale().x * mw.to_scale().y)
    ups = [p for p in obj.data.polygons if (turn @ p.normal).normalized().z > 0.9]
    up = sum(p.area * scale for p in ups)
    if up < FLAT_AREA:
        return False

    def box(p) -> tuple[float, float, float, float]:
        corners = [mw @ obj.data.vertices[i].co for i in p.vertices]
        return (min(c.x for c in corners), min(c.y for c in corners), max(c.x for c in corners), max(c.y for c in corners))

    bounds = (min(xs), min(ys), max(xs), max(ys))
    boxes = [box(p) for p in ups]
    if up < FLAT_SHARE * footprint:
        # Not a rectangle from above (a lot with the street along it, an L of garden: under half of the box round
        # it): then against the ground its faces cover. (2026-12-08: a lot of 20 × 15 m with its street of 88 × 6 m
        # in one mesh, 46 % of its box, was no ground: its lawn a crown, bumped into clumps of leaves, and the
        # building's shadow on it rounded off as a crown's shade, "a smooth blob".)
        # (And wide: FLAT_AREA of it GROUND_WIDE_M across at least. The tops of a lot's low walls, 120 m of them in
        # one mesh, are all that mesh covers from above, and joined make 12 m²: a strip, not a ground.)
        over, cell = covered([box(p) for p in obj.data.polygons], bounds)
        tops = covered(boxes, bounds)[0]
        r = max(1, math.ceil(GROUND_WIDE_M / 2 / cell))
        wide = sum(1 for i, j in tops if all((i + a, j + b) in tops for a in (-r, 0, r) for b in (-r, 0, r)))
        if len(tops) < FLAT_SHARE * len(over) or wide * cell * cell < FLAT_AREA:
            return False
    # One surface, not many small tops apart (a classroom's desks are a mesh of 36 tops, not a ground).
    return largest_patch(boxes, bounds) >= FLAT_AREA


#: The grid (m, at least) the faces looking up are laid on to find the largest piece of surface they make.
PATCH_CELL_M = 0.25
PATCH_MOST_CELLS = 40000


def covered(boxes, bounds) -> tuple[set, float]:
    """The cells of a grid over `bounds` that faces' boxes from above (x0, y0, x1, y1) cover, and a cell's side
    (m)."""
    x0, y0, x1, y1 = bounds
    cell = max(PATCH_CELL_M, math.sqrt(max(x1 - x0, 1e-6) * max(y1 - y0, 1e-6) / PATCH_MOST_CELLS))
    nx, ny = max(1, math.ceil((x1 - x0) / cell)), max(1, math.ceil((y1 - y0) / cell))
    filled = set()
    for a, b, c, d in boxes:
        i0, i1 = int((a - x0) / cell + 0.25), int(math.ceil((c - x0) / cell - 0.25))
        j0, j1 = int((b - y0) / cell + 0.25), int(math.ceil((d - y0) / cell - 0.25))
        for i in range(max(0, i0), min(nx, max(i1, i0 + 1))):
            for j in range(max(0, j0), min(ny, max(j1, j0 + 1))):
                filled.add((i, j))
    return filled, cell


def largest_patch(boxes, bounds) -> float:
    """The area (m²) of the largest piece of surface that faces' boxes from above (x0, y0, x1, y1) make together
    (touching cells of a grid over `bounds` joined)."""
    filled, cell = covered(boxes, bounds)
    best, seen = 0, set()
    for start in filled:
        if start in seen:
            continue
        seen.add(start)
        stack, n = [start], 0
        while stack:
            i, j = stack.pop()
            n += 1
            for q in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if q in filled and q not in seen:
                    seen.add(q)
                    stack.append(q)
        best = max(best, n)
    return best * cell * cell


def _switch_word(name: str) -> tuple[str, str] | None:
    """A screen's name as (its name without the word, "on" or "off") when it is one of a pair a place keeps for a
    screen switched on and off (screen2_on, screen2_off), else None."""
    words = re.split(r"[_.\-\s]+", name.lower())
    state = next((w for w in ("on", "off") if w in words), None)
    if state is None or not any(re.sub(r"\d+", "", w) in SCREEN_WORDS for w in words):
        return None
    return " ".join(w for w in words if w != state), state


def switch_screens(objects, on: bool) -> list[str]:
    """A place's screens kept as a pair (one on, one off: the same face twice) shown on when the shot brings someone
    in over a screen (`on`: plan.screens_on), off otherwise; a screen with no twin stays as its file has it. Returns
    the names shown. (r34: "the call goes on over three panels, the screen ベタ in two of them; the rough draws the
    director in it", 3831・3842: the living room's file shows its screen off.)"""
    pairs: dict[str, dict[str, object]] = {}
    for o in objects:
        if o.type == "MESH" and (said := _switch_word(o.name)) is not None:
            pairs.setdefault(said[0], {})[said[1]] = o
    shown = []
    for pair in pairs.values():
        if len(pair) == 2:
            pair["on"].hide_render, pair["off"].hide_render = not on, on
            shown.append(pair["on" if on else "off"].name)
    return shown


def add_place(place: dict, detail: bool = False, indoor: bool = False):
    """The place's collection from its .blend (appended, so the scene is whole on its own), without its cameras, its
    lights (the development lights the scene) and the mannequins left in it; what the author moves is moved, what
    the author hides is left out. Each mesh's materials get a library material by their names (materials.py)."""
    path = Path(place["file"])
    wanted = place.get("collection") or place["name"]
    with bpy.data.libraries.load(str(path), link=False) as (src, dst):
        if wanted in src.collections:
            dst.collections = [wanted]
        else:
            dst.objects = list(src.objects)
    coll = collection("place")
    band_collection("near").children.link(coll)
    bpy.context.scene.collection.children.unlink(coll)
    for c in getattr(dst, "collections", []) or []:
        if c is not None:
            coll.children.link(c)
    for o in getattr(dst, "objects", []) or []:
        if o is not None:
            coll.objects.link(o)
    hide = place.get("hide") or []
    for o in list(coll.all_objects):
        if o.type in ("CAMERA", "LIGHT") or _is_dummy(o.name) or _hidden(o.name, hide):
            for c in list(o.users_collection):
                c.objects.unlink(o)
    by_name = {o.name: o for o in coll.all_objects}
    for move in place.get("moves") or []:
        o = by_name.get(move["object"])
        if o is None:
            continue
        if move.get("positionM"):
            o.location = Vector(move["positionM"])
        if move.get("turnDeg") is not None:
            o.rotation_euler.z = math.radians(move["turnDeg"])
        if move.get("show"):
            for shown in (o, *o.children_recursive):
                shown.hide_render = False
    switch_screens(coll.all_objects, bool(place.get("screensOn")))
    # What the .blend leaves out of its renders (a van switched off for some takes) is not part of the place, unless
    # the author shows it (moves[].show): else it would cast shadows in the check that the picture does not show.
    # (Kept aside, out of the scene: a glass wall the file hides is still a wall no one walks through, for the
    # checks of where the rough's people stand: blender/locate.py hidden_tree.)
    coll["nb_hidden"] = [o.name for o in coll.all_objects if o.hide_render and o.type == "MESH"]
    for o in list(coll.all_objects):
        if o.hide_render:
            for c in list(o.users_collection):
                c.objects.unlink(o)
    if place.get("plants") and detail:
        # (In a development.) The place's balls of leaves and its trees' trunks: the kit's plants in their stead (blender/plants.py).
        from .plants import replace_plants

        cam = bpy.context.scene.camera
        done = replace_plants(coll, place["plants"], tuple(cam.matrix_world.translation) if cam else None)
        coll["nb_kit_plants"] = json.dumps(done, ensure_ascii=False)
    if (place.get("furnish") or place.get("furnishAuto")) and detail:
        # (In a development.) Its boxes of furniture: the kit's models where its note says, or (no word on them)
        # where the tool tells them by their size (blender/furnish.py).
        from .furnish import auto_entries, furnish

        entries = place.get("furnish") or auto_entries(coll, place["furnishAuto"])
        coll["nb_furnish"] = json.dumps(furnish(coll, entries), ensure_ascii=False)
    if place.get("props") and detail:
        # (In a development.) Its desks' tops: the kit's small things of use on them (blender/props.py).
        from .props import dress_desks

        cam = bpy.context.scene.camera
        done = dress_desks(coll, place["props"], tuple(cam.matrix_world.translation) if cam else None, (place.get("name") or "",))
        coll["nb_kit_props"] = json.dumps(done, ensure_ascii=False)
    if detail and indoor:
        # (In a development, seen from inside.) Its room walls: a notice board, pictures, a clock, the skirting
        # (blender/walldress.py; r14: "nothing at a person's reach on the walls").
        from .walldress import dress_walls

        cam = bpy.context.scene.camera
        dress_walls(coll, tuple(cam.matrix_world.translation) if cam else None, (place.get("name") or "",))
    meshes = [o for o in coll.all_objects if o.type == "MESH"]
    lowest = min((min((o.matrix_world @ Vector(c)).z for c in o.bound_box) for o in meshes), default=0.0)
    for o in meshes:
        if o.get("nb_kit_plant"):
            continue
        slots = [s.material for s in o.material_slots] or [None]
        # The object's own name and its material's first, then its collections' (H_plants, 植栽…) as a fallback; a
        # paint the modeller made very dark is ベタ whatever its name (a black van's body).
        groups = [c.name for c in o.users_collection]
        guessed = []
        painted = []
        for mat in slots:
            n = mat.name if mat else ""
            g = guess_part(o.name, n)
            if g == DEFAULT:
                g = guess_part(o.name, n, *groups)
            if mat is not None and g not in ("ガラス",) and _brightness(mat) < DARK_PAINT:
                g = "黒い塗装"
            guessed.append(g)
            # A slot no word tells the material of keeps the modeller's grey as its tone (r4: "the blackboard, the
            # lockers and the desks' sides all one 30 % tone": a classroom's board painted 0.32 came out a wall).
            painted.append(painted_tone(_brightness(mat, linear=True)) if mat is not None and g == DEFAULT else -1.0)
        # A large flat surface (a lot's ground, a terrace) is a ground: its lawn, soil, paving and road keep tones
        # of their own (GROUND_AS), the rest of it stays white, its shadows toned.
        if _flat_and_large(o, lowest):
            # …and a lawn's and soil's texture is drawn on it (groundmarks.py): each face's kind is kept.
            mark_ground_kinds(o, guessed)
            guessed = [GROUND_AS.get(g) or (g if g in KEEP_ON_FLAT else FLAT) for g in guessed]
            o["nb_ground"] = True
            mark_material_borders(o)
        o["nb_place_materials"] = guessed
        o["nb_place_painted"] = painted
        if any(g == "黒い塗装" for g in guessed):
            mark_sharp(o)
        leafy = [g in FOLIAGE for g in guessed]
        # A natural thing (a tree, a hedge: leaves on it, or its name says so), told by its shade (lines.py); a lawn
        # is a ground.
        if (any(leafy) or any(w in o.name.lower() for w in NATURAL_WORDS)) and not o.get("nb_ground"):
            o["nb_natural"] = True
            # …but not a pot it stands in (a slot whose own name says a made material).
            o["nb_natural_slots"] = natural_parts([m.name if m else "" for m in slots])
            leafy_faces = [leafy[min(poly.material_index, len(leafy) - 1)] for poly in o.data.polygons]
            if any(leafy_faces):
                # Clumps of leaves over its leaves (a pot stays as it is).
                leafy_clumps(o, sum(ord(c) for c in o.name), leafy_faces, leafy.index(True))
                mark_leaves(o, [leafy[min(poly.material_index, len(leafy) - 1)] for poly in o.data.polygons])
        # Too fine for the pen: the whole object if its name says so, else the slots whose material's name does (a
        # roof kit's solar slot, not its parapet).
        whole = any(w in o.name.lower() for w in FINE_WORDS)
        leafy = [f or whole or (m is not None and any(w in m.name.lower() for w in FINE_WORDS)) for f, m in zip(leafy, slots)]
        mark_cells(o, slots)
        if any(leafy):
            mark_foliage(o, [leafy[min(poly.material_index, len(leafy) - 1)] for poly in o.data.polygons])
    return coll


def build(plan: dict) -> dict:
    """The whole scene for a plan. Returns the objects to measure: {"objects": {id: [objs]}, "figures": {...}, "edges": [objs]}."""
    reset()
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    set_camera(plan)
    world = bpy.data.worlds.new(PREFIX + "world")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (1, 1, 1, 1)
    scene.world = world
    measured = {"objects": {}, "figures": {}, "gauges": {}, "edges": [], "room": [], "place": [], "world": world, "panorama": None}
    for band in BANDS:
        band_collection(band)
    if plan.get("ground"):
        measured["edges"].append(add_ground(plan["ground"]))
    if plan.get("place"):
        setting = ((plan.get("develop") or {}).get("lighting") or {}).get("setting")
        coll = add_place(plan["place"], detail=bool(plan.get("detail")), indoor=setting == "indoor")
        measured["place"] = [o for o in coll.all_objects if o.type == "MESH"]
        measured["edges"] += measured["place"]
    if plan.get("room"):
        room = add_room(plan["room"])
        measured["room"] = [room]
        measured["edges"].append(room)
    for ref in plan.get("references", []):
        posts = band_collection("near")
        measured["edges"].append(add_box(PREFIX + ref["id"], ref["centreM"], ref["sizeM"], "X", posts, tone_material("proxy")))
    for obj in plan.get("objects", []):
        p = obj["placed"]
        band = obj.get("band", "near")
        material = tone_material(f"proxy_{band}", lift=TONE_LIFT[band])
        if plan.get("detail") and obj.get("asset"):
            parts = add_thing(obj, plan["camera"]["positionM"], band_collection(band))
            if parts:
                for part in parts:
                    part["nb_band"] = band
                    if not part.data.materials:
                        part.data.materials.append(material)
                measured["objects"][obj["id"]] = parts
                continue
        if plan.get("detail") and obj.get("parts"):
            parts = add_shape(obj, plan["camera"]["positionM"], band_collection(band), material)
            for part in parts:
                part["nb_band"] = band
            # A shape fills its box, but a roof or a crown leaves the box's corners empty: its range is measured by
            # the box it was made in (not drawn), the box as the Blockout had it.
            measured["objects"][obj["id"]] = parts
            measured["gauges"][obj["id"]] = {"centreM": list(p["centreM"]), "sizeM": list(p["sizeM"]), "along": p["along"]}
            measured["edges"] += parts
            continue
        box = add_box(PREFIX + "obj_" + obj["id"], p["centreM"], p["sizeM"], p["along"], band_collection(band), material)
        box["nb_label"] = obj["label"]
        box["nb_band"] = band
        measured["objects"][obj["id"]] = [box]
        measured["edges"].append(box)
    for fig in plan.get("figures", []):
        p = fig["placed"]
        band = fig.get("band", "near")
        material = tone_material(f"figure_{band}", base=-0.15, lift=TONE_LIFT[band])
        man = add_figure(PREFIX + "fig_" + fig["id"], p["centreM"], p["sizeM"][2], band_collection(band), material)
        measured["figures"][fig["id"]] = [man]
    if plan.get("far"):
        measured["panorama"] = add_far(plan["far"])["panorama"]
    if plan.get("detail") and measured.get("place"):
        # A place's own road: its white lines and its gutters.
        bpy.context.view_layer.update()
        side = add_roadside(measured["place"])
        if side is not None:
            measured["surroundings"] = [side]
    around = plan.get("surroundings")
    if around and around.get("kind") == "town":
        # A town round the place, beyond what the place holds (so it hides none of it).
        bpy.context.view_layer.update()
        town_meshes, measured["around"] = add_surroundings(
            around,
            standing_points(measured["place"]),
            plan["camera"]["positionM"],
            ground_rects(measured["place"]),
            ground_level(measured["place"]),
            ground_height(measured["place"]),
            hair=hair_width(plan),
        )
        measured["surroundings"] = [*(measured.get("surroundings") or []), *town_meshes]
    indoor = (plan.get("develop") or {}).get("lighting", {}).get("setting") == "indoor"
    # (A room with far layers out of its windows stands on that ground too: under its town's skyline the paper's
    # white read as a void below the horizon, T18.)
    if plan.get("detail") and measured["place"] and (not indoor or plan.get("far")):
        # The ground on to the horizon beyond the place and its town, with the far band (r12: "a white band 12 mm
        # high between the ground's end and the sky", three panels, the place's lot ending 50–450 m off).
        bpy.context.view_layer.update()
        add_far_ground(ground_level(measured["place"]) - FAR_GROUND_UNDER_M)
    bpy.context.view_layer.update()
    return measured

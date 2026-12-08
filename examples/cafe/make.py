# SPDX-License-Identifier: GPL-3.0-or-later
"""A place made here and a name of two panels in it: a café on a street, to look at what the tool draws somewhere it
was not tuned on (docs/requirements.md NBW4: a place kept aside; do not fit the tool's numbers to this one).

    python examples/cafe/make.py <folder>

writes <folder>/指示.json (the same as the one beside this file), <folder>/素材/素材.json and
<folder>/素材/喫茶店/喫茶店.blend (needs Blender's bpy). The place is boxes and balls in a few meshes, their materials
named in English, as a place made quickly by a script is. X is east, Y north, Z up (m); the café's room is
x 0..8 / y 0..6 under a ceiling at 3 m, its front (windows and the door) to the south, a counter along the north wall,
a doorway in the east wall to a kitchen that was not made; in the garden to the east and the north-west, three trees
(a trunk and balls of leaves), a hedge along the street. The street runs east–west at y −9..−3.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

PLACE = "喫茶店"
PAPER_MM = [297, 420]
#: The panels: id, label, frame box (mm), what the name says, where the camera stands and what it looks at (m), lens.
PANELS = [
    {
        "id": "panel1",
        "label": "p1 コマ1",
        "order": 1,
        "boxMm": [58.5, 60.0, 238.5, 160.0],
        "brief": "喫茶店の中",
        "eye": [0.9, 0.7, 1.35],
        "target": [6.0, 4.6, 1.2],
        "lensMm": 28.0,
    },
    {
        "id": "panel2",
        "label": "p1 コマ2",
        "order": 2,
        "boxMm": [58.5, 200.0, 238.5, 320.0],
        "brief": "通りの向かいの上から見た喫茶店",
        "eye": [16.0, -16.0, 11.0],
        "target": [4.0, 3.0, 1.5],
        "lensMm": 35.0,
    },
]
DPI = 300
SENSOR_MM = 36.0
AXES = {0: "+X", 90: "+Y", 180: "-X", 270: "-Y"}
#: The garden's height: a step below the room's floor (z 0).
GARDEN = -0.1


def ruler(panel: dict) -> tuple[dict, list[str]]:
    """The ruler an author would draw for this camera (page mm) and which of the place's axes its first two points
    are: a level camera has two points on the eye level and upright uprights (the lens shifted to the target), a
    camera more than 10° down has a third below."""
    x0, y0, x1, y1 = panel["boxMm"]
    wide, high = x1 - x0, y1 - y0
    focal = panel["lensMm"] * max(wide, high) / SENSOR_MM  # page mm
    cx, cy = x0 + wide / 2, y0 + high / 2
    eye, target = panel["eye"], panel["target"]
    dx, dy = target[0] - eye[0], target[1] - eye[1]
    heading = math.degrees(math.atan2(dy, dx))
    pitch = math.atan2(eye[2] - target[2], math.hypot(dx, dy))
    first = next(a for a in AXES if 0.0 <= (heading - a) % 360.0 < 90.0)
    off = math.radians((heading - first) % 360.0)
    tilted = math.degrees(pitch) > 10.0
    row = cy - focal * math.tan(pitch)
    spread = math.cos(pitch) if tilted else 1.0
    points = [[cx + focal * math.tan(off) / spread, row], [cx - focal / math.tan(off) / spread, row]]
    if tilted:
        points.append([cx, cy + focal / math.tan(pitch)])
    made = {
        "points": len(points),
        "horizonMm": [[x0, round(row, 2)], [x1, round(row, 2)]],
        "vanishingMm": [[round(v, 2) for v in p] for p in points],
    }
    return made, [AXES[first], AXES[(first + 90) % 360]]


def name() -> dict:
    """The instruction (指示.json), as name-studio writes one: frames, rulers, where the camera stands, the place."""
    shots = []
    for panel in PANELS:
        x0, y0, x1, y1 = panel["boxMm"]
        made, axes = ruler(panel)
        shots.append(
            {
                "id": panel["id"],
                "label": panel["label"],
                "page": 1,
                "order": panel["order"],
                "stage": "blockout",
                "frame": {"boxMm": panel["boxMm"], "dpi": DPI, "shapeMm": [[x1, y0], [x1, y1], [x0, y1], [x0, y0]]},
                "intent": {"brief": panel["brief"]},
                "ruler": made,
                "camera": {"positionM": panel["eye"]},
                "rough": {"people": []},
                "place": {"asset": PLACE, "axes": axes},
            }
        )
    return {
        "$schema": "../../schema/v1/instruction.schema.json",
        "format": "name-blockout/instruction",
        "formatVersion": 1,
        "createdBy": {"app": "hand", "version": "0"},
        "request": {"id": "example-cafe", "note": "例: 作った場所（喫茶店）の中と、通りの向かいの上から"},
        "work": {"title": "例", "paperMm": PAPER_MM, "binding": "right"},
        "folders": {"assets": "素材"},
        "shots": shots,
    }


ASSETS = {
    "assets": [
        {
            "name": PLACE,
            "kind": "place",
            "file": f"{PLACE}/{PLACE}.blend",
            "collection": PLACE,
            "license": "own",
            "note": "通りに面した平屋の喫茶店。座標 X=東・Y=北・Z=上(m)。店内 x 0..8 / y 0..6・天井 3 m。南が窓と入口、北の壁ぞいにカウンター、東の壁に厨房への戸口（厨房は作っていない）。前の通りは y -9..-3",
            "surroundings": {"kind": "town", "street": {"axis": "X", "atM": -6.0, "widthM": 6.0}},
        }
    ]
}


class Mesh:
    """Boxes, slabs and balls gathered into one mesh, each face with its material."""

    def __init__(self, name: str):
        self.name, self.verts, self.faces, self.mats, self.names = name, [], [], [], []

    def _mat(self, material: str) -> int:
        if material not in self.names:
            self.names.append(material)
        return self.names.index(material)

    def box(self, lo, hi, material: str) -> None:
        k, m = len(self.verts), self._mat(material)
        self.verts += [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        for face in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
            self.faces.append(tuple(k + i for i in face))
            self.mats.append(m)

    def slab(self, lo, hi, z: float, material: str) -> None:
        k = len(self.verts)
        self.verts += [(lo[0], lo[1], z), (hi[0], lo[1], z), (hi[0], hi[1], z), (lo[0], hi[1], z)]
        self.faces.append((k, k + 1, k + 2, k + 3))
        self.mats.append(self._mat(material))

    def ball(self, centre, radius: float, material: str, around: int = 12, rings: int = 6) -> None:
        k, m = len(self.verts), self._mat(material)
        self.verts.append((centre[0], centre[1], centre[2] - radius))
        for r in range(1, rings):
            lat = -math.pi / 2 + math.pi * r / rings
            for a in range(around):
                lon = 2 * math.pi * a / around
                self.verts.append(
                    (
                        centre[0] + radius * math.cos(lat) * math.cos(lon),
                        centre[1] + radius * math.cos(lat) * math.sin(lon),
                        centre[2] + radius * math.sin(lat),
                    )
                )
        top = len(self.verts)
        self.verts.append((centre[0], centre[1], centre[2] + radius))
        for a in range(around):
            b = (a + 1) % around
            self.faces.append((k, k + 1 + b, k + 1 + a))
            self.faces.append((top, top - around + a, top - around + b))
            self.mats += [m, m]
            for r in range(rings - 2):
                row, above = k + 1 + r * around, k + 1 + (r + 1) * around
                self.faces.append((row + a, row + b, above + b, above + a))
                self.mats.append(m)

    def post(self, at, radius: float, lo: float, hi: float, material: str, around: int = 8) -> None:
        k, m = len(self.verts), self._mat(material)
        for z in (lo, hi):
            self.verts += [
                (at[0] + radius * math.cos(2 * math.pi * a / around), at[1] + radius * math.sin(2 * math.pi * a / around), z)
                for a in range(around)
            ]
        for a in range(around):
            b = (a + 1) % around
            self.faces.append((k + a, k + b, k + around + b, k + around + a))
            self.mats.append(m)
        self.faces += [tuple(k + around - 1 - a for a in range(around)), tuple(k + around + a for a in range(around))]
        self.mats += [m, m]


def _shell() -> Mesh:
    s = Mesh("cafe_shell")
    t, high, low = 0.15, 3.0, GARDEN
    s.box((0, 0, low), (8, 6, 0.0), "floor")
    s.box((0, 0, high), (8, 6, high + 0.1), "ceiling")
    s.box((-t, 0, low), (0, 6, high), "plaster")  # west
    s.box((-t, 6, low), (8 + t, 6 + t, high), "plaster")  # north
    # East: a doorway (y 4.3..5.2, 2.0 m high) to the kitchen.
    s.box((8, 0, low), (8 + t, 4.3, high), "plaster")
    s.box((8, 5.2, low), (8 + t, 6, high), "plaster")
    s.box((8, 4.3, 2.0), (8 + t, 5.2, high), "plaster")
    # South: a wide window, the door, a window; a sill under the windows.
    for x0, x1 in ((-t, 0.6), (3.6, 4.4), (5.4, 6.0), (7.4, 8 + t)):
        s.box((x0, -t, low), (x1, 0, high), "plaster")
    for x0, x1 in ((0.6, 3.6), (6.0, 7.4)):
        s.box((x0, -t, low), (x1, 0, 0.8), "plaster")
        s.box((x0, -t, 2.4), (x1, 0, high), "plaster")
        s.box((x0, -0.09, 0.8), (x1, -0.06, 2.4), "glass")
        s.box((x0, -t - 0.05, 0.76), (x1, 0.05, 0.8), "wood")
        for x in (x0, (x0 + x1) / 2 - 0.02, x1 - 0.04):
            s.box((x, -0.11, 0.8), (x + 0.04, -0.04, 2.4), "wood")
    s.box((4.4, -t, 2.1), (5.4, 0, high), "plaster")
    # A flat roof with a parapet, an awning over the front, a sign over the door.
    s.box((-t, -t, high + 0.1), (8 + t, 6 + t, high + 0.25), "concrete")
    for lo, hi in (((-t, -t), (8 + t, 0)), ((-t, 6), (8 + t, 6 + t)), ((-t, 0), (0, 6)), ((8, 0), (8 + t, 6))):
        s.box((lo[0], lo[1], high + 0.25), (hi[0], hi[1], high + 0.6), "concrete")
    s.box((0.3, -1.2, 2.5), (7.7, -t, 2.56), "fabric")
    s.box((3.4, -t - 0.08, 2.65), (6.4, -t, 3.25), "wood")
    return s


def _door() -> Mesh:
    d = Mesh("front_door")
    d.box((4.4, -0.1, 0), (5.4, -0.05, 2.1), "wood")
    d.box((4.55, -0.11, 0.9), (5.25, -0.04, 1.9), "glass")
    d.box((5.28, -0.16, 1.0), (5.32, -0.1, 1.15), "metal")
    return d


def _chair(f: Mesh, at, back: tuple[int, int]) -> None:
    """A chair's seat, four legs and a back on the side `back` (a unit step in x or y)."""
    x, y = at
    f.box((x - 0.21, y - 0.21, 0.41), (x + 0.21, y + 0.21, 0.45), "wood")
    for sx in (-1, 1):
        for sy in (-1, 1):
            f.box((x + sx * 0.19 - 0.02, y + sy * 0.19 - 0.02, 0), (x + sx * 0.19 + 0.02, y + sy * 0.19 + 0.02, 0.41), "wood")
    bx, by = back
    lo = (x + bx * 0.19 - (0.02 if bx else 0.21), y + by * 0.19 - (0.02 if by else 0.21), 0.45)
    hi = (x + bx * 0.19 + (0.02 if bx else 0.21), y + by * 0.19 + (0.02 if by else 0.21), 0.88)
    f.box(lo, hi, "wood")


def _furniture() -> Mesh:
    f = Mesh("cafe_furniture")
    # The counter along the north wall, its top, four stools before it, shelves and a menu board behind.
    f.box((1.0, 4.0, 0), (5.0, 4.55, 1.0), "wood")
    f.box((0.95, 3.9, 1.0), (5.05, 4.6, 1.05), "wood_light")
    for x in (1.6, 2.6, 3.6, 4.4):
        f.post((x, 3.55), 0.03, 0.02, 0.68, "metal")
        f.post((x, 3.55), 0.17, 0.68, 0.74, "fabric_dark")
        f.post((x, 3.55), 0.2, 0, 0.02, "metal")
    for z in (1.2, 1.6, 2.0):
        f.box((1.0, 5.7, z), (5.0, 6.0, z + 0.04), "wood")
    f.box((5.4, 5.96, 1.2), (7.0, 6.0, 2.1), "blackboard")
    # Three tables with two chairs each.
    for (x, y), turned in (((1.6, 1.6), False), ((3.7, 1.7), True), ((6.3, 2.2), False)):
        f.box((x - 0.35, y - 0.35, 0.7), (x + 0.35, y + 0.35, 0.74), "wood_light")
        f.post((x, y), 0.04, 0.03, 0.7, "metal")
        f.post((x, y), 0.22, 0, 0.03, "metal")
        if turned:
            _chair(f, (x, y - 0.62), (0, -1))
            _chair(f, (x, y + 0.62), (0, 1))
        else:
            _chair(f, (x - 0.62, y), (-1, 0))
            _chair(f, (x + 0.62, y), (1, 0))
    # A bench along the west wall.
    f.box((0.0, 2.9, 0), (0.55, 5.3, 0.42), "fabric")
    f.box((0.0, 2.9, 0.42), (0.12, 5.3, 0.9), "fabric")
    # Three lamps over the counter.
    for x in (1.8, 3.0, 4.2):
        f.box((x - 0.005, 4.245, 2.3), (x + 0.005, 4.255, 3.0), "metal")
        f.box((x - 0.12, 4.13, 2.1), (x + 0.12, 4.37, 2.3), "light")
    return f


def _plants() -> Mesh:
    p = Mesh("plants")
    for (x, y), high in (((11.0, 1.5), 5.6), ((11.8, 7.5), 6.4), ((-3.6, 8.2), 5.0)):
        p.post((x, y), 0.14, GARDEN, high * 0.45, "trunk")
        r = high * 0.24
        p.ball((x, y, high - r), r, "plant")
        p.ball((x + r * 0.7, y - r * 0.3, high - r * 1.6), r * 0.8, "plant")
        p.ball((x - r * 0.6, y + r * 0.5, high - r * 1.5), r * 0.85, "plant")
    # A hedge along the street east of the terrace, a pot plant by the door.
    for i in range(7):
        p.ball((9.6 + i * 0.6, -2.6, GARDEN + 0.45), 0.45, "plant")
    p.post((3.9, -0.6), 0.2, GARDEN + 0.02, 0.4, "concrete")
    p.ball((3.9, -0.6, 0.75), 0.35, "plant")
    return p


def _ground() -> Mesh:
    g = Mesh("site_ground")
    # (The garden lies a step below the room's floor: a lawn at the floor's own height would show through it.)
    g.slab((-6, -3), (14, 12), GARDEN, "grass")
    g.slab((-1, -3), (9, 0), GARDEN + 0.02, "pave")
    g.slab((-40, -9), (48, -3), GARDEN - 0.02, "asphalt")
    return g


def place(folder: Path) -> Path:
    """Makes the place's .blend and the 素材.json that lists it; returns the 素材 folder."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new(PLACE)
    bpy.context.scene.collection.children.link(coll)
    materials: dict = {}
    for made in (_shell(), _door(), _furniture(), _plants(), _ground()):
        mesh = bpy.data.meshes.new(made.name)
        mesh.from_pydata(made.verts, [], made.faces)
        for mat in made.names:
            mesh.materials.append(materials.setdefault(mat, bpy.data.materials.get(mat) or bpy.data.materials.new(mat)))
        for poly, m in zip(mesh.polygons, made.mats):
            poly.material_index = m
        mesh.update()
        coll.objects.link(bpy.data.objects.new(made.name, mesh))
    assets = folder / "素材"
    (assets / PLACE).mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(assets / PLACE / f"{PLACE}.blend"))
    (assets / "素材.json").write_text(json.dumps(ASSETS, ensure_ascii=False, indent=1), encoding="utf-8")
    return assets


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    folder = Path(argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    data = name()
    if folder.resolve() != Path(__file__).resolve().parent:  # beside this file the schema is two folders up
        data["$schema"] = "https://raw.githubusercontent.com/nanikasheila/name-blockout/main/schema/v1/instruction.schema.json"
    (folder / "指示.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    place(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

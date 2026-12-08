# SPDX-License-Identifier: GPL-3.0-or-later
"""A place's plants told apart from their parts, and the kit's plant that stands in for each.

A place made quickly gives its plants as balls of leaves: a tree is a trunk (a thin upright piece) with a few balls
over it, a bush a ball on the ground, a pot plant one or two balls over its pot. Here those pieces (each an island
of the place's mesh, measured as a box) are gathered into plants, and each plant gets the kit's model of its kind
(kit.py: "tree", "bush", "houseplant") that best fills its box without being made many times its size (BLOWN_UP); blender/plants.py sets the model down there in
place of the balls (and a tree's trunk), its leaves cut out of their cards.

Pure: boxes in, choices out (tests/test_plants.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .assets import fill

#: A piece this many times as tall as it is wide (and at least TRUNK_LEAST_M tall) is a trunk.
TRUNK_SLENDER = 3.0
TRUNK_LEAST_M = 1.0
#: A ball is a tree's when the trunk stands under it: within its footprint grown by this (m), its bottom this far
#: (m) above the trunk's foot.
TRUNK_REACH_M = 0.5
CROWN_ABOVE_M = 0.5
#: Two balls are one plant when this share of the smaller one's footprint is under the other (a pot plant's two).
SAME_PLANT_SHARE = 0.3
#: Balls joined into a box this many times as long as it is deep are a row of plants (a hedge made of balls), not one:
#: one model set in its middle left the rest of the row bare (2026-12-08: a café's hedge of seven balls, 4.5 m long,
#: became one bush 0.9 m across).
ROW_LONG = 2.0
#: Pieces flatter than this (height over width) or wider than WIDEST_M are no plant's leaves (a lawn, a hedge row
#: drawn as a slab is left as it is).
FLATTEST = 0.25
WIDEST_M = 12.0
#: A model may be stretched on one side up to this much beyond its even scale, to fill its plant's box.
STRETCH = 1.3
#: A plant farther than this (m) from the camera takes the model's lighter objects (objectsFar).
FAR_M = 30.0
#: A plant whose box, grown by this (m), holds the camera is taken out, not replaced: the camera is in it, and its
#: trunk and branches would cover the picture (r11: p14 コマ1's camera 0.1 m up in a tree, its trunks 70 % of it;
#: the place's balls of leaves had let it see under their crown).
CAMERA_CLEAR_M = 1.0
#: Words of a place's piece or collection that put its plants indoors: a houseplant favoured over a bush.
INDOOR_WORDS = ("indoor", "interior", "room", "室内", "屋内", "部屋")
#: …by this much in the choice.
KIND_FAVOUR = 1.25
#: A model made more than this many times its own size is a plant of another size: its leaves and twigs grow with
#: it (2026-12-08: a 2 m shrub stood in for a garden's 11–15 m trees at 5–8 times, each leaf a window's size and no
#: trunk to see; three readers could not tell the bottom 40 % of the picture was trees). Past it a model counts for
#: less in the choice, by how far past; what is still set down past it is told in the check (kitPlants.blownUp).
BLOWN_UP = 2.0
#: Of the models that fill a plant's box nearly as well as the best (this share of its fill), one is chosen by
#: where the plant stands: a row of trees is not one tree over and over.
NEAR_BEST = 0.8


@dataclass
class Piece:
    """An island of a place's mesh: its box (world, m) and whether its faces are leaves."""

    index: int
    lo: tuple[float, float, float]
    hi: tuple[float, float, float]
    leafy: bool

    @property
    def size(self) -> tuple[float, float, float]:
        return tuple(h - lo for lo, h in zip(self.lo, self.hi))  # type: ignore[return-value]

    @property
    def centre(self) -> tuple[float, float]:
        return ((self.lo[0] + self.hi[0]) / 2, (self.lo[1] + self.hi[1]) / 2)


@dataclass
class Plant:
    """Balls of leaves (and a trunk) that are one plant, its box, and its kind."""

    kind: str
    pieces: list[int] = field(default_factory=list)
    lo: tuple[float, float, float] = (0.0, 0.0, 0.0)
    hi: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def size(self) -> tuple[float, float, float]:
        return tuple(h - lo for lo, h in zip(self.lo, self.hi))  # type: ignore[return-value]

    @property
    def centre(self) -> tuple[float, float, float]:
        return ((self.lo[0] + self.hi[0]) / 2, (self.lo[1] + self.hi[1]) / 2, self.lo[2])


def is_trunk(p: Piece) -> bool:
    w, d, h = p.size
    return h >= TRUNK_LEAST_M and h >= TRUNK_SLENDER * max(w, d, 1e-6)


def is_ball(p: Piece) -> bool:
    w, d, h = p.size
    return p.leafy and not is_trunk(p) and max(w, d) <= WIDEST_M and h >= FLATTEST * max(w, d)


def _overlap(a: Piece, b: Piece) -> float:
    """The share of the smaller footprint under the other."""
    dx = min(a.hi[0], b.hi[0]) - max(a.lo[0], b.lo[0])
    dy = min(a.hi[1], b.hi[1]) - max(a.lo[1], b.lo[1])
    if dx <= 0 or dy <= 0:
        return 0.0
    small = min(a.size[0] * a.size[1], b.size[0] * b.size[1])
    return dx * dy / max(small, 1e-9)


def gather(pieces: list[Piece], indoor: bool = False) -> list[Plant]:
    """The plants the pieces make: each trunk with the balls over it (a tree), the other balls joined where they
    overlap (a bush, a pot plant). Pieces neither ball nor trunk (a pot, a planter) are no plant's."""
    trunks = [p for p in pieces if is_trunk(p)]
    balls = [p for p in pieces if is_ball(p)]
    crowns: dict[int, list[Piece]] = {t.index: [] for t in trunks}
    loose = []
    for b in balls:
        under = [
            t
            for t in trunks
            if b.lo[0] - TRUNK_REACH_M <= t.centre[0] <= b.hi[0] + TRUNK_REACH_M
            and b.lo[1] - TRUNK_REACH_M <= t.centre[1] <= b.hi[1] + TRUNK_REACH_M
            and b.lo[2] >= t.lo[2] + CROWN_ABOVE_M
        ]
        if under:
            t = min(under, key=lambda t: math.dist(t.centre, b.centre))
            crowns[t.index].append(b)
        else:
            loose.append(b)
    plants = []
    for t in trunks:
        if crowns[t.index]:
            plants.append(_plant("tree", [t, *crowns[t.index]]))
    # The loose balls: joined where they overlap (union-find).
    parent = list(range(len(loose)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(loose)):
        for j in range(i + 1, len(loose)):
            if _overlap(loose[i], loose[j]) >= SAME_PLANT_SHARE:
                parent[root(i)] = root(j)
    groups: dict[int, list[Piece]] = {}
    for i, b in enumerate(loose):
        groups.setdefault(root(i), []).append(b)
    for group in groups.values():
        plants += _row("houseplant" if indoor else "bush", group)
    return plants


def _row(kind: str, pieces: list[Piece]) -> list[Plant]:
    """The plants a group of joined balls makes: one, or where its box is ROW_LONG times as long as it is deep (a
    hedge of balls), one for each stretch as long as the row is deep, each with the balls whose middle is in it."""
    whole = _plant(kind, pieces)
    along = 0 if whole.size[0] >= whole.size[1] else 1
    long, deep = whole.size[along], whole.size[1 - along]
    if len(pieces) < 2 or long < ROW_LONG * max(deep, 1e-6):
        return [whole]
    count = max(2, round(long / deep))
    step = long / count
    row = []
    for k in range(count):
        lo, hi = list(whole.lo), list(whole.hi)
        lo[along], hi[along] = whole.lo[along] + k * step, whole.lo[along] + (k + 1) * step
        own = [p.index for p in pieces if min(int((p.centre[along] - whole.lo[along]) / step), count - 1) == k]
        row.append(Plant(kind=kind, pieces=own, lo=tuple(lo), hi=tuple(hi)))  # type: ignore[arg-type]
    return row


def _plant(kind: str, pieces: list[Piece]) -> Plant:
    lo = tuple(min(p.lo[i] for p in pieces) for i in range(3))
    hi = tuple(max(p.hi[i] for p in pieces) for i in range(3))
    return Plant(kind=kind, pieces=[p.index for p in pieces], lo=lo, hi=hi)  # type: ignore[arg-type]


@dataclass
class Choice:
    """The model for a plant: which, turned by quarter turns, scaled on each side."""

    model: dict
    quarter_turns: int
    scale: tuple[float, float, float]
    far: bool


def choose(plant: Plant, models: list[dict], camera_at=None) -> Choice | None:
    """The kit's model for `plant` (models: kit entries with kinds and sizeM): of its kind (a tree a tree; a bush or a
    houseplant either, its own kind favoured), the one whose shape best fills its box, turned a quarter where that
    fits better, one made more than BLOWN_UP times its size counting for less; among those nearly as good, one by where the plant stands."""
    kinds = {"tree": ("tree",), "bush": ("bush", "houseplant"), "houseplant": ("houseplant", "bush")}[plant.kind]
    box = plant.size
    scored = []
    for m in models:
        own = [k for k in m.get("kinds", []) if k in kinds]
        if not own or len(m.get("sizeM") or []) != 3:
            continue
        favour = KIND_FAVOUR if plant.kind in own else 1.0
        w, d, h = m["sizeM"]
        for turns, size in ((0, (w, d, h)), (1, (d, w, h))):
            even = min(b / max(v, 1e-6) for b, v in zip(box, size))
            scored.append((fill(size, box) * favour * min(1.0, BLOWN_UP / max(even, 1e-6)), turns, size, m))
    if not scored:
        return None
    best = max(s[0] for s in scored)
    good = sorted((s for s in scored if s[0] >= NEAR_BEST * best), key=lambda s: (-s[0], s[3]["name"], s[1]))
    seed = abs((round(plant.centre[0] * 10) * 73856093) ^ (round(plant.centre[1] * 10) * 19349663)) // 7
    _, turns, size, model = good[seed % len(good)]
    ratios = [b / max(m, 1e-6) for b, m in zip(box, size)]
    even = min(ratios)
    scale = tuple(min(r, even * STRETCH) for r in ratios)
    far = camera_at is not None and math.dist(camera_at[:2], plant.centre[:2]) > FAR_M
    # (A quarter turn more by where it stands, half a turn each: the same model is not seen from one side only.)
    return Choice(model=model, quarter_turns=turns + 2 * (seed // max(len(good), 1) % 2), scale=scale, far=far)  # type: ignore[arg-type]


def told(done: list[dict]) -> dict:
    """What a picture's check says of the kit's plants set down (blender/plants.replace_plants' records): how many,
    the most any was made of its own size, and those made more than BLOWN_UP times (model, kind, how many times,
    how tall the plant is, m; the most first, five at most and how many in all): the kit has no model of that
    size."""
    put = [d for d in done if d.get("model")]
    if not put:
        return {}
    blown = sorted((d for d in put if d.get("scale", 1.0) > BLOWN_UP), key=lambda d: (-d["scale"], d["model"]))
    out = {"set": len(put), "largestScale": max(d.get("scale", 1.0) for d in put)}
    if blown:
        out["blownUpCount"] = len(blown)
        out["blownUp"] = [
            {"model": d["model"], "kind": d["kind"], "scale": d["scale"], "tallM": round(d["boxM"][1][2] - d["boxM"][0][2], 1)}
            for d in blown[:5]
        ]
    return out


def in_the_way(plant: Plant, camera_at) -> bool:
    """Whether the camera stands in `plant` (within CAMERA_CLEAR_M of its box, below its top)."""
    if camera_at is None:
        return False
    x, y, z = camera_at
    return (
        plant.lo[0] - CAMERA_CLEAR_M <= x <= plant.hi[0] + CAMERA_CLEAR_M
        and plant.lo[1] - CAMERA_CLEAR_M <= y <= plant.hi[1] + CAMERA_CLEAR_M
        and z <= plant.hi[2]
    )


def indoor(names) -> bool:
    return any(w in (n or "").lower() for n in names for w in INDOOR_WORDS)

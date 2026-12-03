# SPDX-License-Identifier: GPL-3.0-or-later
"""The small things of use set on a place's desks and tables: books, a screen and its keyboard, a laptop, a lamp.

A place made quickly gives its desks bare (r11: "the director's desk two bare boards: no screen, papers or phone";
"the classroom's desks with nothing on them, in the morning: no sign anyone uses the room"). Here a desk's tops
(blender/props.py finds them: the faces looking up at a desk's height) each get a few of the kit's small things
(kit.py: kinds "prop_*"), chosen by the kind of room (an office, a classroom, a home) and by where the desk stands,
so that a row of desks is not one desk over and over; some are left bare.

Pure: tops in, placements out (tests/test_props.py).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: The kit's kinds of small things (kit.py), and how wide each is set down (m, its widest side on the ground).
PROP_WIDTH_M = {
    "prop_books": 0.26,
    "prop_laptop": 0.34,
    "prop_screen": 0.55,
    "prop_keyboard": 0.44,
    "prop_lamp": 0.18,
    "prop_plant": 0.16,
    "prop_box": 0.34,
}
#: What each is called (the top view, the lists).
LABELS = {
    "prop_books": "本",
    "prop_laptop": "ノートパソコン",
    "prop_screen": "パソコンの画面",
    "prop_keyboard": "キーボード",
    "prop_lamp": "電気スタンド",
    "prop_plant": "小さな鉢植え",
    "prop_box": "段ボール箱",
}
#: Where on a top each sits: (along its long side, toward its front: the side a person sits at), each −0.5…0.5 of
#: the top's length and depth, and whether it faces the front (a screen) or along (books on their side).
SPOT = {
    "prop_screen": (0.0, -0.25, True),
    "prop_keyboard": (0.0, 0.22, True),
    "prop_laptop": (0.18, 0.1, True),
    "prop_books": (-0.32, -0.2, False),
    "prop_lamp": (0.36, -0.28, True),
    "prop_plant": (0.36, -0.25, True),
    "prop_box": (-0.3, -0.15, False),
}
#: What a desk gets, by the kind of room, in turn by where the desk stands (an empty one: a desk left bare).
LAYOUTS = {
    "office": (("prop_screen", "prop_keyboard", "prop_books"), ("prop_laptop", "prop_books"), ("prop_screen", "prop_keyboard")),
    "school": (("prop_books",), (), ("prop_books",), ("prop_box",), ()),
    "home": (("prop_books",), ("prop_plant",), ("prop_lamp", "prop_books"), ()),
}
#: The words of a place (its name, its objects') that say its kind of room.
ROOM_WORDS = {
    "office": ("office", "局長", "社長", "事務", "オフィス", "本社", "執務", "nk_"),
    "school": ("school", "class", "教室", "学校", "cl_"),
}
#: A top this small (m, either side) or smaller takes nothing: a stool's, a shelf's board.
TOP_LEAST_M = 0.35
#: A top's own height over its desk's foot (m): a desk's or a table's, not a shelf's or a counter's top.
TOP_HEIGHT_M = (0.45, 1.1)
#: …with nothing over it this near (m): not a desk's shelf under its top (r12 試し: books set in a school desk's shelf).
TOP_CLEAR_M = 0.3


@dataclass
class Top:
    """A desk's top: its middle (world, m), how long along X and Y, its height, and which way its front faces
    (a unit vector on the ground: toward the chair, or the camera)."""

    centre: tuple[float, float, float]
    size: tuple[float, float]
    front: tuple[float, float]
    #: What stands on it already (the place's own boxes for a screen, papers): (x0, y0, x1, y1), m.
    taken: tuple = ()


@dataclass
class Placed:
    kind: str
    centre: tuple[float, float, float]
    turn_deg: float
    width: float


def room_kind(words) -> str:
    """office, school or home, by the place's words."""
    text = " ".join(w for w in words if w).lower()
    for kind, found in ROOM_WORDS.items():
        if any(w.lower() in text for w in found):
            return kind
    return "home"


def _turn_to(front: tuple[float, float]) -> float:
    """The turn (deg) that sets a thing's front (−Y) toward `front`."""
    return math.degrees(math.atan2(front[1], front[0])) + 90.0


def arrange(tops: list[Top], room: str, have) -> list[Placed]:
    """The small things on `tops`, for a room of the kind `room`, of the kinds the kit has (`have`)."""
    layouts = LAYOUTS.get(room) or LAYOUTS["home"]
    out = []
    for top in tops:
        long_x = top.size[0] >= top.size[1]
        length, depth = (top.size[0], top.size[1]) if long_x else (top.size[1], top.size[0])
        if depth < TOP_LEAST_M or length < TOP_LEAST_M:
            continue
        # (Which desk this is, by where it stands: the same desk the same in every panel.)
        k = int(abs(round(top.centre[0] * 7.0)) + abs(round(top.centre[1] * 13.0))) % len(layouts)
        fx, fy = top.front
        # The front along the top's short side (toward the person), the long side across it.
        if long_x:
            front = (0.0, 1.0 if fy >= 0 else -1.0)
            along = (1.0, 0.0)
        else:
            front = (1.0 if fx >= 0 else -1.0, 0.0)
            along = (0.0, 1.0)
        for kind in layouts[k]:
            if kind not in have:
                continue
            width = min(PROP_WIDTH_M[kind], length * 0.6)
            u, v, faces = SPOT[kind]
            # (Where the place's own things stand on it, the other end of the top; both taken, none.)
            for uu in (u, -u):
                x = top.centre[0] + along[0] * uu * length + front[0] * v * depth
                y = top.centre[1] + along[1] * uu * length + front[1] * v * depth
                if not any(_overlap((x, y), width / 2, r) for r in top.taken):
                    break
            else:
                continue
            turn = _turn_to(front) if faces else _turn_to(along)
            out.append(Placed(kind=kind, centre=(round(x, 3), round(y, 3), top.centre[2]), turn_deg=round(turn % 360.0, 1), width=width))
    return out


def _overlap(xy, half: float, rect) -> bool:
    x0, y0, x1, y1 = rect
    return xy[0] + half > x0 and xy[0] - half < x1 and xy[1] + half > y0 and xy[1] - half < y1


def own_tops(groups: list[tuple[tuple, tuple]]) -> list[tuple[tuple, tuple, list]]:
    """Of a desk's groups of faces looking up ((lo, hi) each, world m), its tops: each with what stands on it (a
    group wholly over it and higher: the place's own box for a screen); the groups standing on another left out."""
    out = []
    for i, (lo, hi) in enumerate(groups):
        on = False
        for j, (lo2, hi2) in enumerate(groups):
            if (
                j != i
                and lo[2] > hi2[2] + 0.01
                and lo2[0] - 0.02 <= lo[0]
                and hi[0] <= hi2[0] + 0.02
                and lo2[1] - 0.02 <= lo[1]
                and hi[1] <= hi2[1] + 0.02
            ):
                on = True
                break
        if on:
            continue
        taken = [
            (lo2[0], lo2[1], hi2[0], hi2[1])
            for j, (lo2, hi2) in enumerate(groups)
            if j != i
            and lo2[2] > hi[2] + 0.01
            and lo[0] - 0.02 <= lo2[0]
            and hi2[0] <= hi[0] + 0.02
            and lo[1] - 0.02 <= lo2[1]
            and hi2[1] <= hi[1] + 0.02
        ]
        out.append((lo, hi, taken))
    return out

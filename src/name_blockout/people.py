# SPDX-License-Identifier: GPL-3.0-or-later
"""人のための場所: the people of the name's rough, and room for them in the picture.

A background is drawn for the people in front of it. The name's rough says where they are (shot.rough: the
rough's strokes grouped where they touch, as name-studio finds the figures for the tails) and where they speak
(shot.balloons). A picture that puts a chair's back over a face, a sofa under a standing man's feet or a desk
through a standing girl is not a place people can be in, however right its perspective is.

So, from the rough's groups (in numbers only; Blender casts the rays, blender/people.py):

  - a group whose bottom is inside the panel (not cut by its lower edge) stands there: its feet are the middle of
    its bottom, on the floor the ray through them meets;
  - round those feet, a person's room (ROOM_M): the place's movable things in it (a chair, a desk, a sofa: small
    enough to be moved, the author's own things kept) are taken out of the picture, and said so;
  - a person's head (the top HEAD_SHARE of the group): what stands between the eye and the person over it (nearer
    than the feet by IN_FRONT_M) is reported, by how much of the head it covers;
  - the camera's spot (locate.py) is chosen with the feet in mind: on the floor, with room round them.
"""

from __future__ import annotations

from dataclasses import dataclass

#: A person's room round the feet (m, radius), and how tall (m) it reaches.
ROOM_M = 0.3
BODY_M = 1.6
#: A thing larger than this (m, its longest side across) is the place's structure (a wall, a floor, a counter):
#: not moved for a person.
MOVABLE_M = 2.6
#: A group this close to the panel's lower edge (share of the panel's height) has its feet cut off.
CUT_SHARE = 0.03
#: A group smaller than this (share of the panel's height) is no person (a cup, a hand's prop, a stray mark).
LEAST_SHARE = 0.18
#: A group wider than this (share of the panel's width) is the rough's whole picture (people and the background
#: sketched together), not one person: it is left out.
WIDE_SHARE = 0.5
#: The head: the top of a group, as a share of its height (at most HEAD_MOST of the panel's height).
HEAD_SHARE = 0.3
HEAD_MOST = 0.35
#: In front of a person: nearer than the feet by this (m).
IN_FRONT_M = 0.6
#: A head covered this much (share of its rays) by things in front is reported.
COVERED_SHARE = 0.25
#: Rays through a head, across × down.
HEAD_RAYS = (8, 6)


@dataclass
class Person:
    id: str
    box: tuple[float, float, float, float]  # px in the panel's picture (the shot's frame)
    feet: tuple[float, float] | None  # px; None when cut by the panel's lower edge
    head: tuple[float, float, float, float]  # px: the top of the group

    def head_points(self, across: int = HEAD_RAYS[0], down: int = HEAD_RAYS[1]) -> list[tuple[float, float]]:
        x0, y0, x1, y1 = self.head
        return [(x0 + (i + 0.5) / across * (x1 - x0), y0 + (j + 0.5) / down * (y1 - y0)) for j in range(down) for i in range(across)]


def _inside_share(a, b) -> float:
    """How much of box a is inside box b."""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))
    return w * h / area


def people_of(shot: dict, frame) -> list[Person]:
    """The people the rough shows in a shot's panel (frame: instruction.Frame), right to left as the rough gives them."""
    groups = (shot.get("rough") or {}).get("groupsMm") or []
    balloons = [frame.px_box([b["boxMm"][:2], b["boxMm"][2:]]) for b in shot.get("balloons") or [] if b.get("boxMm")]
    out = []
    for g in groups:
        a, b = frame.px((g[0], g[1])), frame.px((g[2], g[3]))
        x0, y0 = max(0.0, a[0]), max(0.0, a[1])
        x1, y1 = min(float(frame.width), b[0]), min(float(frame.height), b[1])
        if x1 - x0 < 1 or y1 - y0 < LEAST_SHARE * frame.height or x1 - x0 > WIDE_SHARE * frame.width:
            continue
        if any(_inside_share((x0, y0, x1, y1), q) > 0.6 for q in balloons):
            continue  # the words of a balloon written by hand
        cut = y1 >= frame.height * (1.0 - CUT_SHARE)
        head = (x0, y0, x1, y0 + min((y1 - y0) * HEAD_SHARE, frame.height * HEAD_MOST))
        out.append(Person(id=f"r{len(out) + 1}", box=(x0, y0, x1, y1), feet=None if cut else ((x0 + x1) / 2, y1), head=head))
    return out


def in_room(feet_xy, box_min, box_max, floor_z: float, room: float = ROOM_M, body: float = BODY_M) -> bool:
    """Whether a thing (its box, world m) stands in the room of a person whose feet are at feet_xy on floor_z."""
    dx = max(box_min[0] - feet_xy[0], 0.0, feet_xy[0] - box_max[0])
    dy = max(box_min[1] - feet_xy[1], 0.0, feet_xy[1] - box_max[1])
    if dx * dx + dy * dy > room * room:
        return False
    return box_max[2] > floor_z + 0.05 and box_min[2] < floor_z + body


def movable(box_min, box_max) -> bool:
    """A thing small enough to be moved out of a person's way (not a wall, a floor, a built-in counter)."""
    return max(box_max[0] - box_min[0], box_max[1] - box_min[1]) <= MOVABLE_M and box_max[2] - box_min[2] <= 2.0


def people_words(found: list[dict]) -> str:
    """The note for the take: what was moved for whom, and what stands in front of a head."""
    words = []
    for p in found:
        if p.get("moved"):
            words.append(
                f"ラフの人物 {p['id']} の立つ所（{p['feetM'][0]:.1f}, {p['feetM'][1]:.1f}）m から {'・'.join(p['moved'])} を外した"
            )
        if p.get("onThing"):
            words.append(f"ラフの人物 {p['id']} の足が {p['onThing']} の上にある")
        if p.get("headCovered", 0) >= COVERED_SHARE:
            words.append(f"ラフの人物 {p['id']} の顔の前に {'・'.join(p['inFront'])}（顔の {p['headCovered'] * 100:.0f}%）")
    return "。".join(words)

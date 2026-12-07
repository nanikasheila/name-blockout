# SPDX-License-Identifier: GPL-3.0-or-later
"""人のための場所: the people of the name's rough, and room for them in the picture.

A background is drawn for the people in front of it. The name's rough says where they are (shot.rough: the
rough's strokes grouped where they touch, as name-studio finds the figures for the tails) and where they speak
(shot.balloons). A picture that puts a chair's back over a face, a sofa under a standing man's feet or a desk
through a standing girl is not a place people can be in, however right its perspective is.

So, from the rough's groups (in numbers only; Blender casts the rays, blender/people.py):

  - a group whose bottom is inside the panel (not cut by its lower edge) stands there: its feet are the middle of
    its bottom, on the floor the ray through them meets where the group is a person's size (PERSON_M: the ray
    through its top, over the feet, is that high; a figure drawn 2.9 m off is not standing on a floor 6.5 m off, nor
    on the lawn outside the window 87 m off), and when no floor along the ray gives a person's size, that is said
    (the camera or the rough does not fit the place);
  - a group much wider than tall (ASPECT_MOST: a line of words written by hand), or a stroke's thin box (a
    line), is no person;
  - round those feet, a person's room (ROOM_M): the place's movable things in it (a chair, a desk, a sofa: small
    enough to be moved, the author's own things kept) are taken out of the picture, and said so;
  - a person's head (the top HEAD_SHARE of the group): what stands between the eye and the person over it (nearer
    than the feet by IN_FRONT_M) is reported, by how much of the head it covers;
  - the camera's spot (locate.py) is chosen with the feet in mind: on the floor, with room round them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: A person's room round the feet (m, radius), and how tall (m) it reaches.
ROOM_M = 0.3
BODY_M = 1.6
#: …a seated person's head this high (m: the same as locate.HEAD_TOP_M's), for where a seated figure with no feet
#: sits (cut_feet): taken for a standing one, a pupil at a desk came out nearer, over the desk before it ("the
#: circles of two seated pupils over the desk and the chair, 0.35 m apart", r34 3794, 3793, 3862).
SIT_BODY_M = 1.25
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
#: A person (standing or sitting, a child or a grown-up) is this tall (m), from the floor to the top of the head:
#: widely, for a manga draws people larger or smaller than life (the author, 2026-12-03: figure-size-is-expression).
PERSON_M = (0.6, 2.8)
#: A person cut by the panel's lower edge (no feet: a bust, a close-up) is near the eye: the movable things the
#: rays through its head and body meet this near (m) clutter it, before or behind it (r11: a chair's back and a box
#: where two close figures' heads and shoulders are drawn).
CUT_FIGURE_REACH_M = 4.0
#: A group this many times as wide as it is tall is a line of words, not a person; one under THIN_MOST as wide as
#: it is tall is a line.
ASPECT_MOST = 1.6
#: A group this share of it or more under a balloon is the balloon's (its words written by hand), and so is one
#: round most of a balloon and not much larger (its outline drawn round the typed words), not a person (r29: the
#: rough's lines grouped by how near they come, a balloon's outline a group of its own, taken as a person in six
#: panels).
BALLOON_SHARE = 0.3
BALLOON_ROUND = 0.7
BALLOON_ROUND_MOST = 3.0
THIN_MOST = 0.12
#: Groups in one row of writing overlap in height by this share of the smaller one's at least.
ROW_OVERLAP = 0.7
#: …and are about as tall (the smaller at least this share of the taller): letters of one hand.
ROW_ALIKE = 0.7
#: The head: the top of a group, as a share of its height (at most HEAD_MOST of the panel's height).
HEAD_SHARE = 0.3
HEAD_MOST = 0.35
#: In front of a person: nearer than the feet by this (m).
IN_FRONT_M = 0.6
#: A plant this far (m) behind a standing figure's feet, seen where its body is, goes too (a pot plant at its back
#: reads as part of it).
PLANT_BEHIND_M = 1.5
#: A head covered this much (share of its rays) by things in front is reported.
COVERED_SHARE = 0.25
#: Rays through a head, across × down; through a body.
HEAD_RAYS = (8, 6)
BODY_RAYS = (4, 12)
#: A body hidden this much (share of its rays) by things in front that the rough does not show is reported.
HIDDEN_SHARE = 0.4


@dataclass
class Person:
    id: str
    box: tuple[float, float, float, float]  # px in the panel's picture (the shot's frame)
    feet: tuple[float, float] | None  # px; None when cut by the panel's lower edge
    head: tuple[float, float, float, float]  # px: the top of the group
    sit: bool = False  # seated (the reader of the rough said so: `name-blockout people --sit`)

    def head_points(self, across: int = HEAD_RAYS[0], down: int = HEAD_RAYS[1]) -> list[tuple[float, float]]:
        x0, y0, x1, y1 = self.head
        return [(x0 + (i + 0.5) / across * (x1 - x0), y0 + (j + 0.5) / down * (y1 - y0)) for j in range(down) for i in range(across)]

    def body_points(self, across: int = BODY_RAYS[0], down: int = BODY_RAYS[1]) -> list[tuple[float, float]]:
        """Points over the middle half of the group's width, top to bottom (a figure's body, not the air by it)."""
        x0, y0, x1, y1 = self.box
        x0, x1 = x0 + (x1 - x0) / 4, x1 - (x1 - x0) / 4
        return [(x0 + (i + 0.5) / across * (x1 - x0), y0 + (j + 0.5) / down * (y1 - y0)) for j in range(down) for i in range(across)]


def _inside_share(a, b) -> float:
    """How much of box a is inside box b."""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))
    return w * h / area


def _balloon_s(group, balloon) -> bool:
    """Whether a group of the rough's lines is a balloon's: mostly under it, or round most of it and not much larger."""
    if _inside_share(group, balloon) > BALLOON_SHARE:
        return True
    area = (group[2] - group[0]) * (group[3] - group[1])
    size = max(1e-9, (balloon[2] - balloon[0]) * (balloon[3] - balloon[1]))
    return _inside_share(balloon, group) > BALLOON_ROUND and area < BALLOON_ROUND_MOST * size


def _same_row(a, b) -> bool:
    """Two groups (x0, y0, x1, y1) side by side in one line of writing: their heights overlap by most of the smaller
    one's, they are about as tall, and the gap between them is under the taller one's height."""
    ha, hb = a[3] - a[1], b[3] - b[1]
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    gap = max(a[0], b[0]) - min(a[2], b[2])
    alike = min(ha, hb) >= ROW_ALIKE * max(ha, hb)
    return alike and overlap >= ROW_OVERLAP * min(ha, hb) and gap <= max(ha, hb)


def writing(groups) -> set[int]:
    """The groups (indexes) that are words written by hand in the panel: a group as wide as a line of words
    (ASPECT_MOST), and the groups in a row with it (one letter of a word on its own is narrow enough to be a
    figure: r2, a note "ストラオバの…" written in the panel read as a person 6.3 m tall)."""
    words = {i for i, g in enumerate(groups) if g[2] - g[0] > ASPECT_MOST * (g[3] - g[1])}
    grown = True
    while grown:
        grown = False
        for i, g in enumerate(groups):
            if i not in words and any(_same_row(g, groups[j]) for j in words):
                words.add(i)
                grown = True
    return words


def given_people(shot: dict) -> list[dict] | None:
    """The people someone who read the rough gave (shot.rough.people, an answer: `name-blockout people`): each its box
    (boxMm, paper mm), whether its feet are drawn (feet: false when a desk, the panel's edge or anything hides
    them) and whether it sits (sit: true), or None when nobody did. An empty list: the rough has nobody in it."""
    given = (shot.get("rough") or {}).get("people")
    if given is None:
        return None
    return [p if isinstance(p, dict) else {"boxMm": list(p)} for p in given]


def _person(n: int, box, frame, feet: bool = True, sit: bool = False) -> Person | None:
    a, b = frame.px((box[0], box[1])), frame.px((box[2], box[3]))
    x0, y0 = max(0.0, min(a[0], b[0])), max(0.0, min(a[1], b[1]))
    x1, y1 = min(float(frame.width), max(a[0], b[0])), min(float(frame.height), max(a[1], b[1]))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    cut = not feet or y1 >= frame.height * (1.0 - CUT_SHARE)
    head = (x0, y0, x1, y0 + min((y1 - y0) * HEAD_SHARE, frame.height * HEAD_MOST))
    return Person(id=f"r{n}", box=(x0, y0, x1, y1), feet=None if cut else ((x0 + x1) / 2, y1), head=head, sit=sit)


def people_of(shot: dict, frame) -> list[Person]:
    """The people the rough shows in a shot's panel (frame: instruction.Frame), right to left as the rough gives them.

    The boxes someone who read the rough gave (given_people) when there are any; else the rough's groups of lines
    that look like a person (r29: in 14 panels of 21 the rough's lines touch, people, desks and the panel's border
    one group, and nobody was found)."""
    given = given_people(shot)
    if given is not None:
        out = []
        for p in given:
            if (person := _person(len(out) + 1, p["boxMm"], frame, p.get("feet", True), bool(p.get("sit")))) is not None:
                out.append(person)
        return out
    groups = (shot.get("rough") or {}).get("groupsMm") or []
    balloons = [frame.px_box([b["boxMm"][:2], b["boxMm"][2:]]) for b in shot.get("balloons") or [] if b.get("boxMm")]
    words = writing(groups)
    out = []
    for i, g in enumerate(groups):
        if i in words:
            continue
        a, b = frame.px((g[0], g[1])), frame.px((g[2], g[3]))
        x0, y0 = max(0.0, a[0]), max(0.0, a[1])
        x1, y1 = min(float(frame.width), b[0]), min(float(frame.height), b[1])
        if x1 - x0 < 1 or y1 - y0 < LEAST_SHARE * frame.height or x1 - x0 > WIDE_SHARE * frame.width:
            continue
        if x1 - x0 > ASPECT_MOST * (y1 - y0) or x1 - x0 < THIN_MOST * (y1 - y0):
            continue
        if any(_balloon_s((x0, y0, x1, y1), q) for q in balloons):
            continue  # the words of a balloon written by hand, or its outline drawn round the typed words
        cut = y1 >= frame.height * (1.0 - CUT_SHARE)
        head = (x0, y0, x1, y0 + min((y1 - y0) * HEAD_SHARE, frame.height * HEAD_MOST))
        out.append(Person(id=f"r{len(out) + 1}", box=(x0, y0, x1, y1), feet=None if cut else ((x0 + x1) / 2, y1), head=head))
    return out


def height_over(eye, feet, top_ray) -> float:
    """How tall (m) a figure whose feet are at `feet` (world, on a floor) is, by the ray from `eye` through its top
    (`top_ray`): the height of that ray right over the feet."""
    dx, dy = feet[0] - eye[0], feet[1] - eye[1]
    across = top_ray[0] * top_ray[0] + top_ray[1] * top_ray[1]
    if across < 1e-9:
        return float("inf")
    t = (dx * top_ray[0] + dy * top_ray[1]) / across
    return eye[2] + t * top_ray[2] - feet[2]


#: A figure cut by the panel's lower edge (no feet) is taken to stand where the ray through its top is this high
#: over the eye's floor (BODY_M: a standing person's head), for the top view only: where the rough puts it, to check
#: the camera and the things before it by (r25: "the rough's people are shown in the top view of 1 panel of 7", "a
#: figure cut at the waist placed 5–6.8 m off where its head says 1.5–2.5 m"). Not farther than this (m).
GUESS_MOST_M = 30.0


#: A movable thing of the place this near the eye (m) that fills this share of the panel or more is taken out, when
#: a rough is drawn: a sofa's back over a third of the picture is no thing the rough asked for (r26 3811: "a sofa
#: back fills 47-100 % across, 1-82 % down, not in the rough", a figure group that spans the panel; the camera 1.9 m
#: behind it).
NEAR_CLUTTER_M = 2.5
NEAR_CLUTTER_SHARE = 0.25
#: …counted on a grid of this many rays across and down the panel.
NEAR_CLUTTER_RAYS = 20


def head_cut(box, height: float) -> bool:
    """Whether a figure's box (x0, y0, x1, y1, px) meets the panel's top (within CUT_SHARE of its `height`): its top
    is the frame's, not the head's."""
    return box[1] <= CUT_SHARE * height


def cut_feet(eye, top_ray, floor_z: float, body: float = BODY_M):
    """Where (world x, y, z on the floor) a figure with no feet stands, if its top (the ray `top_ray` from `eye`) is
    `body` over the floor at `floor_z`; None when the ray never comes down to that height ahead (a head over the eye
    seen level or from below) or does so beyond GUESS_MOST_M."""
    if top_ray[2] >= -1e-6:
        return None
    t = (floor_z + body - eye[2]) / top_ray[2]
    across = (top_ray[0] ** 2 + top_ray[1] ** 2) ** 0.5
    if t <= 0.0 or t * across > GUESS_MOST_M:
        return None
    return (eye[0] + t * top_ray[0], eye[1] + t * top_ray[1], floor_z)


#: A low thing (its top under OWN_PLACE_TOP_M over the floor) within OWN_PLACE_M of where a figure with no feet is
#: guessed to stand (cut_feet) is its own place (the desk it sits at), not something before its face: it stays (r32
#: 3862: two desks and a chair taken from before a seated pupil, "a chair turned to the camera with no desk before
#: it", where the rough draws the pupil at a desk).
OWN_PLACE_M = 1.2
OWN_PLACE_TOP_M = 1.0


def own_place(box_min, box_max, guess) -> bool:
    """Whether a thing (its box, world m) is the place of a figure guessed to stand at `guess` (x, y, floor z)."""
    if guess is None:
        return False
    dx = max(box_min[0] - guess[0], 0.0, guess[0] - box_max[0])
    dy = max(box_min[1] - guess[1], 0.0, guess[1] - box_max[1])
    return dx * dx + dy * dy <= OWN_PLACE_M * OWN_PLACE_M and box_max[2] <= guess[2] + OWN_PLACE_TOP_M


def a_person(height: float) -> bool:
    return PERSON_M[0] <= height <= PERSON_M[1]


def in_room(feet_xy, box_min, box_max, floor_z: float, room: float = ROOM_M, body: float = BODY_M) -> bool:
    """Whether a thing (its box, world m) stands in the room of a person whose feet are at feet_xy on floor_z."""
    dx = max(box_min[0] - feet_xy[0], 0.0, feet_xy[0] - box_max[0])
    dy = max(box_min[1] - feet_xy[1], 0.0, feet_xy[1] - box_max[1])
    if dx * dx + dy * dy > room * room:
        return False
    return box_max[2] > floor_z + 0.05 and box_min[2] < floor_z + body


#: A seat (a chair, a stool): its footprint's sides between these (m), its top this far over the floor (a stool's
#: seat … a chair's back), standing on the floor. A figure seated with no feet seen is guessed on the seat nearest to
#: where its head says it is, as far as SEAT_REACH_M (r35 3794: "the seated figure 0.13 m from the desk's middle, on
#: the desk, not on a chair"; the top view showed it).
#: …and about square (its long side at most SEAT_ASPECT times its short one: a classroom's desk, 0.65 × 0.45 m and
#: 0.71 m high, is not a seat; its chair, 0.4 × 0.4 m with a back 0.8 m high, is).
SEAT_SIDE_M = (0.3, 0.75)
SEAT_TOP_M = (0.35, 1.15)
SEAT_ASPECT = 1.3
#: (As far as 2 m, the seat still where the figure is drawn: r36 3793 "a seated figure 0.3 m from the window wall,
#: the nearest chair 1.5 m away"; 3794 "the seated one put on a chair out of the picture, 0.15 m past its edge".)
SEAT_REACH_M = 2.0
#: A seat brought under a seated figure with none near (blender.people): kept this far off a wall or a sill (m),
#: probed this high over the floor (a seat's height).
SEAT_WALL_M = 0.05
SEAT_PROBE_M = 0.4


def seat_like(box_min, box_max, floor_z: float) -> bool:
    """Whether a thing (its box, world m) is a seat: a chair's or a stool's size, on the floor at floor_z."""
    sides = (box_max[0] - box_min[0], box_max[1] - box_min[1])
    return (
        all(SEAT_SIDE_M[0] <= v <= SEAT_SIDE_M[1] for v in sides)
        and max(sides) <= SEAT_ASPECT * min(sides)
        and SEAT_TOP_M[0] <= box_max[2] - floor_z <= SEAT_TOP_M[1]
        and abs(box_min[2] - floor_z) <= 0.1
    )


def nearest_seat(boxes, at, floor_z: float, reach: float = SEAT_REACH_M, taken=(), keep=None):
    """The middle (x, y, floor z) of the seat among `boxes` ((min, max), world m) nearest to `at` (x, y), within
    `reach`, not one of `taken` (middles a seated figure already has), and one `keep` (if given) keeps (where the
    figure is drawn); None if there is none."""
    best, best_d = None, reach
    for lo, hi in boxes:
        if not seat_like(lo, hi, floor_z):
            continue
        mid = ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, floor_z)
        if any(abs(mid[0] - t[0]) < 1e-3 and abs(mid[1] - t[1]) < 1e-3 for t in taken):
            continue
        if keep is not None and not keep(mid):
            continue
        d = math.hypot(mid[0] - at[0], mid[1] - at[1])
        if d <= best_d:
            best, best_d = mid, d
    return best


def movable(box_min, box_max) -> bool:
    """A thing small enough to be moved out of a person's way (not a wall, a floor, a built-in counter)."""
    return max(box_max[0] - box_min[0], box_max[1] - box_min[1]) <= MOVABLE_M and box_max[2] - box_min[2] <= 2.0


#: A thing whose bottom is this near a taken thing's top (m), its middle over it, rests on it and goes with it (r30:
#: "two desks missing, a bag floating at 0.65–0.9 m with nothing under it", 3862).
RESTING_M = 0.05


def rests_on(box_min, box_max, base_min, base_max) -> bool:
    """Whether a thing (its box) rests on a base (its box): its bottom at the base's top, its middle over it."""
    if abs(box_min[2] - base_max[2]) > RESTING_M:
        return False
    mx, my = (box_min[0] + box_max[0]) / 2, (box_min[1] + box_max[1]) / 2
    return base_min[0] <= mx <= base_max[0] and base_min[1] <= my <= base_max[1]


def people_words(found: list[dict]) -> str:
    """The note for the take: what was moved for whom, and what stands in front of a head."""
    words = []
    for p in found:
        if p.get("moved") and p.get("feetM"):
            words.append(
                f"ラフの人物 {p['id']} の立つ所（{p['feetM'][0]:.1f}, {p['feetM'][1]:.1f}）m から {'・'.join(p['moved'])} を外した"
            )
        elif p.get("moved"):
            words.append(f"ラフの人物 {p['id']} の頭のまわりから {'・'.join(p['moved'])} を外した")
        if p.get("heightM") is not None and not p.get("feetM"):
            words.append(
                f"ラフの人物 {p['id']} の大きさが場所と合わない（足元に見える床に立つと身長 {p['heightM']:.1f} m。カメラの高さか向き、またはラフの大きさを確かめる）"
            )
        if p.get("onThing"):
            words.append(f"ラフの人物 {p['id']} の足が {p['onThing']} の上にある")
        if p.get("headCovered", 0) >= COVERED_SHARE:
            words.append(f"ラフの人物 {p['id']} の顔の前に {'・'.join(p['inFront'])}（顔の {p['headCovered'] * 100:.0f}%）")
        elif p.get("bodyCovered", 0) >= HIDDEN_SHARE:
            words.append(f"ラフの人物 {p['id']} の体の {p['bodyCovered'] * 100:.0f}% が手前の {'・'.join(p['bodyInFront'])} に隠れる")
    return "。".join(words)


#: A pot under a plant: its top within this (m) of the plant's foot, below it by up to POT_DEEP_M, and its middle
#: within the plant's spread (and this much round it).
POT_TOP_M = 0.3
POT_DEEP_M = 0.15
POT_ROUND_M = 0.15
POT_TALL_M = 1.2


def pot_under(lo, hi, plant_lo, plant_hi) -> bool:
    """Whether a piece (its box `lo`–`hi`) is the pot a plant (its box) stands in: small, its top at the plant's
    foot, its middle under the plant."""
    if (
        hi[2] - lo[2] > POT_TALL_M
        or max(hi[0] - lo[0], hi[1] - lo[1]) > max(plant_hi[0] - plant_lo[0], plant_hi[1] - plant_lo[1]) + 2 * POT_ROUND_M
    ):
        return False
    if not plant_lo[2] - POT_DEEP_M <= hi[2] <= plant_lo[2] + POT_TOP_M:
        return False
    mx, my = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    return plant_lo[0] - POT_ROUND_M <= mx <= plant_hi[0] + POT_ROUND_M and plant_lo[1] - POT_ROUND_M <= my <= plant_hi[1] + POT_ROUND_M

# SPDX-License-Identifier: GPL-3.0-or-later
"""場所の中のカメラの位置: where in a place a panel's camera stands when nobody has said (camera.positionM).

The ruler gives the camera's turn (which way it looks, how far up or down, the lens) but not where it stands. A
place (a .blend) has room for it in many spots, most of them poor: in a wall, behind a sofa with its back a step
in front of the lens, on the far side of a fence looking at nothing. Without a spot the tool used to leave the
place out and draw bare boxes, and the author had no way to give one but metres typed by hand.

So the tool looks for a spot itself and says it is a guess (an assumption, by the tool; the author moves it on
the top view, `answer --set camera.positionM=…`). Over a grid of the place (coarse, then finer round the best):

  - the floor under the spot (the first surface facing up, from above, with headroom), the eye at the asked
    height above it (camera.heightM, else the usual height of a standing person's eye);
  - nothing within reach of the eye (no wall, no thing: the camera is somewhere a person could stand);
  - the panel's picture, ray by ray through a grid of it (the camera's own turn and lens), scored:
      the ground below the eye level filled with the place (people stand on it), not left to nothing;
      no wall or thing a step in front of the lens (a picture of one blank surface), nor one thing filling the
      picture a few metres off (a crown, a hedge: SCREEN_M, SCREEN_SHARE);
      the lower part of the picture on something one can stand on (the floor, the ground);
      depth: things at a few metres and some farther, not all at one distance;
      many of the place's things in view (a picture that says where it is).

Which world axis the first vanishing point runs along (place.axes) is chosen with it, the four ways, unless the
author gave one. The search is in numbers only; Blender casts the rays (blender/locate.py).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

from .camera import DEFAULT_HEIGHT_M, Camera

#: The four ways the first vanishing point's axis can run (place.axes[0]); the second axis follows (90° left).
FIRST_AXES = ("+X", "+Y", "-X", "-Y")
#: Rays through the picture: across × down (coarse search, then the finer check of the best spots).
COARSE_RAYS = (12, 8)
FINE_RAYS = (28, 20)
#: Grid of spots over the place, metres (at least; a large place gets a coarser one so the search stays bounded).
STEP_M = 0.75
MAX_SPOTS = 6000
#: The best spots of the coarse search looked at again, finer, and how far round each.
REFINE = 12
REFINE_STEP_M = 0.25
#: A spot must have this much room round the eye (m) and over the eye (m) to stand in.
CLEAR_M = 0.35
HEAD_M = 0.15
#: Within this the lens is "against" a surface (m); a little farther still blocks the picture.
BLOCK_M = 0.8
CLOSE_M = 1.6
#: One thing (not a floor) filling more than this share of the picture within SCREEN_M (m) is a screen in front of
#: the lens (a crown, a hedge, a cupboard's side), not a picture of the place.
SCREEN_M = 6.0
SCREEN_SHARE = 0.35
#: Rays that run farther than this (m) without meeting anything see nothing (beyond the place).
NOTHING_M = 400.0
#: Depth that reads well in a panel: things from here to here (m).
GOOD_NEAR_M, GOOD_FAR_M = 1.8, 25.0
#: A surface this far over the place's ground is a roof (or a roof's slab under an overhang), not a place to stand
#: (m). One storey: a place with rooms upstairs says where to stand (camera.positionM).
ROOF_ABOVE_M = 2.0
#: A surface facing up at least this much (its normal's z) is one to stand on.
STAND_NZ = 0.7


#: An author's spot no one could stand at is moved (blender/locate.repair_spot): within this (m) of it, each metre
#: moved costing this much of the spot's score.
REPAIR_M = 3.0
MOVE_COST = 0.3
#: Outside every room of the place with this share of the picture against a surface within CLOSE_M: the camera is
#: on the far side of a wall, looking through it (r3: p5 コマ3 drew the classroom's window frame across the picture).
THROUGH_WALL_CLOSE = 0.15
IN_WALL = "目の 0.35 m 以内に壁や物がある"
THROUGH_WALL = "部屋の外から壁ごしに見ている"
LEDGE = "目のすぐ下に段の上の面がある（段の下から、上の段を地面すれすれに見る）"
#: A floor round the eye (within LEDGE_REACH_M) whose top is less than LEDGE_UNDER_M under it: the eye is at the foot
#: of a step as high as itself, looking along the step's top (r11: two panels' eyes 1.5 m over the lower drive, 0.1 m
#: over the garden 0.3 m in front of them: "a camera 0.1 m off the ground").
LEDGE_REACH_M = 1.0
LEDGE_UNDER_M = 0.6
#: …and a top one could stand on: it goes on at its height (within LEDGE_LEVEL_M) this far (m) on three sides of
#: four (a step met near its edge ends on one side; a window's sill, the top of the wall under it end on two).
LEDGE_WIDE_M = 0.75
LEDGE_LEVEL_M = 0.05
ABOVE_CEILING = "目が天井（床板）より上にある"
#: The camera's feet stand over a thing (a table, a desk, a sofa's seat) when, down from the eye at its spot and
#: BODY_R_M round it, something is more than ON_THING_M over the floor it stands on (r20–r22: 3811 and 3802's
#: cameras over a round table and a desk, "the eye height measured from the top of the table", five groups).
#: (A kerb or a rug is lower: no thing to stand on.) The tool's own spots only: the author's (camera.positionM)
#: stands as given.
ON_THING_M = 0.25
BODY_R_M = 0.25
#: The eye is over a ceiling when the first surface under it, within EYE_OVER_SLAB_M, is the top of a slab at most
#: SLAB_M thick with a room's height (ROOM_UNDER_M) under it (r4: p17 コマ2's eye at 3.9 m over a 3.37 m ceiling).
#: It goes down to CEILING_CLEAR_M under the ceiling.
EYE_OVER_SLAB_M = 1.2
SLAB_M = 0.8
ROOM_UNDER_M = 2.0
CEILING_CLEAR_M = 0.2
ABOVE_HANGING = "目が梁・照明（天井から下がった物）より上にある"
#: Indoors (something over the eye), the eye is over the things hanging from a ceiling (beams, lamps, a loft's edge)
#: when, from HANG_FROM_M over its floor (over a standing person's head) at points within HANG_REACH_M of it, a ray
#: up meets a face looking down under the eye. It goes down to CEILING_CLEAR_M under the lowest (r11: two eyes the
#: rough's high angle set at 3.1 and 3.9 m in a living room with beams at 2.35 m: "the camera sees the tops of the
#: beams and the lamps' boxes, over the ceiling a person could not be").
HANG_FROM_M = 2.0
HANG_REACH_M = 3.0
#: An eye the tool lifts for the rough's people (figure_eye) stays this far under the ceiling and what hangs from
#: it: a person's head's room, not the ceiling's face (r31: eyes at 2.95 and 3.0 m under a 3.0 m ceiling).
FIGURE_HEADROOM_M = 0.3


#: A place's object named in English (a model's names) for the kinds the words name (shapes.KINDS).
PLACE_KIND_NAMES = {
    "tv": ("screen", "monitor", "display", "television"),
    "stairs": ("stair", "steps"),
    "door": ("door",),
    "van": ("van",),
    "car": ("car",),
    "truck": ("truck",),
    "bus": ("bus",),
    "sofa": ("sofa", "couch"),
    "table": ("table", "desk"),
    "chair": ("chair", "stool"),
    "bed": ("bed",),
    "shelf": ("shelf", "shelves"),
    "bench": ("bench",),
    "counter": ("counter",),
}


def place_kind(name: str) -> str | None:
    """The kind a place's object's name says (its own words, Japanese or English), or None."""
    from .shapes import kind_of

    kind = kind_of({"label": name})
    if kind:
        return kind
    low = (name or "").lower()
    found = [(len(w), k) for k, ws in PLACE_KIND_NAMES.items() for w in ws if w in low]
    return max(found)[1] if found else None


def box_gap(box: list[float], xy) -> tuple[float, float]:
    """How far a point is outside a box from above, across and along (0 inside)."""
    return (max(box[0] - xy[0], 0.0, xy[0] - box[2]), max(box[1] - xy[1], 0.0, xy[1] - box[3]))


def moved_words(old, spot: Spot, why: list[str]) -> str:
    x, y, z = spot.position
    return (
        f"カメラの位置を ({old[0]:.1f}, {old[1]:.1f}, {old[2]:.1f}) m から ({x:.1f}, {y:.1f}, {z:.1f}) m へ動かした（仮）: "
        f"{'・'.join(why)}。向きとレンズは定規のまま。違えば camera.positionM で直し、camera.keep で動かさない"
    )


#: The rough's people (people.py): their feet on the floor, at least this far (m) and at most this far from the eye.
FEET_NEAR_M, FEET_FAR_M = 0.8, 40.0
#: How much the people's feet count: on the floor with nothing there (each share), on a thing (a sofa's seat).
FEET_ON_FLOOR = 1.5
FEET_ON_THING = 2.0
#: …and outside the room the eye is in (past a wall or a glass wall: the terrace past the glass, r12 3831 "two of
#: the rough's people 0.9 and 2.0 m outside the south glass").
FEET_OUTSIDE = 2.0
#: …told by a wall or glass across the way from the eye's spot to the feet at these heights over their floor (m),
#: all of them, short of the feet by WALL_SLACK_M (the person's own room).
WALL_HEIGHTS_M = (0.3, 1.0, 1.9)
WALL_SLACK_M = 0.3
#: …or at these: under a window's sill and over its head, a wall with an open window in it (r32 3793: a classroom's
#: window wall, its windows open holes, let a rough's person be set 1.3 m outside it, "in the air outside the
#: building", two groups of critics; a desk or a shelf is across the way at the knee, not over a window's head).
WINDOW_WALL_HEIGHTS_M = (0.3, 2.3)


def walled(blocked) -> bool:
    """Whether a wall stands across the way, by `blocked(h)`: whether something is across it `h` m over the floor
    (WALL_HEIGHTS_M, all of them, or WINDOW_WALL_HEIGHTS_M, all of them)."""
    return all(blocked(h) for h in WALL_HEIGHTS_M) or all(blocked(h) for h in WINDOW_WALL_HEIGHTS_M)


def feet_score(on_floor: int, on_thing: int, people: int, outside: int = 0) -> tuple[float, dict]:
    """The people's part of a spot's score: their feet on the floor, not on a thing nor outside the eye's room (none
    when the rough shows no feet)."""
    if not people:
        return 0.0, {}
    a, b, c = on_floor / people, on_thing / people, outside / people
    parts = {"feetOnFloor": a, "feetOnThing": b}
    if outside:
        parts["feetOutside"] = c
    return FEET_ON_FLOOR * a - FEET_ON_THING * b - FEET_OUTSIDE * c, parts


@dataclass
class Spot:
    position: tuple[float, float, float]
    axes: list[str]
    score: float
    parts: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "positionM": [round(v, 3) for v in self.position],
            "axes": self.axes,
            "score": round(self.score, 4),
            "parts": {k: round(v, 4) for k, v in self.parts.items()},
        }


def picture_rays(camera: Camera, across: int, down: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """World directions through a grid of the picture (cell centres), with each ray's row (0 top … 1 bottom) and
    whether it runs below the eye level (to the ground)."""
    dirs, rows, below = [], [], []
    for j in range(down):
        for i in range(across):
            q = ((i + 0.5) / across * camera.width, (j + 0.5) / down * camera.height)
            r = camera.ray(q)
            dirs.append(r)
            rows.append((j + 0.5) / down)
            below.append(r[2] < -1e-6)
    return np.array(dirs, dtype=float), np.array(rows, dtype=float), np.array(below, dtype=bool)


#: A picture more than this share floor (or ground) shows where people stand and little of the place (r6: three of
#: seven panels of a house "mostly floor, the place does not come across"); the place's standing faces (walls,
#: furniture, a building's front) farther than CLOSE_M are what it shows, STANDING_ENOUGH of the picture at least.
FLOOR_MOST = 0.5
STANDING_ENOUGH = 0.35
#: A picture that sees into the place: DEEP_ENOUGH of it at least DEEP_M off (r14 3811: a living room seen from
#: beside the sofa, everything 1.8–2.4 m off: "a box and a bare wall over the whole panel, nothing to tell a living
#: room"; its depth's spread 0.09, near no other spot's).
DEEP_M = 3.0
DEEP_ENOUGH = 0.4


def score_view(
    dist: np.ndarray,
    things: np.ndarray,
    normal_z: np.ndarray,
    rows: np.ndarray,
    below: np.ndarray,
    floors: frozenset = frozenset(),
) -> tuple[float, dict]:
    """How well a spot fills the panel: `dist` each ray's distance to what it meets (inf for nothing), `things` the
    index of the thing met (-1 for nothing), `normal_z` the surface's facing (its normal's z, 0 for nothing);
    `floors`: the things that are floors or grounds (a thing's top seen near is a screen too: a bush's crown).
    Higher is better; the parts are returned with it (for the record and the tests)."""
    hit = np.isfinite(dist) & (dist < NOTHING_M)
    n = max(1, dist.size)
    fill_ground = float(hit[below].mean()) if below.any() else 1.0
    blocked = float((hit & (dist < BLOCK_M)).sum()) / n
    close = float((hit & (dist < CLOSE_M)).sum()) / n
    lower = rows >= 0.6
    footing_rays = lower & below
    footing = float((hit[footing_rays] & (normal_z[footing_rays] >= STAND_NZ)).mean()) if footing_rays.any() else 0.5
    good = float((hit & (dist >= GOOD_NEAR_M) & (dist <= GOOD_FAR_M)).sum()) / max(1, int(hit.sum()))
    spread = float(np.std(np.log(dist[hit]))) if hit.sum() >= 3 else 0.0
    variety = len(set(int(t) for t in things[hit] if t >= 0))
    upright = (
        hit
        & (dist < SCREEN_M)
        & (things >= 0)
        & ((normal_z < STAND_NZ) | ~np.isin(things, list(floors)) if floors else (normal_z < STAND_NZ))
    )
    floor_share = float((hit & (normal_z >= STAND_NZ)).sum()) / n
    deep = float((hit & (dist >= DEEP_M)).sum()) / n
    standing = float((hit & (normal_z < STAND_NZ) & (dist >= CLOSE_M)).sum()) / n
    screen = max((float((upright & (things == t)).sum()) / n for t in set(things[upright].tolist())), default=0.0)
    parts = {
        "fillGround": fill_ground,
        "blocked": blocked,
        "close": close,
        "footing": footing,
        "goodDepth": good,
        "spread": min(spread, 1.0),
        "variety": min(variety, 12) / 12,
        "screen": screen,
        "floor": floor_share,
        "standing": standing,
        "deep": deep,
    }
    score = 2.0 * fill_ground - 6.0 * blocked - 2.0 * close + 1.2 * footing + 1.0 * good + 0.8 * parts["spread"] + 0.8 * parts["variety"]
    score -= 6.0 * max(0.0, screen - SCREEN_SHARE)
    score += 1.5 * min(standing / STANDING_ENOUGH, 1.0) - 3.0 * max(0.0, floor_share - FLOOR_MOST)
    score += 1.5 * min(deep / DEEP_ENOUGH, 1.0)
    return score, parts


def grid(bounds: tuple[float, float, float, float], step: float = STEP_M, most: int = MAX_SPOTS) -> list[tuple[float, float]]:
    """Spots over a place's extent from above (x0, y0, x1, y1), `step` apart at least, `most` at most."""
    x0, y0, x1, y1 = bounds
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    step = max(step, math.sqrt(w * h / most))
    xs = np.arange(x0 + step / 2, x1, step)
    ys = np.arange(y0 + step / 2, y1, step)
    return [(float(x), float(y)) for x in xs for y in ys]


def around(xy: tuple[float, float], step: float = REFINE_STEP_M, reach: float = STEP_M) -> list[tuple[float, float]]:
    """Spots round a spot, `step` apart, `reach` each way."""
    k = int(round(reach / step))
    return [(xy[0] + i * step, xy[1] + j * step) for i in range(-k, k + 1) for j in range(-k, k + 1)]


#: Outside every named area of the place (camera.spot).
OUTSIDE = "外"
_AREA = re.compile(
    r"([^\s、。（）()「」・/]+?)?\s*x\s*(-?\d+(?:\.\d+)?)\s*\.\.\s*(-?\d+(?:\.\d+)?)\s*/\s*y\s*(-?\d+(?:\.\d+)?)\s*\.\.\s*(-?\d+(?:\.\d+)?)"
)
#: A particle after an area's name in a note (「局長室は x …」).
_PARTICLES = ("は", "が", "を", "の", "も")


def areas_of(asset) -> list[dict]:
    """The named areas of a place, from above: its 素材.json `areas` ({name, boxM: [x0, y0, x1, y1]}), else
    those its note gives as「居間 x -7..5 / y -4.5..4.5」(the way the notes are written)."""
    given = getattr(asset, "areas", None)
    if given:
        return [{"name": a["name"], "boxM": [float(v) for v in a["boxM"]]} for a in given if a.get("name") and a.get("boxM")]
    out = []
    for m in _AREA.finditer(getattr(asset, "note", None) or ""):
        # Unnamed (「教室。x 0..8 / y 0..9」): the place itself.
        name = (m.group(1) or getattr(asset, "name", None) or "").strip()
        if len(name) > 1 and name.endswith(_PARTICLES):
            name = name[:-1]
        x0, x1, y0, y1 = (float(m.group(i)) for i in (2, 3, 4, 5))
        if name and not any(a["name"] == name for a in out):
            out.append({"name": name, "boxM": [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]})
    return out


#: A thing a place's note sets down with its centre (「斜め 38° の車路にバンを停める（中心 (13.2, -17.45)）」).
_THING_AT = re.compile(
    r"([^。\n]*?)[（(]\s*中心\s*[（(]\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*(?:,\s*(-?\d+(?:\.\d+)?)\s*)?[)）]\s*[)）]"
)
_DEGREES = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:°|度)")


def things_of(asset) -> list[dict]:
    """The things a place stands without having them in its model ({name, kind, positionM, turnDeg?}): its
    素材.json `things`, else those its note sets down with a centre (「…にバンを停める（中心 (13.2, -17.45)）」, the
    words before it naming the thing and its angle). Only things the tool has a shape for (shapes.KINDS)."""
    from .shapes import KINDS, NOT_KINDS

    def kind_in(text: str) -> tuple[str, str] | None:
        for word in NOT_KINDS:
            text = text.replace(word, " " * len(word))
        # The thing named nearest the centre (the last in the words before it).
        best = None
        for kind, words in KINDS.items():
            for w in words:
                at = text.rfind(w)
                if at >= 0 and (best is None or at + len(w) > best[0] or (at + len(w) == best[0] and len(w) > len(best[2]))):
                    best = (at + len(w), kind, w)
        return (best[1], best[2]) if best else None

    out = []
    for t in getattr(asset, "things", None) or ():
        found = kind_in(t["name"])
        if found:
            out.append({**t, "kind": found[0]})
    if out:
        return out
    for m in _THING_AT.finditer(getattr(asset, "note", None) or ""):
        before = m.group(1)
        found = kind_in(before)
        if not found:
            continue
        position = [float(m.group(2)), float(m.group(3))] + ([float(m.group(4))] if m.group(4) else [])
        angle = _DEGREES.findall(before)
        out.append({"name": found[1], "kind": found[0], "positionM": position, **({"turnDeg": float(angle[-1])} if angle else {})})
    return out


def inside(box: list[float], xy, margin: float = 0.0) -> bool:
    return box[0] + margin <= xy[0] <= box[2] - margin and box[1] + margin <= xy[1] <= box[3] - margin


def area_filter(spot: str | None, areas: list[dict]):
    """Which spots of the grid a named spot (camera.spot) allows: in that area, outside them all (OUTSIDE), or
    anywhere (None or a name the place does not have)."""
    if not spot:
        return None
    if spot == OUTSIDE and areas:
        return lambda xy: not any(inside(a["boxM"], xy) for a in areas)
    area = next((a for a in areas if a["name"] == spot), None)
    if area is None:
        return None
    return lambda xy: inside(area["boxM"], xy, CLEAR_M)


def ground_level(lowest: list[float]) -> float:
    """The place's ground: the middle of the lowest surfaces over its spots (most spots are on the ground)."""
    return float(np.median(lowest)) if lowest else 0.0


def eye_height(shot: dict) -> tuple[float, bool]:
    """The eye's height above the floor under it: the author's (camera.heightM), else a standing person's (assumed)."""
    cam = shot.get("camera") or {}
    if cam.get("heightM") is not None:
        return float(cam["heightM"]), False
    return DEFAULT_HEIGHT_M, True


def spot_words(spot: Spot, floor_z: float, height: float) -> str:
    x, y, z = spot.position
    return (
        f"場所の中のカメラの位置を道具が選んだ（仮）: ({x:.1f}, {y:.1f}) m、床 {floor_z:.2f} m から目の高さ {height:.2f} m、"
        f"1 つめの消失点の向き {spot.axes[0]}。俯瞰図で確かめ、違えば camera.positionM で直す"
    )


def scene_place(data: dict, shot: dict) -> tuple[dict, str | None]:
    """A shot with no place, in a scene whose other shots have one: that place (the one most of them use), as the
    tool's assumption (r3: p17 コマ5 of a scene in a house drew four lines on white). Others as they are."""
    if (shot.get("place") or {}).get("asset"):
        return shot, None
    title = ((shot.get("intent") or {}).get("scene") or {}).get("title")
    if not title:
        return shot, None
    counts: dict[str, int] = {}
    for other in data.get("shots") or []:
        if other is shot or other.get("id") == shot.get("id"):
            continue
        if ((other.get("intent") or {}).get("scene") or {}).get("title") != title:
            continue
        asset = (other.get("place") or {}).get("asset")
        if asset:
            counts[asset] = counts.get(asset, 0) + 1
    if not counts:
        return shot, None
    asset = max(sorted(counts), key=lambda a: counts[a])
    out = {**shot, "place": {**(shot.get("place") or {}), "asset": asset}}
    note = f"場所が決まっていないので、同じシーン「{title}」のほかのコマの場所「{asset}」（仮）"
    req = dict(out.get("requirement") or {})
    req["assumptions"] = [*(req.get("assumptions") or []), {"path": "place.asset", "value": asset, "by": "tool", "note": note}]
    out["requirement"] = req
    return out, note


#: The people a picture is drawn round must come out a person's size (people.PERSON_M) on the floor the camera
#: stands over; when the median of theirs does not, the camera's height over that floor is off (r4: p11 コマ2 at
#: 3.1 m drew its people 1.9 times too tall, p5 コマ2 1.6 times). A person's height scales with the eye's height over
#: the floor they stand on (whichever way the camera looks), so the eye is put at the height that makes the median
#: FIGURE_EYE_TO (a standing grown-up when they come out too tall, a sitting one when too small).
FIGURE_EYE_TO = {"tall": 1.6, "small": 1.2}
#: …only for an eye a person or a storey could have (not an aerial view), and to one such.
FIGURE_EYE_RANGE = (0.3, 3.0)
FIGURE_EYE_FROM_MOST = 4.5
#: Unless a shot's words seat its people (SIT_WORDS), they stand: one under this (m) says the eye is higher, not
#: that they sit (r10: three looking-down rooms kept the eye at 1.5 m, their rough's people 0.97 m tall on the
#: floor, "a grown-up 0.7 m": a person drawn below the eye level in a rough looked down on is standing).
STAND_LEAST_M = 1.3
SIT_WORDS = ("座", "腰掛", "腰か", "椅子に", "ソファ", "正座", "着席", "席に", "しゃが", "寝", "横に")


#: A rough's people with no feet in the panel still bound the eye: a head seen over the eye level is over the eye,
#: and no nearer than HEAD_NEAR_M, so the eye is at most a head's top (HEAD_TOP_M: standing, or sitting when the
#: words seat them) less HEAD_NEAR_M × the tangent of the angle it is seen up at (r12: a classroom's eye at 1.5 m
#: looking up 27°, two people's eyes 44° and 31° over it: "they would stand 0.05 m from the camera").
HEAD_TOP_M = {"stand": 1.65, "sit": 1.25}
HEAD_NEAR_M = 0.6
HEAD_EYE_SLACK_M = 0.05
#: …and heads seen under the eye level put the eye over them: how far a person with no feet in the panel stands is
#: told by how wide it is drawn (its shoulders, SHOULDER_M), and the eye is its head's top plus that far × the sine
#: of the angle it is seen down at (the median over the people), when that is HEAD_UNDER_SLACK_M or more over the
#: eye (r30: four rooms' eyes at 1.5 m, their rough's people's heads seen 13–28° down, "the rough draws the camera
#: over their heads": a reviewer's blocker in 3794, 3811, 3818 and 3827).
SHOULDER_M = 0.45
HEAD_UNDER_SLACK_M = 0.3


def shoulders_far(cam, box) -> float | None:
    """How far (m, along the ray) a person drawn `box` wide (px) at its head's height stands, its shoulders
    SHOULDER_M across; None when its width says nothing."""
    x0, y0, x1, y1 = box
    mid = y0 + min(y1 - y0, x1 - x0) / 2
    a, b = np.asarray(cam.ray((x0, mid)), float), np.asarray(cam.ray((x1, mid)), float)
    across = math.acos(max(-1.0, min(1.0, float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b))))))
    if across <= 1e-6:
        return None
    return SHOULDER_M / (2 * math.tan(across / 2))


def heads_eye(shot: dict, eye: float) -> tuple[float, str] | None:
    """The eye's height (over its floor) the rough's people's heads say, with the words saying so: under the heads
    seen over the eye level, or over the heads of people with no feet seen under it (by how wide they are drawn);
    None when the eye is where they say already (or no head says)."""
    from .camera import CameraError, fit_camera
    from .checks import _shot_words
    from .instruction import frame_of
    from .people import people_of

    if not shot.get("frame"):
        return None
    try:
        cam = fit_camera(shot)
    except CameraError:
        return None
    if cam is None:
        return None
    seated = any(w in _shot_words(shot) for w in SIT_WORDS)
    top_m = HEAD_TOP_M["sit" if seated else "stand"]
    most = math.inf
    under = []
    for person in people_of(shot, frame_of(shot["frame"])):
        x0, y0, x1, y1 = person.box
        r = cam.ray(((x0 + x1) / 2, y0))
        up = math.atan2(r[2], math.hypot(r[0], r[1]))
        if up > 0:
            most = min(most, top_m - HEAD_NEAR_M * math.tan(up))
        elif person.feet is None:
            far = shoulders_far(cam, (x0, y0, x1, y1))
            if far is not None:
                under.append(top_m + far * math.sin(-up))
    if math.isfinite(most) or not under:
        if not math.isfinite(most) or eye <= most + HEAD_EYE_SLACK_M:
            return None
    else:
        low = float(np.median(under))
        if low < eye + HEAD_UNDER_SLACK_M:
            return None
        new = min(low, FIGURE_EYE_RANGE[1])
        words = (
            f"ラフの人物の頭がアイレベルより下に見える（{'座った人' if seated else '立った人'}の頭 {top_m}m、"
            f"肩の幅 {SHOULDER_M}m で見た遠さから）ので、カメラの高さを床から {eye:.2f}m → {new:.2f}m に"
        )
        return new, words
    new = max(FIGURE_EYE_RANGE[0], most)
    words = (
        f"ラフの人物の頭がアイレベルより上に見える（{'座った人' if seated else '立った人'}の頭 {top_m}m、"
        f"{HEAD_NEAR_M}m より近くには立てない）ので、カメラの高さを床から {eye:.2f}m → {new:.2f}m に"
    )
    return new, words


def figure_heights(shot: dict, floor_z: float) -> list[tuple[str, float]]:
    """How tall the shot's people come out (m) standing on the level floor at `floor_z` under the camera
    (camera.positionM): the instruction's figures (not cut, not sitting or lying) and the rough's people whose feet
    are in the panel."""
    from .camera import CameraError, fit_camera
    from .instruction import frame_of
    from .people import height_over, people_of

    try:
        cam = fit_camera(shot)
    except CameraError:
        return []
    if cam is None:
        return []
    frame = frame_of(shot["frame"])
    eye = cam.position
    boxes = []
    for fig in shot.get("figures") or []:
        if not fig.get("cut") and fig.get("pose") in (None, "stand"):
            boxes.append((fig.get("name") or fig["id"], frame.px_box(fig["shapeMm"])))
    if not boxes:
        boxes = [(p.id, p.box) for p in people_of(shot, frame) if p.feet is not None]
    out = []
    for name, (x0, y0, x1, y1) in boxes:
        feet = cam.ray(((x0 + x1) / 2, y1))
        if feet[2] >= -1e-6:
            continue
        t = (floor_z - eye[2]) / feet[2]
        at = (eye[0] + t * feet[0], eye[1] + t * feet[1], floor_z)
        h = height_over(eye, at, cam.ray(((x0 + x1) / 2, y0)))
        if math.isfinite(h) and h > 0:
            out.append((name, h))
    return out


def figure_eye(shot: dict, floor_z: float) -> tuple[float, str] | None:
    """The eye's height over `floor_z` that makes the shot's people a person's size, with the words saying so; None
    when they are one already (or none can say)."""
    from .people import PERSON_M

    eye = float(shot["camera"]["positionM"][2]) - floor_z
    got = figure_heights(shot, floor_z)
    if not 0.0 < eye <= FIGURE_EYE_FROM_MOST:
        return None
    if not got:
        return heads_eye(shot, eye)
    # (A figure that comes out over twice a person's size or under half has its feet hidden, not on this floor: a
    # person behind a desk, its bottom at the desk's top. It says nothing.)
    got = [(n, h) for n, h in got if PERSON_M[0] / 2 <= h <= PERSON_M[1] * 2]
    if not got:
        return None
    median = float(np.median([h for _, h in got]))
    from .checks import _shot_words

    seated = any(w in _shot_words(shot) for w in SIT_WORDS)
    least = PERSON_M[0] if seated else STAND_LEAST_M
    if least <= median <= PERSON_M[1]:
        return None
    # (Too tall: a standing grown-up; too small: a sitting one if the words seat them, else a standing one.)
    to = FIGURE_EYE_TO["tall" if median > PERSON_M[1] or not seated else "small"]
    new = min(max(eye * to / median, FIGURE_EYE_RANGE[0]), FIGURE_EYE_RANGE[1])
    names = "・".join(n for n, _ in got)
    words = (
        f"ラフの人物（{names}）が床の上で {median:.2f}m に見える（{'座った人' if seated else '立った人'}は {least}〜{PERSON_M[1]}m）ので、"
        f"カメラの高さを床から {eye:.2f}m → {new:.2f}m に"
    )
    return new, words

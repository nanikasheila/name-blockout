# SPDX-License-Identifier: GPL-3.0-or-later
"""Which phase a change to a shot's requirement redoes.

The fields of a shot fall in three groups (docs/instruction-format.md):

- design: what the camera and the layout come from (the frame, the ruler,
  the camera, the place, things, figures, the words describing what shows).
  A change redoes the Blockout and everything after it.
- develop: how it is finished (the look: time of day, weather, light,
  materials; how it is drawn out). A change redoes the development only.
- none: what only people read (the label, notes, dialogue) or bookkeeping.

A hash of each group is kept with what was built, so the next request
redoes only what changed, and things that did not change are not rebuilt.
"""

from __future__ import annotations

import copy
import hashlib
import json

from .room import room_of

DESIGN_FIELDS = ("frame", "ruler", "camera", "place", "objects", "figures", "far", "surroundings", "room")
DESIGN_INTENT = ("none", "brief", "camera")
DEVELOP_FIELDS = ("look", "render", "stage")


def _canon(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value) -> str:
    return hashlib.sha256(_canon(value).encode("utf-8")).hexdigest()[:16]


def design_part(shot: dict) -> dict:
    part = {key: shot.get(key) for key in DESIGN_FIELDS if shot.get(key) is not None}
    camera = dict(part.get("camera") or {})
    camera.pop("hint", None)  # the name tool's own working: not a requirement
    if camera:
        part["camera"] = camera
    else:
        part.pop("camera", None)
    room = room_of(shot)  # the room stands in the picture: indoors or not, and its windows, are design
    if room is not None:
        part["room"] = room
    intent = {key: (shot.get("intent") or {}).get(key) for key in DESIGN_INTENT if (shot.get("intent") or {}).get(key) is not None}
    if intent:
        part["intent"] = intent
    return part


def develop_part(shot: dict) -> dict:
    return {key: shot.get(key) for key in DEVELOP_FIELDS if shot.get(key) is not None}


def hashes(shot: dict) -> dict:
    return {"design": _digest(design_part(shot)), "develop": _digest(develop_part(shot))}


def as_designed(asked: dict | None, located: dict | None, shot: dict) -> dict | None:
    """The shot as its Blockout laid it out: `shot` (as asked now) with what the tool settled when the Blockout was
    built (`located`, from the shot `asked` then: the camera's spot, the place's axes, things set down, the
    assumptions) laid over it, so the development draws the camera and layout the author saw and does not look
    for them again. None where no Blockout was built or the design asked has changed since (the Blockout is to be
    redone first). How it is finished (look, render, stage) stays as asked now; whether it is indoors or out, where
    the tool settled it and nobody says, is the Blockout's."""
    if not asked or not located or _canon(design_part(asked)) != _canon(design_part(shot)):
        return None
    out = copy.deepcopy(shot)
    for key in sorted(set(asked) | set(located)):
        if key in DEVELOP_FIELDS or _canon(asked.get(key)) == _canon(located.get(key)):
            continue
        if located.get(key) is None:
            out.pop(key, None)
        else:
            out[key] = copy.deepcopy(located[key])
    setting = (located.get("look") or {}).get("setting")
    if setting and not (asked.get("look") or {}).get("setting") and not (out.get("look") or {}).get("setting"):
        out.setdefault("look", {})["setting"] = setting
    return out


def object_hashes(shot: dict) -> dict:
    """Each thing and figure on its own: those unchanged keep what was built for them."""
    out = {}
    for obj in shot.get("objects") or []:
        out[obj["id"]] = _digest(obj)
    for fig in shot.get("figures") or []:
        out[fig["id"]] = _digest(fig)
    return out


def redo_scope(before: dict | None, after: dict) -> dict:
    """What to redo going from the shot `before` (as last built; None: never built) to `after`.

    {"redo": "design" | "develop" | "none", "changed": [fields], "objects": {"changed": [...], "kept": [...], "removed": [...]}}
    """
    if before is None:
        return {
            "redo": "design",
            "changed": ["(初めて)"],
            "objects": {"changed": [o for o in object_hashes(after)], "kept": [], "removed": []},
        }
    changed = []
    db, da = design_part(before), design_part(after)
    for key in sorted(set(db) | set(da)):
        if _canon(db.get(key)) != _canon(da.get(key)):
            changed.append(key)
    design = bool(changed)
    vb, va = develop_part(before), develop_part(after)
    for key in sorted(set(vb) | set(va)):
        if _canon(vb.get(key)) != _canon(va.get(key)):
            changed.append(key)
    hb, ha = object_hashes(before), object_hashes(after)
    objects = {
        "changed": [k for k in ha if hb.get(k) != ha[k]],
        "kept": [k for k in ha if hb.get(k) == ha[k]],
        "removed": [k for k in hb if k not in ha],
    }
    redo = "design" if design else ("develop" if changed else "none")
    return {"redo": redo, "changed": changed, "objects": objects}

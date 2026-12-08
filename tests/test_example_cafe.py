# SPDX-License-Identifier: GPL-3.0-or-later
"""The café (examples/cafe): a place made by a script and a name of two panels in it, kept aside from the places the
tool was tuned on (NBW4.5)."""

import importlib.util
import json
import os
from pathlib import Path

from conftest import needs_blender

CAFE = Path(__file__).resolve().parents[1] / "examples" / "cafe"
# The numbers of the café's two pictures (NBW4.7). NAME_BLOCKOUT_RECORD=1 writes them down again.
RECORDED = CAFE / "見本.json"
DPI = 60


def _make():
    spec = importlib.util.spec_from_file_location("cafe_make", CAFE / "make.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_cafe_s_name_is_the_one_its_script_writes():
    from name_blockout.instruction import schema_problems

    make = _make()
    data = json.loads((CAFE / "指示.json").read_text(encoding="utf-8"))
    assert data == make.name()
    assert schema_problems(data) == []
    # A level camera inside (two points), a camera looking down from across the street (three).
    assert [s["ruler"]["points"] for s in data["shots"]] == [2, 3]
    assert [s["place"]["axes"] for s in data["shots"]] == [["+X", "+Y"], ["+Y", "-X"]]


def _numbers(folder: Path, report: dict) -> dict:
    from name_blockout import density, reference
    from name_blockout.blender import picture

    return reference.numbers(density.grey(picture.load(folder / report["files"]["完成"])))


@needs_blender
def test_the_cafe_is_drawn_from_where_its_name_says_with_a_door_to_the_kitchen_that_was_not_made(tmp_path):
    """The two pictures' numbers are the ones written down (NBW4.7). The room: the camera stays where the name put it (0.7 m from a window: its sill is no step under the eye,
    NB4.6), the doorway to the kitchen no one made is shut by a door (NB9.7), the check passes. From across the
    street: the town round the place is the one its 素材.json says (NB9.6)."""
    import bpy
    from mathutils import Vector

    from name_blockout.checks import check_instruction
    from name_blockout.pipeline import run_blockout

    make = _make()
    data = make.name()
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    make.place(tmp_path)
    assert [f for f in check_instruction(data, tmp_path / "指示.json") if f["level"] == "error"] == []

    r = run_blockout(tmp_path / "指示.json", shots=["panel1"], preview_dpi=DPI, log=lambda *_: None, develop=True)[0]
    seen = {"panel1": _numbers(tmp_path, r)}
    plan = json.loads((Path(r["check"]).parent / "plan.json").read_text(encoding="utf-8"))
    assert r["pass"], r["note"]
    assert plan["camera"]["positionM"] == [0.9, 0.7, 1.35] and "動かした" not in r["note"], r["note"]
    assert "天井の明かり" in r["note"]
    doors = [o for o in bpy.data.objects if o.name.startswith("NB_wall_door_") and not o.name.endswith(("_lever", "_above"))]
    assert len(doors) == 1, [o.name for o in bpy.data.objects if o.name.startswith("NB_wall_")]
    # (In the east wall's doorway: x 8, y 4.3..5.2.)
    box = [doors[0].matrix_world @ Vector(c) for c in doors[0].bound_box]
    assert all(7.9 < v.x < 8.3 and 4.25 < v.y < 5.25 and -0.01 < v.z < 2.05 for v in box), [tuple(v) for v in box]

    r = run_blockout(tmp_path / "指示.json", shots=["panel2"], preview_dpi=DPI, log=lambda *_: None, develop=True)[0]
    seen["panel2"] = _numbers(tmp_path, r)
    assert r["pass"], r["note"]
    assert "surroundings={'kind': 'town'" in r["note"], r["note"]
    assert any(o.name.startswith("NB_town") for o in bpy.data.objects), sorted(
        {o.name.split("_")[1] for o in bpy.data.objects if o.name.startswith("NB_")}
    )

    # The pictures did not move without anyone saying so: a change that means to move them records them again
    # (NAME_BLOCKOUT_RECORD=1), and the PR shows which numbers went where.
    if os.environ.get("NAME_BLOCKOUT_RECORD"):
        RECORDED.write_text(json.dumps({"dpi": DPI, "shots": seen}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    from name_blockout import reference

    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
    assert recorded["dpi"] == DPI
    changes = [reference.words(shot, m) for shot in seen if (m := reference.moved(seen[shot], recorded["shots"][shot]))]
    assert changes == [], "見本の絵の数字が動いた（動かすつもりなら NAME_BLOCKOUT_RECORD=1 で取り直す）: " + " ／ ".join(changes)

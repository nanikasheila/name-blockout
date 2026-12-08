# SPDX-License-Identifier: GPL-3.0-or-later
"""The design phase end to end for the shots of an instruction: check,
plan, build in Blender, measure, compare, draw out, and hand the take to
name-studio (案/ and 背景.json). Runs inside Blender (needs bpy)."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from .camera import CameraError
from .checks import check_shot, is_buildable
from .instruction import read_instruction
from .look import KEY_LABELS
from .people import people_words
from .plan import build_develop_plan, build_plan, folder_of, instruction_dir
from .requirement import current, effective, read_requirement
from .scope import as_designed, redo_scope
from .takes import TAKES_DIR, WORK_DIR, add_take, next_take
from .top import write_top
from .town import town_words
from .verify import summary_words, verify


def background_folder(data: dict, instruction_path: Path) -> Path:
    """The work folder: as the instruction says, else the one holding 依頼/<id>/ (where name-studio writes it), else beside it."""
    base = instruction_dir(instruction_path)
    given = folder_of(data, "background", base)
    if given:
        return given
    if base.parent.name == "依頼":
        return base.parent.parent
    return base


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def last_built(folder: Path, shot_id: str, mode: str = "blockout") -> dict | None:
    """What was built last for a shot in this mode (blockout / develop)."""
    root = folder / WORK_DIR / shot_id
    if not root.is_dir():
        return None
    takes = sorted((p for p in root.iterdir() if p.name.isdigit() and (p / "built.json").exists()), key=lambda p: int(p.name))
    for take in reversed(takes):
        built = json.loads((take / "built.json").read_text(encoding="utf-8"))
        if built.get("mode", "blockout") == mode:
            return built
    return None


def _made_by_other(work: Path, mode: str) -> bool:
    """Whether a take's folder holds what the other phase (Blockout / development) made."""
    path = work / "built.json"
    if not path.exists():
        return False
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("mode", "blockout") != mode
    except (OSError, json.JSONDecodeError):
        return False


TIME_WORDS = {"dawn": "明け方", "morning": "朝", "noon": "昼", "afternoon": "午後", "evening": "夕方", "dusk": "日暮れ", "night": "夜"}
WEATHER_WORDS = {"clear": "晴れ", "cloudy": "くもり", "overcast": "どんより", "rain": "雨", "snow": "雪", "fog": "霧", "haze": "かすみ"}
#: The plan notes the take's one-line note carries: the room, the window the light comes from, the 素材 swapped in.
#: At least this share of a developed picture is drawn (lines or tones), or the check fails.
DRAWN_LEAST = 0.04
#: With a place (素材) given, at least this share of the picture shows it, or the check fails: the place is missed.
PLACE_LEAST = 0.1
TAKE_NOTES = ("部屋 ", "窓の光は", "素材に差し替え", "ラフの人物")


def light_words(light: dict) -> str:
    """The light in a few words: 夕方・晴れ・太陽は左から 12°."""
    parts = [TIME_WORDS.get(light.get("timeOfDay"), ""), WEATHER_WORDS.get(light.get("weather"), "")]
    sun = light.get("sun")
    if light.get("setting") == "indoor":
        parts = ["屋内", TIME_WORDS.get(light.get("timeOfDay"), "")]
        if sun and sun.get("strength"):
            parts.append(f"明かりは{KEY_LABELS.get(sun.get('side'), '')}")
        else:
            parts.append("明かりなし")
    elif sun and sun.get("strength"):
        parts.append(f"日差しは{KEY_LABELS.get(sun.get('side'), '')}・高さ {sun['elevationDeg']:.0f}°")
    elif light.get("timeOfDay"):
        parts.append("日差しなし")
    return "・".join(p for p in parts if p)


def run_blockout(
    instruction_path: str | Path,
    shots: list[str] | None = None,
    folder: str | Path | None = None,
    take: str | None = None,
    preview_dpi: float | None = None,
    force: bool = False,
    only_changed: bool = False,
    render: bool = True,
    log=print,
    develop: bool = False,
    keep_ng: bool = False,
) -> list[dict]:
    """The design phase (Blockout) for the shots; with `develop`, the development: the same camera and layout, with
    the light and materials (by default only the shots whose stage is develop). A development whose check fails is
    not handed over as a take (its pictures stay in the work folder), unless `keep_ng`."""
    import bpy

    from .blender import locate as blocate
    from .blender import measure as bmeasure
    from .blender import people as bpeople
    from .blender import render as brender
    from .blender import scene as bscene
    from .locate import scene_place

    mode = "develop" if develop else "blockout"

    instruction_path = Path(instruction_path).resolve()
    data = read_instruction(instruction_path)
    folder = Path(folder).resolve() if folder else background_folder(data, instruction_path)
    request_id = (data.get("request") or {}).get("id")
    reports = []
    for raw in data["shots"]:
        if shots and raw["id"] not in shots:
            continue
        if develop and not shots and raw.get("stage") != "develop":
            continue
        label = raw.get("label", raw["id"])
        if (raw.get("intent") or {}).get("none"):
            reports.append({"shot": raw["id"], "label": label, "status": "skipped", "why": "背景なし"})
            continue
        req = read_requirement(folder, raw["id"])
        version = current(req)
        shot, replaced = effective(raw, (version or {}).get("answers", {}))
        # No place of its own: the place of its scene (the tool's assumption).
        shot, from_scene = scene_place(data, shot)
        if from_scene:
            log(f"{label}: {from_scene}")
        findings = check_shot(data, shot, instruction_dir(instruction_path))
        if not is_buildable(findings, shot["id"]) and not force:
            reports.append(
                {"shot": shot["id"], "label": label, "status": "blocked", "findings": [f for f in findings if f["level"] == "error"]}
            )
            log(f"{label}: 点検でエラーがあるので組みません（--force で組む）")
            continue
        before = last_built(folder, shot["id"], mode)
        scope = redo_scope((before.get("asked") or before.get("shot")) if before else None, shot)
        if only_changed and (scope["redo"] == "none" or (not develop and scope["redo"] != "design")):
            reports.append({"shot": shot["id"], "label": label, "status": "unchanged", "scope": scope})
            log(f"{label}: {'変更' if develop else '設計に関わる変更'}がないので組み直しません（{scope['redo']}）")
            continue
        started = time.time()
        # A place without the camera's spot in it: the tool finds one (a guess the author can move on the top view);
        # indoors or out from the place where nobody said.
        asked = shot
        design = last_built(folder, shot["id"], "blockout") if develop else None
        designed = as_designed((design or {}).get("asked"), (design or {}).get("shot"), shot)
        if designed is not None:
            # The development of a Blockout: the camera and layout as the Blockout had them (what the author saw
            # and chose), not found again.
            shot, located = designed, None
            log(f"{label}: 設計（Blockout 案{design['take']}）のカメラと配置のまま開発します")
        else:
            shot, located = blocate.fill_spot(data, shot, instruction_path)
        if located:
            log(f"{label}: {located['words']}")
        try:
            plan = (build_develop_plan if develop else build_plan)(data, shot, instruction_path, preview_dpi)
        except CameraError as e:
            # One panel's ruler does not stop the others.
            reports.append({"shot": shot["id"], "label": label, "status": "blocked", "why": str(e)})
            log(f"{label}: {e}")
            continue
        number = take or (shot.get("output") or {}).get("take") or next_take(folder, shot["id"])
        if not take and _made_by_other(folder / WORK_DIR / shot["id"] / number, mode):
            # The instruction's take holds the other phase's pictures: keep them, and draw this one as a new take.
            number = next_take(folder, shot["id"])
        work = folder / WORK_DIR / shot["id"] / number
        takes_dir = folder / TAKES_DIR / shot["id"] / number
        built = bscene.build(plan)
        # Room for the rough's people: the place's movable things out of where they stand.
        from .checks import named_things

        named = {k for k, _ in named_things(data, shot)}
        cleared = bpeople.clear_near(plan, built, shot, named)
        if cleared:
            plan["notes"].append("ラフにない物がカメラのすぐ前でコマを大きくふさぐので外した: " + "・".join(cleared))
            log(f"{label}: {plan['notes'][-1]}")
        people = bpeople.make_room(plan, built, shot, named)
        if people:
            plan["people"] = people
            said = people_words(people)
            if said:
                plan["notes"] += said.split("。")
                log(f"{label}: {said}")
        if built.get("around"):
            # The town as built: what stands beyond the place's things (the plan had it clear of the author's only).
            plan["surroundings"] = built["around"]
            plan["notes"].append(town_words(built["around"]))
        measured = bmeasure.measure(plan, built)
        result = verify(plan, measured)
        write_json(work / "plan.json", plan)
        # The same layout from straight above (俯瞰図/<コマ>.svg, and beside the take's files), a place's contents in it.
        cut = bmeasure.indoor_cut(plan["camera"]["positionM"]) if built.get("place") else None
        if built.get("place"):
            plan["cameraFloorM"] = bmeasure.floor_under(plan["camera"]["positionM"])
        if built.get("place"):
            plan["seenFloorM"] = bmeasure.seen_floor(plan, cut["floorM"] if cut else None)
        outlines = bmeasure.footprints(built["place"], cut["cutM"] if cut else None) if built.get("place") else None
        write_top(folder, plan, outlines, also=work, cut=cut)
        write_json(work / "measured.json", measured)
        write_json(work / "check.json", result)
        files = {}
        withheld = False
        if render and develop:
            from .blender import develop as bdevelop

            rendered, light_check = bdevelop.develop_passes(plan, built, work / "render")
            drawn = light_check.pop("drawnShare", None)
            place_share = light_check.pop("placeShare", None)
            result["checks"].append({"name": "影の向き", "value": None, "unit": "words", **light_check})
            result["pass"] = result["pass"] and light_check["pass"]
            if drawn is not None:
                # A picture that is almost all white paper tells nothing of where it is, however right its lines.
                enough = drawn >= DRAWN_LEAST
                result["checks"].append(
                    {
                        "name": "描き込み",
                        "value": drawn,
                        "unit": "share",
                        "pass": enough,
                        **({} if enough else {"note": f"絵の {100 - drawn * 100:.0f}% が白い紙のまま（場所か物の指示が要る）"}),
                    }
                )
                result["pass"] = result["pass"] and enough
            if place_share is not None:
                # A picture of the place that does not show it (a camera turned off a tower, aimed above a room).
                seen = place_share >= PLACE_LEAST
                result["checks"].append(
                    {
                        "name": "場所の写り",
                        "value": place_share,
                        "unit": "share",
                        "pass": seen,
                        **(
                            {}
                            if seen
                            else {"note": f"場所の素材が絵の {place_share * 100:.0f}% にしか写っていない（カメラの向きか位置を確かめる）"}
                        ),
                    }
                )
                result["pass"] = result["pass"] and seen
            write_json(work / "check.json", result)
            if result["pass"] or keep_ng:
                takes_dir.mkdir(parents=True, exist_ok=True)
                for name, path in rendered.items():
                    shutil.copyfile(path, takes_dir / f"{name}.png")
                    files[name] = f"{TAKES_DIR}/{shot['id']}/{number}/{name}.png"
            else:
                # A picture that fails its check is not a background to hand over (r6: a panel whose place showed on
                # 10 % of it, a wall across the speaker's head, went out as a take). It stays in the work folder.
                withheld = True
        elif render:
            rendered = brender.render_passes(plan, work / "render", passes=plan["render"]["passes"])
            takes_dir.mkdir(parents=True, exist_ok=True)
            for name, path in rendered.items():
                shutil.copyfile(path, takes_dir / f"{name}.png")
                files[name] = f"{TAKES_DIR}/{shot['id']}/{number}/{name}.png"
        bpy.ops.wm.save_as_mainfile(filepath=str(work / "scene.blend"), compress=True)
        assumed = "・".join(f"{a['path']}={a['value']}" for a in plan["assumptions"])
        head = (
            f"開発（光と材質、name-blockout）: {light_words(plan['develop']['lighting'])}"
            if develop
            else "Blockout（箱のあたり、name-blockout）"
        )
        note = f"{head}。{summary_words(result)}"
        # What the picture is built in and from: the room, the light's window, the 素材 the things were swapped for.
        told = [n for n in plan["notes"] if n.startswith(TAKE_NOTES)]
        if told:
            note += "。" + "。".join(told)
        note += f"。仮: {assumed}" if assumed else ""
        credits = [c["credit"] for c in plan.get("credits", []) if c.get("needsCredit")]
        if credits:
            note += "。クレジット: " + " / ".join(credits)
        if plan.get("credits"):
            write_json(work / "credits.json", plan["credits"])
            if render and files:
                write_json(takes_dir / "credits.json", plan["credits"])
        if files:
            add_take(
                folder,
                request_id,
                {
                    "panel": shot["id"],
                    "take": number,
                    "box": plan["frame"]["boxMm"],
                    "files": files,
                    "note": note,
                    **({"request": request_id} if request_id else {}),
                },
            )
        write_json(
            work / "built.json",
            {
                "shot": shot,
                # (As asked, before the tool settled the camera's spot: what the next phase compares with.)
                "asked": asked,
                **({"designTake": design["take"]} if designed is not None else {}),
                "mode": mode,
                "requirementVersion": (version or {}).get("version"),
                "hashes": plan["hashes"],
                "take": number,
                "instruction": str(instruction_path),
                "seconds": round(time.time() - started, 2),
            },
        )
        report = {
            "shot": shot["id"],
            "label": label,
            "status": "built",
            "take": number,
            "pass": result["pass"],
            "scope": scope,
            "replacedAnswers": replaced,
            "check": str(work / "check.json"),
            "files": files,
            "note": note,
            "seconds": round(time.time() - started, 2),
            **({"withheld": str(work / "render")} if withheld else {}),
        }
        reports.append(report)
        if withheld:
            log(f"{label}: 照合 NG なので案にしません（絵は {work / 'render'}、--keep-ng で案にする）。{note}")
        else:
            log(f"{label}: 案{number} {note}（{report['seconds']} 秒）")
    return reports

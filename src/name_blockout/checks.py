# SPDX-License-Identifier: GPL-3.0-or-later
"""要求の点検: rule-based checks of what a shot's instruction says, before
anything is modelled. No AI: the same instruction gives the same findings.

Each finding has a code, a level (error: cannot be built as said / warn:
contradicts itself or its neighbours / info: left open, a guess will be
made), where it is, the words for people, and for the open ones a question
with choices. The AI (or the name tool) asks one or two at a time
(`pick_questions`), answers go to the requirement (requirement.py), and the
check runs again on what changed.
"""

from __future__ import annotations

import json
from pathlib import Path

from .assets import allowed_licenses, license_problem, object_asset, read_assets
from .camera import DEFAULT_HEIGHT_M, CameraError, fit_camera, hint_differences
from .far import panorama_width_needed
from .imagesize import image_size
from .instruction import frame_of, pixels
from .locate import OUTSIDE, areas_of
from .look import KEY_LABELS, PLACES, indoor_words, lighting, norths_for_key, setting_of
from .materials import DEFAULT, LIBRARY, guess
from .people import WIDE_SHARE, people_of
from .plan import folder_of, instruction_dir, targets, vanishing_axes
from .shapes import KINDS, NOT_KINDS, kind_of
from .sizes import usual_size
from .solve import DEFAULT_FIGURE_M, camera_height_from_figure, fit_box
from .town import KIND_LABELS as TOWN_LABELS
from .town import KINDS as TOWN_KINDS
from .town import REACH_M as TOWN_REACH_M
from .town import seen_reach
from .vec import box_iou, point_line_distance

# Where an eye can be, indoors (floor to under the ceiling) and out (the ground to a high roof), in metres.
EYE_HEIGHTS = {"indoor": (0.1, 2.6), "outdoor": (0.05, 60.0)}
SETTING_WORDS = {"indoor": "屋内", "outdoor": "屋外"}

LEVELS = ("error", "warn", "info")
TIMES = ["dawn", "morning", "noon", "afternoon", "evening", "dusk", "night"]
TIME_LABELS = {"dawn": "明け方", "morning": "朝", "noon": "昼", "afternoon": "午後", "evening": "夕方", "dusk": "日暮れ", "night": "夜"}
WEATHER_LABELS = {"clear": "晴れ", "cloudy": "くもり", "overcast": "どんより", "rain": "雨", "snow": "雪", "fog": "霧", "haze": "かすみ"}


def finding(code, level, shot, path, message, question=None) -> dict:
    out = {"code": code, "level": level, "shot": shot["id"], "label": shot.get("label", shot["id"]), "path": path, "message": message}
    if question:
        out["question"] = question
    return out


def question(text: str, options: list[tuple[str, dict | None]], recommended: int = 0, why: str = "") -> dict:
    """A multiple-choice question: each option sets values (path → value) or nothing (おまかせ: the guess stands)."""
    return {
        "text": text,
        "options": [{"label": label, "set": values} for label, values in options],
        "recommended": recommended,
        **({"why": why} if why else {}),
    }


def _bigrams(text: str) -> set[str]:
    t = "".join(ch for ch in text if not ch.isspace())
    return {t[i : i + 2] for i in range(len(t) - 1)}


def _shot_words(shot: dict) -> str:
    intent = shot.get("intent") or {}
    scene = intent.get("scene") or {}
    scene_words = " ".join(str(v) for v in scene.values()) if isinstance(scene, dict) else str(scene)
    return " ".join(
        [str(intent.get(k) or "") for k in ("brief", "pageMemo")] + [scene_words] + [str(v) for v in intent.get("dialogue") or []]
    )


def guess_places(data: dict, shot: dict, places: list) -> list[str]:
    """The place 素材 a shot most likely is in, best first: the one its words name (the page's memo, the scene, the
    lines: 「局長」 for NEKTAR局長室), and the one the shot before it on the same page is in."""
    words = _bigrams(_shot_words(shot))
    before = None
    for other in data.get("shots") or []:
        if other is shot or other.get("id") == shot.get("id"):
            break
        if other.get("page") == shot.get("page") and (other.get("place") or {}).get("asset"):
            before = other["place"]["asset"]

    def score(a) -> float:
        name = _bigrams(a.name)
        return 3.0 * len(name & words) / max(1, len(name)) + (2.0 if a.name == before else 0.0)

    ranked = sorted(places, key=lambda a: -score(a))
    return [a.name for a in ranked]


def guess_area(shot: dict, areas: list[dict]) -> int:
    """The option to recommend for where a shot's camera stands: the area its words name, else おまかせ (the last)."""
    words = _shot_words(shot)
    for i, a in enumerate(areas):
        if a["name"] and a["name"] in words:
            return i
    return len(areas) + 1


#: The things a shot's words can name that the rough then shows as a thing of its own (a prop, not the setting: 家 in
#: 叔母の家 is the place). r5: a van named in the lines (「早く乗ってください」) and in the work's brief stood in no
#: picture, and the check of the eye level and vanishing points said OK.
PROP_KINDS = ("van", "car", "truck", "bus", "sofa", "chair", "table", "bed", "shelf", "cabinet", "tv", "bench", "counter", "stairs")
VEHICLE_KINDS = ("van", "truck", "bus", "car")
#: Words that put someone in or at a vehicle without naming it: the work's own vehicle (its brief), else a car.
IN_VEHICLE_WORDS = ("車中", "車内", "運転席", "助手席", "後部座席")
RIDE_WORDS = ("乗っ", "乗る", "乗り", "乗れ", "乗せ", "車中", "車内", "運転", "発車", "出発", "発進")
#: Words that bring someone in from elsewhere over a screen (a call, a broadcast): the place's screen (tv), when its
#: words name no other (r11: the director talking from a screen on the living room's wall, out of two panels: the
#: scene's 「局長の連絡」 named no screen).
CALL_WORDS = ("連絡", "通信", "通話", "中継", "テレビ電話", "ビデオ通話", "映っ", "映る", "映し")


def _kinds_in(text: str) -> dict[str, str]:
    for word in NOT_KINDS:
        text = text.replace(word, " ")
    found: dict[str, str] = {}
    for kind in PROP_KINDS:
        words = [w for w in KINDS[kind] if w in text]
        if words:
            found[kind] = max(words, key=len)
    # 車 inside バン's own words (救急車) is the van, not a second car.
    if "car" in found and any(k in found for k in VEHICLE_KINDS if k != "car") and found["car"] == "車":
        del found["car"]
    return found


def own_words(shot: dict) -> str:
    """A shot's own words (its brief, its lines), not its page's memo or its scene shared with other panels."""
    intent = shot.get("intent") or {}
    return " ".join([str(intent.get("brief") or "")] + [str(v) for v in intent.get("dialogue") or []])


def named_things(data: dict, shot: dict) -> list[tuple[str, str]]:
    """The props a shot's words name (kind, word) that its objects do not hold: its lines, its scene, its page's memo;
    a ride (乗って, 車中) the work's vehicle (the first its brief names)."""
    words = _shot_words(shot)
    found = _kinds_in(words)
    generic = found.get("car") == "車" and not any(k in found for k in VEHICLE_KINDS if k != "car")
    if generic or (not any(k in found for k in VEHICLE_KINDS) and any(w in words for w in RIDE_WORDS)):
        # 車 alone, or a ride: the work's own vehicle when its brief names one (逃亡用バン).
        brief = _kinds_in(str((data.get("work") or {}).get("worldBrief") or ""))
        kind = next((k for k in VEHICLE_KINDS if k in brief), "car")
        found.pop("car", None)
        found[kind] = brief.get(kind, KINDS[kind][0])
    if "tv" not in found and any(w in words for w in CALL_WORDS):
        found["tv"] = "画面"
    held = {kind_of(o) for o in shot.get("objects") or []} | set(shot.get("unseen") or [])
    return [(k, w) for k, w in found.items() if k not in held]


def thing_box(shot: dict, frame) -> list[float] | None:
    """Where the rough draws a thing (mm on the paper): its largest group that is not a person nor the whole picture;
    None when there is none (the author marks it in the name)."""
    groups = [g for g in (shot.get("rough") or {}).get("groupsMm") or [] if len(g) == 4]
    if not groups:
        return None
    people = [p.box for p in people_of(shot, frame)]

    def a_person(g) -> bool:
        a, b = frame.px((g[0], g[1])), frame.px((g[2], g[3]))
        return any(box_iou((a[0], a[1], b[0], b[1]), q) > 0.5 for q in people)

    def area(g) -> float:
        return (g[2] - g[0]) * (g[3] - g[1])

    # (Not a group as wide as the rough's whole picture: people, stairs and a van all in one.)
    things = [g for g in groups if not a_person(g) and (g[2] - g[0]) <= WIDE_SHARE * (frame.box[2] - frame.box[0])]
    return [round(float(v), 2) for v in max(things, key=area)] if things else None


def check_shot(data: dict, shot: dict, base: Path | None = None) -> list[dict]:
    base = base or Path.cwd()
    out: list[dict] = []
    intent = shot.get("intent") or {}
    if intent.get("none"):
        return out
    frame = frame_of(shot["frame"])

    # --- the frame --------------------------------------------------------------------------
    given = shot["frame"].get("sizePx")
    if given and tuple(given) != pixels(frame.box, frame.dpi):
        out.append(
            finding(
                "frame.size",
                "error",
                shot,
                "frame.sizePx",
                f"絵の大きさ {given} が boxMm と dpi から計算した {list(pixels(frame.box, frame.dpi))} と合いません",
            )
        )

    # --- the ruler and the camera ------------------------------------------------------------
    ruler = shot.get("ruler")
    word = intent.get("camera")
    camera = None
    if not ruler or not ruler.get("horizonMm"):
        if not word:
            out.append(
                finding(
                    "camera.none",
                    "info",
                    shot,
                    "ruler",
                    "透視の定規もカメラの言葉もありません。目の高さのカメラで仮に組みます",
                    question(
                        "このコマのカメラは？",
                        [
                            ("目の高さ", {"intent.camera": "eye"}),
                            ("あおり（見上げ）", {"intent.camera": "low"}),
                            ("俯瞰（見下ろし）", {"intent.camera": "high"}),
                            ("おまかせ", None),
                        ],
                        0,
                        "定規があればそこから決まります。ネームで定規を引くのがいちばん確か",
                    ),
                )
            )
    else:
        points = int(ruler.get("points", 0))
        vanishing = ruler.get("vanishingMm") or []
        if points != len(vanishing):
            out.append(finding("ruler.count", "error", shot, "ruler.points", f"{points} 点透視なのに消失点が {len(vanishing)} 個あります"))
        a, b = ruler["horizonMm"]
        for i, v in enumerate(vanishing[:2]):
            off = point_line_distance(v, a, b)
            if off > 0.5:
                out.append(
                    finding(
                        "ruler.off-horizon",
                        "error",
                        shot,
                        f"ruler.vanishingMm/{i}",
                        f"消失点 {i + 1} がアイレベルから {off:.1f}mm 離れています（1・2 はアイレベルの上）",
                    )
                )
        try:
            camera = fit_camera(shot, frame)
        except CameraError as error:
            out.append(finding("camera.unsolvable", "error", shot, "ruler", str(error)))
        if camera:
            lens = camera.lens_mm
            if camera.lens_from_points and lens < 12:
                out.append(
                    finding(
                        "camera.wide",
                        "warn",
                        shot,
                        "ruler.vanishingMm",
                        f"消失点どうしが近く、レンズ {lens:.0f}mm の強い広角になります（端が大きくゆがむ）。消失点を離すと自然に",
                    )
                )
            if camera.lens_from_points and lens > 300:
                out.append(
                    finding(
                        "camera.tele",
                        "warn",
                        shot,
                        "ruler.vanishingMm",
                        f"消失点が遠く、レンズ {lens:.0f}mm の望遠になります（奥行きがつぶれる）",
                    )
                )
            rows = camera.horizon_rows()
            mid = (rows[0] + rows[1]) / 2 / frame.height
            looking = camera.tilt_deg
            if word == "low" and (mid < 0.4 or looking > 1):
                out.append(
                    finding(
                        "camera.word-low",
                        "warn",
                        shot,
                        "intent.camera",
                        f"「あおり」なのに、アイレベルがコマの上から {mid * 100:.0f}%{'・見下ろし' if looking > 1 else ''}です（あおりならアイレベルは下の方）",
                    )
                )
            if word == "high" and (mid > 0.6 or looking < -1):
                out.append(
                    finding(
                        "camera.word-high",
                        "warn",
                        shot,
                        "intent.camera",
                        f"「俯瞰」なのに、アイレベルがコマの上から {mid * 100:.0f}%{'・見上げ' if looking < -1 else ''}です（俯瞰ならアイレベルは上の方か外）",
                    )
                )
            for diff in hint_differences(camera, (shot.get("camera") or {}).get("hint")):
                out.append(
                    finding(
                        "camera.hint",
                        "error",
                        shot,
                        f"camera.hint.{diff['field']}",
                        f"指示を書いた道具のカメラの計算（{diff['field']} = {diff['hint']}）と、定規から name-blockout が計算した値（{diff['ours']}）が合いません",
                    )
                )
            axes = (shot.get("place") or {}).get("axes") or []
            if len(axes) >= 2 and camera.points >= 2:
                got = vanishing_axes(camera, targets(shot, frame)["vanishingPx"])[1]
                if got and got != axes[1]:
                    out.append(
                        finding(
                            "place.axes",
                            "error",
                            shot,
                            "place.axes/1",
                            f"消失点 2 の向きが場所の {axes[1]} と合いません（消失点 1 を {axes[0]} にすると、2 は {got}）",
                        )
                    )

    cam_cfg = shot.get("camera") or {}
    # --- the camera's height ----------------------------------------------------------------
    figures = shot.get("figures") or []
    if camera and "heightM" not in cam_cfg and "positionM" not in cam_cfg:
        setting, _ = setting_of(shot)
        low, high = EYE_HEIGHTS[setting]
        options = []
        odd = []  # estimates no eye could be at here (a 物 drawn small, or the eye level drawn off)
        for fig in figures:
            if fig.get("cut"):
                continue
            h = camera_height_from_figure(camera, frame.px_box(fig["shapeMm"]), float(fig.get("heightM") or DEFAULT_FIGURE_M))
            if h is not None and 0.05 < h < 200:
                source = f"人物「{fig.get('name') or fig['id']}」の大きさから"
                if low <= h <= high:
                    options.append((f"{round(h, 2)}m（{source}）", {"camera.heightM": round(h, 2)}))
                else:
                    odd.append((round(h, 2), source))
                break
        from_things = height_from_things(camera, shot, frame)
        if from_things is not None:
            h, names = from_things
            source = f"{'・'.join(names)}のふつうの大きさから"
            if low <= h <= high:
                options.append((f"{h}m（{source}）", {"camera.heightM": h}))
            else:
                odd.append((h, source))
        for h, source in odd:
            out.append(
                finding(
                    "camera.height-odd",
                    "warn",
                    shot,
                    "camera.heightM",
                    f"{source}だとカメラは {h}m になり、{SETTING_WORDS[setting]}の目の高さ（{low}〜{high}m）から外れます。"
                    "描いた大きさか、アイレベルの位置を確かめてください",
                )
            )
        hints = "、".join(label for label, _ in options)
        options += [
            ("1.5m（立った人の目）", {"camera.heightM": 1.5}),
            ("1.1m（座った人の目）", {"camera.heightM": 1.1}),
            ("0.3m（地面すれすれ）", {"camera.heightM": 0.3}),
            ("おまかせ", None),
        ]
        out.append(
            finding(
                "camera.height",
                "info",
                shot,
                "camera.heightM",
                f"カメラの高さが決まっていません。仮に {DEFAULT_HEIGHT_M}m で組みます" + (f"（目安: {hints}）" if hints else ""),
                question(
                    "カメラ（目）の高さは？",
                    options[:4],
                    0,
                    "アイレベル（地平線）はいつもカメラの高さを通ります。高さを変えると場の大きさが変わります",
                ),
            )
        )
    elif camera and cam_cfg.get("heightM") is not None:
        for fig in figures:
            if fig.get("cut"):
                continue
            height = float(fig.get("heightM") or DEFAULT_FIGURE_M)
            h = camera_height_from_figure(camera, frame.px_box(fig["shapeMm"]), height)
            given_h = float(cam_cfg["heightM"])
            if h is not None and abs(h - given_h) > max(0.15, 0.15 * given_h):
                out.append(
                    finding(
                        "figure.height",
                        "info",
                        shot,
                        f"figures/{fig['id']}",
                        f"人物「{fig.get('name', fig['id'])}」（{height}m）の大きさからはカメラの高さ {h:.2f}m ですが、{given_h}m と指示されています"
                        "（漫画の表現で人物の大きさを変えているなら、このままでかまいません）",
                        question(
                            f"「{fig.get('name', fig['id'])}」とカメラの高さ、どちらに合わせますか？",
                            [
                                (f"カメラは {given_h}m のまま（人物は表現の大きさ）", None),
                                (f"カメラを {h:.2f}m に", {"camera.heightM": round(h, 2)}),
                            ],
                            0,
                        ),
                    )
                )

    # --- things -----------------------------------------------------------------------------
    box = (0.0, 0.0, frame.width, frame.height)
    assets_dir = folder_of(data, "assets", base)
    # All of them (also those whose license is not allowed: a shot naming one is told so, not that it is missing).
    assets, asset_problems = read_assets(assets_dir, usable_only=False) if assets_dir else ([], [])
    allowed = allowed_licenses(assets_dir) if assets_dir else frozenset()
    for problem in asset_problems:
        out.append(finding("assets.read", "warn", shot, "folders.assets", problem))
    named_assets = []
    for i, obj in enumerate(shot.get("objects") or []):
        region = frame.px_box(obj["shapeMm"])
        if box_iou(region, box) == 0:
            out.append(finding("object.outside", "warn", shot, f"objects/{i}", f"物「{obj['label']}」の範囲がコマの絵の外です"))
        if assets_dir and object_asset(obj, assets):
            named_assets.append((f"objects/{i}/asset", object_asset(obj, assets)))
        if obj.get("asset") and assets_dir and not object_asset(obj, assets):
            out.append(
                finding(
                    "object.asset",
                    "error",
                    shot,
                    f"objects/{i}/asset",
                    f"物「{obj['label']}」の素材「{obj['asset']}」が素材.json にありません",
                )
            )
        if camera and camera.mode == "level" and obj.get("onGround", True):
            rows = camera.horizon_rows()
            cx = (region[0] + region[2]) / 2
            horizon = rows[0] + (rows[1] - rows[0]) * cx / frame.width
            if region[3] < horizon - 1:
                out.append(
                    finding(
                        "object.above-horizon",
                        "warn",
                        shot,
                        f"objects/{i}",
                        f"物「{obj['label']}」の範囲がアイレベルより上で終わっています。地面に置く物ならアイレベルより下まで届くはず（宙の物なら onGround=false）",
                        question(
                            f"「{obj['label']}」は宙にある物？",
                            [
                                ("宙にある（看板・照明など）", {f"objects/{obj['id']}/onGround": False}),
                                ("地面に置く（範囲を描き直す）", None),
                            ],
                            0,
                        ),
                    )
                )

    # --- things the words name -----------------------------------------------------------------
    for kind, word in named_things(data, shot):
        # Named in its own lines (乗って for a vehicle too), or the shot has no words of its own to say otherwise:
        # most likely in the picture; only in the page's memo or the scene (shared with the other panels) while its
        # own lines talk of something else: most likely not.
        own = own_words(shot)
        mine = not own.strip() or word in own or (kind in VEHICLE_KINDS and any(w in own for w in RIDE_WORDS))
        box = thing_box(shot, frame)
        if box:
            x0, y0, x1, y1 = box
            put = (
                "写る（ラフのいちばん大きな物のまとまりに置く）",
                {f"objects/+{kind}": {"label": word, "shapeMm": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}},
            )
        else:
            # The rough is one group (or only people): where the thing is, only the author can say.
            put = (f"写る（ネームで「{word}」を囲って名前を付ける）", None)
        out.append(
            finding(
                "object.named",
                "info",
                shot,
                f"objects/+{kind}",
                f"言葉に「{word}」がありますが、物の指定にありません（場所の素材になければ絵に出ません）",
                question(
                    f"「{word}」はこのコマに写る？",
                    [put, ("写らない・場所の素材にある", {f"objects/+{kind}": False})],
                    0 if mine else 1,
                    "ネームで物を囲って名前を付けると、置き場所がいちばん確かです",
                ),
            )
        )

    # --- the place --------------------------------------------------------------------------
    place = shot.get("place") or {}
    place_found = None
    if place.get("asset"):
        found = place_found = next((a for a in assets if a.kind == "place" and a.name == place["asset"]), None)
        if found:
            named_assets.append(("place.asset", found))
        if assets_dir and not found:
            out.append(finding("place.asset", "error", shot, "place.asset", f"場所「{place['asset']}」が素材.json にありません"))
        elif not cam_cfg.get("positionM"):
            areas = areas_of(found) if found else []
            spot = cam_cfg.get("spot")
            where = f"「{spot}」の中で" if spot else "場所の中から"
            out.append(
                finding(
                    "place.position",
                    "info",
                    shot,
                    "camera.spot",
                    f"場所「{place['asset']}」の中のカメラの位置は、道具が{where}選びます（床・壁・見える物から。俯瞰図で確かめて、違えば直す）",
                    question(
                        "このコマはどこから見る？",
                        [(a["name"], {"camera.spot": a["name"]}) for a in areas]
                        + [(f"{OUTSIDE}（{'・'.join(a['name'] for a in areas)}の外）", {"camera.spot": OUTSIDE})]
                        + [("おまかせ（道具が選ぶ）", None)],
                        guess_area(shot, areas),
                        "道具は場所の中を床・壁・見える物から探します。どの部屋か（中か外か）だけ決めると、ネームに近くなります",
                    )
                    if areas and not spot
                    else None,
                )
            )
    elif not (intent.get("brief") or "").strip():
        ranked = guess_places(data, shot, [a for a in assets if a.kind == "place"])
        # In a car (車中) with no place of a car: not the house the page was in (r7: the page's last panel, in the
        # van, drawn in 叔母の家's garden).
        aboard = any(w in _shot_words(shot) for w in IN_VEHICLE_WORDS) and not any("車" in n for n in ranked)
        out.append(
            finding(
                "place.none",
                "info",
                shot,
                "place",
                "場所が決まっていません（素材も言葉もない）" + ("。言葉は車の中で、車の中の場所の素材はありません" if aboard else ""),
                question(
                    "このコマの場所は？",
                    [(name, {"place.asset": name}) for name in ranked] + [("新しい場所（言葉で書く）", None)],
                    len(ranked) if aboard else 0,
                    "車の中の絵は、家などの場所の素材からは作れません" if aboard else "",
                )
                if ranked
                else None,
            )
        )

    # --- what lies round the place ----------------------------------------------------------
    around = shot.get("surroundings")
    if around is not None and around.get("kind") not in TOWN_KINDS:
        out.append(
            finding(
                "surroundings.kind",
                "error",
                shot,
                "surroundings.kind",
                f"まわり（surroundings.kind）が「{around.get('kind')}」です（town か open）",
            )
        )
    elif (
        around is None
        and not (place_found is not None and place_found.surroundings)
        and camera is not None
        and setting_of(shot)[0] == "outdoor"
        and (place.get("asset") or shot.get("objects"))
        and seen_reach(camera) < TOWN_REACH_M
    ):
        # Looking down, the horizon is out of the picture: no far layer shows, and the ground past the place is
        # all there is beyond it.
        out.append(
            finding(
                "surroundings.open",
                "info",
                shot,
                "surroundings.kind",
                "見下ろしの絵で、場所の向こうの地面に何があるか決まっていません。何も置かず、白い地面のままにします",
                question(
                    "場所のまわりには何がありますか？",
                    [(TOWN_LABELS[k], {"surroundings.kind": k}) for k in TOWN_KINDS],
                    0,
                    "アイレベルがコマの外なので遠景は出ません。場所の向こうは地面だけが見えます。"
                    "場所の素材.json に surroundings を書くと、その場所の屋外のコマ全部に効きます",
                ),
            )
        )

    # --- the far layers ---------------------------------------------------------------------
    for i, layer in enumerate(shot.get("far") or []):
        if layer.get("kind") != "panorama":
            continue
        found = next((a for a in assets if a.name == (layer.get("asset") or "")), None)
        if not layer.get("asset") or (assets_dir and not found):
            panoramas = [a.name for a in assets if a.kind == "panorama" and not license_problem(a, allowed)]
            out.append(
                finding(
                    "far.asset",
                    "warn",
                    shot,
                    f"far/{i}/asset",
                    f"遠景の全天球の画像「{layer.get('asset', '')}」が素材.json にありません（画像なしで組みます）",
                    question(
                        "遠景をどうしますか？",
                        [(name, {f"far/{i}/asset": name}) for name in panoramas[:3]] + [("全天球の画像なし（白い空のまま）", None)],
                        0,
                    )
                    if panoramas
                    else None,
                )
            )
            continue
        if found is None:
            continue
        if found.kind != "panorama":
            out.append(
                finding(
                    "far.asset",
                    "warn",
                    shot,
                    f"far/{i}/asset",
                    f"素材「{found.name}」は全天球の画像（kind panorama）ではありません（画像なしで組みます）",
                )
            )
            continue
        named_assets.append((f"far/{i}/asset", found))
        size = image_size(Path(assets_dir) / found.file) if assets_dir else None
        if size and camera:
            preview = float((shot.get("render") or {}).get("previewDpi") or 150.0)
            for name, dpi, level in (("下見", min(preview, frame.dpi), "warn"), ("本番", frame.dpi, "info")):
                need = panorama_width_needed(camera.focal_px * dpi / frame.dpi)
                if size[0] < need:
                    out.append(
                        finding(
                            "far.resolution",
                            level,
                            shot,
                            f"far/{i}/asset",
                            f"全天球の画像「{found.name}」は幅 {size[0]}px です。{name}（{dpi:g}dpi）でこのレンズなら幅 {need}px 要るので、遠景が粗く見えます",
                        )
                    )
                    break

    # --- the licenses of the 素材 this shot uses ------------------------------------------------
    for path, asset in named_assets:
        problem = license_problem(asset, allowed)
        if problem:
            out.append(finding("asset.license", "warn", shot, path, problem + "。代わりに箱（遠景なら画像なし）で組みます"))
        elif asset.license is None and (asset.by or "").upper() != "AI":
            out.append(
                finding(
                    "asset.license-unknown",
                    "info",
                    shot,
                    path,
                    f"素材「{asset.name}」のライセンスが書かれていません。自分で作ったものとして使います"
                    "（配布されている素材なら、素材.json に license と source を）",
                )
            )

    # --- the look (development) ---------------------------------------------------------------
    if shot.get("stage") == "develop":
        look = shot.get("look") or {}
        if not look.get("timeOfDay"):
            out.append(
                finding(
                    "look.time",
                    "warn",
                    shot,
                    "look.timeOfDay",
                    "開発（本番の作画）に進むのに、時間帯が決まっていません（光と影が決まらない）",
                    question(
                        "時間帯は？",
                        [
                            ("昼", {"look.timeOfDay": "noon"}),
                            ("夕方", {"look.timeOfDay": "evening"}),
                            ("夜", {"look.timeOfDay": "night"}),
                            ("朝", {"look.timeOfDay": "morning"}),
                        ],
                        0,
                    ),
                )
            )
        if not look.get("weather"):
            out.append(finding("look.weather", "info", shot, "look.weather", "天気が決まっていません。晴れで組みます"))
        out += _look_findings(shot, look, camera)
    return out


SEASONS = [("春分（3月21日）", "03-21"), ("夏至（6月21日）", "06-21"), ("秋分（9月23日）", "09-23"), ("冬至（12月22日）", "12-22")]


def _look_findings(shot: dict, look: dict, camera) -> list[dict]:
    """The development's look: what the light still needs (place, date, north), whether the sun comes from the side
    the author asked for, and the things without a material."""
    out = []
    word = look.get("timeOfDay")
    setting, _ = setting_of(shot)
    key = (look.get("light") or {}).get("key")
    if not look.get("setting"):
        words = indoor_words(shot)
        if words:
            out.append(
                finding(
                    "look.setting",
                    "info",
                    shot,
                    "look.setting",
                    f"屋内か屋外か決まっていません。{'・'.join(words[:3])} から屋内として、床と室内の明かりで組みます",
                    question("このコマは？", [("屋内", {"look.setting": "indoor"}), ("屋外", {"look.setting": "outdoor"})], 0),
                )
            )
    if setting == "indoor":
        if key not in ("window", "interior", "street", "front", "back", "side-left", "side-right", "top"):
            out.append(
                finding(
                    "look.indoor-key",
                    "info",
                    shot,
                    "look.light.key",
                    "屋内の明かりが決まっていません。天井の明かり（上からやわらかく）で照らします",
                    question(
                        "明かりは？",
                        [(KEY_LABELS[k], {"look.light.key": k}) for k in ("interior", "window", "street")],
                        0,
                    ),
                )
            )
        return out + _material_findings(shot, look)
    if word and word != "night":
        if not look.get("location"):
            out.append(
                finding(
                    "look.location",
                    "info",
                    shot,
                    "look.location",
                    "場所（緯度・経度）が決まっていません。東京で太陽の位置を出します",
                    question(
                        "どこの太陽？",
                        [(name, {"look.location": {"latDeg": lat, "lonDeg": lon}}) for name, (lat, lon) in PLACES.items()],
                        0,
                    ),
                )
            )
        if not look.get("date"):
            out.append(
                finding(
                    "look.date",
                    "info",
                    shot,
                    "look.date",
                    "日付（季節）が決まっていません。春分で太陽の高さを出します",
                    question("季節は？", [(label, {"look.date": value}) for label, value in SEASONS], 0),
                )
            )
    if camera is not None and (word or (look.get("light") or {}).get("key")):
        light, _ = lighting(look, camera.heading_deg)
        sun = light.get("sun")
        if sun and word and key in KEY_LABELS and key != "top" and sun["strength"] and sun["side"] != key:
            norths = norths_for_key(key, camera.heading_deg, sun["azimuthDeg"])
            out.append(
                finding(
                    "look.key",
                    "warn",
                    shot,
                    "look.north",
                    f"光は「{KEY_LABELS[key]}」の指示ですが、この時間・場所の向きでは太陽は{KEY_LABELS[sun['side']]}です",
                    question(
                        "どちらに合わせますか？",
                        [(f"北の向きを {n} に（太陽が{KEY_LABELS[key]}）", {"look.north": n}) for n in norths[:2]]
                        + [(f"太陽のまま（{KEY_LABELS[sun['side']]}）", None)],
                        0,
                    ),
                )
            )
        elif sun and word and not look.get("north") and sun["strength"]:
            options = []
            for side in ("side-right", "side-left", "back", "front"):
                found = norths_for_key(side, camera.heading_deg, sun["azimuthDeg"])
                if found and found[0] not in [o[1]["look.north"] for o in options]:
                    options.append((f"日差しを{KEY_LABELS[side]}", {"look.north": found[0]}))
            out.append(
                finding(
                    "look.north",
                    "info",
                    shot,
                    "look.north",
                    f"北の向きが決まっていません。+Y を北として、太陽は{KEY_LABELS[sun['side']]}です",
                    question("日差しはどちらから？", options[:4], 0) if options else None,
                )
            )
    return out + _material_findings(shot, look)


def _material_findings(shot: dict, look: dict) -> list[dict]:
    """Materials named that the library lacks, and the things without one."""
    out = []
    given = {m["target"]: m["material"] for m in (look.get("materials") or [])}
    for target, name in given.items():
        if name not in LIBRARY:
            out.append(
                finding(
                    "look.material-unknown",
                    "warn",
                    shot,
                    f"look.materials/{target}",
                    f"材質「{name}」はライブラリにありません（{'・'.join(LIBRARY)}）",
                )
            )
    open_things = [o for o in shot.get("objects") or [] if o["id"] not in given]
    if open_things:
        first = open_things[0]
        guessed = guess(first.get("label", "")) or DEFAULT
        others = [n for n in ("コンクリート", "木", "金属", "白壁") if n != guessed][:2]
        out.append(
            finding(
                "look.materials",
                "info",
                shot,
                "look.materials",
                "材質が決まっていない物: " + "・".join(f"{o['label']}（仮に{guess(o.get('label', '')) or DEFAULT}）" for o in open_things),
                question(
                    f"「{first['label']}」の材質は？",
                    [(name, {f"look.materials/{first['id']}": name}) for name in [guessed, *others]],
                    0,
                ),
            )
        )
    return out


def height_from_things(camera, shot: dict, frame):
    """The camera height that gives the marked things their usual sizes (the whole scene scales with it), if any have one."""
    import statistics

    ratios, names = [], []
    for obj in shot.get("objects") or []:
        usual = None if obj.get("sizeM") else usual_size(obj["label"])
        if not usual or not obj.get("onGround", True):
            continue
        placed = fit_box(camera, frame.px_box(obj["shapeMm"]), prior=usual)
        if placed.iou < 0.8:
            continue
        got = (placed.size[0] * placed.size[1] * placed.size[2]) ** (1 / 3)
        want = (usual[0] * usual[1] * usual[2]) ** (1 / 3)
        ratios.append(want / got)
        names.append(obj["label"])
    if not ratios:
        return None
    h = round(camera.position[2] * statistics.median(ratios), 2)
    return (h, names) if 0.05 < h < 500 else None


def check_sequence(data: dict) -> list[dict]:
    """Across shots: the same place next to each other should agree on its time and weather."""
    out = []
    shots = sorted(data["shots"], key=lambda s: (s.get("page", 0), s.get("order", 0)))
    for before, after in zip(shots, shots[1:]):
        pa, pb = (before.get("place") or {}).get("asset"), (after.get("place") or {}).get("asset")
        if not pa or pa != pb:
            continue
        la, lb = before.get("look") or {}, after.get("look") or {}
        for key, labels in (("timeOfDay", TIME_LABELS), ("weather", WEATHER_LABELS)):
            if la.get(key) and lb.get(key) and la[key] != lb[key]:
                out.append(
                    finding(
                        f"sequence.{key}",
                        "warn",
                        after,
                        f"look.{key}",
                        f"前のコマ（{before.get('label', before['id'])}）と同じ場所「{pa}」なのに、{'時間帯' if key == 'timeOfDay' else '天気'}が {labels.get(la[key], la[key])} → {labels.get(lb[key], lb[key])} です（時間が飛ぶなら構いません）",
                    )
                )
    return out


def check_instruction(data: dict, instruction_path=None) -> list[dict]:
    base = instruction_dir(instruction_path)
    out = []
    for shot in data["shots"]:
        out += check_shot(data, shot, base)
    out += check_sequence(data)
    order = {level: i for i, level in enumerate(LEVELS)}
    return sorted(out, key=lambda f: (order[f["level"]], data["shots"].index(next(s for s in data["shots"] if s["id"] == f["shot"]))))


def pick_questions(findings: list[dict], count: int = 2, answered: set[str] | None = None) -> list[dict]:
    """The next questions to ask (one or two at a time; errors and contradictions first; not what was answered)."""
    answered = answered or set()
    out = []
    for f in findings:
        if "question" not in f:
            continue
        key = f"{f['shot']}:{f['path']}"
        if key in answered:
            continue
        out.append({**f["question"], "shot": f["shot"], "label": f["label"], "path": f["path"], "code": f["code"]})
        if len(out) >= count:
            break
    return out


#: The questions one answer can settle for a whole scene: where the camera is in the place, how high the eye is,
#: what lies round the place. (Whether a thing shows is each panel's own.)
BUNDLED = ("place.position", "camera.height", "surroundings.open")


def bundles(data: dict, findings: list[dict], answered: set[str] | None = None) -> list[dict]:
    """The same question asked of several panels of one scene in one place, as one to answer for all of them (an
    instruction of 22 panels asked 37 questions one panel at a time, and one was answered in forty rounds): the
    questions of BUNDLED not yet answered, by their scene and place, each with the panels it stands for and the
    options all of them offer (the recommended one: what most of them recommend). Only where two panels or more
    share it; in the instruction's order."""
    answered = answered or set()
    shots = {s["id"]: s for s in data.get("shots") or []}
    groups: dict[tuple, list[dict]] = {}
    for f in findings:
        if f.get("code") not in BUNDLED or "question" not in f or f"{f['shot']}:{f['path']}" in answered:
            continue
        shot = shots.get(f["shot"]) or {}
        scene = ((shot.get("intent") or {}).get("scene") or {}).get("title") or ""
        place = (shot.get("place") or {}).get("asset") or ""
        groups.setdefault((f["code"], f["path"], scene, place), []).append(f)
    out = []
    for (code, path, scene, place), found in groups.items():
        if len(found) < 2:
            continue

        def key(option: dict) -> str:
            return json.dumps([option["label"], option["set"]], ensure_ascii=False, sort_keys=True)

        offered = [{key(q) for q in f["question"]["options"]} for f in found]
        shared = [o for o in found[0]["question"]["options"] if all(key(o) in keys for keys in offered)]
        if len(shared) < 2:
            continue
        votes: dict[str, int] = {}
        for f in found:
            options = f["question"]["options"]
            picked = options[min(f["question"].get("recommended", 0), len(options) - 1)]
            votes[key(picked)] = votes.get(key(picked), 0) + 1
        best = max((votes.get(key(o), 0), -i) for i, o in enumerate(shared))
        out.append(
            {
                "code": code,
                "path": path,
                "scene": scene,
                "place": place,
                "shots": [f["shot"] for f in found],
                "labels": [f["label"] for f in found],
                "text": found[0]["question"]["text"],
                "options": shared,
                "recommended": -best[1],
            }
        )
    return out


def is_buildable(findings: list[dict], shot_id: str) -> bool:
    return not any(f["level"] == "error" and f["shot"] == shot_id for f in findings)


__all__ = ["check_instruction", "check_shot", "check_sequence", "pick_questions", "bundles", "is_buildable", "TIMES"]

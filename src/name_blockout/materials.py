# SPDX-License-Identifier: GPL-3.0-or-later
"""The material library: each material pairs how it is in 3D with how a manga
draws it. A development render takes the light from the 3D side (which faces
are lit, where shadows fall) and draws with the manga side:

- tone: the screen tone of its lit faces (0 white … 1 black, as a density);
- shadowTone: of its faces in shadow (form and cast shadows);
- beta: drawn solid black (ベタ) instead of toned (dark paint, tyres, glass at night);
- lines: "outline" (only its edges) or "detail" (the pen goes into it: wood
  grain, tiles; for whoever finishes it, a note for now).

Things are matched to a material by look.materials (the author's), else by
the words of their names (GUESSES), else DEFAULT.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Material:
    name: str
    #: 3D: the base colour as a grey (0 black … 1 white) and how rough (0 mirror … 1 matte).
    grey: float
    roughness: float
    tone: float
    shadowTone: float
    beta: bool = False
    lines: str = "outline"
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


LIBRARY = {
    m.name: m
    for m in (
        Material("白壁", 0.85, 0.9, 0.0, 0.3, note="漆喰・白い塗装。光の面は白のまま、影だけトーン"),
        Material("コンクリート", 0.6, 0.9, 0.1, 0.4, lines="detail", note="打ち放しなら型枠の目地と穴を描き込む"),
        Material("木", 0.45, 0.7, 0.3, 0.55, lines="detail", note="木目を線で。板の継ぎ目"),
        Material("金属", 0.55, 0.3, 0.15, 0.5, note="映り込みは白抜きの帯で"),
        Material("トタン", 0.5, 0.6, 0.15, 0.45, lines="detail", note="波板の筋を線で"),
        Material(
            "ガラス",
            0.3,
            0.05,
            0.3,
            0.6,
            note="昼に外から見る窓は濃く、室内から見る窓は白く（seen）。映り込みの斜めの白抜き。夜は内側の明かり",
        ),
        Material("瓦", 0.35, 0.8, 0.35, 0.6, lines="detail", note="瓦の段を線で"),
        Material("アスファルト", 0.25, 0.95, 0.46, 0.58, note="道は一面のトーンに砂目。白線は白抜き"),
        Material("白線", 0.95, 0.9, 0.0, 0.2, note="道の白線。日なたは紙の白"),
        Material("敷石", 0.75, 0.9, 0.1, 0.35, lines="detail", note="敷石・土間の舗装。薄いトーン、目地は線で"),
        # (A lawn in the sun is a light tone, the lightest screen tone: at 0.25 it took the next, and a building's
        # shadow on it sank into it, the road's tone beside it, 2026-12-09.)
        Material(
            "芝",
            0.4,
            1.0,
            0.15,
            0.4,
            lines="detail",
            note="芝生。日なたはいちばん薄いトーンに草の短い線を散らす（groundmarks.py）。影は 2 段濃く",
        ),
        Material("白地", 0.9, 1.0, 0.0, 0.25, note="何でできているか分からない地面・床は白地のまま、影だけトーン。目地は線で"),
        Material("土", 0.4, 1.0, 0.2, 0.45),
        Material("草", 0.35, 1.0, 0.5, 0.7, lines="detail", note="木の葉・茂み。葉の塊の明るい所は白、中間はトーン、葉の間の暗がりはベタ"),
        Material("樹皮", 0.3, 1.0, 0.4, 0.65, note="木の幹と枝。板の木目は入れない。陰の側はトーンで"),
        Material("布", 0.6, 1.0, 0.1, 0.4, note="しわは線で"),
        Material("黒い塗装", 0.08, 0.3, 1.0, 1.0, beta=True, note="ベタ。映り込みはホワイトで"),
        Material("水", 0.3, 0.02, 0.2, 0.5, note="映り込みと波の線"),
    )
}
DEFAULT = "白壁"

#: Glass is as dark as what shows through it. By day from outside, the room behind it is dark: a dark tone, a
#: little darker in the shade (under the eaves), so a house's windows read as its dark shapes against the white
#: walls and roofs, and their black bars still stand out on them (a solid black would swallow the bars). By day
#: from inside, the daylight outside is the brightest thing in the room: almost
#: white. (At dawn, dusk and night the library's own tones stay: who lights which window is the author's to say.)
GLASS = "ガラス"
GLASS_BY_DAY = {"outdoor": (0.5, 0.6), "indoor": (0.05, 0.2)}
NO_DAYLIGHT = ("dawn", "dusk", "night")


#: By day from outside, a pane also mirrors what stands before it: the sky's white, a tree's dark, the ground's tone
#: (映り込み). It is drawn as a dark pane (GLASS_MIRROR_BASE, a density) that gives back this share of what it
#: mirrors. (Measured on a target picture: glass in the light 0.68 at the median, from 0.33 where it mirrors the
#: sky to 0.89; a flat 0.5 before. The share is of light: at 0.3 a pane ran from 0.42, the sky, to 0.85, and two
#: evaluators who knew nothing of the picture called it "a dark flat board"; at 0.4 the sky in it is 0.33.)
GLASS_MIRROR = 0.4
GLASS_MIRROR_BASE = 0.85


def mirrors(material: dict, setting: str | None, time_of_day: str | None) -> bool:
    """Whether a material is drawn mirroring what is before it: glass by day, seen from outside."""
    by_day = time_of_day not in NO_DAYLIGHT
    return material.get("name") == GLASS and not material.get("beta") and by_day and (setting or "outdoor") == "outdoor"


#: Wood in a room, under its lamps: a light tone, and a screen tone deeper out of their light (finish.lamp_shade
#: steps it). With the street's wood (0.3) the lamps' shade made the chairs' backs and the desks' sides 50 %, the
#: blackboard's own tone (r16, four evaluators: "the chairs' backs, the legs, the desks' sides and the blackboard
#: all one 50 % dot: no telling the materials apart"; "wood 20–30 %, the blackboard 50–60 %").
WOOD = "木"
WOOD_INDOOR = (0.1, 0.3)


def seen(material: dict, setting: str | None, time_of_day: str | None) -> dict:
    """A material's tones as they show in this light: glass by day by the side it is seen from; wood in a room
    lighter (WOOD_INDOOR); the rest as the library has them."""
    if material.get("name") == WOOD and not material.get("beta") and setting == "indoor":
        return {**material, "tone": WOOD_INDOOR[0], "shadowTone": WOOD_INDOOR[1]}
    if material.get("name") != GLASS or material.get("beta") or time_of_day in NO_DAYLIGHT:
        return material
    tones = GLASS_BY_DAY.get(setting or "outdoor")
    return {**material, "tone": tones[0], "shadowTone": tones[1]} if tones else material


#: Words in a thing's name → a material (the longest word found wins).
GUESSES = {
    "家": "白壁",
    "建物": "コンクリート",
    "ビル": "コンクリート",
    "団地": "コンクリート",
    "壁": "白壁",
    "塀": "コンクリート",
    "倉庫": "トタン",
    "小屋": "木",
    "車": "黒い塗装",
    "バン": "黒い塗装",
    "タイヤ": "黒い塗装",
    "机": "木",
    "椅子": "木",
    "棚": "木",
    "ソファ": "布",
    "ベッド": "布",
    "窓": "ガラス",
    "道": "アスファルト",
    "道路": "アスファルト",
    "地面": "土",
    "草": "草",
    "芝": "草",
    "川": "水",
    "池": "水",
    "柵": "金属",
    "フェンス": "金属",
    "電柱": "コンクリート",
    "給水塔": "コンクリート",
    "屋根": "瓦",
    "床": "木",
    "テーブル": "木",
    "本棚": "木",
    "布団": "布",
    "カーテン": "布",
    "冷蔵庫": "金属",
    "テレビ": "黒い塗装",
    "黒板": "黒い塗装",
}
GROUND = "ground"
#: A room's walls and ceiling (room.py).
WALLS = "walls"
#: The ground and a floor stay white (the shadows on them toned), as a manga's background leaves them: a whole
#: ground in a mid grey weighs the picture down and the things no longer stand out.
DEFAULT_GROUND = "白地"
DEFAULT_FLOOR = "白地"

#: What a ground's faces keep of what they are made of (a place's lot, by the materials its names suggest): a lawn,
#: bare soil, paving and a road have tones of their own, so the lot reads as a lot (a white ground all over tells
#: no road from a garden). The rest of a ground stays white (DEFAULT_GROUND).
GROUND_AS = {"草": "芝", "芝": "芝", "土": "土", "敷石": "敷石", "コンクリート": "敷石", "アスファルト": "アスファルト"}

#: A cast shadow (影: the sun is hidden by something) is this much denser than the material's shadowTone, which is
#: its shade (陰: a face turned from the sun, lit by the sky), up to CAST_MOST; under a clear sky outdoors only.
#: (Measured on a target picture: a lawn's shadow 0.68, paving's 0.70, a flat roof's 0.61, a boarded wall's under
#: the eaves 0.80, where the shadowTones alone gave 0.25–0.5.)
CAST_DEEPER = 0.25
CAST_MOST = 0.8
CAST_WEATHER = ("clear",)


def cast_deeper(lighting: dict) -> float:
    """How much denser than its shade a thing's cast shadow is in this light (0: no difference)."""
    sun = lighting.get("sun") or {}
    clear = lighting.get("setting", "outdoor") == "outdoor" and lighting.get("weather") in CAST_WEATHER
    return CAST_DEEPER if clear and float(sun.get("strength") or 0.0) > 0.0 else 0.0


#: Words in the names of a place's objects and their materials (a .blend made in English, often) → a material.
PLACE_WORDS = {
    "roof": "瓦",
    "tile": "瓦",
    "glass": "ガラス",
    "window": "ガラス",
    "tire": "黒い塗装",
    "tyre": "黒い塗装",
    "wheel": "黒い塗装",
    "rubber": "黒い塗装",
    # (A blackboard is the classroom's ベタ: r9 "no black in the classroom: not even the blackboard".)
    "blackboard": "黒い塗装",
    "chalkboard": "黒い塗装",
    "黒板": "黒い塗装",
    "leaf": "草",
    "leaves": "草",
    "foliage": "草",
    "bush": "草",
    "hedge": "草",
    "canopy": "草",
    "crown": "草",
    "grass": "草",
    "lawn": "草",
    "plant": "草",
    "shrub": "草",
    "ivy": "草",
    "conifer": "草",
    "pine": "草",
    "trunk": "樹皮",
    "bark": "樹皮",
    "wood": "木",
    "timber": "木",
    "deck": "木",
    "concrete": "コンクリート",
    "stone": "コンクリート",
    "pave": "敷石",
    "paving": "敷石",
    "slab": "敷石",
    "敷石": "敷石",
    "舗装": "敷石",
    "retaining": "コンクリート",
    "asphalt": "アスファルト",
    "metal": "金属",
    "steel": "金属",
    "rail": "金属",
    "fence": "金属",
    "solar": "ガラス",
    "water": "水",
    "fabric": "布",
    "carpet": "布",
    "cushion": "布",
    "pillow": "布",
    "dirt": "土",
    "soil": "土",
    "cloth": "布",
    "sofa": "布",
    "curtain": "布",
    # (The things the tool hangs on a room's walls: walldress.py.)
    "paper": "白壁",
    "cork": "木",
    "黒い塗装": "黒い塗装",
    "葉": "草",
    "茂み": "草",
    "植栽": "草",
    "生垣": "草",
    "芝": "草",
}
#: The materials whose things are drawn by their outline only (the pen does not go into a crown's facets).
FOLIAGE = ("草",)
#: Words in the names of natural things in a place (besides whatever has leaves): told by their shade, not by an
#: outline (lines.py).
NATURAL_WORDS = ("tree", "trunk", "bark", "bush", "shrub", "hedge", "plant", "rock", "boulder", "木", "幹", "植栽", "岩")
#: In a plant that has leaves, the parts of these materials are its own (leaves, wood); a part whose material's
#: name says something else (a pot's concrete, a stake's metal) is a made thing and keeps its lines.
NATURAL_MATERIALS = ("草", "木", "樹皮")


def natural_parts(names: list[str]) -> list[bool]:
    """For a natural thing's material slots (their names): which are natural. All of them, unless the thing has
    leaves and a slot's own name says a made material (a potted plant: the pot)."""
    own = [guess_part(n) if n else DEFAULT for n in names]
    if not any(g in FOLIAGE for g in own):
        return [True] * len(names)
    return [g in NATURAL_MATERIALS or g == DEFAULT or any(w in (n or "").lower() for w in NATURAL_WORDS) for n, g in zip(names, own)]


#: Words of things too fine to draw line by line at a name's size (a solar panel's cells, a louvre): their outline
#: only, the rest left to the tone.
FINE_WORDS = ("solar", "louver", "louvre", "grating", "grille", "mesh", "ソーラー", "ルーバー")
#: Words of a solar panel: its cells drawn as a grid in its tone (develop.py).
CELL_WORDS = ("solar", "pv_panel", "photovoltaic", "ソーラー", "太陽光")


#: Whole words (between _ . - and spaces) of a made pot: a potted plant's pot is no leaf, whatever "plant" its
#: name also holds (potted_plant_04_pot).
POT_WORDS = ("pot", "vase", "planter")


#: Whole words (digits dropped) of a screen: one that is off (its name says so), or a television's or a monitor's,
#: is black glass, ベタ (r14: a living room's screen "white in one panel, black in the next, black with a white
#: square in the third", its material guessed a white wall).
SCREEN_WORDS = ("screen", "monitor", "display", "tv", "television", "モニター", "テレビ", "画面")
SCREEN_DARK_WORDS = ("off", "tv", "television", "monitor")
#: …but not what it stands on or in (a TV stand, a monitor arm).
SCREEN_FURNITURE = ("stand", "table", "cabinet", "rack", "shelf", "board", "arm", "unit", "台", "棚")


def guess_part(*names: str) -> str:
    """A place's part's material from its names (the object's, its material's): the longest word found, else DEFAULT."""
    text = " ".join(n for n in names if n).lower()
    if names and any(w in POT_WORDS for w in re.split(r"[_.\-\s]+", (names[0] or "").lower())):
        return "コンクリート"
    words = {re.sub(r"\d+", "", w) for w in re.split(r"[_.\-\s]+", (names[0] or "").lower())}
    if words & set(SCREEN_WORDS) and words & set(SCREEN_DARK_WORDS) and not words & set(SCREEN_FURNITURE):
        return "黒い塗装"
    found = [w for w in PLACE_WORDS if w in text]
    if found:
        return PLACE_WORDS[max(found, key=len)]
    return guess(" ".join(names)) or DEFAULT


def guess(label: str) -> str | None:
    found = [word for word in GUESSES if word in (label or "")]
    return GUESSES[max(found, key=len)] if found else None


def assign(shot: dict, setting: str = "outdoor", room: bool = False) -> tuple[dict[str, dict], list[dict]]:
    """Each thing's material (by id; the ground as "ground", a floor indoors; a room's walls and ceiling as "walls"),
    and what was guessed (as assumptions)."""
    given = {m["target"]: m["material"] for m in ((shot.get("look") or {}).get("materials") or [])}
    out: dict[str, dict] = {}
    assumed: list[dict] = []
    indoor = setting == "indoor"
    targets = [(o["id"], o.get("label", "")) for o in shot.get("objects") or []] + [(GROUND, "床" if indoor else "地面")]
    if room:
        targets.append((WALLS, "壁"))
    # Parts of a 素材 named by the author (a target that is no thing's id): as given, when the library has it.
    ids = {ident for ident, _ in targets}
    for target, name in given.items():
        if target not in ids and name in LIBRARY:
            out[target] = {**LIBRARY[name].as_dict(), "part": True}
    for ident, label in targets:
        name = given.get(ident)
        if name and name in LIBRARY:
            out[ident] = LIBRARY[name].as_dict()
            continue
        guessed = (DEFAULT_FLOOR if indoor else DEFAULT_GROUND) if ident == GROUND else (guess(label) or DEFAULT)
        out[ident] = LIBRARY[guessed].as_dict()
        why = f"材質「{name}」がライブラリにない" if name else "材質が決まっていない"
        assumed.append(
            {"path": f"look.materials/{ident}", "value": guessed, "by": "tool", "note": f"{label or ident}: {why}ので「{guessed}」"}
        )
    return out, assumed

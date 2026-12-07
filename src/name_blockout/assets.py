# SPDX-License-Identifier: GPL-3.0-or-later
"""素材.json: places, things and panoramas kept for reuse (shared with name-studio's bgassets.ts).

{"assets": [{"name", "kind": "place"|"thing"|"panorama", "file", "collection"?, "note"?, "picture"?, "by"?,
             "license"?, "source"?, "author"?, "attribution"?}],
 "allowLicenses"?: [...]}

Paths are from the 素材 folder, "/" between folders. name-studio reads the
same file; a later entry with the same name stands.

Only 素材 free to use, also for work that is sold, are used: the license
(an SPDX id such as "CC0-1.0" or "CC-BY-4.0", or "own" for one's own work)
must be one of ALLOWED_LICENSES (CC0 and what is the same as it) or of the
file's allowLicenses, which the author fills one by one (a credit to give,
such as CC-BY: docs/requirements.md NB10.3, the author 2026-12-04). One with
another license is left out (the check says so); one with none is used as
one's own, and the check asks for it. What needs credit is listed with the
take (credits).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

ASSETS_FILE = "素材.json"
KINDS = ("place", "thing", "panorama")

#: Free, also for work that is sold, with nothing asked in return (CC0 and the same).
#: Others (a credit to give: CC-BY, MIT…) only through 素材.json's allowLicenses,
#: which the author fills one license at a time (2026-12-04 15:49 JST).
ALLOWED_LICENSES = frozenset({"own", "CC0-1.0", "Unlicense", "0BSD"})
#: Need the author named where the work is published.
ATTRIBUTION_LICENSES = frozenset({"CC-BY-4.0", "CC-BY-3.0", "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause"})
_LICENSE_WORDS = {
    "cc0": "CC0-1.0",
    "cc0 1.0": "CC0-1.0",
    "public domain": "CC0-1.0",
    "cc by 4.0": "CC-BY-4.0",
    "cc-by 4.0": "CC-BY-4.0",
    "cc by": "CC-BY-4.0",
    "cc by 3.0": "CC-BY-3.0",
    "自作": "own",
    "own work": "own",
}


@dataclass(frozen=True)
class Asset:
    name: str
    kind: str
    file: str
    collection: str | None = None
    note: str | None = None
    picture: str | None = None
    by: str | None = None
    license: str | None = None
    source: str | None = None
    author: str | None = None
    attribution: str | None = None
    #: A place's named areas from above ({name, boxM: [x0, y0, x1, y1]}): where a panel's camera may stand (camera.spot).
    areas: tuple = ()
    #: Things a place stands without having them in its model ({name, positionM: [x, y(, z)], turnDeg}): a car
    #: parked on its drive, drawn by the tool's own shape where a panel's words name it.
    things: tuple = ()
    #: A thing's kinds (shapes.KINDS: "chair", "van"…): it stands in for the tool's own shape of a thing of that kind
    #: that no 素材 is named for (a kit's desk for 机).
    kinds: tuple = ()
    #: How far the thing is turned (°, about Z) to stand as the tool's shapes do: its first side across (a car's
    #: length along X), its front −Y.
    turnDeg: float = 0.0
    #: The folder its file is in (素材 or a kit).
    folder: str | None = None
    #: A kit's thing's size as turned (m: across, deep, up), and whether it is a detailed model (kit.py).
    sizeM: tuple = ()
    detailed: bool = False
    #: In a file of many models (a pack's variants and levels of detail), the objects that are this one, and the
    #: lighter ones that stand for it far off (kit.py).
    objects: tuple = ()
    objectsFar: tuple = ()
    #: A place's own things replaced by the kit's, or the kit's added to it ({kit, atM: [x, y(, z)], turnDeg, add,
    #: sizeM}): the details a place is furnished with in a development (furnish.py). Without "add", the place's movable
    #: thing standing at atM goes and the kit's model stands in its box; with it, the model is set down there as it is.
    #: With sizeM, the model fills that box (m, stretched to it) at atM: a row of cupboards, a wall of drawers.
    furnish: tuple = ()
    #: Whether its 素材.json says anything of its furniture (`furnish`, even an empty list: nothing to change). Without
    #: a word the tool tells its boxes of furniture by their size and puts the kit's in (plan.furnish_kit).
    furnishGiven: bool = False
    #: What lies round a place ({kind: "town" | "open", seed, reachM, street}: the instruction's `surroundings`), said
    #: once for the place: every panel drawn outdoors there that names none of its own has it (plan.place_around).
    surroundings: dict | None = None

    @property
    def needs_credit(self) -> bool:
        return self.license in ATTRIBUTION_LICENSES

    def credit(self) -> str:
        """One line naming the 素材 as its license asks (the attribution given, else the author, source and license)."""
        if self.attribution:
            return self.attribution
        parts = [f"「{self.name}」"]
        if self.author:
            parts.append(f"by {self.author}")
        if self.source:
            parts.append(self.source)
        if self.license:
            parts.append(f"({self.license})")
        return " ".join(parts)


def license_id(value) -> str | None:
    """A license as written, made the SPDX id the gate knows (CC BY 4.0 → CC-BY-4.0)."""
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    return _LICENSE_WORDS.get(v.lower().replace("_", " "), v)


def license_problem(asset: Asset, allowed=ALLOWED_LICENSES) -> str | None:
    """Why a 素材 may not be used (None: it may)."""
    if asset.license is None or asset.license in allowed:
        return None
    if asset.license in ATTRIBUTION_LICENSES:
        return (
            f"素材「{asset.name}」のライセンス {asset.license} は CC0 と同じではありません（使いません）。"
            "作者が OK したときだけ、素材.json の allowLicenses に足して使います"
        )
    return f"素材「{asset.name}」のライセンス {asset.license} は、無料で商用にも使えるものの一覧にありません（使いません）"


def _surroundings(value) -> dict | None:
    """A place's `surroundings` as the instruction writes one (kind town or open; a seed, a reach, a street): None
    for anything else, so that a mistyped kind builds nothing rather than a town nobody asked for."""
    if not isinstance(value, dict) or value.get("kind") not in ("town", "open"):
        return None
    out: dict = {"kind": value["kind"]}
    if isinstance(value.get("seed"), int) and not isinstance(value.get("seed"), bool) and value["seed"] >= 0:
        out["seed"] = value["seed"]
    if isinstance(value.get("reachM"), (int, float)) and not isinstance(value.get("reachM"), bool) and value["reachM"] > 0:
        out["reachM"] = float(value["reachM"])
    if isinstance(value.get("street"), dict):
        out["street"] = dict(value["street"])
    return out


def _in_folder(value) -> str | None:
    if not isinstance(value, str):
        return None
    parts = value.replace("\\", "/").removeprefix("./").split("/")
    if not parts or any(not p or p in (".", "..") or ":" in p for p in parts):
        return None
    return "/".join(parts)


def allowed_licenses(folder: str | Path) -> frozenset:
    """The licenses the gate lets in: ALLOWED_LICENSES and the folder's own allowLicenses."""
    try:
        data = json.loads((Path(folder) / ASSETS_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ALLOWED_LICENSES
    extra = data.get("allowLicenses") if isinstance(data, dict) else None
    return ALLOWED_LICENSES | {license_id(v) for v in extra or [] if license_id(v)}


def read_assets(folder: str | Path, usable_only: bool = True) -> tuple[list[Asset], list[str]]:
    """The 素材 the folder lists, and what could not be read. `usable_only`: without those whose license is not allowed."""
    path = Path(folder) / ASSETS_FILE
    if not path.exists():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        return [], [f"{ASSETS_FILE} を読めません: {error}"]
    allowed = allowed_licenses(folder)
    items = data if isinstance(data, list) else (data or {}).get("assets")
    if not isinstance(items, list):
        return [], [f"{ASSETS_FILE} に assets の一覧がありません"]
    named: dict[str, Asset] = {}
    problems = []
    for i, item in enumerate(items):
        item = item if isinstance(item, dict) else {}
        name = item.get("name").strip() if isinstance(item.get("name"), str) else ""
        file = _in_folder(item.get("file"))
        if not name or not file:
            problems.append(f"{i + 1} 件目: 名前かファイル（素材のフォルダーの中）がありません")
            continue
        named.pop(name, None)
        named[name] = Asset(
            name=name,
            kind=item.get("kind") if item.get("kind") in KINDS else "thing",
            file=file,
            collection=item.get("collection") or None,
            note=item.get("note") or None,
            picture=_in_folder(item.get("picture")),
            by=item.get("by") or None,
            license=license_id(item.get("license")),
            source=item.get("source") or None,
            author=item.get("author") or None,
            attribution=item.get("attribution") or None,
            areas=tuple(
                {"name": str(a["name"]), "boxM": [float(v) for v in a["boxM"]]}
                for a in item.get("areas") or []
                if isinstance(a, dict) and a.get("name") and isinstance(a.get("boxM"), list) and len(a["boxM"]) == 4
            ),
            kinds=tuple(str(k) for k in item.get("kinds") or [] if isinstance(k, str)),
            turnDeg=float(item.get("turnDeg") or 0.0),
            folder=str(folder),
            sizeM=tuple(float(v) for v in item["sizeM"]) if isinstance(item.get("sizeM"), list) and len(item["sizeM"]) == 3 else (),
            detailed=bool(item.get("detailed")),
            objects=tuple(str(n) for n in item.get("objects") or [] if isinstance(n, str)),
            objectsFar=tuple(str(n) for n in item.get("objectsFar") or [] if isinstance(n, str)),
            furnish=tuple(
                {
                    "kit": str(f["kit"]),
                    "atM": [float(v) for v in f["atM"]],
                    **({"turnDeg": float(f["turnDeg"])} if f.get("turnDeg") is not None else {}),
                    **({"add": True} if f.get("add") else {}),
                    **(
                        {"sizeM": [float(v) for v in f["sizeM"]]}
                        if isinstance(f.get("sizeM"), list) and len(f["sizeM"]) == 3 and all(float(v) > 0 for v in f["sizeM"])
                        else {}
                    ),
                    **({"note": str(f["note"])} if f.get("note") else {}),
                }
                for f in item.get("furnish") or []
                if isinstance(f, dict) and isinstance(f.get("kit"), str) and isinstance(f.get("atM"), list) and len(f["atM"]) in (2, 3)
            ),
            furnishGiven="furnish" in item,
            surroundings=_surroundings(item.get("surroundings")),
            things=tuple(
                {
                    "name": str(t["name"]),
                    "positionM": [float(v) for v in t["positionM"]],
                    **({"turnDeg": float(t["turnDeg"])} if t.get("turnDeg") is not None else {}),
                }
                for t in item.get("things") or []
                if isinstance(t, dict) and t.get("name") and isinstance(t.get("positionM"), list) and len(t["positionM"]) in (2, 3)
            ),
        )
    out = list(named.values())
    if usable_only:
        for asset in out:
            problem = license_problem(asset, allowed)
            if problem:
                problems.append(problem)
        out = [a for a in out if not license_problem(a, allowed)]
    return out, problems


def object_asset(obj: dict, assets: list[Asset], kit: list[Asset] | tuple = (), size=None) -> Asset | None:
    """As bgassets.ts objectAsset: the one named, else the thing named as the label is (or its first word; the longest).
    Else, for a thing of a kind the tool knows (shapes.KINDS): the work's own thing of that kind (逃亡用バン for バン),
    else the kit's whose shape best fills the thing's box `size` (m; a detailed model favoured), the ties shared out
    by the thing's id (a room's chairs are not all one)."""
    if obj.get("asset"):
        return next((a for a in assets if a.name == obj["asset"].strip()), None)
    label = (obj.get("label") or "").strip()
    things = sorted(
        (a for a in assets if a.kind == "thing" and (label == a.name or label.startswith(a.name + " ") or label.startswith(a.name + "　"))),
        key=lambda a: -len(a.name),
    )
    if things:
        return things[0]
    from .shapes import kind_of

    kind = kind_of(obj)
    if not kind:
        return None
    own = [a for a in assets if a.kind == "thing" and (kind in a.kinds or kind_of({"label": a.name}) == kind)]
    if own:
        return own[0]
    fits = [a for a in kit if a.kind == "thing" and kind in a.kinds]
    if not fits:
        return None
    key = str(obj.get("id") or label)
    turn = sum(ord(ch) * (i + 1) for i, ch in enumerate(key)) % len(fits)
    fits = fits[turn:] + fits[:turn]
    if size is None:
        return fits[0]
    return max(fits, key=lambda a: round(fill(a.sizeM, size) * (DETAILED_FAVOUR * true_size(a.sizeM, size) if a.detailed else 1.0), 3))


#: A detailed model is chosen over a simple one that fills the box up to this much better (kit.py).
DETAILED_FAVOUR = 1.25


def true_size(model, box) -> float:
    """How near its own size a detailed model (made to scale, in m) is set down in a box: 1 at its size, ½ at half or
    twice it (a 2 m office desk shrunk to a 1 m low table is no low table)."""
    k = min(b / m for b, m in zip(box, model)) if len(model) == 3 and min(model) > 0 else 1.0
    return min(k, 1.0 / k) if k > 0 else 0.0


def fill(model, box) -> float:
    """How much of a box (w, d, h) a model of size `model` fills, scaled alike on all sides to fit in it."""
    if len(model) != 3 or min(model) <= 0 or min(box) <= 0:
        return 0.0
    k = min(b / m for b, m in zip(box, model))
    return k**3 * model[0] * model[1] * model[2] / (box[0] * box[1] * box[2])

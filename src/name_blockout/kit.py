# SPDX-License-Identifier: GPL-3.0-or-later
"""The kit: free (CC0) models the tool sets down for the things of a kind it knows (a desk for 机, a van for バン)
that no 素材 of the work is named for, in place of its own simple shapes.

The models are not in this repository: they are downloaded from their sources (Poly Haven, Kenney) into a folder
of one's own, and `name-blockout kit <folder>` writes that folder's 素材.json from the files it finds there, with
each one's kinds, license, source and author as KIT records them. An instruction names the folder as
folders.kit (else the NAME_BLOCKOUT_KIT environment variable).

Each model was measured once (sizeM: across, deep, up, m, as turned) to choose the one whose shape best fills a
thing's box; `turnDeg` turns it to stand as the tool's shapes do (its first side across, a car's length along X;
its front −Y). A file of many models (a pack's variants, each at levels of detail) is one entry a model: `objects`
the objects that are it, `objectsFar` the lighter ones that stand for it far off. Leaves cut out of flat cards by
a picture's alpha are cut into the leaves' shapes when set down (blender/cards.py).

Besides the kinds of shapes.KINDS, the "prop_*" kinds are the small things set on a place's desks (props.py), and
"houseplant" is a plant's leaves without a pot, set into a place's own pot in
place of its ball of leaves (blender/plants.py), as "tree" and "bush" are for its trees and bushes.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .assets import ASSETS_FILE, Asset, read_assets

KIT_ENV = "NAME_BLOCKOUT_KIT"

POLY_HAVEN = {"license": "CC0-1.0", "by": "Poly Haven", "detailed": True}
KENNEY_FURNITURE = {"license": "CC0-1.0", "author": "Kenney", "source": "https://kenney.nl/assets/furniture-kit"}
KENNEY_CARS = {"license": "CC0-1.0", "author": "Kenney", "source": "https://kenney.nl/assets/car-kit", "turnDeg": 90.0}


def _ph(ident: str, author: str, kinds: list[str], size: list[float], **extra) -> tuple[str, dict]:
    return f"{ident}_1k.blend", {
        **POLY_HAVEN,
        "name": f"kit:{ident}",
        **extra,
        "kinds": kinds,
        "sizeM": size,
        "author": author,
        "source": f"https://polyhaven.com/a/{ident}",
    }


def _pv(ident: str, variant: str, author: str, kinds: list[str], size: list[float], objects: list[str], far: list[str] | None = None):
    """One model of a Poly Haven pack (its variant `variant`)."""
    return _ph(ident, author, kinds, size, name=f"kit:{ident}_{variant}", objects=objects, objectsFar=far or objects)


def _kf(ident: str, kinds: list[str], size: list[float], **extra) -> tuple[str, dict]:
    return f"{ident}.glb", {**KENNEY_FURNITURE, "name": f"kit:{ident}", "kinds": kinds, "sizeM": size, **extra}


RICO = "Rico Cilliers"
ROB_RICO = "Rob Tuytel, Rico Cilliers"
JAMES_JENELLE = "James Ray Cock, Jenelle van Heerden"


def _kc(ident: str, kinds: list[str], size: list[float]) -> tuple[str, dict]:
    return f"{ident}.glb", {**KENNEY_CARS, "name": f"kit:{ident}", "kinds": kinds, "sizeM": size}


#: Each model of the kit, by its name: its file's name and what it is (measured 2026-12-02 from the files of that
#: day; Poly Haven's files_hash and Kenney's versions are in docs/assets.md).
KIT: dict[str, dict] = {
    record["name"]: {"fileName": file, **record}
    for file, record in [
        _ph("metal_office_desk", "Ulan Cabanilla", ["table"], [2.0, 0.947, 0.788]),
        _ph("SchoolDesk_01", "Ethan Place", ["table"], [0.712, 0.546, 0.883]),
        _ph("WoodenTable_01", "Ethan Place", ["table"], [1.8, 0.657, 0.549]),
        _ph("SchoolChair_01", "Ethan Place", ["chair"], [0.566, 0.675, 1.006]),
        _ph("steel_frame_shelves_01", "James Ray Cock", ["shelf"], [1.097, 0.502, 2.141]),
        _ph("potted_plant_04", "James Ray Cock", ["plant"], [0.17, 0.186, 0.268]),
        _ph("potted_plant_01", RICO, ["plant"], [0.587, 0.634, 1.35]),
        _ph("potted_plant_02", RICO, ["plant"], [0.701, 0.657, 0.841]),
        # Trees: a crown on a trunk (a garden's tree, made taller as it is set down); far off, a lighter one.
        _pv("searsia_lucida", "a", JAMES_JENELLE, ["tree"], [1.806, 1.966, 2.339], ["searsia_lucida_a_LOD0"], ["searsia_lucida_a_LOD2"]),
        _pv("searsia_lucida", "b", JAMES_JENELLE, ["tree"], [1.464, 1.524, 1.994], ["searsia_lucida_b_LOD0"], ["searsia_lucida_b_LOD2"]),
        _pv(
            "searsia_burchellii",
            "medium",
            JAMES_JENELLE,
            ["tree"],
            [3.585, 2.622, 2.595],
            ["searsia_burchellii_medium_LOD1"],
            ["searsia_burchellii_medium_LOD2"],
        ),
        _pv(
            "searsia_burchellii",
            "large",
            JAMES_JENELLE,
            ["tree"],
            [4.158, 5.062, 3.219],
            ["searsia_burchellii_large_LOD1"],
            ["searsia_burchellii_large_LOD2"],
        ),
        # (A tree with a trunk and boughs of its own, 4.6 m: a garden's tall tree is made of it rather than of a
        # shrub many times its size, plants.BLOWN_UP. Its lighter level of detail: 376 thousand faces.)
        _pv("tree_small_02", "a", RICO, ["tree"], [2.92, 4.29, 4.56], ["tree_small_02_LOD1"]),
        # (A tall tree, 19.5 m, its crown over 10 m of bare trunk: a garden's 11–15 m trees are made of it, shrunk,
        # rather than of the 4.6 m one more than doubled; what stands under them shows between the trunks. Its
        # lighter level of detail: 1.5 million faces.)
        _pv("jacaranda_tree", "a", ROB_RICO, ["tree"], [24.42, 19.15, 19.47], ["jacaranda_tree_LOD1"]),
        # Bushes: leaves from the ground.
        _pv("searsia_lucida", "c", JAMES_JENELLE, ["bush"], [1.509, 1.249, 1.68], ["searsia_lucida_c_LOD0"], ["searsia_lucida_c_LOD2"]),
        _pv("searsia_lucida", "d", JAMES_JENELLE, ["bush"], [1.095, 0.954, 1.424], ["searsia_lucida_d_LOD0"], ["searsia_lucida_d_LOD2"]),
        _pv("searsia_lucida", "e", JAMES_JENELLE, ["bush"], [1.034, 0.716, 1.025], ["searsia_lucida_e_LOD0"], ["searsia_lucida_e_LOD2"]),
        _pv(
            "wild_rooibos_bush", "a", JAMES_JENELLE, ["bush"], [0.697, 0.843, 0.539], ["wild_rooibos_bush_a"], ["wild_rooibos_bush_a_LOD2"]
        ),
        # A houseplant's leaves (and stems) without a pot.
        _pv(
            "pachira_aquatica_01",
            "d",
            ROB_RICO,
            ["houseplant"],
            [1.054, 0.997, 1.902],
            ["pachira_aquatica_01_leaves_d", "pachira_aquatica_01_bark_d"],
        ),
        _pv(
            "pachira_aquatica_01",
            "c",
            ROB_RICO,
            ["houseplant"],
            [0.975, 0.924, 1.149],
            ["pachira_aquatica_01_leaves_c", "pachira_aquatica_01_bark_c"],
        ),
        _pv("calathea_orbifolia_01", "a", ROB_RICO, ["houseplant"], [0.601, 0.526, 0.424], ["calathea_orbifolia_01_a"]),
        _pv("anthurium_botany_01", "a", ROB_RICO, ["houseplant"], [0.893, 1.134, 0.489], ["anthurium_botany_01_a"]),
        _pv("fern_02", "b", ROB_RICO, ["houseplant"], [0.99, 0.894, 0.428], ["fern_02_b"]),
        _kf("chair", ["chair"], [0.2, 0.2, 0.47]),
        _kf("chairCushion", ["chair"], [0.2, 0.2, 0.46]),
        _kf("chairDesk", ["chair"], [0.335, 0.314, 0.608]),
        _kf("chairModernCushion", ["chair"], [0.2, 0.2, 0.46]),
        _kf("chairRounded", ["chair"], [0.2, 0.2, 0.455]),
        _kf("desk", ["table"], [0.734, 0.392, 0.384]),
        _kf("table", ["table"], [0.841, 0.447, 0.327]),
        _kf("tableCross", ["table"], [0.852, 0.447, 0.347]),
        _kf("tableRound", ["table"], [0.693, 0.8, 0.367]),
        _kf("loungeSofa", ["sofa"], [0.98, 0.41, 0.46]),
        _kf("loungeDesignSofa", ["sofa"], [1.12, 0.41, 0.4]),
        _kf("loungeSofaLong", ["sofa"], [0.98, 0.82, 0.46]),
        _kf("bedDouble", ["bed"], [1.125, 0.956, 0.375], turnDeg=90.0),
        _kf("bedSingle", ["bed"], [1.125, 0.571, 0.375], turnDeg=90.0),
        _kf("bedBunk", ["bed"], [1.095, 0.571, 0.85], turnDeg=90.0),
        _kf("bookcaseOpen", ["shelf"], [0.4, 0.25, 0.88]),
        _kf("bookcaseClosed", ["shelf"], [0.4, 0.25, 0.85]),
        _kf("bookcaseClosedWide", ["shelf"], [0.8, 0.25, 0.79]),
        _kf("bookcaseOpenLow", ["shelf"], [0.4, 0.25, 0.4]),
        _kf("kitchenFridge", ["cabinet"], [0.43, 0.292, 0.92]),
        _kf("kitchenFridgeLarge", ["cabinet"], [0.52, 0.406, 0.92]),
        _kf("bookcaseClosedDoors", ["cabinet"], [0.4, 0.25, 0.85]),
        _kf("kitchenCabinet", ["cabinet"], [0.43, 0.45, 0.45]),
        _kf("televisionModern", ["tv"], [0.685, 0.128, 0.455]),
        _kf("televisionVintage", ["tv"], [0.41, 0.27, 0.27]),
        _kf("computerScreen", ["tv", "prop_screen"], [0.393, 0.104, 0.294]),
        _kf("pottedPlant", ["plant"], [0.212, 0.241, 0.654]),
        _kf("plantSmall1", ["plant", "prop_plant"], [0.095, 0.095, 0.14]),
        _kf("plantSmall2", ["plant"], [0.095, 0.095, 0.14]),
        _kf("plantSmall3", ["plant"], [0.098, 0.085, 0.145]),
        # The small things set on a place's desks (props.py; measured 2026-12-03).
        _kf("books", ["prop_books"], [0.15, 0.094, 0.104]),
        _kf("laptop", ["prop_laptop"], [0.264, 0.24, 0.162]),
        _kf("computerKeyboard", ["prop_keyboard"], [0.282, 0.118, 0.028]),
        _kf("lampSquareTable", ["prop_lamp"], [0.12, 0.12, 0.29]),
        _kf("cardboardBoxClosed", ["prop_box"], [0.212, 0.212, 0.281]),
        _kf("bench", ["bench"], [0.4, 0.2, 0.47]),
        _kf("benchCushion", ["bench"], [0.4, 0.2, 0.46]),
        _kf("kitchenBar", ["counter"], [0.43, 0.21, 0.42]),
        _kc("van", ["van"], [2.75, 1.5, 1.35]),
        _kc("delivery", ["van"], [3.25, 1.5, 1.65]),
        _kc("sedan", ["car"], [2.55, 1.5, 1.3]),
        _kc("suv", ["car"], [2.7, 1.5, 1.3]),
        _kc("suv-luxury", ["car"], [2.85, 1.5, 1.3]),
        _kc("truck", ["truck"], [2.95, 1.5, 1.3]),
        _kc("truck-flat", ["truck"], [2.745, 1.5, 1.3]),
    ]
}


def index_kit(folder: str | Path) -> tuple[list[dict], list[str]]:
    """Write the kit folder's 素材.json from the models of KIT found in it (any depth; a Kenney kit's GLB files
    preferred to its others). Returns the entries written and the kinds of the tool no model was found for."""
    root = Path(folder)
    found: dict[str, Path] = {}
    files = {record["fileName"] for record in KIT.values()}
    for path in sorted(root.rglob("*")):
        if path.name in files and path.is_file() and path.name not in found:
            found[path.name] = path
    entries = []
    for record in KIT.values():
        record = dict(record)
        file = record.pop("fileName")
        if file in found:
            entries.append({"kind": "thing", "file": found[file].relative_to(root).as_posix(), **record})
    (root / ASSETS_FILE).write_text(json.dumps({"assets": entries}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    from .shapes import KINDS

    covered = {k for e in entries for k in e["kinds"]}
    return entries, [k for k in KINDS if k not in covered]


def kit_folder(data: dict, base: Path) -> Path | None:
    """The kit's folder: the instruction's folders.kit (from its folder), else NAME_BLOCKOUT_KIT."""
    value = (data.get("folders") or {}).get("kit") or os.environ.get(KIT_ENV)
    if not value:
        return None
    path = Path(value)
    path = path if path.is_absolute() else base / path
    return path if path.is_dir() else None


def read_kit(data: dict, base: Path) -> list[Asset]:
    folder = kit_folder(data, base)
    return read_assets(folder)[0] if folder else []

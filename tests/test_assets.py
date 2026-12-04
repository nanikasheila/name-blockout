# SPDX-License-Identifier: GPL-3.0-or-later
"""素材.json: only 素材 free to use for work that is sold get in; what needs a credit says so."""

import json

from name_blockout.assets import license_id, read_assets


def write(folder, assets, **more):
    (folder / "素材.json").write_text(json.dumps({"assets": assets, **more}, ensure_ascii=False), encoding="utf-8")


def test_license_gate(tmp_path):
    write(
        tmp_path,
        [
            {"name": "空", "kind": "panorama", "file": "a.hdr", "license": "CC0"},
            {"name": "箱", "file": "b.blend", "license": "CC-BY-4.0", "author": "A", "source": "https://example.org/b"},
            {"name": "非商用", "file": "c.blend", "license": "CC-BY-NC-4.0"},
            {"name": "継承", "file": "d.blend", "license": "CC-BY-SA-4.0"},
            {"name": "自分の", "file": "e.blend"},
        ],
    )
    assets, problems = read_assets(tmp_path)
    # Only CC0 and the same go in by themselves; a credit to give (CC-BY) waits for the author's OK.
    assert [a.name for a in assets] == ["空", "自分の"]
    assert len(problems) == 3 and "allowLicenses" in problems[0] and "CC-BY-NC-4.0" in problems[1]
    by = {a.name: a for a in assets}
    assert by["空"].kind == "panorama" and by["空"].license == "CC0-1.0" and not by["空"].needs_credit
    everything, _ = read_assets(tmp_path, usable_only=False)
    assert len(everything) == 5


def test_credit_license_after_the_authors_ok(tmp_path):
    write(
        tmp_path,
        [{"name": "箱", "file": "b.blend", "license": "CC-BY-4.0", "author": "A", "source": "https://example.org/b"}],
        allowLicenses=["CC BY 4.0"],
    )
    assets, problems = read_assets(tmp_path)
    assert not problems and assets[0].needs_credit
    assert assets[0].credit() == "「箱」 by A https://example.org/b (CC-BY-4.0)"


def test_allow_more_licenses(tmp_path):
    write(tmp_path, [{"name": "継承", "file": "d.blend", "license": "CC-BY-SA-4.0"}], allowLicenses=["CC-BY-SA-4.0"])
    assets, problems = read_assets(tmp_path)
    assert [a.name for a in assets] == ["継承"] and not problems


def test_license_words():
    assert license_id("CC BY 4.0") == "CC-BY-4.0"
    assert license_id("自作") == "own"
    assert license_id("MIT") == "MIT"
    assert license_id("") is None


def test_a_thing_of_a_known_kind_takes_the_works_own_else_the_kits_that_fills_its_box(tmp_path):
    """No 素材 named for バン: the work's own van (逃亡用バン) stands in for it; with none, the kit's model of that kind
    whose shape best fills the thing's box (a detailed one favoured), and nothing for a kind the kit has not."""
    from name_blockout.assets import fill, object_asset

    (tmp_path / "work").mkdir()
    (tmp_path / "kit").mkdir()
    write(tmp_path / "work", [{"name": "逃亡用バン", "file": "van.blend", "license": "own"}])
    write(
        tmp_path / "kit",
        [
            {"name": "kit:low", "file": "low.glb", "kinds": ["table"], "sizeM": [1.8, 0.66, 0.55], "license": "CC0-1.0"},
            {"name": "kit:desk", "file": "desk.glb", "kinds": ["table"], "sizeM": [1.2, 0.7, 0.75], "license": "CC0-1.0"},
            {"name": "kit:van", "file": "van.glb", "kinds": ["van"], "sizeM": [2.75, 1.5, 1.35], "turnDeg": 90, "license": "CC0-1.0"},
        ],
    )
    own, _ = read_assets(tmp_path / "work")
    kit, _ = read_assets(tmp_path / "kit")
    assert object_asset({"id": "named-van", "label": "バン"}, own, kit).name == "逃亡用バン"
    van = object_asset({"id": "o1", "label": "バン"}, [], kit, size=(4.8, 1.9, 1.9))
    assert van.name == "kit:van" and van.turnDeg == 90.0 and van.folder == str(tmp_path / "kit")
    # A desk's box: the desk fills it, the low table half of it.
    assert fill((1.2, 0.7, 0.75), (1.2, 0.7, 0.72)) > 0.9 > 0.5 > fill((1.8, 0.66, 0.55), (1.2, 0.7, 0.72))
    assert object_asset({"id": "o2", "label": "机"}, [], kit, size=(1.2, 0.7, 0.72)).name == "kit:desk"
    assert object_asset({"id": "o3", "label": "ベッド"}, [], kit, size=(2.0, 1.0, 0.5)) is None
    assert object_asset({"id": "o4", "label": "看板"}, [], kit) is None


def test_the_kit_command_lists_the_models_found_with_their_licenses(tmp_path, monkeypatch):
    """`name-blockout kit <folder>`: 素材.json for the models of the kit found there (any depth), each with its kinds,
    license and source; folders.kit (else NAME_BLOCKOUT_KIT) is where an instruction finds it."""
    from name_blockout.kit import KIT, KIT_ENV, index_kit, kit_folder, read_kit

    (tmp_path / "polyhaven" / "SchoolChair_01").mkdir(parents=True)
    (tmp_path / "polyhaven" / "SchoolChair_01" / "SchoolChair_01_1k.blend").write_bytes(b"")
    (tmp_path / "kenney" / "Models" / "GLB format").mkdir(parents=True)
    (tmp_path / "kenney" / "Models" / "GLB format" / "van.glb").write_bytes(b"")
    (tmp_path / "kenney" / "Models" / "GLB format" / "unknown.glb").write_bytes(b"")
    entries, missing = index_kit(tmp_path)
    assert [e["file"] for e in entries] == ["polyhaven/SchoolChair_01/SchoolChair_01_1k.blend", "kenney/Models/GLB format/van.glb"]
    chair, van = entries
    assert chair["license"] == "CC0-1.0" and chair["source"] == "https://polyhaven.com/a/SchoolChair_01" and chair["detailed"]
    assert van["kinds"] == ["van"] and van["turnDeg"] == 90.0 and van["author"] == "Kenney"
    assert "chair" not in missing and "van" not in missing and "house" in missing
    assert all(e["license"] == "CC0-1.0" and e["source"].startswith("https://") for e in KIT.values())
    monkeypatch.delenv(KIT_ENV, raising=False)
    assert kit_folder({}, tmp_path) is None
    assert kit_folder({"folders": {"kit": "."}}, tmp_path) == tmp_path
    monkeypatch.setenv(KIT_ENV, str(tmp_path))
    assert [a.name for a in read_kit({}, tmp_path / "elsewhere")] == ["kit:SchoolChair_01", "kit:van"]


def test_a_detailed_model_made_to_scale_is_not_shrunk_to_another_thing(tmp_path):
    """A low table's box (1.0 × 0.6 × 0.42 m): a simple low table, not a 2 m office desk (made to scale) shrunk to
    half; for a desk's box the same desk at near its size is fine."""
    from name_blockout.assets import object_asset, true_size

    write(
        tmp_path,
        [
            {"name": "kit:office", "file": "a.blend", "kinds": ["table"], "sizeM": [2.0, 0.947, 0.788], "detailed": True, "license": "CC0"},
            {"name": "kit:low", "file": "b.glb", "kinds": ["table"], "sizeM": [0.841, 0.447, 0.327], "license": "CC0"},
        ],
    )
    kit, _ = read_assets(tmp_path)
    assert true_size((2.0, 1.0, 0.8), (1.0, 0.5, 0.4)) == 0.5 == true_size((1.0, 0.5, 0.4), (2.0, 1.0, 0.8))
    assert object_asset({"id": "t", "label": "テーブル"}, [], kit, size=(1.0, 0.6, 0.42)).name == "kit:low"
    assert object_asset({"id": "t", "label": "机"}, [], kit, size=(1.9, 0.9, 0.75)).name == "kit:office"


def test_a_places_furnishings_are_read_and_matched_to_the_kit(tmp_path):
    from name_blockout.assets import Asset
    from name_blockout.plan import place_furnish

    (tmp_path / "素材.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "name": "部屋",
                        "kind": "place",
                        "file": "部屋/部屋.blend",
                        "furnish": [
                            {"kit": "kit:chairModernCushion", "atM": [6.0, 4.0], "turnDeg": 90},
                            {"kit": "bookcaseClosedWide", "atM": [13.5, 5.0, 0.0], "add": True, "note": "東の壁の棚"},
                            {"kit": "kit:nothing", "atM": [1.0, 1.0]},
                            {"atM": [1.0, 1.0]},
                            {"kit": "kit:bookcaseClosedWide", "atM": [7.4, 0.2, 0.8], "sizeM": [0.75, 0.45, 0.8], "add": True},
                            {"kit": "kit:bookcaseClosedWide", "atM": [8.1, 0.2], "sizeM": [0.75, 0.0, 0.8]},
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (room,), problems = read_assets(tmp_path)
    assert not problems and len(room.furnish) == 5
    # The box a model is to fill is kept when it is one (three sizes, none 0).
    assert room.furnish[3]["sizeM"] == [0.75, 0.45, 0.8] and "sizeM" not in room.furnish[4]
    assert room.furnish[0] == {"kit": "kit:chairModernCushion", "atM": [6.0, 4.0], "turnDeg": 90.0}
    assert room.furnish[1]["add"] is True and room.furnish[1]["note"] == "東の壁の棚"
    kit = [
        Asset(name="kit:chairModernCushion", kind="thing", file="c.glb", folder=str(tmp_path), sizeM=(0.6, 0.6, 0.9), turnDeg=180.0),
        Asset(name="kit:bookcaseClosedWide", kind="thing", file="b.glb", folder=str(tmp_path), sizeM=(1.6, 0.4, 1.9)),
    ]
    got = place_furnish(room, kit)
    # The model the kit lacks is left out; each keeps its spot and has its model's file, size and turn.
    assert [g["kit"] for g in got] == ["kit:chairModernCushion", "bookcaseClosedWide", "kit:bookcaseClosedWide", "kit:bookcaseClosedWide"]
    assert got[0]["model"]["sizeM"] == [0.6, 0.6, 0.9] and got[0]["model"]["turnDeg"] == 180.0
    assert got[1]["model"]["file"].endswith("b.glb")


def test_a_place_with_no_word_on_its_furniture_gets_the_kits_for_the_tool_to_put_in(tmp_path):
    from name_blockout.assets import Asset
    from name_blockout.plan import _place_entry, furnish_kit

    (tmp_path / "素材.json").write_text(
        json.dumps(
            {
                "assets": [
                    {"name": "部屋", "kind": "place", "file": "部屋/部屋.blend"},
                    {"name": "空き部屋", "kind": "place", "file": "空き部屋/空き部屋.blend", "furnish": []},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (room, bare), problems = read_assets(tmp_path)
    assert not problems and not room.furnishGiven and bare.furnishGiven
    kit = [
        Asset(name="kit:loungeSofa", kind="thing", file="s.glb", folder=str(tmp_path), sizeM=(0.98, 0.41, 0.46)),
        Asset(name="kit:table", kind="thing", file="t.glb", folder=str(tmp_path), sizeM=(0.84, 0.45, 0.33)),
    ]
    got = furnish_kit(kit)
    # The sofa stands in for a sofa and an armchair; the table for a table and (no round one) a low table.
    assert sorted(got) == ["armchair", "low_table", "sofa", "table"] and got["armchair"]["name"] == "kit:loungeSofa"
    # A classroom's chairs are a school's, when the kit has them.
    school = Asset(name="kit:SchoolChair_01", kind="thing", file="c.glb", folder=str(tmp_path), sizeM=(0.57, 0.68, 1.0))
    assert "chair" not in got and furnish_kit([*kit, school], "教室 x 0..8")["chair"]["name"] == "kit:SchoolChair_01"
    # Said nothing: the tool tells them; said "none" (an empty list): nothing.
    assert "furnishAuto" in _place_entry(room, tmp_path, {}, kit) and "furnishAuto" not in _place_entry(bare, tmp_path, {}, kit)

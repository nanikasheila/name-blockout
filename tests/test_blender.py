# SPDX-License-Identifier: GPL-3.0-or-later
"""End to end in Blender (bpy): build, measure independently, draw out, hand to name-studio."""

import json
import math
import shutil
from pathlib import Path

from conftest import needs_blender, shot_from_camera, true_camera

ROOT = Path(__file__).resolve().parents[1]


@needs_blender
def test_two_point_example(tmp_path):
    from name_blockout.pipeline import run_blockout

    shutil.copy(ROOT / "examples" / "two-point" / "指示.json", tmp_path / "指示.json")
    reports = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None)
    assert [r["status"] for r in reports] == ["built"]
    r = reports[0]
    assert r["pass"], json.loads(Path(r["check"]).read_text(encoding="utf-8"))
    for name in ("完成", "線画", "トーン"):
        assert (tmp_path / "案" / "panel1" / "1" / f"{name}.png").exists()
    manifest = json.loads((tmp_path / "依頼" / "example-2pt" / "背景.json").read_text(encoding="utf-8"))
    assert manifest["takes"][0]["panel"] == "panel1" and manifest["takes"][0]["files"]["完成"] == "案/panel1/1/完成.png"
    # Again: a new take, and --only-changed builds nothing when nothing changed.
    again = run_blockout(tmp_path / "指示.json", preview_dpi=60, only_changed=True, log=lambda *_: None)
    assert again[0]["status"] == "unchanged"


@needs_blender
def test_rolled_three_point_camera_checks_out(tmp_path):
    from name_blockout.instruction import frame_of
    from name_blockout.pipeline import run_blockout

    box = (10.0, 20.0, 210.0, 120.0)
    f = frame_of({"boxMm": list(box), "dpi": 100.0})
    truth = true_camera(f.width, f.height, 650.0, 35.0, 30.0, 6.0, (f.width / 2 + 30, f.height / 2 - 20))
    shot = shot_from_camera(truth, 3, box, 100.0)
    data = {"format": "name-blockout/instruction", "formatVersion": 1, "shots": [shot]}
    (tmp_path / "指示.json").write_text(json.dumps(data), encoding="utf-8")
    reports = run_blockout(tmp_path / "指示.json", preview_dpi=60, render=False, log=lambda *_: None)
    check = json.loads(Path(reports[0]["check"]).read_text(encoding="utf-8"))
    assert check["pass"], check
    assert any("縦" in c["name"] or "-Z" in c["name"] or "+Z" in c["name"] for c in check["checks"])


@needs_blender
def test_far_layers_and_panorama(tmp_path):
    """遠景.png carries the panorama, its horizon on the camera's; the take lists 遠景 and the credits."""
    import bpy

    from name_blockout.pipeline import run_blockout

    data = json.loads((ROOT / "examples" / "far" / "指示.json").read_text(encoding="utf-8"))
    assets = tmp_path / "素材"
    assets.mkdir()
    # A synthetic 360° sky: light above its middle row (the horizon), dark below.
    w, h = 256, 128
    img = bpy.data.images.new("sky", w, h, float_buffer=True)
    pixels = []
    for y in range(h):  # Blender's rows go bottom up
        v = 0.15 if y < h // 2 else 1.0
        pixels += [v, v, v, 1.0] * w
    img.pixels = pixels
    img.filepath_raw = str(assets / "sky.hdr")
    img.file_format = "HDR"
    img.save()
    (assets / "素材.json").write_text(
        json.dumps({"assets": [{"name": "空", "kind": "panorama", "file": "sky.hdr", "license": "CC0-1.0"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    data["folders"] = {"assets": "素材"}
    data["shots"][0]["far"] = [{"kind": "panorama", "asset": "空"}]
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    reports = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None)
    r = reports[0]
    assert r["pass"] and set(r["files"]) == {"完成", "線画", "トーン", "遠景"}
    plan = json.loads((tmp_path / "blockout" / "panel1" / "1" / "plan.json").read_text(encoding="utf-8"))
    far = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / "遠景.png"))
    fw, fh = far.size
    px = far.pixels[:]

    def grey(x, y_from_top):
        i = ((fh - 1 - y_from_top) * fw + x) * 4
        return px[i], px[i + 3]

    horizon = plan["targets"]["horizonPx"][0] * fh / plan["frame"]["sizePx"][1]
    # The sky image is coarse (256 px round), so look a little away from the horizon.
    above, alpha = grey(2, int(horizon) - 15)
    below, _ = grey(2, int(horizon) + 15)
    assert alpha == 1.0 and above > below + 0.1, (above, below)
    edge = next(y for y in range(fh) if grey(2, y)[0] < (above + below) / 2)
    assert abs(edge - horizon) < 6, (edge, horizon)
    assert (tmp_path / "blockout" / "panel1" / "1" / "credits.json").exists()


@needs_blender
def test_develop_example(tmp_path):
    """The development: the same layout, lit by the afternoon sun; shadows fall away from it, tones by material."""
    import bpy

    from name_blockout.pipeline import run_blockout

    shutil.copy(ROOT / "examples" / "develop" / "指示.json", tmp_path / "指示.json")
    reports = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)
    r = reports[0]
    check = json.loads(Path(r["check"]).read_text(encoding="utf-8"))
    light = next(c for c in check["checks"] if c["name"] == "影の向き")
    assert r["pass"] and light["pass"] and light["tested"] >= 2, light
    assert light["faces"]["shadow"][1] >= 20 and light["faces"]["sunny"][1] >= 20, light
    # (Outdoors the joints end where they crowd, as before.)
    assert "jointsToWall" not in light["lines"], light["lines"]
    # The check sees a wrong light: the shadows the other way round fail it (the scene is still the one built).
    from name_blockout.blender.develop import shadow_check

    plan = json.loads((tmp_path / "blockout" / "panel1" / "1" / "plan.json").read_text(encoding="utf-8"))
    mask = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / "影.png"))
    fw, fh = mask.size
    shown = [a > 0.1 for a in mask.pixels[3::4]]
    import numpy as np

    shadow = np.array(shown, dtype=bool).reshape(fh, fw)[::-1]
    assert shadow_check(plan, None, shadow, None, sun=True)["pass"]
    assert not shadow_check(plan, None, ~shadow, None, sun=True)["pass"]
    # Outdoors without far layers asked for, the development adds them (and draws 遠景 on its own).
    assert set(r["files"]) == {"完成", "線画", "トーン", "影", "遠景"}
    assert r["note"].startswith("開発（光と材質、name-blockout）: 午後・晴れ・日差しは")
    shade = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / "影.png"))
    alpha = shade.pixels[3::4]
    assert 0.02 < sum(1 for a in alpha if a > 0.1) / len(alpha) < 0.6
    built = json.loads((tmp_path / "blockout" / "panel1" / "1" / "built.json").read_text(encoding="utf-8"))
    assert built["mode"] == "develop"
    # A Blockout of the same shot does not count as the development's last build.
    again = run_blockout(tmp_path / "指示.json", preview_dpi=60, only_changed=True, log=lambda *_: None, develop=True)
    assert again[0]["status"] == "unchanged"
    # The layout from above is written with the take (俯瞰図), and the take can go to a critic: beside a reference
    # (here the Blockout-like line picture of the same take: emptier than the finished one, so nothing is too empty).
    assert (tmp_path / "俯瞰図" / "panel1.svg").exists() and (tmp_path / "blockout" / "panel1" / "1" / "俯瞰図.svg").exists()
    from name_blockout.cli import main

    reference = tmp_path / "案" / "panel1" / "1" / "線画.png"
    assert main(["critique", str(tmp_path / "指示.json"), "--shot", "panel1", "--reference", str(reference), "--json"]) == 0
    pack = tmp_path / "講評" / "panel1" / "1"
    numbers = json.loads((pack / "数字.json").read_text(encoding="utf-8"))
    assert numbers["take"] == "1" and numbers["density"]["sameFraming"] and numbers["density"]["pass"], numbers["density"]
    assert numbers["lines"]["widthsMm"] and numbers["density"]["take"]["dark"] > 0
    sheet = bpy.data.images.load(str(pack / "並べた絵.png"))
    assert sheet.size[0] > 2 * 0.9 * fw and sheet.size[1] == fh
    answer = tmp_path / "答え.json"
    answer.write_text(json.dumps({"problems": []}), encoding="utf-8")
    assert main(["critique", str(tmp_path / "指示.json"), "--shot", "panel1", "--answer", str(answer)]) == 0
    assert (pack / "講評.json").exists()


@needs_blender
def test_develop_indoors_and_beta(tmp_path):
    """A sofa indoors under a window, painted black: lit from the window, its lines drawn white over the ベタ."""
    import bpy
    import numpy as np

    from name_blockout.pipeline import run_blockout

    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    shot = data["shots"][0]
    shot["objects"][0]["label"] = "ソファ"
    shot["look"] = {"timeOfDay": "evening", "light": {"key": "window"}, "materials": [{"target": "o1", "material": "黒い塗装"}]}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)[0]
    assert r["pass"], r["note"]
    assert "屋内・夕方・明かりは窓から" in r["note"] and "look.materials/ground=白地" in r["note"]

    def load(name):
        image = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / f"{name}.png"))
        w, h = image.size
        return np.array(image.pixels[:], dtype=np.float32).reshape(h, w, 4)

    tone, done, lines = load("トーン"), load("完成"), load("線画")
    beta = (tone[..., 3] > 0.5) & (tone[..., :3].max(axis=-1) < 0.05)
    assert beta.sum() > 1000
    drawn = beta & (lines[..., 3] > 0.5)
    # (Most: a sofa's outline, a pen size thicker since r5, lies half over the ベタ's edge and stays black there.)
    assert drawn.sum() > 10 and (done[drawn][:, 0] > 0.5).mean() > 0.7


@needs_blender
def test_develop_under_a_ceiling_light(tmp_path):
    """Indoors under the room's light (nearly overhead, soft): the ground beside things is not checked, the faces are."""
    from name_blockout.pipeline import run_blockout

    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    shot = data["shots"][0]
    shot["objects"][0]["label"] = "ソファ"
    shot["look"] = {"setting": "indoor", "timeOfDay": "evening", "light": {"key": "interior"}}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)[0]
    check = json.loads(Path(r["check"]).read_text(encoding="utf-8"))
    light = next(c for c in check["checks"] if c["name"] == "影の向き")
    assert r["pass"] and light["pass"], light
    assert light["shadowSide"][1] == 0 and light["sunnySide"][1] == 0 and light["faces"]["sunny"][1] >= 20, light
    assert "天井の明かり" in r["note"]
    # A room's floor keeps its joints to its wall, not ended where they crowd (2026-12-08: a strip of bare floor
    # before the wall, "another floor, the sofas afloat"; three readers of three chose them run to the wall).
    assert light["lines"].get("jointsToWall") is True, light["lines"]


@needs_blender
def test_develop_a_room_with_a_window(tmp_path):
    """Indoors: the room's walls, ceiling and window drawn round the things, lit through the window; the check passes
    (the walls cast no shadow, and the check looks through them the same way)."""
    import bpy
    import numpy as np

    from name_blockout.pipeline import run_blockout

    shutil.copy(ROOT / "examples" / "indoor" / "指示.json", tmp_path / "指示.json")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)[0]
    check = json.loads(Path(r["check"]).read_text(encoding="utf-8"))
    light = next(c for c in check["checks"] if c["name"] == "影の向き")
    assert r["pass"] and light["pass"], r["note"]
    assert light["faces"]["shadow"][1] >= 50 and light["faces"]["sunny"][1] >= 50, light
    assert "明かりは窓から" in r["note"] and "room.windows" in r["note"]
    # The take's note says the room and where its light comes in, as the plan does.
    assert "。部屋 " in r["note"] and "窓の光は" in r["note"], r["note"]
    image = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / "線画.png"))
    w, h = image.size
    lines = np.array(image.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1]
    # The ceiling's corners are drawn high in the picture (above everything standing in the room): folds, so thin
    # ones (paler than a full line at this size).
    assert (lines[: h * 3 // 10, :, 3] > 0.1).sum() > w // 2


@needs_blender
def test_a_room_under_its_lamps_is_toned_by_how_its_faces_turn(tmp_path):
    """Under the room's lamps (r1 of the production check: ceiling and walls one grey, "no telling which way they
    face"): the ceiling is a step over white, and the walls in the lamps' shade take different steps as they turn to
    the eye; the lines' foreground is the room's (not a street's 20 m)."""
    import bpy
    import numpy as np

    from name_blockout.pipeline import run_blockout

    data = json.loads((ROOT / "examples" / "indoor" / "指示.json").read_text(encoding="utf-8"))
    data["shots"][0]["look"] = {"setting": "indoor", "timeOfDay": "evening", "light": {"key": "interior"}}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)[0]
    check = json.loads(Path(r["check"]).read_text(encoding="utf-8"))
    light = next(c for c in check["checks"] if c["name"] == "影の向き")
    assert light["lines"]["foregroundM"] < 10, light["lines"]
    assert "betaShare" in light["tones"], light["tones"]
    image = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / "トーン.png"))
    w, h = image.size
    tone = np.array(image.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1]
    density = np.round(1.0 - tone[..., 0], 2)
    # The ceiling (the picture's top rows): at most a step over its lit tone.
    assert np.median(density[: h // 10]) <= 0.15, np.unique(density[: h // 10], return_counts=True)
    # The walls in shade: more than one step among them, the one square on white (r7: from a step over, a room's
    # white walls, shelves and pots came out one 30 % sheet).
    walls = density[h // 4 : h // 2]
    assert len({v for v in np.unique(walls) if v <= 0.5 and (walls == v).mean() > 0.03}) >= 2, np.unique(walls, return_counts=True)
    assert (walls == 0.0).mean() > 0.3 and (walls >= 0.3).mean() < 0.3, np.unique(walls, return_counts=True)
    # The 影 layer is shade the finish draws: none on the white wall square on (r9: half the shadow blocks white).
    shade_image = bpy.data.images.load(str(tmp_path / "案" / "panel1" / "1" / "影.png"))
    shade = np.array(shade_image.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1]
    shown = tone[..., 3] > 0.5
    assert not (shown & (shade[..., 3] > 0.1) & (density == 0.0)).any()


def _chair_blend(folder: Path) -> None:
    """A 素材 made here: a chair (seat, back, four legs) in a collection 椅子, its front toward −Y."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("椅子")
    bpy.context.scene.collection.children.link(coll)
    parts = {
        "座面": ((0, 0, 0.45), (0.45, 0.45, 0.05)),
        "背もたれ": ((0, 0.2, 0.75), (0.45, 0.05, 0.55)),
        **{f"脚{i}": ((x, y, 0.21), (0.04, 0.04, 0.42)) for i, (x, y) in enumerate(((-0.2, -0.2), (0.2, -0.2), (-0.2, 0.2), (0.2, 0.2)))},
    }
    for name, (centre, size) in parts.items():
        mesh = bpy.data.meshes.new(name)
        hx, hy, hz = (v / 2 for v in size)
        verts = [(centre[0] + sx * hx, centre[1] + sy * hy, centre[2] + sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        mesh.from_pydata(verts, [], faces)
        coll.objects.link(bpy.data.objects.new(name, mesh))
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "chair.blend"))
    (folder / "素材.json").write_text(
        json.dumps({"assets": [{"name": "椅子", "kind": "thing", "file": "chair.blend", "license": "own"}]}, ensure_ascii=False),
        encoding="utf-8",
    )


def _kit_chair(folder: Path) -> None:
    """A kit made here: a chair as a glTF file, its front toward +X (its back rest at −X; turnDeg −90 stands it as
    the tool's shapes do), its legs of a material named metal, its seat and back rest of one named carpet."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    metal, carpet = bpy.data.materials.new("metal"), bpy.data.materials.new("carpet")
    parts = {
        "seat": ((0, 0, 0.45), (0.45, 0.45, 0.05), carpet),
        "back": ((-0.2, 0, 0.75), (0.05, 0.45, 0.55), carpet),
        **{
            f"leg{i}": ((x, y, 0.21), (0.04, 0.04, 0.42), metal)
            for i, (x, y) in enumerate(((-0.2, -0.2), (0.2, -0.2), (-0.2, 0.2), (0.2, 0.2)))
        },
    }
    for name, (centre, size, material) in parts.items():
        mesh = bpy.data.meshes.new(name)
        hx, hy, hz = (v / 2 for v in size)
        verts = [(centre[0] + sx * hx, centre[1] + sy * hy, centre[2] + sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
        mesh.materials.append(material)
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, mesh))
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(folder / "chair.glb"), export_format="GLB")
    (folder / "素材.json").write_text(
        json.dumps(
            {
                "assets": [
                    {
                        "name": "kit:chair",
                        "kind": "thing",
                        "file": "chair.glb",
                        "kinds": ["chair"],
                        "sizeM": [0.45, 0.45, 1.025],
                        "turnDeg": -90,
                        "license": "CC0-1.0",
                        "source": "https://example.org/chair",
                        "author": "test",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _desk_blend(folder: Path) -> None:
    """A 素材 made here: an office desk (its top 0.72 m up on two side panels and a back panel), front −Y."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("机")
    bpy.context.scene.collection.children.link(coll)
    parts = {
        "天板": ((0, 0, 0.7), (1.2, 0.7, 0.04)),
        "袖L": ((-0.58, 0, 0.34), (0.04, 0.66, 0.68)),
        "袖R": ((0.58, 0, 0.34), (0.04, 0.66, 0.68)),
        "幕板": ((0, 0.33, 0.4), (1.12, 0.02, 0.5)),
    }
    for name, (centre, size) in parts.items():
        mesh = bpy.data.meshes.new(name)
        hx, hy, hz = (v / 2 for v in size)
        verts = [(centre[0] + sx * hx, centre[1] + sy * hy, centre[2] + sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
        coll.objects.link(bpy.data.objects.new(name, mesh))
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "desk.blend"))
    (folder / "素材.json").write_text(
        json.dumps({"assets": [{"name": "机", "kind": "thing", "file": "desk.blend", "license": "own"}]}, ensure_ascii=False),
        encoding="utf-8",
    )


@needs_blender
def test_in_a_room_the_floor_under_a_desk_is_no_black_bar(tmp_path):
    """In a room the floor under a desk keeps its shade's tone: no ベタ on a floor or a top (2026-12-08: the black
    under a desk and the sofas read as "a vent or a stand", and three readers of three, in two rooms, chose the
    picture without it; r7 had asked for it). The picture's black is on standing faces."""
    from name_blockout.blender.picture import load
    from name_blockout.camera import fit_camera
    from name_blockout.pipeline import run_blockout

    _desk_blend(tmp_path / "素材")
    data = json.loads((ROOT / "examples" / "indoor" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"][1]["label"] = "机"
    shot["objects"][1]["sizeM"] = [1.2, 0.7, 0.72]
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True, keep_ng=True)[0]
    take = tmp_path / "blockout" / "panel1" / r["take"]
    check = json.loads((take / "check.json").read_text(encoding="utf-8"))
    tones = next(c["tones"] for c in check["checks"] if "tones" in c)
    plan = json.loads((take / "plan.json").read_text(encoding="utf-8"))
    desk = next(o for o in plan["objects"] if o["id"] == "o2")["placed"]
    tone = load(take / "render" / "トーン.png")
    camera = fit_camera(shot)
    camera.position = tuple(plan["camera"]["positionM"])
    sx, sy = tone.shape[1] / camera.width, tone.shape[0] / camera.height
    cx, cy, _ = desk["centreM"]
    under = [camera.project((cx + dx, cy + dy, 0.01)) for dx in (-0.3, 0.0, 0.3) for dy in (-0.1, 0.0, 0.1)]
    seen = [(round(q[1] * sy), round(q[0] * sx)) for q in under if q is not None]
    seen = [(y, x) for y, x in seen if 0 <= y < tone.shape[0] and 0 <= x < tone.shape[1]]
    assert seen and not any(tone[y, x, 0] < 0.05 for y, x in seen), [tone[y, x, 0] for y, x in seen]
    # (What black the picture has is still reported.)
    assert "betaShare" in tones
    # The author's default in a room: the near shadows hatched over their tone, as far as the strokes stay under
    # 5 cm apart in the place (hatchMostM: farther than this room's near shadows).
    said = next(c["touch"] for c in check["checks"] if "touch" in c)
    most = next(c["lines"] for c in check["checks"] if "lines" in c)["hatchMostM"]
    assert said["shade"] == "both" and said["hatchShare"] > 0 and most > 3.0, (said, most)


@needs_blender
def test_develop_sets_down_the_kits_model_for_a_thing_of_its_kind(tmp_path):
    """No 素材 named for the chair: the kit's chair stands in for the tool's shape (a glTF file, turned to stand as
    the tool's shapes do, its front to the camera, fitted in the box), each of its materials as the library's its
    name says (metal: 金属; carpet: 布); the credits name it."""
    import bpy
    from mathutils import Vector

    from name_blockout.pipeline import run_blockout

    _kit_chair(tmp_path / "kit")
    data = json.loads((ROOT / "examples" / "indoor" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"kit": "kit"}
    shot = data["shots"][0]
    shot["objects"][1]["label"] = "椅子"
    shot["objects"][1]["sizeM"] = [0.6, 0.6, 1.0]
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True, keep_ng=True)[0]
    plan = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "plan.json").read_text(encoding="utf-8"))
    chair = next(o for o in plan["objects"] if o["id"] == "o2")
    assert chair["asset"]["name"] == "kit:chair" and chair["asset"]["turnDeg"] == -90
    credits = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "credits.json").read_text(encoding="utf-8"))
    assert any(c.get("name") == "kit:chair" and c.get("license") == "CC0-1.0" for c in credits), credits
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "blockout" / "panel1" / r["take"] / "scene.blend"))
    holder = bpy.data.objects["NB_thing_o2"]
    parts = [o for o in holder.children_recursive if o.type == "MESH"]
    seat = next(o for o in parts if o.name.startswith("seat"))
    back = next(o for o in parts if o.name.startswith("back"))
    points = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
    assert abs(min(p.z for p in points)) < 1e-3 and 0.9 < max(p.z for p in points) <= 1.0 + 1e-3
    cam = Vector(plan["camera"]["positionM"])
    seat_c = sum((seat.matrix_world @ Vector(c) for c in seat.bound_box), Vector()) / 8
    back_c = sum((back.matrix_world @ Vector(c) for c in back.bound_box), Vector()) / 8
    assert (back_c.xy - cam.xy).length > (seat_c.xy - cam.xy).length
    leg = next(o for o in parts if o.name.startswith("leg"))
    assert list(leg["nb_thing_materials"]) == ["金属"] and list(seat["nb_thing_materials"]) == ["布"]
    assert leg.material_slots[0].material.name.startswith("NB_dev_lib_金属") or "金属" in leg.material_slots[0].material.name


@needs_blender
def test_develop_draws_a_thing_as_its_asset(tmp_path):
    """A thing with a 素材: the Blockout keeps its box, the development puts the 素材 in its place (turned to the
    camera, fitted in the box), with a part given its own material; the checks still pass."""
    import bpy
    from mathutils import Vector

    from name_blockout.pipeline import run_blockout

    _chair_blend(tmp_path / "素材")
    data = json.loads((ROOT / "examples" / "indoor" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"][1]["label"] = "椅子"
    shot["objects"][1]["sizeM"] = [0.6, 0.6, 1.0]
    shot["look"]["materials"].append({"target": "座面", "material": "黒い塗装"})
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    blockout = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None)[0]
    assert blockout["pass"], blockout["note"]
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "blockout" / "panel1" / "1" / "scene.blend"))
    assert "NB_obj_o2" in bpy.data.objects and "NB_thing_o2" not in bpy.data.objects

    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)[0]
    assert r["pass"], r["note"]
    plan = json.loads((tmp_path / "blockout" / "panel1" / "2" / "plan.json").read_text(encoding="utf-8"))
    assert "素材に差し替え: 椅子（椅子）" in plan["notes"]
    assert "素材に差し替え: 椅子（椅子）" in r["note"]
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "blockout" / "panel1" / "2" / "scene.blend"))
    # Things without a 素材 get the tool's detailed shapes: the sofa its cushions, the shelf its books.
    sofa = [o for o in bpy.data.objects["NB_thing_o1"].children if o.get("nb_part") == "座面のクッション"]
    books = [o for o in bpy.data.objects["NB_thing_o3"].children if o.get("nb_part") == "本"]
    assert sofa and len(books) > 20 and books[0]["nb_material"] == "布"
    holder = bpy.data.objects["NB_thing_o2"]
    seat = next(o for o in holder.children if o.name.startswith("座面"))
    back = next(o for o in holder.children if o.name.startswith("背もたれ"))
    # Fitted in the box (1.0 m high: the chair's 1.025 m scaled a little down), standing on the floor.
    points = [o.matrix_world @ Vector(c) for o in holder.children for c in o.bound_box]
    assert abs(min(p.z for p in points)) < 1e-3 and 0.9 < max(p.z for p in points) <= 1.0 + 1e-3
    # Its front toward the camera: the back rest is farther from the camera than the seat's middle.
    cam = Vector(plan["camera"]["positionM"])
    seat_c = seat.matrix_world @ Vector((0, 0, 0.45))
    back_c = back.matrix_world @ Vector((0, 0.2, 0.75))
    assert (back_c.xy - cam.xy).length > (seat_c.xy - cam.xy).length
    assert seat.data.materials[0].name.startswith("NB_dev_part_座面")


def _house_blend(folder: Path) -> None:
    """A place made here: walls, a ceiling and a roof above the eye, a tree's leaves, a van to move, a sign to hide,
    a light and a mannequin (D_Aunt) the modeller left in."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("家")
    bpy.context.scene.collection.children.link(coll)
    boxes = {
        "Wall_N": ((0, 12, 1.4), (12, 0.2, 2.8), "Plaster"),
        "Ceiling": ((0, 6, 2.5), (12, 12, 0.1), "Plaster"),
        "Roof": ((0, 6, 3.4), (13, 13, 0.6), "Roof_tiles"),
        "Tree_leaves": ((-8, 20, 4), (4, 4, 4), "Leaf"),
        "VAN": ((400, 0, 1), (4.5, 1.8, 2), "Paint"),
        "Sign_board": ((3, 8, 1), (1, 0.1, 1), "Paint"),
        "D_Aunt": ((1, 5, 0.8), (0.4, 0.3, 1.6), "Skin"),
        "Old_take": ((-3, 8, 1), (1, 1, 2), "Paint"),
        "Solar_panel": ((2, 6, 3.4), (3, 2, 0.05), "Panel"),
        # A loft's floor under the camera: the room's floor is still the one below it.
        "Loft": ((0, 0, 0.95), (2, 2, 0.1), "Wood"),
    }
    for name, (centre, size, mat) in boxes.items():
        mesh = bpy.data.meshes.new(name)
        hx, hy, hz = (v / 2 for v in size)
        verts = [(centre[0] + sx * hx, centre[1] + sy * hy, centre[2] + sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        mesh.from_pydata(verts, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
        mesh.materials.append(bpy.data.materials.new(mat))
        coll.objects.link(bpy.data.objects.new(name, mesh))
    bpy.data.objects["Old_take"].hide_render = True
    bpy.data.objects["VAN"].hide_render = True
    # The van's paint is black only in the viewport's colour (as a .blend drawn with an emission shader keeps it).
    bpy.data.materials["Paint"].diffuse_color = (0.03, 0.03, 0.03, 1.0)
    # The room's floor at the light's ground's height (z 0): they must not shade each other.
    floor = bpy.data.meshes.new("Floor")
    floor.from_pydata([(-6, -6, 0), (6, -6, 0), (6, 14, 0), (-6, 14, 0)], [], [(0, 1, 2, 3)])
    floor.materials.append(bpy.data.materials.new("Lawn"))
    coll.objects.link(bpy.data.objects.new("Floor", floor))
    # A lot's ground with a bank down to a lower level (0.8 m): still a ground.
    bank = bpy.data.meshes.new("site_ground")
    bank.from_pydata(
        [(-20, -30, 0), (20, -30, 0), (20, -10, 0), (-20, -10, 0), (-20, -31, -0.8), (20, -31, -0.8)],
        [],
        [(0, 1, 2, 3), (4, 5, 1, 0)],
    )
    bank.materials.append(bpy.data.materials.new("Grass"))
    coll.objects.link(bpy.data.objects.new("site_ground", bank))
    # A shell: a wall and the ceiling over it in one mesh (as models often are).
    shell = bpy.data.meshes.new("Shell")
    shell.from_pydata([(-6, 14, 0), (6, 14, 0), (6, 14, 2.6), (-6, 14, 2.6), (-6, 2, 2.6), (6, 2, 2.6)], [], [(0, 1, 2, 3), (3, 2, 5, 4)])
    shell.materials.append(bpy.data.materials.new("Plaster"))
    coll.objects.link(bpy.data.objects.new("Shell", shell))
    # A roof kit: a parapet and a solar array modelled cell by cell (4 × 6 faces of 0.16 m) in one mesh.
    kit = bpy.data.meshes.new("Roof_kit")
    verts, faces, mats = [(4, 0, 3.0), (5, 0, 3.0), (5, 0, 3.4), (4, 0, 3.4)], [(0, 1, 2, 3)], [0]
    for i in range(4):
        for j in range(6):
            k = len(verts)
            x, y = 4 + i * 0.16, 1 + j * 0.16
            verts += [(x, y, 3.7), (x + 0.16, y, 3.7), (x + 0.16, y + 0.16, 3.7), (x, y + 0.16, 3.7)]
            faces.append((k, k + 1, k + 2, k + 3))
            mats.append(1)
    kit.from_pydata(verts, [], faces)
    kit.materials.append(bpy.data.materials.new("Parapet"))
    kit.materials.append(bpy.data.materials.new("solar"))
    for poly, m in zip(kit.polygons, mats):
        poly.material_index = m
    coll.objects.link(bpy.data.objects.new("Roof_kit", kit))
    lamp = bpy.data.objects.new("SUN", bpy.data.lights.new("SUN", "SUN"))
    coll.objects.link(lamp)
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "house.blend"))
    (folder / "素材.json").write_text(
        json.dumps({"assets": [{"name": "家", "kind": "place", "file": "house.blend", "license": "own"}]}, ensure_ascii=False),
        encoding="utf-8",
    )


@needs_blender
def test_develop_in_a_place(tmp_path):
    """A place (.blend): its light and mannequin left out, its van moved and sign hidden, its parts toned by their
    names, the leaves drawn by their outline; the eye level shows, so far layers go past it; the development does not
    draw over the Blockout's take; under the ceiling's light the ceiling and roof let it through."""
    import bpy

    from name_blockout.pipeline import run_blockout

    _house_blend(tmp_path / "素材")
    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"], shot["figures"] = [], []
    shot["camera"] = {"heightM": 1.5, "positionM": [0, 0, 1.5]}
    shot["place"] = {
        "asset": "家",
        "moves": [{"object": "VAN", "positionM": [8.4, -18.7, 1], "turnDeg": 90, "show": True}],
        "hide": ["Sign"],
    }
    shot["look"]["materials"] = []
    shot["output"] = {"take": "1"}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    said = []
    assert run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None)[0]["take"] == "1"
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=said.append, develop=True)[0]
    assert r["take"] == "2", r
    # The development is the Blockout's camera and layout (as_designed), told so and kept with what was built.
    assert any("Blockout 案1" in line for line in said), said
    made = [json.loads((tmp_path / "blockout" / "panel1" / n / "built.json").read_text(encoding="utf-8")) for n in ("1", "2")]
    assert "designTake" not in made[0] and made[1]["designTake"] == "1" and made[1]["asked"]["camera"] == shot["camera"]
    assert made[0]["shot"]["camera"] == made[1]["shot"]["camera"] and made[0]["shot"]["place"] == made[1]["shot"]["place"]
    assert (tmp_path / "案" / "panel1" / "1" / "完成.png").exists()
    plan = json.loads((tmp_path / "blockout" / "panel1" / "2" / "plan.json").read_text(encoding="utf-8"))
    assert plan["far"] and any("遠景が決まっていないので" in n for n in plan["notes"])
    # The top view holds what the place holds, as it stands in the scene (the van where it was moved to).
    top = json.loads((tmp_path / "俯瞰図" / "panel1.json").read_text(encoding="utf-8"))
    outlines = {o["name"]: o for o in top["place"]["outlines"]}
    assert outlines["site_ground"]["ground"] and not outlines["VAN"]["ground"]
    assert "D_Aunt" not in outlines and "Sign_board" not in outlines
    assert (tmp_path / "blockout" / "panel1" / "2" / "俯瞰図.svg").exists()
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "blockout" / "panel1" / "2" / "scene.blend"))
    names = {o.name for o in bpy.data.objects}
    assert (
        "D_Aunt" not in names
        and "Sign_board" not in names
        and not [o for o in bpy.data.objects if o.type == "LIGHT" and not o.name.startswith("NB_")]
    )
    van = bpy.data.objects["VAN"]
    from mathutils import Vector

    corners = [van.matrix_world @ Vector(c) for c in van.bound_box]
    # Each thing by its own outline (rings), not one convex blob; a ground by its edge alone.
    assert outlines["VAN"]["ringsM"] and "ringsM" not in outlines["site_ground"] and not top["place"]["cut"]
    van_x, van_y = ([q[i] for q in outlines["VAN"]["footprintM"]] for i in range(2))
    assert abs(min(van_x) - min(c.x for c in corners)) < 0.06 and abs(max(van_y) - max(c.y for c in corners)) < 0.06
    assert tuple(round(v, 3) for v in van.location) == (8.4, -18.7, 1.0) and abs(van.rotation_euler.z - 1.5708) < 1e-3
    assert bpy.data.objects["Roof"]["nb_place_materials"] == ["瓦"] and bpy.data.objects["Tree_leaves"].get("nb_foliage")
    # Left out of the .blend's renders: not in the place (unless shown); a dark paint is ベタ; panels outline only.
    assert "Old_take" not in names and not van.hide_render and van["nb_place_materials"] == ["黒い塗装"]
    assert bpy.data.objects["Solar_panel"].get("nb_foliage")
    # …its cells a grid in its tone.
    panel = bpy.data.objects["Solar_panel"]
    assert list(panel["nb_cell_slots"]) == [0] and not panel.get("nb_cell_faces")
    assert panel.material_slots[0].material.name.startswith("NB_dev_cells_"), panel.material_slots[0].material
    # A roof kit whose solar slot's faces are the cells: only that slot is dark, the joints come from its faces.
    kit = bpy.data.objects["Roof_kit"]
    assert list(kit["nb_cell_slots"]) == [1] and kit.get("nb_cell_faces")
    assert kit.material_slots[1].material.name.startswith("NB_dev_cell_faces_")
    assert not kit.material_slots[0].material.name.startswith("NB_dev_cell")
    marks = [v.value for v in kit.data.attributes["freestyle_face"].data]
    assert not marks[0] and all(marks[1:])  # the parapet keeps its lines, the cells are outline only
    # A large flat surface is ground: a floor white, a lawn in a lawn's tone (not a crown's: no foliage).
    assert bpy.data.objects["Floor"]["nb_place_materials"] == ["芝"] and not bpy.data.objects["Floor"].get("nb_foliage")
    assert bpy.data.objects["site_ground"]["nb_place_materials"] == ["芝"] and not bpy.data.objects["site_ground"].get("nb_foliage")
    assert bpy.data.objects["Shell"]["nb_place_materials"] == ["白壁"]
    # A ベタ thing's folds are drawn (white over it).
    assert bpy.data.objects["site_ground"].get("nb_ground")
    assert all(v.value for v in van.data.attributes["freestyle_edge"].data)
    # The development's line sets: the texture lines only (marked edges, fading with distance); none for far things.
    sets = [ls.name for ls in bpy.context.view_layer.freestyle_settings.linesets]
    assert "NB_lines_near_texture" in sets and not [n for n in sets if n.startswith("NB_lines_far")], sets
    check = json.loads((tmp_path / "blockout" / "panel1" / "2" / "check.json").read_text(encoding="utf-8"))
    lines = next(c for c in check["checks"] if c["name"] == "影の向き")["lines"]
    assert 1.5 <= lines["foregroundM"] <= 25 and lines["inkShare"] > 0, lines
    far = bpy.data.collections["NB_band_far"].all_objects
    assert far and all(o.data.materials[0].name == "NB_dev_far" for o in far if o.type == "MESH")

    shot["look"] = {"setting": "indoor", "light": {"key": "interior"}}
    shot["output"] = {}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", preview_dpi=60, log=lambda *_: None, develop=True)[0]
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "blockout" / "panel1" / r["take"] / "scene.blend"))
    assert not bpy.data.objects["Ceiling"].visible_shadow and not bpy.data.objects["Roof"].visible_shadow
    assert bpy.data.objects["Wall_N"].visible_shadow
    # The shell's ceiling split off from its wall: the ceiling lets the light through, the wall still casts.
    assert bpy.data.objects["Shell"].visible_shadow and len(bpy.data.objects["Shell"].data.polygons) == 1
    assert not bpy.data.objects["Shell_above"].visible_shadow and len(bpy.data.objects["Shell_above"].data.polygons) == 1
    assert bpy.data.objects["NB_light_ground"].data.vertices[0].co.z < -0.01
    light = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "check.json").read_text(encoding="utf-8"))
    faces = next(c for c in light["checks"] if c["name"] == "影の向き")["faces"]
    assert faces["sunny"][1] > 0 and faces["sunny"][0] / faces["sunny"][1] > 0.85, faces


@needs_blender
def test_a_place_indoors_is_cut_as_a_floor_plan():
    """A camera in a room: the place is cut 1.2 m over the floor (walls as lines, the roof and the lamp left out,
    the table by its outline); a camera in the garden sees the place whole."""
    import bpy

    from name_blockout.blender import measure as bmeasure
    from name_blockout.blender import scene as bscene

    bscene.reset()

    def boxes(name, items):
        verts, faces = [], []
        for x0, y0, z0, x1, y1, z1 in items:
            k = len(verts)
            verts += [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
            faces += [(k, k + 1, k + 3, k + 2), (k + 4, k + 5, k + 7, k + 6), (k, k + 1, k + 5, k + 4)]
            faces += [(k + 2, k + 3, k + 7, k + 6), (k, k + 2, k + 6, k + 4), (k + 1, k + 3, k + 7, k + 5)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj

    floor = 0.3
    walls = [(-4, -3, floor, 4, -2.8, 2.9), (-4, 2.8, floor, 4, 3, 2.9), (-4, -3, floor, -3.8, 3, 2.9), (3.8, -3, floor, 4, 3, 2.9)]
    things = [
        boxes("shell", walls + [(-4, -3, 0, 4, 3, floor)]),
        boxes("roof", [(-4.5, -3.5, 2.9, 4.5, 3.5, 3.1)]),
        boxes("table", [(-1, -0.5, floor, 1, 0.5, floor + 0.7)]),
        boxes("lamp", [(-0.1, -0.1, 2.3, 0.1, 0.1, 2.9)]),
        boxes("tree", [(9.8, -0.2, 0, 10.2, 0.2, 2.5), (8.5, -1.5, 2.5, 11.5, 1.5, 5.5)]),
    ]
    bpy.context.view_layer.update()

    cut = bmeasure.indoor_cut((0.5, 0.2, 1.9))
    assert cut and abs(cut["floorM"] - floor) < 1e-3 and abs(cut["cutM"] - (floor + 1.2)) < 1e-3
    assert abs(cut["ceilingM"] - 2.9) < 1e-3 and 3.5 < cut["roomReachM"] < 5.5
    assert bmeasure.indoor_cut((10.0, 6.0, 1.6)) is None  # in the garden
    assert bmeasure.indoor_cut((11.0, 0.5, 1.6)) is None  # under the tree's crown is not a room

    whole = {o["name"]: o for o in bmeasure.footprints(things)}
    assert set(whole) == {"shell", "roof", "table", "lamp", "tree"} and "sectionM" not in whole["shell"]
    plan = {o["name"]: o for o in bmeasure.footprints(things, cut["cutM"])}
    assert set(plan) == {"shell", "table", "tree"}  # the roof and the lamp are over the cut
    assert plan["shell"]["sectionM"] and not plan["table"]["sectionM"]
    xs = [q[0] for line in plan["shell"]["sectionM"] for q in line]
    ys = [q[1] for line in plan["shell"]["sectionM"] for q in line]
    assert (min(xs), max(xs), min(ys), max(ys)) == (-4.0, 4.0, -3.0, 3.0)
    # The tree by its trunk alone (its crown starts over the cut), and the trunk cut.
    tx = [q[0] for ring in plan["tree"]["ringsM"] for q in ring]
    assert max(tx) - min(tx) < 0.6 and plan["tree"]["sectionM"]
    wx = [q[0] for ring in whole["tree"]["ringsM"] for q in ring]
    assert max(wx) - min(wx) > 2.9


@needs_blender
def test_lines_on_beta_turn_white_and_a_narrow_beta_keeps_black_lines():
    """A line inside ベタ turns white, the ベタ's outline stays black; on a strip of ベタ narrower than a few reaches
    (a dark fascia) the lines stay black (white ones would be specks)."""
    import numpy as np

    from name_blockout.blender.develop import white_on_beta

    h, w = 40, 60
    tone = np.ones((h, w, 4), dtype=np.float32)
    tone[5:25, 30:55, :3] = 0.0  # a ベタ block
    lines = np.zeros((h, w, 4), dtype=np.float32)
    lines[15, 30:55, 3] = 1.0  # a seam across it, reaching its edges
    done = white_on_beta(lines, tone, 3)
    assert done[15, 42, 0] == 1.0 and done[15, 30, 0] == 0.0
    tone = np.ones((h, w, 4), dtype=np.float32)
    tone[10:16, 5:55, :3] = 0.0  # a dark fascia, 6 px high
    lines = np.zeros((h, w, 4), dtype=np.float32)
    lines[13, 5:55, 3] = 1.0
    assert white_on_beta(lines, tone, 2)[13, 30, 0] == 0.0


@needs_blender
def test_texture_lines_end_with_distance_and_are_never_paler():
    """A floor's joints are kept whole up to TEXTURE_REACH foregrounds off and gone a little farther."""
    import numpy as np

    from name_blockout.blender.develop import TEXTURE_END, TEXTURE_REACH, texture_reach

    distance = np.array([[1.0, 5.0 * TEXTURE_REACH, 5.0 * TEXTURE_REACH * (1 + TEXTURE_END), 500.0]], dtype=np.float32)
    kept = texture_reach(distance, 5.0)
    assert kept.tolist() == [[1.0, 1.0, 0.0, 0.0]]
    # The band where a line ends is short: a tenth of its reach.
    between = texture_reach(np.linspace(1.0, 100.0, 1000, dtype=np.float32)[None], 5.0)
    assert ((between > 0) & (between < 1)).mean() < 0.03
    # A tower 400 m off, the nearest thing in its panel: no floor lines, whatever its foreground (the far band).
    from name_blockout.far import FAR_M

    assert texture_reach(np.array([[FAR_M * 0.8, FAR_M, 400.0]], dtype=np.float32), 200.0).tolist() == [[1.0, 0.0, 0.0]]


@needs_blender
def test_the_default_hatches_the_near_shadows_only():
    """touch "both" (the author's default): the shadows HATCH_REACH foregrounds off are hatched, the farther ones
    keep their tone alone; "hatch" hatches them as far as the texture lines."""
    import numpy as np

    from name_blockout.blender.develop import HATCH_REACH, TEXTURE_REACH, hatch_reach

    distance = np.array([[1.0, 5.0 * HATCH_REACH, 5.0 * HATCH_REACH * 1.5, 5.0 * TEXTURE_REACH]], dtype=np.float32)
    assert hatch_reach(distance, 5.0, "both").tolist() == [[1.0, 1.0, 0.0, 0.0]]
    assert hatch_reach(distance, 5.0, "hatch").tolist() == [[1.0, 1.0, 1.0, 1.0]]
    # Counted from the nearest things when they are nearer than the foreground's least (r29 3804: a house 10–20 m off
    # behind a van 6.5 m off, both "near" by a 20 m foreground, hatched densest in the picture).
    van = np.array([[6.5, 6.5 * HATCH_REACH, 15.0, 20.0]], dtype=np.float32)
    assert hatch_reach(van, 20.0, "both", 6.5).tolist() == [[1.0, 1.0, 0.0, 0.0]]
    assert hatch_reach(van, 20.0, "both").tolist() == [[1.0, 1.0, 1.0, 1.0]]
    # …and no farther than where the strokes come 5 cm apart in the place (2026-12-08: a café from 21–30 m above,
    # nothing nearer, its building's shadow hatched 15 cm apart: "a striped sheet").
    from name_blockout.blender.develop import HATCH_PITCH_MOST_M, hatch_most

    most = hatch_most(2067.0, 12.05)  # a 35 mm lens on a page 2126 px wide, strokes 1.02 mm apart at 300 dpi
    assert abs(most - HATCH_PITCH_MOST_M * 2067.0 / 12.05) < 1e-9 and 8.0 < most < 9.0
    above = np.array([[21.0, 25.0, 31.0]], dtype=np.float32)
    assert hatch_reach(above, 21.07, "both", 21.07).tolist() == [[1.0, 1.0, 1.0]]
    assert hatch_reach(above, 21.07, "both", 21.07, most).tolist() == [[0.0, 0.0, 0.0]]
    # A room's near shadows stay hatched (the nearest things 4 m off, a 30 mm lens: as far as 6 m before and after).
    room = np.array([[3.0, 5.9, 9.0]], dtype=np.float32)
    assert hatch_reach(room, 4.0, "both", 4.0, hatch_most(1780.0, 12.05)).tolist() == [[1.0, 1.0, 0.0]]
    assert hatch_reach(room, 4.0, "hatch", 4.0, 1.0).tolist() == [[1.0, 1.0, 1.0]]  # hatching alone: as before


@needs_blender
def test_tops_in_the_light_are_the_lightest():
    """A face looking up in the light is TOP_LIGHTER less dense (a concrete roof's top comes out white); a dark
    tone (a solar panel's cells) and ベタ stay."""
    import numpy as np

    from name_blockout.blender.develop import TOP_LIGHTER, top_lighter

    shown = np.ones((1, 5, 3), dtype=np.float32)
    for i, density in enumerate((0.1, 0.35, 0.55, 1.0, 0.1)):
        shown[0, i] = 1.0 - density
    tops = np.array([[True, True, True, True, False]])
    out = 1.0 - top_lighter(shown, tops)[0, :, 0]
    assert np.allclose(out, [0.0, 0.35 - TOP_LIGHTER, 0.55, 1.0, 0.1], atol=1e-6)


@needs_blender
def test_where_two_materials_meet_on_a_ground_the_edge_is_marked():
    import bpy

    from name_blockout.blender.scene import mark_material_borders

    mesh = bpy.data.meshes.new("lot")
    # Three squares in a row: lawn, lawn, path.
    verts = [(x, y, 0.0) for y in (0, 1) for x in (0, 1, 2, 3)]
    mesh.from_pydata(verts, [], [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6)])
    for name in ("grass", "pave"):
        mesh.materials.append(bpy.data.materials.new(name))
    mesh.polygons[2].material_index = 1
    obj = bpy.data.objects.new("lot", mesh)
    assert mark_material_borders(obj) == 1
    marked = [tuple(sorted(e.vertices)) for e, m in zip(mesh.edges, mesh.attributes["freestyle_edge"].data) if m.value]
    assert marked == [(2, 6)]
    # Two pieces that share no edge (a path laid beside a lawn, 1 cm higher): the edge where they lie against each
    # other is marked once; the lot's own outer edges are not.
    apart = bpy.data.meshes.new("apart")
    verts = [(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0), (2, 0, 0.01), (3, 0, 0.01), (3, 1, 0.01), (2, 1, 0.01)]
    apart.from_pydata(verts, [], [(0, 1, 2, 3), (4, 5, 6, 7)])
    for name in ("grass", "pave"):
        apart.materials.append(bpy.data.materials[name])
    apart.polygons[1].material_index = 1
    obj = bpy.data.objects.new("apart", apart)
    assert mark_material_borders(obj) == 1
    marked = [tuple(sorted(e.vertices)) for e, m in zip(apart.edges, apart.attributes["freestyle_edge"].data) if m.value]
    assert marked in ([(1, 2)], [(4, 7)])
    # A kerb standing on the paving (its foot's open edges lie on the paving's face): its foot is marked.
    kerb = bpy.data.meshes.new("kerb")
    verts = [(0, 0, 0), (4, 0, 0), (4, 4, 0), (0, 4, 0)]
    verts += [(1, 1, 0), (3, 1, 0), (3, 1.2, 0), (1, 1.2, 0), (1, 1, 0.15), (3, 1, 0.15), (3, 1.2, 0.15), (1, 1.2, 0.15)]
    sides = [(4, 5, 9, 8), (5, 6, 10, 9), (6, 7, 11, 10), (7, 4, 8, 11), (8, 9, 10, 11)]
    kerb.from_pydata(verts, [], [(0, 1, 2, 3), *sides])
    for name in ("pave", "grass"):
        kerb.materials.append(bpy.data.materials[name])
    for poly in list(kerb.polygons)[1:]:
        poly.material_index = 1
    assert mark_material_borders(bpy.data.objects.new("kerb", kerb)) == 4
    # One material: nothing to tell apart.
    plain = bpy.data.meshes.new("plain")
    plain.from_pydata(verts, [], [(0, 1, 5, 4), (1, 2, 6, 5)])
    assert mark_material_borders(bpy.data.objects.new("plain", plain)) == 0


@needs_blender
def test_a_ground_that_is_no_rectangle_from_above_is_a_ground():
    """A lot with the street along it in one mesh (under half of the box round it) is a ground all the same: its
    lawn a ground's, not a crown's. A table's tops spread over a floor's width, or a low frame round a lot, are not."""
    import bpy

    from name_blockout.blender.scene import _flat_and_large

    def thing(name: str, slabs, walls=()) -> object:
        verts, faces = [], []
        for (x0, y0), (x1, y1), z in slabs:
            n = len(verts)
            verts += [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
            faces.append((n, n + 1, n + 2, n + 3))
        for (x0, y0), (x1, y1), z0, z1 in walls:
            n = len(verts)
            verts += [(x0, y0, z0), (x1, y1, z0), (x1, y1, z1), (x0, y0, z1)]
            faces.append((n, n + 1, n + 2, n + 3))
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        return bpy.data.objects.new(name, mesh)

    # A lot of 20 × 15 m, a street of 88 × 6 m along it: 46 % of the box round the two.
    lot = thing("lot_and_street", [((-6, -3), (14, 12), 0.0), ((-40, -9), (48, -3), -0.02)])
    assert _flat_and_large(lot, -0.02)
    # A rectangle, as before.
    assert _flat_and_large(thing("lawn", [((0, 0), (6, 4), 0.0)]), 0.0)
    # Tops apart (four tables of 4 m² at the corners of a hall) are no ground: no piece of 12 m².
    tables = thing("tables", [((x, y), (x + 2, y + 2), 0.7) for x in (0, 18) for y in (0, 10)])
    assert not _flat_and_large(tables, 0.0)
    # A lot's low walls in one mesh (0.4 m thick, 120 m of them along a street and up two sides): their tops are all
    # the mesh covers from above and joined make 12 m², but a strip is no ground.
    runs = [((0, 0), (120, 0.4)), ((0, 0.4), (0.4, 11)), ((60, 0.4), (60.4, 11))]
    tops = [(lo, hi, 1.8) for lo, hi in runs]
    sides = [w for (x0, y0), (x1, y1) in runs for w in (((x0, y0), (x1, y0), 0.0, 1.8), ((x0, y1), (x1, y1), 0.0, 1.8))]
    assert not _flat_and_large(thing("lot_walls", tops, sides), 0.0)
    # A low fence round a lot, a step of 13 m² at its gate: under half of what its faces cover is looking up.
    rails = [((0, 0), (40, 0), 0.0, 1.0), ((40, 0), (40, 30), 0.0, 1.0), ((40, 30), (0, 30), 0.0, 1.0), ((0, 30), (0, 0), 0.0, 1.0)]
    fence = thing("fence", [((1, 1), (7.5, 3), 0.1)], rails)
    assert not _flat_and_large(fence, 0.0)


@needs_blender
def test_a_lot_with_its_street_keeps_the_town_off_what_it_covers_not_off_the_box_round_it():
    """The place's own ground as the town keeps off it (ground_rects): a lot and its street in one mesh are the two
    rectangles they cover, so the land beside the lot along the street is the town's to stand on."""
    import bpy

    from name_blockout.blender.scene import cell_rects, ground_rects

    def ground(name: str, slabs) -> object:
        verts, faces = [], []
        for (x0, y0), (x1, y1), z in slabs:
            n = len(verts)
            verts += [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
            faces.append((n, n + 1, n + 2, n + 3))
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        obj["nb_ground"] = True
        return obj

    # A T of cells: a street three rows deep, a lot on it; cells apart come apart.
    street_and_lot = {(i, j) for i in range(20) for j in range(3)} | {(i, j) for i in range(5, 12) for j in range(3, 9)}
    assert cell_rects(street_and_lot) == [(0, 0, 20, 3), (5, 3, 12, 9)]
    assert cell_rects({(0, 0), (1, 0), (3, 0), (0, 1), (1, 1), (0, 3)}) == [(0, 0, 2, 2), (0, 3, 1, 4), (3, 0, 4, 1)]
    assert cell_rects(set()) == []

    def on(rects, x: float, y: float) -> bool:
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in rects)

    # A lot of 20 × 15 m, a street of 88 × 6 m along it.
    rects = ground_rects([ground("lot_and_street", [((-6, -3), (14, 12), 0.0), ((-40, -9), (48, -3), -0.02)])])
    assert len(rects) == 2, rects
    for want in ((-40, -9, 48, -3), (-6, -3, 14, 12)):
        assert any(all(abs(a - b) <= 0.26 for a, b in zip(r, want, strict=True)) for r in rects), rects
    assert on(rects, 4, 5) and on(rects, -30, -6) and on(rects, 40, -6)  # the lot, the street
    assert not on(rects, -25, 5) and not on(rects, 30, 5)  # the land on either side of the lot
    # A rectangle is its box, as before; and what is no ground is not told.
    lawn = ground("lawn", [((0, 0), (6, 4), 0.0)])
    assert ground_rects([lawn]) == [(0.0, 0.0, 6.0, 4.0)]
    del lawn["nb_ground"]
    assert ground_rects([lawn]) == []


@needs_blender
def test_a_places_road_gets_its_lines_and_gutters_and_a_lawn_none():
    """The sides of a place's own road (add_roadside): from its ground's asphalt faces that look up, one mesh of
    white lines and gutter slabs just over the road, part of the ground (no shadow, no line at its end); a place
    with no road gets none."""
    import bpy

    from name_blockout.blender.scene import ROADSIDE_SLOTS, add_roadside, reset, road_rects

    reset()

    def ground(name: str, slabs, guessed) -> object:
        verts, faces = [], []
        for (x0, y0), (x1, y1), z, _ in slabs:
            n = len(verts)
            verts += [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
            faces.append((n, n + 1, n + 2, n + 3))
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        for g in guessed:
            mesh.materials.append(bpy.data.materials.new(g))
        for poly, slab in zip(mesh.polygons, slabs, strict=True):
            poly.material_index = slab[3]
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj["nb_ground"] = True
        obj["nb_place_materials"] = guessed
        return obj

    lot = ground("lot_and_street", [((-6, -3), (14, 12), 0.0, 0), ((-40, -9), (48, -3), -0.02, 1)], ["芝", "アスファルト"])
    bpy.context.view_layer.update()
    assert [tuple(round(v, 2) for v in r) for r in road_rects([lot])] == [(-40.0, -9.0, 48.0, -3.0, -0.02)]
    side = add_roadside([lot])
    assert list(side["nb_place_materials"]) == list(ROADSIDE_SLOTS) and side["nb_street"] and side["nb_noshadow"]
    slots = [p.material_index for p in side.data.polygons]
    assert slots.count(0) == 2 and slots.count(1) == 2 * 147  # two lines; 88 m of slabs of 0.6 m a side
    zs = [v.co.z for v in side.data.vertices]
    assert -0.02 < min(zs) and max(zs) < 0.0
    ys = [v.co.y for v in side.data.vertices]
    assert abs(min(ys) + 9.0) < 1e-4 and abs(max(ys) + 3.0) < 1e-4
    lawn = ground("lawn", [((0, 0), (30, 8), 0.0, 0)], ["芝"])
    assert road_rects([lawn]) == [] and add_roadside([lawn]) is None


@needs_blender
def test_cell_gaps_between_faces_not_at_the_panel_edge():
    import numpy as np

    from name_blockout.blender.develop import cell_gaps

    ids = np.zeros((40, 40), dtype=np.float32)
    for i in range(4):
        for j in range(4):
            ids[5 + i * 8 : 13 + i * 8, 5 + j * 8 : 13 + j * 8] = 0.1 + 0.05 * (i * 4 + j)
    gaps = cell_gaps(ids, 4.0)
    assert gaps[12, 8] and gaps[8, 12]  # between two cells
    assert not gaps[4, 8] and not gaps[8, 8]  # the panel's edge, a cell's middle
    assert not cell_gaps(ids, 20.0).any()  # cells too small to show their joints


@needs_blender
def test_majority_removes_speckles_keeps_edges():
    import numpy as np

    from name_blockout.blender.develop import majority

    mask = np.zeros((30, 30), dtype=bool)
    mask[:, 15:] = True
    mask[5, 5] = True  # a speck in the light
    mask[20, 25] = False  # a speck in the shadow
    out = majority(mask, 2)
    assert not out[5, 5] and out[20, 25]
    assert (out[:, 15:] == True).all() and not out[:, :15].any()  # noqa: E712


@needs_blender
def test_device_cpu_when_asked_or_no_gpu(monkeypatch):
    from name_blockout.blender import render

    monkeypatch.setenv(render.DEVICE_ENV, "cpu")
    monkeypatch.setattr(render, "_chosen", None)
    assert render.choose_device() == "CPU"
    monkeypatch.setenv(render.DEVICE_ENV, "auto")
    monkeypatch.setattr(render, "_chosen", "GPU")  # as if a GPU were found
    assert render.choose_device(1098 * 482) == "CPU"  # a 150 dpi panel: readying the GPU costs more
    assert render.choose_device(4394 * 1928) == "GPU"
    monkeypatch.setattr(render, "_chosen", None)
    assert render.choose_device() in ("CPU", "GPU")


def _lot_from_above(folder: Path, half: float = 30.0, tree: bool = False) -> None:
    """A place seen from above: a flat-roofed block (its roof a concrete slab) with a glass front, on a lot (`half`
    across each way from its middle) that is lawn on one side and paving on the other; with `tree`, a tree in a
    planter before the block."""
    import bmesh
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.data.collections.new("家")
    bpy.context.scene.collection.children.link(coll)

    def box(name, lo, hi, material):
        (x0, y0, z0), (x1, y1, z1) = lo, hi
        verts = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
        faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.materials.append(bpy.data.materials.get(material) or bpy.data.materials.new(material))
        coll.objects.link(bpy.data.objects.new(name, mesh))

    box("shell", (-4, 0, 0), (4, 6, 3), "Plaster")
    box("slab", (-5, -1, 3), (5, 7, 3.3), "concrete")
    box("glass_front", (-3, -0.05, 0.3), (3, 0, 2.7), "Glass")
    if tree:
        box("tree_trunk", (-8.2, -8.2, 0), (-7.8, -7.8, 3), "bark")
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=2, radius=2.2)
        bmesh.ops.translate(bm, vec=(-8.0, -8.0, 4.6), verts=bm.verts)
        # …standing in a planter (part of the same object, as a potted plant is modelled: a second slot).
        pot = bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(1.4, 1.4, 0.9), verts=pot["verts"])
        bmesh.ops.translate(bm, vec=(-8.0, -8.0, 0.45), verts=pot["verts"])
        for face in {f for v in pot["verts"] for f in v.link_faces}:
            face.material_index = 1
        crown = bpy.data.meshes.new("tree_crown")
        bm.to_mesh(crown)
        bm.free()
        crown.materials.append(bpy.data.materials.new("leaf"))
        crown.materials.append(bpy.data.materials.get("concrete") or bpy.data.materials.new("concrete"))
        coll.objects.link(bpy.data.objects.new("tree_crown", crown))
    lot = bpy.data.meshes.new("site_ground")
    xs = (-half, 0, half)
    verts = [(x, y, 0.0) for y in (-half, half) for x in xs]
    lot.from_pydata(verts, [], [(0, 1, 4, 3), (1, 2, 5, 4)])
    for name in ("grass", "pave"):
        lot.materials.append(bpy.data.materials.new(name))
    lot.polygons[1].material_index = 1
    coll.objects.link(bpy.data.objects.new("site_ground", lot))
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "lot.blend"))
    (folder / "素材.json").write_text(
        json.dumps({"assets": [{"name": "家", "kind": "place", "file": "lot.blend", "license": "own"}]}, ensure_ascii=False),
        encoding="utf-8",
    )


@needs_blender
def test_develop_from_above_roof_white_windows_dark_lines_black(tmp_path):
    """A house seen from above by day, from an instruction written out at 150 dpi: developed at 300 dpi all the
    same; its concrete roof's top in the light is white, its glass front dark; where the lawn meets the paving the
    lot has a line; and no line is a pale hair."""
    import bpy
    import numpy as np

    from name_blockout.blender.picture import load
    from name_blockout.camera import fit_camera
    from name_blockout.instruction import frame_of
    from name_blockout.pipeline import run_blockout

    _lot_from_above(tmp_path / "素材")
    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"], shot["figures"] = [], []
    shot["frame"] = {"boxMm": [17, 17, 110, 77], "dpi": 150, "shapeMm": [[20, 20], [107, 20], [107, 74], [20, 74]]}
    shot["ruler"] = {"points": 2, "horizonMm": [[20, -23], [107, -23]], "vanishingMm": [[150, -23], [-40, -23]]}
    shot["camera"] = {"heightM": 15.0, "positionM": [-20, -22, 15.0], "lensMm": 37}
    shot["place"] = {"asset": "家"}
    shot["look"]["materials"] = []
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None, develop=True, keep_ng=True)[0]
    plan = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "plan.json").read_text(encoding="utf-8"))
    assert plan["frame"]["dpi"] == 150 and plan["render"]["dpi"] == 300
    assert plan["render"]["sizePx"] == [frame_of({**shot["frame"], "dpi": 300}).width, frame_of({**shot["frame"], "dpi": 300}).height]
    assert any("300dpi で描きます" in n for n in plan["notes"])

    camera = fit_camera(shot)

    def at(point):
        x, y = camera.project(point)
        return round(y * 2), round(x * 2)  # the instruction's pixels (150 dpi) → the picture's (300 dpi)

    tone = load(tmp_path / "案" / "panel1" / r["take"] / "トーン.png")
    roof = at((-4.5, -0.5, 3.3))
    assert 0 <= roof[0] < tone.shape[0] and 0 <= roof[1] < tone.shape[1], roof
    assert tone[roof][3] > 0.99 and tone[roof][:3].min() > 0.99, tone[roof]  # コンクリート 0.1 − the top's 0.15: white
    # A dark pane that mirrors what is before it (the lawn's tone here), not a solid black; across it the sky's
    # slanting streaks, left white (a pane in the light, near enough for a streak to show a pen wide).
    pane = np.array([tone[at((x / 10.0, -0.05, z / 10.0))][0] for x in range(-27, 28) for z in range(6, 25)])
    assert 0.3 < np.median(pane) <= 0.71 and 0.01 < (pane > 0.9).mean() < 0.3, (np.median(pane), (pane > 0.9).mean())
    # The lot's two materials keep their own tones (a lawn's, paving's: the top of a ground is not made lighter),
    # and are told apart by a line.
    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "blockout" / "panel1" / r["take"] / "scene.blend"))
    lot = bpy.data.objects["site_ground"]
    assert lot["nb_place_materials"] == ["芝", "敷石"] and sum(m.value for m in lot.data.attributes["freestyle_edge"].data) == 1
    lawn, paving = at((-3.0, -12.0, 0.0)), at((6.0, -12.0, 0.0))
    # (A picture with little white: its lightest grey, the paving's and the sunlit lawn's 10 %, is left white;
    # finish.lighten. The lawn is told from the paving by the line between them and by its blades.)
    assert tone[lawn][0] > 0.99 and tone[paving][0] > 0.99, (tone[lawn], tone[paving])
    lines = load(tmp_path / "案" / "panel1" / r["take"] / "線画.png")
    y, x = at((0.0, -12.0, 0.0))  # on the lawn's edge against the paving, before the house
    assert lines[y - 3 : y + 4, x - 3 : x + 4, 3].max() > 0.9
    # Lines are black: next to none of the picture is a faint line (a line's smooth edge is a pixel wide at most).
    alpha = lines[..., 3]
    faint, full = ((alpha > 0.05) & (alpha < 0.5)).sum(), (alpha >= 0.5).sum()
    assert full > 500 and faint < full, (faint, full)
    assert lines[alpha > 0.05][:, :3].max() < 0.05  # and none is grey
    # The lawn's texture: short blades in its front (the finest pen), none on the paving; each face of the lot
    # keeps its kind for them.
    assert list(lot["nb_ground_kinds"])[0] == "草"
    assert [round(v.value, 2) for v in lot.data.attributes["nb_ground_kind"].data] == [0.25, 0.0]
    check = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "check.json").read_text(encoding="utf-8"))
    said = next(c["groundMarks"] for c in check["checks"] if "groundMarks" in c)
    # (The nearest of them only, within MARKS_BAND of the nearest, MARKS_MOST at the most: the lawn beyond is its tone.)
    from name_blockout.groundmarks import MARKS_BAND, MARKS_MOST

    assert set(said) == {"草"} and 50 < said["草"]["marks"] <= MARKS_MOST, said
    assert said["草"]["toM"] <= said["草"]["fromM"] * MARKS_BAND + 0.01, said

    def inked(point) -> bool:
        if camera.project(point) is None:  # behind the camera
            return False
        y, x = at(point)
        return 0 <= y < alpha.shape[0] and 0 <= x < alpha.shape[1] and alpha[max(0, y - 30) : y + 31, max(0, x - 30) : x + 31].max() > 0.9

    lawn = [(float(x), float(y), 0.0) for x in range(-26, -2, 2) for y in range(-26, -3, 2)]
    paving = [(float(x), float(y), 0.0) for x in range(4, 27, 2) for y in range(-26, -7, 2)]
    assert sum(inked(p) for p in lawn) > 5 and not any(inked(p) for p in paving)


@needs_blender
def test_develop_with_the_shadows_hatched(tmp_path):
    """look.touch: the shadows hatched in the finest pen at 45° (their own tone kept under the strokes, not a deeper
    one), tones in 10 % steps, bold lines; the check says the touch it was drawn in."""
    import numpy as np

    from name_blockout.blender.picture import load
    from name_blockout.camera import fit_camera
    from name_blockout.pipeline import run_blockout

    _lot_from_above(tmp_path / "素材")
    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"], shot["figures"] = [], []
    shot["frame"] = {"boxMm": [17, 17, 110, 77], "dpi": 150, "shapeMm": [[20, 20], [107, 20], [107, 74], [20, 74]]}
    shot["ruler"] = {"points": 2, "horizonMm": [[20, -23], [107, -23]], "vanishingMm": [[150, -23], [-40, -23]]}
    shot["camera"] = {"heightM": 15.0, "positionM": [-20, -22, 15.0], "lensMm": 37}
    shot["place"] = {"asset": "家"}
    shot["look"]["materials"] = []
    shot["look"]["touch"] = {"shade": "hatch", "toneStep": 10, "lines": "bold"}
    shot["look"]["timeOfDay"] = "morning"  # the house's shadow falls to the west, on the lawn the camera sees
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    # The house is a sliver of this picture (the lawn is most of it): its check fails, and a picture that fails is
    # not handed over as a take; it stays in the work folder.
    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None, develop=True)[0]
    assert not r["pass"] and r["files"] == {} and (Path(r["withheld"]) / "完成.png").is_file()
    assert not (tmp_path / "案" / "panel1" / r["take"]).exists()
    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None, develop=True, keep_ng=True)[0]
    check = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "check.json").read_text(encoding="utf-8"))
    said = next(c["touch"] for c in check["checks"] if "touch" in c)
    assert (said["shade"], said["toneStep"], said["lines"], said["hatchDeg"]) == ("hatch", 10, "bold", 45.0)
    assert said["hatchShare"] > 0.005, said
    takes = tmp_path / "案" / "panel1" / r["take"]
    tone, lines, shade = (load(takes / f"{n}.png") for n in ("トーン", "線画", "影"))
    # Tones in 10 % steps.
    assert {round(float(v), 2) for v in 1.0 - tone[tone[..., 3] > 0.5][:, 0]} <= {round(i / 10, 2) for i in range(11)}
    # The lawn in the house's shadow: its lit tone (芝 0.15), hatched over (a quarter of it inked or so, with the
    # lawn's blades).
    camera = fit_camera(shot)

    def at(point):
        x, y = camera.project(point)
        return round(y * 2), round(x * 2)

    shaded = [at((float(x), float(y), 0.0)) for x in range(-14, -4) for y in range(-2, 12)]
    shaded = [(y, x) for y, x in shaded if 0 <= y < tone.shape[0] and 0 <= x < tone.shape[1] and shade[y, x, 3] > 0.1]
    assert len(shaded) > 5, len(shaded)
    assert np.median([tone[y, x, 0] for y, x in shaded]) > 0.7, [tone[p][0] for p in shaded]
    inked = np.mean([lines[max(0, y - 8) : y + 9, max(0, x - 8) : x + 9, 3].mean() for y, x in shaded])
    assert 0.12 < inked < 0.6, inked

    # No touch said: the author's default, a shadow's tone with the near shadows hatched over it. Here, from 15 m
    # above and 30 m off, none is near: the strokes would lie more than 5 cm apart on the lawn (stripes laid on the
    # ground, 2026-12-08), so the shadows keep their tone alone.
    data["shots"][0]["look"].pop("touch")
    data["shots"][0]["output"] = {}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None, develop=True, keep_ng=True)[0]
    check = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "check.json").read_text(encoding="utf-8"))
    both = next(c["touch"] for c in check["checks"] if "touch" in c)
    most = next(c["lines"] for c in check["checks"] if "lines" in c)["hatchMostM"]
    assert both["shade"] == "both" and both["hatchShare"] == 0 and most < 15.0, (both, most)


@needs_blender
def test_develop_a_town_round_the_place_and_a_tree_by_its_shade(tmp_path):
    """Looking down on a house whose lot ends inside the picture, with `surroundings: town`: houses stand beyond the
    lot (none on it, none before the house), toned and lined as built things; the place's tree (on the lawn before the house) has no outline of
    its own (a natural thing is told by its shade) while the house beside it keeps its lines."""
    import bpy
    import numpy as np

    from name_blockout.blender.picture import load
    from name_blockout.camera import fit_camera
    from name_blockout.pipeline import run_blockout
    from name_blockout.town import rect

    half = 14.0
    _lot_from_above(tmp_path / "素材", half=half, tree=True)
    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"], shot["figures"] = [], []
    shot["frame"] = {"boxMm": [17, 17, 110, 77], "dpi": 150, "shapeMm": [[20, 20], [107, 20], [107, 74], [20, 74]]}
    # The eye level 12 mm above the panel: the lot's far side and the ground beyond it are in the picture's top.
    shot["ruler"] = {"points": 2, "horizonMm": [[20, 8], [107, 8]], "vanishingMm": [[150, 8], [-40, 8]]}
    shot["camera"] = {"heightM": 14.0, "positionM": [-30, -30, 14.0], "lensMm": 37}
    shot["place"] = {"asset": "家"}
    shot["surroundings"] = {"kind": "town", "seed": 4, "street": {"axis": "X", "atM": -17.0}}
    shot["look"]["materials"] = []
    shot["look"]["north"] = "-X"  # the afternoon sun from the picture's right: the tree's shade side shows
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None, develop=True, keep_ng=True)[0]
    work = tmp_path / "blockout" / "panel1" / r["take"]
    plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    around = plan["surroundings"]
    assert around["houses"] and any(n.startswith("まわりは市街地") for n in plan["notes"])
    # Nothing of the town on the lot, and every house beyond the place's things from the camera.
    for q in (
        [q for h in around["houses"] for q in rect(h)] + [t["centreM"] for t in around["trees"]] + [p["centreM"] for p in around["poles"]]
    ):
        assert not (-half < q[0] < half and -half < q[1] < half), q
    origin = plan["camera"]["positionM"][:2]
    assert around["houses"][0]["distanceM"] > math.hypot(-origin[0], 3 - origin[1])

    bpy.ops.wm.open_mainfile(filepath=str(work / "scene.blend"))
    houses = bpy.data.objects["NB_town_houses"]
    slots = ["白壁", "コンクリート", "木", "瓦", "トタン", "ガラス", "金属", "黒い塗装"]
    assert list(houses["nb_place_materials"]) == slots and houses["nb_band"] == "middle"
    assert {p.material_index for p in houses.data.polygons} >= {0, 3, 5}  # walls, tiled roofs and windows at the least
    # A Japanese quarter: the plots' walls, cars in their car spaces, poles, and the wires between them (hairlines:
    # solid black, no line drawn along them, no shadow).
    assert around["walls"] and around["cars"] and around["poles"] and around["wires"]
    assert list(bpy.data.objects["NB_town_walls"]["nb_place_materials"]) == ["コンクリート"]
    assert list(bpy.data.objects["NB_town_cars"]["nb_place_materials"]) == slots and bpy.data.objects["NB_town_poles"]
    wires = bpy.data.objects["NB_town_wires"]
    assert wires.get("nb_hairline") and wires.get("nb_noshadow") and list(wires["nb_place_materials"]) == ["黒い塗装"]
    assert not wires.hide_render
    if around["hedges"]:
        assert bpy.data.objects["NB_town_hedges"].get("nb_natural")
    # The town's streets lie on its ground: asphalt with a white line along each edge, looking up, no shadow of
    # their own on the ground just under them.
    streets = bpy.data.objects["NB_town_streets"]
    assert list(streets["nb_place_materials"]) == ["アスファルト", "白線"] and {p.material_index for p in streets.data.polygons} == {0, 1}
    assert streets.get("nb_noshadow") and not streets.visible_shadow and all(p.normal.z > 0.99 for p in streets.data.polygons)
    assert bpy.data.objects["tree_crown"].get("nb_natural") and bpy.data.objects["tree_trunk"].get("nb_natural")
    assert not bpy.data.objects["shell"].get("nb_natural") and bpy.data.objects["NB_town_trees"].get("nb_natural")

    camera = fit_camera(shot)

    def at(point):
        x, y = camera.project(point)
        return round(y * 2), round(x * 2)

    takes = tmp_path / "案" / "panel1" / r["take"]
    lines, tone = load(takes / "線画.png"), load(takes / "トーン.png")
    alpha = lines[..., 3]
    # The tree's crown: toned (its lit side or its shade), and no line on or round it.
    y, x = at((-8.0, -8.0, 4.6))
    crown = (slice(max(0, y - 12), y + 13), slice(max(0, x - 12), x + 13))
    assert tone[crown][..., 3].mean() > 0.9 and tone[crown][..., :3].mean() < 0.9, tone[y, x]
    ys, xs = zip(*(at((-8.0 + 2.2 * math.cos(a), -8.0 + 2.2 * math.sin(a), 4.6)) for a in (0.0, 1.57, 3.14, 4.71)), strict=True)
    box = (slice(min(ys), max(ys) + 1), slice(min(xs), max(xs) + 1))
    assert alpha[box].max() < 0.05, alpha[box].max()
    # Its leaves in masses: the light side the lightest tone (or white), the shade one tone; black, if any, only the
    # deepest of the gaps (finish.leaf_masses). (The light side its top, the shade under it: finish.leaf_light; from
    # the crown's top down.)
    top_y, _ = at((-8.0, -8.0, 4.6 + 2.2))
    wider = (slice(max(0, top_y - 5), y + 31), slice(max(0, x - 30), x + 31))
    shown = {round(float(v), 2) for v in tone[wider][..., 0].ravel()}
    # (Screen tones: white, 10 %, 30 %, 50 %, ベタ; a picture mostly at 50 % a step lighter, finish.lighten.)
    assert shown & {1.0, 0.9} and shown & {0.5, 0.7}, shown
    assert bpy.data.objects["tree_crown"].get("nb_leaves") and bpy.data.objects["NB_town_trees"].get("nb_leaves")
    # (Far off, in foregrounds, a leaf's black comes up toward the tones: none of it up to 3 foregrounds, half the
    # way from 8 on.)
    from name_blockout.blender.develop import leaf_softer

    assert [round(float(v), 3) for v in leaf_softer(np.array([5.0, 30.0, 55.0, 200.0]), 10.0)] == [0.0, 0.0, 0.25, 0.5]
    # No tufts of small leaves over the masses (r21: "a sandstorm of specks"): the masses alone, reported.
    said = next(c["leafMasses"] for c in json.loads((work / "check.json").read_text(encoding="utf-8"))["checks"] if "leafMasses" in c)
    assert said["massed"] > 0, said
    # The crown is not pushed about for it: the scene's meshes are as they were built.
    assert not bpy.data.objects["tree_crown"].modifiers and not bpy.data.objects["NB_town_trees"].modifiers
    # The town's trees have trunks of bark (no board's grain on them), spreading at their foot.
    assert list(bpy.data.objects["NB_town_trees"]["nb_place_materials"]) == ["草", "樹皮"]
    assert {p.material_index for p in bpy.data.objects["NB_town_trees"].data.polygons} == {0, 1}
    assert {round(v.value) for v in bpy.data.objects["tree_crown"].data.attributes["nb_leaf"].data} == {0, 1}  # not the planter
    # The street before the lot (its middle on y = −17, 5 m wide): a road's tone, a white line 0.6 m in from its
    # edge, and no line drawn where it lies on the ground.
    y, x = at((0.0, -17.0, -0.05))
    # (Asphalt 0.46: tone 0.54, its grain's dots deeper.)
    road = np.median(tone[y - 6 : y + 7, x - 6 : x + 7, 0])
    # (50 %, or 30 % in a picture mostly at 50 % made a step lighter: finish.lighten.)
    assert 0.45 < road < 0.75 and alpha[y - 3 : y + 4, x - 3 : x + 4].max() < 0.05, road
    y, x = at((0.0, -15.1, -0.05))
    assert tone[y - 3 : y + 4, x - 3 : x + 4, 0].max() > 0.95 and tone[y - 3 : y + 4, x - 3 : x + 4, 0].min() < 0.75
    # In the light, the screen tones only (the road's grain of dots 0.2 deeper is the same 50 % tone).
    in_light = tone[..., 0][(load(takes / "影.png")[..., 3] <= 0.3) & (tone[..., 3] > 0.5)]
    assert {round(float(v), 2) for v in np.unique(in_light)} <= {1.0, 0.9, 0.7, 0.5, 0.0}
    # The tree's shadow lies on the lawn: a cast shadow (影), deeper than the lawn's own shade (0.4 + 0.25); a
    # side turned from the sun is in its own shade (陰), no deeper (the block's wall: 白壁 0.3).
    shade = load(takes / "影.png")[..., 3] > 0.3
    assert (shade & (np.abs(tone[..., 0] - 0.5) < 0.01)).sum() > 200  # (0.65: the 50 % screen tone)
    # The sun falls through the crown in flecks: where the middle of its shadow lies on the ground (at the
    # picture's left edge) there is shadow, and light in it.
    toward = np.array(plan["develop"]["lighting"]["sun"]["direction"])
    middle = np.array([-8.0, -8.0, 4.6]) - toward * (4.65 / toward[2])
    y, x = at(tuple(middle))
    under = shade[y - 25 : y + 26, max(0, x) : max(0, x) + 40]
    assert under.size > 1000 and 0.3 < under.mean() < 0.95, (y, x, under.mean())
    said = next(c for c in json.loads((work / "check.json").read_text(encoding="utf-8"))["checks"] if c["name"] == "影の向き")
    assert said["pass"], said  # (the check leaves out what the leaves dapple)
    assert (shade & (np.abs(tone[..., 0] - 0.7) < 0.01)).sum() > 200
    # The planter it stands in is a made thing: lined as one.
    assert list(bpy.data.objects["tree_crown"]["nb_natural_slots"]) == [True, False]
    y, x = at((-8.7, -8.7, 0.9))
    assert alpha[y - 4 : y + 5, x - 4 : x + 5].max() > 0.9
    # Where it meets the lawn the lawn is a little darker (足もとの暗がり): in the light round its foot, the
    # lawn's tone (0.15: the 10 % screen tone) the next tone deeper over a little of it, the most of it its own tone.
    y, x = at((-8.0, -8.0, 0.0))
    foot = (slice(y - 45, y + 46), slice(x - 60, x + 61))
    lawn = tone[foot][..., 0][~shade[foot]]
    own, deeper = ((np.abs(lawn - v) < 0.01).sum() for v in (0.9, 0.7))
    assert own > 5 * deeper > 0, (own, deeper)
    # The air between thins what is far off: nothing up to 30 m, 0.6 of the density from 90 m on…
    from name_blockout.blender.develop import air

    assert [round(float(v), 3) for v in air(np.array([10.0, 30.0, 60.0, 90.0, 500.0]))] == [0.0, 0.0, 0.3, 0.6, 0.6]
    # …and nothing up to 1.5 foregrounds: what the picture is of keeps its tones (a house 45 m off, seen from 40 m).
    assert [round(float(v), 3) for v in air(np.array([45.0, 60.0, 90.0, 120.0]), 40.0)] == [0.0, 0.0, 0.3, 0.6]
    # A standing thing's face takes a veil of tone from the air (a far wall is not paper white); the ground does not.
    from name_blockout.blender.develop import AIR_VEIL, air_veil

    veil = air_veil(np.array([10.0, 60.0, 90.0, 500.0, 500.0]), np.array([True, True, True, True, False]))
    assert [round(float(v), 3) for v in veil] == [0.0, round(AIR_VEIL / 2, 3), AIR_VEIL, AIR_VEIL, 0.0]
    assert 0.1 <= AIR_VEIL <= 0.3
    # The lot lies on the ground round it and casts no shadow of its own: no strip of shade along its edge, where
    # the town's ground begins (the town stands on that ground, just under the lot).
    assert around["levelM"] == -0.05 and {h["centreM"][2] for h in around["houses"]} == {-0.05}
    assert abs(min(v.co.z for v in houses.data.vertices) + 0.05) < 1e-6
    for along in (-10.0, -5.0, 5.0):
        y, x = at((-14.08, along, 0.0))
        if 2 <= y < alpha.shape[0] - 2 and 2 <= x < alpha.shape[1] - 2:
            # (Nothing darker than the lawn's own tone, 0.25 as the 30 % screen tone, which begins a few centimetres off.)
            assert tone[y - 2 : y + 3, x - 2 : x + 3, :3].min() > 0.69 or tone[y - 2 : y + 3, x - 2 : x + 3, 3].max() < 0.01
    # The house keeps its lines (its slab's near corner), and the town's houses have theirs and their tones.
    y, x = at((5.0, -1.0, 3.3))
    assert alpha[y - 4 : y + 5, x - 4 : x + 5].max() > 0.9
    seen = [
        h
        for h in around["houses"]
        if 0 <= at(h["centreM"][:2] + [h["sizeM"][2]])[0] < alpha.shape[0]
        and 0 <= at(h["centreM"][:2] + [h["sizeM"][2]])[1] < alpha.shape[1]
    ]
    assert seen
    inked = toned = 0
    town = np.zeros(alpha.shape, dtype=bool)
    for h in seen:
        corners = [at((x, y, z)) for x, y in rect(h) for z in (0.0, h["sizeM"][2])]
        area = (
            slice(max(0, min(c[0] for c in corners)), min(alpha.shape[0], max(c[0] for c in corners) + 1)),
            slice(max(0, min(c[1] for c in corners)), min(alpha.shape[1], max(c[1] for c in corners) + 1)),
        )
        town[area] = True
        inked += int((alpha[area] > 0.5).sum())
        toned += int(((tone[area][..., 3] > 0.5) & (tone[area][..., :3].max(axis=-1) < 0.8)).sum())
    assert inked > 50 and toned > 200, (inked, toned)
    # Their tiled roofs show their tiles: joints darker than the tiles (瓦 0.35 + 0.45) in the light, over a part of
    # the roofs only (most of a roof stays its tone). In screen tones a joint is a tone or more denser than the tile
    # 3 px beside it (0.8 → 50 %, 0.35 → 30 %, both thinned by the air alike).
    dense = 1.0 - tone[..., 0]
    lit = town & ~shade & (tone[..., 3] > 0.5)
    # (10 % or 30 %: a picture mostly at 50 % is made a step lighter, finish.lighten.)
    tiles = lit & (dense > 0.05) & (dense < 0.36)
    joints = np.zeros_like(tiles)
    for axis, by in ((0, 3), (0, -3), (1, 3), (1, -3)):
        beside, tile = np.roll(dense, by, axis=axis), np.roll(tiles, by, axis=axis)
        joints |= lit & tile & (dense >= beside + 0.15)
    assert joints.sum() > 200 and joints.sum() < tiles.sum(), (joints.sum(), tiles.sum())
    # A wire between two poles is drawn: a black hair where it hangs (the lowest of them, the telephone cable, along
    # its sag).
    from name_blockout.blender.scene import TOWN_WIRES

    across, share, sag, _ = TOWN_WIRES[-1]
    poles = {p["id"]: p for p in around["poles"]}
    drawn = 0
    for wire in around["wires"]:
        a, b = (poles[i] for i in wire["poles"])
        for t in (0.2, 0.35, 0.5, 0.65, 0.8):
            point = [a["centreM"][i] + (b["centreM"][i] - a["centreM"][i]) * t + a["streetward"][i] * across for i in (0, 1)]
            y, x = at((*point, a["centreM"][2] + a["heightM"] * share - sag * 4 * t * (1 - t)))
            if 3 <= y < alpha.shape[0] - 3 and 3 <= x < alpha.shape[1] - 3:
                drawn += int(
                    tone[y - 3 : y + 4, x - 3 : x + 4, :3].min() < 0.75
                )  # (a hair: at least the 30 % tone; 50 % before finish.lighten)
    assert drawn, around["wires"]
    # A house's and a car's small parts are made near the camera only (the lines' pass pays for every edge).
    import bmesh

    from name_blockout.blender.scene import _town_car, _town_house

    for make, item in ((_town_house, around["houses"][0]), (_town_car, around["cars"][0])):
        sizes = []
        for detail in (True, False):
            bm = bmesh.new()
            make(bm, item, detail)
            sizes.append(len(bm.faces))
            bm.free()
        assert sizes[0] > sizes[1] > 20, sizes
    # Wood's wear is its grain: a material of its own, lit by its tone to the camera and by its lit tone to a mirror.
    from name_blockout.blender.develop import _worn

    wood = _worn("test_wood", 0.55, 0.3, 120.0, 0.0, True, 30.0)
    kinds = {n.bl_idname for n in wood.node_tree.nodes}
    assert {"ShaderNodeEmission", "ShaderNodeLightPath", "ShaderNodeTexNoise", "ShaderNodeCameraData"} <= kinds
    assert "ShaderNodeTexVoronoi" not in kinds  # (no dots on wood)
    assert "ShaderNodeTexVoronoi" in {n.bl_idname for n in _worn("test_road", 0.42, 0.42, 120.0, 0.2, False, 30.0).node_tree.nodes}
    # Bark's wear is streaks running up it (a noise stretched along z), no board's rows and no dots.
    from name_blockout.blender.develop import BARK, BARK_LONG, WORN

    bark = _worn("test_bark", 0.4, 0.4, 120.0, 0.0, False, 30.0, True)
    noises = [n for n in bark.node_tree.nodes if n.bl_idname == "ShaderNodeTexNoise"]
    assert BARK == "樹皮" and BARK in WORN and BARK_LONG > 3.0
    assert len(noises) == 1 and noises[0].noise_dimensions == "3D" and noises[0].inputs["Vector"].is_linked
    assert "ShaderNodeTexVoronoi" not in {n.bl_idname for n in bark.node_tree.nodes}
    # …and its roundness: denser where it turns from the eye.
    assert "ShaderNodeLayerWeight" in {n.bl_idname for n in bark.node_tree.nodes}
    # The light falls through leaves in flecks: the holes run along the sun's rays (a noise in the plane the rays
    # cross), so a ray passes every lump of a crown or none, and a tree's shadow is dappled.
    from name_blockout.blender.develop import LEAF_HOLE_OVER, LEAF_UNDER, _across, _white_matte, leaf_black

    toward = np.array((-0.707, -0.418, 0.570))
    a, b = (np.array(v) for v in _across(toward))
    assert abs(a @ b) < 1e-6 and abs(a @ toward) < 1e-3 and abs(b @ toward) < 1e-3
    assert abs(np.linalg.norm(a) - 1.0) < 1e-6 and abs(np.linalg.norm(b) - 1.0) < 1e-6
    matte = _white_matte(tuple(toward)).node_tree.nodes
    flat = [n for n in matte if n.bl_idname == "ShaderNodeTexNoise" and n.noise_dimensions == "2D"]
    dots = [n for n in matte if n.bl_idname == "ShaderNodeVectorMath" and n.operation == "DOT_PRODUCT"]
    assert len(flat) == 1 and len(dots) == 2 and 0.5 < LEAF_HOLE_OVER < 0.6
    assert {tuple(round(v, 4) for v in n.inputs[1].default_value) for n in dots} == {tuple(a.round(4)), tuple(b.round(4))}
    assert all(n.noise_dimensions == "3D" for n in _white_matte().node_tree.nodes if n.bl_idname == "ShaderNodeTexNoise")
    # A crown's lumps are black on their undersides (and in the gaps between clumps, wider in the shade).
    leaves = np.array([True, True, True, True, False])
    lit = np.array([True, True, False, False, False])
    black = leaf_black(leaves, lit, np.array([0.9, 0.9, 0.9, 0.33, 0.1]), np.array([False, True, False, False, True]))
    assert black.tolist() == [False, True, False, False, False] and -0.6 < LEAF_UNDER < 0.0
    black = leaf_black(leaves, lit, np.array([0.9, 0.9, 0.9, 0.2, 0.1]), np.array([False] * 5))
    assert black.tolist() == [False, False, False, True, False]
    # A bush, a hedge lets no light through: the flecks are a tree's (the things under 2 m tall are bushes).
    from name_blockout.blender.scene import DAPPLE_FROM_M, mark_leaves

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    mesh = bpy.data.meshes.new("a_lump")
    bm.to_mesh(mesh)
    bm.free()
    lump = bpy.data.objects.new("a_lump", mesh)
    mark_leaves(lump, [True, True, True, False, False, False])
    assert [d.value for d in mesh.attributes["nb_dapple"].data] == [1.0] * 3 + [0.0] * 3 and DAPPLE_FROM_M == 2.0
    mark_leaves(lump, dapple=False)
    assert [d.value for d in mesh.attributes["nb_dapple"].data] == [0.0] * 6
    assert [d.value for d in mesh.attributes["nb_leaf"].data] == [1.0] * 6
    assert {round(d.value) for d in bpy.data.objects["NB_town_trees"].data.attributes["nb_dapple"].data} == {0, 1}
    hedges = bpy.data.objects.get("NB_town_hedges")
    assert hedges is None or {d.value for d in hedges.data.attributes["nb_dapple"].data} == {0.0}
    assert "nb_dapple" in {n.attribute_name for n in matte if n.bl_idname == "ShaderNodeAttribute"}


@needs_blender
def test_a_town_stands_on_the_land_a_place_was_modelled_on(tmp_path):
    """A place whose ground goes out to the horizon (a plane 300 m across, 0.4 m up): that is land, not a lot, so
    the town stands on it, at its height, from just beyond the place's things."""
    from name_blockout.pipeline import run_blockout
    from name_blockout.town import rect

    _lot_from_above(tmp_path / "素材", half=150.0, tree=True)
    import bpy

    bpy.ops.wm.open_mainfile(filepath=str(tmp_path / "素材" / "lot.blend"))
    for obj in bpy.data.objects:
        obj.location.z += 0.4
    bpy.ops.wm.save_mainfile()
    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"], shot["figures"] = [], []
    shot["frame"] = {"boxMm": [17, 17, 110, 77], "dpi": 150, "shapeMm": [[20, 20], [107, 20], [107, 74], [20, 74]]}
    shot["ruler"] = {"points": 2, "horizonMm": [[20, 8], [107, 8]], "vanishingMm": [[150, 8], [-40, 8]]}
    shot["camera"] = {"heightM": 14.0, "positionM": [-30, -30, 14.0], "lensMm": 37}
    shot["place"] = {"asset": "家"}
    shot["surroundings"] = {"kind": "town", "seed": 4, "street": {"axis": "X", "atM": -20.0}}
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None)[0]
    plan = json.loads((tmp_path / "blockout" / "panel1" / r["take"] / "plan.json").read_text(encoding="utf-8"))
    around = plan["surroundings"]
    assert around["street"] == {"axis": "X", "atM": -20.0, "widthM": 5.0}
    # From just outside the near band, beside and beyond the house and the tree (none among them, none before them
    # from the camera), not from the land's edge 170 m off.
    assert 25 < around["houses"][0]["distanceM"] < 80, around["houses"][0]
    origin = plan["camera"]["positionM"][:2]
    for house in around["houses"]:
        corners = rect(house)
        assert not (
            min(x for x, _ in corners) < 6.0
            and max(x for x, _ in corners) > -9.2
            and min(y for _, y in corners) < 8.0
            and max(y for _, y in corners) > -9.2
        )
        # The place's things are seen between 42° and 60° from the camera (from +X): a house in those directions is beyond them.
        for x, y in corners:
            if 42.0 < math.degrees(math.atan2(y - origin[1], x - origin[0])) < 60.0:
                assert math.hypot(x - origin[0], y - origin[1]) > 50.0, house
    for house in around["houses"]:
        on_land = all(-150 < x < 150 and -150 < y < 150 for x, y in rect(house))
        assert abs(house["centreM"][2] - (0.4 if on_land else 0.0)) < 2e-3, house  # off the land's edge: on the ground round it
    assert sum(h["centreM"][2] > 0.39 for h in around["houses"]) > 10


@needs_blender
def test_develop_a_street_of_the_town_laid_over_the_places_lawn(tmp_path):
    """The town's street runs on over the place's own land (the place has no road modelled there): where that land
    is a lawn the picture shows the road (its tone, its white line, no blades of grass); where it is paving, the
    place's paving stays."""
    from name_blockout.blender.picture import load
    from name_blockout.camera import fit_camera
    from name_blockout.pipeline import run_blockout

    _lot_from_above(tmp_path / "素材", half=14.0)
    data = json.loads((ROOT / "examples" / "develop" / "指示.json").read_text(encoding="utf-8"))
    data["folders"] = {"assets": "素材"}
    shot = data["shots"][0]
    shot["objects"], shot["figures"] = [], []
    shot["frame"] = {"boxMm": [17, 17, 110, 77], "dpi": 150, "shapeMm": [[20, 20], [107, 20], [107, 74], [20, 74]]}
    shot["ruler"] = {"points": 2, "horizonMm": [[20, 8], [107, 8]], "vanishingMm": [[150, 8], [-40, 8]]}
    shot["camera"] = {"heightM": 14.0, "positionM": [-30, -30, 14.0], "lensMm": 37}
    shot["place"] = {"asset": "家"}
    # A street 5 m wide along X with its middle on y = −10: over the lot's lawn (x < 0) and its paving (x > 0).
    shot["surroundings"] = {"kind": "town", "seed": 4, "street": {"axis": "X", "atM": -10.0}}
    shot["look"]["materials"] = []
    (tmp_path / "指示.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    r = run_blockout(tmp_path / "指示.json", log=lambda *_: None, develop=True, keep_ng=True)[0]
    camera = fit_camera(shot)

    def at(point):
        x, y = camera.project(point)
        return round(y * 2), round(x * 2)

    takes = tmp_path / "案" / "panel1" / r["take"]
    tone, alpha = load(takes / "トーン.png"), load(takes / "線画.png")[..., 3]
    y, x = at((-6.0, -10.0, 0.0))
    assert abs(tone[y, x, 0] - 0.5) < 0.01, tone[y, x]  # the road on the lawn (アスファルト 0.46 as the 50 % screen tone)
    assert alpha[y - 12 : y + 13, x - 12 : x + 13].max() < 0.05  # no blades on it
    y, x = at((-6.0, -4.0, 0.0))
    # The lawn beside it: the lightest screen tone (芝 0.15 as 10 %), with its blades.
    assert abs(tone[y, x, 0] - 0.9) < 0.01 and alpha[y - 12 : y + 13, x - 12 : x + 13].max() > 0.9
    y, x = at((6.0, -10.0, 0.0))
    # The place's paving stays (in the light or a shadow; its grain's dots apart).
    paving = sorted(float(v) for v in tone[y - 4 : y + 5, x - 4 : x + 5, 0].ravel())[40]
    # (敷石 0.1; its shadow the 50 % tone, or the 30 % where the picture's largest grey was spread a step lighter.)
    assert 0.85 < paving < 0.92 or 0.45 < paving < 0.52 or 0.68 < paving < 0.72, paving
    # The white line 0.6 m in from the street's edge (y −7.5), on the lawn's side only.
    y, x = at((-6.0, -8.1, 0.0))
    assert tone[y - 3 : y + 4, x - 3 : x + 4, 0].max() > 0.95 and tone[y - 3 : y + 4, x - 3 : x + 4, 0].min() < 0.7
    y, x = at((6.0, -8.1, 0.0))
    assert tone[y - 3 : y + 4, x - 3 : x + 4, 0].max() < 0.95


@needs_blender
def test_an_eye_over_a_ceiling_goes_down_into_the_room():
    import bpy
    from mathutils import Vector

    from name_blockout import locate as L
    from name_blockout.blender.locate import Place

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, -0.1), scale=(10.0, 10.0, 0.2))  # the floor
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 3.1), scale=(10.0, 10.0, 0.2))  # the ceiling slab
    place = Place([o for o in bpy.context.scene.objects if o.type == "MESH"])
    ceiling, floor = place.over_slab(Vector((0.0, 0.0, 3.6)))
    assert abs(ceiling - 3.0) < 1e-4 and abs(floor - 0.0) < 1e-4
    # In the room, or high over the roof: not over a ceiling.
    assert place.over_slab(Vector((0.0, 0.0, 1.5))) is None and place.over_slab(Vector((0.0, 0.0, 8.0))) is None
    assert L.ABOVE_CEILING


@needs_blender
def test_a_bushs_leaves_are_clumps_over_its_clusters():
    """r5: a potted plant outlined as a polygon of 10–12 straight edges. Each cluster of leaves gets clumps of leaves
    scattered over it by Blender's own Scatter on Surface (Essentials, CC0): many more faces, the same size."""
    import random

    import bpy

    from name_blockout.blender.scene import _mesh_object, _part_mesh, leafy_clumps
    from name_blockout.shapes import bush

    bpy.ops.wm.read_factory_settings(use_empty=True)
    coll = bpy.context.scene.collection
    material = bpy.data.materials.new("草")
    part = bush(1.2, 1.2, 1.0, random.Random(3))[0]
    plain = _mesh_object("plain", _part_mesh(part), coll, material)
    clumped = _mesh_object("clumped", _part_mesh(part), coll, material)
    assert leafy_clumps(clumped, part["seed"]) and clumped["nb_clumps"]
    assert len(clumped.data.polygons) > 5 * len(plain.data.polygons)
    assert list(clumped.data.materials) == [material] and {p.material_index for p in clumped.data.polygons} == {0}
    for i in range(3):
        a = [v.co[i] for v in plain.data.vertices]
        b = [v.co[i] for v in clumped.data.vertices]
        reach = max(a) - min(a)
        assert abs((max(b) - min(b)) - reach) < 0.4 * reach
    # The same seed, the same leaves.
    again = _mesh_object("again", _part_mesh(part), coll, material)
    leafy_clumps(again, part["seed"])
    assert [tuple(v.co) for v in again.data.vertices] == [tuple(v.co) for v in clumped.data.vertices]
    # A plant in its pot: clumps over the leaves only, in the leaves' slot; the pot's faces as they were.
    pot = bpy.data.materials.new("鉢")
    potted = _mesh_object("potted", _part_mesh(part), coll, pot)
    potted.data.materials.append(material)
    up = [p.center.z > 0.45 for p in potted.data.polygons]
    for p, top in zip(potted.data.polygons, up):
        p.material_index = 1 if top else 0
    low = min(v.co.z for v in potted.data.vertices)
    n = len(potted.data.polygons)
    centres = [tuple(p.center) for p in potted.data.polygons]
    assert leafy_clumps(potted, 5, up, 1)
    assert [tuple(p.center) for p in potted.data.polygons[:n]] == centres
    assert [p.material_index for p in potted.data.polygons[:n]] == [1 if top else 0 for top in up]
    assert {p.material_index for p in potted.data.polygons[n:]} == {1}
    assert abs(min(v.co.z for v in potted.data.vertices) - low) < 1e-4  # nothing hangs under the pot


@needs_blender
def test_texture_lines_end_where_they_close_up_into_a_net():
    import numpy as np

    from name_blockout.lines import TEXTURE_CROWDED, crowded_from

    # A floor running away: rows 2 m off at the bottom to 40 m off at the top, joints every 1 m as rows of ink,
    # closer together on the picture the farther off.
    h, w = 400, 300
    distance = np.repeat(np.geomspace(40.0, 2.0, h)[:, None], w, axis=1)
    textured = np.zeros((h, w), dtype=bool)
    for m in np.arange(2.0, 40.0, 1.0):
        textured[int(np.argmin(np.abs(distance[:, 0] - m))), :] = True
    seen = np.ones((h, w), dtype=bool)
    crowd = crowded_from(textured, distance, seen)
    assert 5.0 < crowd < 40.0
    # Nearer than that the joints are apart, farther they cover more than the share.
    near = distance < crowd
    assert textured[near].mean() < TEXTURE_CROWDED
    # Joints far apart everywhere: no end.
    sparse = np.zeros((h, w), dtype=bool)
    sparse[::80, :] = True
    assert crowded_from(sparse, distance, seen) == float("inf")


@needs_blender
def test_the_ground_ends_its_joints_where_they_crowd_and_a_far_wall_keeps_its_windows():
    import numpy as np

    from name_blockout.blender.develop import joints_end

    # The left half a ground running away (2 m off at the bottom, 60 m at the top, joints every 1 m); the right
    # half a row of houses standing 50–55 m off, a window's frame every few pixels: at their distance the lines of
    # the standing faces cover more of what is seen than the share that makes a net of a floor's joints.
    h, w = 400, 300
    half = w // 2
    distance = np.empty((h, w))
    distance[:, :half] = np.geomspace(60.0, 2.0, h)[:, None]
    distance[:, half:] = np.linspace(55.0, 50.0, h)[:, None]
    facing_up = np.zeros((h, w), dtype=bool)
    facing_up[:, :half] = True
    textured = np.zeros((h, w), dtype=bool)
    for m in np.arange(2.0, 60.0, 1.0):
        textured[int(np.argmin(np.abs(distance[:, 0] - m))), :half] = True
    textured[::8, half:] = True
    textured[:, half::8] = True
    seen = np.ones((h, w), dtype=bool)
    crowd, kept = joints_end(textured, distance, seen, facing_up, False)
    assert 5.0 < crowd < 50.0
    ground = facing_up & textured
    assert kept[ground & (distance < crowd)].min() == 1.0 and kept[ground & (distance > crowd * 1.11)].max() == 0.0
    # The houses' lines are all kept, though they stand farther off than where the ground's joints end.
    assert distance[~facing_up].min() > crowd * 1.11 and kept[~facing_up].min() == 1.0
    # With no ground in the picture nothing ends, however many lines the houses have.
    alone, all_kept = joints_end(textured, distance, seen & ~facing_up, facing_up, False)
    assert alone == float("inf") and all_kept.min() == 1.0
    # A room's floor keeps its joints to its wall: the distance is still told.
    room, to_wall = joints_end(textured, distance, seen, facing_up, True)
    assert room == crowd and to_wall.min() == 1.0


@needs_blender
def test_glass_seen_from_a_room_by_day_is_white_with_streaks():
    from name_blockout.blender.develop import indoor_glass
    from name_blockout.materials import LIBRARY

    glass = LIBRARY["ガラス"].as_dict()
    assert indoor_glass(glass, "indoor", None) and indoor_glass(glass, "indoor", "noon")
    assert not indoor_glass(glass, "outdoor", "noon") and not indoor_glass(glass, "indoor", "night")
    assert not indoor_glass(LIBRARY["白壁"].as_dict(), "indoor", None)


@needs_blender
def test_a_place_s_screen_is_on_in_a_call_and_off_otherwise():
    """A place keeps its screen twice, on and off (screen2_on, screen2_off): on when the shot brings someone in over
    a screen (r34 3831・3842: the call's screen ベタ where the rough draws the director in it), off otherwise; a
    screen with no twin and a lamp switched on stay as they are."""
    import bpy

    from name_blockout.blender.scene import switch_screens
    from name_blockout.plan import screens_on

    made = {}
    for name, hidden in (("screen2_on", True), ("screen2_off", False), ("tv_frame", False), ("lamp_on", False)):
        o = bpy.data.objects.new(name, bpy.data.meshes.new(name))
        o.hide_render = hidden
        made[name] = o
    assert switch_screens(made.values(), True) == ["screen2_on"]
    assert [made[n].hide_render for n in made] == [False, True, False, False]
    assert switch_screens(made.values(), False) == ["screen2_off"]
    assert [made[n].hide_render for n in made] == [True, False, False, False]
    assert screens_on({"intent": {"scene": {"title": "局長の連絡"}}})
    assert not screens_on({"intent": {"dialogue": ["叔母「行きましょう」"]}})

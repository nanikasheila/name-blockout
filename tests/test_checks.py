# SPDX-License-Identifier: GPL-3.0-or-later
"""要求の点検: findings and questions for what an instruction leaves open or contradicts."""

import copy
import json
from pathlib import Path

from name_blockout.checks import check_instruction, pick_questions

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "two-point" / "指示.json"


def example():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def codes(data):
    return {f["code"] for f in check_instruction(data)}


def test_example_is_clean():
    assert codes(example()) == set()


def test_points_and_vanishing_disagree():
    data = example()
    data["shots"][0]["ruler"]["points"] = 3
    assert "ruler.count" in codes(data)


def test_vanishing_point_off_the_eye_level():
    data = example()
    data["shots"][0]["ruler"]["vanishingMm"][0][1] += 5
    assert "ruler.off-horizon" in codes(data)


def test_low_word_against_a_high_eye_level():
    data = example()
    shot = data["shots"][0]
    shot["intent"]["camera"] = "low"
    shot["ruler"]["horizonMm"] = [[20, 30], [237, 30]]
    shot["ruler"]["vanishingMm"] = [[-60, 30], [330, 30]]
    assert "camera.word-low" in codes(data)


def test_missing_height_asks_with_choices():
    data = example()
    del data["shots"][0]["camera"]
    findings = check_instruction(data)
    q = pick_questions(findings, 2)
    assert q and q[0]["path"] == "camera.heightM"
    labels = [o["label"] for o in q[0]["options"]]
    assert any("人物" in label for label in labels)  # the figure gives a height


def test_figure_disagrees_with_camera_height():
    data = example()
    data["shots"][0]["camera"]["heightM"] = 4.0
    assert "figure.height" in codes(data)


def test_hint_mismatch_is_an_error():
    data = example()
    data["shots"][0]["camera"]["hint"] = {
        "mode": "level",
        "points": 2,
        "lensMm": 31.5,
        "shiftX": 0.0,
        "shiftY": 0.2,
        "tiltDeg": 0,
        "rollDeg": 0,
    }
    found = [f for f in check_instruction(data) if f["code"] == "camera.hint"]
    assert [f["path"] for f in found] == ["camera.hint.shiftY"] and found[0]["level"] == "error"


def test_thing_above_the_eye_level_asks_if_it_floats():
    data = example()
    data["shots"][0]["objects"][1]["shapeMm"] = [[160, 40], [215, 40], [215, 70], [160, 70]]
    found = [f for f in check_instruction(data) if f["code"] == "object.above-horizon"]
    assert found and found[0]["question"]["options"][0]["set"] == {"objects/o2/onGround": False}


def test_develop_needs_a_time_of_day():
    data = example()
    data["shots"][0]["stage"] = "develop"
    assert {"look.time", "look.weather"} <= codes(data)


def test_same_place_next_panels_disagree_on_time():
    data = example()
    a = data["shots"][0]
    a["place"] = {"asset": "教室"}
    a["look"] = {"timeOfDay": "noon"}
    b = copy.deepcopy(a)
    b.update(id="panel2", label="p1 コマ2", order=2, look={"timeOfDay": "night"})
    data["shots"].append(b)
    assert "sequence.timeOfDay" in codes(data)


def test_questions_skip_what_was_answered():
    data = example()
    del data["shots"][0]["camera"]
    findings = check_instruction(data)
    assert pick_questions(findings, 2, answered={"panel1:camera.heightM"}) == []


def with_assets(tmp_path, data, assets):
    folder = tmp_path / "素材"
    folder.mkdir()
    (folder / "素材.json").write_text(json.dumps({"assets": assets}, ensure_ascii=False), encoding="utf-8")
    data["folders"] = {"assets": str(folder)}
    return folder


def test_asset_license_not_allowed_is_told(tmp_path):
    data = example()
    with_assets(tmp_path, data, [{"name": "倉庫", "file": "w.blend", "license": "CC-BY-NC-4.0"}, {"name": "小屋", "file": "h.blend"}])
    found = {f["code"]: f for f in check_instruction(data)}
    assert "asset.license" in found and "CC-BY-NC-4.0" in found["asset.license"]["message"]
    assert "object.asset" not in found  # not "missing": named, but not used
    assert found["asset.license-unknown"]["path"] == "objects/1/asset"


def test_a_shot_in_a_car_with_no_place_is_not_given_the_house(tmp_path):
    # r7: the page's last panel (場面は車中の二人へ) had no place, and the house of the panel before it was recommended.
    data = example()
    with_assets(tmp_path, data, [{"name": "叔母の家", "kind": "place", "file": "h.blend", "license": "CC0-1.0"}])
    shot = data["shots"][0]
    shot.pop("place", None)
    shot["intent"] = {"pageMemo": "場面は車中の二人へ"}
    found = next(f for f in check_instruction(data) if f["code"] == "place.none")
    q = found["question"]
    assert q["options"][q["recommended"]]["set"] is None and "車の中" in found["message"]
    shot["intent"] = {"pageMemo": "叔母がエイコに結果を告げる"}
    q = next(f for f in check_instruction(data) if f["code"] == "place.none")["question"]
    assert q["options"][q["recommended"]]["set"] == {"place.asset": "叔母の家"}


def test_panorama_checks(tmp_path):
    data = example()
    folder = with_assets(tmp_path, data, [{"name": "空", "kind": "panorama", "file": "sky.hdr", "license": "CC0-1.0"}])
    (folder / "sky.hdr").write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 512 +X 1024\n")
    data["shots"][0]["far"] = [{"kind": "panorama", "asset": "空"}]
    found = {f["code"]: f for f in check_instruction(data)}
    assert found["far.resolution"]["level"] == "warn" and "1024px" in found["far.resolution"]["message"]
    data["shots"][0]["far"] = [{"kind": "panorama", "asset": "ない"}]
    found = {f["code"]: f for f in check_instruction(data)}
    assert found["far.asset"]["question"]["options"][0]["set"] == {"far/0/asset": "空"}


DEVELOP = Path(__file__).resolve().parents[1] / "examples" / "develop" / "指示.json"


def test_develop_example_is_clean():
    data = json.loads(DEVELOP.read_text(encoding="utf-8"))
    assert {f["code"] for f in check_instruction(data) if f["level"] != "info"} == set()


def test_develop_asks_for_the_light():
    data = json.loads(DEVELOP.read_text(encoding="utf-8"))
    look = data["shots"][0]["look"]
    for key in ("location", "date", "north", "materials"):
        look.pop(key)
    found = {f["code"]: f for f in check_instruction(data)}
    assert {"look.location", "look.date", "look.north", "look.materials"} <= set(found)
    assert found["look.materials"]["question"]["options"][0]["set"] == {"look.materials/o1": "トタン"}
    sides = [o["label"] for o in found["look.north"]["question"]["options"]]
    assert sides and all(label.startswith("日差しを") for label in sides)


def test_develop_light_against_the_key():
    data = json.loads(DEVELOP.read_text(encoding="utf-8"))
    look = data["shots"][0]["look"]
    look["light"] = {"key": "back"}
    found = {f["code"]: f for f in check_instruction(data)}
    assert found["look.key"]["level"] == "warn"
    north = found["look.key"]["question"]["options"][0]["set"]["look.north"]
    look["north"] = north
    assert "look.key" not in {f["code"] for f in check_instruction(data)}
    look["materials"].append({"target": "o2", "material": "ないもの"})
    assert "look.material-unknown" in {f["code"] for f in check_instruction(data)}


def test_develop_indoors_from_the_words():
    """A sofa puts the shot indoors (asked once); indoors the sun's questions are not asked, the light's is."""
    data = json.loads(DEVELOP.read_text(encoding="utf-8"))
    shot = data["shots"][0]
    shot["objects"][0]["label"] = "ソファ"
    shot["look"].pop("north")
    found = {f["code"]: f for f in check_instruction(data)}
    assert found["look.setting"]["question"]["options"][0]["set"] == {"look.setting": "indoor"}
    assert found["look.indoor-key"]["question"]["options"][0]["set"] == {"look.light.key": "interior"}
    assert not {"look.north", "look.key", "look.location", "look.date"} & set(found)
    shot["look"]["setting"] = "outdoor"
    found = {f["code"] for f in check_instruction(data)}
    assert "look.setting" not in found and "look.indoor-key" not in found and "look.north" in found


def test_answered_questions_are_not_asked_again(tmp_path):
    """An app that asked the author lists what was answered (requirement.answered); check asks the next one."""
    import subprocess
    import sys

    data = example()
    shot = data["shots"][0]
    del shot["camera"]
    first = pick_questions(check_instruction(data), 1)
    assert first
    shot["requirement"] = {"answered": [first[0]["path"]]}
    path = tmp_path / "指示.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "-m", "name_blockout", "check", str(path), "--json", "--questions", "5"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**__import__("os").environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    told = json.loads(out.stdout)
    asked = {q["path"] for q in told["questions"]}
    assert first[0]["path"] not in asked
    # The finding still stands in the instruction as written, and says it was answered.
    assert [f.get("answered") for f in told["findings"] if f["path"] == first[0]["path"] and "question" in f] == [True]


def test_a_height_no_eye_could_be_at_is_not_offered():
    """Indoors, a size that puts the eye above the ceiling is told (warn) and not offered, let alone recommended."""
    data = example()
    shot = data["shots"][0]
    del shot["camera"]
    shot["look"] = {"setting": "indoor"}
    shot["figures"][0]["heightM"] = 4.0  # drawn as tall as a 4 m giant: the eye would be near 4 m
    findings = check_instruction(data)
    odd = [f for f in findings if f["code"] == "camera.height-odd"]
    assert odd and odd[0]["level"] == "warn" and "屋内" in odd[0]["message"], odd
    q = pick_questions(findings, 2)
    labels = [o["label"] for o in q[0]["options"]]
    assert not any("人物" in label for label in labels), labels
    recommended = q[0]["options"][q[0]["recommended"]]["set"]["camera.heightM"]
    assert 0.1 <= recommended <= 2.6, labels
    # Outdoors the same eye is fine (a first floor window).
    shot["look"] = {"setting": "outdoor"}
    findings = check_instruction(data)
    assert not [f for f in findings if f["code"] == "camera.height-odd"]


def test_a_thing_the_lines_name_is_asked_and_added_where_the_rough_draws_it():
    # r5: 「早く乗ってください」 and the work's 逃亡用バン, and no van in the picture: asked, then placed.
    from name_blockout.requirement import effective

    data = example()
    data["work"]["worldBrief"] = "逃亡用バン：EV。黒。"
    shot = data["shots"][0]
    shot["intent"]["dialogue"] = ["「早く乗ってください」"]
    shot["rough"] = {"groupsMm": [[10.0, 40.0, 60.0, 70.0]]}
    found = [f for f in check_instruction(data) if f["code"] == "object.named"]
    assert [f["path"] for f in found] == ["objects/+van"] and "バン" in found[0]["message"]
    assert found[0]["question"]["recommended"] == 0  # its own lines: most likely in the picture
    yes, no = (o["set"] for o in found[0]["question"]["options"])
    added, _ = effective(shot, yes)
    van = added["objects"][-1]
    assert van["label"] == "バン" and van["shapeMm"][0] == [10.0, 40.0] and van["shapeMm"][2] == [60.0, 70.0]
    assert effective(shot, no)[0]["objects"] == shot["objects"]
    # A rough of one group as wide as the picture (people, stairs and the van in one): only the author can say where.
    whole = copy.deepcopy(data)
    x0, y0, x1, y1 = whole["shots"][0]["frame"]["boxMm"]
    whole["shots"][0]["rough"] = {"groupsMm": [[x0, y0, x1, y1]]}
    put = next(f for f in check_instruction(whole) if f["code"] == "object.named")["question"]["options"][0]
    assert put["set"] is None and "囲って" in put["label"]
    # Once the shot holds a van, nothing to ask; 車 alone is the work's van; 電車 is not a car.
    assert "object.named" not in codes({**data, "shots": [added]})
    shot["intent"]["dialogue"] = ["「車で行こう」"]
    assert [f["path"] for f in check_instruction(data) if f["code"] == "object.named"] == ["objects/+van"]
    shot["intent"]["dialogue"] = ["「電車で行こう」"]
    assert "object.named" not in codes(data)
    # Only the page's memo names it (the page's last panel is in the van): asked, most likely not in this one.
    shot["intent"]["pageMemo"] = "場面は車中のエイコとストラへ。"
    found = [f for f in check_instruction(data) if f["code"] == "object.named"]
    assert [f["path"] for f in found] == ["objects/+van"] and found[0]["question"]["recommended"] == 1
    # r7 (p16): a scene of setting off (叔母の家から出発, 「早く行きますよ」) names the work's van too.
    del shot["intent"]["pageMemo"]
    shot["intent"]["dialogue"] = ["「早く行きますよ！」"]
    shot["intent"]["scene"] = {"title": "叔母の家から出発"}
    assert [f["path"] for f in check_instruction(data) if f["code"] == "object.named"] == ["objects/+van"]
    # …but a panel with no lines of its own (the van driving off): nothing says otherwise.
    shot["intent"]["dialogue"], shot["intent"]["brief"] = [], ""
    found = [f for f in check_instruction(data) if f["code"] == "object.named"]
    assert found[0]["question"]["recommended"] == 0


def test_a_scenes_panels_that_ask_the_same_are_one_question_to_answer():
    """bundles: a question of where the camera is, how high, what lies round, asked of two panels or more of one
    scene in one place, comes once for all of them, with the options they share and what most recommend; a panel
    that answered, another scene, another place and a thing's own question stay out."""
    from name_blockout.checks import bundles, finding, question

    def shot(n: int, scene: str, place: str) -> dict:
        return {"id": f"p{n}", "label": f"コマ{n}", "intent": {"scene": {"title": scene}}, "place": {"asset": place}}

    shots = [
        shot(1, "家の前", "家"),
        shot(2, "家の前", "家"),
        shot(3, "家の前", "家"),
        shot(4, "局長室", "庁舎"),
        shot(5, "家の前", "庁舎"),
    ]
    rooms = [("居間", {"camera.spot": "居間"}), ("庭", {"camera.spot": "庭"}), ("おまかせ（道具が選ぶ）", None)]

    def where(s: dict, recommended: int, extra=()) -> dict:
        return finding("place.position", "info", s, "camera.spot", "…", question("このコマはどこから見る？", [*rooms, *extra], recommended))

    findings = [
        where(shots[0], 1),
        where(shots[1], 1, extra=[("屋根", {"camera.spot": "屋根"})]),
        where(shots[2], 0),
        where(shots[3], 0),
        where(shots[4], 0),
        finding(
            "object.named",
            "info",
            shots[0],
            "objects/+car",
            "…",
            question("「車」はこのコマに写る？", [("写る", None), ("写らない", None)]),
        ),
        finding(
            "object.named",
            "info",
            shots[1],
            "objects/+car",
            "…",
            question("「車」はこのコマに写る？", [("写る", None), ("写らない", None)]),
        ),
        finding("camera.height", "info", shots[0], "camera.heightM", "…"),
    ]
    out = bundles({"shots": shots}, findings)
    assert len(out) == 1, out
    b = out[0]
    assert (b["code"], b["path"], b["scene"], b["place"]) == ("place.position", "camera.spot", "家の前", "家")
    assert b["shots"] == ["p1", "p2", "p3"] and b["labels"] == ["コマ1", "コマ2", "コマ3"]
    assert [o["label"] for o in b["options"]] == ["居間", "庭", "おまかせ（道具が選ぶ）"] and b["recommended"] == 1
    # One of the three answered: the other two still come together; two answered: nothing to bundle.
    assert bundles({"shots": shots}, findings, {"p3:camera.spot"})[0]["shots"] == ["p1", "p2"]
    assert bundles({"shots": shots}, findings, {"p3:camera.spot", "p1:camera.spot"}) == []

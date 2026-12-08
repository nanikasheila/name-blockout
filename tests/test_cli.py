def test_full_speed_does_nothing_off_windows(monkeypatch):
    import subprocess

    from name_blockout.cli import full_speed

    monkeypatch.setattr("sys.platform", "linux")
    child = subprocess.Popen(["true"])
    assert full_speed(child) is False
    child.wait()


def test_people_takes_the_boxes_a_reader_of_the_rough_gives(tmp_path, capsys):
    """`people` says who the tool takes as the rough's people; with --box (px of the request's picture of the panel,
    which is the frame's box whole) it records them as an answer, and --none says there is nobody."""
    import json
    import shutil
    import struct
    import zlib
    from pathlib import Path

    from name_blockout.cli import main

    examples = Path(__file__).resolve().parents[1] / "examples"
    work = tmp_path / "work"
    shutil.copytree(examples / "indoor", work, ignore=shutil.ignore_patterns("案", "blockout", "俯瞰図", "要求"))
    path = work / "指示.json"
    shot = json.loads(path.read_text(encoding="utf-8"))["shots"][0]
    box = shot["frame"]["boxMm"]
    # A picture of the panel at 10 px/mm (only its size is read).
    w, h = round((box[2] - box[0]) * 10), round((box[3] - box[1]) * 10)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    (work / "panel.png").write_bytes(png)
    sid = shot["id"]
    assert (
        main(["people", str(path), "--shot", sid, "--image", str(work / "panel.png"), "--box", f"10,20,{w // 3},{h - 30}", "--json"]) == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["source"] == "given" and len(out["people"]) == 1
    assert out["people"][0]["boxMm"][:2] == [round(box[0] + 1.0, 2), round(box[1] + 2.0, 2)]
    saved = json.loads((work / "要求" / f"{sid}.json").read_text(encoding="utf-8"))
    assert saved["versions"][-1]["answers"]["rough.people"][0]["boxMm"][0] == round(box[0] + 1.0, 2)
    assert saved["versions"][-1]["by"] == "ai"
    assert (
        main(
            [
                "people",
                str(path),
                "--shot",
                sid,
                "--box",
                f"{box[0] + 5},{box[1] + 5},{box[0] + 20},{box[1] + 60}",
                "--cut",
                f"{box[0] + 40},{box[1] + 5},{box[0] + 60},{box[1] + 40}",
                "--json",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert [p["feet"] for p in out["people"]] == [True, False]
    # Seated behind a desk: no feet, and sitting (its place by a seated head's height); the people in the order given.
    sat, cut = f"{box[0] + 40},{box[1] + 5},{box[0] + 60},{box[1] + 40}", f"{box[0] + 5},{box[1] + 5},{box[0] + 20},{box[1] + 60}"
    assert main(["people", str(path), "--shot", sid, "--sit", sat, "--cut", cut, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [(p["boxMm"][0], p["feet"], p.get("sit")) for p in out["people"]] == [(box[0] + 40, False, True), (box[0] + 5, False, None)]
    assert main(["people", str(path), "--shot", sid, "--none", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"shot": sid, "source": "given", "people": []}
    # Paper mm out of the panel: said, and nothing recorded.
    try:
        main(["people", str(path), "--shot", sid, "--box", "0,0,5000,5000"])
        raise AssertionError("a box out of the panel was taken")
    except SystemExit as e:
        assert "外" in str(e)


def test_check_bundles_a_scenes_question_and_answer_takes_its_panels(tmp_path, capsys):
    """`check` lists a question two panels of a scene share as one (bundles), and `answer` with --shot twice gives
    both the same answer: after it the bundle is gone."""
    import copy
    import json
    import shutil
    from pathlib import Path

    from name_blockout.cli import main

    examples = Path(__file__).resolve().parents[1] / "examples"
    work = tmp_path / "work"
    shutil.copytree(examples / "indoor", work, ignore=shutil.ignore_patterns("案", "blockout", "俯瞰図", "要求"))
    path = work / "指示.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    first = data["shots"][0]
    first.setdefault("camera", {}).pop("heightM", None)
    first["camera"].pop("positionM", None)
    first.setdefault("intent", {})["scene"] = {"title": "部屋で"}
    second = copy.deepcopy(first)
    second["id"], second["label"] = first["id"] + "b", "次のコマ"
    data["shots"] = [first, second]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    main(["check", str(path), "--json"])
    out = json.loads(capsys.readouterr().out)
    heights = [b for b in out["bundles"] if b["code"] == "camera.height"]
    assert len(heights) == 1 and heights[0]["shots"] == [first["id"], second["id"]] and heights[0]["scene"] == "部屋で"
    main(["check", str(path)])
    assert "まとめて答えられる問い" in capsys.readouterr().out
    assert main(["answer", str(path), "--shot", first["id"], "--shot", second["id"], "--set", "camera.heightM=1.1", "--json"]) == 0
    assert [v["shot"] for v in json.loads(capsys.readouterr().out)] == [first["id"], second["id"]]
    for sid in (first["id"], second["id"]):
        saved = json.loads((work / "要求" / f"{sid}.json").read_text(encoding="utf-8"))
        assert saved["versions"][-1]["answers"]["camera.heightM"] == 1.1
    main(["check", str(path), "--json"])
    assert not [b for b in json.loads(capsys.readouterr().out)["bundles"] if b["code"] == "camera.height"]

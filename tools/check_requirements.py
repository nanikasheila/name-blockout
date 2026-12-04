#!/usr/bin/env python3
"""Check docs/requirements.md for the rules in its chapter 0.

Every requirement is a level-3 heading `### <ID> <text>` followed by `- **<field>**: <value>` lines.
This checks what a reader (person or agent) relies on, not the wording:

- IDs are unique, and spec items (`NB1.2`) are unique too.
- Each requirement has 優先度・状態・実現・タグ・なぜ・出典 (and 親・確かめ方 unless it is an upper one, NBG).
- 優先度・状態・実現 use the allowed words; タグ come from the list in chapter 0.
- Every 親 is only IDs (separated by spaces or 、・) of requirements in the given files; 「置き換え → X」 names one too.
- A spec item belongs to its heading (`NS1.2` under `### NS1`), and the files hold at least one requirement.

Usage: python3 tools/check_requirements.py docs/requirements.md  (tests/test_requirements_doc.py runs it)
name-blockout's requirements stand alone (2026-12-03), so this checker is its own, not a copy.
Standard library only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ID = r"(?:NBG|NBC|NBW|NBN|NB)\d+"
UPPER = "NBG"
HEADING = re.compile(rf"^###\s+({ID})\s+\S")
FIELD = re.compile(r"^- \*\*(.+?)\*\*:\s*(.*)$")
SPEC = re.compile(rf"^\s+- ({ID}(?:\.\d+)+)\s")
PRIORITIES = {"必須", "高", "中", "低"}
STATES = ("有効", "保留", "見送り", "置き換え")
DONE = {"済", "一部", "未"}
TAGS = set("守る 速さ 品質 背景 確認 ライセンス 進め方 書き出し 設定 AI".split())
REQUIRED = ("優先度", "状態", "実現", "タグ", "なぜ", "出典")


def parse(path: Path) -> list[dict]:
    items: list[dict] = []
    current: dict | None = None
    fenced = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if line.startswith("#"):
            current = None
            heading = HEADING.match(line)
            if heading:
                current = {"id": heading.group(1), "where": f"{path}:{number}", "fields": {}, "specs": []}
                items.append(current)
            continue
        if current is None:
            continue
        field = FIELD.match(line)
        if field:
            current["fields"][field.group(1)] = field.group(2).strip()
            continue
        spec = SPEC.match(line)
        if spec:
            current["specs"].append((spec.group(1), f"{path}:{number}"))
    return items


def check(paths: list[Path]) -> list[str]:
    items = [item for path in paths for item in parse(path)]
    problems: list[str] = []
    seen: dict[str, str] = {}
    for item in items:
        for key, where in [(item["id"], item["where"]), *item["specs"]]:
            if key in seen:
                problems.append(f"{where}: {key} はすでに {seen[key]} にある")
            else:
                seen[key] = where
    if not items:
        problems.append("要求が 1 件も見つからない（`### ID 文` の見出しがない）")
    known = {item["id"] for item in items}
    for item in items:
        fields, where, rid = item["fields"], item["where"], item["id"]
        copy = "写し" in fields.get("状態", "")
        needed = REQUIRED + (() if copy or rid.startswith(UPPER) else ("確かめ方",))
        for name in needed:
            if not fields.get(name):
                problems.append(f"{where}: {rid} に「{name}」がない")
        if not rid.startswith(UPPER) and not fields.get("親"):
            problems.append(f"{where}: {rid} に「親」がない")
        if fields.get("優先度") and fields["優先度"] not in PRIORITIES:
            problems.append(f"{where}: {rid} の優先度「{fields['優先度']}」は {sorted(PRIORITIES)} のどれでもない")
        state = fields.get("状態", "")
        if state and not state.startswith(STATES):
            problems.append(f"{where}: {rid} の状態「{state}」は {STATES} で始まらない")
        if state.startswith("置き換え"):
            target = re.search(rf"→\s*({ID})", state)
            if not target or target.group(1) not in known:
                problems.append(f"{where}: {rid} の置き換え先が見つからない")
        if fields.get("実現") and fields["実現"] not in DONE:
            problems.append(f"{where}: {rid} の実現「{fields['実現']}」は {sorted(DONE)} のどれでもない")
        for tag in re.findall(r"`([^`]+)`", fields.get("タグ", "")):
            if tag not in TAGS:
                problems.append(f"{where}: {rid} のタグ「{tag}」は 0 章の一覧にない")
        for spec, spec_where in item["specs"]:
            if not spec.startswith(rid + "."):
                problems.append(f"{spec_where}: 要求仕様 {spec} は {rid} の下にある")
        parents = fields.get("親", "")
        if parents and not re.fullmatch(rf"{ID}(?:\s*[、・\s]\s*{ID})*", parents):
            problems.append(f"{where}: {rid} の親「{parents}」は ID だけで書く")
        for parent in re.findall(ID, parents):
            if parent not in known:
                problems.append(f"{where}: {rid} の親 {parent} がない")
    return problems


def main(argv: list[str]) -> int:
    # Windows consoles default to cp1252 and cannot print the Japanese messages.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    paths = [Path(arg) for arg in argv]
    if not paths:
        print(__doc__)
        return 2
    problems = check(paths)
    for problem in problems:
        print(problem)
    count = sum(len(parse(path)) for path in paths)
    print(f"{count} 件の要求、問題 {len(problems)} 件")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

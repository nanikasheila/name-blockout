# SPDX-License-Identifier: GPL-3.0-or-later
"""The requirement document keeps the shape its readers rely on (IDs, parents, sources)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _checker():
    spec = importlib.util.spec_from_file_location("check_requirements", ROOT / "tools" / "check_requirements.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_requirements_document_is_well_formed():
    checker = _checker()
    path = ROOT / "docs" / "requirements.md"
    assert checker.parse(path), "no requirement found"
    assert checker.check([path]) == []


def test_every_lower_requirement_has_a_source():
    checker = _checker()
    for item in checker.parse(ROOT / "docs" / "requirements.md"):
        if item["id"].startswith("NB"):
            assert "20" in item["fields"].get("出典", ""), f"{item['id']} has no dated source"


def test_the_checker_catches_a_broken_parent_and_a_stray_spec(tmp_path):
    checker = _checker()
    text = (ROOT / "docs" / "requirements.md").read_text(encoding="utf-8")
    head, _, rest = text.partition("### NB1 ")
    rest = rest.replace("- **親**: NBG1\n", "- **親**: TYPO\n", 1).replace("  - NB1.1 ", "  - NB999.1 ", 1)
    broken = head + "### NB1 " + rest
    path = tmp_path / "requirements.md"
    path.write_text(broken, encoding="utf-8")
    problems = checker.check([path])
    assert any("TYPO" in p for p in problems)
    assert any("NB999.1" in p for p in problems)


def test_the_checker_refuses_a_document_without_requirements(tmp_path):
    path = tmp_path / "empty.md"
    path.write_text("# 要求定義書\n\n| 表 | だけ |\n", encoding="utf-8")
    assert _checker().check([path])

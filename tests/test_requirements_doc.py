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

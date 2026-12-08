# SPDX-License-Identifier: GPL-3.0-or-later
"""The fixed reference pictures (NBW4.7): the numbers of a picture drawn from a kept name, written down, and what
moved since. A change to the tool that moves a reference picture is seen as numbers before anyone looks at it.

The numbers are the density's (the shares of black, tone and ink, whole and per cell of the grid). A share that
moved by less than the allowance is the same picture drawn again (another machine's rounding), not a change."""

from __future__ import annotations

from . import density

# How far a share may move and still be the same picture: of the whole picture, and of one cell of the grid.
WHOLE_MOVES = 0.01
CELL_MOVES = 0.03
KEYS = ("ink", "dark", "tone")


def numbers(lum) -> dict:
    """What is written down of a grey picture."""
    measured = density.measure(lum)
    return {**{key: measured[key] for key in KEYS}, "grid": {key: measured["grid"][key] for key in KEYS}}


def moved(now: dict, recorded: dict, whole: float = WHOLE_MOVES, cell: float = CELL_MOVES) -> list[dict]:
    """Where a picture's numbers left the recorded ones: {"where", "measure", "from", "to"}, the largest first."""
    out = []
    for key in KEYS:
        if abs(now[key] - recorded[key]) > whole:
            out.append({"where": "全体", "measure": key, "from": recorded[key], "to": now[key]})
        for r, row in enumerate(recorded["grid"][key]):
            for c, was in enumerate(row):
                value = now["grid"][key][r][c]
                if abs(value - was) > cell:
                    out.append({"where": density.cell_name(r, c), "measure": key, "from": was, "to": value})
    return sorted(out, key=lambda m: -abs(m["to"] - m["from"]))


def words(shot: str, changes: list[dict]) -> str:
    """The changes as a line a person reads."""
    names = {"ink": "インク", "dark": "黒", "tone": "トーン"}
    parts = [f"{m['where']}の{names[m['measure']]} {m['from'] * 100:.1f}% → {m['to'] * 100:.1f}%" for m in changes]
    return f"{shot}: " + "、".join(parts)

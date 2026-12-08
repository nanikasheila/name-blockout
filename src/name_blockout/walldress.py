# SPDX-License-Identifier: GPL-3.0-or-later
"""The things on a room's walls: a notice board with its papers, a framed picture, a calendar, a clock, the
skirting along the floor and the sockets in it.

A place made quickly gives its walls bare (r14: "the office's walls and the classroom's: no notice board, clock,
switch or poster, nothing at a person's reach between 0.8 and 1.8 m"; "a plain wall over 45 % of the panel"). A
manga room reads as used by what hangs on its walls. Here each wall's free surface (blender/walldress.py measures
it: a grid of CELL_M cells, True where the wall is bare and nothing stands before it) gets a few of these, by the
kind of room (props.room_kind) and by where the wall stands, so that the same room is dressed the same in every
panel. All of them simple shapes (the author: "短時間のあたり・物は簡単な形"), made by the tool, no asset.

Pure: free grids in, placements out (tests/test_walldress.py).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

#: The free surface is measured in cells this big (m), from the floor up.
CELL_M = 0.1
#: What hangs where, by kind: (width, height, the height of its middle over the floor), m.
ITEMS = {
    "notice": (1.2, 0.9, 1.45),
    "notice_small": (0.9, 0.6, 1.5),
    "picture": (0.6, 0.45, 1.6),
    "picture_small": (0.42, 0.32, 1.55),
    "calendar": (0.3, 0.45, 1.5),
    "clock": (0.3, 0.3, 2.3),
    "clock_small": (0.26, 0.26, 2.0),
}
#: What each is called (the lists, the notes).
LABELS = {
    "notice": "掲示板",
    "notice_small": "掲示板",
    "picture": "額",
    "picture_small": "額",
    "calendar": "カレンダー",
    "clock": "時計",
    "clock_small": "時計",
    "skirting": "巾木",
    "socket": "コンセント",
    "door": "ドア",
}
#: The big things a room's walls get, in turn, by the kind of room (one clock in a room: on its widest wall).
HUNG = {
    "school": ("notice", "notice", "picture"),
    "office": ("picture", "notice_small", "picture"),
    "home": ("picture_small", "calendar", "picture_small"),
}
CLOCKS = {"school": "clock", "office": "clock", "home": "clock_small"}
#: One hung thing for every this much (m) of a wall's free length, and this much bare wall round each (m).
HUNG_EVERY_M = 2.4
HUNG_MARGIN_M = 0.3
#: The skirting: this high (m), along every free run at the floor at least SKIRT_LEAST_M long.
SKIRT_M = 0.07
SKIRT_LEAST_M = 0.4
#: A socket in the skirting's wall every this much (m) of a run, this high (its middle, m) and this big.
SOCKET_EVERY_M = 3.2
SOCKET_AT_M = 0.25
SOCKET_SIZE_M = (0.07, 0.12)


#: A doorway: a wall's opening from the floor up, this wide and this high (m), the wall on both its sides and over it.
DOOR_WIDE_M = (0.6, 1.8)
DOOR_HIGH_M = (1.8, 2.5)


def doorways(gone: np.ndarray) -> list[tuple[int, int, int]]:
    """The doorways among a wall's cells with nothing behind them (`gone[v, u]`, rows from the floor up): each as
    (its first column, its columns, its rows)."""
    nv, nu = gone.shape
    # How high each column is open from the floor.
    high = np.where(gone.all(axis=0), nv, np.argmin(gone, axis=0))
    lo, hi = (round(m / CELL_M) for m in DOOR_HIGH_M)
    out = []
    u = 0
    while u < nu:
        if not lo <= high[u] <= min(hi, nv - 1):
            u += 1
            continue
        end = u
        while end + 1 < nu and abs(int(high[end + 1]) - int(high[u])) <= 1 and lo <= high[end + 1] <= min(hi, nv - 1):
            end += 1
        wide = (end - u + 1) * CELL_M
        # (The wall on both sides: an opening at the wall's end is a passage, not a door.)
        if DOOR_WIDE_M[0] <= wide <= DOOR_WIDE_M[1] and u > 0 and end < nu - 1 and high[u - 1] == 0 and high[end + 1] == 0:
            out.append((u, end - u + 1, int(high[u : end + 1].min())))
        u = end + 1
    return out


@dataclass
class Wall:
    """A wall's free surface: `free[v, u]` (rows from the floor up, CELL_M each; columns along the wall), and a
    number that tells this wall from the room's others (where it stands: the same in every panel)."""

    free: np.ndarray
    key: int


@dataclass
class Hung:
    wall: int
    kind: str
    #: The middle along the wall and over the floor (m, from the grid's first column and the floor).
    u: float
    v: float
    width: float
    height: float


def _fits(free: np.ndarray, u0: int, v0: int, nu: int, nv: int) -> bool:
    if u0 < 0 or v0 < 0 or u0 + nu > free.shape[1] or v0 + nv > free.shape[0]:
        return False
    return bool(free[v0 : v0 + nv, u0 : u0 + nu].all())


def _spots(free: np.ndarray, kind: str, margin: float = HUNG_MARGIN_M) -> list[int]:
    """The columns where `kind` (with its margin of bare wall) can hang, as the column of its middle."""
    w, h, mid = ITEMS[kind]
    nu = int(round((w + 2 * margin) / CELL_M))
    nv = int(round((h + 2 * min(margin, 0.1)) / CELL_M))
    v0 = int(round((mid - h / 2 - min(margin, 0.1)) / CELL_M))
    return [u0 + nu // 2 for u0 in range(0, free.shape[1] - nu + 1) if _fits(free, u0, v0, nu, nv)]


def _take(free: np.ndarray, kind: str, centre: int) -> None:
    w, h, mid = ITEMS[kind]
    nu = int(round((w + 2 * HUNG_MARGIN_M) / CELL_M))
    v0 = max(0, int(round((mid - h / 2 - 0.1) / CELL_M)))
    v1 = int(round((mid + h / 2 + 0.1) / CELL_M))
    free[v0:v1, max(0, centre - nu // 2) : centre - nu // 2 + nu] = False


def free_length(free: np.ndarray, at_m: float) -> float:
    """The wall's free length (m) at a height."""
    v = min(free.shape[0] - 1, int(at_m / CELL_M))
    return float(free[v].sum()) * CELL_M


def arrange(walls: list[Wall], room: str) -> list[Hung]:
    """What hangs on a room's `walls` (a room of the kind `room`: props.room_kind)."""
    order = HUNG.get(room) or HUNG["home"]
    grids = [w.free.copy() for w in walls]
    out: list[Hung] = []

    def hang(i: int, kind: str, want: float) -> bool:
        cols = _spots(grids[i], kind)
        if not cols:
            return False
        c = min(cols, key=lambda col: (abs(col - want), col))
        w, h, mid = ITEMS[kind]
        nu = int(round((w + 2 * HUNG_MARGIN_M) / CELL_M))
        out.append(Hung(wall=i, kind=kind, u=round((c - nu // 2 + nu / 2) * CELL_M, 3), v=mid, width=w, height=h))
        _take(grids[i], kind, c)
        return True

    # The clock: on the wall with the most bare wall at its height, in its middle.
    clock = CLOCKS.get(room, "clock_small")
    if walls:
        best = max(range(len(walls)), key=lambda i: (free_length(grids[i], ITEMS[clock][2]), -walls[i].key))
        row = grids[best][min(grids[best].shape[0] - 1, int(ITEMS[clock][2] / CELL_M))]
        cols = np.flatnonzero(row)
        if cols.size:
            hang(best, clock, float(cols.mean()))
    # The hung things: one per HUNG_EVERY_M of each wall's free length at a person's eye, spread along it.
    for i, wall in enumerate(walls):
        row = grids[i][min(grids[i].shape[0] - 1, int(1.5 / CELL_M))]
        cols = np.flatnonzero(row)
        if cols.size == 0:
            continue
        n = int(cols.size * CELL_M // HUNG_EVERY_M)
        if n == 0:
            continue
        lo, hi = float(cols.min()), float(cols.max())
        for j in range(n):
            kind = order[(wall.key + j) % len(order)]
            hang(i, kind, lo + (hi - lo) * (j + 0.5) / n)
    return out


@dataclass
class Strip:
    wall: int
    kind: str
    #: Along the wall (m, from the grid's first column), and the middle's height over the floor (m).
    u0: float
    u1: float
    v: float
    height: float


def skirting(walls: list[Wall]) -> list[Strip]:
    """The skirting along each wall's free runs at the floor, and a socket every SOCKET_EVERY_M of a run."""
    out = []
    least = int(round(SKIRT_LEAST_M / CELL_M))
    every = SOCKET_EVERY_M / CELL_M
    for i, wall in enumerate(walls):
        row = np.concatenate([[False], wall.free[0], [False]]).astype(np.int8)
        d = np.diff(row)
        for a, b in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
            if b - a < least:
                continue
            out.append(Strip(wall=i, kind="skirting", u0=round(a * CELL_M, 3), u1=round(b * CELL_M, 3), v=SKIRT_M / 2, height=SKIRT_M))
            n = int((b - a) // every)
            sw, sh = SOCKET_SIZE_M
            for j in range(n):
                c = a + (b - a) * (j + 0.5) / n + (wall.key % 5 - 2)
                rows = int(round((SOCKET_AT_M + sh / 2) / CELL_M)) + 1
                if a + 1 <= c <= b - 2 and wall.free[:rows, int(c) - 1 : int(c) + 2].all():
                    u = round((c + 0.5) * CELL_M, 3)
                    out.append(Strip(wall=i, kind="socket", u0=round(u - sw / 2, 3), u1=round(u + sw / 2, 3), v=SOCKET_AT_M, height=sh))
    return out

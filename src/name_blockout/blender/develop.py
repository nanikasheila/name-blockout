# SPDX-License-Identifier: GPL-3.0-or-later
"""The development render of a built scene (runs inside Blender): the light
from the 3D side, the drawing from the manga side.

1. 光: every surface white and matte, lit by the sun alone. Where it gets
   (almost) no sun is in shadow: faces turned away and shadows cast, on a
   ground that is there only for this (it is not drawn with lines).
2. The tones of each material twice, flat (emission, exact): as lit, and as
   in shadow; ベタ materials black in both.
3. トーン = the lit tones, the shadow tones where 光 says shadow.
   影 = the shadow alone (a grey on transparent). 線画 as in the Blockout
   (thinner with distance). 完成 = トーン and 線画 on white.

ベタ: the lines over a solid black are drawn white (else they vanish in it).

Then the check of the light, looked up in 光 against the geometry (Blender's
ray casts, not the render):
- for each thing on the ground, points of ground where its shadow must fall
  (away from the sun) and where it must not (toward the sun);
- a grid of points over the whole picture: the surface the camera sees there
  must be in shadow when it is turned away from the light or something stands
  between it and the light, and lit when it faces the light with nothing in
  between (points near a shadow's edge, in a soft shadow's half-light or at a
  grazing angle are left out).
When no point could be tried the check says so (照合せず) instead of passing
quietly.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

from ..far import FAR_M
from ..finish import (
    FLOOR_SHARE,
    LEAF_BLACK_MOST,
    LEAF_CLOSE_MM,
    LEAF_HOLE_MM,
    SURFACE_BINS,
    big_faces,
    blur,
    box_count,
    box_sum,
    by_surface,
    clear_of,
    finish_tones,
    floor_edges,
    lamp_shade,
    leaf_black_masses,
    leaf_each,
    leaf_gaps,
    leaf_light,
    leaf_masses,
    leaf_outline,
    lighten_clear,
    lit_black,
    near_lines,
    picture_beta,
    room_floor,
    shade_after,
    shadow_apart,
    spread_tones,
    surface_keys,
    surface_mode,
    to_steps,
    tone_budget,
    value_steps,
    whole_clear,
    window_streaks,
)
from ..groundmarks import KIND_CODES, laid_streets
from ..groundmarks import counts as mark_counts
from ..groundmarks import draw as draw_marks
from ..groundmarks import nearest as nearest_marks
from ..groundmarks import spots as mark_spots
from ..lines import (
    CUT_PIECE_MM,
    FADE_POWER,
    FADE_POWER_INDOOR,
    FOREGROUND_MIN_INDOOR_M,
    FOREGROUND_MIN_M,
    NATURAL_MASS_MM,
    W_MIN_MM,
    boundary_lines,
    crowded_from,
    cut_pieces,
    fragments,
    hidden_strokes,
    tone_floor,
)
from ..materials import CAST_MOST, DEFAULT, GLASS, GLASS_MIRROR, GLASS_MIRROR_BASE, LIBRARY, NO_DAYLIGHT, cast_deeper, mirrors, seen
from ..touch import hatch_over_dots, hatching, screen_dots, tones_of, touch_of
from ..town import street_lines
from .picture import load as _load
from .picture import save as _save
from .render import inner_px, line_px, render_passes, setup
from .scene import GROUND_BELOW_PLACE_M, PREFIX, collection, ground_level, mark_foliage

#: Set (to anything) to keep the working passes beside the pictures (_depth.exr, _normal.exr…), for looking into
#: how a line or a tone came out.
KEEP_ENV = "NAME_BLOCKOUT_KEEP"
#: The object numbers the depth pass tells surfaces by: the backdrop's (the far band: flat tones, no lines) and the
#: ground's (the light's ground, a place's lot or lawn: no line where it ends against the sky far off).
BACKDROP_INDEX = 1
GROUND_INDEX = 2
#: …and natural things' (trees, bushes: told by their shade, no outline of their own), and the tool's room's (its
#: walls in shade keep their tone alone: no hatching).
NATURAL_INDEX = 3
ROOM_INDEX = 4
#: The light's own ground (white, endless): GROUND_INDEX's, but told apart for what shows through a room's windows.
LIGHT_GROUND_INDEX = 5
#: Under this share of the light a white face gets facing the sun, a pixel is in shadow.
SHADOW_SHARE = 0.12
SHADOW_RGBA = (0.25, 0.25, 0.3, 0.55)
#: The mannequins: white in the light, a light tone in shadow (they stand for people drawn later).
FIGURE = {"tone": 0.0, "shadowTone": 0.25, "beta": False}
NO_SUN_ALL_SHADOW = ("dawn", "dusk", "night")
#: The sky's tone (density) when the sun is down.
SKY_TONES = {"dawn": 0.2, "dusk": 0.35, "night": 0.8}
#: Under this brightness (as shown) a tone counts as ベタ, and the lines over it are drawn white.
BETA_SHOWN = 0.12
#: Greys this near white or black are left as they are in the dots (no lone dots, no pinholes).
DOT_FROM = 0.03
#: A dot's cell at least this many pixels across (a smaller one is noise, not dots: a preview keeps flat greys).
DOT_CELL_PX = 4.0
#: The grid of the picture's check (across, down), and the shares it must agree in.
GRID = (32, 20)
GROUND_SHARE = 0.75
FACE_SHARE = 0.85
#: A face lit squarer than this to the light must be lit; one turned away past this must be in shadow.
FACE_LIT = 0.3
FACE_AWAY = -0.02
#: A light higher than this (degrees) is overhead: the ground beside a thing is not checked, its shadow is at its foot.
OVERHEAD_DEG = 70.0
#: A face turned at least this much toward the sun (the cosine) would be lit if nothing stood before the sun: in
#: shadow, its shadow is cast on it (materials.cast_deeper).
CAST_FACING = 0.2
#: A surface counts as looking up (a floor, the ground) when its normal's z is above this.
UP_NORMAL = 0.9
#: A face looking up in the light is the lightest of a thing's three (top, lit side, shadow side): its tone is this
#: much less dense (a concrete roof's top comes out white, as the ground does; a tiled roof keeps a lighter tone).
#: Tones from TOP_KEEPS up stay as they are (a solar panel's dark cells), and so do a crown's lumps.
TOP_LIGHTER = 0.15
TOP_KEEPS = 0.5
#: The texture lines (a floor's joints, a wall's boards) are drawn up to this many foregrounds off, ending within
#: TEXTURE_END of that distance: farther off they would close up into a grey.
TEXTURE_REACH = 4.0
#: The shadows are hatched as far as this many foregrounds off: the near shadows (touch "both", the author's
#: default; beyond, their tone alone).
HATCH_REACH = 1.5
#: …counted from the nearest things (not the foreground's least, 20 m outdoors: r29 3804, a house 10–20 m off behind a
#: van 6.5 m off hatched over its tone, "the mid-ground the densest in the picture, six times the near van"), from
#: this near (m) at least.
HATCH_NEAR_LEAST_M = 4.0
#: …and only where two strokes side by side are less than this apart in the place (m, on a face square to the view):
#: wider apart they are stripes laid on the ground, not a pen's shade. (2026-12-08, a café seen from 21–30 m above
#: the street, nothing nearer: its building's shadow on the lawn hatched 15 cm apart, "a striped sheet, a ramp", three
#: readers of three. An office's shadows hatched 3 cm apart were in the picture all three took as it is; r29's house
#: behind the van, above, was hatched 7 cm apart.)
HATCH_PITCH_MOST_M = 0.05
TEXTURE_END = 0.1
#: Under the ceiling's light, a place's faces this high above the floor under the camera (m) are the ceiling (and
#: what is over it): they let the light through.
CEILING_OVER_FLOOR = 2.0


def _emission(name: str, grey: float, mirrored: float | None = None):
    """A flat tone (`grey`, as light); `mirrored`: what a mirror shows of it instead (a pane of glass in the shade
    still gives back the lit world before it)."""
    mat = bpy.data.materials.get(PREFIX + name) or bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emit = nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (grey, grey, grey, 1.0)
    if mirrored is not None and abs(mirrored - grey) > 1e-6:
        emit.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        direct = nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"]
        mix = _math(nodes, links, "ADD", _math(nodes, links, "MULTIPLY", direct, grey - mirrored), mirrored)
        links.new(mix, emit.inputs["Strength"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


#: Wear on a made surface, so that it is not one flat grey (evaluators who knew nothing of the pictures: "every
#: face a flat fill; no telling wood from concrete"). Grain (砂目): dots over this share of a concrete, paved or
#: asphalt surface, GRAIN_DEEPER denser, a dot's cell at least GRAIN_PENS of the finest pen on the paper (the
#: cells double with distance, as a screen tone's grain is as fine all over the paper), up to GRAIN_REACH
#: foregrounds off. Wood: its grain as lines of the finest pen along a wall's boards, WOOD_PENS pens apart on the
#: paper at the least, WOOD_DEEPER denser, broken along their length. (Stains, patches 1.6 m wide and 4% denser,
#: were tried and left out: on a near wall they read as pale ovals, "polka dots"; so did a grain of 2.5 pens over
#: a tenth of a light wall.)
GRAIN = {"コンクリート": 0.05, "敷石": 0.03, "アスファルト": 0.2}
GRAIN_CELL_M = 0.006
GRAIN_PENS = 1.5
GRAIN_DEEPER = 0.2
GRAIN_REACH = 3.0
WOOD = "木"
WOOD_LINE_M = 0.012
WOOD_PENS = 6.0
WOOD_DEEPER = 0.3
WOOD_KEPT = 0.35
#: Wood's grain lines run this many line-steps long between their breaks, and reach this many foregrounds off (the
#: near things alone): r1 of the production check found them "short dotted lines scattered at the same density on a
#: chair 1 m off and a shelf 7 m off: noise, not a material" (173–861 of them a panel, 1.0–1.35 mm long).
WOOD_RUN = 100.0
WOOD_REACH = 1.0
#: Bark (a tree's trunk and boughs): cracks running up it, BARK_M wide in the scene and BARK_PENS pens on the paper
#: at the least, BARK_LONG times as long as wide, where a noise is over BARK_OVER (about a sixth of the bark),
#: BARK_DEEPER denser. (Two evaluators who knew nothing of the picture, r24: "the trunks are plain posts, no bark".
#: r25–r26, streaks 2 cm wide and 7 times as long over a quarter of it: "a camouflage pattern".)
BARK = "樹皮"
BARK_M = 0.012
BARK_PENS = 1.0
BARK_LONG = 14.0
BARK_OVER = 0.6
BARK_DEEPER = 0.3
#: …and a trunk's roundness: toward its edges (where its surface turns from the eye) up to this much denser. (Two
#: evaluators who knew nothing of the picture, r25: "grey stripes with no roundness".)
BARK_ROUND = 0.35
WORN = (*GRAIN, WOOD, BARK)
#: With screen tones, these have no grain: a screen tone is flat, and a concrete wall's or a paving's grain comes out
#: as specks over its dots (r4: "the render's noise left in the tone", four panels). A road keeps its 砂目.
SCREEN_FLAT = ("コンクリート", "敷石")


def _worn(name: str, density: float, mirrored: float, pen_per_m: float, grain: float, wood: bool, reach: float, bark: bool = False):
    """A tone (`density`) with its wear over it: a grain of dots (`grain`: their share of the surface), wood's
    grain lines or bark's streaks; `mirrored`: the density a mirror shows of it; `reach`: how far off the wear
    goes (m)."""
    mat = bpy.data.materials.get(PREFIX + name) or bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()

    def m(operation: str, *values):
        return _math(nodes, links, operation, *values)

    out = nodes.new("ShaderNodeOutputMaterial")
    geo = nodes.new("ShaderNodeNewGeometry")
    far = nodes.new("ShaderNodeCameraData").outputs["View Distance"]
    pen = m("MULTIPLY", far, pen_per_m)
    near = m("LESS_THAN", far, reach)

    def doubling(least: float, pens: float):
        """A size (m) at least `least` and `pens` pens on the paper, doubling."""
        level = m("MAXIMUM", m("CEIL", m("LOGARITHM", m("DIVIDE", m("MULTIPLY", pen, pens), least), 2.0)), 0.0)
        return m("MULTIPLY", m("POWER", 2.0, level), least)

    deeper = 0.0
    if grain > 0.0:
        dots = nodes.new("ShaderNodeTexVoronoi")
        dots.voronoi_dimensions = "3D"
        dots.feature = "F1"
        dots.inputs["Randomness"].default_value = 1.0
        links.new(geo.outputs["Position"], dots.inputs["Vector"])
        links.new(m("DIVIDE", 1.0, doubling(GRAIN_CELL_M, GRAIN_PENS)), dots.inputs["Scale"])
        radius = (grain * 3.0 / (4.0 * math.pi)) ** (1.0 / 3.0)
        deeper = m("ADD", deeper, m("MULTIPLY", m("MULTIPLY", m("LESS_THAN", dots.outputs["Distance"], radius), near), GRAIN_DEEPER))
    if wood:
        at = nodes.new("ShaderNodeSeparateXYZ")
        links.new(geo.outputs["Position"], at.inputs[0])
        normal = nodes.new("ShaderNodeSeparateXYZ")
        links.new(geo.outputs["True Normal"], normal.inputs[0])
        nx, ny, nz = normal.outputs
        px, py, pz = at.outputs
        upright = m("LESS_THAN", m("ABSOLUTE", nz), 0.5)
        run = m("SQRT", m("MAXIMUM", m("ADD", m("MULTIPLY", nx, nx), m("MULTIPLY", ny, ny)), 0.0025))
        along = m("DIVIDE", m("SUBTRACT", m("MULTIPLY", nx, py), m("MULTIPLY", ny, px)), run)
        step = doubling(WOOD_LINE_M, WOOD_PENS)
        row = m("DIVIDE", pz, step)
        on = m("LESS_THAN", m("FRACT", row), m("DIVIDE", pen, step))
        # Broken along its length: each line's own stretch of a noise.
        breaks = nodes.new("ShaderNodeTexNoise")
        breaks.noise_dimensions = "2D"
        breaks.inputs["Scale"].default_value = 1.0
        breaks.inputs["Detail"].default_value = 0.0
        where = nodes.new("ShaderNodeCombineXYZ")
        links.new(m("DIVIDE", along, m("MULTIPLY", step, WOOD_RUN)), where.inputs[0])
        links.new(m("MULTIPLY", m("FLOOR", row), 7.31), where.inputs[1])
        links.new(where.outputs[0], breaks.inputs["Vector"])
        kept = m("GREATER_THAN", breaks.outputs["Fac"], WOOD_KEPT)
        line = m("MULTIPLY", m("MULTIPLY", m("MULTIPLY", on, kept), upright), near)
        deeper = m("ADD", deeper, m("MULTIPLY", line, WOOD_DEEPER))
    if bark:
        wide = doubling(BARK_M, BARK_PENS)
        at = nodes.new("ShaderNodeSeparateXYZ")
        links.new(geo.outputs["Position"], at.inputs[0])
        where = nodes.new("ShaderNodeCombineXYZ")
        for i in (0, 1):
            links.new(m("DIVIDE", at.outputs[i], wide), where.inputs[i])
        links.new(m("DIVIDE", at.outputs[2], m("MULTIPLY", wide, BARK_LONG)), where.inputs[2])
        streaks = nodes.new("ShaderNodeTexNoise")
        streaks.noise_dimensions = "3D"
        streaks.inputs["Scale"].default_value = 1.2
        streaks.inputs["Detail"].default_value = 0.0
        links.new(where.outputs[0], streaks.inputs["Vector"])
        streak = m("MULTIPLY", m("GREATER_THAN", streaks.outputs["Fac"], BARK_OVER), near)
        deeper = m("ADD", deeper, m("MULTIPLY", streak, BARK_DEEPER))
        # A trunk is round: denser where its surface turns away from the eye, toward its two edges.
        turned = nodes.new("ShaderNodeLayerWeight")
        turned.inputs["Blend"].default_value = 0.5
        deeper = m("ADD", deeper, m("MULTIPLY", m("POWER", turned.outputs["Facing"], 2.0), BARK_ROUND))
    shown = m("SUBTRACT", 1.0, m("MINIMUM", m("ADD", deeper, density), 1.0))
    # As light (the picture is stored for the screen).
    light = m("POWER", m("DIVIDE", m("ADD", shown, 0.055), 1.055), 2.4)
    direct = nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"]
    value = m("ADD", m("MULTIPLY", direct, m("SUBTRACT", light, _linear(1.0 - mirrored))), _linear(1.0 - mirrored))
    emit = nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(value, emit.inputs["Strength"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


#: A pane of glass waves by this much (m) over this width (m), where a wave shows this many pens wide or more on
#: the paper (none under the first number, whole from the second): the waves of a far pane are smaller than a
#: pen's line can tell, and read as stains on it. (Two evaluators who knew nothing of the picture, r22: "black
#: stains without meaning, wriggling dirt".)
GLASS_WAVE_M = 0.9
GLASS_WAVE_DEEP_M = 0.03
GLASS_WAVE_PENS = (30.0, 90.0)
#: A pane shows the sky in slanting streaks, left white in the light (the sign of glass in a drawing): a pair, this
#: wide each (m, along the wall) and this far apart, in GLASS_STREAK_KEPT of the bands GLASS_STREAK_EVERY_M wide (which
#: ones is fixed to the place: two panes side by side do not show the same). Drawn where the wider one shows a
#: pen wide or more (whole from two): a far window is its tone alone.
GLASS_STREAK_M = (0.12, 0.04)
GLASS_STREAK_APART_M = 0.07
GLASS_STREAK_EVERY_M = 1.1
GLASS_STREAK_KEPT = 0.3
#: …and a pane in the shade shows them too (the sky is mirrored whether the sun reaches the pane or not), this
#: dense instead of white: under deep eaves a glass wall is otherwise one grey board.
GLASS_STREAK_SHADE = 0.3
#: Seen from inside by day a pane is the daylight's white: its streaks this dense (a tone), as a manga's window.
GLASS_INDOOR_STREAK = 0.3
#: The glass's streaks keep this far (mm on the paper) off the rough's heads and the balloons (r35 3793 3794: "the
#: reflection's bands, 3.4–7.6 mm wide at 45°, run over the figure's face and where the balloons go").
WINDOW_CLEAR_MM = 5.0


def indoor_glass(m: dict, setting: str | None, time_of_day: str | None) -> bool:
    """Whether a material is glass seen from a room by day (white, with streaks of a tone)."""
    return m.get("name") == GLASS and not m.get("beta") and (setting or "outdoor") == "indoor" and time_of_day not in NO_DAYLIGHT


def _mirror(name: str, grey: float, share: float, pen_per_m: float, streaks: float | None):
    """A dark pane (`grey`) that gives back `share` of what stands before it (the other things' flat tones, the
    sky's white): glass by day. `pen_per_m`: how wide the finest pen's line is (m) on a surface 1 m from the
    camera; `streaks`: the density of the sky's streaks across it (0 white; None: no streaks)."""
    mat = bpy.data.materials.get(PREFIX + name) or bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()

    def m(op, *values):
        return _math(nodes, links, op, *values)

    out = nodes.new("ShaderNodeOutputMaterial")
    emit = nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (grey, grey, grey, 1.0)
    glossy = nodes.new("ShaderNodeBsdfGlossy")
    glossy.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    glossy.inputs["Roughness"].default_value = 0.0
    # One pen's width (m) at this pane.
    pen = m("MULTIPLY", nodes.new("ShaderNodeCameraData").outputs["View Distance"], pen_per_m)
    position = nodes.new("ShaderNodeNewGeometry").outputs["Position"]
    # A pane is not quite flat: what it gives back bends across it (a roof's edge in it is a wave, and two panes
    # side by side do not show the same).
    waves = nodes.new("ShaderNodeTexNoise")
    waves.noise_dimensions = "3D"
    waves.inputs["Scale"].default_value = 1.0 / GLASS_WAVE_M
    waves.inputs["Detail"].default_value = 0.0
    links.new(position, waves.inputs["Vector"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = GLASS_WAVE_DEEP_M
    lo, hi = GLASS_WAVE_PENS
    shown = m("MINIMUM", m("MAXIMUM", m("DIVIDE", m("SUBTRACT", m("DIVIDE", GLASS_WAVE_M, pen), lo), hi - lo), 0.0), 1.0)
    links.new(shown, bump.inputs["Strength"])
    links.new(waves.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], glossy.inputs["Normal"])
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = share
    links.new(emit.outputs[0], mix.inputs[1])
    links.new(glossy.outputs[0], mix.inputs[2])
    if streaks is None:
        links.new(mix.outputs[0], out.inputs[0])
        return mat
    at = nodes.new("ShaderNodeSeparateXYZ")
    links.new(position, at.inputs[0])
    # Slanting across a wall along x or along y alike.
    slant = m("DIVIDE", m("ADD", m("ADD", at.outputs["X"], at.outputs["Y"]), at.outputs["Z"]), GLASS_STREAK_EVERY_M)
    band = m("FLOOR", slant)
    within = m("MULTIPLY", m("SUBTRACT", slant, band), GLASS_STREAK_EVERY_M)
    kept = nodes.new("ShaderNodeTexWhiteNoise")
    kept.noise_dimensions = "1D"
    links.new(band, kept.inputs["W"])
    wide, thin = GLASS_STREAK_M
    first = m("LESS_THAN", within, wide)
    second = m(
        "MULTIPLY", m("GREATER_THAN", within, wide + GLASS_STREAK_APART_M), m("LESS_THAN", within, wide + GLASS_STREAK_APART_M + thin)
    )
    told = m("MINIMUM", m("MAXIMUM", m("SUBTRACT", m("DIVIDE", wide, pen), 1.0), 0.0), 1.0)
    streak = m("MULTIPLY", m("MULTIPLY", m("MAXIMUM", first, second), m("LESS_THAN", kept.outputs["Value"], GLASS_STREAK_KEPT)), told)
    white = nodes.new("ShaderNodeEmission")
    white.inputs["Color"].default_value = (*(_linear(1.0 - streaks),) * 3, 1.0)
    # (Seen by the eye alone: a pane mirrored in another shows no streak.)
    seen_by_eye = m("MULTIPLY", streak, nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"])
    with_streak = nodes.new("ShaderNodeMixShader")
    links.new(seen_by_eye, with_streak.inputs[0])
    links.new(mix.outputs[0], with_streak.inputs[1])
    links.new(white.outputs[0], with_streak.inputs[2])
    links.new(with_streak.outputs[0], out.inputs[0])
    return mat


#: A tiled roof: its rows (up the slope) and columns (along the eaves) of tiles (m), a little wider than real
#: tiles, as an artist draws them; a joint is as wide as the finest pen and this much denser than the tiles. A
#: joint takes at most TILE_LINE_SHARE of a row: farther off the tiles are drawn by twos
#: (TILE_LEVELS doublings), and beyond that the roof is its flat tone.
TILE_ROW_M = 0.3
TILE_COL_M = 0.3
TILE_JOINT_DARKER = 0.45
TILE_LINE_SHARE = 0.22
TILE_LEVELS = 1
#: The least share of a step the camera is taken to see (looking almost along it).
TILE_SEEN_LEAST = 0.15
#: A face is a slope when its normal leans at least this much from straight up and from level.
TILE_SLOPE_LEAST = 0.1
TILED = "瓦"


def _math(nodes, links, operation: str, *values):
    """A Math node of sockets and numbers; returns its output."""
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for i, value in enumerate(values):
        if isinstance(value, (int, float)):
            node.inputs[i].default_value = value
        else:
            links.new(value, node.inputs[i])
    return node.outputs[0]


def _tiles(name: str, grey: float, joint: float, pen_per_m: float):
    """A flat tone with the joints of a tiled roof over it: rows at even steps up the slope, columns at even steps
    along the eaves, whichever way the roof's face looks (from its normal and its place in the world).
    `pen_per_m`: how wide the finest pen's line is (m) on a surface 1 m from the camera."""
    mat = bpy.data.materials.get(PREFIX + name) or bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()

    def m(operation: str, *values):
        return _math(nodes, links, operation, *values)

    out = nodes.new("ShaderNodeOutputMaterial")
    geo = nodes.new("ShaderNodeNewGeometry")
    at = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geo.outputs["Position"], at.inputs[0])
    normal = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geo.outputs["True Normal"], normal.inputs[0])
    nx, ny, nz = normal.outputs
    px, py, pz = at.outputs
    # How far up the slope, and how far along the eaves.
    steep = m("SQRT", m("MAXIMUM", m("SUBTRACT", 1.0, m("MULTIPLY", nz, nz)), 0.0025))
    level_run = m("SQRT", m("MAXIMUM", m("ADD", m("MULTIPLY", nx, nx), m("MULTIPLY", ny, ny)), 0.0025))
    up = m("DIVIDE", pz, steep)
    along = m("DIVIDE", m("SUBTRACT", m("MULTIPLY", nx, py), m("MULTIPLY", ny, px)), level_run)
    # The pen's width on the surface (m), across a row and across a column: each wider the more the camera looks
    # along that way (a roof seen from the street keeps its columns and loses its rows).
    pen = m("MULTIPLY", nodes.new("ShaderNodeCameraData").outputs["View Distance"], pen_per_m)

    def across(x, y, z):
        way = nodes.new("ShaderNodeCombineXYZ")
        for socket, value in zip(way.inputs, (x, y, z), strict=True):
            if isinstance(value, (int, float)):
                socket.default_value = value
            else:
                links.new(value, socket)
        looks = nodes.new("ShaderNodeVectorMath")
        looks.operation = "DOT_PRODUCT"
        links.new(way.outputs[0], looks.inputs[0])
        links.new(geo.outputs["Incoming"], looks.inputs[1])
        along_it = looks.outputs["Value"]
        seen = m("SQRT", m("MAXIMUM", m("SUBTRACT", 1.0, m("MULTIPLY", along_it, along_it)), TILE_SEEN_LEAST**2))
        return m("DIVIDE", pen, seen)

    pen_up = across(
        m("DIVIDE", m("MULTIPLY", m("MULTIPLY", nx, nz), -1.0), steep),
        m("DIVIDE", m("MULTIPLY", m("MULTIPLY", ny, nz), -1.0), steep),
        steep,
    )
    pen_along = across(m("DIVIDE", m("MULTIPLY", ny, -1.0), level_run), m("DIVIDE", nx, level_run), 0.0)

    def joints(where, step: float, width):
        """By ones, twos (…): never closer than a joint to TILE_LINE_SHARE of a step; beyond, none."""
        crowded = m("DIVIDE", width, step * TILE_LINE_SHARE)
        level = m("MINIMUM", m("MAXIMUM", m("CEIL", m("LOGARITHM", m("MAXIMUM", crowded, 1e-6), 2.0)), 0.0), float(TILE_LEVELS))
        wide = m("MULTIPLY", m("POWER", 2.0, level), step)
        on = m("LESS_THAN", m("FRACT", m("DIVIDE", where, wide)), m("DIVIDE", width, wide))
        return m("MULTIPLY", on, m("LESS_THAN", crowded, float(2**TILE_LEVELS)))

    # Only a slope is tiled: not a flat top, not a side (the edge of a roof's slab), not its underside.
    sloped = m("MULTIPLY", m("GREATER_THAN", steep, TILE_SLOPE_LEAST), m("GREATER_THAN", nz, TILE_SLOPE_LEAST))
    line = m("MULTIPLY", m("MAXIMUM", joints(up, TILE_ROW_M, pen_up), joints(along, TILE_COL_M, pen_along)), sloped)
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = (grey, grey, grey, 1.0)
    mix.inputs["B"].default_value = (joint, joint, joint, 1.0)
    links.new(line, mix.inputs["Factor"])
    emit = nodes.new("ShaderNodeEmission")
    links.new(mix.outputs["Result"], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


#: A solar panel's cell (m), the share of a cell its joint takes, how much darker the joint is (density), and the
#: least a cell may show (px): smaller, cells are drawn by twos (fours…), as an artist simplifies a far roof.
CELL_M = 0.16
CELL_JOINT = 0.1
CELL_DARKER = 0.25
CELL_MIN_PX = 7.0
#: A joint between cells: nearly white (a tone's density).
CELL_JOINT_TONE = 0.08


def _cells(name: str, grey: float, joint: float, axes: tuple[int, int], size: tuple[float, float], start=(0.0, 0.0)):
    """A flat tone with a grid of joints over it (a solar panel's cells), along two of the mesh's own axes, from
    the panel's corner (`start`, in the mesh's units)."""
    mat = bpy.data.materials.get(PREFIX + name) or bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coords.outputs["Object"], split.inputs[0])
    on_joint = None
    for axis, cell, first in zip(axes, size, start):
        moved = nodes.new("ShaderNodeMath")
        moved.operation = "SUBTRACT"
        moved.inputs[1].default_value = first
        links.new(split.outputs["XYZ"[axis]], moved.inputs[0])
        scaled = nodes.new("ShaderNodeMath")
        scaled.operation = "DIVIDE"
        scaled.inputs[1].default_value = cell
        links.new(moved.outputs[0], scaled.inputs[0])
        frac = nodes.new("ShaderNodeMath")
        frac.operation = "FRACT"
        links.new(scaled.outputs[0], frac.inputs[0])
        near = nodes.new("ShaderNodeMath")
        near.operation = "LESS_THAN"
        near.inputs[1].default_value = CELL_JOINT
        links.new(frac.outputs[0], near.inputs[0])
        if on_joint is None:
            on_joint = near
        else:
            either = nodes.new("ShaderNodeMath")
            either.operation = "MAXIMUM"
            links.new(on_joint.outputs[0], either.inputs[0])
            links.new(near.outputs[0], either.inputs[1])
            on_joint = either
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = (grey, grey, grey, 1.0)
    mix.inputs["B"].default_value = (joint, joint, joint, 1.0)
    links.new(on_joint.outputs[0], mix.inputs["Factor"])
    emit = nodes.new("ShaderNodeEmission")
    links.new(mix.outputs["Result"], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def cell_grid(obj, scene, slot: int | None = None):
    """The panel's two long axes (its mesh's; the faces of material `slot` only, if given), a cell's size along them
    in the mesh's units (cells grouped by twos until one shows at least CELL_MIN_PX, the panel split evenly) and its
    corner; None if it has no face to speak of."""
    mesh = obj.data
    if slot is None:
        points = [tuple(c) for c in obj.bound_box]
    else:
        points = [tuple(mesh.vertices[v].co) for f in mesh.polygons if f.material_index == slot for v in f.vertices]
    if not points:
        return None
    lo = [min(c[i] for c in points) for i in range(3)]
    hi = [max(c[i] for c in points) for i in range(3)]
    scale = obj.matrix_world.to_scale()
    extent = [(hi[i] - lo[i]) * abs(scale[i]) for i in range(3)]
    axes = tuple(sorted(sorted(range(3), key=lambda i: -extent[i])[:2]))
    if min(extent[a] for a in axes) < CELL_M:
        return None
    cell = CELL_M
    cam = scene.camera
    if cam is not None and cam.data.type == "PERSP":
        f_px = scene.render.resolution_x * cam.data.lens / cam.data.sensor_width
        centre = obj.matrix_world @ Vector([(lo[i] + hi[i]) / 2 for i in range(3)])
        d = max((centre - cam.matrix_world.translation).length, 0.1)
        while f_px * cell / d < CELL_MIN_PX and cell < 2.0:
            cell *= 2
    # Whole cells across the panel (a panel's cells fill it), each near `cell`; the first joint just inside its edge.
    size = tuple((hi[a] - lo[a]) / max(1, round(extent[a] / cell)) for a in axes)
    start = tuple(lo[a] - size[i] * CELL_JOINT / 2 for i, a in enumerate(axes))
    return axes, size, start


def _srgb(linear: float) -> float:
    return 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055


def _linear(shown: float) -> float:
    """The light that shows as `shown` on the screen (the pictures are stored as sRGB)."""
    return shown / 12.92 if shown <= 0.04045 else ((shown + 0.055) / 1.055) ** 2.4


#: Leaves in the light pass. A crown is modelled as a few smooth lumps; its leaves stand in clumps this wide (m),
#: each with a lit top and a shaded underside (a bump this strong on the white matte), and the sun falls through
#: the crown in flecks: a shadow ray passes the leaves where a noise this wide (m) is over LEAF_HOLE_OVER. The
#: noise lies across the sun's rays (the same all along a ray), so a ray passes every leaf surface on its way or
#: none: about a third of the light comes through however many lumps a crown has, and a tree's shadow on a lawn, a
#: wall or a roof is dappled. (As a noise in the place's three dimensions, over 0.48, r19–r25: a ray met a hole
#: or not at each surface it crossed, and through a crown of a dozen lumps next to none came through: "the
#: shadows on the ground are hard blobs; no dappled light", every round.)
LEAF_CLUMP_M = 0.7
LEAF_BUMP = 0.4
LEAF_HOLE_M = 0.45
#: (A ragged noise, detail 4 and 0.7 m wide, was tried: no clearer as flecks.)
LEAF_HOLE_DETAIL = 1.0
LEAF_HOLE_OVER = 0.55
#: A leaf surface lower than this in its clump (1 at the clump's middle) lies in the gap between clumps: black.
#: In the shade (about a third of a crown's surface), and in the light (a quarter).
LEAF_GAP = 0.25
LEAF_GAP_LIT = 0.12
#: A leaf surface turned down more than this (its normal's z) is the underside of its cluster: black, as a gap is.
#: A crown is then lumps with a light top and a dark underside, not one mass of leaves. (Two evaluators who knew
#: nothing of the picture, r25: "chips of one size all over; divide a tree into 5–8 lumps, their undersides 30–40%
#: denser".)
LEAF_UNDER = -0.1
#: …and so is the crevice between two lumps (where less than this share of the sky's half shows within CONTACT_M:
#: the contact pass). The black of a crown then lies between its lumps and under them, in masses, and its lumps'
#: tops are light: until r26 the black lay in the gaps of the clumps' noise (0.3 in the light, 0.36 in the shade:
#: now 0.12 and 0.25), all over the crown alike, with a clump's bump as strong as 1 (now 0.4): "chips of one size
#: packed all over, black-rimmed; no lumps of light and dark", every round. (r27, the crevices under 0.85, the
#: undersides from −0.35 and no gaps in the light: a crown's sunny side 26% white and 11% black where a target's
#: is 16% and 33%: "white dots all over; the light and dark are not sorted into a light top and a dark underside;
#: 60–70% darker below and within". With 0.93, −0.1 and 0.12: 17% white and 25% black on a trial tree.)
LEAF_CREVICE = 0.93
#: Far leaves are softer: from this many foregrounds off to this many, the black of their gaps comes up to a tone
#: (LEAF_FAR_SOFTER from black: 50%, the lit leaves' own tone); their white stays. (Measured on a target picture:
#: the trees down a street are 8–9% white and 1–8% black, where a near crown is a third black.)
LEAF_FAR = (3.0, 8.0)
LEAF_FAR_SOFTER = 0.5
#: (Tried and left out: leaves drawn over a crown's masses (leafmarks.py). Against a target picture, r20–r27 of an
#: earlier loop: tufts of small leaves, rosettes, white stars; then until r21 of this loop tufts each with its shade
#: under it, which four groups of evaluators read as "a sandstorm of specks", "a CG texture". A crown is now told by
#: its masses alone: finish.leaf_masses.)
#: No boundary line within this many pixels of a tuft (a line's end between two leaves is a stray dash).
LEAF_CLEAR_PX = 3
#: In the sun, a crown's black at most this share of it, its deepest (r22: "shapeless black lumps 3–8 mm across
#: floating in the leaves, tied to no shade or trunk, like spilt ink", two gardens; LEAF_BLACK_MOST in the shade).
LEAF_BLACK_SUNNY = 0.04
#: A room's near things for its tones' budget: nearer than this share of its foreground (finish.tone_budget).
ROOM_NEAR_SHARE = 0.5
#: A place pass's range (m from the camera each way).
PLACE_RANGE_M = 2048.0
#: The air between: from this far off (m) to this far, every tone thins out, to this share of its density lost
#: at the most (the far band has tones of its own, FAR_TONES), and a standing thing's face takes at least AIR_VEIL
#: of tone there. A far house is neither as dark nor as white as a near one: its tones close up into greys. (In
#: metres, not in foregrounds: with 1.5–6 foregrounds, a street seen from 10 m lost its road and its houses'
#: windows 60 m off, "the asphalt is gone, the houses melt into white". r28, 30–200 m and 0.35 with no veil: seen
#: from above, the houses 50–100 m off across the road were 11% black and 23% white where a target's are 1.5% and
#: 5%, "the far houses are as heavy as the near one".) The air starts no nearer than AIR_FROM foregrounds: what
#: the picture is of (a house 25–45 m off, seen from above) keeps its blacks.
AIR_M = (30.0, 90.0)
AIR_FROM = 1.5
AIR_MOST = 0.6
AIR_VEIL = 0.2
#: Where a thing meets another (a wall's foot, under the eaves, an inner corner): within CONTACT_M (m) of the other,
#: where less than CONTACT_UNDER of the sky's half shows, the tone is CONTACT_DEEPER denser (to CAST_MOST at the
#: most): a wall's lowest 0.1 m. (A wider, lighter step round it, under 0.8, was tried: on a flight of steps it
#: read as "a grey blurred ring".)
CONTACT_M = 0.6
#: The ベタ's reach (m): what closes over a surface within a desk's height. Under a desk (its top 0.7 m up, its
#: sides and back closed) the floor keeps 0.26 of the sky within it; a wall's foot and a sofa's 0.52, the floor in
#: front of the desk 0.42 (measured 2026-12-02). Within CONTACT_M alone, the floor under a desk kept 0.8 and no ベタ
#: came out (r7: 0–2.5 % black in 18 panels of 20).
BETA_REACH_M = 1.5
#: A surface keeping more than COVERED_NEAR of the sky within CONTACT_M but under COVERED_WIDE within BETA_REACH_M
#: is covered from above (under a desk: 0.8 and 0.26; a corner of two walls' foot 0.28 and 0.27, a wall's foot 0.55
#: and 0.52): its ベタ counts it as closed over as under a sofa (COVERED_AS).
COVERED_NEAR = 0.5
COVERED_WIDE = 0.32
COVERED_AS = 0.1
CONTACT_UNDER = (0.62,)
CONTACT_DEEPER = 0.1
CONTACT_SAMPLES = 24
#: A pixel lighter than this (0–1) is white paper, for the share of the picture drawn.
DRAWN_UNDER = 0.96
#: The contact pass blurred by this (px) before it is cut into a step (its sampling noise would rag the edge).
CONTACT_BLUR_PX = 2
#: …as a band this wide (mm) along the line where the two things meet.
CONTACT_BAND_MM = 1.5
#: A room's ceiling in the lamps' shade: this much denser than its lit tone.
CEILING_STEP = 0.1
#: A room's walls in the lamps' shade: this share of their shade (from their lit tone), square on to the eye (the
#: wall's normal within about 30° of the eye's: WALL_SQUARE), turned right, turned left.
WALL_SQUARE = 0.85
WALL_SHADE = (1.0 / 3.0, 2.0 / 3.0, 1.0)
#: …but a room's own walls (an upright face over this share of the picture) keep their lit tone.
ROOM_WALL_SHARE = 0.04
ROOM_WALL_WHITE = 0.12
ROOM_WALL_TURNED = 0.1
#: A crown this far off (m a pixel covers) has its leaves told by their masses alone: a leaf there is a speck.
LEAF_MARK_M_PER_PX = 0.04
#: How wide (px) a far crown's masses are taken, and how much lighter they are than its leaves were.
LEAF_MASS_PX = 4
#: A plant indoors told by masses: white where the lamps' light on it is over LEAF_MASS_LIT, this tone elsewhere
#: (r1's critic: "the shade side black or 40–50 % in one step, the light side white", not a dark lump).
LEAF_MASS_LIT = 0.3
LEAF_MASS_TONE = 0.45
#: …and at least this share of its leaves on the light side (those lit best).
LEAF_LIT_SHARE = 0.4
LEAF_LIT_MM = 2.0
#: …and its side in the light the lightest tone, not the paper: with no line round a plant (lines.boundary_depths),
#: a white side is cut out of the white wall behind it (r20: "closed outlines round the leaves, white inside, white
#: cut-outs", four panels; "no outline on a natural thing, its shade in tones").
LEAF_MASS_LIT_TONE = 0.1
#: …and a pot plant under a room's lamps a tone over that: its lit side as light as the room's floor and walls, it
#: had no edge (r22: "the plant's tone 230, the background's 230: 0–1 steps apart, its shape unreadable", four rooms).
LEAF_ROOM_LIT_TONE = 0.3
#: Round the rough's heads and the balloons (plan develop.clear), this far (mm on the paper), the leaves have no
#: ベタ: their black there is their shade's tone (r35 3818 3827: "a black triangle with no outline 0–20 px over the
#: aunt's head", "solid black next to the faces").
FACE_CLEAR_MM = 3.0
LEAF_FAR_LIGHTER = 0.7
#: The clumps' cells are pushed about by a noise this many clumps wide, by up to this share of a clump.
LEAF_PUSH_WIDE = 1.5
LEAF_PUSH = 0.8


def _clump_height(nodes, links):
    """The nodes of a leaf's height in its clump (1 at a clump's middle, less toward the gaps between clumps; 0
    where the face is no leaf): a dome over each cell of a Voronoi pattern fixed to the place (the same tree, the
    same clumps), its cells pushed about by a noise so that no two are alike. Returns the height's socket, the
    leaf attribute's and the place's position's."""
    leaf = nodes.new("ShaderNodeAttribute")
    leaf.attribute_type = "GEOMETRY"
    leaf.attribute_name = "nb_leaf"
    place = nodes.new("ShaderNodeNewGeometry")
    push = nodes.new("ShaderNodeTexNoise")
    push.noise_dimensions = "3D"
    push.inputs["Scale"].default_value = 1.0 / (LEAF_CLUMP_M * LEAF_PUSH_WIDE)
    push.inputs["Detail"].default_value = 1.0
    links.new(place.outputs["Position"], push.inputs["Vector"])
    centred = nodes.new("ShaderNodeVectorMath")
    centred.operation = "SUBTRACT"
    centred.inputs[1].default_value = (0.5, 0.5, 0.5)
    links.new(push.outputs["Color"], centred.inputs[0])
    pushed = nodes.new("ShaderNodeVectorMath")
    pushed.operation = "MULTIPLY_ADD"
    pushed.inputs[1].default_value = (LEAF_CLUMP_M * LEAF_PUSH,) * 3
    links.new(centred.outputs["Vector"], pushed.inputs[0])
    links.new(place.outputs["Position"], pushed.inputs[2])
    clumps = nodes.new("ShaderNodeTexVoronoi")
    clumps.voronoi_dimensions = "3D"
    clumps.feature = "F1"
    clumps.inputs["Scale"].default_value = 1.0 / LEAF_CLUMP_M
    clumps.inputs["Randomness"].default_value = 1.0
    links.new(pushed.outputs["Vector"], clumps.inputs["Vector"])
    dome = nodes.new("ShaderNodeMath")
    dome.operation = "SUBTRACT"
    dome.use_clamp = True
    dome.inputs[0].default_value = 1.0
    links.new(clumps.outputs["Distance"], dome.inputs[1])
    height = nodes.new("ShaderNodeMath")
    height.operation = "MULTIPLY"
    links.new(dome.outputs[0], height.inputs[0])
    links.new(leaf.outputs["Fac"], height.inputs[1])
    return height.outputs[0], leaf.outputs["Fac"], place.outputs["Position"]


def leaf_black(leaves: np.ndarray, in_light: np.ndarray, height: np.ndarray, down: np.ndarray) -> np.ndarray:
    """The leaves drawn black: the gaps between clumps (`height`: a leaf's height in its clump; wider in the shade
    than in the light) and the undersides of a crown's lumps (`down`: the faces turned down)."""
    gaps = (in_light & (height < LEAF_GAP_LIT)) | (leaves & ~in_light & (height < LEAF_GAP))
    return gaps | (leaves & down)


def _across(toward) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Two directions square to `toward` and to each other: the plane a sun's rays cross."""
    t = np.asarray(toward, dtype=np.float64)
    t = t / max(float(np.linalg.norm(t)), 1e-9)
    a = np.cross(t, (0.0, 0.0, 1.0) if abs(t[2]) < 0.9 else (1.0, 0.0, 0.0))
    a = a / float(np.linalg.norm(a))
    b = np.cross(t, a)
    return tuple(float(v) for v in a), tuple(float(v) for v in b)


def _white_matte(toward=None):
    """White and matte, for the light pass; leaves (faces marked nb_leaf) with their clumps and their flecks.
    `toward`: the direction to the sun (the flecks' holes run along its rays); without it, holes in the place's
    three dimensions."""
    mat = bpy.data.materials.get(PREFIX + "white_matte") or bpy.data.materials.new(PREFIX + "white_matte")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    height, leaf, position = _clump_height(nodes, links)
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = LEAF_BUMP
    bump.inputs["Distance"].default_value = LEAF_CLUMP_M
    links.new(height, bump.inputs["Height"])
    links.new(bump.outputs["Normal"], diffuse.inputs["Normal"])
    # The flecks: shadow rays pass through the holes of a noise.
    holes = nodes.new("ShaderNodeTexNoise")
    holes.inputs["Scale"].default_value = 1.0 / LEAF_HOLE_M
    holes.inputs["Detail"].default_value = LEAF_HOLE_DETAIL
    if toward is None:
        holes.noise_dimensions = "3D"
        links.new(position, holes.inputs["Vector"])
    else:
        holes.noise_dimensions = "2D"
        where = nodes.new("ShaderNodeCombineXYZ")
        for i, axis in enumerate(_across(toward)):
            dot = nodes.new("ShaderNodeVectorMath")
            dot.operation = "DOT_PRODUCT"
            dot.inputs[1].default_value = axis
            links.new(position, dot.inputs[0])
            links.new(dot.outputs["Value"], where.inputs[i])
        links.new(where.outputs[0], holes.inputs["Vector"])
    over = nodes.new("ShaderNodeMath")
    over.operation = "GREATER_THAN"
    over.inputs[1].default_value = LEAF_HOLE_OVER
    links.new(holes.outputs["Fac"], over.inputs[0])
    path = nodes.new("ShaderNodeLightPath")
    # …of a crown thick enough to let light through (scene.mark_leaves: not a bush, a potted plant, a hedge).
    dapple = nodes.new("ShaderNodeAttribute")
    dapple.attribute_type = "GEOMETRY"
    dapple.attribute_name = "nb_dapple"
    of_leaf = nodes.new("ShaderNodeMath")
    of_leaf.operation = "MULTIPLY"
    links.new(over.outputs[0], of_leaf.inputs[0])
    links.new(dapple.outputs["Fac"], of_leaf.inputs[1])
    of_shadow = nodes.new("ShaderNodeMath")
    of_shadow.operation = "MULTIPLY"
    links.new(of_leaf.outputs[0], of_shadow.inputs[0])
    links.new(path.outputs["Is Shadow Ray"], of_shadow.inputs[1])
    clear = nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(of_shadow.outputs[0], mix.inputs[0])
    links.new(diffuse.outputs[0], mix.inputs[1])
    links.new(clear.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs[0])
    return mat


def add_light_ground(plan: dict, under: float = 0.0):
    """A ground to catch shadows (as far as the ground grid goes, else 200 m round the camera), at height `under`."""
    ground = plan.get("ground") or {}
    rings = ground.get("rings") or []
    extent = min(400.0, rings[-1]["extentM"]) if rings else 200.0
    cx, cy = ground.get("centreM") or plan["camera"].get("positionM", [0, 0])[:2]
    if ground.get("rectM"):  # a room's floor: as far as its walls (a little beyond, under them)
        x0, y0, x1, y1 = ground["rectM"]
        cx, cy, extent = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) / 2 + 0.5
    mesh = bpy.data.meshes.new(PREFIX + "light_ground")
    mesh.from_pydata(
        [
            (cx - extent, cy - extent, under),
            (cx + extent, cy - extent, under),
            (cx + extent, cy + extent, under),
            (cx - extent, cy + extent, under),
        ],
        [],
        [(0, 1, 2, 3)],
    )
    obj = bpy.data.objects.new(PREFIX + "light_ground", mesh)
    collection("light_ground").objects.link(obj)
    return obj


def add_sun(light: dict):
    sun = light.get("sun")
    if not sun or not sun.get("strength"):
        return None
    data = bpy.data.lights.new(PREFIX + "sun", "SUN")
    data.energy = sun["strength"]
    data.angle = math.radians(sun.get("angleDeg", 0.6))
    obj = bpy.data.objects.new(PREFIX + "sun", data)
    collection("light").objects.link(obj)
    # A sun shines along its −Z: turn +Z toward the sun.
    obj.rotation_euler = Vector(sun["direction"]).to_track_quat("Z", "Y").to_euler()
    return obj


def _render(path: Path, samples: int, transparent: bool = True, exact: bool = False) -> np.ndarray:
    """A render loaded back (rows from the top); `exact`: as floats (OpenEXR), not as shown on a screen."""
    scene = bpy.context.scene
    scene.cycles.samples = samples
    scene.render.film_transparent = transparent
    scene.render.use_freestyle = False
    scene.render.filepath = str(path)
    settings = scene.render.image_settings
    keep = (settings.file_format, settings.color_depth, scene.cycles.use_denoising, scene.cycles.filter_width)
    if exact:
        # Values to read (a height, an object's number): no denoiser or wide pixel filter mixing two surfaces'.
        settings.file_format = "OPEN_EXR"
        settings.color_depth = "32"
        scene.cycles.use_denoising = False
        scene.cycles.filter_width = 0.01
    bpy.ops.render.render(write_still=True)
    if exact:
        settings.file_format, settings.color_depth, scene.cycles.use_denoising, scene.cycles.filter_width = keep
    image = bpy.data.images.load(str(path), check_existing=False)
    w, h = image.size
    pixels = np.empty(w * h * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return pixels.reshape(h, w, 4)[::-1]  # rows from the top


def _over(top: np.ndarray, bottom: np.ndarray) -> np.ndarray:
    a = top[..., 3:4]
    out = top.copy()
    out[..., :3] = top[..., :3] * a + bottom[..., :3] * bottom[..., 3:4] * (1 - a)
    out[..., 3:4] = a + bottom[..., 3:4] * (1 - a)
    rgb = np.where(out[..., 3:4] > 1e-6, out[..., :3] / np.maximum(out[..., 3:4], 1e-6), 0.0)
    return np.concatenate([rgb, out[..., 3:4]], axis=-1)


#: A shadow set a tone apart (finish.shadow_apart) in masses at least this wide (mm on the paper).
SHADOW_LEAST_MM = 1.0
#: A slot toned by its modeller's paint (scene.painted_tone) is this much denser in shadow.
PAINTED_SHADE = 0.2


def _ray_cosines(scene, w: int, h: int) -> np.ndarray:
    """Each pixel's ray's cosine to the camera's view (a distance from the camera × it = the depth along the view)."""
    tr, _br, bl, tl = scene.camera.data.view_frame(scene=scene)
    u = (np.arange(w, dtype=np.float64) + 0.5) / w
    v = (np.arange(h, dtype=np.float64) + 0.5) / h
    x = tl.x + (tr.x - tl.x) * u[None, :] + (bl.x - tl.x) * v[:, None]
    y = tl.y + (tr.y - tl.y) * u[None, :] + (bl.y - tl.y) * v[:, None]
    z = abs(tl.z)
    return z / np.sqrt(x * x + y * y + z * z)


def _set_materials(built: dict, plan: dict, which: str, ground, foreground: float = 0.0) -> None:
    """Every thing as its material's flat tone (`which`: "tone" lit, "shadowTone" in shadow; ベタ black), a made
    surface's wear over it (`foreground`: the picture's, m: the grain reaches GRAIN_REACH of it)."""
    materials = plan["develop"]["materials"]
    lighting = plan["develop"]["lighting"]
    screen = (plan["develop"].get("touch") or {}).get("tones") == "screen"

    # How wide the finest pen's line is (m) on a surface 1 m from the camera.
    scene = bpy.context.scene
    focal_px = scene.camera.data.lens / scene.camera.data.sensor_width * max(scene.render.resolution_x, scene.render.resolution_y)
    pen_per_m = W_MIN_MM * plan["render"]["dpi"] / 25.4 / focal_px

    def grey(m, which=which):
        # A tone's density is how dark it shows: 1 − density on the screen (glass: as this light shows it).
        m = seen(m, lighting.get("setting"), lighting.get("timeOfDay"))
        return 0.0 if m["beta"] else _linear(1.0 - m[which])

    def flat(name: str, m):
        # Glass by day mirrors what is before it; everything else is its flat tone.
        if mirrors(m, lighting.get("setting"), lighting.get("timeOfDay")):
            streak = 0.0 if which == "tone" else GLASS_STREAK_SHADE
            return _mirror(f"dev_mirror_{which}", _linear(1.0 - GLASS_MIRROR_BASE), GLASS_MIRROR, pen_per_m, streak)
        if indoor_glass(m, lighting.get("setting"), lighting.get("timeOfDay")):
            # Glass seen from a room by day: the daylight's white, with the slanting streaks that tell it is glass
            # (a tone, not the sky's white: r12 "the glass is a white face with its frame's lines, no different from
            # a wall").
            return _mirror(f"dev_glass_in_{which}", grey(m), 0.0, pen_per_m, GLASS_INDOOR_STREAK)
        if m.get("name") == TILED and not m["beta"]:
            # A tiled roof: its tiles' joints in a denser tone.
            joint = _linear(max(0.0, 1.0 - m[which] - TILE_JOINT_DARKER))
            return _tiles(f"dev_tiles_{which}", grey(m), joint, pen_per_m)
        if m.get("name") in WORN and not m["beta"] and foreground > 0.0 and not (screen and m.get("name") in SCREEN_FLAT):
            kind = m["name"]
            m = seen(m, lighting.get("setting"), lighting.get("timeOfDay"))
            return _worn(
                f"dev_worn_{kind}_{which}",
                m[which],
                m[which],
                pen_per_m,
                GRAIN.get(kind, 0.0),
                kind == WOOD,
                (WOOD_REACH if kind == WOOD else GRAIN_REACH) * foreground,
                kind == BARK,
            )
        # (A mirror shows the lit world: a pane in the shade is not a mirror of shadows.)
        return _emission(name, grey(m))

    for ident, objs in list(built["objects"].items()) + [(f"figure:{k}", v) for k, v in built["figures"].items()]:
        m = materials.get(ident) or (FIGURE if ident.startswith("figure:") else None)
        if not m:
            continue
        mat = flat(f"dev_{ident.replace(':', '_')}_{which}", m)
        for obj in objs:
            # A part of a 素材 the author gave its own material (look.materials by the part's name).
            part = materials.get(_part_name(obj.get("nb_part", "")))
            own = flat(f"dev_part_{_part_name(obj['nb_part'])}_{which}", part) if part and part.get("part") else None
            # A part of a shape the tool made carries its own material (glass, tyres…), unless the author named one.
            made = LIBRARY.get(obj.get("nb_material", ""))
            if own is None and made is not None:
                own = flat(f"dev_lib_{made.name}_{which}", made.as_dict())
            guessed = list(obj.get("nb_thing_materials") or [])
            if own is None and any(g != DEFAULT for g in guessed):
                # A 素材's (a kit's) model: each slot as the library material its names say, the rest the thing's.
                if not obj.material_slots:
                    obj.data.materials.append(None)
                for i, slot in enumerate(obj.material_slots):
                    g = guessed[min(i, len(guessed) - 1)]
                    slot.link = "OBJECT"
                    slot.material = mat if g == DEFAULT else flat(f"dev_lib_{g}_{which}", LIBRARY[g].as_dict())
                continue
            obj.data.materials.clear()
            obj.data.materials.append(own or mat)
    # A place's meshes: each material slot as the library material its names suggest (or the author's, by name).
    for obj in list(built.get("place", [])) + list(built.get("surroundings", [])):
        guessed = obj.get("nb_place_materials") or []
        painted = list(obj.get("nb_place_painted") or [])
        slots = obj.material_slots
        if not slots:
            obj.data.materials.append(None)
        for i, slot in enumerate(obj.material_slots):
            name = guessed[i] if i < len(guessed) else DEFAULT
            m = materials.get(_part_name(obj.name)) or LIBRARY.get(name, LIBRARY[DEFAULT]).as_dict()
            if not materials.get(_part_name(obj.name)) and i < len(painted) and painted[i] >= 0.0:
                d = float(painted[i])
                m = {**m, "name": f"塗り{d:.2f}", "tone": d, "shadowTone": min(d + PAINTED_SHADE, 0.9)}
            # (A kit's plant is one model set down many times, its mesh shared by them all and its slots the same on
            # each: its tones go on the mesh. Given object by object, Cycles no longer drew the copies as one mesh:
            # 13 trees of 670 thousand faces took over 14 GB at the next pass and the picture was never made,
            # 2026-12-08; on the mesh, 3.5 GB.)
            slot.link = "DATA" if obj.get("nb_kit_plant") else "OBJECT"
            # A solar panel: dark cells with light joints between them, as a manga draws one (too fine for the pen).
            # Where the model's faces are the cells, the joints go between them on the picture (cell_gaps);
            # where a panel is one face, a grid is laid over it.
            cells = i in (obj.get("nb_cell_slots") or []) and not m["beta"]
            dark = _linear(max(0.0, 1.0 - m[which] - CELL_DARKER))
            grid = cell_grid(obj, bpy.context.scene, i) if cells and not obj.get("nb_cell_faces") else None
            if grid:
                light = _linear(1.0 - CELL_JOINT_TONE)
                slot.material = _cells(f"dev_cells_{obj.name}_{i}_{which}", dark, light, *grid)
            elif cells:
                slot.material = _emission(f"dev_cell_faces_{m['name']}_{which}", dark)
            else:
                slot.material = flat(f"dev_lib_{m['name']}_{which}", m)
    walls = materials.get("walls")
    if walls:
        mat = _emission(f"dev_walls_{which}", grey(walls))
        for obj in built.get("room", []):
            obj.data.materials.clear()
            obj.data.materials.append(mat)
    g = materials.get("ground")
    if g and ground is not None:
        ground.data.materials.clear()
        ground.data.materials.append(_emission(f"dev_ground_{which}", grey(g)))


#: Under a room's lamps a floor (an upward face over FLOOR_SHARE of the picture) is toned at least this step: the
#: walls white, the floor tells the room's ground from them (r9, r20: "the floor the lightest thing in the picture").
ROOM_FLOOR_STEP = 1


def plan_values(
    finished,
    lit_tones,
    shadow,
    where,
    surfaces,
    big_walls,
    ceiling,
    facing_up,
    indoors,
    palette,
    distance,
    keyed,
    upright,
    floor_tone=False,
):
    """The finished densities with each face's value from one table (finish.value_steps): its material's tone lit
    (a pale paint white on a building outdoors), its shade and cast shadow a step over that; a room's walls and
    ceiling as finished (by their turn), its floor at least ROOM_FLOOR_STEP. Then one grey over ONE_TONE_MOST of the
    picture lightened on its lit faces (not a room's floor), farthest first (finish.spread_tones), and each shadow a step over its face lit again
    (finish.shade_after). A face's marks (a joint, a grain: pixels off its face's step) and black stay as finished.
    A room's floor in one grey over most of the picture is the paper beyond the shadows cast on it (finish.floor_edges)."""
    n = len(palette)
    s = np.asarray(palette, dtype=np.float32)
    if n < 3 or not where.any():
        return finished
    now = to_steps(finished, palette).astype(np.int64)
    # (One step to a face; the place's ground, one mesh of lawn, paving and soil, by each pixel's material: `keyed`.)
    marks = where & keyed & (now != surface_mode(now, surfaces, where & keyed))
    base = to_steps(1.0 - lit_tones[..., 0], palette).astype(np.int64)
    base = np.where(keyed, surface_mode(base, surfaces, where & keyed), base)
    shell = np.zeros(where.shape, dtype=bool)
    floor = np.zeros(where.shape, dtype=bool)
    if indoors:
        up = facing_up & where
        if up.any():
            u, c = np.unique(surfaces[up], return_counts=True)
            floor = up & np.isin(surfaces, u[c >= FLOOR_SHARE * float(where.sum())])
        shell = (big_walls | ceiling) & where & ~floor
    shade = shadow & ~shell & ~floor
    # (A pale paint the paper on a building's walls outdoors: not on a room's things, whose pale cloth or wood white
    # left an armchair a hole in the picture, T34.)
    steps = value_steps(base, shade, n, upright & (not indoors))
    steps = np.where(floor & (steps < n - 1), np.maximum(steps, ROOM_FLOOR_STEP), steps)
    # (A room's walls and ceiling as the room's lamps leave them: the wall showing most white, the others a step
    # over, by their turn (r1, r7, r22: "the two walls, facing different ways, both white").)
    planned = where & ~marks & (now < n - 1) & ~shell
    out = finished.copy()
    out[planned] = s[steps[planned]]
    lit_flat = facing_up & ~shadow
    out, _ = spread_tones(out, planned & ~shade & ~floor, lit_flat, distance, palette, faces=surfaces)
    out = shade_after(out, shade & planned, planned, surfaces, surfaces // (SURFACE_BINS + 1) ** 3, palette, paper=not indoors)
    if indoors and floor.any() and not floor_tone:
        out = floor_edges(out, floor & ~shadow & ~marks, where, palette)
    return out


def develop_passes(plan: dict, built: dict, out_dir: Path, samples: int = 16) -> tuple[dict, dict]:
    """The development's pictures, and the check of its light."""
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    out_dir.mkdir(parents=True, exist_ok=True)
    light = plan["develop"]["lighting"]
    touch = plan["develop"].get("touch") or touch_of(None)[0]
    hatch_share = 0.0
    w, h = plan["render"]["sizePx"]
    scene.render.resolution_x, scene.render.resolution_y = w, h
    # Under a place, below its lowest surface: on the same plane as a floor of the place the two would shade each
    # other black (as the grid does, below), and where the place has ground of its own that takes the shadows.
    place = built.get("place") or []
    level = ground_level(place)
    ground = add_light_ground(plan, level)
    for obj in place:
        # A place's ground lying on the ground round it (a lot, a road: flat, at its lowest) casts no shadow: its
        # edge would draw a strip of shade on the light's ground just under it.
        if obj.get("nb_ground") and max((obj.matrix_world @ Vector(c)).z for c in obj.bound_box) <= level + 2 * GROUND_BELOW_PLACE_M:
            obj.visible_shadow = False
            obj["nb_noshadow"] = True
    sun = add_sun(light)
    keep_world = scene.world

    # 線画 (and 遠景) as in the Blockout, without the light's ground.
    # 0. The boundaries (lines.py): each pixel's depth and normal as the finished picture shows them (the light's
    # ground in, the grid on the same plane out), drawn twice as large for a small picture so thin lines stay
    # smooth. A line is as thick as its boundary is deep; far things get none, and are told by their tones.
    setup(plan)
    tone_far()
    ground.pass_index = LIGHT_GROUND_INDEX
    for obj in built.get("room") or []:
        obj.pass_index = ROOM_INDEX
    for obj in [*place, *(built.get("surroundings") or [])]:
        if obj.get("nb_ground") or obj.get("nb_street"):
            obj.pass_index = GROUND_INDEX
    for obj in scene.objects:
        if obj.get("nb_natural") and obj.pass_index == 0:
            obj.pass_index = NATURAL_INDEX
            if obj.type == "MESH":
                # All of it (a trunk's edges, a rock's facets as much as a crown's lumps): no folds, no texture
                # lines. A made part of it (the pot of a potted plant) stays as it is, and keeps its lines.
                slots = list(obj.get("nb_natural_slots") or [])
                if slots and not all(slots):
                    marked = obj.data.attributes.get("freestyle_face")
                    already = [m.value for m in marked.data] if marked else [False] * len(obj.data.polygons)
                    mark_foliage(obj, [was or slots[min(p.material_index, len(slots) - 1)] for was, p in zip(already, obj.data.polygons)])
                else:
                    mark_foliage(obj)
    grid = bpy.data.collections.get(PREFIX + "ground")
    if grid is not None:
        grid.hide_render = True
    # A hairline (a wire between two poles: as thin as a pen's finest line, and solid black) is its own line: it
    # is no boundary to draw a line along on either side, nor has it folds to draw (the 線画 below).
    hairlines = [obj for obj in scene.objects if obj.get("nb_hairline") and not obj.hide_render]
    for obj in hairlines:
        obj.hide_render = True
    by = 2 if w * h < SUPERSAMPLE_UNDER else 1
    scene.render.resolution_percentage = 100 * by
    layer.material_override = _depths()
    depths = _render(out_dir / "_depth.exr", 1, exact=True)
    layer.material_override = _normals()
    normals = _render(out_dir / "_normal.exr", 1, exact=True)[..., :3] * 2.0 - 1.0
    # Which thing each pixel shows: with the normals, each surface (one thing's faces turned one way) gets one tone.
    for obj in place:
        # (Its things, not its ground: a tower's lot seen without the tower does not show the place.)
        obj["nb_in_place"] = 0.0 if obj.get("nb_ground") else 1.0
    layer.material_override = _thing_ids()
    things = _render(out_dir / "_things.exr", 1, exact=True)
    layer.material_override = None
    # How much of the picture shows the place's things (not its ground): a picture that misses it says nothing of where
    # it is, however right its perspective (r1: a tower's panel showed the horizon alone, and passed).
    place_share = float((things[::by, ::by, 1][:h, :w] > 0.5).mean()) if place else None
    things = things[..., 0]
    scene.render.resolution_percentage = 100
    if grid is not None:
        grid.hide_render = False
    seen = depths[..., 3] > 0.5
    backdrop = seen & (np.abs(depths[..., 2] - BACKDROP_INDEX) < 0.5)
    light_ground = seen & (np.abs(depths[..., 2] - LIGHT_GROUND_INDEX) < 0.5)
    lot = (seen & (np.abs(depths[..., 2] - GROUND_INDEX) < 0.5)) | light_ground
    # A natural thing's natural faces (marked above): its made parts are lined as any made thing.
    natural = seen & (np.abs(depths[..., 2] - NATURAL_INDEX) < 0.5) & (depths[..., 1] > 0.5)
    indoor = light.get("setting") == "indoor"
    ink, line_info = boundary_lines(
        depths[..., 0],
        seen,
        normals,
        depths[..., 1] > 0.5,
        plan["render"]["dpi"] / 25.4,
        by,
        flat=backdrop,
        ground=lot,
        natural=natural,
        weight=touch["lineWeight"],
        least=FOREGROUND_MIN_INDOOR_M if light.get("setting") == "indoor" else FOREGROUND_MIN_M,
        fade_power=FADE_POWER_INDOOR if indoor else FADE_POWER,
        room_folds=big_faces(surface_keys(things, normals), seen) if indoor else None,
    )
    # (The plants at the picture's size: no texture stroke of another thing is drawn over them.)
    natural_px = natural[::by, ::by][:h, :w].copy()
    del natural
    # Where the lines thin out with distance the tones take over: a standing thing there (not the ground or a
    # roof's top, not the backdrop) is given at least a light tone, so its shape reads without a line round it.
    standing = seen & ~backdrop & (normals[..., 2] < UP_NORMAL)
    distance = depths[::by, ::by, 0][:h, :w].copy()
    # A standing surface's tones from the distance (the floor where lines thin out, the air's veil) are its mean
    # distance's: one tone to a wall, not a grading cut into curved bands by the steps.
    upright = standing[::by, ::by][:h, :w].copy()
    surfaces = surface_keys(things[::by, ::by][:h, :w], normals[::by, ::by][:h, :w])
    del things
    standing_at = np.where(upright, by_surface(distance, surfaces, upright), distance)
    least_tone = tone_floor(standing_at, upright, line_info["foregroundM"])
    least_tone = np.maximum(least_tone, air_veil(standing_at, upright, line_info["foregroundM"]))
    # The tops in the light (not a crown's lumps, nor the ground: a lawn and a road keep their tones), for the
    # tones below.
    tops = (seen & ~backdrop & ~standing & ~lot & (depths[..., 1] < 0.5))[::by, ::by][:h, :w].copy()
    # The faces turned toward the sun: in shadow, theirs is a cast shadow (影), not their own shade (陰).
    toward = np.asarray((light.get("sun") or {}).get("direction") or (0.0, 0.0, 1.0), dtype=np.float32)
    faces_sun = ((normals @ (toward / max(float(np.linalg.norm(toward)), 1e-6))) > CAST_FACING)[::by, ::by][:h, :w].copy()
    far_band = backdrop[::by, ::by][:h, :w].copy()
    ground_px = lot[::by, ::by][:h, :w].copy()
    light_ground_px = light_ground[::by, ::by][:h, :w].copy()
    # The faces turned down (a leaf cluster's underside).
    faces_down = (normals[..., 2] < LEAF_UNDER)[::by, ::by][:h, :w].copy()
    # A room's ceiling (faces turned down, over the eye), and how the walls turn to the eye (for their shade's steps).
    ceiling = (normals[..., 2] < -UP_NORMAL)[::by, ::by][:h, :w].copy()
    # The tool's room's walls (not its floor: what falls on it is hatched as any near shadow).
    room_walls = (seen & (np.abs(depths[..., 2] - ROOM_INDEX) < 0.5) & (normals[..., 2] < UP_NORMAL))[::by, ::by][:h, :w].copy()
    turn = scene.camera.matrix_world.to_3x3()
    forward = np.array(turn @ Vector((0.0, 0.0, -1.0)), dtype=np.float32)
    rightward = np.array(turn @ Vector((1.0, 0.0, 0.0)), dtype=np.float32)
    small_normals = normals[::by, ::by][:h, :w]
    square_on = (small_normals @ -forward) > WALL_SQUARE
    turned_right = (small_normals @ rightward) > 0.0
    facing_up = small_normals[..., 2] > UP_NORMAL
    del small_normals
    seen_px = seen[::by, ::by][:h, :w].copy()
    del depths, normals, seen, backdrop, lot, light_ground, standing
    # The marks that say what a white ground is made of (a lawn's blades, soil's dots), as far as texture goes.
    marks, mark_info, laid = ground_marks(plan, built, out_dir, distance, line_info["foregroundM"])

    # 線画: the texture lines (marked edges, the ground's grid) by Freestyle, fading with distance, without the
    # light's ground; 遠景: the far band alone, its tones.
    collection("light_ground").hide_render = True
    # The kit's plants (their leaves cut out, a garden's hundreds of thousands of faces) have no texture lines, and
    # Freestyle would hold every face of them: left out of its pass, the strokes they stand in front of are taken
    # out below by their distance (hidden_strokes).
    leafy = [o for o in scene.objects if o.get("nb_kit_plant") and not o.hide_render]
    for obj in leafy:
        obj.hide_render = True
    passes = [p for p in ("線画", "遠景") if p in plan["render"]["passes"]]
    files = render_passes(plan, out_dir, passes=passes, texture_from=line_info["foregroundM"])
    for obj in leafy:
        obj.hide_render = False
    collection("light_ground").hide_render = False
    for obj in hairlines:
        obj.hide_render = False
    # The grid lies on the same plane as the light's ground: the two would shade each other black.
    grid = bpy.data.collections.get(PREFIX + "ground")
    if grid is not None:
        grid.hide_render = True
    scene.render.use_freestyle = False
    for ls in layer.freestyle_settings.linesets:
        ls.show_render = True

    # Indoors under the ceiling's light, a place's ceilings and roofs (all above the eye) let it through: the light
    # stands for the lamps in the room, not a sun over the house.
    # A ceiling is often one mesh with its walls: its faces above the eye are split off to let the light through.
    if light.get("key") == "interior":
        cut = ceiling_cut(scene, plan["camera"].get("positionM", [0, 0, 1.5]))
        for obj in list(built.get("place", [])):
            if obj.get("nb_natural"):
                # A plant is no ceiling: split, its top half lost what marks it natural and leafy, and was drawn
                # leaf by leaf in outline over a shaded lower half (r19 3780: the office's pot plant above the eye).
                continue
            if min((obj.matrix_world @ Vector(c)).z for c in obj.bound_box) > cut:
                above = obj
            else:
                above = split_above(obj, cut)
                if above is None:
                    continue
                built["place"].append(above)
            above.visible_shadow = False
            above["nb_noshadow"] = True

    # 1. 光: white and matte, the sun alone (the sky black), as strong as π so a face square to it is exactly 1.
    # A wide light (a soft shadow) needs more samples, and the denoiser, or its shadow's edge comes out grainy.
    if sun is not None:
        sun.data.energy = math.pi
    soft = sun is not None and sun.data.angle > math.radians(5)
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    except TypeError:
        scene.cycles.use_denoising = False
    dark = bpy.data.worlds.new(PREFIX + "dark")
    dark.use_nodes = True
    dark.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
    scene.world = dark
    scene.cycles.max_bounces = 0
    layer.material_override = _white_matte((light.get("sun") or {}).get("direction") if sun is not None else None)
    lit = _render(out_dir / "光.png", samples * 4 if soft else samples)
    scene.cycles.use_denoising = False
    layer.material_override = None
    alpha = lit[..., 3]
    word = light.get("timeOfDay")
    if sun is not None:
        # The picture is stored for the screen (sRGB): compare with the share as stored.
        shadow = (lit[..., 0] < _srgb(SHADOW_SHARE)) & (alpha > 0.5)
        # A wall lit at a grazing angle sits near the share all over, and its noise would speckle it: each pixel
        # goes with the most of those round it.
        shadow = majority(shadow, 2) & (alpha > 0.5)
    elif word in NO_SUN_ALL_SHADOW:
        shadow = alpha > 0.5
    else:
        shadow = np.zeros_like(alpha, dtype=bool)

    # 2. The tones, lit and in shadow (flat: no light needed).
    scene.world = keep_world
    # (One bounce, off a mirror: a pane of glass gives back the tones of what stands before it.)
    scene.cycles.max_bounces = scene.cycles.glossy_bounces = 1
    _set_materials(built, plan, "tone", ground, line_info["foregroundM"])
    lit_tones = _render(out_dir / "_lit.png", 4)
    _set_materials(built, plan, "shadowTone", ground, line_info["foregroundM"])
    shadow_tones = _render(out_dir / "_shadow.png", 4)
    if light.get("key") == "interior":
        # Under the room's lamps: out of their light, a step over each face's own lit tone (finish.lamp_shade).
        shaded = lamp_shade(1.0 - lit_tones[..., 0], tones_of(touch), touch["tones"] == "screen")
        shadow_tones = lit_tones.copy()
        shadow_tones[..., :3] = (1.0 - shaded)[..., None]
    scene.cycles.max_bounces = 0
    # Which pixels show leaves, and how high in their clump.
    clumps = None
    if any(o.get("nb_leaves") for o in scene.objects):
        layer.material_override = _leaf_clumps()
        clumps = _render(out_dir / "_leaves.exr", 1, exact=True)
        eye = scene.camera.matrix_world.translation
        layer.material_override = _places(eye)
        places = (_render(out_dir / "_places.exr", 1, exact=True)[..., :3].astype(np.float64) - 0.5) * 2.0 * PLACE_RANGE_M
        places += np.array(eye, dtype=np.float64)
    # Where a thing meets another (for its contact's shade outdoors, and for the ベタ where a thing all but closes over
    # a surface, indoors too).
    layer.material_override = _occlusion()
    contact = _render(out_dir / "_contact.exr", CONTACT_SAMPLES, exact=True)
    open_sky = blur(contact[..., 0], CONTACT_BLUR_PX)
    # Covered from above within a desk's height (the floor under a desk: open within CONTACT_M, closed within
    # BETA_REACH_M) counts as closed over for the ベタ; a corner's foot (closed near by its walls) as it was.
    wide = blur(contact[..., 1], CONTACT_BLUR_PX)
    open_wide = np.where((open_sky > COVERED_NEAR) & (wide < COVERED_WIDE), COVERED_AS, open_sky).astype(np.float32)
    contact = contact[..., 0]
    # Which solar cell (a face of the model) each pixel shows: light joints between them.
    cell_ids = None
    if any(o.get("nb_cell_faces") for o in built.get("place", [])):
        layer.material_override = _face_value("nb_cell")
        cell_ids = _render(out_dir / "_cells.exr", 1, exact=True)[..., 0]
    layer.material_override = None

    # A street of the town laid over the place's lawn or soil: a road's tones there, and its white lines.
    if laid is not None:
        street, line = laid
        for tones, which in ((lit_tones, "tone"), (shadow_tones, "shadowTone")):
            road, white_line = (1.0 - getattr(LIBRARY[name], which) for name in ("アスファルト", "白線"))
            tones[street, :3] = (road + (white_line - road) * line[street])[:, None]

    # 3. Put together; at dawn, dusk and night the sky is toned too. (A shadow hatched, look.touch: its tone is
    # the lit one, the hatching over it; leaves keep their shade's tone.)
    toned_shadow = shadow
    if touch["shade"] == "hatch":
        toned_shadow = shadow & ((clumps[..., 3] > 0.5) & (clumps[..., 2] > 0.5) if clumps is not None else False)
    tone = np.where(toned_shadow[..., None], shadow_tones, lit_tones)
    deeper = cast_deeper(light) if sun is not None else 0.0
    if deeper:
        cast = toned_shadow & faces_sun & (tone[..., 3] > 0.5)
        density = 1.0 - tone[cast, :3]
        tone[cast, :3] = 1.0 - np.where(density >= CAST_MOST, density, np.minimum(density + deeper, CAST_MOST))
    leaves = np.zeros(tone.shape[:2], dtype=bool)
    massed = np.zeros(tone.shape[:2], dtype=bool)
    tufted, leaf_info = np.zeros(tone.shape[:2], dtype=bool), None
    leaf_apart = None
    own_leaves = np.zeros(tone.shape[:2], dtype=bool)
    leaf_holes = np.zeros(tone.shape[:2], dtype=bool)
    if clumps is not None:
        leaves = (clumps[..., 3] > 0.5) & (clumps[..., 2] > 0.5) & (tone[..., 3] > 0.5)
        # A kit's plant's leaves (a model's own, cut to their shapes: plants.py) are drawn each as the light finds
        # it, below; the others' (a place's ball of leaves, the tool's crowns) as masses, their small gaps closed.
        own_leaves = leaves if touch.get("leafOwn") else leaves & (clumps[..., 1] > 0.5)
        crowd = leaves & ~own_leaves
        if crowd.any():
            leaf_holes = leaf_gaps(crowd, distance, plan["render"]["dpi"] / 25.4)
            leaf_holes |= leaf_gaps(crowd, distance, plan["render"]["dpi"] / 25.4, close_mm=LEAF_HOLE_MM)
    contact_steps = np.zeros(tone.shape[:2], dtype=np.int64)
    if light.get("setting", "outdoor") == "outdoor":
        # A thing's foot, the wall under the eaves, an inner corner: a step denser (not leaves: they have their
        # own gaps; not the far band), as a band along the line where the two meet (CONTACT_BAND_MM: a soft blot
        # spread over a wall is a render's shading, not a manga's). (A room's corners are all within reach of one
        # another: not indoors.)
        band = near_lines(ink[:h, :w], max(1, round(CONTACT_BAND_MM * plan["render"]["dpi"] / 25.4)))
        for under in CONTACT_UNDER:
            # (Blurred first: the contact pass is sampled, and its edge would come out ragged.)
            close = majority(open_sky < under, 2) & band & (tone[..., 3] > 0.5) & ~far_band & ~leaves
            density = 1.0 - tone[close, :3]
            tone[close, :3] = 1.0 - np.where(density >= CAST_MOST, density, np.minimum(density + CONTACT_DEEPER, CAST_MOST))
            contact_steps += close
    if clumps is not None:
        # Leaves are drawn by their shade, in white, tones and black: the clumps' tops squarest to the sun are left
        # white; the gaps between the clumps are black, wider in the shade than in the light. (Where the sun does
        # not reach between the clumps of the sunny side, the cast shadow's tone above.)
        sunny = sun is not None and float((light.get("sun") or {}).get("strength") or 0.0) > 0.0
        in_light = leaves & ~shadow if sunny else np.zeros_like(leaves)
        # Far off (in foregrounds: LEAF_FAR) the black comes up to the lit leaves' tone, as the air between lifts
        # a far tree's darks and leaves its lights: a tree at the end of a street is not the picture's strongest
        # black and white.
        softer = leaf_softer(distance, line_info["foregroundM"])[..., None]
        black = leaf_black(leaves, in_light, clumps[..., 0], faces_down)
        black |= leaves & (contact < LEAF_CREVICE)
        # (The black on the shade side alone: a crown's sunny side is its light, and black spots all over it read as a
        # camouflage, r20 "black specks of 0.85–3.4 mm spread evenly over the 179 tone", four street panels.)
        if sunny:
            black &= ~in_light
        black = leaf_black_masses(black, plan["render"]["dpi"] / 25.4, leaves=leaves)
        # The leaves told by their shade as masses a pen would draw, indoors (a pot plant under the lamps) and
        # outdoors alike: the side turned to the light the lightest tone, the shade one tone, black only the
        # deepest of the gaps (LEAF_BLACK_MOST), each piece at least LEAF_PIECE_MM square. (r21, four groups of
        # evaluators: the tufts of small leaves over the masses read as "a sandstorm of 10–30 px specks", "a CG
        # texture with black and white holes"; "split the leaves into 3–6 big masses, the shade side one tone".)
        # (Its small holes, where what is behind shows through, are of the crown: its masses run over them, as the
        # light side or the shade as most of the leaves round each hole are; no line behind shows in them.)
        massed = leaves | leaf_holes
        if sunny and light.get("key") != "interior":
            facing = in_light & ~black
        else:
            # (Under the lamps from overhead hardly a leaf passes it: then the leaves lit best, LEAF_LIT_SHARE of
            # them, are its light side. r28 3780: "one flat mass of the 128 tone; light side 230, shade 128".)
            # (The light over the leaves taken round LEAF_LIT_MM first: leaf by leaf it is a scatter of specks that
            # the masses then take back into the shade.)
            bar = _srgb(LEAF_MASS_LIT)
            seen = lit[..., 0]
            if leaves.any():
                r_lit = max(1, round(LEAF_LIT_MM * plan["render"]["dpi"] / 25.4))
                seen = box_sum(np.where(leaves, lit[..., 0], 0.0), r_lit) / np.maximum(box_count(leaves, r_lit), 1)
                bar = min(bar, float(np.quantile(seen[leaves], 1.0 - LEAF_LIT_SHARE)))
            facing = leaves & (seen > bar)
        # (The light side as a pen gives a crown: its top lit, its shade under it, finish.leaf_light.)
        facing = leaf_light(facing, massed, plan["render"]["dpi"] / 25.4)
        r_hole = max(1, round(LEAF_CLOSE_MM * plan["render"]["dpi"] / 25.4))
        facing = facing | (leaf_holes & (box_count(facing, r_hole) * 2 > box_count(leaves, r_hole)))
        masses = leaf_masses(
            facing & ~black,
            black & ~facing,
            massed,
            plan["render"]["dpi"] / 25.4,
            depth=open_sky,
            black_most=LEAF_BLACK_SUNNY if sunny else LEAF_BLACK_MOST,
        )
        if own_leaves.any() and sunny and light.get("key") != "interior":
            # A kit's plant in the sun: its leaves as the light finds them, tuft by tuft, in three values (the
            # lightest tone, the shade's tone, black: finish.leaf_each), no masses drawn over its crown and no gap
            # of it closed, so that a tree's trunk and boughs show between its leaves.
            # (2026-12-08, three readers each time, pairs differing in one point. Under the masses a real tree read
            # as "a grey cloud with white holes", a little worse than the shrub it replaced, all three. Leaf by leaf
            # with the shade black, as a tree, all three, and the amount of redrawing changed. With the black kept
            # to the crown's depths (under half of the sky open: a sixth of the leaves), "grains that do not part
            # from the ground", worse than the shrub, all three: the black is what tells the crown. With the trees
            # alone leaf by leaf and the bushes still masses, "white lumps with neither line nor tone" where the
            # bushes are, a little worse than all of them leaf by leaf, all three.)
            # (Then, the same day: black where leaf_black and the crevices told it was nearly all of the shade on a
            # model's small leaves, a crown in two values; in three by the light gathered, finish.LEAF_EACH_LIT.)
            masses = leaf_each(masses, own_leaves, lit[..., 0], plan["render"]["dpi"] / 25.4)
            leaf_apart = own_leaves
        near_face = grow(clear_of(masses.shape, plan["develop"].get("clear")), round(FACE_CLEAR_MM * plan["render"]["dpi"] / 25.4))
        masses[massed & near_face & (masses == 2)] = 1
        tone[leaf_holes, 3] = 1.0
        tufted = leaf_holes
        lit_tone = LEAF_ROOM_LIT_TONE if light.get("key") == "interior" else LEAF_MASS_LIT_TONE
        tone[massed, :3] = np.where(
            masses[massed] == 0,
            1.0 - lit_tone,
            np.where(masses[massed] == 2, softer[massed, 0], 1.0 - LEAF_MASS_TONE),
        )[:, None]
        leaf_info = {"massed": round(float(massed.mean()), 4)}
    if sun is not None:
        tone[..., :3] = top_lighter(tone[..., :3], tops & ~shadow & (tone[..., 3] > 0.5))
    big_walls = np.zeros(tone.shape[:2], dtype=bool)
    if light.get("key") == "interior":
        # A room's ceiling out of the lamps' light is a step over its lit tone (CEILING_STEP), not the walls' shade:
        # the biggest face of a room is no grey lid over it.
        shown = tone[..., 3] > 0.5
        over = ceiling & toned_shadow & shown
        tone[over, :3] = np.maximum(tone[over, :3], np.maximum(lit_tones[over, :3] - CEILING_STEP, 0.0))
        # Its walls in the lamps' shade, by how they turn to the eye (WALL_SHADE): the wall square on is a third of
        # its shade, one turned to the right two thirds, one turned to the left all of it. A room whose walls are one
        # grey reads as no room (r1: "the ceiling and the two walls the same grey: no telling which way they face").
        walls = upright & toned_shadow & ~ceiling & ~massed & shown
        share = np.where(square_on, WALL_SHADE[0], np.where(turned_right, WALL_SHADE[1], WALL_SHADE[2]))[..., None]
        tone[walls, :3] = (lit_tones[..., :3] + (tone[..., :3] - lit_tones[..., :3]) * share)[walls]
        if touch["tones"] == "screen":
            # With a few screen tones the thirds would fall on one tone: the walls take their lit tone square on, the
            # next one and two tones over it turned (at most the densest grey). (r7: from 1, 2 and 3 tones over,
            # a room's white walls, its wooden shelves and its pots came out one 30 % sheet; square on, a white
            # wall is white.)
            palette = tones_of(touch)
            greys = len(palette) - 2
            lit_step = to_steps(1.0 - lit_tones[..., 0], palette).astype(np.int64)
            turn = np.where(square_on, 0, np.where(turned_right, 1, 2))
            step = np.minimum(lit_step + turn, greys)
            tone[walls, :3] = (1.0 - np.asarray(palette, dtype=np.float32)[step])[walls][:, None]
        # The room's own walls (an upright face over ROOM_WALL_SHARE of the picture) keep their lit tone, turned or
        # not: the tones go to the floor and the things in the room, which they tell apart. (r20 and r21: "the
        # walls all in dots and the floor white", "one light dot over 30–58% of the picture, walls, floor, the
        # sofa's cloth and the wooden shelf alike: walls white, dots where a material or a face's turn is".)
        # A light wall (its lit tone no denser than ROOM_WALL_WHITE: a pale paint, the lightest screen) is white.
        faces = upright & ~ceiling & ~massed & shown
        u, c = np.unique(surfaces[faces], return_counts=True)
        big_walls = faces & np.isin(surfaces, u[c > ROOM_WALL_SHARE * faces.size])
        pale = big_walls & (1.0 - lit_tones[..., 0] <= ROOM_WALL_WHITE)
        tone[big_walls, :3] = lit_tones[big_walls, :3]
        # (Only the walls turned one way, the way that shows the most pale wall: the others take the lightest tone,
        # so two walls meeting in a corner are told apart by more than the corner's line: r22 "the two walls,
        # facing different ways, both 0 % white", three rooms. The most of it, not the squarest: a room seen from
        # under its walls (r23, panel 3777) had its biggest wall, 76 % of the picture, turned left; at the lightest
        # tone it went over the room's tone budget, which whitened the furniture and left the picture 97 % paper.)
        ways = (square_on, turned_right & ~square_on, ~square_on & ~turned_right)
        whitest = max(ways, key=lambda way: int((pale & way).sum()))
        tone[pale & whitest, :3] = 1.0
        turned = pale & ~whitest
        tone[turned, :3] = np.minimum(tone[turned, :3], 1.0 - ROOM_WALL_TURNED)
        # (Nor the floor of tone that a standing face far off takes for the lines that thin out there: a room's
        # far wall is told by its corners' lines, not a 10 % sheet.)
        least_tone = np.where(big_walls, 0.0, least_tone)
    # The air between the eye and a far thing.
    thin = np.where(far_band, 0.0, air(standing_at, line_info["foregroundM"]))
    tone[..., :3] = 1.0 - (1.0 - tone[..., :3]) * (1.0 - thin[..., None])
    tone[..., :3] = np.minimum(tone[..., :3], (1.0 - least_tone)[..., None])
    if cell_ids is not None:
        gaps = cell_gaps(cell_ids, CELL_MIN_PX)
        # A joint as wide as a fine pen's line, kept inside the panel.
        r = max(0, round(inner_px(plan["render"]["dpi"]) / 2 - 1))
        if r:
            gaps = grow(gaps, r) & (cell_ids > 0.05)
        tone[gaps, :3] = 1.0 - CELL_JOINT_TONE
    sky = SKY_TONES.get(word)
    if sky:
        g = 1.0 - sky
        empty = tone[..., 3] < 1.0
        back = np.zeros_like(tone)
        back[...] = (g, g, g, 1.0)
        tone[empty] = _over(tone[empty][None], back[empty][None])[0]
    # The tones in steps, as screen tones (finish.py): clean masses with clean edges, the marks drawn on purpose kept
    # (not a far crown's leaves: specks of a pixel there; its masses alone).
    camera = plan["camera"]
    metres_per_px = distance * camera.get("sensorMm", 36.0) / (camera["lensMm"] * max(plan["render"]["sizePx"]))
    far_leaves = leaves & (metres_per_px > LEAF_MARK_M_PER_PX)
    keep_marks = ~far_leaves & ~massed
    if far_leaves.any():
        # A far crown: its clumps as soft masses of light and shade (not a mosaic of leaves), and lighter than the
        # near things (the air between).
        dens = 1.0 - tone[..., 0]
        weight = blur(far_leaves.astype(np.float32), LEAF_MASS_PX)
        masses = blur(np.where(far_leaves, dens, 0.0), LEAF_MASS_PX) / np.maximum(weight, 1e-3)
        tone[far_leaves, :3] = (1.0 - masses[far_leaves] * LEAF_FAR_LIGHTER)[:, None]
    tone_keys = None
    if touch["tones"] == "screen":
        # A few screen tones: each face one tone (its shade, a cast shadow, a contact's band, a street, a joint apart),
        # not a render's texture snapped into a camouflage of 10 % and 30 % (r3's check: a wall's grain and a pane's
        # reflections came out mottled). Leaves, tufts and the far band keep their own masses.
        tone_keys = surfaces * 16 + toned_shadow * 8 + np.minimum(contact_steps, 3) * 2
        if laid is not None:
            tone_keys += laid[0]
        # (Nor the place's ground: one mesh of lawn, paving and soil, told apart by their materials' tones.)
        tone_keys[leaves | tufted | massed | far_band | ground_px] = -1
        if cell_ids is not None:
            tone_keys[gaps] = -1
    finished, finish_info = finish_tones(1.0 - tone[..., 0], tone[..., 3] > 0.5, keep_marks, tones_of(touch), tone_keys, apart=leaf_apart)
    if tone_keys is not None and sun is not None:
        # Each shadow a screen tone over its surface lit, a shadow on white paper the lightest grey.
        # (Not a room's own walls: in the lamps' shade all over, a wall would be all the lightest grey again.)
        apart = (tone[..., 3] > 0.5) & ~leaves & ~tufted & ~massed & ~far_band & ~big_walls
        # (The shadow in masses a millimetre across at least: a wall lit at a grazing angle flickers in and out of it.)
        least = round((plan["render"]["dpi"] / 25.4 * SHADOW_LEAST_MM) ** 2)
        massed_shadow = toned_shadow & ~fragments(toned_shadow, least)
        massed_shadow |= ~toned_shadow & fragments(~toned_shadow, least)
        lightened = finish_info.get("lightened", 0)
        finished = shadow_apart(finished, massed_shadow, 1.0 - lit_tones[..., 0], apart, tones_of(touch), lightened)
    if tone_keys is not None:
        # One grey over most of the picture (a grey sheet): its sunlit floors and grounds white, then its far part a
        # step lighter.
        spread_where = (tone[..., 3] > 0.5) & ~leaves & ~tufted & ~massed & ~far_band
        lit_flat = ~upright & ~toned_shadow
        finished, finish_info["oneToneShare"] = spread_tones(finished, spread_where, lit_flat, distance, tones_of(touch), faces=surfaces)
        finish_info["oneToneShare"] = round(finish_info["oneToneShare"], 3)
        if light.get("key") == "interior":
            # A room's walls and ceiling greys on a third of it at most: its middle distance the paper
            # (finish.tone_budget). Its near things are those nearer than half its foreground (its whole near band,
            # two foregrounds, is all of a room 6–12 m deep: T17, nothing lightened). Its floor is not among them: the
            # critics ask for the floor toned and the middle walls white (r20: "the floor's white squares 25 %, the
            # walls all dots"). (Outdoors the air does it, and the critics asked for more tone there, not less: r19,
            # a house's walls white on 59 %.)
            budget_faces = np.where((upright | ceiling) & ~leaves & ~tufted & ~massed & ~far_band, surfaces, -1)
            near_m = ROOM_NEAR_SHARE * line_info["foregroundM"]
            finished, share = tone_budget(finished, tone[..., 3] > 0.5, standing_at, budget_faces, near_m, tones_of(touch))
            finish_info["toneShare"] = round(share, 3)
            # (Its floor not white under walls toned: finish.room_floor; after the walls are lightened, so the
            # lightest tone left to it.)
            floor_where = facing_up & ~leaves & ~tufted & ~massed
            finished = room_floor(finished, floor_where, surfaces, tone[..., 3] > 0.5, tones_of(touch))
    if tone_keys is not None:
        finished = plan_values(
            finished,
            lit_tones,
            massed_shadow if sun is not None else np.zeros(surfaces.shape, dtype=bool),
            (tone[..., 3] > 0.5) & ~leaves & ~tufted & ~massed & ~far_band,
            surfaces,
            big_walls,
            ceiling,
            facing_up,
            light.get("key") == "interior",
            tones_of(touch),
            distance,
            tone_keys >= 0,
            upright,
            floor_tone=touch.get("floorTone", False),
        )
    tone[..., :3] = (1.0 - finished)[..., None]
    if indoor and word not in NO_DAYLIGHT:
        # What a window with no pane shows of the outside (nothing, or the light's own ground below, not a place's
        # terrace or street): glass by day, the daylight's white with its slanting streaks in a light screen tone.
        view = (~seen_px | light_ground_px) & ~far_band
        # (Not over the rough's heads and balloons: WINDOW_CLEAR_MM.)
        streaks = window_streaks(view, plan["render"]["dpi"] / 25.4) & ~grow(
            clear_of(view.shape, plan["develop"].get("clear")), round(WINDOW_CLEAR_MM * plan["render"]["dpi"] / 25.4)
        )
        palette = np.asarray(tones_of(touch), dtype=np.float32)
        tone[view, :3] = 1.0
        tone[view, 3] = 1.0
        tone[streaks, :3] = 1.0 - palette[to_steps(np.array([GLASS_INDOOR_STREAK], dtype=np.float32), palette)[0]]
        line_info["windowViewShare"] = round(float(view.mean()), 4)
    if tone_keys is not None and contact_steps.any():
        # A foot's contact band is the next screen tone over its face's (CONTACT_DEEPER would fall on the same one).
        palette = tones_of(touch)
        band = (contact_steps > 0) & (tone[..., 3] > 0.5) & ~massed & ~far_band
        step = np.minimum(to_steps(finished[band], palette).astype(np.int64) + 1, len(palette) - 2)
        tone[band, :3] = (1.0 - np.asarray(palette, dtype=np.float32)[step])[:, None]
    # ベタ where a thing all but closes over a surface in its shade (under a sofa, inside a shelf): the picture's black.
    beta_where = toned_shadow & ~leaves & ~tufted & ~far_band & (tone[..., 3] > 0.5)
    beta, finish_info["betaUnder"] = picture_beta(
        open_wide, surfaces, upright, beta_where, plan["render"]["dpi"] / 25.4, faces=light.get("key") == "interior"
    )
    if indoor:
        # In a room, no ベタ on a floor or a top: the standing faces' alone (inside a shelf, a recess, a thing's dark
        # side). Under a desk and a sofa it came out as a level black bar, "a vent or a stand: a shadow or a thing,
        # not to be told" (r40, three readers); without it, the shade's tone and its hatching there, three readers of
        # three in an office and three of three in a living room chose it (2026-12-08; "the sofa's feet and the gap
        # under it show", and two of them: "it stands a little less firmly on the floor").
        # (r7 asked for black under the desks to hold the page: the standing faces' and the darkest faces' still do.)
        beta &= upright
    clear = clear_of(beta.shape, plan["develop"].get("clear"))
    # (Whole surfaces, not the boxes: finish.whole_clear.)
    beta &= ~whole_clear(clear, surfaces, beta)
    # (A thing's own black there too: a screen tone, finish.lighten_clear.)
    own = (tone[..., 3] > 0.5) & ~leaves & ~far_band
    own_black = own & (tone[..., 0] <= 0.02)
    lightened_black = whole_clear(clear, surfaces, own_black)
    if light.get("key") == "interior":
        # (In a room its lit faces too: finish.lit_black.)
        lightened_black |= lit_black(own_black, toned_shadow, surfaces)
    tone[..., :3] = (1.0 - lighten_clear(1.0 - tone[..., 0], lightened_black, own))[..., None]
    tone[beta, :3] = 0.0
    finish_info["betaShare"] = round(float(beta.mean()), 4)
    files["トーン"] = _save(out_dir / "トーン.png", tone)
    shade = np.zeros((h, w, 4), dtype=np.float32)
    # The 影 layer is where the light does not reach on the place's own things: never the sky or the far band (r2:
    # "the band of sky and far trees 99.6 % in shadow: a shade with no sun in it"), nor where the finish leaves it
    # white (r9: a room's wall square on, white under its lamps, was 影 on half of it: 48–55 % of the shadow blocks of
    # two panels with no ink in the finish; the layer says what the finish draws as shade).
    # (A touch that hatches its shadows alone leaves them white under the hatching: all of them, then.)
    inked = tone[..., 0] < 1.0 - 1e-3 if touch["shade"] != "hatch" else True
    shade[shadow & ~far_band & inked] = SHADOW_RGBA
    files["影"] = _save(out_dir / "影.png", shade)
    white = np.ones((h, w, 4), dtype=np.float32)
    lines = _load(files["線画"]) if "線画" in files else np.zeros((h, w, 4), dtype=np.float32)
    dpi = plan["render"]["dpi"]
    reach = max(2, round(line_px(dpi) * 1.2))
    if "線画" in files:
        # The lines Freestyle drew through a nearer surface out (their colour is their distance), then all black.
        hidden = hidden_strokes(
            lines, distance, _ray_cosines(scene, w, h), seen_px, natural_px, max(1, round(NATURAL_MASS_MM * dpi / 25.4 / 2))
        )
        line_info["hiddenShare"] = round(float(hidden.mean()), 5)
        lines[hidden, 3] = 0.0
        lines[..., :3] = 0.0
        lines[..., 3] *= texture_reach(distance, line_info["foregroundM"])
        # …and a floor's, the ground's, no farther than where they close up into a net (joints_end).
        crowd, kept = joints_end(lines[..., 3] >= LINE_SOLID, distance, alpha > 0.5, facing_up, indoor)
        line_info["texturesCrowdedM"] = round(crowd, 2) if math.isfinite(crowd) else None
        if indoor:
            line_info["jointsToWall"] = True
        lines[..., 3] *= kept
        black = np.zeros((h, w, 4), dtype=np.float32)
        black[..., 3] = ink[:h, :w] if marks is None else np.maximum(ink[:h, :w], marks)
        # No line through a tuft of leaves (where it reaches over what stands behind its crown), nor in a crown
        # itself: a plant is drawn by its shade, not its outline (the author, 2026-11-27; r28 3807 "tens of broken
        # streaks of 30–200 px in the leaves"). (Inside its edge by a line's width: a nearer thing's outline there
        # keeps its width.)
        lines[tufted, 3] = 0.0
        if massed.any():
            inner = erode(massed, max(1, round(line_px(dpi))))
            lines[inner, 3] = 0.0
            black[inner, 3] = 0.0
        tuft_clear = grow(tufted, LEAF_CLEAR_PX) if tufted.any() else tufted
        black[tuft_clear, 3] = 0.0
        # …nor the short ends left of a line a nearer thing took (CUT_PIECE_MM): no dashes round a crown, nor in it.
        piece = round(CUT_PIECE_MM * dpi / 25.4 * max(2.0, line_px(dpi) / 2))
        # (Round a crown too, as far: its leaves are cut from cards, and a line Freestyle took behind a card's
        # clear corner ends there in dashes, r27 3796.)
        round_crown = grow(massed, round(CUT_PIECE_MM * dpi / 25.4)) if massed.any() else massed
        for layer, cut in ((lines, hidden | tufted | round_crown), (black, tuft_clear | round_crown)):
            if cut.any():
                # (Each piece with its soft edge: what is left of it would come out solid in specks.)
                left = cut_pieces(layer[..., 3] > 0.0, cut, piece)
                layer[left, 3] = 0.0
                line_info["cutPieces"] = line_info.get("cutPieces", 0) + int(left.sum())
        if touch.get("naturalOutline") and own_leaves.any():
            # (A trial, touch.TRIALS: the crowns of a model's own leaves with the finest line just inside their
            # edge, finish.leaf_outline; not in the far band. The others' leaves, drawn as masses, get none: the
            # line round a mass ran round the lawn's edge too, in chamfered straights.)
            edge = leaf_outline(own_leaves, dpi / 25.4, max(1, round(line_px(dpi)))) & ~far_band
            black[edge, 3] = 1.0
            line_info["naturalOutlineShare"] = round(float(edge.mean()), 5)
        if touch["shade"] in ("hatch", "both"):
            # The shadows hatched in the finest pen (not leaves: told by their shade's tone; not the far band; not a
            # ベタ, where a stroke would come out white), ending where the texture lines end.
            where = shadow & ~massed & ~far_band & (tone[..., 3] > 0.5) & (tone[..., 0] >= BETA_SHOWN * 2)
            if touch["shade"] == "both":
                # Over a tone, the hatching is for the shadows things cast (on a floor, a ground, a top, a wall
                # facing the light): a face turned from the light, a ceiling, a room's walls keep their tone alone
                # (2026-12-02: a ceiling hatched all over drowned the room; a low table seen from above was hatched
                # on every side).
                where &= ~ceiling & ~room_walls
                if sun is not None:
                    where &= faces_sun
            # (In masses a millimetre across at least: r9 "V-shaped broken hatching at a box's corners", a cast
            # shadow's sliver on a face hatched into a few short strokes.)
            where &= ~fragments(where, round((dpi / 25.4 * SHADOW_LEAST_MM) ** 2))
            slant = (
                touch["hatchDeg"]
                if touch.get("hatchGiven", True)
                else (shadow_slant(light, (plan.get("targets") or {}).get("vanishingPx")) or touch["hatchDeg"])
            )
            # (Clear of the finished picture's dots: touch.hatch_over_dots.)
            dots_lpi = (
                touch.get("dotsLpi") if touch["tones"] == "screen" and touch.get("dotsLpi") and dpi / touch["dotsLpi"] >= DOT_CELL_PX else 0
            )
            slant, pitch = hatch_over_dots(
                slant, touch["hatchMm"], dpi, dots_lpi, touch.get("hatchGiven", True), touch.get("hatchMmGiven", True)
            )
            line_info["hatchDeg"] = round(slant, 1)
            line_info["hatchMm"] = round(pitch, 2)
            hatch = hatching((h, w), dpi / 25.4, slant, pitch)
            camera = scene.camera.data
            most = hatch_most(camera.lens / camera.sensor_width * max(w, h), pitch * dpi / 25.4)
            line_info["hatchMostM"] = round(most, 2)
            hatch *= where * hatch_reach(distance, line_info["foregroundM"], touch["shade"], line_info.get("nearestM"), most)
            black[..., 3] = np.maximum(black[..., 3], hatch)
            hatch_share = float((hatch > 0.5).mean())
        lines = _over(black, lines)
        # A pen's line is black or nothing (r2: "38–51 % of the lines' pixels lighter than 50 % grey: a line breaks up
        # when the page is printed or turned to two values").
        lines[..., 3] = (lines[..., 3] >= LINE_SOLID).astype(np.float32)
        _save(files["線画"], lines)
    shown_tone = tone
    if touch["tones"] == "screen" and touch.get("dotsLpi") and dpi / touch["dotsLpi"] >= DOT_CELL_PX:
        # The finished picture's greys as a screen tone's dots (the tone layer stays grey, for CSP's own tone).
        shown_tone = tone.copy()
        dens = 1.0 - tone[..., 0]
        grey = (tone[..., 3] > 0.5) & (dens > DOT_FROM) & (dens < 1.0 - DOT_FROM)
        dots = screen_dots(dens, dpi, touch["dotsLpi"])
        shown_tone[grey, :3] = (1.0 - dots[grey])[:, None]
    finished_picture = _over(white_on_beta(lines, tone, reach), _over(shown_tone, white))
    files["完成"] = _save(out_dir / "完成.png", finished_picture)
    # How much of the picture is drawn (not white): a picture of a few lines says nothing of where it is.
    # (Counted on the flat greys: a 10 % tone's dots leave 90 % of its area white, and it is drawn all the same.)
    flat_picture = finished_picture if shown_tone is tone else _over(white_on_beta(lines, tone, reach), _over(tone, white))
    drawn_share = float((flat_picture[..., 0] < DRAWN_UNDER).mean())
    check = shadow_check(plan, built, shadow, lit, sun)
    check["lines"] = line_info
    check["tones"] = finish_info
    check["touch"] = {k: touch[k] for k in ("lines", "tones", "toneStep", "shade", "hatchDeg", "hatchMm", "dotsLpi")} | {
        "hatchShare": round(hatch_share, 4)
    }
    check["drawnShare"] = round(drawn_share, 4)
    if place_share is not None:
        check["placeShare"] = round(place_share, 4)
    if mark_info:
        check["groundMarks"] = mark_info
    if leaf_info:
        check["leafMasses"] = leaf_info
    # The kit's plants set down for the place's own, and those made many times their size (plants.BLOWN_UP: a
    # shrub for a tall tree; told in numbers before anyone looks at the picture).
    from ..plants import told

    kit_plants = told([d for c in bpy.data.collections for d in json.loads(c.get("nb_kit_plants") or "[]")])
    if kit_plants:
        check["kitPlants"] = kit_plants
    if not os.environ.get(KEEP_ENV):
        for name in (
            "_lit.png",
            "_shadow.png",
            "_depth.exr",
            "_normal.exr",
            "_things.exr",
            "_cells.exr",
            "_leaves.exr",
            "_places.exr",
            "_contact.exr",
        ):
            (out_dir / name).unlink(missing_ok=True)
    if grid is not None:
        grid.hide_render = False
    return files, check


def ceiling_cut(scene, camera_at) -> float:
    """The height over which a room's faces count as its ceiling: the floor under the camera + CEILING_OVER_FLOOR."""
    # The lowest surface under the camera (a camera on a loft or the stairs over a double-height room looks down past
    # the loft's floor; under a place with no floor of its own, the light's ground).
    depsgraph = bpy.context.evaluated_depsgraph_get()
    start, down = Vector(camera_at), Vector((0, 0, -1))
    place_floor = any_floor = None
    for _ in range(32):
        hit, location, _n, _i, obj, _m = scene.ray_cast(depsgraph, start, down, distance=50.0)
        if not hit:
            break
        any_floor = location.z
        # (A surface facing up, of the place: the tool's own ground for the light lies below the place's lowest
        # surface, and a cut over that would take the room's floor for its ceiling; an underside is no floor.)
        if not obj.name.startswith(PREFIX) and _n.z > 0.7:
            place_floor = location.z
        start = location + down * 1e-3
    floor = place_floor if place_floor is not None else any_floor
    return (floor if floor is not None else 0.0) + CEILING_OVER_FLOOR


def split_above(obj, z: float):
    """The faces of a mesh lying wholly above height `z` (in the world), moved to an object of their own (same
    materials, same place's materials); None when there are none or the mesh is all above."""
    import bmesh

    mw = obj.matrix_world
    mesh = obj.data
    above = [p.index for p in mesh.polygons if all((mw @ mesh.vertices[v].co).z > z for v in p.vertices)]
    if not above or len(above) == len(mesh.polygons):
        return None
    if mesh.users > 1:
        obj.data = mesh = mesh.copy()
    top = mesh.copy()
    keep = set(above)
    for target, wanted in ((mesh, lambda i: i not in keep), (top, lambda i: i in keep)):
        bm = bmesh.new()
        bm.from_mesh(target)
        bm.faces.ensure_lookup_table()
        gone = [f for f in bm.faces if not wanted(f.index)]
        bmesh.ops.delete(bm, geom=gone, context="FACES")
        bm.to_mesh(target)
        bm.free()
    piece = bpy.data.objects.new(obj.name + "_above", top)
    piece.matrix_world = mw.copy()
    for k in ("nb_place_materials", "nb_foliage", "nb_cell_slots", "nb_cell_faces"):
        if k in obj:
            piece[k] = obj[k]
    for coll in obj.users_collection:
        coll.objects.link(piece)
    return piece


def _face_value(name: str):
    """A material showing a face attribute's value (to be read back exactly)."""
    mat = bpy.data.materials.get(PREFIX + "face_" + name) or bpy.data.materials.new(PREFIX + "face_" + name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    attr = nodes.new("ShaderNodeAttribute")
    attr.attribute_type = "GEOMETRY"
    attr.attribute_name = name
    emit = nodes.new("ShaderNodeEmission")
    links.new(attr.outputs["Fac"], emit.inputs["Strength"])
    emit.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def cell_gaps(ids: np.ndarray, min_px: float) -> np.ndarray:
    """The pixels between two cells (two faces with different ids, both cells: a panel's edge against the roof is
    its outline, drawn by the pen); none if the cells show smaller than `min_px` on average (they would be a blur)."""
    cell = ids > 0.05
    h, w = ids.shape
    gap = np.zeros((h, w), dtype=bool)
    for dy, dx in ((0, 1), (1, 0)):
        a = (slice(0, h - dy), slice(0, w - dx))
        b = (slice(dy, h), slice(dx, w))
        differ = cell[a] & cell[b] & (np.abs(ids[a] - ids[b]) > 1e-4)
        gap[a] |= differ
    n = len(np.unique(np.round(ids[cell], 4)))
    if n == 0 or math.sqrt(cell.sum() / n) < min_px:
        return np.zeros((h, w), dtype=bool)
    return gap


#: Under this many pixels the boundaries are drawn from passes twice as large (a 150 dpi panel's thin lines).
SUPERSAMPLE_UNDER = 4_000_000
#: The far band's tones: flat, lighter with distance (the air between), from the first density at the first
#: distance (m) to the second at the second. Far things have no lines: their shapes are told by these.
FAR_TONES = ((100.0, 0.26), (6000.0, 0.1))
#: A far thing thins toward its foot, where the haze lies: to this share of its tone at the ground, its whole
#: tone from this share of its distance up (m of height for each m off). (An evaluator who knew nothing of the
#: picture: "the mountains are one flat sheet". Tried and left out, r22: its slopes wooded in patches of a noise,
#: "a camouflage pattern": mountains are told apart by standing one behind another (far.py), each thinning to
#: its foot, not by marks on them.)
FAR_FOOT = 0.25
FAR_FOOT_UP = 0.1


def _leaf_clumps():
    """A material showing, on a leaf's face (nb_leaf), how high it stands in its clump (1 at the clump's middle,
    less toward the gaps between clumps: the same pattern as the light pass's bump), whether its object is a kit's plant
    (leaves of a model's own), and that it is a leaf; black elsewhere. To be read back exactly."""
    mat = bpy.data.materials.get(PREFIX + "leaf_clumps") or bpy.data.materials.new(PREFIX + "leaf_clumps")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    height, leaf, _ = _clump_height(nodes, links)
    rgb = nodes.new("ShaderNodeCombineXYZ")
    links.new(height, rgb.inputs[0])
    # (Whether its object is a kit's plant, its leaves a model's own: the object's nb_own_leaves, blender/plants.py.)
    own = nodes.new("ShaderNodeAttribute")
    own.attribute_type = "OBJECT"
    own.attribute_name = "nb_own_leaves"
    links.new(own.outputs["Fac"], rgb.inputs[1])
    links.new(leaf, rgb.inputs[2])
    emit = nodes.new("ShaderNodeEmission")
    links.new(rgb.outputs[0], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def _depths():
    """A material showing each surface's depth from the camera (m), whether its face is marked soft
    (freestyle_face: a crown's lumps, a louvre's slats) and its object's number (BACKDROP_INDEX, GROUND_INDEX,
    else 0); to be read back exactly."""
    mat = bpy.data.materials.get(PREFIX + "depths") or bpy.data.materials.new(PREFIX + "depths")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    cam = nodes.new("ShaderNodeCameraData")
    marked = nodes.new("ShaderNodeAttribute")
    marked.attribute_type = "GEOMETRY"
    marked.attribute_name = "freestyle_face"
    rgb = nodes.new("ShaderNodeCombineXYZ")
    links.new(cam.outputs["View Z Depth"], rgb.inputs[0])
    links.new(marked.outputs["Fac"], rgb.inputs[1])
    info = nodes.new("ShaderNodeObjectInfo")
    links.new(info.outputs["Object Index"], rgb.inputs[2])
    emit = nodes.new("ShaderNodeEmission")
    links.new(rgb.outputs[0], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


#: The ground-spot pass shows where a surface lies from the camera, within this (m), as 0–1.
SPOT_RANGE_M = 4096.0


def _ground_spots(camera_at):
    """A material showing where each surface lies on the place (x and y from the camera, as ½ + ½ · offset /
    SPOT_RANGE_M) and what ground its face is (the face attribute nb_ground_kind; 0: none); to be read back
    exactly."""
    mat = bpy.data.materials.get(PREFIX + "ground_spots") or bpy.data.materials.new(PREFIX + "ground_spots")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    geo = nodes.new("ShaderNodeNewGeometry")
    moved = nodes.new("ShaderNodeVectorMath")
    moved.operation = "SUBTRACT"
    moved.inputs[1].default_value = tuple(camera_at)
    links.new(geo.outputs["Position"], moved.inputs[0])
    half = nodes.new("ShaderNodeVectorMath")
    half.operation = "MULTIPLY_ADD"
    half.inputs[1].default_value = (0.5 / SPOT_RANGE_M,) * 3
    half.inputs[2].default_value = (0.5, 0.5, 0.5)
    links.new(moved.outputs["Vector"], half.inputs[0])
    split = nodes.new("ShaderNodeSeparateXYZ")
    links.new(half.outputs["Vector"], split.inputs[0])
    kind = nodes.new("ShaderNodeAttribute")
    kind.attribute_type = "GEOMETRY"
    kind.attribute_name = "nb_ground_kind"
    rgb = nodes.new("ShaderNodeCombineXYZ")
    links.new(split.outputs["X"], rgb.inputs[0])
    links.new(split.outputs["Y"], rgb.inputs[1])
    links.new(kind.outputs["Fac"], rgb.inputs[2])
    emit = nodes.new("ShaderNodeEmission")
    links.new(rgb.outputs[0], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def ground_marks(plan: dict, built: dict, out_dir: Path, distance: np.ndarray, foreground: float):
    """The marks on the place's lawns and soil (groundmarks.py) as ink, their numbers, and where a street of the
    town is laid over such ground (the pixels, and how much of each a white line covers: the town's streets carry
    on over the place's land, which may be a lawn all over); (None, {}, None) where the place has no such ground."""
    if not any(o.get("nb_ground_kinds") and set(o["nb_ground_kinds"]) & set(KIND_CODES) for o in built.get("place") or []):
        return None, {}, None
    scene = bpy.context.scene
    at = scene.camera.matrix_world.translation
    bpy.context.view_layer.material_override = _ground_spots(at)
    spot = _render(out_dir / "_spots.exr", 1, exact=True)
    bpy.context.view_layer.material_override = None
    x = (spot[..., 0].astype(np.float64) - 0.5) * 2.0 * SPOT_RANGE_M + at.x
    y = (spot[..., 1].astype(np.float64) - 0.5) * 2.0 * SPOT_RANGE_M + at.y
    kind = np.where(spot[..., 3] > 0.5, spot[..., 2], 0.0)
    streets = (plan.get("surroundings") or {}).get("streets") or []
    street, line = laid_streets(kind, x, y, streets, street_lines(streets))
    px_per_mm = plan["render"]["dpi"] / 25.4
    # The nearest of them only (groundmarks.MARKS_MOST): the lawn beyond is its tone.
    marks = nearest_marks(mark_spots(kind, x, y, distance, px_per_mm, TEXTURE_REACH * foreground, street, near=foreground))
    if not os.environ.get(KEEP_ENV):
        (out_dir / "_spots.exr").unlink(missing_ok=True)
    on = (kind > 0.05) & ~street
    ink = draw_marks(marks, on, px_per_mm, W_MIN_MM)
    return ink, mark_counts(marks), ((street, line) if street.any() else None)


def _normals():
    """A material showing each surface's normal (x, y, z as 0–1: ½ + ½ n), flat."""
    mat = bpy.data.materials.get(PREFIX + "normals") or bpy.data.materials.new(PREFIX + "normals")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    geo = nodes.new("ShaderNodeNewGeometry")
    half = nodes.new("ShaderNodeVectorMath")
    half.operation = "MULTIPLY_ADD"
    half.inputs[1].default_value = (0.5, 0.5, 0.5)
    half.inputs[2].default_value = (0.5, 0.5, 0.5)
    links.new(geo.outputs["Normal"], half.inputs[0])
    emit = nodes.new("ShaderNodeEmission")
    links.new(half.outputs["Vector"], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def tone_far() -> None:
    """The far band's things in one flat tone each, lighter the farther (FAR_TONES)."""
    coll = bpy.data.collections.get(PREFIX + "band_far")
    if coll is None or not coll.all_objects:
        return
    (d0, t0), (d1, t1) = FAR_TONES
    mat = bpy.data.materials.get(PREFIX + "dev_far") or bpy.data.materials.new(PREFIX + "dev_far")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    cam = nodes.new("ShaderNodeCameraData")
    log = nodes.new("ShaderNodeMath")
    log.operation = "LOGARITHM"
    log.inputs[1].default_value = 10.0
    links.new(cam.outputs["View Distance"], log.inputs[0])
    shown = nodes.new("ShaderNodeMapRange")
    shown.clamp = True
    shown.inputs["From Min"].default_value = math.log10(d0)
    shown.inputs["From Max"].default_value = math.log10(d1)
    shown.inputs["To Min"].default_value = 1.0 - t0
    shown.inputs["To Max"].default_value = 1.0 - t1
    links.new(log.outputs[0], shown.inputs["Value"])
    # Thinner toward its foot.
    geo = nodes.new("ShaderNodeNewGeometry")
    at = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geo.outputs["Position"], at.inputs[0])
    far = cam.outputs["View Distance"]
    up = _math(nodes, links, "DIVIDE", at.outputs["Z"], _math(nodes, links, "MULTIPLY", far, FAR_FOOT_UP))
    foot = _math(
        nodes,
        links,
        "ADD",
        _math(nodes, links, "MULTIPLY", _math(nodes, links, "MINIMUM", _math(nodes, links, "MAXIMUM", up, 0.0), 1.0), 1.0 - FAR_FOOT),
        FAR_FOOT,
    )
    dense = _math(nodes, links, "MULTIPLY", _math(nodes, links, "SUBTRACT", 1.0, shown.outputs["Result"]), foot)
    # As shown on the screen → the light that shows so (about sRGB).
    light = nodes.new("ShaderNodeMath")
    light.operation = "POWER"
    light.inputs[1].default_value = 2.2
    links.new(_math(nodes, links, "SUBTRACT", 1.0, _math(nodes, links, "MINIMUM", dense, 1.0)), light.inputs[0])
    emit = nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    links.new(light.outputs[0], emit.inputs["Strength"])
    links.new(emit.outputs[0], out.inputs[0])
    for o in coll.all_objects:
        if o.type == "MESH":
            o.data.materials.clear()
            o.data.materials.append(mat)
            o.pass_index = BACKDROP_INDEX


def majority(mask: np.ndarray, r: int) -> np.ndarray:
    """Each pixel set as most of the (2r+1)² square round it is (speckles go, edges stay)."""
    padded = np.pad(mask.astype(np.int32), r + 1, mode="edge")
    total = padded.cumsum(0).cumsum(1)
    n = 2 * r + 1
    h, w = mask.shape
    s = total[n : n + h, n : n + w] - total[0:h, n : n + w] - total[n : n + h, 0:w] + total[0:h, 0:w]
    return s * 2 > n * n


def erode(mask: np.ndarray, r: int) -> np.ndarray:
    """Where `mask` holds within r pixels all round (a square, in two passes)."""
    out = mask.copy()
    for axis in (0, 1):
        src = out.copy()
        for d in range(1, r + 1):
            out[(slice(d, None),) if axis == 0 else (slice(None), slice(d, None))] &= src[
                (slice(None, -d),) if axis == 0 else (slice(None), slice(None, -d))
            ]
            out[(slice(None, -d),) if axis == 0 else (slice(None), slice(None, -d))] &= src[
                (slice(d, None),) if axis == 0 else (slice(None), slice(d, None))
            ]
        edge = [slice(None)] * 2
        edge[axis] = slice(0, r)
        out[tuple(edge)] = False
        edge[axis] = slice(-r, None)
        out[tuple(edge)] = False
    return out


def _spread(values: np.ndarray, r: int, pick) -> np.ndarray:
    """Each pixel's highest (pick=np.maximum) or lowest (np.minimum) value within r pixels (a square, two passes)."""
    out = values.copy()
    for axis in (0, 1):
        src = out.copy()
        for d in range(1, r + 1):
            if axis == 0:
                out[d:] = pick(out[d:], src[:-d])
                out[:-d] = pick(out[:-d], src[d:])
            else:
                out[:, d:] = pick(out[:, d:], src[:, :-d])
                out[:, :-d] = pick(out[:, :-d], src[:, d:])
    return out


def grow(mask: np.ndarray, r: int) -> np.ndarray:
    """Where `mask` holds somewhere within r pixels (a square)."""
    return _spread(mask, r, np.maximum)


def top_lighter(shown: np.ndarray, tops: np.ndarray) -> np.ndarray:
    """The tones (as shown: 1 − density) with the faces looking up in the light TOP_LIGHTER less dense; tones from
    TOP_KEEPS up (and ベタ) stay."""
    out = shown.copy()
    light = tops & (shown.min(axis=-1) > 1.0 - TOP_KEEPS)
    out[light] = np.minimum(1.0, shown[light] + TOP_LIGHTER)
    return out


def air(distance: np.ndarray, foreground: float = 0.0) -> np.ndarray:
    """The share of its density a tone loses to the air at each pixel's distance (m): none up to AIR_M's first
    number (or AIR_FROM foregrounds, if that is farther: the picture's own subject keeps its tones), AIR_MOST from
    AIR_M's span farther on."""
    first = max(AIR_M[0], AIR_FROM * foreground)
    return (np.clip((distance - first) / (AIR_M[1] - AIR_M[0]), 0.0, 1.0) * AIR_MOST).astype(np.float32)


def _places(camera_at):
    """A material showing where each surface lies (x, y and z from the camera, as ½ + ½ · offset / PLACE_RANGE_M);
    to be read back exactly."""
    mat = bpy.data.materials.get(PREFIX + "places") or bpy.data.materials.new(PREFIX + "places")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    geo = nodes.new("ShaderNodeNewGeometry")
    moved = nodes.new("ShaderNodeVectorMath")
    moved.operation = "SUBTRACT"
    moved.inputs[1].default_value = tuple(camera_at)
    links.new(geo.outputs["Position"], moved.inputs[0])
    half = nodes.new("ShaderNodeVectorMath")
    half.operation = "MULTIPLY_ADD"
    half.inputs[1].default_value = (0.5 / PLACE_RANGE_M,) * 3
    half.inputs[2].default_value = (0.5, 0.5, 0.5)
    links.new(moved.outputs["Vector"], half.inputs[0])
    emit = nodes.new("ShaderNodeEmission")
    links.new(half.outputs["Vector"], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def _thing_ids():
    """A material showing a number for each thing (Object Info's random, 0–1), and whether it is the place's (1:
    nb_in_place set); to be read back exactly."""
    mat = bpy.data.materials.get(PREFIX + "things") or bpy.data.materials.new(PREFIX + "things")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    info = nodes.new("ShaderNodeObjectInfo")
    place = nodes.new("ShaderNodeAttribute")
    place.attribute_type = "OBJECT"
    place.attribute_name = "nb_in_place"
    both = nodes.new("ShaderNodeCombineXYZ")
    links.new(info.outputs["Random"], both.inputs[0])
    links.new(place.outputs["Fac"], both.inputs[1])
    emit = nodes.new("ShaderNodeEmission")
    links.new(both.outputs[0], emit.inputs["Color"])
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def _occlusion():
    """A material showing how much of the half of the sky over each surface is clear of other things within
    CONTACT_M (red) and within BETA_REACH_M (green) (1: all of it; to be read back exactly)."""
    mat = bpy.data.materials.get(PREFIX + "occlusion") or bpy.data.materials.new(PREFIX + "occlusion")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    near = nodes.new("ShaderNodeAmbientOcclusion")
    near.samples = 4
    near.inputs["Distance"].default_value = CONTACT_M
    # (Green: the same within BETA_REACH_M, for the ベタ under a desk, inside a shelf.)
    wide = nodes.new("ShaderNodeAmbientOcclusion")
    wide.samples = 4
    wide.inputs["Distance"].default_value = BETA_REACH_M
    both = nodes.new("ShaderNodeCombineColor")
    links.new(near.outputs["AO"], both.inputs[0])
    links.new(wide.outputs["AO"], both.inputs[1])
    both.inputs[2].default_value = 1.0
    emit = nodes.new("ShaderNodeEmission")
    links.new(both.outputs[0], emit.inputs["Color"])
    emit.inputs["Strength"].default_value = 1.0
    links.new(emit.outputs[0], out.inputs[0])
    return mat


def leaf_softer(distance: np.ndarray, foreground: float) -> np.ndarray:
    """How far a leaf's black comes up toward the tones at each pixel's distance (m), as a density: 0 up to
    LEAF_FAR's first number of foregrounds off, LEAF_FAR_SOFTER from its second on."""
    first, last = LEAF_FAR
    off = distance / max(foreground, 1e-6)
    return (np.clip((off - first) / (last - first), 0.0, 1.0) * LEAF_FAR_SOFTER).astype(np.float32)


def air_veil(distance: np.ndarray, standing: np.ndarray, foreground: float = 0.0) -> np.ndarray:
    """The least tone the air gives a standing thing at each pixel's distance (m): none where the air takes
    nothing, AIR_VEIL where it takes the most (a far wall is not paper white)."""
    return np.where(standing, air(distance, foreground) * (AIR_VEIL / AIR_MOST), 0.0).astype(np.float32)


def texture_reach(distance: np.ndarray, foreground: float) -> np.ndarray:
    """How much of a texture line is kept at each pixel's distance (m): all of it up to TEXTURE_REACH foregrounds
    off, none a little farther (the lines end there; they are never drawn paler), and none in the far band whatever
    the foreground (r5: a tower 400–830 m off, the nearest thing in its panel, had all its 26 floors lined)."""
    reach = min(TEXTURE_REACH * foreground, FAR_M / (1.0 + TEXTURE_END))
    return np.clip((reach * (1.0 + TEXTURE_END) - distance) / (reach * TEXTURE_END), 0.0, 1.0).astype(np.float32)


def joints_end(
    textured: np.ndarray, distance: np.ndarray, seen: np.ndarray, facing_up: np.ndarray, indoor: bool
) -> tuple[float, np.ndarray]:
    """Where the joints of the faces looking up (`facing_up`: a floor, the ground) close up into a net (m,
    lines.crowded_from; inf when they never do), and how much of a texture line is kept at each pixel: none on those
    faces a little farther than that (r12: "the 1 m joints of the floor, one width from the front to 10 m off: far
    off a net denser than the furniture's lines", three rooms).

    A room's floor keeps its joints to its wall (as far as the texture lines reach: texture_reach). Ended where they
    crowd, they left a strip of bare floor before the wall: "another floor, the sofas on it afloat" (an office 12.6 m
    deep, its joints ended at 9.5 m). Run to the wall: three readers of three, "one floor, the sofas stand on it and
    their distance can be counted", though "close at the wall, 0.85 mm apart: to be thinned" (2026-12-08; r12 had
    asked for the end: "a net far off").

    The standing faces keep their lines as far as the texture lines reach. Their lines are no net of joints running
    away: a window's frame, a car's wheels. Ended where all the lines of the standing faces at one distance covered
    the share, the houses 47–55 m off across a street lost theirs pixel by pixel: "the far windows are dashes and
    dots, no windows; the cars are boxes" (2026-12-08, a café from above; kept, three readers of three, and three of
    three over the same lines dropped whole)."""
    crowd = crowded_from(textured, distance, seen & facing_up)
    if indoor or not math.isfinite(crowd):
        return crowd, np.ones(distance.shape, dtype=np.float32)
    kept = np.clip((crowd * (1.0 + TEXTURE_END) - distance) / (crowd * TEXTURE_END), 0.0, 1.0)
    return crowd, np.where(facing_up, kept, 1.0).astype(np.float32)


def hatch_reach(distance: np.ndarray, foreground: float, shade: str, nearest: float | None = None, most: float | None = None) -> np.ndarray:
    """How much of the hatching is kept at each pixel's distance (m): with "hatch", as far as the texture lines; with
    "both" (the author's default, 2026-12-02), the near shadows only, HATCH_REACH times as far as the nearest things
    (`nearest`, unclamped; at least HATCH_NEAR_LEAST_M, and no farther than the foreground's reach) and no farther
    than `most` (m: where the strokes come HATCH_PITCH_MOST_M apart in the place, hatch_most): farther, the shadow's
    tone alone."""
    if shade != "both":
        return texture_reach(distance, foreground)
    near = foreground if nearest is None else min(foreground, max(nearest, HATCH_NEAR_LEAST_M))
    reach = near * HATCH_REACH if most is None else min(near * HATCH_REACH, most)
    return texture_reach(distance, reach / TEXTURE_REACH)


def hatch_most(focal_px: float, pitch_px: float) -> float:
    """The distance (m) at which strokes `pitch_px` apart on the page are HATCH_PITCH_MOST_M apart in the place,
    through a lens of `focal_px`."""
    return HATCH_PITCH_MOST_M * focal_px / max(pitch_px, 1e-6)


#: A line's pixel at least this covered is drawn (all black), any less is not.
LINE_SOLID = 0.4


#: A ベタ narrower than this many reaches (a dark fascia, a strip of dark glass) keeps its lines black: white lines
#: on it would be specks.
BETA_WIDE = 3


def white_on_beta(lines: np.ndarray, tone: np.ndarray, reach: int = 0) -> np.ndarray:
    """The lines with those over ベタ (a solid black) turned white, as a manga draws them; within `reach` pixels of
    the ベタ's edge they stay black (its outline against what is round it), and on a narrow ベタ all stay black."""
    beta = (tone[..., 3] > 0.5) & (tone[..., :3].max(axis=-1) < BETA_SHOWN)
    if reach:
        drawn = lines[..., 3] > 0.05
        solid = beta | drawn
        wide = grow(erode(solid, BETA_WIDE * reach), BETA_WIDE * reach)
        beta = erode(solid, reach) & beta & wide
    out = lines.copy()
    out[beta, :3] = 1.0 - out[beta, :3]
    return out


def _blocked(scene, depsgraph, start: Vector, ray: Vector) -> bool | None:
    """Whether something between `start` and the light (along `ray`) casts a shadow there; a room's walls do not.
    None where only leaves stand between: the sun falls through a crown in flecks, here or not."""
    leaves = False
    # (A house's storeys over a room are many faces that let the room's light through: go on past all of them.)
    for _ in range(64):
        hit, location, _, _, obj, _ = scene.ray_cast(depsgraph, start, ray, distance=1e5)
        if not hit:
            return None if leaves else False
        if obj.get("nb_leaves"):
            leaves = True
        elif not obj.get("nb_noshadow"):
            return True
        start = location + ray * 1e-3
    return True


def _part_name(name: str) -> str:
    """A part's name as the 素材 has it (without the .001 Blender adds when the same name is appended twice)."""
    head, dot, tail = name.rpartition(".")
    return head if dot and tail.isdigit() else name


def _skipped(why: str) -> dict:
    return {"name": "影の向き", "pass": True, "skipped": True, "tested": 0, "note": f"照合せず（{why}）"}


def _edge(mask: np.ndarray, x: int, y: int, r: int) -> bool:
    """Whether a shadow's edge is within r pixels of (x, y)."""
    h, w = mask.shape
    patch = mask[max(0, y - r) : min(h, y + r + 1), max(0, x - r) : min(w, x + r + 1)]
    return bool(patch.any()) and not bool(patch.all())


def _around(toward: Vector, angle_deg: float) -> list[Vector]:
    """The direction toward the light and four at the edges of its disc (a wide light casts soft shadows)."""
    half = math.radians(max(angle_deg, 0.0)) / 2
    if half < 1e-4:
        return [toward]
    side = toward.cross(Vector((0, 0, 1)))
    if side.length < 1e-6:
        side = Vector((1, 0, 0))
    side.normalize()
    up = side.cross(toward).normalized()
    t = math.tan(half)
    return [toward] + [(toward + d * t).normalized() for d in (side, -side, up, -up)]


#: Hatching along the way the shadows fall keeps at least this far (degrees) from level and from upright on the
#: paper: level strokes read as a floor's joints, upright ones as a wall's.
HATCH_OFF_AXIS_DEG = 20.0
#: (The ground ahead taken this far under the eye: the slant hardly changes with it.)
EYE_OVER_FLOOR_M = 1.5
#: …and the vanishing points looked at from this far down the picture (share of its height).
HATCH_FROM_DOWN = 0.85


def shadow_slant(light: dict, vanishing_px=None) -> float | None:
    """The slant on the paper (degrees from level, counter-clockwise) of the way the light's shadows fall over the
    ground ahead of the camera: the hatching runs that way, as a pen hatches a cast shadow along its fall (r28: "the
    same 45° parallels in every panel, not along the shadow or the floor's depth", three rooms). Under a light from
    overhead (a room's lamps), along the floor's depth instead: the one of the world's level axes that runs most
    across the paper's diagonal. None with no light, or a way the camera does not see."""
    from bpy_extras.object_utils import world_to_camera_view

    sun = (light or {}).get("sun")
    if not sun or not sun.get("direction"):
        return None
    toward = Vector(sun["direction"])
    fall = Vector((-toward.x, -toward.y, 0.0))
    overhead = fall.length < 1e-3 or math.degrees(math.asin(max(-1.0, min(1.0, toward.normalized().z)))) > OVERHEAD_DEG
    scene = bpy.context.scene
    cam = scene.camera
    forward = cam.matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0))
    level = Vector((forward.x, forward.y, 0.0))
    if level.length < 1e-3:
        return None
    eye = cam.matrix_world.translation
    at = eye + level.normalized() * 5.0
    at.z = eye.z - EYE_OVER_FLOOR_M
    w, h = scene.render.resolution_x, scene.render.resolution_y

    def slant(way: Vector) -> float | None:
        a, b = world_to_camera_view(scene, cam, at), world_to_camera_view(scene, cam, at + way)
        if a.z <= 0 or b.z <= 0:
            return None
        dx, dy = (b.x - a.x) * w, (b.y - a.y) * h
        return math.degrees(math.atan2(dy, dx)) % 180.0 if math.hypot(dx, dy) > 1e-6 else None

    if overhead:
        found = []
        # (From the floor at the picture's foot, where the cast shadows are hatched: 5 m ahead can be up by the
        # horizon, where the ways to both points are nearly level.)
        ax, ay = w / 2.0, h * HATCH_FROM_DOWN
        for vx, vy in list(vanishing_px or [])[:2]:
            dx, dy = vx - ax, ay - vy
            if math.hypot(dx, dy) > 1e-6:
                found.append(math.degrees(math.atan2(dy, dx)) % 180.0)
        if not found:
            found = [d for d in (slant(Vector((1.0, 0.0, 0.0))), slant(Vector((0.0, 1.0, 0.0)))) if d is not None]
        if not found:
            return None
        deg = min(found, key=lambda d: abs((d % 90.0) - 45.0))
    else:
        deg = slant(fall.normalized())
        if deg is None:
            return None
    # Away from level and upright.
    for axis in (0.0, 90.0, 180.0):
        if abs(deg - axis) < HATCH_OFF_AXIS_DEG:
            deg = axis + (HATCH_OFF_AXIS_DEG if deg >= axis else -HATCH_OFF_AXIS_DEG)
    return deg % 180.0


def shadow_check(plan: dict, built: dict, shadow: np.ndarray, lit: np.ndarray, sun) -> dict:
    """Shadows fall where the geometry says: away from the light on the ground beside each thing, and over the
    whole picture on the faces turned away from it or hidden from it."""
    if sun is None:
        return _skipped("日差しも明かりもない")
    from bpy_extras.object_utils import world_to_camera_view

    scene = bpy.context.scene
    cam = scene.camera
    h, w = shadow.shape
    light = plan["develop"]["lighting"]["sun"]
    toward = Vector(light["direction"]).normalized()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    origin = cam.matrix_world.translation
    grounds = (PREFIX + "light_ground", PREFIX + "ground")
    edge = max(2, round(min(w, h) / 200))
    results = {"shadow": [0, 0], "sunny": [0, 0]}

    # 1. The ground beside each thing on it (not when the light is nearly overhead: the shadow is at its foot, and a
    # soft light blurs that much); each point only where the light is wholly hidden from it or wholly not.
    rays = _around(toward, light.get("angleDeg", 0.0))
    level = Vector((toward.x, toward.y, 0.0))
    elevation = math.asin(max(-1.0, min(1.0, toward.z)))
    if level.length > 1e-6 and math.degrees(elevation) <= OVERHEAD_DEG:
        level.normalize()
        things = [o["placed"] for o in plan["objects"]] + [f["placed"] for f in plan["figures"]]
        for p in things:
            if p["centreM"][2] > 0.01:
                continue
            size = p["sizeM"]
            height = size[2]
            reach = min(height / max(math.tan(elevation), 1e-3), 4 * height)
            half = 0.5 * math.hypot(size[0], size[1])
            base = Vector((p["centreM"][0], p["centreM"][1], 0.0))
            for kind, sign, share in (("shadow", -1.0, 0.35), ("shadow", -1.0, 0.7), ("sunny", 1.0, 0.35), ("sunny", 1.0, 0.7)):
                point = base + level * sign * (half + share * reach) + Vector((0, 0, 0.001))
                v = world_to_camera_view(scene, cam, point)
                if v.z <= 0 or not (0 <= v.x <= 1 and 0 <= v.y <= 1):
                    continue
                direction = point - origin
                hit, location, _, _, hit_obj, _ = scene.ray_cast(
                    depsgraph, origin, direction.normalized(), distance=direction.length + 0.01
                )
                if not hit or hit_obj.name not in grounds or (location - point).length > 0.05 * direction.length + 0.05:
                    continue
                start = location + Vector((0, 0, 1e-3 + 1e-4 * direction.length))
                hidden = [_blocked(scene, depsgraph, start, ray) for ray in rays]
                if None in hidden or (kind == "shadow" and not all(hidden)) or (kind == "sunny" and any(hidden)):
                    continue  # in a soft shadow's half-light, under leaves, or lit or shaded by something else
                x, y = int(v.x * (w - 1)), int((1 - v.y) * (h - 1))
                results[kind][1] += 1
                if bool(shadow[y, x]) == (kind == "shadow"):
                    results[kind][0] += 1

    # 2. A grid over the picture: what the camera sees there, turned to the light or not, hidden from it or not. (A
    # wide light's disc still reaches a face turned from its middle by less than half its width: a wall under the
    # room's ceiling light, 80° up and 30° wide, turned 10° from it, is in its half-light, not its shadow.)
    away = FACE_AWAY - math.sin(math.radians(max(light.get("angleDeg", 0.0), 0.0)) / 2)
    faces = {"shadow": [0, 0], "sunny": [0, 0]}
    tr, br, bl, tl = (cam.matrix_world @ v for v in cam.data.view_frame(scene=scene))
    nx, ny = GRID
    for j in range(ny):
        for i in range(nx):
            u, t = (i + 0.5) / nx, (j + 0.5) / ny
            target = tl.lerp(tr, u).lerp(bl.lerp(br, u), t)
            direction = (target - origin).normalized()
            hit, location, normal, _, hit_obj, _ = scene.ray_cast(depsgraph, origin, direction, distance=1e5)
            if not hit:
                continue
            if normal.dot(direction) > 0:
                normal = -normal
            v = world_to_camera_view(scene, cam, location)
            x, y = int(v.x * (w - 1)), int((1 - v.y) * (h - 1))
            if not (0 <= x < w and 0 <= y < h) or _edge(shadow, x, y, edge) or hit_obj.get("nb_leaves"):
                continue  # (leaves: lit and shaded clump by clump)
            if hit_obj.pass_index == BACKDROP_INDEX or hit_obj.get("nb_far_ground"):
                continue  # (the far band: a backdrop's faces, with no shadow of their own in the 影 layer)
            facing = normal.dot(toward)
            start = location + normal * (1e-3 + 1e-4 * (location - origin).length)
            hidden = [_blocked(scene, depsgraph, start, ray) for ray in rays]
            if facing < away or all(v is True for v in hidden):
                kind = "shadow"
            elif facing > FACE_LIT and all(v is False for v in hidden):
                kind = "sunny"
            else:
                continue  # grazing, in a soft shadow's half-light, or under leaves
            faces[kind][1] += 1
            if bool(shadow[y, x]) == (kind == "shadow"):
                faces[kind][0] += 1

    tested = sum(n for _, n in results.values()) + sum(n for _, n in faces.values())
    if not tested:
        return _skipped("コマの中に試せる点がない")
    ok = all(n == 0 or good / n >= GROUND_SHARE for good, n in results.values()) and all(
        n == 0 or good / n >= FACE_SHARE for good, n in faces.values()
    )
    words = []
    if results["shadow"][1] or results["sunny"][1]:
        words.append(f"地面 影の側 {results['shadow'][0]}/{results['shadow'][1]}・日なたの側 {results['sunny'][0]}/{results['sunny'][1]}")
    words.append(f"面 影 {faces['shadow'][0]}/{faces['shadow'][1]}・日なた {faces['sunny'][0]}/{faces['sunny'][1]}")
    return {
        "name": "影の向き",
        "pass": ok,
        "tested": tested,
        "shadowSide": results["shadow"],
        "sunnySide": results["sunny"],
        "faces": {"shadow": faces["shadow"], "sunny": faces["sunny"]},
        "note": "・".join(words),
    }

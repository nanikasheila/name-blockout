# SPDX-License-Identifier: GPL-3.0-or-later
"""Leaves cut out of their cards: a model whose leaves are flat cards cut by a picture's alpha (Poly Haven's potted
plants and shrubs) made into the leaves' own shapes as faces.

The tool's passes (depths, normals, the things' numbers, the light) each draw every surface with one material of
their own, so a card's alpha, which lives in its own material, is lost there: the card came out a solid sheet. Cut
into faces, a leaf is a leaf in every pass, and nothing else need know about alpha.

Each card face is divided into a grid fine enough for its share of the picture (CELL_PX texture pixels a cell, at
most MAX_CUTS a side) and the cells whose middle the alpha leaves out are dropped (all in arrays: a tree has some
20,000 cards).
"""

from __future__ import annotations

import bmesh
import bpy
import numpy as np

#: A cell of the cut covers about this many of the alpha picture's pixels across…
CELL_PX = 12.0
#: …a card is cut into at most this many cells a side…
MAX_CUTS = 12
#: …and fewer when the model has many cards: about this many cells in all (a shrub's 20,000 cards 2 × 2 each, a
#: houseplant's 3,000 4 × 4; a garden of trees is drawn line by line, and Freestyle holds every face).
CELL_BUDGET = 60_000
#: A cell is kept when this many of the 3 × 3 points over it are opaque (a thin leaf is not lost between the middles).
KEEP_SAMPLES = 2
#: Kept where the alpha is at least this.
ALPHA_KEEP = 0.5
#: The inputs that take a card's alpha (a Principled BSDF's, a node group's of a shop's own leaf shader).
ALPHA_NAMES = ("alpha", "opacity")


def _source(socket):
    """The node a socket takes its value from, through reroutes."""
    while socket.is_linked:
        node = socket.links[0].from_node
        if node.type == "REROUTE":
            socket = node.inputs[0]
            continue
        return node, socket.links[0].from_socket
    return None, None


def card_alpha(material) -> tuple[np.ndarray, tuple] | None:
    """The alpha picture that cuts `material`'s cards (rows from the bottom, as Blender keeps it) and which channel
    holds it, when it has one: an image feeding a Principled BSDF's Alpha, or the factor of a Mix Shader one of
    whose shaders is a Transparent BSDF, or a node group's Alpha input."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        socket = None
        transparent_first = False
        alpha_in = next((i for i in node.inputs if i.name.lower() in ALPHA_NAMES and i.is_linked), None)
        if node.type in ("BSDF_PRINCIPLED", "GROUP") and alpha_in is not None:
            socket = alpha_in
        elif node.type == "MIX_SHADER" and node.inputs[0].is_linked:
            shaders = [_source(node.inputs[i])[0] for i in (1, 2)]
            if any(s is not None and s.type == "BSDF_TRANSPARENT" for s in shaders):
                socket = node.inputs[0]
                transparent_first = shaders[0] is not None and shaders[0].type == "BSDF_TRANSPARENT"
        if socket is None:
            continue
        image_node, out = _source(socket)
        if image_node is None or image_node.type != "TEX_IMAGE" or image_node.image is None:
            continue
        image = image_node.image
        w, h = image.size
        if w == 0 or h == 0:
            continue
        pixels = np.array(image.pixels[:], dtype=np.float32).reshape(h, w, image.channels)
        if out.name == "Alpha" and image.channels == 4:
            a = pixels[..., 3]
        else:
            a = pixels[..., :3].mean(axis=-1)
        # (A Mix Shader's factor 0 is its first shader: with the Transparent one first, the picture is the opacity.)
        return a, ("opaque_is_high" if transparent_first or node.type != "MIX_SHADER" else "opaque_is_low")
    return None


def _sample(alpha: np.ndarray, uv: np.ndarray) -> np.ndarray:
    h, w = alpha.shape
    x = np.clip((uv[..., 0] % 1.0) * w, 0, w - 1).astype(np.int64)
    y = np.clip((uv[..., 1] % 1.0) * h, 0, h - 1).astype(np.int64)
    return alpha[y, x]


def _bilinear(s, t, corners):
    """Over each card's corners 0-1-2-3 (loop order; `corners` (cards, 4, k)): s along 0→1, t along 0→3."""
    c0, c1, c2, c3 = (corners[:, None, None, i, :] for i in range(4))
    s, t = s[None, ..., None], t[None, ..., None]
    return (1 - s) * (1 - t) * c0 + s * (1 - t) * c1 + s * t * c2 + (1 - s) * t * c3


def cut_cards(obj) -> int:
    """`obj`'s faces whose material is cut by an alpha picture made into the shapes it leaves; the cut material's
    alpha then unhooked. Returns how many card faces were cut (0: none to cut). The slots cut are kept in the
    object's nb_cut_slots (they are leaves)."""
    if obj.type != "MESH" or not obj.data.uv_layers:
        return 0
    cut = {}
    for i, slot in enumerate(obj.material_slots):
        found = card_alpha(slot.material)
        if found is not None:
            cut[i] = found
    if not cut:
        return 0
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uv_layer = bm.loops.layers.uv.active
    cards = [f for f in bm.faces if f.material_index in cut and len(f.verts) in (3, 4)]
    pos = np.empty((len(cards), 4, 3))
    uvs = np.empty((len(cards), 4, 2))
    slot = np.empty(len(cards), dtype=np.int64)
    smooth = np.empty(len(cards), dtype=bool)
    for k, f in enumerate(cards):
        loops = f.loops
        for j, loop in enumerate(loops):
            pos[k, j] = loop.vert.co
            uvs[k, j] = loop[uv_layer].uv
        if len(loops) == 3:
            # A triangle as the quad 0-1-2-(the middle of 2→0): the same triangle, no corner twice.
            pos[k, 3] = (pos[k, 2] + pos[k, 0]) / 2
            uvs[k, 3] = (uvs[k, 2] + uvs[k, 0]) / 2
        slot[k] = f.material_index
        smooth[k] = f.smooth
    bmesh.ops.delete(bm, geom=cards, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    mesh = obj.data
    quads_pos, quads_uv, quads_slot, quads_smooth = [], [], [], []
    most = int(np.clip(np.sqrt(CELL_BUDGET / max(len(cards), 1)), 2, MAX_CUTS))
    for i, (alpha, way) in cut.items():
        mine = np.flatnonzero(slot == i)
        if not len(mine):
            continue
        h, w = alpha.shape
        extent = np.maximum(np.ptp(uvs[mine, :, 0], axis=1) * w, np.ptp(uvs[mine, :, 1], axis=1) * h)
        cuts = np.clip(np.ceil(extent / CELL_PX), 1, most).astype(np.int64)
        for n in np.unique(cuts):
            group = mine[cuts == n]
            g = np.arange(n + 1) / n
            ss, tt = np.meshgrid(g, g, indexing="ij")
            grid_pos = _bilinear(ss, tt, pos[group])
            grid_uv = _bilinear(ss, tt, uvs[group])
            opaque = 0
            for ds in (0.25, 0.5, 0.75):
                for dt in (0.25, 0.5, 0.75):
                    ms, mt = np.meshgrid((np.arange(n) + ds) / n, (np.arange(n) + dt) / n, indexing="ij")
                    a = _sample(alpha, _bilinear(ms, mt, uvs[group]))
                    opaque = opaque + (a >= ALPHA_KEEP if way == "opaque_is_high" else a < 1.0 - ALPHA_KEEP)
            keep = opaque >= KEEP_SAMPLES
            # The cells kept in a row joined into one quad (a leaf's strip, not its every cell).
            pad = np.zeros((len(group), n, 1), dtype=bool)
            starts = keep & ~np.concatenate([pad, keep[:, :, :-1]], axis=2)
            ends = keep & ~np.concatenate([keep[:, :, 1:], pad], axis=2)
            c, si, j0 = np.nonzero(starts)
            j1 = np.nonzero(ends)[2] + 1
            if not len(c):
                continue
            corners = ((si, j0), (si + 1, j0), (si + 1, j1), (si, j1))
            quads_pos.append(np.stack([grid_pos[c, a, b] for a, b in corners], axis=1))
            quads_uv.append(np.stack([grid_uv[c, a, b] for a, b in corners], axis=1))
            quads_slot.append(np.full(len(c), i))
            quads_smooth.append(smooth[group][c])
    if quads_pos:
        # (Made as a mesh of their own and read into the rest: adding to a mesh that has custom normals in place is
        # not safe.)
        quads = _quads_mesh(
            np.concatenate(quads_pos),
            np.concatenate(quads_uv),
            np.concatenate(quads_slot),
            np.concatenate(quads_smooth),
            mesh.uv_layers.active.name,
        )
        bm.from_mesh(quads)
        bpy.data.meshes.remove(quads)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for i in cut:
        _unhook(obj.material_slots[i].material)
    obj["nb_cut_slots"] = sorted(cut)
    return len(cards)


def _quads_mesh(pos: np.ndarray, uv: np.ndarray, slots: np.ndarray, smooth: np.ndarray, uv_name: str):
    """A new mesh of quads (each its own four corners: (quads, 4, 3) positions, (quads, 4, 2) UVs)."""
    q = len(pos)
    mesh = bpy.data.meshes.new("NB_cut_cards")
    mesh.vertices.add(4 * q)
    mesh.loops.add(4 * q)
    mesh.polygons.add(q)
    mesh.vertices.foreach_set("co", pos.reshape(-1).astype(np.float32))
    mesh.loops.foreach_set("vertex_index", np.arange(4 * q, dtype=np.int32))
    mesh.polygons.foreach_set("loop_start", (4 * np.arange(q)).astype(np.int32))
    mesh.polygons.foreach_set("material_index", slots.astype(np.int32))
    mesh.polygons.foreach_set("use_smooth", smooth.astype(bool))
    layer = mesh.uv_layers.new(name=uv_name)
    layer.data.foreach_set("uv", uv.reshape(-1).astype(np.float32))
    mesh.update(calc_edges=True)
    return mesh


def _unhook(material) -> None:
    """The material's alpha taken off (its cards are cut): opaque."""
    for node in material.node_tree.nodes:
        alpha_in = next((i for i in node.inputs if i.name.lower() in ALPHA_NAMES and i.is_linked), None)
        if node.type in ("BSDF_PRINCIPLED", "GROUP") and alpha_in is not None:
            for link in list(alpha_in.links):
                material.node_tree.links.remove(link)
            alpha_in.default_value = 1.0
        elif node.type == "MIX_SHADER" and node.inputs[0].is_linked:
            shaders = [_source(node.inputs[i])[0] for i in (1, 2)]
            if any(s is not None and s.type == "BSDF_TRANSPARENT" for s in shaders):
                for link in list(node.inputs[0].links):
                    material.node_tree.links.remove(link)
                first_clear = shaders[0] is not None and shaders[0].type == "BSDF_TRANSPARENT"
                node.inputs[0].default_value = 1.0 if first_clear else 0.0


def cut_all(objects) -> int:
    """cut_cards on each of `objects` (meshes); how many card faces were cut in all."""
    return sum(cut_cards(o) for o in objects if o.type == "MESH")

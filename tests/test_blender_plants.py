# SPDX-License-Identifier: GPL-3.0-or-later
"""Leaves cut out of their cards (blender/cards.py), and a place's balls of leaves replaced by the kit's plants
(blender/plants.py), on synthetic meshes and pictures only."""

from conftest import needs_blender


def _card_material(name: str, opaque_left: bool = True):
    """A material whose Principled BSDF's Alpha is an image's alpha: opaque on its left half (or all of it)."""
    import bpy
    import numpy as np

    image = bpy.data.images.new(name + "_alpha", 64, 64, alpha=True)
    px = np.ones((64, 64, 4), dtype=np.float32)
    if opaque_left:
        px[:, 32:, 3] = 0.0
    image.pixels.foreach_set(px.reshape(-1))
    image.pack()
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    mat.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    return mat


def _card(name: str, mat, size=1.0, at=(0.0, 0.0, 0.0)):
    """A square card standing up (in XZ), its UVs the whole picture."""
    import bpy

    x, y, z = at
    s = size
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(x, y, z), (x + s, y, z), (x + s, y, z + s), (x, y, z + s)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new()
    for loop, co in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop.uv = co
    obj = bpy.data.objects.new(name, mesh)
    obj.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(obj)
    return obj


@needs_blender
def test_a_card_is_cut_to_the_shape_its_alpha_leaves():
    """The card's transparent right half is cut away; its left half stays as faces; the material's alpha is then
    taken off (opaque) and the slot noted as leaves."""
    import bpy

    from name_blockout.blender import cards

    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = _card("leaf", _card_material("leaf_mat"))
    assert cards.cut_cards(obj) == 1
    xs = [v.co.x for v in obj.data.vertices]
    assert obj.data.polygons and min(xs) == 0.0 and abs(max(xs) - 0.5) < 1e-6
    area = sum(p.area for p in obj.data.polygons)
    assert abs(area - 0.5) < 1e-6
    assert list(obj["nb_cut_slots"]) == [0]
    bsdf = obj.material_slots[0].material.node_tree.nodes["Principled BSDF"]
    assert not bsdf.inputs["Alpha"].is_linked and bsdf.inputs["Alpha"].default_value == 1.0
    # A material without alpha: nothing to cut.
    plain = bpy.data.materials.new("wood")
    other = _card("board", plain)
    assert cards.cut_cards(other) == 0 and len(other.data.polygons) == 1


@needs_blender
def test_a_places_tree_and_pot_plant_are_replaced_by_the_kits(tmp_path):
    """A place's tree (a trunk with two balls over it) and its pot plant (a ball over a concrete pot): the balls and
    the trunk go, the kit's tree stands in the tree's box (its leaves cut, marked as leaves), the pot stays."""
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    from name_blockout.blender.plants import replace_plants
    from name_blockout.plants import STRETCH

    bpy.ops.wm.read_factory_settings(use_empty=True)
    # The kit's model: a trunk with a card of leaves, written to its own file.
    leaves = _card("kit_tree_leaves", _card_material("kit_tree_leaves_mat"), size=1.0, at=(-0.5, 0.0, 1.0))
    bark = bpy.data.materials.new("kit_tree_bark")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.05, radius2=0.05, depth=1.0, matrix=Matrix.Translation((0, 0, 0.5)))
    trunk_mesh = bpy.data.meshes.new("kit_tree_trunk")
    bm.to_mesh(trunk_mesh)
    trunk = bpy.data.objects.new("kit_tree_trunk", trunk_mesh)
    trunk.data.materials.append(bark)
    # (Set off the file's origin, as a pack's variants stand side by side: set down where the place's tree was.)
    for o in (leaves, trunk):
        o.location.x += 5.0
    bpy.data.libraries.write(str(tmp_path / "kit_tree.blend"), {leaves, trunk}, fake_user=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # The place: one mesh of a trunk, two balls over it, and a pot with a ball in it.
    plant = bpy.data.materials.new("plant")
    concrete = bpy.data.materials.new("concrete")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.2, radius2=0.2, depth=4.0, matrix=Matrix.Translation((0, 0, 2.0)))
    for f in bm.faces:
        f.material_index = 0
    for at in ((0.0, 0.0, 4.5), (0.5, 0.3, 5.5), (6.0, 0.0, 1.2)):
        made = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0, matrix=Matrix.Translation(at))
        for f in {f for v in made["verts"] for f in v.link_faces}:
            f.material_index = 0
    made = bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((6.0, 0.0, 0.0)))
    for f in {f for v in made["verts"] for f in v.link_faces}:
        f.material_index = 1
    mesh = bpy.data.meshes.new("plants")
    bm.to_mesh(mesh)
    place = bpy.data.objects.new("plants", mesh)
    place.data.materials.append(plant)
    place.data.materials.append(concrete)
    coll = bpy.data.collections.new("place")
    bpy.context.scene.collection.children.link(coll)
    coll.objects.link(place)
    # (The place's mesh moved off by its object, as a place's file may keep it: read where it stands.)
    place.location.x = 2.0
    models = [
        {
            "name": "kit:tree",
            "file": str(tmp_path / "kit_tree.blend"),
            "objects": ["kit_tree_leaves", "kit_tree_trunk"],
            "kinds": ["tree"],
            "sizeM": [1.0, 0.1, 2.0],
        },
        {
            "name": "kit:bush",
            "file": str(tmp_path / "kit_tree.blend"),
            "objects": ["kit_tree_leaves"],
            "kinds": ["bush"],
            "sizeM": [1.0, 0.01, 1.0],
        },
    ]
    done = replace_plants(coll, models, camera_at=(0.0, -10.0, 1.5))
    assert sorted((d["model"], d["kind"]) for d in done) == [("kit:bush", "bush"), ("kit:tree", "tree")]
    # What is left of the place's mesh: the pot only.
    assert {place.data.materials[p.material_index].name for p in place.data.polygons} == {"concrete"}
    bpy.context.view_layer.update()
    kit = [o for o in coll.all_objects if o.get("nb_kit_plant") == "kit:tree"]
    assert len(kit) == 2
    pts = [o.matrix_world @ Vector(c) for o in kit for c in o.bound_box]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    # Standing where the trunk stood, about as tall as the tree was (from the trunk's foot to the crown's top: evenly
    # scaled to fit its box, stretched up to STRETCH on a side).
    assert abs(lo[2]) < 1e-3 and 6.5 / STRETCH - 0.05 < hi[2] < 6.5 + 1e-3 and lo[0] < 2.0 < hi[0]
    cut_leaves = next(o for o in kit if "leaves" in o.name)
    assert list(cut_leaves["nb_place_materials"]) == ["草"] and cut_leaves["nb_natural"] and cut_leaves["nb_leaves"]
    # (A model's own leaves: drawn each as the light finds it, develop.py; the wood beside them too is marked.)
    assert all(o["nb_own_leaves"] == 1.0 for o in kit)
    wood = next(o for o in kit if "trunk" in o.name)
    assert list(wood["nb_place_materials"]) == ["樹皮"]

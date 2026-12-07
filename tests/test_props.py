"""The small things set on a place's desks (props.py, blender/props.py)."""

from __future__ import annotations

from name_blockout import props as PR


def test_a_room_says_its_kind_by_its_words():
    assert PR.room_kind(["NEKTAR局長室", "nk_desk"]) == "office"
    assert PR.room_kind(["教室", "cl_desks"]) == "school"
    assert PR.room_kind(["叔母の家", "sofa"]) == "home"


def test_a_desk_gets_its_things_toward_its_front_and_a_row_is_not_one_desk_over_and_over():
    have = set(PR.PROP_WIDTH_M)
    # A desk 1.2 m along X, 0.6 m deep, its chair on its −Y side.
    top = PR.Top(centre=(0.0, 0.0, 0.75), size=(1.2, 0.6), front=(0.0, -1.0))
    placed = PR.arrange([top], "office", have)
    assert placed and all(p.centre[2] == 0.75 for p in placed)
    screen = next((p for p in placed if p.kind == "prop_screen"), None)
    if screen is not None:
        # Behind the middle (away from the chair), facing it.
        assert screen.centre[1] > 0.0 and screen.turn_deg == 0.0
    for p in placed:
        assert abs(p.centre[0]) <= 0.6 and abs(p.centre[1]) <= 0.3
    # A classroom's row of desks: not all alike, some bare.
    row = [PR.Top(centre=(x * 0.9, 2.0, 0.7), size=(0.6, 0.45), front=(0.0, 1.0)) for x in range(8)]
    kinds = [tuple(p.kind for p in PR.arrange([t], "school", have)) for t in row]
    assert () in kinds and any(kinds) and len(set(kinds)) >= 2
    # A top too small (a stool's) takes nothing; a kind the kit has not, nothing of it.
    assert PR.arrange([PR.Top(centre=(0, 0, 0.5), size=(0.3, 0.3), front=(0, -1))], "home", have) == []
    assert all(p.kind != "prop_screen" for p in PR.arrange([top], "office", have - {"prop_screen"}))


def test_the_desks_of_a_place_get_the_kits_things(tmp_path):
    import bmesh
    import bpy
    from mathutils import Vector

    from name_blockout.blender.props import dress_desks

    bpy.ops.wm.read_factory_settings(use_empty=True)
    # A model: a box 0.2 × 0.1 × 0.1 standing on its ground, saved as a .blend.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * 0.2, v.co.y * 0.1, (v.co.z + 0.5) * 0.1))
    mesh = bpy.data.meshes.new("book")
    bm.to_mesh(mesh)
    book = bpy.data.objects.new("book", mesh)
    path = tmp_path / "book.blend"
    bpy.data.libraries.write(str(path), {book})
    bpy.data.objects.remove(book)
    # A place: two desks in one mesh (tops at 0.72 m), in a classroom.
    coll = bpy.data.collections.new("教室")
    bpy.context.scene.collection.children.link(coll)
    bm = bmesh.new()
    for x in (0.0, 3.0):
        r = bmesh.ops.create_cube(bm, size=1.0)
        for v in r["verts"]:
            v.co = Vector((x + v.co.x * 0.6, v.co.y * 0.45, (v.co.z + 0.5) * 0.72))
    mesh = bpy.data.meshes.new("cl_desks")
    bm.to_mesh(mesh)
    desks = bpy.data.objects.new("cl_desks", mesh)
    coll.objects.link(desks)
    entry = {"file": str(path), "name": "kit:book", "objects": ["book"], "kinds": ["prop_books"], "sizeM": [0.2, 0.1, 0.1]}
    done = dress_desks(coll, [entry], (0.0, -4.0, 1.5))
    assert done and all(d["kind"] == "prop_books" for d in done)
    bpy.context.view_layer.update()
    small = [o for o in coll.all_objects if o.get("nb_prop")]
    assert small and all(o["nb_label"] == "本" for o in small)
    for o in small:
        z = min((o.matrix_world @ Vector(c)).z for c in o.bound_box)
        assert abs(z - 0.72) < 1e-3
        w = max((o.matrix_world @ Vector(c)).x for c in o.bound_box) - min((o.matrix_world @ Vector(c)).x for c in o.bound_box)
        d = max((o.matrix_world @ Vector(c)).y for c in o.bound_box) - min((o.matrix_world @ Vector(c)).y for c in o.bound_box)
        assert abs(max(w, d) - PR.PROP_WIDTH_M["prop_books"]) < 1e-3


def test_a_desks_own_things_on_its_top_are_kept_clear():
    # The director's desk: its top 0.8 × 2 m at 0.78 m, the place's own box for papers on it at 0.80 m.
    groups = [((0.0, 0.0, 0.78), (0.8, 2.0, 0.78)), ((0.2, 0.3, 0.8), (0.55, 0.8, 0.8))]
    tops = PR.own_tops(groups)
    assert len(tops) == 1 and tops[0][2] == [(0.2, 0.3, 0.55, 0.8)]
    lo, hi, taken = tops[0]
    top = PR.Top(centre=(0.4, 1.0, 0.78), size=(0.8, 2.0), front=(-1.0, 0.0), taken=tuple(taken))
    for p in PR.arrange([top], "office", set(PR.PROP_WIDTH_M)):
        assert not PR._overlap(p.centre[:2], p.width / 2, taken[0])

# SPDX-License-Identifier: GPL-3.0-or-later
"""A place's balls of leaves gathered into plants, and the kit's model chosen for each (plants.py)."""

from name_blockout.plants import STRETCH, Piece, choose, gather, indoor


def _p(i, lo, hi, leafy=True):
    return Piece(index=i, lo=lo, hi=hi, leafy=leafy)


def test_a_trunk_with_balls_over_it_is_a_tree_the_other_balls_bushes_and_pot_plants():
    pieces = [
        _p(0, (-0.25, -0.25, 0.0), (0.25, 0.25, 5.0)),  # a trunk: thin and upright
        _p(1, (-2.5, -2.5, 3.0), (2.5, 2.5, 7.0)),  # its crown's balls
        _p(2, (-2.0, -3.0, 4.0), (3.0, 2.0, 8.0)),
        _p(3, (10.0, 0.0, 0.0), (12.0, 2.0, 1.5)),  # a bush on the ground
        _p(4, (20.0, 0.0, 0.6), (21.2, 1.3, 1.3)),  # a pot plant's two balls, one over the other
        _p(5, (20.2, 0.2, 1.0), (21.0, 1.1, 1.9)),
        _p(6, (20.0, 0.0, 0.0), (21.3, 1.3, 0.6), leafy=False),  # its pot
        _p(7, (-50.0, -50.0, -0.1), (50.0, 50.0, 0.0)),  # a lawn: flat and wide, no plant
    ]
    plants = sorted(gather(pieces), key=lambda p: p.lo[0])
    assert [(p.kind, sorted(p.pieces)) for p in plants] == [("tree", [0, 1, 2]), ("bush", [3]), ("bush", [4, 5])]
    tree = plants[0]
    assert tree.lo == (-2.5, -3.0, 0.0) and tree.hi == (3.0, 2.5, 8.0)
    assert [p.kind for p in gather(pieces[3:6], indoor=True)] == ["houseplant", "houseplant"]
    assert indoor(["indoor_plants"]) and not indoor(["plants", "叔母の家"])


def test_a_trunk_beside_a_bush_is_not_its_tree():
    """A ball that does not stand over the trunk (or sits at its foot) is a bush of its own."""
    pieces = [_p(0, (-0.2, -0.2, 0.0), (0.2, 0.2, 4.0)), _p(1, (3.0, 3.0, 0.0), (5.0, 5.0, 1.5)), _p(2, (-1.0, -1.0, 0.0), (1.0, 1.0, 1.2))]
    assert sorted(p.kind for p in gather(pieces)) == ["bush", "bush"]


MODELS = [
    {"name": "kit:tall", "kinds": ["tree"], "sizeM": [1.5, 1.5, 2.0]},
    {"name": "kit:wide", "kinds": ["tree"], "sizeM": [4.0, 5.0, 3.2]},
    {"name": "kit:bush", "kinds": ["bush"], "sizeM": [1.5, 1.25, 1.7]},
    {"name": "kit:fern", "kinds": ["houseplant"], "sizeM": [1.0, 0.9, 0.43]},
    {"name": "kit:chair", "kinds": ["chair"], "sizeM": [0.5, 0.5, 0.9]},
]


def test_the_model_that_best_fills_the_plants_box_scaled_to_it_and_lighter_far_off():
    tall_tree = gather([_p(0, (-0.25, -0.25, 0.0), (0.25, 0.25, 4.0)), _p(1, (-2.0, -2.0, 3.0), (2.0, 2.0, 8.0))])[0]
    c = choose(tall_tree, MODELS, camera_at=(0.0, -10.0, 1.5))
    assert c.model["name"] == "kit:tall" and not c.far
    # Scaled to fill its box: evenly, and stretched up to STRETCH on a side.
    w, d, h = tall_tree.size
    size = [c.model["sizeM"][i] * c.scale[i] for i in range(3)] if c.quarter_turns % 2 == 0 else None
    assert size is None or (abs(size[0] - w) < 1e-6 and size[2] <= h + 1e-6)
    assert max(c.scale) <= min(c.scale) * STRETCH + 1e-9
    assert choose(tall_tree, MODELS, camera_at=(0.0, -40.0, 1.5)).far
    # A bush takes a bush (or a houseplant's leaves), never a tree or a chair; no model of its kind: none.
    bush = gather([_p(0, (10.0, 0.0, 0.0), (11.5, 1.2, 1.6))])[0]
    assert choose(bush, MODELS).model["name"] == "kit:bush"
    assert choose(bush, [m for m in MODELS if "tree" in m["kinds"]]) is None


def test_a_row_of_like_trees_is_not_one_model_over_and_over():
    models = [{"name": f"kit:t{i}", "kinds": ["tree"], "sizeM": [1.5 + 0.01 * i, 1.5, 2.0]} for i in range(3)]
    trees = [gather([_p(0, (x - 0.2, -0.2, 0.0), (x + 0.2, 0.2, 3.0)), _p(1, (x - 2, -2, 2.5), (x + 2, 2, 7))])[0] for x in range(0, 60, 6)]
    assert len({choose(t, models).model["name"] for t in trees}) > 1
    # …and the same tree the same model each time.
    assert choose(trees[3], models) == choose(trees[3], models)


def test_a_plant_the_camera_stands_in_is_in_the_way():
    from name_blockout.plants import CAMERA_CLEAR_M, in_the_way

    tree = gather([_p(0, (-0.25, -0.25, 0.0), (0.25, 0.25, 4.0)), _p(1, (-2.0, -2.0, 3.0), (2.0, 2.0, 8.0))])[0]
    assert in_the_way(tree, (0.5, 0.5, 0.1))  # under its crown
    assert in_the_way(tree, (2.0 + CAMERA_CLEAR_M - 0.1, 0.0, 1.5))  # just by it
    assert not in_the_way(tree, (2.0 + CAMERA_CLEAR_M + 0.1, 0.0, 1.5))
    assert not in_the_way(tree, (0.0, 0.0, 9.0))  # over it
    assert not in_the_way(tree, None)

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


def test_a_model_made_many_times_its_size_counts_for_less_and_is_told():
    from name_blockout.plants import BLOWN_UP, told

    # A garden's 12 m tree: a 2 m shrub of the very same shape would be made 6 times its size; a 4.5 m tree whose
    # shape fills the box a little less well is made 2.7 times, and is the one set down.
    tall = gather([_p(0, (-0.3, -0.3, 0.0), (0.3, 0.3, 6.0)), _p(1, (-3.0, -3.0, 4.0), (3.0, 3.0, 12.0))])[0]
    models = [
        {"name": "kit:shrub", "kinds": ["tree"], "sizeM": [1.0, 1.0, 2.0]},
        {"name": "kit:small_tree", "kinds": ["tree"], "sizeM": [2.9, 2.9, 4.5]},
    ]
    assert all(choose(tall, models, camera_at=(x, 0.0, 1.5)).model["name"] == "kit:small_tree" for x in (-30.0, -8.0, 9.0))
    # A plant its own size keeps the model that fills it best, whatever larger ones there are.
    low = gather([_p(0, (-0.1, -0.1, 0.0), (0.1, 0.1, 1.0)), _p(1, (-0.5, -0.5, 0.6), (0.5, 0.5, 2.0))])[0]
    assert choose(low, models).model["name"] == "kit:shrub"
    # The check tells those still made more than BLOWN_UP times their size (the kit has none that size).
    done = [
        {"model": "kit:shrub", "kind": "tree", "boxM": [[0, 0, 0], [6, 6, 12]], "scale": 6.0},
        {"model": "kit:small_tree", "kind": "tree", "boxM": [[0, 0, 0], [6, 6, 12]], "scale": 2.67},
        {"model": "kit:shrub", "kind": "bush", "boxM": [[0, 0, 0], [1, 1, 2]], "scale": 1.0},
        {"model": None, "kind": "tree", "boxM": [[0, 0, 0], [6, 6, 12]], "out": "camera"},
    ]
    said = told(done)
    assert said["set"] == 3 and said["largestScale"] == 6.0 and said["blownUpCount"] == 2
    assert [b["model"] for b in said["blownUp"]] == ["kit:shrub", "kit:small_tree"] and said["blownUp"][0]["tallM"] == 12.0
    assert BLOWN_UP == 2.0 and told([done[2]]) == {"set": 1, "largestScale": 1.0} and told([done[3]]) == {}


def test_a_hedge_of_balls_is_a_row_of_bushes_not_one():
    """Seven balls 0.9 m across, 0.6 m apart: a box 4.5 m long and 0.9 m deep is five bushes side by side, every ball
    in one of them; three balls in a clump are one bush still."""
    hedge = [_p(i, (9.15 + i * 0.6, -3.05, 0.0), (10.05 + i * 0.6, -2.15, 0.9)) for i in range(7)]
    row = sorted(gather(hedge), key=lambda p: p.lo[0])
    assert [p.kind for p in row] == ["bush"] * 5
    assert sorted(i for p in row for i in p.pieces) == list(range(7))
    assert row[0].lo == (9.15, -3.05, 0.0) and row[-1].hi == (13.65, -2.15, 0.9)
    assert all(abs(a.hi[0] - b.lo[0]) < 1e-9 and abs(a.size[0] - 0.9) < 1e-9 for a, b in zip(row, row[1:]))
    # Along Y as well.
    assert len(gather([_p(i, (0.0, i * 0.6, 0.0), (0.9, 0.9 + i * 0.6, 0.9)) for i in range(7)])) == 5
    clump = [_p(0, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)), _p(1, (0.5, 0.2, 0.0), (1.5, 1.2, 1.0)), _p(2, (0.3, 0.6, 0.0), (1.3, 1.6, 1.2))]
    assert len(gather(clump)) == 1

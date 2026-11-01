import numpy as np

from engine.ml.cv import spatial_block_ids, evaluate_spatial_cv


def test_spatial_blocks_are_20_degree_and_holdout_groups_do_not_overlap():
    lat = np.array([1.0, 1.5, 21.0, -21.0])
    lon = np.array([1.0, 19.0, 1.0, 1.0])
    blocks = spatial_block_ids(lat, lon, block_degrees=20)
    assert blocks[0] == blocks[1]
    assert blocks[0] != blocks[2]
    assert blocks[0] != blocks[3]


def test_spatial_cv_returns_top_k_recall_and_auc_on_held_out_blocks():
    # Each positive has a distinct spatial block; a signal feature should rank it above noise.
    n = 120
    lat = np.repeat(np.arange(6) * 20.0 + 1, 20)
    lon = np.tile(np.repeat(np.arange(4) * 20.0 + 1, 5), 6)
    X = np.random.default_rng(12).normal(size=(n, 2))
    positive_rows = np.array([0, 20, 40, 60, 80, 100])
    X[positive_rows, 0] = 4.0
    result = evaluate_spatial_cv(X, lat, lon, positive_rows, block_degrees=20, seed=9)

    assert result.fold_count >= 2
    assert set(result.recall_top_k) == {5, 10, 20}
    assert all(0 <= value <= 1 for value in result.recall_top_k.values())
    assert 0 <= result.auc <= 1

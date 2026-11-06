import numpy as np

from engine.ml.cv import spatial_block_ids, evaluate_spatial_cv, top_k_recall, cv_training_rows, predict_in_batches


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
    assert result.recall_top_k[5] <= result.recall_top_k[10] <= result.recall_top_k[20]
    assert result.auc > 0.5
    assert result.evaluated_cell_count == n


def test_top_k_recall_breaks_zero_score_ties_without_promoting_every_positive():
    scores = np.array([0.0] * 90 + [1.0] * 10)
    positive = np.array([True] * 27 + [False] * 63 + [True] * 10)
    recall = top_k_recall(scores, positive, 10, seed=13)
    assert recall == 10 / 37


def test_top_k_recall_selects_exact_k_when_every_score_is_tied():
    scores = np.zeros(100, dtype=np.float32)
    positive = np.zeros(100, dtype=bool)
    positive[:10] = True

    recall = top_k_recall(scores, positive, 10, seed=13)

    assert recall == 0.2


def test_cv_training_rows_exclude_ez_buffer_and_adjacent_blocks():
    lat = np.array([1.0, 1.2, 21.0, 41.0])
    lon = np.array([1.0, 1.2, 1.0, 1.0])
    positives = np.array([0])
    exclusion = np.array([True, True, False, False])
    rows = cv_training_rows(lat, lon, positives, test_block=spatial_block_ids(lat, lon)[0],
                            exclusion_mask=exclusion, block_degrees=20)
    np.testing.assert_array_equal(rows, [3])


def test_cv_population_predictions_are_bounded_batches():
    class RecordingModel:
        max_rows = 0

        def predict(self, rows):
            self.max_rows = max(self.max_rows, len(rows))
            return np.full(len(rows), rows[:, 0], dtype=np.float32)

    model = RecordingModel()
    X = np.arange(23, dtype=np.float32).reshape(-1, 1)
    np.testing.assert_array_equal(predict_in_batches(model, X, batch_size=7), X[:, 0])
    assert model.max_rows <= 7

import numpy as np

from engine.ml.pu import fit_pu, corrected_probability


def test_elkan_noto_probability_is_corrected_and_clipped():
    np.testing.assert_allclose(corrected_probability([0.0, 0.25, 0.8], c=0.5), [0.0, 0.5, 1.0])


def test_fit_pu_uses_calibration_positives_and_caps_unlabelled_sample():
    rng = np.random.default_rng(11)
    positives = rng.normal(2, 0.3, (40, 2))
    unlabelled = rng.normal(0, 1, (400, 2))
    model = fit_pu(positives, unlabelled, feature_names=("a", "b"), max_unlabelled=35,
                   random_state=7, n_estimators=20)

    assert model.c == model.calibration_mean
    assert 0 < model.c <= 1
    assert model.calibration_count == 40
    assert model.estimator.class_weight is None
    assert model.unlabelled_count == 35
    assert model.predict(positives).shape == (40,)
    assert np.all((model.predict(positives) >= 0) & (model.predict(positives) <= 1))


def test_synthetic_positive_unlabelled_data_hides_a_known_fraction_of_positives():
    rng = np.random.default_rng(31)
    all_positives = rng.normal(2.5, 0.2, (100, 1))
    background = rng.normal(-1.0, 0.6, (300, 1))
    labelled = all_positives[:20]
    # 80% of actual positives are hidden in the unlabelled population.
    unlabelled = np.concatenate((all_positives[20:], background))
    model = fit_pu(labelled, unlabelled, feature_names=("signal",), max_unlabelled=400,
                   random_state=5, n_estimators=80)

    assert model.unlabelled_count == 380
    assert float(model.predict(all_positives).mean()) > float(model.predict(background).mean())
    assert model.calibration_count == len(labelled)


def test_realistic_imbalance_avoids_binary_probability_collapse():
    rng = np.random.default_rng(42)
    n_pos = 50
    n_unlabelled = 10_000
    positives = rng.normal(loc=0.8, scale=1.0, size=(n_pos, 4)).astype(np.float32)
    unl_neg = rng.normal(loc=0.0, scale=1.0, size=(n_unlabelled - 500, 4)).astype(np.float32)
    unl_pos = rng.normal(loc=0.8, scale=1.0, size=(500, 4)).astype(np.float32)
    unlabelled = np.vstack([unl_neg, unl_pos])

    model = fit_pu(positives, unlabelled, feature_names=("f0", "f1", "f2", "f3"),
                   max_unlabelled=n_unlabelled, random_state=42)
    preds = model.predict(unlabelled)

    zeros = np.mean(preds == 0.0)
    ones = np.mean(preds == 1.0)
    extreme_fraction = zeros + ones

    assert extreme_fraction < 0.25, f"Extreme fraction {extreme_fraction:.3f} >= 0.25 (collapse)"
    assert len(np.unique(preds)) >= 100, f"Too few distinct values ({len(np.unique(preds))})"


def test_predictions_are_monotone_in_planted_signal():
    rng = np.random.default_rng(42)
    positives = rng.normal(loc=1.0, scale=0.8, size=(50, 1)).astype(np.float32)
    unlabelled = np.concatenate([
        rng.normal(loc=-1.0, scale=0.8, size=(9500, 1)),
        rng.normal(loc=1.0, scale=0.8, size=(500, 1)),
    ]).astype(np.float32)

    model = fit_pu(positives, unlabelled, feature_names=("signal",),
                   max_unlabelled=10_000, random_state=42)
    grid = np.linspace(-2.0, 2.0, 30).reshape(-1, 1).astype(np.float32)
    preds = model.predict(grid)

    assert float(np.mean(preds[-10:])) > float(np.mean(preds[:10]))
    from scipy.stats import spearmanr
    corr, _ = spearmanr(grid[:, 0], preds)
    assert corr > 0.85, f"Spearman correlation {corr:.3f} <= 0.85"

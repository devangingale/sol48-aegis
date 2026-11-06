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

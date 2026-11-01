from engine.score.sweep import sweep


def test_insensitive_when_topk_unchanged():
    report = sweep("roughness_max_m", [15, 25, 50], lambda _p, _v: ["a", "b", "c"], top_k=2)
    assert report.insensitive
    assert report.jaccard_vs_base == [1.0, 1.0, 1.0]


def test_baseline_order_is_clipped_to_top_k():
    report = sweep("min_separation_km", [75, 100, 150], lambda _p, _v: ["a", "b", "c"],
                   top_k=2, base_top_k=["a", "b", "c", "d"])
    assert report.insensitive
    assert report.jaccard_vs_base == [1.0, 1.0, 1.0]

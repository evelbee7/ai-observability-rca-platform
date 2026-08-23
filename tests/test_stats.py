from rca_common import stats


def test_mean_and_stdev():
    assert stats.mean([1.0, 2.0, 3.0]) == 2.0
    assert stats.stdev([2.0, 2.0, 2.0]) == 0.0
    assert stats.stdev([0.0, 2.0]) == 1.0
    assert stats.mean([]) == 0.0


def test_zscore_last_detects_spike():
    series = [100.0, 102.0, 99.0, 101.0, 98.0, 103.0, 100.0, 99.0, 101.0, 100.0, 1000.0]
    result = stats.zscore_last(series)
    assert result is not None
    mean, _sigma, z = result
    assert 98.0 < mean < 103.0
    assert z > 3.0


def test_zscore_last_returns_none_on_flat_baseline():
    assert stats.zscore_last([5.0, 5.0, 5.0]) is None
    assert stats.zscore_last([1.0, 2.0]) is None  # too short


def test_ewma_converges():
    smoothed = stats.ewma([0.0] + [100.0] * 8, alpha=0.5)
    assert smoothed[0] == 0.0
    assert smoothed[1] == 50.0
    assert smoothed[-1] > 99.0


def test_error_rate_rule():
    # recent 0.5 vs baseline 0.01, jump 0.15, floor 0.10 -> anomalous
    assert stats.error_rate_is_anomalous(0.5, 0.01, 0.15, 0.10)
    # small absolute increase below both thresholds -> fine
    assert not stats.error_rate_is_anomalous(0.05, 0.03, 0.15, 0.10)
    # above the floor but within the baseline jump -> fine
    assert not stats.error_rate_is_anomalous(0.12, 0.05, 0.15, 0.10)
    # strong jump that also clears the floor -> anomalous
    assert stats.error_rate_is_anomalous(0.40, 0.05, 0.15, 0.10)

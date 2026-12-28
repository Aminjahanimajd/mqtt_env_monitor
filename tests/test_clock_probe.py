import pytest

from lab.clock_probe import estimate, interval


def test_interval_intersection():
    assert interval([(10, 13, 12), (15, 17, 16)]) == (1, 2)
    assert estimate([(0, 2, 1)], [(0, 5, 1)]) == (2, 4)
    with pytest.raises(ValueError):
        interval([(0, 1, 1), (3, 7, 4)])
    with pytest.raises(ValueError):
        interval([])

import pytest
from anpr_core.intervals import lower_bound, upper_bound


def test_the_plan_s_reader_guard_numbers() -> None:
    assert upper_bound(6, 400) == pytest.approx(0.0294, abs=0.0002)  # 6 wrong of 400 pass 3%
    assert upper_bound(7, 400) == pytest.approx(0.0326, abs=0.0002)  # 7 fail


def test_zero_events_give_the_rule_of_three() -> None:
    assert upper_bound(0, 150) == pytest.approx(0.0198, abs=0.0002)  # the plan's 1.98% at n=150
    assert upper_bound(0, 160) == pytest.approx(0.0186, abs=0.0002)  # recall bound, 0 of 160 lost


def test_recall_bound_at_160_near_fronts() -> None:
    assert upper_bound(1, 160) == pytest.approx(0.0293, abs=0.0003)  # 1 lost passes the 3% bound
    assert upper_bound(2, 160) == pytest.approx(0.039, abs=0.0005)  # 2 lost fails it


def test_lower_bound_mirrors_the_upper_bound() -> None:
    assert lower_bound(97, 100) == pytest.approx(0.9227, abs=0.002)  # plan: about 92%
    assert lower_bound(0, 10) == 0.0
    assert upper_bound(10, 10) == 1.0
    assert lower_bound(10, 10) == pytest.approx(0.7411, abs=0.001)


def test_bounds_hold_the_estimate() -> None:
    for k in range(0, 21):
        assert lower_bound(k, 20) <= k / 20 <= upper_bound(k, 20)


@pytest.mark.parametrize(("k", "n"), [(-1, 10), (11, 10), (0, 0)])
def test_nonsense_counts_are_refused(k: int, n: int) -> None:
    with pytest.raises(ValueError, match="need 0 <= k <= n"):
        upper_bound(k, n)


def test_confidence_must_be_a_real_level() -> None:
    with pytest.raises(ValueError, match="confidence"):
        upper_bound(1, 10, 1.0)

"""Exact binomial bounds (Clopper-Pearson), with no outside package.

Every claim in the training plan is a bound like this one: "at most k wrong of n" turned into the
largest (or smallest) true rate that still explains it at the given confidence.
"""

from __future__ import annotations

from math import comb

_STEPS = 60  # bisection steps: far finer than any rate a person reads


def _at_most(n: int, k: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    return sum(comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def _check(k: int, n: int, confidence: float) -> None:
    if n < 1 or not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n and n >= 1, got k={k}, n={n}")
    if not 0.5 <= confidence < 1.0:
        raise ValueError("confidence must be in [0.5, 1)")


def upper_bound(k: int, n: int, confidence: float = 0.95) -> float:
    """One-sided upper bound on the true rate after `k` events in `n` tries."""
    _check(k, n, confidence)
    if k == n:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(_STEPS):
        middle = (low + high) / 2
        if _at_most(n, k, middle) > 1.0 - confidence:
            low = middle
        else:
            high = middle
    return high


def lower_bound(k: int, n: int, confidence: float = 0.95) -> float:
    """One-sided lower bound on the true rate after `k` events in `n` tries."""
    _check(k, n, confidence)
    if k == 0:
        return 0.0
    return 1.0 - upper_bound(n - k, n, confidence)

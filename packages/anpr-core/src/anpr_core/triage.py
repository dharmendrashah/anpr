"""Decide which images a person should look at first, and which AI labels can be trusted."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from anpr_core.labels import Annotation

# An image with no AI box might hide a missed object, so it is worth a look, but less than an
# image whose boxes the model itself is unsure about.
NO_PROPOSAL_PRIORITY = 0.6

_BUCKETS = 10_000


def review_priority(proposals: Sequence[Annotation]) -> float:
    """Higher means review sooner. The least confident box decides.

    A box with no confidence counts as completely unsure.
    """
    if not proposals:
        return NO_PROPOSAL_PRIORITY
    least_confident = min(p.confidence if p.confidence is not None else 0.0 for p in proposals)
    return 1.0 - least_confident


def can_auto_accept(proposals: Sequence[Annotation], *, min_confidence: float = 0.9) -> bool:
    """True when the AI boxes are good enough to use without a person.

    Every box must reach the threshold. An image with no boxes is never auto-accepted, because
    "nothing found" is exactly where a model misses things.
    """
    if not 0.0 < min_confidence <= 1.0:
        raise ValueError("min_confidence must be in (0, 1]")
    if not proposals:
        return False
    return all(p.confidence is not None and p.confidence >= min_confidence for p in proposals)


def is_audit_sample(image_id: str, *, fraction: float, seed: str = "audit-v1") -> bool:
    """Pick a stable random share of auto-accepted images for a person to double-check."""
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("fraction must be between 0 and 1")
    digest = hashlib.sha1(f"{seed}:{image_id}".encode(), usedforsecurity=False).digest()
    return int.from_bytes(digest[:4], "big") % _BUCKETS < fraction * _BUCKETS

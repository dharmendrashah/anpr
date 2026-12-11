"""One filter for captures. The list and the analytics page both go through it, so they agree."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from anpr_core.edge import (
    CaptureOutcome,
    EdgeDecision,
    EdgeEvent,
    VerificationStatus,
    look_reasons,
    parse_time,
)
from anpr_core.oman import oman_date
from pydantic import BaseModel

TWIN_SECONDS = 120  # the gate's other camera sees the same truck within this time
TWIN_PAD = timedelta(seconds=TWIN_SECONDS)  # read this much around a window to judge its twins


class View(str, Enum):
    ALL = "all"
    NEEDS_LOOK = "needs-look"
    CHECKED = "checked"
    WRONG = "wrong"
    AUDIT = "audit"  # the accepted reads a person types blind, one truck per day


class BackendGroup(str, Enum):
    """What the backend said, one value per capture. `NONE` means it was never asked."""

    FOUND = "found"
    NOT_FOUND = "not_found"
    REJECTED = "rejected"
    ERROR = "error"
    SKIPPED = "skipped"
    NONE = "none"


class EventCounts(BaseModel):
    """How many captures each view holds, for the other filters already applied."""

    all: int
    needs_look: int
    checked: int
    wrong: int  # checked, and the device had got it wrong
    audit: int = 0  # accepted trucks to audit: one per plate per Oman day, with a stored picture
    audit_checked: int = 0  # of those, how many a person has checked
    audit_wrong: int = 0  # of the checked, how many the device had not got right


@dataclass(frozen=True)
class FilterSpec:
    """What to keep. A field left as None does not filter. `[start, end)` is in UTC."""

    start: datetime | None = None
    end: datetime | None = None
    device: str | None = None
    camera: str | None = None
    decision: frozenset[EdgeDecision] | None = None
    backend: frozenset[BackendGroup] | None = None
    version: frozenset[int | None] | None = None  # None inside the set: no version was known
    release: frozenset[str] | None = None  # "" inside the set: no release was known
    reason: str | None = None  # one of LOOK_REASONS: unchecked captures with that reason
    # Checked fronts nobody has said are close enough or too far (the exam needs the answer).
    near_unanswered: bool = False
    # Only captures a person checked whose training image is one of these (the exam's images).
    only_images: frozenset[str] | None = None
    view: View = View.ALL
    q: str = ""
    hide_twins: bool = False


@dataclass(frozen=True)
class Filtered:
    events: list[EdgeEvent]  # in the view, in the order they came
    counts: EventCounts  # for every filter except the view
    twins: dict[str, str]  # twin id to the id of the capture it repeats


def backend_group(event: EdgeEvent) -> BackendGroup:
    if event.verification is None:
        return BackendGroup.NONE
    return {
        VerificationStatus.VERIFIED: BackendGroup.FOUND,
        VerificationStatus.NOT_FOUND: BackendGroup.NOT_FOUND,
        VerificationStatus.REJECTED: BackendGroup.REJECTED,
        VerificationStatus.ERROR: BackendGroup.ERROR,
        VerificationStatus.SKIPPED: BackendGroup.SKIPPED,
    }[event.verification.status]


def audit_ids(events: Iterable[EdgeEvent], twins: dict[str, str]) -> set[str]:
    """The captures an audit covers: per plate and Oman day, the first accepted read.

    A repeat of one truck on one day is one unit (the plan counts one truck per day). A twin is the
    other camera seeing the same truck, so it is never a unit of its own. A capture with no
    stored picture cannot be typed from, so it is left out.
    """
    first: dict[tuple[str, object], EdgeEvent] = {}
    for event in events:
        if event.decision is not EdgeDecision.READ or not event.digits or event.id in twins:
            continue
        if not event.image_uploaded:
            continue
        key = (f"{event.digits}{event.letters or ''}", oman_date(parse_time(event.captured_at)))
        kept = first.get(key)
        if kept is None or (event.captured_at, event.id) < (kept.captured_at, kept.id):
            first[key] = event
    return {e.id for e in first.values()}


def _wrong(event: EdgeEvent) -> bool:
    return event.review is not None and event.review.outcome is not CaptureOutcome.RIGHT


def in_view(event: EdgeEvent, view: View) -> bool:
    if view is View.NEEDS_LOOK:
        return bool(look_reasons(event))
    if view is View.CHECKED:
        return event.review is not None
    if view is View.WRONG:
        return event.review is not None and event.review.outcome is not CaptureOutcome.RIGHT
    return True


STORED = "%Y-%m-%dT%H:%M:%SZ"
STORED_PAD = timedelta(days=1)  # captured_at is the gate's clock and may carry an offset


def stored_bounds(start: datetime | None, end: datetime | None) -> tuple[str | None, str | None]:
    """A superset of `[start, end)` as the strings captured_at is stored in, for a storage query.

    The strings sort in time order only when they share an offset, so the query is padded by a day
    and the caller cuts the exact window with `captured_within`.
    """

    def text(moment: datetime) -> str:
        return moment.astimezone(timezone.utc).strftime(STORED)

    return (
        None if start is None else text(start - STORED_PAD),
        None if end is None else text(end + STORED_PAD),
    )


def captured_within(event: EdgeEvent, start: datetime | None, end: datetime | None) -> bool:
    at = parse_time(event.captured_at)
    return (start is None or at >= start) and (end is None or at < end)


def newest_first(events: Iterable[EdgeEvent]) -> list[EdgeEvent]:
    return sorted(events, key=lambda e: (parse_time(e.captured_at), e.id), reverse=True)


def read_bounds(spec: FilterSpec) -> tuple[datetime | None, datetime | None]:
    """The window to read so the twins at its edges are judged right."""
    return (
        None if spec.start is None else spec.start - TWIN_PAD,
        None if spec.end is None else spec.end + TWIN_PAD,
    )


def _seconds_between(earlier: datetime, later: datetime) -> float:
    return (later - earlier).total_seconds()


def find_twins(events: Iterable[EdgeEvent]) -> dict[str, str]:
    """Captures of a truck the gate's other camera reported first: id to that first id.

    Events are swept in time order. A first stays in the index for 120 s, so each event is only
    compared with the few firsts that can still be its twin.
    """
    timed = sorted(((parse_time(e.captured_at), e) for e in events), key=lambda p: (p[0], p[1].id))
    firsts: dict[tuple[str, str], deque[tuple[datetime, EdgeEvent]]] = {}
    twins: dict[str, str] = {}
    for at, event in timed:
        if not event.digits:
            continue
        recent = firsts.setdefault((event.gate, event.digits), deque())
        while recent and _seconds_between(recent[0][0], at) > TWIN_SECONDS:
            recent.popleft()
        first = next(
            (
                f
                for _, f in recent
                if (f.device_id, f.camera_id) != (event.device_id, event.camera_id)
            ),
            None,
        )
        if first is None:
            recent.append((at, event))
        else:
            twins[event.id] = first.id
    return twins


def _front_without_near_answer(event: EdgeEvent) -> bool:
    review = event.review
    return (
        review is not None
        and review.outcome is not CaptureOutcome.NOT_FRONT
        and review.near_enough is None
    )


def apply_filters(events: Sequence[EdgeEvent], spec: FilterSpec) -> Filtered:
    """Keep the captures `spec` asks for. `events` should come from `read_bounds(spec)`."""
    twins = find_twins(events)
    kept = [e for e in events if captured_within(e, spec.start, spec.end)]
    if spec.hide_twins:
        kept = [e for e in kept if e.id not in twins]
    if spec.device is not None:
        kept = [e for e in kept if e.device_id == spec.device]
    if spec.camera is not None:
        kept = [e for e in kept if e.camera_id == spec.camera]
    if spec.decision is not None:
        kept = [e for e in kept if e.decision in spec.decision]
    if spec.backend is not None:
        kept = [e for e in kept if backend_group(e) in spec.backend]
    if spec.version is not None:
        kept = [e for e in kept if e.settings_version in spec.version]
    if spec.release is not None:
        kept = [e for e in kept if e.release_version in spec.release]
    if spec.reason is not None:
        kept = [e for e in kept if spec.reason in look_reasons(e)]
    if spec.only_images is not None:
        kept = [e for e in kept if e.review and e.review.image_id in spec.only_images]
    if spec.near_unanswered:
        kept = [e for e in kept if _front_without_near_answer(e)]
    if spec.q.strip():
        needle = re.sub(r"[\s\-]", "", spec.q).upper()
        kept = [e for e in kept if needle in f"{e.digits or ''}{e.letters or ''}"]
    audit = audit_ids(kept, twins)
    audited = [e for e in kept if e.id in audit]
    counts = EventCounts(
        all=len(kept),
        needs_look=sum(bool(look_reasons(e)) for e in kept),
        checked=sum(e.review is not None for e in kept),
        wrong=sum(
            e.review is not None and e.review.outcome is not CaptureOutcome.RIGHT for e in kept
        ),
        audit=len(audited),
        audit_checked=sum(e.review is not None for e in audited),
        audit_wrong=sum(_wrong(e) for e in audited),
    )
    if spec.view is View.AUDIT:
        return Filtered(audited, counts, twins)
    return Filtered([e for e in kept if in_view(e, spec.view)], counts, twins)

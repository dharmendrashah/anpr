"""One list for the Check page: gate captures and the pictures that came from no capture."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from anpr_core.capture_filter import EventCounts
from anpr_core.check_list import (
    GATE_ONLY,
    GATE_ONLY_SORTS,
    PICTURE_ONLY,
    SOURCES,
    CheckRow,
    gate_row,
    merged,
    picture_counts,
    picture_row,
    pictures,
)
from anpr_core.edge import EdgeEvent, look_reasons, parse_time
from anpr_core.image_query import QUEUE_NAMES, ImageQuery
from anpr_core.records import ImageRecord, image_id_for
from anpr_hub.capture_query import MAX_ANALYTICS_DAYS as MAX_LIST_DAYS
from anpr_hub.capture_query import window
from anpr_hub.edge_api import MAX_EVENT_PAGE, EdgeService, EventView
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]
SIGNING_THREADS = 8
DEFAULT_GATE_HOURS = "168"  # with no period given, gate captures of the last week


class CheckCounts(BaseModel):
    """How many rows each view holds, for the other filters already applied."""

    all: int
    needs_look: int
    checked: int
    wrong: int
    audit: int


class CheckItem(CheckRow):
    event: EventView | None = None  # a gate capture: everything the capture list shows


class CheckPage(BaseModel):
    total: int
    items: list[CheckItem]
    counts: CheckCounts


def _sum(gate: EventCounts | None, picture: Mapping[str, int] | None) -> CheckCounts:
    def total(gate_value: int, view: str) -> int:
        return gate_value + (picture or {}).get(view, 0)

    zero = EventCounts(all=0, needs_look=0, checked=0, wrong=0)
    g = gate or zero
    return CheckCounts(
        all=total(g.all, "all"),
        needs_look=total(g.needs_look, "needs-look"),
        checked=total(g.checked, "checked"),
        wrong=total(g.wrong, "wrong"),
        audit=total(g.audit, "audit"),
    )


class CheckService:
    def __init__(self, edge: EdgeService) -> None:
        self._edge = edge

    def routes(self) -> list[_Route]:
        return [("GET", re.compile(r"/api/edge/check"), self._list, "admin")]

    def _list(self, request: Request) -> Response:
        query = dict(request.query)
        source = query.get("source", "all")
        if source not in SOURCES:
            raise HttpError(422, f"source must be one of {list(SOURCES)}")
        queue = query.get("queue") or None
        if queue is not None and queue not in QUEUE_NAMES:
            raise HttpError(422, f"unknown queue {queue!r}")
        if query.get("rear") not in (None, "", "true"):
            raise HttpError(422, "rear can only be true")
        limit, offset = _page(query)
        only_gate = any(k in query for k in GATE_ONLY) or query.get("sort") in GATE_ONLY_SORTS
        only_pictures = any(query.get(k) for k in PICTURE_ONLY)
        if only_gate and only_pictures:
            raise HttpError(422, "these filters cannot be used together: one is for captures only")
        with_gate = source != "pictures" and not only_pictures
        with_pictures = source != "gate" and not only_gate and self._edge.records is not None
        if source == "gate" and only_pictures:
            raise HttpError(422, "queue and rear only apply to pictures")
        if source == "pictures" and only_gate:
            raise HttpError(422, "that filter only applies to gate captures")

        rows: list[CheckRow] = []
        links: dict[str, str] = {}  # row id -> the stored file behind it
        captures: dict[str, EdgeEvent] = {}
        twins: dict[str, str] = {}
        known: dict[str, ImageRecord] = {}
        counts_gate: EventCounts | None = None
        if with_gate:
            hours_given = "hours" in query or "from" in query
            gate_query = query if hours_given else {**query, "hours": DEFAULT_GATE_HOURS}
            events, counts_gate, twins = self._edge.select_events(gate_query)
            known = {r.id: r for r in self._edge.records.list()} if self._edge.records else {}
            blind_view = query.get("view") == "audit"
            for event in events:
                image = known.get(image_id_for(event.image_uri)) if event.image_uri else None
                blind = blind_view and event.review is None
                rows.append(gate_row(event, look_reasons(event), image, blind))
                captures[event.id] = event
                if event.image_uploaded and event.image_uri is not None:
                    links[f"gate:{event.id}"] = event.image_uri

        counts_pictures: dict[str, int] | None = None
        if with_pictures and self._edge.records is not None:
            records = self._edge.records.list()
            image_query = ImageQuery(
                device=query.get("device"),
                q=query.get("q"),
                rear=True if query.get("rear") == "true" else None,
            )
            bounds = self._bounds(query)
            chosen = pictures(records, query.get("view", "all"), image_query, queue, bounds)
            counts_pictures = picture_counts(records, image_query, bounds)
            for record in chosen:
                rows.append(picture_row(record))
                links[f"picture:{record.id}"] = record.uri

        if query.get("sort") not in GATE_ONLY_SORTS:
            rows = merged(rows, query.get("sort") == "oldest")
        page = rows[offset : offset + limit]
        with ThreadPoolExecutor(max_workers=SIGNING_THREADS) as pool:
            signed = list(
                pool.map(lambda row: self._item(row, links, captures, twins, known), page)
            )
        result = CheckPage(total=len(rows), items=signed, counts=_sum(counts_gate, counts_pictures))
        return Response(200, result.model_dump(mode="json"))

    def _item(
        self,
        row: CheckRow,
        links: Mapping[str, str],
        captures: Mapping[str, EdgeEvent],
        twins: Mapping[str, str],
        known: Mapping[str, ImageRecord],
    ) -> CheckItem:
        item = CheckItem(**row.model_dump())
        uri = links.get(f"{row.kind}:{row.id}")
        link = self._edge.url_signer.sign(uri) if uri is not None else None
        event = captures.get(row.id) if row.kind == "gate" and not row.blind else None
        view = self._edge.event_view(event, twins, known) if event is not None else None
        return item.model_copy(update={"image_url": link, "event": view})

    def _bounds(self, query: Mapping[str, str]) -> tuple[datetime | None, datetime | None] | None:
        if "hours" not in query and "from" not in query:
            return None
        return window(query, parse_time(self._edge.clock()), MAX_LIST_DAYS)


def _page(query: Mapping[str, str]) -> tuple[int, int]:
    try:
        limit = int(query.get("limit", str(MAX_EVENT_PAGE)))
        offset = int(query.get("offset", "0"))
    except ValueError as error:
        raise HttpError(422, "limit and offset must be whole numbers") from error
    if not 1 <= limit <= MAX_EVENT_PAGE or offset < 0:
        raise HttpError(422, f"limit must be 1 to {MAX_EVENT_PAGE} and offset not negative")
    return limit, offset

"""What the backend passed: counts and times over every capture in the period, not one page."""

from __future__ import annotations

import re
from collections.abc import Callable

from anpr_core.passed import summarise
from anpr_hub.check_api import DEFAULT_GATE_HOURS
from anpr_hub.edge_api import EdgeService
from anpr_hub.http import Request, Response

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]
# The filters that choose which captures are counted. The backend answer, the view and the order
# are left out on purpose: the page counts passes and the captures they are measured against.
SUMMARY_FILTERS = ("device", "camera", "q", "hours", "from", "to", "release", "version")


class PassedService:
    def __init__(self, edge: EdgeService) -> None:
        self._edge = edge

    def routes(self) -> list[_Route]:
        return [("GET", re.compile(r"/api/edge/passed"), self._summary, "admin")]

    def _summary(self, request: Request) -> Response:
        query = {k: v for k, v in request.query.items() if k in SUMMARY_FILTERS}
        if "hours" not in query and "from" not in query:
            query["hours"] = DEFAULT_GATE_HOURS
        summary = summarise(self._edge.window_events(query))
        return Response(200, summary.model_dump(mode="json"))

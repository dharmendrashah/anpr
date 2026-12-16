"""When a stored record last changed, so a reader can ask for only what changed.

The store writes a `_updated` time next to each record. It is not part of any model. The
strings have a fixed width, so they sort in time order.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

UPDATED_FIELD = "_updated"
# Another machine's clock may be a little off, so a reader asks for changes a bit further back.
CLOCK_MARGIN = timedelta(seconds=60)

_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(_FORMAT)


def stamp_now() -> str:
    return stamp(datetime.now(timezone.utc))


def changes_since(started: datetime) -> str:
    """Records changed at or after this stamp include everything changed since `started`."""
    return stamp(started - CLOCK_MARGIN)

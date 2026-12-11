#!/usr/bin/env python3
"""Replay the gates' logged passes through accept rules (accept policy plan, phase 3).

Read only. For each rule: how many passes it would accept, how many of those were right, and an
exact 95% upper bound on how often it is wrong, split by plate blur. It only compares; a person
picks. Run with `GOOGLE_APPLICATION_CREDENTIALS` pointing at a key file.

  uv run python tools/replay_accept.py
"""

from __future__ import annotations

import argparse

from anpr_core.accept_replay import (
    BANDS,
    NAMED_RULES,
    ReplayPass,
    RuleResult,
    Tally,
    passes_from_events,
    replay,
    reproduction,
)


def _cell(tally: Tally) -> str:
    if not tally.passes:
        return "-"
    if not tally.accepted:
        return f"0/{tally.passes} accepted"
    bound = tally.wrong_upper_bound or 0.0
    return f"{tally.accepted}/{tally.passes} acc, {tally.wrong} wrong (<= {bound:.0%})"


def render(passes: list[ReplayPass], results: list[RuleResult]) -> str:
    """The report as text: the data, then one line per rule and blur band."""
    same, total = reproduction(passes)
    lines = [
        f"{total} checked passes with logged frames and a typed plate "
        f"({len({p.device for p in passes})} gates)",
        f"today's rule reproduces the gate's own decision on {same} of {total}",
        "",
        f"{'rule':<22}{'all':<34}" + "".join(f"{band:<34}" for band in BANDS),
    ]
    for result in results:
        cells = [_cell(result.total)] + [_cell(result.by_band[band]) for band in BANDS]
        lines.append(f"{result.name:<22}" + "".join(f"{c:<34}" for c in cells))
    lines += ["", "wrong (<= x) is the 95% upper bound; with few passes it stays wide."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)

    from anpr_gcp.clients import create_edge_repositories, create_repositories
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    credentials = _local_credentials()
    records, _, _ = create_repositories(config.project, config.database, credentials)
    _, events = create_edge_repositories(config.project, config.database, credentials)
    passes = passes_from_events(events.list_between(None, None), {r.id: r for r in records.list()})
    print(render(passes, replay(passes, NAMED_RULES)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

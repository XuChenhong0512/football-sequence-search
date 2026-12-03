"""Match ordered steps inside one official group using prefix states."""

from __future__ import annotations

from collections.abc import Iterator

from football_sequence_search.domain import Event, OfficialPossession
from football_sequence_search.query import PatternQuery


def _preferred(chain: tuple[Event, ...], previous: tuple[Event, ...] | None) -> bool:
    if previous is None:
        return True
    if chain[0].index != previous[0].index:
        return chain[0].index > previous[0].index
    return tuple(event.index for event in chain) < tuple(event.index for event in previous)


def match_group(
    group: OfficialPossession, query: PatternQuery, target_team_id: int
) -> tuple[Event, ...] | None:
    """Return the canonical chain or None; never combine different official groups.

    State j holds the preferred chain for the first j+1 query steps. Within a
    monotonic segment, a later start is at least as good for any duration bound;
    for equal starts the lexicographically smaller index tuple wins. Reverse
    updates prevent using one event twice. The first completion has the minimum
    ending index. Bounded queries reset before filtering whenever any source
    event moves backward in time, including an unmatched/opponent event.
    """
    if not 1 <= group.period <= 4:
        return None
    if query.team_id is not None and query.team_id != target_team_id:
        return None

    states: list[tuple[Event, ...] | None] = [None] * len(query.steps)
    previous_ms: int | None = None
    for event in group.events:
        current_ms = event.timestamp.milliseconds
        if query.max_duration_ms is not None and previous_ms is not None:
            if current_ms < previous_ms:
                states = [None] * len(query.steps)
        previous_ms = current_ms
        if event.team_id != target_team_id:
            continue

        for step_index in range(len(query.steps) - 1, -1, -1):
            if not query.steps[step_index].matches_event(event):
                continue
            if step_index == 0:
                chain = (event,)
            else:
                prefix = states[step_index - 1]
                if prefix is None:
                    continue
                if query.max_duration_ms is not None:
                    elapsed = current_ms - prefix[0].timestamp.milliseconds
                    if elapsed > query.max_duration_ms:
                        continue
                chain = prefix + (event,)
            if step_index == len(query.steps) - 1:
                return chain
            if _preferred(chain, states[step_index]):
                states[step_index] = chain
    return None


def match_group_results(
    group: OfficialPossession, query: PatternQuery, target_team_id: int
) -> Iterator[tuple[Event, ...]]:
    """Yield individual shots for shot-only queries or the canonical chain."""
    if not query.is_single_shot:
        if chain := match_group(group, query, target_team_id):
            yield chain
        return

    if not 1 <= group.period <= 4 or query.team_id not in (None, target_team_id):
        return
    step = query.steps[0]
    for event in group.events:
        # A single event has a zero span and meets every valid duration limit.
        if event.team_id == target_team_id and step.matches_event(event):
            yield (event,)

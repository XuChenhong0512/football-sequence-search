"""Independent exhaustive oracle for small event groups, not a search engine.

This deliberately avoids the production matcher's predicates and state updates.
It enumerates every increasing position combination, so callers must keep the
group to at most 24 events. The normal scan engine has no such input limit.
"""

from __future__ import annotations

from itertools import combinations

from football_sequence_search.domain import Event, OfficialPossession
from football_sequence_search.query import PatternQuery, QueryStep


MAX_REFERENCE_EVENTS = 24


def _satisfies_step(event: Event, step: QueryStep) -> bool:
    """Restate the contract rather than sharing the production predicate."""
    if step.action == "pass":
        accepted_type = event.type_name == "Pass"
    elif step.action == "carry":
        accepted_type = event.type_name == "Carry"
    elif step.action == "shot":
        accepted_type = event.type_name == "Shot"
    else:
        accepted_type = event.type_name in ("Pass", "Carry")
    if not accepted_type:
        return False
    if step.player_id is not None and event.player_id != step.player_id:
        return False
    if step.shot_outcome is not None and event.outcome_name != step.shot_outcome:
        return False
    if step.zone is None:
        return True

    point = event.start_location if step.point == "start" else event.end_location
    if point is None or not (0 <= point.x <= 120 and 0 <= point.y <= 80):
        return False
    if step.zone == "left_channel":
        return point.y < 32
    if step.zone == "center_channel":
        return 32 <= point.y < 48
    return 48 <= point.y <= 80


def reference_match_group(
    group: OfficialPossession,
    query: PatternQuery,
    target_team_id: int,
) -> tuple[Event, ...] | None:
    """Enumerate legal evidence chains and select the contract's first result.

    A bounded chain cannot span any timestamp decrease, even when the event
    causing that decrease is an unmatched event or belongs to the opponent.
    With no time bound, only the source index order determines sequence order.
    """
    if len(group.events) > MAX_REFERENCE_EVENTS:
        raise ValueError(
            f"reference matcher accepts at most {MAX_REFERENCE_EVENTS} events per group"
        )
    if not 1 <= group.period <= 4:
        return None
    if query.team_id is not None and query.team_id != target_team_id:
        return None

    best: tuple[Event, ...] | None = None
    best_key: tuple[int, int, tuple[int, ...]] | None = None
    for positions in combinations(range(len(group.events)), len(query.steps)):
        chain = tuple(group.events[position] for position in positions)
        if any(event.team_id != target_team_id for event in chain):
            continue
        if not all(_satisfies_step(event, step) for event, step in zip(chain, query.steps)):
            continue

        if query.max_duration_ms is not None:
            times = [
                event.timestamp.milliseconds
                for event in group.events[positions[0] : positions[-1] + 1]
            ]
            if any(after < before for before, after in zip(times, times[1:])):
                continue
            if times[-1] - times[0] > query.max_duration_ms:
                continue

        indices = tuple(event.index for event in chain)
        key = (indices[-1], -indices[0], indices)
        if best_key is None or key < best_key:
            best, best_key = chain, key
    return best

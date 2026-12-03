"""Traceable event evidence returned by the scan and later indexed engines."""

from __future__ import annotations

from dataclasses import dataclass

from football_sequence_search.domain import Event, Match, OfficialPossession, PitchPoint
from football_sequence_search.query import PatternQuery, QueryStep
from football_sequence_search.repository import DataVersion


def _location(point: PitchPoint | None) -> list[float] | None:
    if point is None:
        return None
    return [point.x, point.y] if point.height is None else [point.x, point.y, point.height]


def event_to_dict(event: Event) -> dict:
    return {
        "raw_event_id": event.raw_event_id, "index": event.index,
        "period": event.period, "timestamp": event.timestamp.raw,
        "timestamp_ms": event.timestamp.milliseconds, "type_name": event.type_name,
        "team_id": event.team_id, "team_name": event.team_name,
        "possession": event.possession, "possession_team_id": event.possession_team_id,
        "possession_team_name": event.possession_team_name,
        "player_id": event.player_id, "player_name": event.player_name,
        "start_location": _location(event.start_location),
        "end_location": _location(event.end_location),
        "outcome_id": event.outcome_id, "outcome_name": event.outcome_name,
        "source_path": event.source_path,
        "duration_ms": event.duration_ms,
        "recipient_id": event.recipient_id, "recipient_name": event.recipient_name,
    }


@dataclass(frozen=True, slots=True)
class StepEvidence:
    step_number: int
    condition: QueryStep
    event: Event
    reasons: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "step_number": self.step_number,
            "condition": self.condition.to_dict(),
            "event": event_to_dict(self.event), "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class SearchResult:
    data_version: DataVersion
    match: Match
    period: int
    possession: int
    target_team_id: int
    matched_steps: tuple[StepEvidence, ...]
    span_events: tuple[Event, ...]
    between_step_ranges: tuple[tuple[int, int] | None, ...]

    @property
    def key(self) -> tuple[int, int, int, int]:
        """Identify the official group and actual team."""
        return self.match.match_id, self.period, self.possession, self.target_team_id

    @property
    def result_key(self) -> tuple[int, int, int, int, int]:
        """Distinguish matches to different source events in the same group."""
        return (*self.key, self.matched_steps[0].event.index)

    @property
    def matched_indices(self) -> tuple[int, ...]:
        return tuple(step.event.index for step in self.matched_steps)

    def to_dict(self) -> dict:
        first, last = self.matched_steps[0].event, self.matched_steps[-1].event
        monotonic = all(
            right.timestamp.milliseconds >= left.timestamp.milliseconds
            for left, right in zip(self.span_events, self.span_events[1:])
        )
        delta = last.timestamp.milliseconds - first.timestamp.milliseconds
        return {
            "result_type": "ordered_actions_in_official_group",
            "match_id": self.match.match_id, "match_date": self.match.match_date.isoformat(),
            "home_team": self.match.home_team_name, "away_team": self.match.away_team_name,
            "period": self.period, "possession": self.possession,
            "target_team_id": self.target_team_id, "target_team_name": first.team_name,
            "source_commit": self.data_version.source_commit,
            "manifest_name": self.data_version.manifest_name,
            "source_files": [
                {"path": source.path, "sha256": source.sha256}
                for source in self.data_version.source_files
                if source.path in {event.source_path for event in self.span_events}
            ],
            "matched_indices": list(self.matched_indices),
            "start_timestamp": first.timestamp.raw, "end_timestamp": last.timestamp.raw,
            "timestamps_monotonic": monotonic,
            "duration_ms": delta if monotonic else None,
            "source_timestamp_delta_ms": delta,
            "matched_steps": [step.to_dict() for step in self.matched_steps],
            "between_step_ranges": [list(gap) if gap is not None else None for gap in self.between_step_ranges],
            "span_events": [event_to_dict(event) for event in self.span_events],
        }


def make_result(
    version: DataVersion, match: Match, group: OfficialPossession,
    query: PatternQuery, target_team_id: int, chain: tuple[Event, ...],
) -> SearchResult:
    steps = []
    for number, (condition, event) in enumerate(zip(query.steps, chain), start=1):
        reasons = [
            f"actual team {event.team_id} equals target team {target_team_id}",
            f"{event.type_name} satisfies action {condition.action}",
        ]
        if condition.zone is not None:
            point = event.start_location if condition.point == "start" else event.end_location
            reasons.append(f"{condition.point} point {point.xy} is in {condition.zone}")
        if condition.player_id is not None:
            reasons.append(f"player {event.player_id} equals requested player {condition.player_id}")
        if condition.shot_outcome is not None:
            reasons.append(f"shot outcome is {event.outcome_name}")
        steps.append(StepEvidence(number, condition, event, tuple(reasons)))
    gaps = []
    for first, last in zip(chain, chain[1:]):
        between = tuple(event.index for event in group.events if first.index < event.index < last.index)
        gaps.append((between[0], between[-1]) if between else None)
    span = chain if len(chain) == 1 else tuple(
        event for event in group.events if chain[0].index <= event.index <= chain[-1].index
    )
    return SearchResult(
        version, match, group.period, group.possession, target_team_id, tuple(steps),
        span, tuple(gaps),
    )

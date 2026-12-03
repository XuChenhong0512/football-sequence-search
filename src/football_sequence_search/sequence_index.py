"""Inverted postings select possible units; the existing matcher decides hits."""

from __future__ import annotations

from collections import defaultdict
from types import MappingProxyType

from football_sequence_search.domain import OfficialPossession
from football_sequence_search.matcher import match_group_results
from football_sequence_search.query import PatternQuery, QueryStep, validate_query
from football_sequence_search.repository import SearchDataset
from football_sequence_search.results import make_result
from football_sequence_search.scan_search import SearchResponse
from football_sequence_search.zones import zone_for_point


UnitKey = tuple[int, int, int, int]
PostingKey = tuple[str, str | None, str | None]
ACTION_BY_EVENT_TYPE = {"Pass": "pass", "Carry": "carry", "Shot": "shot"}


class SequenceIndex:
    """One reusable in-memory index bound to one immutable dataset snapshot.

    A unit is an official group plus an actual executing team. Postings express
    the presence of an action and optional zone. The matcher checks player,
    outcome, order, multiplicity, and time on each matching source event.
    Never filter the group's events before running the exact matcher: opponent
    events and missing-position events still carry evidence and time anomalies.
    """

    def __init__(self, dataset: SearchDataset) -> None:
        self.dataset = dataset
        self.available_teams = dataset.available_teams
        self._match_map = {match.match_id: match for match in dataset.matches}
        self.group_count = sum(1 <= group.period <= 4 for group in dataset.groups)
        units: dict[UnitKey, OfficialPossession] = {}
        postings: dict[PostingKey, set[UnitKey]] = defaultdict(set)
        by_team: dict[int, set[UnitKey]] = defaultdict(set)
        for group in dataset.groups:
            if not 1 <= group.period <= 4:
                continue
            for team_id in group.actual_team_ids:
                key = (group.match_id, group.period, group.possession, team_id)
                if key in units:
                    raise ValueError(f"duplicate index unit: {key}")
                units[key] = group
                by_team[team_id].add(key)
            for event in group.events:
                action = ACTION_BY_EVENT_TYPE.get(event.type_name)
                if action is None:
                    continue
                key = (group.match_id, group.period, group.possession, event.team_id)
                postings[(action, None, None)].add(key)
                for point_name, point in (
                    ("start", event.start_location), ("end", event.end_location)
                ):
                    zone = zone_for_point(point)
                    if zone is not None:
                        postings[(action, zone, point_name)].add(key)
        self.units = MappingProxyType(units)
        self.postings = MappingProxyType({key: frozenset(keys) for key, keys in postings.items()})
        self.by_team = MappingProxyType({team: frozenset(keys) for team, keys in by_team.items()})

    def _step_posting(self, step: QueryStep) -> frozenset[UnitKey]:
        if step.action == "pass_or_carry":
            return self.postings.get(("pass", step.zone, step.point), frozenset()) | self.postings.get(
                ("carry", step.zone, step.point), frozenset()
            )
        return self.postings.get((step.action, step.zone, step.point), frozenset())

    def _candidates(self, query: PatternQuery) -> frozenset[UnitKey]:
        selections = [self._step_posting(step) for step in query.steps]
        if query.team_id is not None:
            selections.append(self.by_team.get(query.team_id, frozenset()))
        # Intersect the smallest set first. Repeated predicates remain safe:
        # the exact matcher checks distinct events and the required sequence.
        selections.sort(key=len)
        candidates = selections[0]
        for selection in selections[1:]:
            if not candidates:
                break
            candidates = candidates & selection
        return candidates

    def candidate_keys(self, query: PatternQuery) -> frozenset[UnitKey]:
        query = validate_query(query.to_dict(), self.available_teams)
        return self._candidates(query)

    def statistics(self) -> dict[str, int]:
        return {
            "unit_count": len(self.units),
            "posting_key_count": len(self.postings),
            "posting_memberships": sum(len(keys) for keys in self.postings.values()),
        }

    def search(self, query: PatternQuery) -> SearchResponse:
        query = validate_query(query.to_dict(), self.available_teams)
        candidates = self._candidates(query)
        results = []
        for key in sorted(candidates):
            group = self.units[key]
            team_id = key[-1]
            for chain in match_group_results(group, query, team_id):
                results.append(make_result(
                    self.dataset.version, self._match_map[group.match_id], group,
                    query, team_id, chain,
                ))
        results.sort(key=lambda result: (
            result.match.match_id, result.period, result.matched_indices[0], result.target_team_id
        ))
        eligible_count = (
            len(self.units) if query.team_id is None else len(self.by_team.get(query.team_id, ()))
        )
        return SearchResponse(
            query, self.dataset.version, len(self.dataset.matches), self.group_count, tuple(results),
            engine="index",
            index_stats={
                "total_units": len(self.units), "eligible_units": eligible_count,
                "candidate_units": len(candidates), "verified_units": len(candidates),
            },
        )

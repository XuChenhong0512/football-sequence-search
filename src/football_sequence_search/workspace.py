"""Match-scoped access to the existing validated sequence-search engine."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from threading import Lock
from types import MappingProxyType

from football_sequence_search.domain import Match, MatchPlayer
from football_sequence_search.query import PatternQuery, QueryValidationError, validate_query
from football_sequence_search.repository import RepositoryError, SearchDataset
from football_sequence_search.scan_search import SearchResponse
from football_sequence_search.sequence_index import SequenceIndex


@dataclass(frozen=True, slots=True)
class WorkspaceSummary:
    """Counts for this search only, including an empty result's coverage.

    Span counts distinguish appearances across result spans from unique source
    events. This matters when searching either team inside a mixed-team group.
    """

    result_count: int
    searched_match_count: int
    searched_group_count: int
    matched_step_count: int
    span_event_count: int
    unique_span_event_count: int
    period_counts: tuple[tuple[int, int], ...]

    def to_dict(self) -> dict:
        return {
            "result_count": self.result_count,
            "searched_match_count": self.searched_match_count,
            "searched_group_count": self.searched_group_count,
            "matched_step_count": self.matched_step_count,
            "span_event_count": self.span_event_count,
            "unique_span_event_count": self.unique_span_event_count,
            "period_counts": dict(self.period_counts),
        }


@dataclass(frozen=True, slots=True)
class WorkspaceSearch:
    match: Match
    query: PatternQuery
    response: SearchResponse
    summary: WorkspaceSummary


class SearchWorkspace:
    """One immutable dataset snapshot with lazily reused per-match indexes.

    Match scope is separate from PatternQuery, preserving the shared CLI/query
    contract. A scoped dataset keeps each original official group and every
    event inside it. In particular, selecting a team must never remove opponent
    events before exact verification or evidence construction.
    """

    def __init__(self, dataset: SearchDataset) -> None:
        if not isinstance(dataset, SearchDataset):
            raise TypeError("dataset must be a SearchDataset")
        self._dataset = dataset
        self._matches = tuple(sorted(
            dataset.matches, key=lambda match: (match.match_date, match.match_id), reverse=True,
        ))
        match_map = {match.match_id: match for match in self._matches}
        if len(match_map) != len(self._matches):
            raise ValueError("dataset contains duplicate match IDs")
        groups = defaultdict(list)
        for group in dataset.groups:
            if group.match_id not in match_map:
                raise ValueError("dataset contains a group from an unknown match")
            groups[group.match_id].append(group)
        self._match_map = MappingProxyType(match_map)
        self._groups_by_match = MappingProxyType({
            match_id: tuple(groups[match_id]) for match_id in match_map
        })
        self._indices: dict[int, SequenceIndex] = {}
        self._players_by_match: dict[int, dict[int, MatchPlayer]] = {}
        self._cache_lock = Lock()

    @property
    def dataset(self) -> SearchDataset:
        return self._dataset

    @property
    def matches(self) -> tuple[Match, ...]:
        return self._matches

    def match(self, match_id: int) -> Match:
        if type(match_id) is not int or match_id <= 0:
            raise QueryValidationError("match_id", "must be a positive integer")
        match = self._match_map.get(match_id)
        if match is None:
            raise QueryValidationError("match_id", "match is not in the selected dataset")
        return match

    def teams(self, match_id: int) -> dict[int, str]:
        match = self.match(match_id)
        return {
            match.home_team_id: match.home_team_name,
            match.away_team_id: match.away_team_name,
        }

    def players(self, match_id: int) -> dict[int, MatchPlayer]:
        """Return player records from this match's regulation and extra-time events."""
        self.match(match_id)
        with self._cache_lock:
            if match_id not in self._players_by_match:
                players = {}
                for group in self._groups_by_match[match_id]:
                    if not 1 <= group.period <= 4:
                        continue
                    for event in group.events:
                        if event.player_id is None or event.player_name is None:
                            continue
                        known = players.get(event.player_id)
                        if known is None:
                            players[event.player_id] = MatchPlayer(event.player_id, event.player_name, event.team_id)
                        elif known.team_id != event.team_id:
                            raise RepositoryError(f"player {event.player_id} acts for both teams in match {match_id}")
                self._players_by_match[match_id] = players
            return self._players_by_match[match_id].copy()

    def _index(self, match: Match) -> SequenceIndex:
        # Streamlit resource caches can share a workspace across sessions.
        # Build each scope once; the resulting engine only reads frozen data.
        with self._cache_lock:
            index = self._indices.get(match.match_id)
            if index is None:
                scoped = SearchDataset(
                    self._dataset.version, (match,), self._groups_by_match[match.match_id],
                )
                index = SequenceIndex(scoped)
                self._indices[match.match_id] = index
            return index

    def search(self, match_id: int, raw_query: dict) -> WorkspaceSearch:
        match = self.match(match_id)
        team_ids = frozenset(self.teams(match_id))
        query = validate_query(raw_query, team_ids)
        if any(step.player_id is not None for step in query.steps):
            players = self.players(match_id)
            query = validate_query(raw_query, team_ids, available_players=frozenset(players))
            acting_team = query.team_id
            for index, step in enumerate(query.steps):
                if step.player_id is None:
                    continue
                player_team = players[step.player_id].team_id
                if acting_team is not None and acting_team != player_team:
                    raise QueryValidationError(
                        f"steps[{index}].player_id", "players and the selected team must belong to the same side",
                    )
                acting_team = player_team
        response = self._index(match).search(query)
        periods = Counter(result.period for result in response.results)
        summary = WorkspaceSummary(
            result_count=len(response.results),
            searched_match_count=response.searched_match_count,
            searched_group_count=response.searched_group_count,
            matched_step_count=sum(len(result.matched_steps) for result in response.results),
            span_event_count=sum(len(result.span_events) for result in response.results),
            unique_span_event_count=len({
                (event.match_id, event.index)
                for result in response.results for event in result.span_events
            }),
            period_counts=tuple((period, periods[period]) for period in range(1, 5)),
        )
        return WorkspaceSearch(match, query, response, summary)

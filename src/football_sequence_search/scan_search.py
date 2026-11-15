"""Full-scan retrieval baseline with evidence for every chosen result."""

from __future__ import annotations

from dataclasses import dataclass

from football_sequence_search.matcher import match_group
from football_sequence_search.query import PatternQuery, validate_query
from football_sequence_search.repository import DataVersion, SearchDataset
from football_sequence_search.results import SearchResult, make_result


@dataclass(frozen=True, slots=True)
class SearchResponse:
    query: PatternQuery
    data_version: DataVersion
    searched_match_count: int
    searched_group_count: int
    results: tuple[SearchResult, ...]
    engine: str = "scan"
    index_stats: dict[str, int] | None = None

    def to_dict(self) -> dict:
        result = {
            "engine": self.engine, "query": self.query.to_dict(),
            "data_version": self.data_version.to_dict(),
            "searched_match_count": self.searched_match_count,
            "searched_group_count": self.searched_group_count,
            "result_count": len(self.results),
            "results": [result.to_dict() for result in self.results],
        }
        if self.index_stats is not None:
            result["index_stats"] = dict(self.index_stats)
        return result


class ScanSearch:
    def __init__(self, dataset: SearchDataset) -> None:
        self.dataset = dataset

    def search(self, query: PatternQuery) -> SearchResponse:
        # A manually constructed PatternQuery must still use the dataset's team catalog.
        query = validate_query(query.to_dict(), self.dataset.available_teams)
        match_map = {match.match_id: match for match in self.dataset.matches}
        results = []
        searched_groups = 0
        for group in self.dataset.groups:
            if not 1 <= group.period <= 4:
                continue
            searched_groups += 1
            team_ids = (query.team_id,) if query.team_id is not None else sorted(group.actual_team_ids)
            for team_id in team_ids:
                chain = match_group(group, query, team_id)
                if chain is not None:
                    results.append(make_result(
                        self.dataset.version, match_map[group.match_id], group,
                        query, team_id, chain,
                    ))
        results.sort(key=lambda result: (
            result.match.match_id, result.period, result.matched_indices[0], result.target_team_id
        ))
        return SearchResponse(
            query, self.dataset.version, len(self.dataset.matches), searched_groups, tuple(results)
        )

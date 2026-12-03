"""Metadata-first access to season shards, with a bounded per-match cache."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path
from threading import RLock
from types import MappingProxyType

from football_sequence_search.domain import Match, MatchPlayer
from football_sequence_search.query import QueryValidationError, validate_query
from football_sequence_search.repository import (
    DatasetMetadata, RepositoryError, load_dataset_metadata, load_match_dataset,
)
from football_sequence_search.workspace import SearchWorkspace, WorkspaceSearch


SEASON_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
SOURCE_COMMIT = re.compile(r"[0-9a-f]{40}\Z")
MATCH_CACHE_SIZE = 8


@dataclass(frozen=True, slots=True)
class CatalogSeason:
    id: str
    competition: str
    year: int
    coverage: str
    match_count: int
    competition_id: int | None = None
    season_id: int | None = None


@dataclass(frozen=True, slots=True)
class _Shard:
    season: CatalogSeason
    database: Path
    metadata: DatasetMetadata


class CatalogWorkspace:
    """A shared metadata catalog whose event/index cache holds at most 8 matches.

    Startup loads no events. Searching validates the selected match/team scope
    before opening the shard, then delegates to the existing SearchWorkspace.
    One RLock protects loading and LRU updates across shared Streamlit sessions;
    search execution uses the already thread-safe per-match workspace.
    """

    def __init__(self, shards: tuple[_Shard, ...]) -> None:
        if not shards:
            raise RepositoryError("catalog must contain at least one season")
        match_map: dict[int, Match] = {}
        match_shards: dict[int, _Shard] = {}
        for shard in shards:
            for match in shard.metadata.matches:
                if match.match_id in match_map:
                    raise RepositoryError(f"duplicate match ID across season shards: {match.match_id}")
                match_map[match.match_id] = match
                match_shards[match.match_id] = shard
        self._matches = tuple(sorted(
            match_map.values(), key=lambda match: (match.match_date, match.match_id), reverse=True,
        ))
        self._match_map = MappingProxyType(match_map)
        self._match_shards = MappingProxyType(match_shards)
        self._source_commit = shards[0].metadata.version.source_commit
        self._cache: OrderedDict[int, SearchWorkspace] = OrderedDict()
        self._cache_lock = RLock()

    @property
    def matches(self) -> tuple[Match, ...]:
        return self._matches

    @property
    def source_commit(self) -> str:
        return self._source_commit

    def match(self, match_id: int) -> Match:
        if type(match_id) is not int or match_id <= 0:
            raise QueryValidationError("match_id", "must be a positive integer")
        match = self._match_map.get(match_id)
        if match is None:
            raise QueryValidationError("match_id", "match is not in the selected dataset")
        return match

    def season(self, match_id: int) -> CatalogSeason:
        match = self.match(match_id)
        return self._match_shards[match.match_id].season

    def teams(self, match_id: int) -> dict[int, str]:
        match = self.match(match_id)
        return {
            match.home_team_id: match.home_team_name,
            match.away_team_id: match.away_team_name,
        }

    def players(self, match_id: int) -> dict[int, MatchPlayer]:
        match = self.match(match_id)
        return self._workspace(match).players(match_id)

    def _workspace(self, match: Match) -> SearchWorkspace:
        with self._cache_lock:
            workspace = self._cache.get(match.match_id)
            if workspace is None:
                shard = self._match_shards[match.match_id]
                dataset = load_match_dataset(
                    shard.database, match.match_id, expected_version=shard.metadata.version,
                )
                if dataset.matches != (match,):
                    raise RepositoryError("match metadata changed since catalog load; reload the catalog")
                # Keep metadata identity stable for UI state/hot-reload checks.
                workspace = SearchWorkspace(replace(dataset, matches=(match,)))
                self._cache[match.match_id] = workspace
                while len(self._cache) > MATCH_CACHE_SIZE:
                    self._cache.popitem(last=False)
            self._cache.move_to_end(match.match_id)
            return workspace

    def search(self, match_id: int, raw_query: dict) -> WorkspaceSearch:
        match = self.match(match_id)
        query = validate_query(raw_query, frozenset(self.teams(match_id)))
        result = self._workspace(match).search(match_id, query.to_dict())
        return replace(result, match=match)


def _season(row: object) -> CatalogSeason:
    if not isinstance(row, dict):
        raise RepositoryError("each catalog season must be an object")
    identifier, competition = row.get("id"), row.get("competition")
    year, coverage, count = row.get("year"), row.get("coverage"), row.get("match_count")
    if not isinstance(identifier, str) or SEASON_ID.fullmatch(identifier) is None:
        raise RepositoryError("season id must be a safe filename identifier")
    if not isinstance(competition, str) or not competition.strip():
        raise RepositoryError("season competition must be nonempty text")
    if type(year) is not int or year <= 0:
        raise RepositoryError("season year must be a positive integer")
    if coverage not in ("complete", "selected"):
        raise RepositoryError("season coverage must be complete or selected")
    if type(count) is not int or count <= 0:
        raise RepositoryError("season match_count must be a positive integer")
    competition_id, season_id = row.get("competition_id"), row.get("season_id")
    if "competition_id" in row or "season_id" in row:
        if any(type(value) is not int or value <= 0 for value in (competition_id, season_id)):
            raise RepositoryError("season competition_id and season_id must both be positive integers")
    return CatalogSeason(identifier, competition, year, coverage, count, competition_id, season_id)


def load_catalog(catalog_path: Path, database_directory: Path) -> CatalogWorkspace:
    """Validate every expected shard's metadata without reading event rows."""
    try:
        raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepositoryError(f"cannot read match catalog from {catalog_path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("seasons"), list) or not raw["seasons"]:
        raise RepositoryError("match catalog must contain a nonempty seasons list")
    if "schema_version" in raw and (type(raw["schema_version"]) is not int or raw["schema_version"] != 1):
        raise RepositoryError("unsupported match catalog schema_version")
    source = raw.get("source")
    if source is not None and not isinstance(source, dict):
        raise RepositoryError("match catalog source must be an object")
    shards = []
    ids = set()
    pinned_commit = source.get("commit") if source else None
    pinned_repository = source.get("repository") if source else None
    for row in raw["seasons"]:
        season = _season(row)
        if season.id in ids:
            raise RepositoryError(f"duplicate catalog season id: {season.id}")
        ids.add(season.id)
        database = database_directory / f"{season.id}.sqlite"
        metadata = load_dataset_metadata(database)
        if len(metadata.matches) != season.match_count:
            raise RepositoryError(
                f"{season.id}: expected {season.match_count} matches, found {len(metadata.matches)}"
            )
        if season.competition_id is not None and any(
            (match.competition_id, match.season_id) != (season.competition_id, season.season_id)
            for match in metadata.matches
        ):
            raise RepositoryError(f"{season.id}: shard competition/season IDs differ from the catalog")
        version = metadata.version
        if not isinstance(version.source_commit, str) or SOURCE_COMMIT.fullmatch(version.source_commit) is None:
            raise RepositoryError(f"{season.id}: shard source commit must be a pinned Git SHA")
        if pinned_commit is None:
            pinned_commit = version.source_commit
        if pinned_repository is None:
            pinned_repository = version.source_repository
        if version.source_commit != pinned_commit or version.source_repository != pinned_repository:
            raise RepositoryError(f"{season.id}: shard source version differs from the catalog")
        shards.append(_Shard(season, database, metadata))
    return CatalogWorkspace(tuple(shards))

"""Read a consistent, versioned event snapshot from the local SQLite build."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from itertools import groupby
from pathlib import Path

from football_sequence_search.domain import (
    DataContractError, Event, EventTime, Match, OfficialPossession, PitchPoint,
)
from football_sequence_search.storage import SCHEMA_VERSION


class RepositoryError(RuntimeError):
    """The local database cannot supply a valid search snapshot."""


@dataclass(frozen=True, slots=True)
class SourceFile:
    path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class DataVersion:
    schema_version: int
    manifest_name: str
    source_repository: str
    source_commit: str
    source_files: tuple[SourceFile, ...]

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "manifest_name": self.manifest_name,
            "source_repository": self.source_repository,
            "source_commit": self.source_commit,
            "source_files": [
                {"path": source.path, "sha256": source.sha256}
                for source in self.source_files
            ],
        }


@dataclass(frozen=True, slots=True)
class SearchDataset:
    version: DataVersion
    matches: tuple[Match, ...]
    groups: tuple[OfficialPossession, ...]

    @property
    def available_teams(self) -> frozenset[int]:
        return frozenset(
            team_id for match in self.matches
            for team_id in (match.home_team_id, match.away_team_id)
        )


@dataclass(frozen=True, slots=True)
class DatasetMetadata:
    """Small shard metadata; constructing this object never reads event rows."""

    version: DataVersion
    matches: tuple[Match, ...]


def _point(row: sqlite3.Row, prefix: str) -> PitchPoint | None:
    x, y = row[f"{prefix}_x"], row[f"{prefix}_y"]
    if x is None and y is None:
        return None
    height = row["end_height"] if prefix == "end" else None
    return PitchPoint(x, y, height)


def _event(row: sqlite3.Row) -> Event:
    timestamp = EventTime(row["timestamp_raw"])
    if timestamp.milliseconds != row["timestamp_ms"]:
        raise RepositoryError(
            f"timestamp columns disagree at match={row['match_id']} index={row['event_index']}"
        )
    return Event(
        match_id=row["match_id"], raw_event_id=row["raw_event_id"],
        index=row["event_index"], period=row["period"], timestamp=timestamp,
        type_id=row["type_id"], type_name=row["type_name"],
        team_id=row["team_id"], team_name=row["team_name"],
        possession=row["possession"], possession_team_id=row["possession_team_id"],
        possession_team_name=row["possession_team_name"],
        player_id=row["player_id"], player_name=row["player_name"],
        start_location=_point(row, "start"), end_location=_point(row, "end"),
        outcome_id=row["outcome_id"], outcome_name=row["outcome_name"],
        source_path=row["source_path"],
        duration_ms=row["duration_ms"], recipient_id=row["recipient_id"],
        recipient_name=row["recipient_name"],
    )


def _connection(database: Path) -> sqlite3.Connection:
    if not database.is_file():
        raise RepositoryError(f"database does not exist: {database}; run build first")
    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN")
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def _metadata(connection: sqlite3.Connection) -> DatasetMetadata:
    info = connection.execute("SELECT * FROM build_info WHERE id = 1").fetchone()
    if info is None or info["schema_version"] != SCHEMA_VERSION:
        raise RepositoryError(
            f"database schema version is missing or unsupported (expected {SCHEMA_VERSION}); "
            "rebuild with the build command"
        )
    source_rows = connection.execute("SELECT * FROM source_files ORDER BY path").fetchall()
    if not source_rows or any(
        row["source_commit"] != info["source_commit"] for row in source_rows
    ):
        raise RepositoryError("database source versions are inconsistent")
    version = DataVersion(
        info["schema_version"], info["manifest_name"], info["source_repository"],
        info["source_commit"],
        tuple(SourceFile(row["path"], row["sha256"]) for row in source_rows),
    )
    matches = tuple(
        Match(
            match_id=row["match_id"], competition_id=row["competition_id"],
            season_id=row["season_id"], match_date=date.fromisoformat(row["match_date"]),
            stage_name=row["stage_name"], home_team_id=row["home_team_id"],
            home_team_name=row["home_team_name"], away_team_id=row["away_team_id"],
            away_team_name=row["away_team_name"], home_score=row["home_score"],
            away_score=row["away_score"], source_path=row["source_path"],
        ) for row in connection.execute("SELECT * FROM matches ORDER BY match_id")
    )
    if not matches:
        raise RepositoryError("database contains no selected matches")
    return DatasetMetadata(version, matches)


def _groups(
    connection: sqlite3.Connection, metadata: DatasetMetadata, match_id: int | None = None,
) -> tuple[OfficialPossession, ...]:
    match_map = {match.match_id: match for match in metadata.matches}
    source_paths = {source.path for source in metadata.version.source_files}
    predicate = "period BETWEEN 1 AND 4"
    parameters = ()
    if match_id is not None:
        # match_id is the leading column of idx_events_official_group_order.
        predicate += " AND match_id = ?"
        parameters = (match_id,)
    rows = connection.execute(
        f"SELECT * FROM events WHERE {predicate} "
        "ORDER BY match_id, period, possession, event_index", parameters,
    )
    groups = []
    for _, members in groupby(
        rows, key=lambda row: (row["match_id"], row["period"], row["possession"]),
    ):
        group = OfficialPossession.from_events(_event(row) for row in members)
        for event in group.events:
            match = match_map.get(event.match_id)
            if match is None or event.team_id not in (match.home_team_id, match.away_team_id):
                raise RepositoryError("event executing team does not belong to its match")
            if event.source_path not in source_paths:
                raise RepositoryError("event source file is absent from database provenance")
        groups.append(group)
    return tuple(groups)


def load_dataset_metadata(database: Path) -> DatasetMetadata:
    """Read source versions and match metadata, without touching event records."""
    try:
        with closing(_connection(database)) as connection:
            return _metadata(connection)
    except (sqlite3.Error, DataContractError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise RepositoryError(f"cannot read dataset metadata from {database}: {exc}") from exc


def load_match_dataset(
    database: Path, match_id: int, *, expected_version: DataVersion | None = None,
) -> SearchDataset:
    """Read one match's events using the existing match-first database index.

    The metadata and selected events share one transaction. A catalog can pass
    its startup version so a replaced shard fails clearly instead of combining
    old metadata with new event evidence.
    """
    if type(match_id) is not int or match_id <= 0:
        raise RepositoryError("match_id must be a positive integer")
    try:
        with closing(_connection(database)) as connection:
            metadata = _metadata(connection)
            if expected_version is not None and metadata.version != expected_version:
                raise RepositoryError("database metadata changed since catalog load; reload the catalog")
            selected = next((match for match in metadata.matches if match.match_id == match_id), None)
            if selected is None:
                raise RepositoryError(f"match {match_id} is not in this database")
            return SearchDataset(metadata.version, (selected,), _groups(connection, metadata, match_id))
    except (sqlite3.Error, DataContractError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise RepositoryError(f"cannot read match {match_id} from {database}: {exc}") from exc


def load_dataset(database: Path) -> SearchDataset:
    """Load all ordinary-attack groups in one read-only transaction.

    This legacy eager API remains available for the CLI and batch evaluations.
    Multi-season UI catalogs instead read metadata first and load only the
    selected match with load_match_dataset.
    """
    try:
        with closing(_connection(database)) as connection:
            metadata = _metadata(connection)
            return SearchDataset(metadata.version, metadata.matches, _groups(connection, metadata))
    except (sqlite3.Error, DataContractError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise RepositoryError(f"cannot read search dataset from {database}: {exc}") from exc

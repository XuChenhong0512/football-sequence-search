"""Season catalogs read metadata eagerly and selected match events lazily."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from football_sequence_search.catalog import MATCH_CACHE_SIZE, load_catalog
from football_sequence_search.domain import Event, EventTime, PitchPoint
from football_sequence_search.query import QueryValidationError
from football_sequence_search.repository import (
    RepositoryError, load_dataset, load_dataset_metadata, load_match_dataset,
)
from football_sequence_search.storage import EVENT_INSERT, SCHEMA, SCHEMA_VERSION, _event_values
from football_sequence_search.workspace import SearchWorkspace


COMMIT = "a" * 40


def _shard(path: Path, ids: tuple[int, ...], *, commit=COMMIT):
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT INTO build_info VALUES (1, ?, ?, ?, ?, 43, 106)",
            (SCHEMA_VERSION, path.stem, "https://github.com/hudl/open-data", commit),
        )
        connection.execute(
            "INSERT INTO source_files VALUES (?, 'matches', NULL, 1, ?, NULL, ?)",
            ("data/matches/43/106.json", "b" * 64, commit),
        )
        for match_id in ids:
            source_path = f"data/events/{match_id}.json"
            connection.execute(
                "INSERT INTO source_files VALUES (?, 'events', ?, 1, ?, 2, ?)",
                (source_path, match_id, "c" * 64, commit),
            )
            connection.execute(
                "INSERT INTO matches VALUES (?,43,106,?,'Final',779,'Argentina',771,'France',1,0,?)",
                (match_id, (date(2022, 1, 1) + timedelta(days=match_id)).isoformat(), "data/matches/43/106.json"),
            )
            for index, kind in ((1, "Pass"), (2, "Shot")):
                row = Event(
                    match_id, str(UUID(int=match_id * 100 + index)), index, 1,
                    EventTime(f"00:00:0{index}.000"), 30 if kind == "Pass" else 16,
                    kind, 779, "Argentina", 1, 779, "Argentina", None, None,
                    PitchPoint(80, 50), PitchPoint(100, 40), None, None, source_path,
                    duration_ms=1000,
                )
                connection.execute(EVENT_INSERT, _event_values(row))


def _catalog(tmp_path, seasons=None):
    if seasons is None:
        seasons = [("first-season", (1, 2)), ("second-season", (3,))]
    rows = []
    directory = tmp_path / "shards"
    for position, (identifier, ids) in enumerate(seasons):
        _shard(directory / f"{identifier}.sqlite", ids)
        rows.append({
            "id": identifier, "competition": f"Competition {position}",
            "year": 2022 + position, "coverage": "complete", "match_count": len(ids),
        })
    path = tmp_path / "match_catalog.json"
    path.write_text(json.dumps({"schema_version": 1, "seasons": rows}))
    return path, directory


def _query(team=779):
    return {
        "team_id": team,
        "steps": [
            {"action": "pass", "zone": None, "point": None},
            {"action": "shot", "zone": None, "point": None},
        ],
        "max_duration_ms": 15000, "same_official_possession": True,
    }


def _trace_connections(monkeypatch):
    statements = []
    connect = sqlite3.connect

    def traced(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr("football_sequence_search.repository.sqlite3.connect", traced)
    return statements


def test_startup_reads_no_event_rows_and_exposes_sorted_metadata(tmp_path, monkeypatch):
    path, directory = _catalog(tmp_path)
    statements = _trace_connections(monkeypatch)
    workspace = load_catalog(path, directory)
    assert not any("FROM events" in statement for statement in statements)
    assert [match.match_id for match in workspace.matches] == [3, 2, 1]
    assert workspace.source_commit == COMMIT
    assert workspace.season(3).id == "second-season"
    assert workspace.season(3).competition == "Competition 1"
    assert workspace.season(3).year == 2023
    assert workspace.season(3).coverage == "complete"
    assert workspace.season(3).match_count == 1
    assert workspace.teams(1) == {779: "Argentina", 771: "France"}


def test_search_reads_only_selected_match_and_reuses_cached_workspace(tmp_path, monkeypatch):
    path, directory = _catalog(tmp_path)
    workspace = load_catalog(path, directory)
    statements = _trace_connections(monkeypatch)
    assert workspace.players(2) == {}
    first = workspace.search(2, _query())
    second = workspace.search(2, _query())
    event_queries = [statement for statement in statements if "FROM events" in statement]
    assert len(event_queries) == 1
    assert "match_id = 2" in event_queries[0]
    assert first.match is second.match is workspace.match(2)
    assert all(hit.match is workspace.match(2) for hit in first.response.results)
    assert first.response.searched_match_count == 1
    assert first.response.results[0].matched_indices == (1, 2)
    assert all(event.match_id == 2 for hit in first.response.results for event in hit.span_events)


def test_scoped_repository_equals_legacy_eager_workspace_and_uses_sqlite_index(tmp_path):
    path, directory = _catalog(tmp_path)
    database = directory / "first-season.sqlite"
    metadata = load_dataset_metadata(database)
    scoped = load_match_dataset(database, 2, expected_version=metadata.version)
    eager = SearchWorkspace(load_dataset(database)).search(2, _query())
    lazy = load_catalog(path, directory).search(2, _query())
    assert scoped.matches == (eager.match,)
    assert lazy.response.to_dict() == eager.response.to_dict()
    with sqlite3.connect(database) as connection:
        plan = connection.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM events WHERE period BETWEEN 1 AND 4 AND match_id=? "
            "ORDER BY match_id,period,possession,event_index", (2,),
        ).fetchall()
    assert any("idx_events_official_group_order" in row[-1] and "match_id=?" in row[-1] for row in plan)


def test_invalid_match_or_foreign_team_never_loads_events(tmp_path, monkeypatch):
    path, directory = _catalog(tmp_path)
    workspace = load_catalog(path, directory)
    statements = _trace_connections(monkeypatch)
    for match_id, raw in ((True, _query()), (99, _query()), (1, _query(team=999))):
        with pytest.raises(QueryValidationError):
            workspace.search(match_id, raw)
    assert not any("FROM events" in statement for statement in statements)


def test_lru_is_bounded_and_reloading_keeps_canonical_metadata_identity(tmp_path, monkeypatch):
    path, directory = _catalog(tmp_path, [("many-matches", tuple(range(1, MATCH_CACHE_SIZE + 2)))])
    workspace = load_catalog(path, directory)
    statements = _trace_connections(monkeypatch)
    first = workspace.search(1, _query())
    for match_id in range(2, MATCH_CACHE_SIZE + 2):
        workspace.search(match_id, _query())
    assert len(workspace._cache) == MATCH_CACHE_SIZE
    assert 1 not in workspace._cache
    reloaded = workspace.search(1, _query())
    assert reloaded.match is first.match is workspace.match(1)
    assert len([statement for statement in statements if "FROM events" in statement and "match_id = 1 " in statement]) == 2


def test_concurrent_sessions_load_each_match_once(tmp_path, monkeypatch):
    path, directory = _catalog(tmp_path)
    workspace = load_catalog(path, directory)
    statements = _trace_connections(monkeypatch)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: workspace.search(1, _query()), range(12)))
    assert len([statement for statement in statements if "FROM events" in statement]) == 1
    assert all(result.response == responses[0].response for result in responses)


@pytest.mark.parametrize("problem", ["count", "duplicate_id", "duplicate_match", "different_commit", "missing_shard"])
def test_catalog_rejects_inconsistent_shards(tmp_path, problem):
    path, directory = _catalog(tmp_path)
    raw = json.loads(path.read_text())
    if problem == "count":
        raw["seasons"][0]["match_count"] += 1
    elif problem == "duplicate_id":
        raw["seasons"].append(raw["seasons"][0])
    elif problem == "duplicate_match":
        raw["seasons"][1]["match_count"] = 2
        (directory / "second-season.sqlite").unlink()
        _shard(directory / "second-season.sqlite", (1, 4))
    elif problem == "different_commit":
        with sqlite3.connect(directory / "second-season.sqlite") as connection:
            connection.execute("UPDATE build_info SET source_commit=?", ("d" * 40,))
            connection.execute("UPDATE source_files SET source_commit=?", ("d" * 40,))
    elif problem == "missing_shard":
        (directory / "second-season.sqlite").unlink()
    path.write_text(json.dumps(raw))
    with pytest.raises(RepositoryError):
        load_catalog(path, directory)


def test_replaced_shard_version_is_rejected_instead_of_using_stale_metadata(tmp_path):
    path, directory = _catalog(tmp_path)
    workspace = load_catalog(path, directory)
    with sqlite3.connect(directory / "first-season.sqlite") as connection:
        connection.execute("UPDATE source_files SET sha256=? WHERE kind='events'", ("d" * 64,))
    with pytest.raises(RepositoryError, match="metadata changed"):
        workspace.search(1, _query())


@pytest.mark.parametrize(
    "fields",
    [
        {"competition_id": 99, "season_id": 106},
        {"competition_id": 43, "season_id": 999},
        {"competition_id": 43},
        {"competition_id": None, "season_id": 106},
        {"coverage": "partial"},
    ],
)
def test_catalog_validates_competition_season_pair_and_coverage(tmp_path, fields):
    path, directory = _catalog(tmp_path)
    raw = json.loads(path.read_text())
    raw["seasons"][0].update(fields)
    path.write_text(json.dumps(raw))
    with pytest.raises(RepositoryError):
        load_catalog(path, directory)


@pytest.mark.parametrize("replacement", [None, {}, {"seasons": []}, {"seasons": [{"id": "../escape"}]}])
def test_malformed_catalog_is_rejected_without_creating_databases(tmp_path, replacement):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(replacement))
    with pytest.raises(RepositoryError):
        load_catalog(path, tmp_path / "missing")
    assert not (tmp_path / "missing").exists()

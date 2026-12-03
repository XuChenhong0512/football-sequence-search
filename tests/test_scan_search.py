"""Source-to-SQLite-to-search integration with traceable mixed-team evidence."""

import hashlib
import json
import sqlite3
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest

from football_sequence_search.cli import main
from football_sequence_search.domain import EventTime, OfficialPossession
from football_sequence_search.query import PatternQuery, QueryStep, QueryValidationError
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.scan_search import ScanSearch
from football_sequence_search.source import load_manifest
from football_sequence_search.storage import build_database


FIXTURES = Path(__file__).parent / "fixtures"
COMMIT = "b" * 40


@pytest.fixture
def built_db(tmp_path):
    raw_events = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())
    # Include a real shot so an empty result is not caused by a missing action type.
    raw_events.insert(0, json.loads((FIXTURES / "3869685_shot_192.json").read_text()))
    raw_match = json.loads((FIXTURES / "3869685_match.json").read_text())
    payloads = {
        "data/competitions.json": [{"competition_id": 43, "season_id": 106}],
        "data/matches/43/106.json": [raw_match],
        "data/events/3869685.json": raw_events,
    }
    files = []
    for source_path, payload in payloads.items():
        content = json.dumps(payload).encode()
        path = tmp_path / "data/raw" / COMMIT / source_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        kind = "events" if "/events/" in source_path else "matches" if "/matches/" in source_path else "competitions"
        item = {"kind": kind, "path": source_path, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        if kind == "events":
            item.update(match_id=3869685, event_count=len(raw_events))
        files.append(item)
    manifest = {
        "schema_version": 1, "name": "search-test", "selection": "Bounded source excerpts",
        "source": {"repository": "https://github.com/hudl/open-data", "commit": COMMIT},
        "competition": {"competition_id": 43, "season_id": 106},
        "matches": [{"match_id": 3869685}], "files": files,
    }
    manifest_path = tmp_path / "data/manifests/test.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(manifest))
    db = tmp_path / "data/processed/test.sqlite"
    build_database(load_manifest(manifest_path), db)
    return db


def pattern(actions, team=None, duration=None):
    return PatternQuery(team, tuple(QueryStep(action, None, None) for action in actions), duration, True)


def test_scan_reads_snapshot_and_preserves_team_outcome_and_version(built_db):
    before = built_db.read_bytes()
    dataset = load_dataset(built_db)
    response = ScanSearch(dataset).search(pattern(("pass_or_carry",)))
    result = response.to_dict()
    assert built_db.read_bytes() == before
    assert response.searched_match_count == 1
    assert response.searched_group_count == 2
    assert response.data_version.source_commit == COMMIT
    assert [(hit.target_team_id, hit.matched_indices) for hit in response.results] == [
        (779, (324,)), (771, (327,))
    ]
    assert len({hit.key for hit in response.results}) == 2
    assert result["result_count"] == 2
    assert result["results"][0]["matched_steps"][0]["event"]["outcome_name"] == "Incomplete"
    assert result["results"][1]["matched_steps"][0]["event"]["possession_team_id"] == 779
    assert result["results"][1]["target_team_id"] == 771
    assert result["results"][0]["source_files"][0]["sha256"]


def test_scan_does_not_join_official_groups_or_match_opponent_steps(built_db):
    engine = ScanSearch(load_dataset(built_db))
    assert engine.search(pattern(("pass", "shot"), team=779)).results == ()
    assert engine.search(pattern(("pass", "carry"), team=779)).results == ()
    assert engine.search(pattern(("pass", "pass"), team=779)).results == ()
    with pytest.raises(QueryValidationError, match="team_id"):
        engine.search(pattern(("shot",), team=12345))


def test_scan_never_joins_matches_periods_or_groups_and_excludes_period_five(built_db):
    dataset = load_dataset(built_db)
    original = next(group for group in dataset.groups if group.possession == 18)
    first = replace(original.events[0], type_name="Pass", type_id=30)
    second = replace(original.events[-1], type_name="Shot", type_id=16, team_id=779, team_name="Argentina")
    for changes in ({"match_id": 999}, {"period": 2}, {"possession": 999}):
        altered = replace(second, **changes)
        groups = (OfficialPossession.from_events((first,)), OfficialPossession.from_events((altered,)))
        assert ScanSearch(replace(dataset, groups=groups)).search(pattern(("pass", "shot"), 779)).results == ()
    excluded = OfficialPossession.from_events((replace(first, period=5),))
    assert ScanSearch(replace(dataset, groups=(excluded,))).search(pattern(("pass",), 779)).results == ()


def test_full_span_retains_opponents_gaps_and_matching_reasons(built_db):
    dataset = load_dataset(built_db)
    group = next(group for group in dataset.groups if group.possession == 18)
    # Synthetic integration case: the last action is assigned to Argentina.
    last = replace(group.events[-1], team_id=779, team_name="Argentina")
    group = OfficialPossession.from_events(group.events[:-1] + (last,))
    response = ScanSearch(replace(dataset, groups=(group,))).search(pattern(("pass", "carry"), 779, 5000))
    hit = response.results[0].to_dict()
    assert hit["matched_indices"] == [324, 327]
    assert hit["between_step_ranges"] == [[325, 326]]
    assert [row["index"] for row in hit["span_events"]] == [324, 325, 326, 327]
    assert hit["span_events"][2]["team_name"] == "France"
    assert hit["duration_ms"] >= 0
    assert hit["matched_steps"][0]["reasons"]


@pytest.mark.parametrize("engine", ["scan", "index"])
def test_cli_search_and_zero_results_emit_machine_readable_evidence(built_db, tmp_path, capsys, engine):
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    assert main(["search", "--engine", engine, "--query", str(query_path), "--db", str(built_db)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["engine"] == engine
    assert result["results"][0]["matched_indices"] == [327]
    assert result["results"][0]["target_team_name"] == "France"
    query_path.write_text(json.dumps(pattern(("pass", "carry"), 779).to_dict()))
    assert main(["search", "--engine", engine, "--query", str(query_path), "--db", str(built_db)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["result_count"] == 0 and result["results"] == []
    assert result["searched_match_count"] == 1


@pytest.mark.parametrize("engine", ["scan", "index"])
def test_cli_shot_only_returns_second_shot_from_same_group(built_db, tmp_path, capsys, engine):
    # Add one explicitly synthetic second shot to a source-derived test database.
    with sqlite3.connect(built_db) as connection:
        connection.row_factory = sqlite3.Row
        shot = dict(connection.execute("SELECT * FROM events WHERE event_index=192").fetchone())
        shot.update(
            event_index=193, raw_event_id=str(UUID(int=193)),
            timestamp_raw="00:04:41.798", timestamp_ms=shot["timestamp_ms"] + 1000,
            outcome_id=97, outcome_name="Goal",
        )
        connection.execute(
            f"INSERT INTO events ({', '.join(shot)}) VALUES ({', '.join('?' for _ in shot)})",
            tuple(shot.values()),
        )
    path = tmp_path / "shots.json"
    path.write_text(json.dumps(pattern(("shot",), 779, duration=0).to_dict()))
    assert main(["search", "--engine", engine, "--query", str(path), "--db", str(built_db)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["result_count"] == 2
    assert [hit["matched_indices"] for hit in result["results"]] == [[192], [193]]
    assert [hit["matched_steps"][0]["event"]["outcome_name"] for hit in result["results"]] == ["Saved", "Goal"]


def test_benchmark_cli_does_not_overwrite_its_input(tmp_path, capsys):
    path = tmp_path / "queries.json"
    original = '{"queries": []}'
    path.write_text(original)
    assert main([
        "benchmark", "--db", str(tmp_path / "db.sqlite"), "--queries", str(path),
        "--json-report", str(path),
    ]) == 2
    assert "cannot overwrite" in capsys.readouterr().err
    assert path.read_text() == original


@pytest.mark.parametrize("content", [b"invalid JSON", b"[]", b'\xff'])
def test_cli_invalid_query_fails_clearly(built_db, tmp_path, capsys, content):
    path = tmp_path / "bad.json"
    path.write_bytes(content)
    assert main(["search", "--query", str(path), "--db", str(built_db)]) == 2
    assert "Search error:" in capsys.readouterr().err


def test_missing_invalid_schema_and_inconsistent_database_fail_without_creation(tmp_path, built_db):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(RepositoryError, match="does not exist"):
        load_dataset(missing)
    assert not missing.exists()
    with sqlite3.connect(built_db) as conn:
        conn.execute("UPDATE build_info SET schema_version=999")
    with pytest.raises(RepositoryError, match="schema version"):
        load_dataset(built_db)


def test_loader_rejects_timestamp_disagreement(built_db):
    with sqlite3.connect(built_db) as conn:
        conn.execute("UPDATE events SET timestamp_ms=0 WHERE event_index=324")
    with pytest.raises(RepositoryError, match="timestamp columns disagree"):
        load_dataset(built_db)


def test_anomalous_unbounded_span_does_not_claim_a_reliable_duration(built_db):
    dataset = load_dataset(built_db)
    original = next(group for group in dataset.groups if group.possession == 18)
    first = replace(original.events[0], timestamp=EventTime("00:00:02.000"))
    second = replace(original.events[-1], timestamp=EventTime("00:00:01.000"), team_id=779, team_name="Argentina")
    group = OfficialPossession.from_events((first, second))
    engine = ScanSearch(replace(dataset, groups=(group,)))
    assert not engine.search(pattern(("pass", "carry"), 779, 5000)).results
    hit = engine.search(pattern(("pass", "carry"), 779)).results[0].to_dict()
    assert hit["duration_ms"] is None
    assert hit["timestamps_monotonic"] is False
    assert hit["source_timestamp_delta_ms"] == -1000


def test_loader_excludes_stored_period_five_without_deleting_it(built_db):
    with sqlite3.connect(built_db) as conn:
        conn.execute("UPDATE events SET period=5 WHERE event_index=327")
    dataset = load_dataset(built_db)
    assert all(event.period != 5 for group in dataset.groups for event in group.events)
    with sqlite3.connect(built_db) as conn:
        assert conn.execute("SELECT period FROM events WHERE event_index=327").fetchone()[0] == 5


@pytest.mark.parametrize("engine", ["scan", "index"])
def test_cli_plot_writes_png_and_full_source_evidence(built_db, tmp_path, capsys, engine):
    path = tmp_path / "query.json"
    path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    output = tmp_path / "plots/france.png"
    assert main([
        "plot", "--engine", engine, "--query", str(path), "--db", str(built_db), "--output", str(output),
    ]) == 0
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    evidence = json.loads(output.with_suffix(".json").read_text())
    assert evidence["source_result"]["matched_indices"] == [327]
    assert evidence["source_result"]["target_team_id"] == 771
    assert evidence["source_result"]["matched_steps"][0]["event"]["possession_team_id"] == 779
    assert evidence["plotted_actions"][0]["plot_start"] == pytest.approx([26.4, 20.2])
    assert "Image:" in capsys.readouterr().out


def test_cli_plot_does_not_overwrite_query_through_json_sidecar(tmp_path, capsys):
    path = tmp_path / "query.json"
    original = json.dumps(pattern(("shot",), 779).to_dict())
    path.write_text(original)
    output = path.with_suffix(".png")
    assert main([
        "plot", "--query", str(path), "--db", str(tmp_path / "missing.sqlite"), "--output", str(output),
    ]) == 2
    assert "cannot overwrite" in capsys.readouterr().err
    assert path.read_text() == original and not output.exists()


@pytest.mark.parametrize("selection", [0, -1, 2])
def test_cli_plot_rejects_invalid_result_without_writing(built_db, tmp_path, capsys, selection):
    path = tmp_path / "query.json"
    path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    output = tmp_path / "plot.png"
    assert main([
        "plot", "--query", str(path), "--db", str(built_db), "--output", str(output), "--result", str(selection),
    ]) == 2
    assert "Pitch plot error:" in capsys.readouterr().err
    assert not output.exists() and not output.with_suffix(".json").exists()


def test_cli_plot_zero_hits_leaves_no_image(built_db, tmp_path, capsys):
    path = tmp_path / "query.json"
    path.write_text(json.dumps(pattern(("pass", "carry"), 779).to_dict()))
    output = tmp_path / "plot.png"
    assert main([
        "plot", "--query", str(path), "--db", str(built_db), "--output", str(output),
    ]) == 2
    assert "no matching sequences" in capsys.readouterr().err
    assert not output.exists() and not output.with_suffix(".json").exists()


def test_cli_replay_exports_identical_scan_and_index_timelines(built_db, tmp_path, capsys):
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    original_db = built_db.read_bytes()
    payloads, html_files = [], []
    for engine in ("scan", "index"):
        output = tmp_path / "replays" / f"{engine}.html"
        assert main([
            "replay", "--engine", engine, "--query", str(query_path),
            "--db", str(built_db), "--output", str(output),
        ]) == 0
        captured = capsys.readouterr()
        assert "Replay result 1/1" in captured.out
        assert "HTML:" in captured.out and "Evidence:" in captured.out
        assert not captured.err
        payload = json.loads(output.with_suffix(".json").read_text())
        html = output.read_text()
        assert "<!doctype html>" in html.lower()
        assert 'type="module"' in html
        assert payload["timeline_id"] in html
        assert payload["source_result"]["matched_indices"] == [327]
        assert payload["target_team_id"] == 771
        assert payload["segments"][0]["source_duration_ms"] == 967
        assert payload["segments"][0]["kind"] == "motion"
        assert payload["segments"][0]["start"] == pytest.approx([26.4, 59.8])
        assert payload["source_result"]["matched_steps"][0]["event"]["possession_team_id"] == 779
        payloads.append(payload)
        html_files.append(html)
    assert payloads[0] == payloads[1]
    assert html_files[0] == html_files[1]
    assert built_db.read_bytes() == original_db
    assert not list((tmp_path / "replays").glob(".replay-*"))


@pytest.mark.parametrize("selection", [0, -1, 2])
def test_cli_replay_rejects_invalid_result_without_writing(built_db, tmp_path, capsys, selection):
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    output = tmp_path / "invalid.html"
    assert main([
        "replay", "--query", str(query_path), "--db", str(built_db),
        "--result", str(selection), "--output", str(output),
    ]) == 2
    assert "Replay error:" in capsys.readouterr().err
    assert not output.exists() and not output.with_suffix(".json").exists()


def test_cli_replay_zero_hits_leaves_no_export(built_db, tmp_path, capsys):
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(pattern(("pass", "carry"), 779).to_dict()))
    output = tmp_path / "empty.html"
    assert main([
        "replay", "--query", str(query_path), "--db", str(built_db), "--output", str(output),
    ]) == 2
    assert "no matching sequences" in capsys.readouterr().err
    assert not output.exists() and not output.with_suffix(".json").exists()


def test_cli_replay_sidecar_cannot_overwrite_its_query(tmp_path, capsys):
    query_path = tmp_path / "query.json"
    original = json.dumps(pattern(("shot",), 779).to_dict())
    query_path.write_text(original)
    output = query_path.with_suffix(".html")
    assert main([
        "replay", "--query", str(query_path), "--db", str(tmp_path / "missing.sqlite"),
        "--output", str(output),
    ]) == 2
    assert "cannot overwrite" in capsys.readouterr().err
    assert query_path.read_text() == original
    assert not output.exists()


@pytest.mark.parametrize("database_suffix", [".html", ".json"])
def test_cli_replay_neither_output_can_overwrite_database(built_db, tmp_path, capsys, database_suffix):
    # SQLite can be read from any suffix; guard both the HTML path and its sidecar.
    database_alias = tmp_path / f"database{database_suffix}"
    original = built_db.read_bytes()
    database_alias.write_bytes(original)
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    output = tmp_path / "database.html"
    assert main([
        "replay", "--query", str(query_path), "--db", str(database_alias), "--output", str(output),
    ]) == 2
    assert "cannot overwrite" in capsys.readouterr().err
    assert database_alias.read_bytes() == original
    other = output.with_suffix(".json") if database_suffix == ".html" else output
    assert not other.exists()


def test_cli_replay_cannot_write_to_raw_source_tree(built_db, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(pattern(("carry",), 771).to_dict()))
    output = tmp_path / "data/raw/replay.html"
    assert main([
        "replay", "--query", str(query_path), "--db", str(built_db), "--output", str(output),
    ]) == 2
    assert "raw sources" in capsys.readouterr().err
    assert not output.exists() and not output.with_suffix(".json").exists()

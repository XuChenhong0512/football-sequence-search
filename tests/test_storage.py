"""Verify rebuild and failure isolation with source-derived match records."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from football_sequence_search.cli import main
from football_sequence_search.source import DataSourceError, load_manifest
from football_sequence_search.storage import BuildError, build_database


COMMIT = "b" * 40
MATCH_ID = 3869685
EVENT_PATH = f"data/events/{MATCH_ID}.json"
FIXTURES = Path(__file__).parent / "fixtures"


def _source_tree(tmp_path: Path) -> tuple[Path, Path]:
    events = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())
    match = json.loads((FIXTURES / "3869685_match.json").read_text())
    payloads = {
        "data/competitions.json": [{"competition_id": 43, "season_id": 106}],
        "data/matches/43/106.json": [match],
        EVENT_PATH: events,
    }
    files = []
    for source_path, payload in payloads.items():
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        local = tmp_path / "data/raw" / COMMIT / source_path
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(content)
        kind = "events" if source_path == EVENT_PATH else (
            "matches" if "/matches/" in source_path else "competitions"
        )
        item = {
            "kind": kind,
            "path": source_path,
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if kind == "events":
            item.update(match_id=MATCH_ID, event_count=len(payload))
        files.append(item)
    manifest = {
        "schema_version": 1,
        "name": "source-derived-test-final",
        "selection": "Final events 324-327 for database tests",
        "source": {
            "repository": "https://github.com/hudl/open-data",
            "commit": COMMIT,
        },
        "competition": {"competition_id": 43, "season_id": 106},
        "matches": [{"match_id": MATCH_ID}],
        "files": files,
    }
    manifest_path = tmp_path / "data/manifests/test.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(manifest))
    return manifest_path, tmp_path / "data/raw" / COMMIT / EVENT_PATH


def _update_events(manifest_path: Path, event_path: Path, content: bytes) -> None:
    event_path.write_bytes(content)
    manifest = json.loads(manifest_path.read_text())
    item = next(row for row in manifest["files"] if row["path"] == EVENT_PATH)
    item["bytes"] = len(content)
    item["sha256"] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(json.dumps(manifest))


def test_build_repeats_without_duplicates_and_preserves_event_evidence(tmp_path: Path) -> None:
    manifest_path, _ = _source_tree(tmp_path)
    manifest = load_manifest(manifest_path)
    db_path = tmp_path / "data/processed/test.sqlite"

    first = build_database(manifest, db_path)
    second = build_database(manifest, db_path)

    assert first == second
    assert (first["input_events"], first["imported_events"]) == (4, 4)
    assert (first["skipped_events"], first["failed_events"]) == (0, 0)
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM source_files").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM ordinary_attack_events").fetchone()[0] == 4
        rows = conn.execute(
            """SELECT event_index, team_id, possession_team_id, timestamp_ms,
                      start_x, end_x, outcome_name, raw_event_id, source_path
               FROM events ORDER BY event_index"""
        ).fetchall()
        assert [row[0] for row in rows] == [324, 325, 326, 327]
        assert [row[1:3] for row in rows] == [
            (779, 779), (779, 779), (771, 779), (771, 779)
        ]
        assert rows[1][3] == rows[2][3] == rows[3][3]
        assert rows[0][4:7] == (88.0, 93.7, "Incomplete")
        assert rows[2][7] == "9bd51f68-de6e-4661-89a6-4b5e2f12283c"
        assert all(row[8] == EVENT_PATH for row in rows)
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"


def test_bad_checksum_does_not_replace_existing_database(tmp_path: Path) -> None:
    manifest_path, event_path = _source_tree(tmp_path)
    manifest = load_manifest(manifest_path)
    db_path = tmp_path / "data/processed/test.sqlite"
    build_database(manifest, db_path)
    previous = db_path.read_bytes()
    original = event_path.read_bytes()
    corrupted = original.replace(b"Argentina", b"Argentinb", 1)
    assert len(corrupted) == len(original)
    event_path.write_bytes(corrupted)

    with pytest.raises(DataSourceError, match="SHA-256 mismatch"):
        build_database(manifest, db_path)

    assert db_path.read_bytes() == previous
    assert not list(db_path.parent.glob(".*.sqlite.tmp"))


def test_changed_manifest_hash_does_not_replace_existing_database(tmp_path: Path) -> None:
    manifest_path, _ = _source_tree(tmp_path)
    db_path = tmp_path / "data/processed/test.sqlite"
    build_database(load_manifest(manifest_path), db_path)
    previous = db_path.read_bytes()
    manifest = json.loads(manifest_path.read_text())
    item = next(row for row in manifest["files"] if row["path"] == EVENT_PATH)
    item["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(DataSourceError, match="SHA-256 mismatch"):
        build_database(load_manifest(manifest_path), db_path)

    assert db_path.read_bytes() == previous


def test_bad_json_with_matching_hash_does_not_replace_database(tmp_path: Path) -> None:
    manifest_path, event_path = _source_tree(tmp_path)
    db_path = tmp_path / "data/processed/test.sqlite"
    build_database(load_manifest(manifest_path), db_path)
    previous = db_path.read_bytes()
    _update_events(manifest_path, event_path, b"not JSON")

    with pytest.raises(DataSourceError, match="invalid JSON"):
        build_database(load_manifest(manifest_path), db_path)

    assert db_path.read_bytes() == previous


def test_duplicate_index_aborts_temporary_build(tmp_path: Path) -> None:
    manifest_path, event_path = _source_tree(tmp_path)
    db_path = tmp_path / "data/processed/test.sqlite"
    build_database(load_manifest(manifest_path), db_path)
    previous = db_path.read_bytes()
    rows = json.loads(event_path.read_text())
    rows[1]["index"] = rows[0]["index"]
    _update_events(manifest_path, event_path, json.dumps(rows).encode())

    with pytest.raises(BuildError, match="index=324.*database constraint failed"):
        build_database(load_manifest(manifest_path), db_path)

    assert db_path.read_bytes() == previous
    assert not list(db_path.parent.glob(".*.sqlite.tmp"))


def test_malformed_event_reports_source_and_keeps_previous_database(tmp_path: Path) -> None:
    manifest_path, event_path = _source_tree(tmp_path)
    db_path = tmp_path / "data/processed/test.sqlite"
    build_database(load_manifest(manifest_path), db_path)
    previous = db_path.read_bytes()
    rows = json.loads(event_path.read_text())
    rows[2]["team"] = None
    _update_events(manifest_path, event_path, json.dumps(rows).encode())

    with pytest.raises(BuildError, match=r"data/events/3869685.json index=326.*team must be an object"):
        build_database(load_manifest(manifest_path), db_path)

    assert db_path.read_bytes() == previous
    assert not list(db_path.parent.glob(".*.sqlite.tmp"))


def test_missing_location_and_period_five_are_retained_and_counted(tmp_path: Path) -> None:
    manifest_path, event_path = _source_tree(tmp_path)
    rows = json.loads(event_path.read_text())
    rows[0].pop("location")
    rows[0]["period"] = 5
    _update_events(manifest_path, event_path, json.dumps(rows).encode())
    db_path = tmp_path / "data/processed/test.sqlite"

    report = build_database(load_manifest(manifest_path), db_path)

    assert report["retained_issue_counts"]["missing_start_location"] == 1
    assert report["retained_issue_counts"]["period_5"] == 1
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM ordinary_attack_events").fetchone()[0] == 3
        assert conn.execute(
            "SELECT period, start_x, start_y FROM events WHERE event_index = 324"
        ).fetchone() == (5, None, None)


def test_cli_rejects_report_path_that_would_overwrite_manifest(tmp_path: Path) -> None:
    manifest_path, _ = _source_tree(tmp_path)
    original = manifest_path.read_bytes()
    db_path = tmp_path / "data/processed/test.sqlite"

    result = main(
        [
            "build", "--manifest", str(manifest_path), "--db", str(db_path),
            "--json-report", str(manifest_path),
        ]
    )

    assert result == 2
    assert manifest_path.read_bytes() == original
    assert not db_path.exists()

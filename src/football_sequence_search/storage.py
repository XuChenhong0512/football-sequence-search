"""Build a versioned SQLite database from a verified StatsBomb manifest."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from football_sequence_search.domain import DataContractError, Event, Match
from football_sequence_search.normalize import ENDPOINT_ACTIONS, normalize_event, normalize_match
from football_sequence_search.source import DataManifest, ManifestFile, REPOSITORY, verify_file


SCHEMA_VERSION = 2
ISSUE_NAMES = (
    "missing_start_location",
    "missing_end_location",
    "out_of_bounds_start",
    "out_of_bounds_end",
    "missing_player",
    "period_5",
    "timestamp_regressions",
)


class BuildError(RuntimeError):
    """A database build failed; any existing published database is unchanged."""


SCHEMA = """
CREATE TABLE build_info (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    manifest_name TEXT NOT NULL,
    source_repository TEXT NOT NULL,
    source_commit TEXT NOT NULL,
    competition_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL
) STRICT;

CREATE TABLE source_files (
    path TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('competitions', 'matches', 'events')),
    match_id INTEGER,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    sha256 TEXT NOT NULL,
    event_count INTEGER,
    source_commit TEXT NOT NULL
) STRICT;

CREATE TABLE matches (
    match_id INTEGER PRIMARY KEY CHECK (match_id > 0),
    competition_id INTEGER NOT NULL,
    season_id INTEGER NOT NULL,
    match_date TEXT NOT NULL,
    stage_name TEXT NOT NULL,
    home_team_id INTEGER NOT NULL,
    home_team_name TEXT NOT NULL,
    away_team_id INTEGER NOT NULL,
    away_team_name TEXT NOT NULL,
    home_score INTEGER NOT NULL,
    away_score INTEGER NOT NULL,
    source_path TEXT NOT NULL REFERENCES source_files(path)
) STRICT;

CREATE TABLE events (
    match_id INTEGER NOT NULL REFERENCES matches(match_id),
    event_index INTEGER NOT NULL CHECK (event_index > 0),
    raw_event_id TEXT NOT NULL UNIQUE,
    period INTEGER NOT NULL CHECK (period > 0),
    timestamp_raw TEXT NOT NULL,
    timestamp_ms INTEGER NOT NULL CHECK (timestamp_ms >= 0),
    type_id INTEGER NOT NULL,
    type_name TEXT NOT NULL,
    team_id INTEGER NOT NULL,
    team_name TEXT NOT NULL,
    possession INTEGER NOT NULL CHECK (possession > 0),
    possession_team_id INTEGER NOT NULL,
    possession_team_name TEXT NOT NULL,
    player_id INTEGER,
    player_name TEXT,
    start_x REAL,
    start_y REAL,
    end_x REAL,
    end_y REAL,
    end_height REAL,
    outcome_id INTEGER,
    outcome_name TEXT,
    source_path TEXT NOT NULL REFERENCES source_files(path),
    duration_ms INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    recipient_id INTEGER CHECK (recipient_id IS NULL OR recipient_id > 0),
    recipient_name TEXT,
    PRIMARY KEY (match_id, event_index),
    CHECK ((player_id IS NULL) = (player_name IS NULL)),
    CHECK ((outcome_id IS NULL) = (outcome_name IS NULL)),
    CHECK ((recipient_id IS NULL) = (recipient_name IS NULL)),
    CHECK (recipient_id IS NULL OR type_name = 'Pass'),
    CHECK ((start_x IS NULL) = (start_y IS NULL)),
    CHECK ((end_x IS NULL) = (end_y IS NULL)),
    CHECK (end_height IS NULL OR end_x IS NOT NULL)
) STRICT;

CREATE INDEX idx_events_official_group_order
    ON events (match_id, period, possession, event_index);

CREATE VIEW ordinary_attack_events AS
    SELECT * FROM events WHERE period BETWEEN 1 AND 4;
"""


EVENT_INSERT = """
INSERT INTO events (
    match_id, event_index, raw_event_id, period, timestamp_raw, timestamp_ms,
    type_id, type_name, team_id, team_name, possession,
    possession_team_id, possession_team_name, player_id, player_name,
    start_x, start_y, end_x, end_y, end_height,
    outcome_id, outcome_name, source_path, duration_ms, recipient_id, recipient_name
) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
"""


def _verified_metadata(manifest: DataManifest) -> dict[int, dict[str, Any]]:
    """Check every pinned input before a new database is created."""
    by_path = {item.path: item for item in manifest.files}
    competition_rows = verify_file(manifest, by_path["data/competitions.json"])
    if not any(
        isinstance(row, dict)
        and row.get("competition_id") == manifest.competition_id
        and row.get("season_id") == manifest.season_id
        for row in competition_rows
    ):
        raise BuildError("manifest competition and season are absent from competitions.json")

    metadata_path = f"data/matches/{manifest.competition_id}/{manifest.season_id}.json"
    match_rows = verify_file(manifest, by_path[metadata_path])
    matches: dict[int, dict[str, Any]] = {}
    for row in match_rows:
        if not isinstance(row, dict) or type(row.get("match_id")) is not int:
            raise BuildError(f"{metadata_path}: malformed match ID")
        if row["match_id"] in matches:
            raise BuildError(f"{metadata_path}: duplicate match ID {row['match_id']}")
        matches[row["match_id"]] = row
    missing = set(manifest.match_ids) - matches.keys()
    if missing:
        raise BuildError(f"{metadata_path}: missing selected match IDs {sorted(missing)}")

    for match_id in manifest.match_ids:
        verify_file(manifest, by_path[f"data/events/{match_id}.json"])
    return matches


def _event_values(event: Event) -> tuple[object, ...]:
    start, end = event.start_location, event.end_location
    return (
        event.match_id, event.index, event.raw_event_id, event.period,
        event.timestamp.raw, event.timestamp.milliseconds,
        event.type_id, event.type_name, event.team_id, event.team_name,
        event.possession, event.possession_team_id, event.possession_team_name,
        event.player_id, event.player_name,
        start.x if start else None, start.y if start else None,
        end.x if end else None, end.y if end else None,
        end.height if end else None,
        event.outcome_id, event.outcome_name, event.source_path,
        event.duration_ms, event.recipient_id, event.recipient_name,
    )


def _record_issues(event: Event, issues: Counter[str], last_ms: dict[int, int]) -> None:
    if event.start_location is None:
        issues["missing_start_location"] += 1
    elif not event.start_location.in_pitch:
        issues["out_of_bounds_start"] += 1
    if event.type_name in ENDPOINT_ACTIONS:
        if event.end_location is None:
            issues["missing_end_location"] += 1
        elif not event.end_location.in_pitch:
            issues["out_of_bounds_end"] += 1
    if event.player_id is None:
        issues["missing_player"] += 1
    if event.period == 5:
        issues["period_5"] += 1
    previous_ms = last_ms.get(event.period)
    if previous_ms is not None and event.timestamp.milliseconds < previous_ms:
        issues["timestamp_regressions"] += 1
    last_ms[event.period] = event.timestamp.milliseconds


def _insert_source_files(conn: sqlite3.Connection, manifest: DataManifest) -> None:
    conn.executemany(
        """INSERT INTO source_files
           (path, kind, match_id, size_bytes, sha256, event_count, source_commit)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            (
                item.path, item.kind, item.match_id, item.size_bytes,
                item.sha256, item.event_count, manifest.commit,
            )
            for item in manifest.files
        ),
    )


def _insert_match(conn: sqlite3.Connection, match: Match) -> None:
    conn.execute(
        """INSERT INTO matches (
            match_id, competition_id, season_id, match_date, stage_name,
            home_team_id, home_team_name, away_team_id, away_team_name,
            home_score, away_score, source_path
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            match.match_id, match.competition_id, match.season_id,
            match.match_date.isoformat(), match.stage_name,
            match.home_team_id, match.home_team_name,
            match.away_team_id, match.away_team_name,
            match.home_score, match.away_score, match.source_path,
        ),
    )


def _import_matches(
    conn: sqlite3.Connection, manifest: DataManifest, metadata: dict[int, dict[str, Any]]
) -> list[dict[str, Any]]:
    source_path = f"data/matches/{manifest.competition_id}/{manifest.season_id}.json"
    by_path: dict[str, ManifestFile] = {item.path: item for item in manifest.files}
    summaries = []
    for match_id in manifest.match_ids:
        try:
            match = normalize_match(metadata[match_id], source_path=source_path)
        except DataContractError as exc:
            raise BuildError(f"{source_path} match {match_id}: {exc}") from exc
        if (match.competition_id, match.season_id) != (
            manifest.competition_id, manifest.season_id
        ):
            raise BuildError(f"{source_path} match {match_id}: competition or season mismatch")
        _insert_match(conn, match)

        event_path = f"data/events/{match_id}.json"
        raw_events = verify_file(manifest, by_path[event_path])
        issues: Counter[str] = Counter()
        last_ms: dict[int, int] = {}
        imported = 0
        for raw in sorted(raw_events, key=lambda row: row["index"]):
            source_label = f"{event_path} index={raw.get('index')} id={raw.get('id')}"
            try:
                event = normalize_event(raw, match_id=match_id, source_path=event_path)
            except DataContractError as exc:
                raise BuildError(f"{source_label}: {exc}") from exc
            teams = {match.home_team_id, match.away_team_id}
            if event.team_id not in teams or event.possession_team_id not in teams:
                raise BuildError(f"{source_label}: team ID is absent from match metadata")
            try:
                conn.execute(EVENT_INSERT, _event_values(event))
            except sqlite3.IntegrityError as exc:
                raise BuildError(f"{source_label}: database constraint failed: {exc}") from exc
            _record_issues(event, issues, last_ms)
            imported += 1
        summaries.append(
            {
                "match_id": match_id,
                "input_events": len(raw_events),
                "imported_events": imported,
                "skipped_events": 0,
                "failed_events": 0,
                "retained_issue_counts": {name: issues[name] for name in ISSUE_NAMES},
            }
        )
    return summaries


def _check_database(
    conn: sqlite3.Connection, manifest: DataManifest, summaries: list[dict[str, Any]]
) -> None:
    expected_by_match = {
        item.match_id: item.event_count for item in manifest.files if item.kind == "events"
    }
    expected_events = sum(expected_by_match.values())
    counts = (
        conn.execute("SELECT COUNT(*) FROM source_files").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0],
        conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
    )
    if counts != (len(manifest.files), len(manifest.match_ids), expected_events):
        raise BuildError(f"database count mismatch: {counts}")
    actual_by_match = dict(
        conn.execute("SELECT match_id, COUNT(*) FROM events GROUP BY match_id").fetchall()
    )
    if not all(
        row["input_events"] == row["imported_events"] == actual_by_match.get(row["match_id"])
        == expected_by_match[row["match_id"]]
        for row in summaries
    ):
        raise BuildError("database per-match counts do not match verified source files")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise BuildError("database foreign key check failed")
    if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise BuildError("database integrity check failed")


def build_database(manifest: DataManifest, db_path: str | Path) -> dict[str, Any]:
    """Rebuild in a temporary file and publish only after every input passes."""
    destination = Path(db_path).expanduser().resolve()
    if destination.suffix != ".sqlite":
        raise BuildError("database path must end in .sqlite")
    if destination.is_relative_to(manifest.repository_root / "data/raw"):
        raise BuildError("database path cannot be inside data/raw")

    metadata = _verified_metadata(manifest)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{destination.stem}-", suffix=".sqlite.tmp", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(temp_name)
    try:
        conn = sqlite3.connect(temporary)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(SCHEMA)
            with conn:
                conn.execute(
                    """INSERT INTO build_info VALUES (1, ?, ?, ?, ?, ?, ?)""",
                    (
                        SCHEMA_VERSION, manifest.name, REPOSITORY, manifest.commit,
                        manifest.competition_id, manifest.season_id,
                    ),
                )
                _insert_source_files(conn, manifest)
                summaries = _import_matches(conn, manifest, metadata)
                _check_database(conn, manifest, summaries)
        finally:
            conn.close()
        os.replace(temporary, destination)
    except (OSError, sqlite3.Error) as exc:
        raise BuildError(f"cannot publish database {destination}: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)

    total_issues = {
        name: sum(row["retained_issue_counts"][name] for row in summaries)
        for name in ISSUE_NAMES
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "manifest_name": manifest.name,
        "source_repository": REPOSITORY,
        "source_commit": manifest.commit,
        "source_file_count": len(manifest.files),
        "match_count": len(summaries),
        "input_events": sum(row["input_events"] for row in summaries),
        "imported_events": sum(row["imported_events"] for row in summaries),
        "skipped_events": 0,
        "failed_events": 0,
        "retained_issue_counts": total_issues,
        "matches": summaries,
    }


def render_import_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Development database import",
        "",
        f"Source: [StatsBomb Open Data]({REPOSITORY}/tree/{report['source_commit']}) "
        f"at commit `{report['source_commit']}`. "
        "File hashes are pinned in [the manifest](../data/manifests/dev.json).",
        "",
        f"Imported **{report['imported_events']:,} of {report['input_events']:,} events** "
        f"from **{report['match_count']} matches** and "
        f"{report['source_file_count']} verified files. "
        f"Skipped: {report['skipped_events']}; failed: {report['failed_events']}.",
        "",
        "| Match ID | Input | Imported | Skipped | Failed | Missing start | Missing endpoint | Period 5 | Timestamp regressions |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in report["matches"]:
        issues = row["retained_issue_counts"]
        lines.append(
            f"| {row['match_id']} | {row['input_events']:,} | "
            f"{row['imported_events']:,} | {row['skipped_events']} | "
            f"{row['failed_events']} | {issues['missing_start_location']} | "
            f"{issues['missing_end_location']} | {issues['period_5']} | "
            f"{issues['timestamp_regressions']} |"
        )
    lines.extend(["", "## Retained data-quality conditions", ""])
    for name, count in report["retained_issue_counts"].items():
        lines.append(f"- `{name}`: {count:,}")
    lines.extend(
        [
            "",
            "All source events remain in `events`; `ordinary_attack_events` is a "
            "view limited to periods 1–4. Missing and out-of-bounds points "
            "remain in the database and are not imputed. The database file is "
            "generated locally under `data/processed/` and is not committed.",
            "",
        ]
    )
    return "\n".join(lines)


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_import_report(report: dict[str, Any], markdown_path: Path, json_path: Path) -> None:
    _atomic_write(markdown_path, render_import_markdown(report))
    _atomic_write(json_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n")

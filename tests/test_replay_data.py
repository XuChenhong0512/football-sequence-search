"""Replay metadata is source-derived and survives normalize/build/load/export."""

import hashlib
import json
import sqlite3
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from football_sequence_search.domain import DataContractError
from football_sequence_search.normalize import normalize_event
from football_sequence_search.query import QueryCatalogError, load_available_teams
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.results import event_to_dict
from football_sequence_search.source import load_manifest
from football_sequence_search.storage import SCHEMA_VERSION, build_database


FIXTURES = Path(__file__).parent / "fixtures"
MATCH_ID = 3869685
EVENT_PATH = f"data/events/{MATCH_ID}.json"
COMMIT = "b" * 40


def _raw_pass():
    return deepcopy(json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())[0])


def _normalize(raw):
    return normalize_event(raw, match_id=MATCH_ID, source_path=EVENT_PATH)


@pytest.mark.parametrize(
    "seconds, expected",
    [(0, 0), (0.0005, 1), (0.0015, 2), (1.2345, 1235), (0.582273, 582)],
)
def test_source_duration_rounds_to_milliseconds_with_half_values_up(seconds, expected):
    raw = _raw_pass()
    raw["duration"] = seconds
    assert _normalize(raw).duration_ms == expected


def test_missing_duration_and_recipient_stay_unknown():
    raw = _raw_pass()
    raw.pop("duration", None)
    raw["pass"].pop("recipient", None)
    event = _normalize(raw)
    assert event.duration_ms is None
    assert event.recipient_id is None and event.recipient_name is None


@pytest.mark.parametrize("seconds", [True, False, -0.01, "1.2", float("nan"), float("inf"), float("-inf")])
def test_malformed_duration_is_not_silently_used_as_playback_time(seconds):
    raw = _raw_pass()
    raw["duration"] = seconds
    with pytest.raises(DataContractError, match="duration"):
        _normalize(raw)


def test_incomplete_pass_recipient_is_preserved_without_claiming_completion():
    raw = _raw_pass()
    event = _normalize(raw)
    assert event.outcome_name == "Incomplete"
    assert (event.recipient_id, event.recipient_name) == (27886, "Alexis Mac Allister")
    serialized = event_to_dict(event)
    assert serialized["recipient_id"] == 27886
    assert serialized["duration_ms"] == 582
    assert serialized["outcome_name"] == "Incomplete"


@pytest.mark.parametrize(
    "recipient",
    [{"id": 0, "name": "Player"}, {"id": True, "name": "Player"}, {"id": 1}, {"id": 1, "name": ""}],
)
def test_invalid_recipient_identity_fails_with_field_context(recipient):
    raw = _raw_pass()
    raw["pass"]["recipient"] = recipient
    with pytest.raises(DataContractError, match="pass.recipient"):
        _normalize(raw)


def test_nonpass_event_does_not_inherit_a_stray_pass_recipient():
    raw = _raw_pass()
    raw["type"] = {"id": 16, "name": "Shot"}
    raw["shot"] = {"end_location": [120, 40, 0.8]}
    event = _normalize(raw)
    assert event.recipient_id is None and event.recipient_name is None


@pytest.mark.parametrize("duration", [-1, True, 0.5])
def test_domain_duration_requires_integer_milliseconds(duration):
    with pytest.raises(DataContractError, match="duration_ms"):
        replace(_normalize(_raw_pass()), duration_ms=duration)


def test_domain_recipient_identity_requires_a_pair_and_pass_action():
    event = _normalize(_raw_pass())
    with pytest.raises(DataContractError, match="both be present"):
        replace(event, recipient_name=None)
    with pytest.raises(DataContractError, match="only defined for Pass"):
        replace(event, type_name="Carry", type_id=43)


def _build_source_database(tmp_path):
    events = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())
    payloads = {
        "data/competitions.json": [{"competition_id": 43, "season_id": 106}],
        "data/matches/43/106.json": [json.loads((FIXTURES / "3869685_match.json").read_text())],
        EVENT_PATH: events,
    }
    files = []
    for source_path, payload in payloads.items():
        content = json.dumps(payload).encode()
        path = tmp_path / "data/raw" / COMMIT / source_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        kind = "events" if source_path == EVENT_PATH else "matches" if "/matches/" in source_path else "competitions"
        item = {"kind": kind, "path": source_path, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        if kind == "events":
            item.update(match_id=MATCH_ID, event_count=len(events))
        files.append(item)
    manifest_path = tmp_path / "data/manifests/test.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps({
        "schema_version": 1, "name": "replay-data-test", "selection": "Pinned event excerpt",
        "source": {"repository": "https://github.com/hudl/open-data", "commit": COMMIT},
        "competition": {"competition_id": 43, "season_id": 106},
        "matches": [{"match_id": MATCH_ID}], "files": files,
    }))
    database = tmp_path / "data/processed/test.sqlite"
    report = build_database(load_manifest(manifest_path), database)
    return database, report


def test_replay_metadata_survives_source_database_loader_and_export(tmp_path):
    database, report = _build_source_database(tmp_path)
    assert SCHEMA_VERSION == 2
    assert report["schema_version"] == 2
    assert report["input_events"] == report["imported_events"] == 4
    dataset = load_dataset(database)
    events = {event.index: event for group in dataset.groups for event in group.events}
    assert events[324].duration_ms == 582
    assert events[325].duration_ms is None
    assert events[326].duration_ms == 0
    assert events[327].duration_ms == 967
    assert events[324].recipient_name == "Alexis Mac Allister"
    assert events[324].outcome_name == "Incomplete"
    assert event_to_dict(events[324])["recipient_id"] == 27886
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT duration_ms, recipient_id, recipient_name FROM events WHERE event_index=324").fetchone() == (
            582, 27886, "Alexis Mac Allister"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE events SET duration_ms=-1 WHERE event_index=324")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE events SET recipient_name=NULL WHERE event_index=324")


def test_old_schema_is_rejected_with_rebuild_instructions(tmp_path):
    database = tmp_path / "schema1.sqlite"
    with sqlite3.connect(database) as conn:
        conn.executescript("CREATE TABLE build_info (id INTEGER, schema_version INTEGER); INSERT INTO build_info VALUES (1,1);")
    with pytest.raises(RepositoryError, match="rebuild.*build command"):
        load_dataset(database)
    with pytest.raises(QueryCatalogError, match="rebuild.*build command"):
        load_available_teams(database)

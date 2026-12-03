"""Shared query validation and spatial predicates on real event fixtures."""

import json
import sqlite3
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from football_sequence_search.cli import main
from football_sequence_search.domain import PitchPoint
from football_sequence_search.normalize import normalize_event
from football_sequence_search.query import (
    PatternQuery,
    QueryCatalogError,
    QueryStep,
    QueryValidationError,
    load_available_teams,
    validate_query,
)
from football_sequence_search.zones import point_in_zone, zone_for_point
from football_sequence_search.storage import SCHEMA_VERSION


FIXTURES = Path(__file__).parent / "fixtures"
MATCH_ID = 3869685
TEAMS = {779, 771}


def _valid_query() -> dict:
    return {
        "team_id": 779,
        "steps": [
            {"action": "pass_or_carry", "zone": "right_channel", "point": "start"},
            {"action": "shot", "zone": None, "point": None},
        ],
        "max_duration_ms": 15000,
        "same_official_possession": True,
    }


def _fixture_event(filename: str):
    raw = json.loads((FIXTURES / filename).read_text())
    return normalize_event(raw, match_id=MATCH_ID, source_path=f"data/events/{MATCH_ID}.json")


def test_query_is_canonical_immutable_and_does_not_mutate_input() -> None:
    raw = _valid_query()
    original = deepcopy(raw)

    query = validate_query(raw, TEAMS)

    assert isinstance(query, PatternQuery)
    assert query.to_dict() == original
    assert raw == original
    assert query.steps == (
        QueryStep("pass_or_carry", "right_channel", "start"),
        QueryStep("shot", None, None),
    )
    with pytest.raises(AttributeError):
        query.team_id = 771


def test_one_and_five_steps_and_zero_or_null_duration_are_valid() -> None:
    raw = _valid_query()
    raw["team_id"] = None
    raw["steps"] = [raw["steps"][0]]
    raw["max_duration_ms"] = 0
    assert validate_query(raw, TEAMS).max_duration_ms == 0

    raw["steps"] *= 5
    raw["max_duration_ms"] = None
    assert len(validate_query(raw, TEAMS).steps) == 5


def test_optional_step_filters_survive_round_trip_and_null_is_unrestricted() -> None:
    raw = _valid_query()
    raw["steps"][1].update(player_id=123, shot_outcome="Goal")
    query = validate_query(raw, TEAMS, available_players=frozenset({123, 456}))
    assert query.steps[1] == QueryStep("shot", None, None, player_id=123, shot_outcome="Goal")
    assert query.to_dict() == raw

    raw["steps"][1].update(player_id=None, shot_outcome=None)
    assert validate_query(raw, TEAMS).to_dict() == _valid_query()


@pytest.mark.parametrize(
    ("replacement", "expected_field"),
    [
        ({"player_id": True}, "player_id"),
        ({"player_id": -1}, "player_id"),
        ({"player_id": "123"}, "player_id"),
        ({"player_id": 456}, "player_id"),
        ({"shot_outcome": "goal"}, "shot_outcome"),
        ({"shot_outcome": ["Goal"]}, "shot_outcome"),
        ({"action": "pass_or_carry", "shot_outcome": "Goal"}, "shot_outcome"),
    ],
)
def test_invalid_player_or_outcome_filters_report_the_step(replacement, expected_field) -> None:
    raw = _valid_query()
    raw["steps"][1].update(replacement)
    with pytest.raises(QueryValidationError) as error:
        validate_query(raw, TEAMS, available_players=frozenset({123}))
    assert error.value.field == f"steps[1].{expected_field}"


@pytest.mark.parametrize(
    ("field", "value", "expected_field"),
    [
        ("team_id", 99999, "team_id"),
        ("team_id", True, "team_id"),
        ("team_id", "779", "team_id"),
        ("max_duration_ms", -1, "max_duration_ms"),
        ("max_duration_ms", 1.5, "max_duration_ms"),
        ("max_duration_ms", False, "max_duration_ms"),
        ("same_official_possession", False, "same_official_possession"),
        ("same_official_possession", 1, "same_official_possession"),
        ("steps", [], "steps"),
        ("steps", [{"action": "shot", "zone": None, "point": None}] * 6, "steps"),
    ],
)
def test_query_rejects_invalid_top_level_values(field, value, expected_field) -> None:
    raw = _valid_query()
    raw[field] = value
    with pytest.raises(QueryValidationError) as error:
        validate_query(raw, TEAMS)
    assert error.value.field == expected_field


@pytest.mark.parametrize(
    ("replacement", "expected_field"),
    [
        ({"action": "Pass", "zone": None, "point": None}, "steps[0].action"),
        ({"action": "传球", "zone": None, "point": None}, "steps[0].action"),
        ({"action": "pass", "zone": "left", "point": "start"}, "steps[0].zone"),
        ({"action": "pass", "zone": "left_channel", "point": None}, "steps[0].point"),
        ({"action": "pass", "zone": None, "point": "start"}, "steps[0].point"),
        ({"action": "pass", "zone": None, "point": "middle"}, "steps[0].point"),
        ({"action": "pass", "zone": None}, "steps[0].point"),
        ({"action": "pass", "zone": None, "point": None, "successful": True}, "steps[0].successful"),
        ("pass", "steps[0]"),
    ],
)
def test_query_rejects_invalid_step_with_precise_path(replacement, expected_field) -> None:
    raw = _valid_query()
    raw["steps"][0] = replacement
    with pytest.raises(QueryValidationError) as error:
        validate_query(raw, TEAMS)
    assert error.value.field == expected_field


def test_unknown_fields_and_unsupported_tracking_get_explicit_errors() -> None:
    raw = _valid_query()
    raw["continuous_possession"] = True
    with pytest.raises(QueryValidationError, match="uninterrupted team control") as error:
        validate_query(raw, TEAMS)
    assert error.value.field == "continuous_possession"

    raw = _valid_query()
    raw["player_trajectories"] = True
    with pytest.raises(QueryValidationError, match="continuous player tracking"):
        validate_query(raw, TEAMS)

    raw = _valid_query()
    raw.pop("team_id")
    with pytest.raises(QueryValidationError) as error:
        validate_query(raw, TEAMS)
    assert error.value.field == "team_id"


@pytest.mark.parametrize("raw", [None, [], "query"])
def test_query_requires_json_object(raw) -> None:
    with pytest.raises(QueryValidationError) as error:
        validate_query(raw, TEAMS)
    assert error.value.field == "query"


@pytest.mark.parametrize(
    ("point", "expected"),
    [
        (PitchPoint(0, 0), "left_channel"),
        (PitchPoint(120, 31.999), "left_channel"),
        (PitchPoint(60, 32), "center_channel"),
        (PitchPoint(60, 47.999), "center_channel"),
        (PitchPoint(60, 48), "right_channel"),
        (PitchPoint(120, 80), "right_channel"),
        (PitchPoint(-0.001, 40), None),
        (PitchPoint(120.001, 40), None),
        (PitchPoint(60, -0.001), None),
        (PitchPoint(60, 80.001), None),
        (None, None),
    ],
)
def test_pitch_band_boundaries_and_invalid_points(point, expected) -> None:
    assert zone_for_point(point) == expected
    if expected is not None:
        assert point_in_zone(point, expected)
    else:
        assert not point_in_zone(point, "center_channel")


def test_unknown_zone_cannot_silently_be_treated_as_no_match() -> None:
    with pytest.raises(ValueError, match="unknown zone"):
        point_in_zone(PitchPoint(60, 40), "wing")


def test_real_events_distinguish_action_start_end_and_incomplete_pass() -> None:
    shot = _fixture_event("3869685_shot_192.json")
    pass_raw = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())[0]
    incomplete_pass = normalize_event(
        pass_raw, match_id=MATCH_ID, source_path=f"data/events/{MATCH_ID}.json"
    )

    assert QueryStep("shot", "left_channel", "start").matches_event(shot)
    assert QueryStep("shot", "center_channel", "end").matches_event(shot)
    assert not QueryStep("shot", "left_channel", "end").matches_event(shot)
    assert not QueryStep("pass", None, None).matches_event(shot)
    assert incomplete_pass.outcome_name == "Incomplete"
    assert QueryStep("pass", None, None).matches_event(incomplete_pass)
    assert QueryStep("pass_or_carry", None, None).matches_event(incomplete_pass)
    assert not QueryStep("carry", None, None).matches_event(incomplete_pass)
    assert not QueryStep("pass", "left_channel", "start").matches_event(
        replace(incomplete_pass, start_location=None)
    )
    assert not QueryStep("shot", "center_channel", "end").matches_event(
        replace(shot, end_location=PitchPoint(121, 38.3))
    )


def _catalog_database(path: Path) -> None:
    with sqlite3.connect(path) as conn:
        conn.executescript(
            f"""CREATE TABLE build_info (id INTEGER, schema_version INTEGER);
               INSERT INTO build_info VALUES (1, {SCHEMA_VERSION});
               CREATE TABLE matches (home_team_id INTEGER, away_team_id INTEGER);
               INSERT INTO matches VALUES (779, 771);"""
        )


def test_cli_uses_same_validator_and_prints_canonical_json(tmp_path: Path, capsys) -> None:
    db_path = tmp_path / "data with spaces.sqlite"
    _catalog_database(db_path)
    query_path = tmp_path / "query.json"
    query_path.write_text(json.dumps(_valid_query()))

    assert load_available_teams(db_path) == TEAMS
    assert main(["validate-query", "--query", str(query_path), "--db", str(db_path)]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == _valid_query()
    assert not captured.err

    invalid = _valid_query()
    invalid["team_id"] = 12345
    query_path.write_text(json.dumps(invalid))
    assert main(["validate-query", "--query", str(query_path), "--db", str(db_path)]) == 2
    assert "team_id" in capsys.readouterr().err


def test_missing_or_unrecognized_database_is_not_created(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(QueryCatalogError, match="does not exist"):
        load_available_teams(missing)
    assert not missing.exists()

    other = tmp_path / "other.sqlite"
    other.write_bytes(b"not a database")
    with pytest.raises(QueryCatalogError, match="cannot read team catalog"):
        load_available_teams(other)

    old = tmp_path / "old.sqlite"
    _catalog_database(old)
    with sqlite3.connect(old) as conn:
        conn.execute("UPDATE build_info SET schema_version = 999")
    with pytest.raises(QueryCatalogError, match="schema version"):
        load_available_teams(old)

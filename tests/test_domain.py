"""Data-contract checks grounded in pinned 2022 World Cup records."""

import json
from copy import deepcopy
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from football_sequence_search.domain import (
    DataContractError,
    OfficialPossession,
    PitchPoint,
)
from football_sequence_search.normalize import normalize_event, normalize_match


FIXTURES = Path(__file__).parent / "fixtures"
MATCH_ID = 3869685
EVENT_PATH = f"data/events/{MATCH_ID}.json"


def _event(raw: dict) -> object:
    return normalize_event(raw, match_id=MATCH_ID, source_path=EVENT_PATH)


def test_real_official_group_preserves_both_actual_teams_and_index_order() -> None:
    raw = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())
    events = tuple(_event(row) for row in raw)
    group = OfficialPossession.from_events(reversed(events))

    assert (group.match_id, group.period, group.possession) == (3869685, 1, 18)
    assert [event.index for event in group.events] == [324, 325, 326, 327]
    assert [event.team_id for event in group.events] == [779, 779, 771, 771]
    assert [event.possession_team_id for event in group.events] == [779] * 4
    assert group.actual_team_ids == {779, 771}
    assert group.events[0].outcome_name == "Incomplete"
    assert group.events[3].end_location.xy == (31.1, 56.0)
    original = deepcopy(raw[2])
    assert _event(raw[2]) == _event(deepcopy(raw[2]))
    assert raw[2] == original


def test_real_match_and_shot_keep_source_ids_and_height() -> None:
    raw_match = json.loads((FIXTURES / "3869685_match.json").read_text())
    raw_shot = json.loads((FIXTURES / "3869685_shot_192.json").read_text())

    match = normalize_match(raw_match, source_path="data/matches/43/106.json")
    shot = _event(raw_shot)

    assert match.match_date == date(2022, 12, 18)
    assert (match.home_team_id, match.away_team_id) == (779, 771)
    assert match.source_path == "data/matches/43/106.json"
    assert shot.raw_event_id == raw_shot["id"]
    assert shot.timestamp.milliseconds == 280798
    assert shot.end_location.xy == (117.3, 38.3)
    assert shot.end_location.height == 0.8
    assert shot.outcome_name == "Saved"


def test_goal_keeper_outcome_uses_upstream_goalkeeper_key() -> None:
    raw = json.loads((FIXTURES / "3869685_goalkeeper_193.json").read_text())

    event = _event(raw)

    assert event.type_name == "Goal Keeper"
    assert (event.outcome_id, event.outcome_name) == (15, "Success")


def test_missing_coordinates_remain_missing_and_period_five_is_retained() -> None:
    raw = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())[0]
    raw.pop("location")
    raw["pass"].pop("end_location")
    raw["period"] = 5

    event = _event(raw)

    assert event.start_location is None
    assert event.end_location is None
    assert event.period == 5
    assert not event.eligible_for_ordinary_attack
    assert event.source_path == EVENT_PATH


def test_out_of_bounds_coordinates_are_preserved_without_clamping() -> None:
    raw = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())[0]
    raw["location"] = [130.0, 23.9]
    raw["pass"]["end_location"] = [93.7, -1.0]

    event = _event(raw)

    assert event.start_location.xy == (130.0, 23.9)
    assert event.end_location.xy == (93.7, -1.0)
    assert not event.start_location.in_pitch
    assert not event.end_location.in_pitch
    assert PitchPoint(120, 80).in_pitch


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("id", "not-a-uuid"),
        ("timestamp", "00:07:60.000"),
        ("team", None),
        ("location", [True, 23.9]),
        ("index", 0),
    ],
)
def test_malformed_required_fields_fail_instead_of_being_guessed(
    field: str, bad_value: object
) -> None:
    raw = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())[0]
    raw[field] = bad_value

    with pytest.raises(DataContractError):
        _event(raw)


def test_group_rejects_cross_group_or_duplicate_events() -> None:
    raw = json.loads((FIXTURES / "3869685_indices_324_327.json").read_text())
    first, second = _event(raw[0]), _event(raw[1])

    with pytest.raises(DataContractError, match="another group"):
        OfficialPossession.from_events((first, replace(second, period=2)))
    with pytest.raises(DataContractError, match="duplicate event index"):
        OfficialPossession.from_events((first, first))


def test_real_timestamp_regression_does_not_change_source_order() -> None:
    raw = json.loads((FIXTURES / "3869685_timestamp_regressions.json").read_text())
    events = sorted((_event(row) for row in raw), key=lambda event: event.index)

    assert [event.index for event in events] == [3437, 3438, 3974, 3975]
    assert events[1].timestamp.milliseconds < events[0].timestamp.milliseconds
    assert events[3].timestamp.milliseconds < events[2].timestamp.milliseconds

"""Contract checks for the independent exhaustive small-group oracle."""

from dataclasses import replace
from uuid import UUID

import pytest

from football_sequence_search.domain import Event, EventTime, OfficialPossession, PitchPoint
from football_sequence_search.query import PatternQuery, QueryStep
from football_sequence_search.reference_search import reference_match_group


def _event(index, kind, ms, *, team=779, start=(80, 50), end=(90, 40)):
    minutes, remainder = divmod(ms, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return Event(
        match_id=1, raw_event_id=str(UUID(int=index)), index=index, period=1,
        timestamp=EventTime(f"00:{minutes:02}:{seconds:02}.{milliseconds:03}"),
        type_id={"Pass": 30, "Carry": 43, "Shot": 16, "Pressure": 17}[kind],
        type_name=kind, team_id=team, team_name=str(team), possession=1,
        possession_team_id=779, possession_team_name="Argentina",
        player_id=None, player_name=None,
        start_location=None if start is None else PitchPoint(*start),
        end_location=None if end is None else PitchPoint(*end),
        outcome_id=None, outcome_name=None, source_path="data/events/1.json",
    )


def _query(actions, *, duration=5000, team=779):
    return PatternQuery(team, tuple(QueryStep(action, None, None) for action in actions), duration, True)


def _indices(group, query, target=779):
    result = reference_match_group(OfficialPossession.from_events(group), query, target)
    return None if result is None else tuple(event.index for event in result)


def test_oracle_chooses_later_start_and_earliest_ending_chain():
    rows = (
        _event(1, "Pass", 0), _event(2, "Pass", 10_000),
        _event(3, "Shot", 12_000), _event(4, "Shot", 13_000),
    )
    assert _indices(rows, _query(("pass", "shot"))) == (2, 3)


def test_oracle_uses_lexicographic_internal_indices_for_same_start_and_end():
    rows = (
        _event(1, "Pass", 0), _event(2, "Carry", 100),
        _event(3, "Carry", 200), _event(4, "Shot", 300),
    )
    assert _indices(rows, _query(("pass", "carry", "shot"))) == (1, 2, 4)


def test_oracle_allows_opponent_between_steps_but_not_as_a_matched_step():
    rows = (_event(1, "Pass", 0), _event(2, "Shot", 1000, team=771), _event(3, "Shot", 2000))
    assert _indices(rows, _query(("pass", "shot"))) == (1, 3)
    assert _indices(rows[:2], _query(("pass", "shot"))) is None
    assert _indices(rows, _query(("shot",), team=771), target=779) is None
    assert _indices(rows, _query(("shot",), team=None), target=771) == (2,)


@pytest.mark.parametrize(("ms", "expected"), [(5000, (1, 2)), (5001, None)])
def test_oracle_treats_duration_as_inclusive_integer_milliseconds(ms, expected):
    assert _indices((_event(1, "Pass", 0), _event(2, "Shot", ms)), _query(("pass", "shot"))) == expected


def test_oracle_zero_window_requires_distinct_events_at_equal_time():
    rows = (_event(1, "Pass", 0), _event(2, "Pass", 0))
    assert _indices(rows, _query(("pass", "pass"), duration=0)) == (1, 2)
    assert _indices(rows[:1], _query(("pass", "pass"), duration=0)) is None


def test_oracle_rejects_regression_in_unmatched_source_span_and_resumes_after_it():
    rows = (
        _event(1, "Pass", 1000), _event(2, "Pressure", 2000, team=771),
        _event(3, "Pressure", 1500, team=771), _event(4, "Shot", 2500),
    )
    assert _indices(rows, _query(("pass", "shot"))) is None
    assert _indices(rows, _query(("pass", "shot"), duration=None)) == (1, 4)
    rows = rows[:3] + (_event(4, "Pass", 1600), _event(5, "Shot", 2500))
    assert _indices(rows, _query(("pass", "shot"))) == (4, 5)


def test_oracle_independent_spatial_predicates_use_selected_point_and_bounds():
    query = PatternQuery(779, (QueryStep("pass_or_carry", "right_channel", "start"),), None, True)
    assert _indices((_event(1, "Carry", 0, start=(120, 48)),), query) == (1,)
    assert _indices((_event(1, "Pass", 0, start=None),), query) is None
    assert _indices((_event(1, "Carry", 0, start=(120.1, 48)),), query) is None
    assert _indices((_event(1, "Carry", 0, start=(20, 47.999)),), query) is None
    end_query = PatternQuery(779, (QueryStep("shot", "center_channel", "end"),), 0, True)
    assert _indices((_event(1, "Shot", 0, end=(120, 32, 1.5)),), end_query) == (1,)


def test_oracle_excludes_period_five_and_has_explicit_input_guard():
    row = replace(_event(1, "Shot", 0), period=5)
    assert _indices((row,), _query(("shot",))) is None
    group = tuple(_event(index, "Pass", index) for index in range(1, 26))
    with pytest.raises(ValueError, match="at most 24"):
        _indices(group, _query(("pass",)))

"""Stateful sequence matching, including adversarial order and time cases."""

import random
from dataclasses import replace
from uuid import UUID

import pytest

from football_sequence_search.domain import Event, EventTime, OfficialPossession, PitchPoint
from football_sequence_search.matcher import match_group
from football_sequence_search.query import PatternQuery, QueryStep
from football_sequence_search.reference_search import reference_match_group


def event(index, kind="Pass", ms=0, *, team=779, start=(80, 50), end=(100, 40)):
    hours, remainder = divmod(ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return Event(
        match_id=1, raw_event_id=str(UUID(int=index)), index=index, period=1,
        timestamp=EventTime(f"{hours:02}:{minutes:02}:{seconds:02}.{milliseconds:03}"),
        type_id={"Pass": 30, "Carry": 43, "Shot": 16, "Pressure": 17}[kind],
        type_name=kind, team_id=team, team_name=str(team), possession=1,
        possession_team_id=779, possession_team_name="Argentina",
        player_id=None, player_name=None,
        start_location=None if start is None else PitchPoint(*start),
        end_location=None if end is None else PitchPoint(*end),
        outcome_id=None, outcome_name=None, source_path="data/events/1.json",
    )


def query(actions, duration=5000, team=779):
    return PatternQuery(team, tuple(QueryStep(action, None, None) for action in actions), duration, True)


def indices(rows, pattern, target=779):
    result = match_group(OfficialPossession.from_events(rows), pattern, target)
    return None if result is None else tuple(item.index for item in result)


def test_later_start_is_used_when_first_start_misses_time_window():
    rows = (event(1, ms=0), event(2, ms=10_000), event(3, "Shot", 12_000))
    assert indices(rows, query(("pass", "shot"))) == (2, 3)


@pytest.mark.parametrize("duration, expected", [(4999, None), (5000, (1, 2)), (None, (1, 2))])
def test_duration_boundary_is_inclusive(duration, expected):
    assert indices((event(1), event(2, "Shot", 5000)), query(("pass", "shot"), duration)) == expected


def test_same_event_is_not_reused_and_equal_time_events_are_not_collapsed():
    assert indices((event(1),), query(("pass", "pass"), 0)) is None
    assert indices((event(1), event(2)), query(("pass", "pass"), 0)) == (1, 2)
    assert indices(tuple(event(i) for i in range(1, 6)), query(("pass",) * 5, 0)) == (1, 2, 3, 4, 5)


def test_opponent_can_be_in_gap_but_not_supply_a_step():
    rows = (event(1), event(2, "Shot", 1000, team=771), event(3, "Shot", 2000))
    assert indices(rows, query(("pass", "shot"))) == (1, 3)
    assert indices(rows[:2], query(("pass", "shot"))) is None


def test_timestamp_reset_observes_unmatched_opponents_and_recovers():
    rows = (
        event(1, ms=1000), event(2, "Pressure", 2000, team=771),
        event(3, "Pressure", 1500, team=771), event(4, "Shot", 2500),
    )
    assert indices(rows, query(("pass", "shot"))) is None
    assert indices(rows, query(("pass", "shot"), None)) == (1, 4)
    rows = rows[:3] + (event(4, ms=1600), event(5, "Shot", 2500))
    assert indices(rows, query(("pass", "shot"))) == (4, 5)


def test_order_uses_index_even_when_unbounded_timestamps_regress():
    assert indices(
        (event(2, "Shot", 1000), event(1, ms=2000)), query(("pass", "shot"), None)
    ) == (1, 2)
    assert indices((event(1, "Shot"), event(2)), query(("pass", "shot"))) is None


def test_deterministic_choice_prioritizes_end_then_start_then_full_tuple():
    rows = (event(1), event(2), event(3, "Carry"), event(4, "Carry"), event(5, "Shot"), event(6, "Shot"))
    assert indices(rows, query(("pass", "carry", "shot"))) == (2, 3, 5)


def test_period_five_and_wrong_specific_target_are_excluded():
    assert indices((replace(event(1, "Shot"), period=5),), query(("shot",))) is None
    assert indices((event(1, "Shot"),), query(("shot",), team=771), target=779) is None


def test_small_random_groups_match_independent_exhaustive_reference():
    rng = random.Random(50706)
    points = (None, (0, 0), (120, 80), (60, 32), (80, 48), (121, 60), (40, 47.999))
    for _ in range(1200):
        rows = tuple(
            event(
                i, rng.choice(("Pass", "Carry", "Shot", "Pressure")),
                rng.choice((0, 1000, 2000, 3000, 5000, 5001)),
                team=rng.choice((779, 771)), start=rng.choice(points), end=rng.choice(points),
            ) for i in range(1, rng.randint(1, 10) + 1)
        )
        steps = []
        for _ in range(rng.randint(1, 5)):
            zone = rng.choice((None, "left_channel", "center_channel", "right_channel"))
            steps.append(QueryStep(
                rng.choice(("pass", "carry", "shot", "pass_or_carry")), zone,
                None if zone is None else rng.choice(("start", "end")),
            ))
        pattern = PatternQuery(rng.choice((None, 779, 771)), tuple(steps), rng.choice((None, 0, 2000, 5000)), True)
        group = OfficialPossession.from_events(rows)
        for target in (779, 771):
            assert match_group(group, pattern, target) == reference_match_group(group, pattern, target)

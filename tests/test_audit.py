"""Keep the real mixed-team possession example visible to later search work."""

import json
from pathlib import Path

from football_sequence_search.audit import audit_events, timestamp_ms


FIXTURE = Path(__file__).parent / "fixtures/3869685_indices_324_327.json"
TIMESTAMP_FIXTURE = Path(__file__).parent / "fixtures/3869685_timestamp_regressions.json"


def test_real_possession_group_contains_both_teams() -> None:
    events = json.loads(FIXTURE.read_text())
    audit = audit_events(events, match_id=3869685, expected_team_ids={779, 771})

    assert audit["official_group_count"] == 1
    assert audit["mixed_team_group_count"] == 1
    assert audit["team_possession_mismatch_count"] == 2
    assert [event["team"]["name"] for event in events[2:]] == ["France", "France"]
    assert [event["possession_team"]["name"] for event in events[2:]] == [
        "Argentina",
        "Argentina",
    ]


def test_timestamp_parser_keeps_millisecond_precision() -> None:
    assert timestamp_ms("00:07:26.358") == 446358
    assert timestamp_ms("bad timestamp") is None


def test_real_final_contains_timestamp_regressions() -> None:
    events = json.loads(TIMESTAMP_FIXTURE.read_text())
    audit = audit_events(events, match_id=3869685, expected_team_ids={779, 771})

    assert [
        (row["previous_index"], row["current_index"])
        for row in audit["time_regressions"]
    ] == [(3437, 3438), (3974, 3975)]

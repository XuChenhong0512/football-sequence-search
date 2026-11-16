"""Replay timelines preserve source evidence and label every synthetic timing choice."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from football_sequence_search.domain import EventTime, Match, OfficialPossession, PitchPoint
from football_sequence_search.normalize import normalize_event
from football_sequence_search.query import PatternQuery, QueryStep
from football_sequence_search.replay import ReplayError, build_replay
from football_sequence_search.repository import DataVersion, SourceFile
from football_sequence_search.results import make_result
from football_sequence_search.storage import SCHEMA_VERSION


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/retrieval_events.json").read_text())
EXCERPTS = {row["excerpt_id"]: row for row in FIXTURE["excerpts"]}


def _events(excerpt_id):
    excerpt = EXCERPTS[excerpt_id]
    return tuple(
        normalize_event(row, match_id=excerpt["match_id"], source_path=excerpt["source_path"])
        for row in excerpt["events"]
    )


def _result(rows, matched_indices=None, target=779):
    """Source-derived excerpt; callers explicitly replace values for synthetic edges."""
    group = OfficialPossession.from_events(rows)
    chain = group.events if matched_indices is None else tuple(
        event for event in group.events if event.index in matched_indices
    )
    match = Match(
        group.match_id, 43, 106, date(2022, 12, 18), "Replay fixture",
        779, "Argentina", 771, "France", 0, 0, "data/matches/43/106.json",
    )
    version = DataVersion(
        SCHEMA_VERSION, "replay-source-excerpts", FIXTURE["source"]["repository"],
        FIXTURE["source"]["commit"],
        tuple(SourceFile(row["source_path"], row["source_file_sha256"]) for row in EXCERPTS.values()),
    )
    query = PatternQuery(
        target, tuple(QueryStep(event.type_name.lower(), None, None) for event in chain), None, True,
    )
    return make_result(version, match, group, query, target, chain)


def _later_shot(source, *, index=328, timestamp="00:10:00.000"):
    return replace(
        source, raw_event_id=str(UUID(int=index)), index=index, timestamp=EventTime(timestamp),
        type_id=16, type_name="Shot", start_location=PitchPoint(110, 40),
        end_location=PitchPoint(120, 40, 0.5), duration_ms=500,
        recipient_id=None, recipient_name=None,
    )


def test_real_pair_keeps_raw_geometry_and_includes_last_shot_duration():
    result = _result(_events("argentina_right_carry_shot"))
    original = result.to_dict()
    timeline = build_replay(result).to_dict()

    assert timeline["source_result"] == original
    assert result.to_dict() == original
    assert timeline["source_span_ms"] == 956
    assert timeline["playback_duration_ms"] == 956 + 393
    assert [segment["source_duration_ms"] for segment in timeline["segments"]] == [956, 393]
    assert [segment["kind"] for segment in timeline["segments"]] == ["motion", "motion"]
    assert timeline["segments"][0]["start"] == [92.6, 49.0]
    assert timeline["segments"][0]["end"] == [94.3, 40.5]
    assert timeline["segments"][1]["start"] == [94.3, 40.5]
    assert timeline["segments"][1]["end"] == [103.7, 41.2]
    assert [segment["matched_step"] for segment in timeline["segments"]] == [1, 2]
    assert all(segment["timing_source"] == "recorded" for segment in timeline["segments"])
    assert timeline["segments"][0]["start_ms"] == 0
    assert timeline["segments"][-1]["end_ms"] == timeline["playback_duration_ms"]


def test_single_three_dimensional_shot_preserves_height_but_replays_xy():
    result = _result(_events("final_shot_start_end"))
    data = build_replay(result).to_dict()
    assert data["source_span_ms"] == 0
    assert data["playback_duration_ms"] == 948
    assert data["segments"][0]["end"] == [117.3, 38.3]
    assert data["source_result"]["matched_steps"][0]["event"]["end_location"] == [117.3, 38.3, 0.8]


def test_missing_duration_uses_labeled_fallback_without_altering_source():
    original = _events("final_shot_start_end")[0]
    event = replace(original, duration_ms=None)
    data = build_replay(_result((event,)), fallback_duration_ms=1234).to_dict()
    segment = data["segments"][0]
    assert segment["source_duration_ms"] is None
    assert segment["play_duration_ms"] == 1234
    assert segment["timing_source"] == "estimated"
    assert segment["notices"]
    assert not segment["instant"]
    assert data["source_result"]["matched_steps"][0]["event"]["duration_ms"] is None


def test_zero_duration_is_instant_with_distinct_display_hold():
    event = replace(_events("final_shot_start_end")[0], duration_ms=0)
    data = build_replay(_result((event,)), zero_hold_ms=350).to_dict()
    segment = data["segments"][0]
    assert segment["source_duration_ms"] == 0
    assert segment["play_duration_ms"] == 350
    assert segment["timing_source"] == "zero_hold"
    assert segment["instant"] is True
    assert data["playback_duration_ms"] == 350


@pytest.mark.parametrize(
    "changes",
    [
        {"start_location": None},
        {"end_location": None},
        {"start_location": PitchPoint(121, 30)},
        {"end_location": PitchPoint(117.3, -0.1)},
    ],
)
def test_synthetic_missing_or_invalid_points_become_labeled_jump(changes):
    event = replace(_events("final_shot_start_end")[0], **changes)
    result = _result((event,))
    data = build_replay(result).to_dict()
    segment = data["segments"][0]
    assert segment["kind"] == "jump"
    assert segment["reset_before"] is True
    assert segment["notices"]
    assert data["source_result"] == result.to_dict()


def test_incomplete_intended_pass_recipient_does_not_receive_ownership():
    event = _events("final_mixed_team_group")[0]
    assert event.outcome_name == "Incomplete" and event.recipient_id == 27886
    data = build_replay(_result((event,))).to_dict()
    segment = data["segments"][0]
    assert segment["recipient_id"] == 27886
    assert segment["ownership_confirmed"] is False
    assert segment["outcome_name"] == "Incomplete"


def test_full_span_includes_failed_receipt_and_opponent_control_breaks():
    rows = _events("final_mixed_team_group")
    shot = _later_shot(rows[0])
    result = _result(rows + (shot,), (324, 328))
    data = build_replay(result).to_dict()
    assert [segment["event_index"] for segment in data["segments"]] == [324, 325, 326, 327, 328]
    segments = {segment["event_index"]: segment for segment in data["segments"]}
    assert segments[325]["ownership_confirmed"] is False
    for index in (326, 327):
        segment = segments[index]
        assert segment["kind"] == "jump"
        assert segment["reset_before"] is True
        assert segment["start"] is None and segment["end"] is None
        assert segment["observed_position"] is None
    assert [segment["matched_step"] for segment in data["segments"]] == [1, None, None, None, 2]
    assert data["source_result"] == result.to_dict()


def test_actual_successful_receipt_confirms_observed_player_and_position():
    rows = _events("final_mixed_team_group")
    # Synthetic positive counterpart to the real incomplete receipt at 325.
    receipt = replace(rows[1], outcome_id=None, outcome_name=None)
    shot = _later_shot(rows[0])
    data = build_replay(_result((rows[0], receipt, shot), (324, 328))).to_dict()
    segment = data["segments"][1]
    assert segment["kind"] == "cue"
    assert segment["player_id"] == 27886
    assert segment["ownership_confirmed"] is True
    assert segment["observed_position"] == list(receipt.start_location.xy)


def test_opponent_pressure_is_background_cue_not_a_ball_position():
    rows = _events("final_mixed_team_group")
    pressure = replace(rows[2], type_name="Pressure", type_id=17)
    shot = _later_shot(rows[0])
    data = build_replay(_result((rows[0], pressure, shot), (324, 328))).to_dict()
    segment = data["segments"][1]
    assert segment["kind"] == "cue"
    assert segment["reset_before"] is False
    assert segment["observed_position"] is None
    assert segment["start"] is None and segment["end"] is None


def test_unmatched_target_motion_is_not_omitted_from_replay():
    first, second = _events("argentina_right_carry_shot")
    middle = replace(
        first, index=first.index + 1, raw_event_id=str(UUID(int=900)),
        timestamp=EventTime("00:08:52.800"), type_name="Pass", type_id=30,
    )
    last = replace(second, index=second.index + 1)
    result = _result((first, middle, last), (first.index, last.index))
    segments = build_replay(result).to_dict()["segments"]
    assert [segment["event_index"] for segment in segments] == [356, 357, 358]
    assert segments[1]["kind"] == "motion"
    assert segments[1]["matched_step"] is None


def test_overlapping_source_times_keep_durations_and_report_the_overlap():
    first, second = _events("argentina_right_carry_shot")
    first = replace(first, duration_ms=5000)
    result = _result((first, second))
    data = build_replay(result).to_dict()
    assert data["segments"][0]["play_duration_ms"] == 5000
    assert data["segments"][0]["source_duration_ms"] == 5000
    assert data["segments"][1]["start_ms"] == 5000
    assert data["playback_duration_ms"] == 5393
    assert "overlap" in " ".join(data["segments"][1]["notices"]).lower()
    assert data["source_span_ms"] == 956


def test_source_time_regression_retains_index_order_and_forces_jump_boundary():
    first, second = _events("argentina_right_carry_shot")
    second = replace(second, timestamp=EventTime("00:08:51.000"))
    data = build_replay(_result((first, second))).to_dict()
    assert [segment["event_index"] for segment in data["segments"]] == [356, 357]
    assert data["source_span_ms"] is None
    assert data["segments"][1]["reset_before"] is True
    assert "regress" in " ".join(data["segments"][1]["notices"]).lower()


def test_stable_timeline_identity_and_player_color_are_source_driven():
    pair = _events("argentina_right_carry_shot")
    result = _result(pair)
    first = build_replay(result).to_dict()
    second = build_replay(result).to_dict()
    assert first == second
    assert first["timeline_id"]
    by_id = {player["id"]: player["color"] for player in first["players"]}
    single = build_replay(_result((pair[1],))).to_dict()
    assert {player["id"]: player["color"] for player in single["players"]} == by_id
    assert first["timeline_id"] != single["timeline_id"]


@pytest.mark.parametrize("field", ["fallback_duration_ms", "cue_duration_ms", "zero_hold_ms"])
@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_invalid_presentation_timings_are_rejected(field, value):
    result = _result(_events("argentina_right_carry_shot"))
    with pytest.raises(ReplayError):
        build_replay(result, **{field: value})


def test_mismatched_span_evidence_is_rejected():
    result = _result(_events("argentina_right_carry_shot"))
    with pytest.raises(ReplayError):
        build_replay(replace(result, span_events=()))

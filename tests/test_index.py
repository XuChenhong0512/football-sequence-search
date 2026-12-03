"""Candidate filtering must preserve complete scan/reference evidence chains."""

import json
import random
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from football_sequence_search.domain import Event, EventTime, Match, OfficialPossession, PitchPoint
from football_sequence_search.normalize import normalize_event
from football_sequence_search.query import PatternQuery, QueryStep, QueryValidationError, validate_query
from football_sequence_search.reference_search import reference_match_group
from football_sequence_search.repository import DataVersion, SearchDataset, SourceFile
from football_sequence_search.scan_search import ScanSearch
from football_sequence_search.sequence_index import SequenceIndex


ROOT = Path(__file__).resolve().parents[1]
ANNOTATIONS = json.loads((ROOT / "evals/retrieval_cases.json").read_text())
EXCERPTS = {
    row["excerpt_id"]: row
    for row in json.loads((ROOT / ANNOTATIONS["fixture_path"]).read_text())["excerpts"]
}


def _event(index, kind="Pass", ms=0, *, team=779, start=(80, 50), end=(100, 40)):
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


def _dataset(*groups):
    match_ids = sorted({group.match_id for group in groups}) or [1]
    matches = tuple(
        Match(
            match_id, 43, 106, date(2022, 12, 18), "Test", 779, "Argentina",
            771, "France", 0, 0, "data/matches/43/106.json",
        ) for match_id in match_ids
    )
    sources = tuple(SourceFile(f"data/events/{match_id}.json", "a" * 64) for match_id in match_ids)
    version = DataVersion(1, "index-tests", "https://github.com/hudl/open-data", "b" * 40, sources)
    return SearchDataset(version, matches, tuple(groups))


def _query(actions, *, team=779, duration=5000):
    return PatternQuery(team, tuple(QueryStep(action, None, None) for action in actions), duration, True)


def _assert_equal(dataset, query, index=None):
    scan = ScanSearch(dataset).search(query)
    indexed = (index or SequenceIndex(dataset)).search(query)
    assert indexed.engine == "index"
    assert indexed.query == scan.query
    assert indexed.data_version == scan.data_version
    assert indexed.searched_match_count == scan.searched_match_count
    assert indexed.searched_group_count == scan.searched_group_count
    assert indexed.results == scan.results
    assert [result.to_dict() for result in indexed.results] == [result.to_dict() for result in scan.results]
    return indexed


def _reference_keys(dataset, query):
    expected = []
    for group in dataset.groups:
        teams = (query.team_id,) if query.team_id is not None else sorted(group.actual_team_ids)
        for team in teams:
            # The exhaustive group oracle remains canonical. A shot-only search
            # enumerates each event separately, so a second shot is not hidden
            # by the shared official possession label. Singleton oracle calls
            # independently retain action/team/point predicates and period rules.
            candidates = (
                tuple(OfficialPossession.from_events((event,)) for event in group.events)
                if len(query.steps) == 1 and query.steps[0].action == "shot"
                else (group,)
            )
            for candidate in candidates:
                chain = reference_match_group(candidate, query, team)
                if chain is not None:
                    key = (group.match_id, group.period, group.possession, team)
                    expected.append((key, tuple(event.index for event in chain)))
    return sorted(expected, key=lambda item: (item[0][0], item[0][1], item[1][0], item[0][3]))


@pytest.mark.parametrize("case", ANNOTATIONS["cases"], ids=lambda row: row["case_id"])
def test_saved_real_cases_have_identical_index_scan_and_reference_evidence(case):
    excerpt = EXCERPTS[case["excerpt_id"]]
    group = OfficialPossession.from_events(
        normalize_event(row, match_id=excerpt["match_id"], source_path=excerpt["source_path"])
        for row in excerpt["events"]
    )
    dataset = _dataset(group)
    query = validate_query(case["query"], dataset.available_teams)
    response = _assert_equal(dataset, query)
    expected = _reference_keys(dataset, query)
    assert [(hit.key, hit.matched_indices) for hit in response.results] == expected
    actual_indices = None if not response.results else list(response.results[0].matched_indices)
    assert actual_indices == case["expected_indices"]


def test_actual_teams_are_separate_units_and_pass_or_carry_uses_union():
    group = OfficialPossession.from_events((
        _event(1), _event(2, "Pressure", team=771), _event(3, "Carry", team=771),
    ))
    dataset = _dataset(group)
    index = SequenceIndex(dataset)
    assert index.candidate_keys(_query(("pass_or_carry",), team=None)) == {
        (1, 1, 1, 779), (1, 1, 1, 771),
    }
    assert index.candidate_keys(_query(("pass",), team=771)) == set()
    assert index.candidate_keys(_query(("carry",), team=771)) == {(1, 1, 1, 771)}
    response = _assert_equal(dataset, _query(("pass_or_carry",), team=None), index)
    assert [(hit.target_team_id, hit.matched_indices) for hit in response.results] == [
        (779, (1,)), (771, (3,)),
    ]


def test_no_zone_posting_retains_missing_and_out_of_bounds_points():
    group = OfficialPossession.from_events((
        _event(1, start=None), _event(2, start=(121, 50)),
    ))
    dataset = _dataset(group)
    index = SequenceIndex(dataset)
    key = (1, 1, 1, 779)
    assert index.postings[("pass", None, None)] == {key}
    assert index.candidate_keys(_query(("pass",))) == {key}
    spatial = PatternQuery(779, (QueryStep("pass", "right_channel", "start"),), None, True)
    assert not index.candidate_keys(spatial)
    _assert_equal(dataset, spatial, index)
    assert _assert_equal(dataset, _query(("pass",)), index).results[0].matched_indices == (1,)


@pytest.mark.parametrize(
    "point, zone, selected, expected",
    [
        ((0, 0), "left_channel", "start", True),
        ((120, 31.999), "left_channel", "start", True),
        ((120, 32), "left_channel", "start", False),
        ((120, 32), "center_channel", "start", True),
        ((120, 48), "center_channel", "start", False),
        ((120, 48), "right_channel", "start", True),
        ((120, 80), "right_channel", "end", True),
        ((120.001, 80), "right_channel", "end", False),
        (None, "right_channel", "end", False),
    ],
)
def test_spatial_postings_respect_selected_point_and_inclusive_pitch(point, zone, selected, expected):
    row = _event(1, "Shot", start=point if selected == "start" else (20, 20), end=point if selected == "end" else (20, 20))
    dataset = _dataset(OfficialPossession.from_events((row,)))
    query = PatternQuery(779, (QueryStep("shot", zone, selected),), 0, True)
    index = SequenceIndex(dataset)
    assert bool(index.candidate_keys(query)) is expected
    assert bool(_assert_equal(dataset, query, index).results) is expected


@pytest.mark.parametrize(
    "rows, query",
    [
        ((_event(1),), _query(("pass", "pass"))),
        ((_event(1, "Shot"), _event(2)), _query(("pass", "shot"))),
        ((_event(1), _event(2, "Shot", 5001)), _query(("pass", "shot"), duration=5000)),
        (
            (_event(1, ms=1000), _event(2, "Pressure", 2000, team=771), _event(3, "Pressure", 1500, team=771), _event(4, "Shot", 2500)),
            _query(("pass", "shot")),
        ),
    ],
)
def test_candidate_cooccurrence_cannot_replace_exact_verification(rows, query):
    dataset = _dataset(OfficialPossession.from_events(rows))
    index = SequenceIndex(dataset)
    assert index.candidate_keys(query) == {(1, 1, 1, 779)}
    assert not _assert_equal(dataset, query, index).results


def test_player_and_outcome_require_the_same_shot_and_preserve_individual_goals():
    def shot(index, player, outcome, *, team=779):
        return replace(
            _event(index, "Shot", team=team), player_id=player, player_name=str(player),
            outcome_id={"Goal": 97, "Saved": 100, None: None}[outcome], outcome_name=outcome,
        )

    group = OfficialPossession.from_events((
        replace(_event(1), player_id=88, player_name="88"),
        shot(2, 42, "Saved"),   # Right shooter and wrong outcome.
        shot(3, 88, "Goal"),    # Right outcome and wrong shooter.
        shot(4, 42, "Goal"),
        shot(5, 42, "Goal"),
        shot(6, 42, "Goal", team=771),
        shot(7, 42, None),
    ))
    dataset = _dataset(group)
    shot_step = QueryStep("shot", None, None, player_id=42, shot_outcome="Goal")
    for steps, expected in [
        ((QueryStep("shot", None, None, player_id=42),), [(2,), (4,), (5,), (7,)]),
        ((QueryStep("shot", None, None, shot_outcome="Goal"),), [(3,), (4,), (5,)]),
        ((shot_step,), [(4,), (5,)]),
        ((QueryStep("pass", None, None, player_id=88), shot_step), [(1, 4)]),
    ]:
        query = PatternQuery(779, steps, None, True)
        hits = _assert_equal(dataset, query).results
        assert [hit.matched_indices for hit in hits] == expected
        assert [(hit.key, hit.matched_indices) for hit in hits] == _reference_keys(dataset, query)
        assert all(hit.matched_steps[-1].to_dict()["condition"] == steps[-1].to_dict() for hit in hits)


def test_index_excludes_period_five_and_rejects_unknown_teams():
    excluded = OfficialPossession.from_events((replace(_event(1, "Shot"), period=5),))
    dataset = _dataset(excluded)
    index = SequenceIndex(dataset)
    assert not index.units
    assert not index.candidate_keys(_query(("shot",)))
    assert not _assert_equal(dataset, _query(("shot",)), index).results
    with pytest.raises(QueryValidationError, match="team_id"):
        index.search(_query(("shot",), team=999))


def test_missing_spatial_posting_is_detected_as_result_loss(monkeypatch):
    group = OfficialPossession.from_events((_event(1), _event(2, "Shot", 1000)))
    dataset = _dataset(group)
    query = PatternQuery(779, (QueryStep("pass", "right_channel", "start"), QueryStep("shot", None, None)), 5000, True)
    index = SequenceIndex(dataset)
    assert _assert_equal(dataset, query, index).results
    broken = dict(index.postings)
    del broken[("pass", "right_channel", "start")]
    monkeypatch.setattr(index, "postings", broken)
    assert not index.search(query).results
    with pytest.raises(AssertionError):
        _assert_equal(dataset, query, index)


@pytest.mark.parametrize("duration", [None, 0, 1, 5000])
def test_shot_only_returns_each_same_team_shot_in_one_group_with_unique_result_keys(duration):
    first = replace(_event(1, "Shot", 2000), outcome_id=100, outcome_name="Saved")
    second = replace(_event(3, "Shot", 1000), outcome_id=97, outcome_name="Goal")
    group = OfficialPossession.from_events((first, _event(2, "Pressure", 3000, team=771), second))
    response = _assert_equal(_dataset(group), _query(("shot",), duration=duration))
    assert [hit.matched_indices for hit in response.results] == [(1,), (3,)]
    assert [hit.key for hit in response.results] == [(1, 1, 1, 779)] * 2
    assert [hit.result_key for hit in response.results] == [(1, 1, 1, 779, 1), (1, 1, 1, 779, 3)]
    assert [hit.matched_steps[0].event.outcome_name for hit in response.results] == ["Saved", "Goal"]
    assert [hit.to_dict()["duration_ms"] for hit in response.results] == [0, 0]
    assert [tuple(row.index for row in hit.span_events) for hit in response.results] == [(1,), (3,)]


def test_shot_only_spatial_predicate_and_actual_team_filter_apply_to_every_shot():
    group = OfficialPossession.from_events((
        _event(1, "Shot", start=(100, 30)),
        _event(2, "Shot", start=(100, 60)),
        _event(3, "Shot", team=771, start=(100, 60)),
        _event(4, "Shot", start=None),
    ))
    dataset = _dataset(group)
    right = PatternQuery(779, (QueryStep("shot", "right_channel", "start"),), 0, True)
    assert [hit.matched_indices for hit in _assert_equal(dataset, right).results] == [(2,)]
    central_ends = PatternQuery(779, (QueryStep("shot", "center_channel", "end"),), 0, True)
    assert [hit.matched_indices for hit in _assert_equal(dataset, central_ends).results] == [(1,), (2,), (4,)]
    assert [hit.result_key for hit in _assert_equal(dataset, _query(("shot",), team=None)).results] == [
        (1, 1, 1, 779, 1), (1, 1, 1, 779, 2), (1, 1, 1, 771, 3), (1, 1, 1, 779, 4),
    ]


def test_multi_step_and_other_single_step_queries_keep_one_canonical_group_chain():
    group = OfficialPossession.from_events((
        _event(1), _event(2, "Shot", 1000), _event(3, ms=1500), _event(4, "Shot", 2000),
    ))
    dataset = _dataset(group)
    response = _assert_equal(dataset, _query(("pass", "shot")))
    assert [hit.matched_indices for hit in response.results] == [(1, 2)]
    assert response.results[0].result_key == (1, 1, 1, 779, 1)
    assert [hit.matched_indices for hit in _assert_equal(dataset, _query(("shot", "shot"))).results] == [(2, 4)]
    for action in ("pass", "pass_or_carry"):
        assert [hit.matched_indices for hit in _assert_equal(dataset, _query((action,))).results] == [(1,)]


def test_random_small_datasets_preserve_complete_evidence_and_reference_chains():
    rng = random.Random(50707)
    points = (None, (0, 0), (120, 80), (80, 32), (80, 48), (121, 50), (20, 47.999))
    for _ in range(300):
        groups = []
        for possession in range(1, rng.randint(1, 3) + 1):
            rows = tuple(
                replace(
                    _event(
                        possession * 100 + number,
                        rng.choice(("Pass", "Carry", "Shot", "Pressure")),
                        rng.choice((0, 1000, 2000, 5000, 5001)),
                        team=rng.choice((779, 771)), start=rng.choice(points), end=rng.choice(points),
                    ), possession=possession, period=rng.choice((1, 1, 1, 2, 4, 5)),
                ) for number in range(1, rng.randint(1, 9) + 1)
            )
            # A group has one period; shuffle input to exercise its source-index order.
            period = rows[0].period
            rows = [replace(row, period=period) for row in rows]
            rng.shuffle(rows)
            groups.append(OfficialPossession.from_events(rows))
        dataset = _dataset(*groups)
        steps = []
        for _ in range(rng.randint(1, 5)):
            zone = rng.choice((None, "left_channel", "center_channel", "right_channel"))
            steps.append(QueryStep(
                rng.choice(("pass", "carry", "shot", "pass_or_carry")), zone,
                None if zone is None else rng.choice(("start", "end")),
            ))
        query = PatternQuery(rng.choice((None, 779, 771)), tuple(steps), rng.choice((None, 0, 1000, 5000)), True)
        response = _assert_equal(dataset, query)
        assert [(hit.key, hit.matched_indices) for hit in response.results] == _reference_keys(dataset, query)

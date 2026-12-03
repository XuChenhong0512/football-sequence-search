"""UI match scope must retain canonical chains, full evidence, and true counts."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from football_sequence_search.domain import Event, EventTime, Match, MatchPlayer, OfficialPossession, PitchPoint
from football_sequence_search.normalize import normalize_event, normalize_match
from football_sequence_search.query import QueryValidationError, validate_query
from football_sequence_search.repository import DataVersion, SearchDataset, SourceFile, load_dataset
from football_sequence_search.sequence_index import SequenceIndex
from football_sequence_search.storage import SCHEMA_VERSION
from football_sequence_search.workspace import SearchWorkspace


def event(match_id, index, kind, *, team=779, period=1, possession=1):
    return Event(
        match_id, str(UUID(int=match_id * 1000 + index)), index, period,
        EventTime(f"00:00:00.{index * 10:03}"),
        {"Pass": 30, "Carry": 43, "Shot": 16}[kind], kind,
        team, {779: "Argentina", 771: "France", 789: "Poland"}[team],
        possession, 779, "Argentina", None, None,
        PitchPoint(80, 50), PitchPoint(100, 40),
        9 if index == 2 else None, "Incomplete" if index == 2 else None,
        f"data/events/{match_id}.json", duration_ms=100,
    )


def raw_query(*actions, team=779, duration=15000):
    return {
        "team_id": team,
        "steps": [{"action": action, "zone": None, "point": None} for action in actions],
        "max_duration_ms": duration,
        "same_official_possession": True,
    }


@pytest.fixture
def dataset():
    matches = (
        Match(1, 43, 106, date(2022, 12, 18), "Final", 779, "Argentina", 771, "France", 3, 3, "data/matches/43/106.json"),
        Match(2, 43, 106, date(2022, 11, 30), "Group", 789, "Poland", 779, "Argentina", 0, 2, "data/matches/43/106.json"),
        Match(3, 43, 106, date(2022, 12, 14), "Semi-final", 771, "France", 788, "Morocco", 2, 0, "data/matches/43/106.json"),
    )
    groups = (
        OfficialPossession.from_events((
            event(1, 1, "Pass"), event(1, 2, "Pass", team=771),
            event(1, 3, "Carry"), event(1, 4, "Shot"), event(1, 5, "Shot", team=771),
        )),
        OfficialPossession.from_events((
            event(1, 6, "Pass", period=2, possession=2),
            event(1, 7, "Shot", period=2, possession=2),
        )),
        OfficialPossession.from_events((event(1, 8, "Shot", period=5, possession=3),)),
        OfficialPossession.from_events((event(2, 1, "Pass"), event(2, 2, "Shot"))),
        OfficialPossession.from_events((event(3, 1, "Shot", team=771),)),
    )
    version = DataVersion(
        SCHEMA_VERSION, "workspace-tests", "https://github.com/hudl/open-data", "a" * 40,
        tuple(SourceFile(f"data/events/{match.match_id}.json", "b" * 64) for match in matches),
    )
    return SearchDataset(version, matches, groups)


def test_catalog_is_latest_first_and_teams_are_selected_match_only(dataset):
    workspace = SearchWorkspace(dataset)
    assert [match.match_id for match in workspace.matches] == [1, 3, 2]
    assert workspace.match(2) is dataset.matches[1]
    assert workspace.teams(2) == {789: "Poland", 779: "Argentina"}
    changed = workspace.teams(2)
    changed[999] = "Unrelated"
    assert 999 not in workspace.teams(2)
    assert workspace.dataset is dataset


@pytest.mark.parametrize("match_id", [True, False, None, "1", 0, -1, 99])
def test_invalid_match_scope_is_rejected(dataset, match_id):
    workspace = SearchWorkspace(dataset)
    with pytest.raises(QueryValidationError, match="match_id"):
        workspace.search(match_id, raw_query("shot"))


def test_foreign_team_in_global_catalog_is_rejected_for_selected_match(dataset):
    workspace = SearchWorkspace(dataset)
    assert 779 in dataset.available_teams
    with pytest.raises(QueryValidationError, match="team_id"):
        workspace.search(3, raw_query("shot", team=779))


def test_player_directory_and_filters_are_scoped_to_match_events(dataset):
    groups = list(dataset.groups)
    first, opponent_pass, carry, shot, opponent_shot = groups[0].events
    groups[0] = OfficialPossession.from_events((
        replace(first, player_id=101, player_name="Home Striker", recipient_id=505, recipient_name="Recipient Only"),
        opponent_pass,
        carry,
        replace(shot, player_id=101, player_name="Home Striker"),
        replace(opponent_shot, player_id=202, player_name="Away Striker"),
    ))
    groups[2] = OfficialPossession.from_events((
        replace(groups[2].events[0], player_id=303, player_name="Shootout Only"),
    ))
    other_pass, other_shot = groups[3].events
    groups[3] = OfficialPossession.from_events((
        other_pass, replace(other_shot, player_id=404, player_name="Different Match"),
    ))
    workspace = SearchWorkspace(replace(dataset, groups=tuple(groups)))
    players = workspace.players(1)
    assert players == {
        101: MatchPlayer(101, "Home Striker", 779),
        202: MatchPlayer(202, "Away Striker", 771),
    }
    players.clear()
    assert 101 in workspace.players(1)
    assert workspace.players(2) == {404: MatchPlayer(404, "Different Match", 779)}

    query = raw_query("shot", team=779)
    query["steps"][0]["player_id"] = 101
    result = workspace.search(1, query)
    assert [hit.matched_indices for hit in result.response.results] == [(4,)]
    with pytest.raises(QueryValidationError, match="player_id"):
        workspace.search(2, query)
    query["team_id"] = 771
    with pytest.raises(QueryValidationError, match="same side"):
        workspace.search(1, query)


@pytest.mark.parametrize("team", [None, 779, 771])
def test_scope_matches_exact_full_index_subset_without_filtering_span_events(dataset, team):
    raw = raw_query("pass", "shot", team=team)
    full = SequenceIndex(dataset).search(validate_query(raw, dataset.available_teams))
    scoped = SearchWorkspace(dataset).search(1, raw)
    expected = tuple(hit for hit in full.results if hit.match.match_id == 1)
    assert scoped.response.results == expected
    assert [hit.to_dict() for hit in scoped.response.results] == [hit.to_dict() for hit in expected]
    assert scoped.query == full.query
    assert scoped.response.data_version is dataset.version
    assert scoped.response.searched_match_count == 1
    assert scoped.response.searched_group_count == 2
    assert all(event.match_id == 1 for hit in scoped.response.results for event in hit.span_events)
    assert all(hit.period <= 4 for hit in scoped.response.results)
    if team == 779:
        hit = scoped.response.results[0]
        assert hit.matched_indices == (1, 4)
        assert [row.index for row in hit.span_events] == [1, 2, 3, 4]
        assert hit.span_events[1].team_id == 771
        assert hit.span_events[1].outcome_name == "Incomplete"


def test_summary_counts_result_appearances_and_unique_events_separately(dataset):
    search = SearchWorkspace(dataset).search(1, raw_query("pass", "shot", team=None))
    assert search.summary.to_dict() == {
        "result_count": 3, "searched_match_count": 1, "searched_group_count": 2,
        "matched_step_count": 6, "span_event_count": 10, "unique_span_event_count": 7,
        "period_counts": {1: 2, 2: 1, 3: 0, 4: 0},
    }


def test_shot_only_workspace_keeps_second_same_team_shot_and_counts_each_event(dataset):
    first_group = dataset.groups[0]
    expanded = OfficialPossession.from_events(first_group.events + (event(1, 9, "Shot"),))
    dataset = replace(dataset, groups=(expanded,) + dataset.groups[1:])
    search = SearchWorkspace(dataset).search(1, raw_query("shot", team=779, duration=0))
    assert [hit.matched_indices for hit in search.response.results] == [(4,), (9,), (7,)]
    assert len({hit.result_key for hit in search.response.results}) == 3
    assert search.response.results[0].key == search.response.results[1].key
    assert search.summary.to_dict() == {
        "result_count": 3, "searched_match_count": 1, "searched_group_count": 2,
        "matched_step_count": 3, "span_event_count": 3, "unique_span_event_count": 3,
        "period_counts": {1: 2, 2: 1, 3: 0, 4: 0},
    }


def test_zero_results_keep_search_coverage_and_zero_summary(dataset):
    search = SearchWorkspace(dataset).search(3, raw_query("pass", "shot", team=771))
    assert search.response.results == ()
    assert search.summary.searched_match_count == 1
    assert search.summary.searched_group_count == 1
    assert search.summary.result_count == search.summary.matched_step_count == 0
    assert search.summary.span_event_count == search.summary.unique_span_event_count == 0
    assert dict(search.summary.period_counts) == {1: 0, 2: 0, 3: 0, 4: 0}


def test_same_match_reuses_index_and_keeps_original_group_objects(dataset, monkeypatch):
    built = []

    def record(scoped):
        built.append(scoped)
        return SequenceIndex(scoped)

    monkeypatch.setattr("football_sequence_search.workspace.SequenceIndex", record)
    workspace = SearchWorkspace(dataset)
    first = workspace.search(1, raw_query("pass", "shot"))
    second = workspace.search(1, raw_query("carry", "shot"))
    workspace.search(2, raw_query("shot"))
    assert len(built) == 2
    assert first.response.results and second.response.results
    assert built[0].matches == (dataset.matches[0],)
    assert built[0].groups[0] is dataset.groups[0]
    assert built[0].groups[0].events[1].team_id == 771


def test_invalid_query_uses_shared_validator_before_index_construction(dataset, monkeypatch):
    def forbidden(_):
        raise AssertionError("invalid query must not build an index")

    monkeypatch.setattr("football_sequence_search.workspace.SequenceIndex", forbidden)
    with pytest.raises(QueryValidationError, match="steps"):
        SearchWorkspace(dataset).search(1, raw_query())


def test_concurrent_sessions_reuse_one_match_index(dataset, monkeypatch):
    built = []

    def record(scoped):
        built.append(scoped)
        return SequenceIndex(scoped)

    monkeypatch.setattr("football_sequence_search.workspace.SequenceIndex", record)
    workspace = SearchWorkspace(dataset)
    with ThreadPoolExecutor(max_workers=4) as sessions:
        searches = list(sessions.map(
            lambda _: workspace.search(1, raw_query("pass", "shot")), range(12),
        ))
    assert len(built) == 1
    assert all(search.response == searches[0].response for search in searches)


def test_selected_match_without_ordinary_groups_has_honest_empty_coverage(dataset):
    empty = replace(dataset, groups=())
    search = SearchWorkspace(empty).search(1, raw_query("shot"))
    assert search.response.results == ()
    assert search.summary.searched_match_count == 1
    assert search.summary.searched_group_count == 0


def test_real_committed_excerpt_preserves_canonical_chain_and_source_evidence():
    fixtures = Path(__file__).parent / "fixtures"
    match = normalize_match(
        json.loads((fixtures / "3869685_match.json").read_text()),
        source_path="data/matches/43/106.json",
    )
    rows = json.loads((fixtures / "3869685_indices_324_327.json").read_text())
    group = OfficialPossession.from_events(
        normalize_event(raw, match_id=match.match_id, source_path="data/events/3869685.json")
        for raw in rows
    )
    version = DataVersion(
        SCHEMA_VERSION, "real-excerpt", "https://github.com/hudl/open-data", "a" * 40,
        (SourceFile("data/events/3869685.json", "b" * 64),),
    )
    workspace = SearchWorkspace(SearchDataset(version, (match,), (group,)))
    search = workspace.search(match.match_id, raw_query("carry", team=771))
    assert search.response.results[0].matched_indices == (327,)
    source = search.response.results[0].to_dict()
    assert source["target_team_name"] == "France"
    assert source["matched_steps"][0]["event"]["possession_team_id"] == 779
    assert search.summary.result_count == 1


def test_optional_local_database_scope_matches_full_index():
    """A bounded, read-only check; downloaded data is not required in CI."""
    database = Path(__file__).resolve().parents[1] / "data" / "processed" / "dev.sqlite"
    if not database.is_file():
        pytest.skip("optional local development database has not been built")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        event_count = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    if event_count > 50000:
        pytest.skip("optional integration check is limited to 50,000 local events")
    snapshot = load_dataset(database)
    workspace = SearchWorkspace(snapshot)
    selected = workspace.matches[0]
    raw = raw_query("pass", "carry", "shot", team=selected.home_team_id)
    full = SequenceIndex(snapshot).search(validate_query(raw, snapshot.available_teams))
    search = workspace.search(selected.match_id, raw)
    expected = tuple(hit for hit in full.results if hit.match.match_id == selected.match_id)
    assert expected
    assert search.response.results == expected
    assert search.summary.searched_match_count == 1
    assert search.summary.searched_group_count == sum(
        group.match_id == selected.match_id for group in snapshot.groups
    )
    assert all(
        row.match_id == selected.match_id
        for hit in search.response.results for row in hit.span_events
    )

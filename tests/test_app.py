"""Portable, source-to-UI checks of manual and natural-language searches.

The small matches below are synthetic. They deliberately include an opponent
event inside an Argentina result so UI integration cannot accidentally discard
the evidence that makes official possession different from continuous control.
"""

import hashlib
import json
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5

import httpx
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.delta_generator import DeltaGenerator

from football_sequence_search.ai_parser import InterpretationError
from football_sequence_search import model_client
from football_sequence_search.model_client import MockModelClient, OpenAIModelClient, OpenRouterModelClient, offline_examples
from football_sequence_search.source import load_manifest
from football_sequence_search.storage import build_database


ROOT = Path(__file__).resolve().parents[1]
COMMIT = "c" * 40
TEAMS = {779: "Argentina", 771: "France", 789: "Poland"}


def _event(match_id, index, action, team, *, period=1, possession=1, seconds=None):
    seconds = index if seconds is None else seconds
    event = {
        "id": str(uuid5(NAMESPACE_URL, f"manual-ui-test/{match_id}/{index}")),
        "index": index,
        "period": period,
        "timestamp": f"00:00:{seconds:02d}.000",
        "type": {"id": {"Pass": 30, "Carry": 43, "Shot": 16, "Pressure": 17}[action], "name": action},
        "team": {"id": team, "name": TEAMS[team]},
        "player": {"id": team * 10 + index, "name": f"{TEAMS[team]} player {index}"},
        "possession": possession,
        "possession_team": {"id": team if possession == 3 else 779, "name": TEAMS[team if possession == 3 else 779]},
        "duration": 1.0,
        "location": [20.0, 60.0] if action == "Pass" else [70.0, 20.0],
    }
    if action in ("Pass", "Carry", "Shot"):
        event[action.lower()] = {
            "end_location": [120.0, 40.0] if action == "Shot" else [70.0, 20.0],
        }
    if action == "Shot":
        event["shot"]["outcome"] = {"id": 100, "name": "Saved"}
    return event


def _build_fixture_database(tmp_path, payloads, *, competition_id=43, season_id=106, name="manual-ui-test"):
    files = []
    for source_path, payload in payloads.items():
        content = json.dumps(payload).encode()
        path = tmp_path / "data/raw" / COMMIT / source_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        kind = "events" if "/events/" in source_path else "matches" if "/matches/" in source_path else "competitions"
        item = {
            "kind": kind, "path": source_path, "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if kind == "events":
            item.update(match_id=int(Path(source_path).stem), event_count=len(payload))
        files.append(item)
    manifest = {
        "schema_version": 1, "name": name,
        "selection": "Synthetic source fixture for interactive workflow tests",
        "source": {"repository": "https://github.com/hudl/open-data", "commit": COMMIT},
        "competition": {"competition_id": competition_id, "season_id": season_id},
        "matches": [{"match_id": item["match_id"]} for item in files if item["kind"] == "events"], "files": files,
    }
    manifest_path = tmp_path / "data/manifests/test.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(manifest))
    database = tmp_path / "data/processed/test.sqlite"
    build_database(load_manifest(manifest_path), database)
    return database


@pytest.fixture
def app_database(tmp_path):
    def match(match_id, away, date):
        return {
            "match_id": match_id, "match_date": date,
            "home_score": 1, "away_score": 0,
            "competition": {"competition_id": 43},
            "season": {"season_id": 106},
            "competition_stage": {"name": "Synthetic integration fixture"},
            "home_team": {"home_team_id": 779, "home_team_name": "Argentina"},
            "away_team": {"away_team_id": away, "away_team_name": TEAMS[away]},
        }

    rebound = _event(9002, 4, "Shot", 789, possession=3)
    rebound["shot"]["outcome"] = {"id": 97, "name": "Goal"}
    events = {
        9001: [
            _event(9001, 1, "Pass", 779),
            _event(9001, 2, "Pressure", 771),
            _event(9001, 3, "Carry", 779),
            _event(9001, 4, "Shot", 779),
            _event(9001, 5, "Pass", 779, period=2, possession=2, seconds=1),
            _event(9001, 6, "Carry", 779, period=2, possession=2, seconds=2),
            _event(9001, 7, "Shot", 779, period=2, possession=2, seconds=3),
            _event(9001, 8, "Shot", 771, period=2, possession=3, seconds=10),
        ],
        9002: [
            _event(9002, 1, "Shot", 779),
            _event(9002, 2, "Carry", 789, possession=3),
            _event(9002, 3, "Shot", 789, possession=3),
            rebound,
        ],
    }
    return _build_fixture_database(tmp_path, {
        "data/competitions.json": [{"competition_id": 43, "season_id": 106}],
        "data/matches/43/106.json": [match(9001, 771, "2022-12-18"), match(9002, 789, "2022-12-17")],
        **{f"data/events/{match_id}.json": rows for match_id, rows in events.items()},
    })


@pytest.fixture
def catalog_files(tmp_path):
    directory = tmp_path / "catalog-databases"
    directory.mkdir()
    seasons = []
    selections = (
        ("world-cup-2022", "FIFA World Cup", 2022, "selected", 43, 106,
         ((9001, 779, 771, "2022-12-18"), (9002, 779, 789, "2022-12-17"))),
        ("world-cup-2018", "FIFA World Cup", 2018, "complete", 43, 3,
         ((9003, 771, 789, "2018-07-15"),)),
        ("euro-2024", "UEFA European Championship", 2024, "complete", 55, 282,
         ((9004, 771, 789, "2024-07-14"),)),
    )
    for name, competition, year, coverage, competition_id, season_id, selected_matches in selections:
        raw_matches, events = [], {}
        for match_id, home, away, date in selected_matches:
            raw_matches.append({
                "match_id": match_id, "match_date": date, "home_score": 1, "away_score": 0,
                "competition": {"competition_id": competition_id}, "season": {"season_id": season_id},
                "competition_stage": {"name": "Synthetic integration fixture"},
                "home_team": {"home_team_id": home, "home_team_name": TEAMS[home]},
                "away_team": {"away_team_id": away, "away_team_name": TEAMS[away]},
            })
            events[match_id] = [_event(match_id, index, action, home)
                                for index, action in enumerate(("Pass", "Carry", "Shot"), start=1)]
            for event in events[match_id]:
                event["possession_team"] = {"id": home, "name": TEAMS[home]}
            events[match_id].append(_event(match_id, 4, "Shot", away, possession=3))
        payloads = {
            "data/competitions.json": [{"competition_id": competition_id, "season_id": season_id}],
            f"data/matches/{competition_id}/{season_id}.json": raw_matches,
            **{f"data/events/{match_id}.json": rows for match_id, rows in events.items()},
        }
        database = _build_fixture_database(tmp_path / name, payloads, competition_id=competition_id,
                                           season_id=season_id, name=name)
        database.replace(directory / f"{name}.sqlite")
        seasons.append({"id": name, "competition": competition, "year": year,
                        "coverage": coverage, "match_count": len(selected_matches)})
    catalog_path = tmp_path / "match_catalog.json"
    catalog_path.write_text(json.dumps({"seasons": seasons}))
    return catalog_path, directory


@pytest.fixture
def app(app_database, monkeypatch):
    monkeypatch.setenv("FOOTBALL_DATABASE", str(app_database))
    monkeypatch.setenv("FOOTBALL_AI_MODE", "mock")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not at.exception
    return at


@pytest.fixture
def manual_app(app):
    return app.radio(key="query_mode").set_value("Manual").run()


@pytest.fixture
def catalog_app(catalog_files, monkeypatch):
    catalog_path, directory = catalog_files
    monkeypatch.delenv("FOOTBALL_DATABASE", raising=False)
    monkeypatch.setenv("FOOTBALL_CATALOG_PATH", str(catalog_path))
    monkeypatch.setenv("FOOTBALL_CATALOG_DIR", str(directory))
    monkeypatch.setenv("FOOTBALL_AI_MODE", "mock")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not app.exception and not app.error
    return app


def _submit(app):
    next(button for button in app.button if button.label == "Search sequences").click().run()
    assert not app.exception
    return app.session_state["active_search"]


def _downloads(app):
    return app.get("download_button")


def _result_rows(app):
    frame = next(frame for frame in app.dataframe if frame.key == "sequence_results")
    assert any(sibling is frame for sibling in app.main.children.values())
    return frame.value.to_dict("records")


def _select_result_row(app, row):
    app.session_state["sequence_results"] = {"selection": {"rows": [row]}}
    app.run()
    assert not app.exception


def _displayed_evidence(app):
    for element in app.json:
        value = json.loads(element.value)
        if isinstance(value, dict) and "result" in value:
            return value["result"]
    raise AssertionError("Selected result has no inspectable evidence JSON")


def _assert_applied_filters(app, count, criteria):
    """The submitted criteria must be visible beside results, outside editors."""
    matching = [caption for caption in app.caption if caption.value.startswith("Applied filters · ")]
    assert len(matching) == 1
    siblings = list(app.main.children.values())
    title = f"{count} matching {'sequence' if count == 1 else 'sequences'}"
    position = next(index for index, element in enumerate(siblings)
                    if element.type == "subheader" and element.value == title)
    assert siblings[position + 1].type == "caption"
    assert siblings[position + 1].value == "Applied filters · " + criteria


def test_initial_page_waits_for_explicit_search_and_uses_english_controls(app):
    assert app.session_state["active_search"] is None
    assert app.selectbox(key="match_id").value is not None
    assert not _downloads(app)
    assert not any(frame.key == "sequence_results" for frame in app.dataframe)
    labels = [element.label for elements in (app.selectbox, app.checkbox, app.button, app.number_input) for element in elements]
    assert app.radio(key="query_mode").value == "Natural language"
    assert "Search" in labels
    assert not any("Number of steps" == label for label in labels)
    assert not any("\u4e00" <= character <= "\u9fff" for label in labels for character in label)


def test_catalog_filters_cascade_and_do_not_change_the_action_team(catalog_app):
    app = catalog_app
    assert app.session_state["active_search"] is None
    assert app.selectbox(key="catalog_competition").value == "UEFA European Championship"
    assert app.selectbox(key="catalog_year").value == 2024
    assert app.selectbox(key="match_id").value == 9004
    assert not next(expander for expander in app.expander if expander.label == "Browse matches").proto.expanded
    assert any(caption.value == "4 matches in the collection" for caption in app.caption)
    app.selectbox(key="catalog_competition").set_value("FIFA World Cup").run()
    assert not app.exception
    assert app.selectbox(key="catalog_year").value == 2022
    assert app.selectbox(key="catalog_year").options == ["2022", "2018"]
    assert len(app.selectbox(key="match_id").options) == 2
    assert any(caption.value == "Selected matches · 2 available matches" for caption in app.caption)

    app.radio(key="query_mode").set_value("Manual").run()
    assert _submit(app).match.match_id == 9001
    app.selectbox(key="catalog_team_id").set_value(771).run()
    assert not app.exception
    assert app.session_state["active_search"] is None and not _downloads(app)
    assert len(app.selectbox(key="match_id").options) == 1
    assert app.selectbox(key="match_id").value == 9001
    assert app.selectbox(key="team_id").value == 779
    assert _submit(app).query.team_id == 779

    app.selectbox(key="catalog_year").set_value(2018).run()
    assert not app.exception
    assert app.session_state["active_search"] is None
    assert app.selectbox(key="catalog_team_id").value == 771
    assert app.selectbox(key="catalog_team_id").options == ["All teams", "France", "Poland"]
    assert app.selectbox(key="match_id").value == 9003
    assert _submit(app).response.results[0].match.match_id == 9003
    assert any(caption.value == "Complete tournament · 1 available match" for caption in app.caption)

    app.selectbox(key="catalog_competition").set_value("UEFA European Championship").run()
    assert app.session_state["active_search"] is None and not _downloads(app)
    assert app.selectbox(key="catalog_year").value == 2024
    assert app.selectbox(key="catalog_team_id").value == 771
    assert app.selectbox(key="match_id").value == 9004


@pytest.mark.parametrize(("picked_match", "expected_year", "expected_team"), [
    (9003, 2018, 771),
    (9002, 2022, 0),
])
def test_global_match_choice_updates_browse_filters_and_search_scope(
    catalog_app, monkeypatch, picked_match, expected_year, expected_team,
):
    from football_sequence_search import match_search_component

    rendered_selections = []

    def render_picker(workspace, match_id, *, on_select, key="global_match"):
        assert {match.match_id for match in workspace.matches} == {9001, 9002, 9003, 9004}
        rendered_selections.append(match_id)
        st.button("Choose match", key=f"{key}_test_choice", on_click=on_select, args=(picked_match,))

    monkeypatch.setattr(match_search_component, "render_match_search", render_picker)
    app = catalog_app
    app.selectbox(key="catalog_team_id").set_value(771).run()
    assert app.selectbox(key="match_id").value == 9004
    assert rendered_selections[-1] == 9004
    _search_example(app, "Show shots by either team.")
    assert app.session_state["active_search"].match.match_id == 9004
    assert _downloads(app)

    next(button for button in app.button if button.label == "Choose match").click().run()

    assert not app.exception and not app.error
    assert app.selectbox(key="catalog_competition").value == "FIFA World Cup"
    assert app.selectbox(key="catalog_year").value == expected_year
    assert app.selectbox(key="catalog_team_id").value == expected_team
    assert app.selectbox(key="match_id").value == picked_match
    assert rendered_selections[-1] == picked_match
    assert app.text_area(key="nl_question").value == ""
    assert app.session_state["active_search"] is None and not _downloads(app)

    app.radio(key="query_mode").set_value("Manual").run()
    search = _submit(app)
    assert search.match.match_id == picked_match
    assert [result.match.match_id for result in search.response.results] == [picked_match]


@pytest.mark.parametrize(("filter_key", "value", "expected_match"), [
    ("catalog_competition", "UEFA European Championship", 9004),
    ("catalog_year", 2018, 9003),
])
def test_catalog_sends_visible_reset_for_team_outside_the_new_edition(catalog_app, filter_key, value, expected_match):
    app = catalog_app
    app.selectbox(key="catalog_competition").set_value("FIFA World Cup").run()
    app.selectbox(key="catalog_team_id").set_value(779).run()
    assert app.selectbox(key="catalog_team_id").value == 779

    app.selectbox(key=filter_key).set_value(value).run()

    assert not app.exception and not app.error
    team_filter = app.selectbox(key="catalog_team_id")
    assert "Argentina" not in team_filter.options
    assert team_filter.index == 0
    assert team_filter.proto.set_value
    assert team_filter.proto.raw_value == "All teams"
    assert app.selectbox(key="match_id").value == expected_match


def test_catalog_source_reload_preserves_selected_match_and_shot(catalog_app, monkeypatch):
    app = catalog_app
    _search_example(app, "Show shots by either team.")
    previous = app.session_state["active_search"]
    selected = previous.response.results[1]
    _select_result_row(app, 1)
    for name in tuple(sys.modules):
        if name == "football_sequence_search" or name.startswith("football_sequence_search."):
            monkeypatch.delitem(sys.modules, name)
    app.run()
    assert not app.exception and not app.error
    assert app.selectbox(key="catalog_competition").value == "UEFA European Championship"
    assert app.selectbox(key="match_id").value == 9004
    assert app.session_state["active_search"] is not previous
    assert app.session_state["selected_result"] == selected.result_key
    assert _displayed_evidence(app) == selected.to_dict()


def test_catalog_search_failure_clears_previous_results(catalog_app, monkeypatch):
    import importlib
    catalog = importlib.import_module("football_sequence_search.catalog")
    repository = importlib.import_module("football_sequence_search.repository")
    app = catalog_app.radio(key="query_mode").set_value("Manual").run()
    assert _submit(app).response.results

    def unavailable(self, match_id, query):
        raise repository.RepositoryError("Synthetic lazy shard failure")

    monkeypatch.setattr(catalog.CatalogWorkspace, "search", unavailable)
    _submit(app)
    assert app.session_state["active_search"] is None and not _downloads(app)
    assert app.error[0].value == "Unable to search the selected match: Synthetic lazy shard failure"


def test_catalog_startup_failure_shows_catalog_build_command(catalog_files, monkeypatch):
    catalog_path, directory = catalog_files
    (directory / "world-cup-2018.sqlite").unlink()
    monkeypatch.delenv("FOOTBALL_DATABASE", raising=False)
    monkeypatch.setenv("FOOTBALL_CATALOG_PATH", str(catalog_path))
    monkeypatch.setenv("FOOTBALL_CATALOG_DIR", str(directory))
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not app.exception
    assert app.error
    assert app.code[0].value == "uv run python scripts/build_match_catalog.py"
    assert app.session_state["active_search"] is None and not _downloads(app)


def test_submitted_query_is_match_scoped_and_keeps_opponent_evidence(manual_app):
    app = manual_app
    app.selectbox(key="match_id").set_value(9001).run()
    search = _submit(app)
    assert search.match.match_id == 9001
    assert search.response.searched_match_count == 1
    assert [result.matched_indices for result in search.response.results] == [(1, 3, 4), (5, 6, 7)]
    assert {result.match.match_id for result in search.response.results} == {9001}
    assert search.query.max_duration_ms == 15000
    assert all(step.zone is None and step.point is None for step in search.query.steps)
    assert [event.index for event in search.response.results[0].span_events] == [1, 2, 3, 4]
    assert search.response.results[0].span_events[1].team_name == "France"
    assert len(_downloads(app)) >= 2
    _assert_applied_filters(app, 2, "Argentina · Pass → Carry → Shot · Any location · Within 15 s between event starts")
    assert not any(element.key == "selected_result" for element in app.selectbox)
    assert app.session_state["selected_result"] == search.response.results[0].result_key
    assert _result_rows(app) == [
        {"Sequence": 1, "Match time": "00:01 · First half",
         "Players": "Argentina player 1, Argentina player 3, Argentina player 4",
         "Shot outcome": "Saved", "Team": "Argentina", "Actions": "Pass → Carry → Shot"},
        {"Sequence": 2, "Match time": "45:01 · Second half",
         "Players": "Argentina player 5, Argentina player 6, Argentina player 7",
         "Shot outcome": "Saved", "Team": "Argentina", "Actions": "Pass → Carry → Shot"},
    ]


def test_empty_search_replaces_previous_results_and_removes_exports(manual_app):
    app = manual_app
    assert _submit(app).response.results
    app.selectbox(key="action_0").set_value("shot")
    app.selectbox(key="action_1").set_value("shot")
    app.selectbox(key="action_2").set_value("shot")
    search = _submit(app)
    assert search.response.results == ()
    assert not any(frame.key == "sequence_results" for frame in app.dataframe)
    assert "selected_result" not in app.session_state
    assert not _downloads(app)
    assert not app.json or not any("\"result\":" in element.value for element in app.json)
    _assert_applied_filters(app, 0, "Argentina · Shot → Shot → Shot · Any location · Within 15 s between event starts")


def test_manual_player_and_outcome_filters_reset_when_the_match_changes(manual_app):
    app = manual_app
    app.selectbox(key="match_id").set_value(9002).run()
    app.selectbox(key="step_count").set_value(1).run()
    app.selectbox(key="team_id").set_value(789)
    app.selectbox(key="action_0").set_value("shot")
    app.selectbox(key="player_id_0").set_value(7894)
    app.selectbox(key="shot_outcome_0").set_value("Goal")
    search = _submit(app)
    assert [result.matched_indices for result in search.response.results] == [(4,)]

    app.selectbox(key="match_id").set_value(9001).run()
    assert not app.exception and app.session_state["active_search"] is None
    assert app.selectbox(key="player_id_0").proto.raw_value == "Any player"
    assert app.selectbox(key="shot_outcome_0").proto.raw_value == "Any outcome"
    assert all("Poland" not in label for label in app.selectbox(key="player_id_0").options)


def test_changing_match_clears_results_and_limits_teams_to_selected_match(manual_app):
    app = manual_app
    _submit(app)
    app.selectbox(key="match_id").set_value(9002).run()
    assert not app.exception
    assert app.session_state["active_search"] is None
    assert not _downloads(app)
    team_options = app.selectbox(key="team_id").options
    assert "Argentina" in team_options and "Poland" in team_options
    assert "France" not in team_options
    app.selectbox(key="step_count").set_value(1).run()
    app.selectbox(key="team_id").set_value(789)
    app.selectbox(key="action_0").set_value("shot")
    search = _submit(app)
    assert search.match.match_id == 9002
    assert [(result.match.match_id, result.target_team_id, result.matched_indices) for result in search.response.results] == [
        (9002, 789, (3,)), (9002, 789, (4,)),
    ]


def test_changing_selected_result_updates_evidence(manual_app):
    app = manual_app
    search = _submit(app)
    first, second = search.response.results
    assert _displayed_evidence(app)["matched_indices"] == list(first.matched_indices)
    _select_result_row(app, 1)
    assert app.session_state["selected_result"] == second.result_key
    assert _displayed_evidence(app)["matched_indices"] == list(second.matched_indices)
    assert _displayed_evidence(app)["period"] == second.period
    assert app.session_state["active_search"].query == search.query
    # A session from before event-level keys must still restore its old group.
    app.session_state["selected_result"] = second.key
    del app.session_state["sequence_results"]
    app.run()
    assert not app.exception
    assert app.session_state["selected_result"] == second.result_key
    assert _displayed_evidence(app)["matched_indices"] == list(second.matched_indices)
    _submit(app)
    assert app.session_state["selected_result"] == first.result_key
    assert _displayed_evidence(app)["matched_indices"] == list(first.matched_indices)


def test_single_shots_in_the_same_group_have_distinct_selection_and_exports(manual_app, monkeypatch):
    app = manual_app
    filenames = {}
    download = DeltaGenerator.download_button
    direct_download = st.download_button

    def record_download(self, label, data, *args, **kwargs):
        filenames[label] = kwargs.get("file_name")
        return download(self, label, data, *args, **kwargs)

    def record_direct_download(label, data, *args, **kwargs):
        filenames[label] = kwargs.get("file_name")
        return direct_download(label, data, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "download_button", record_download)
    monkeypatch.setattr(st, "download_button", record_direct_download)
    app.selectbox(key="match_id").set_value(9002).run()
    app.selectbox(key="step_count").set_value(1).run()
    app.selectbox(key="team_id").set_value(789)
    app.selectbox(key="action_0").set_value("shot")
    search = _submit(app)
    first, rebound = search.response.results
    assert first.key == rebound.key
    assert first.result_key != rebound.result_key
    assert [element.value for element in app.subheader] == ["2 matching shots"]
    assert _result_rows(app) == [
        {"Shot": 1, "Match time": "00:03 · First half", "Players": "Poland player 3",
         "Shot outcome": "Saved", "Team": "Poland", "Actions": "Shot"},
        {"Shot": 2, "Match time": "00:04 · First half", "Players": "Poland player 4",
         "Shot outcome": "Goal", "Team": "Poland", "Actions": "Shot"},
    ]
    period_counts = next(frame.value for frame in app.dataframe if "Matching shots" in frame.value.columns)
    assert period_counts["Matching shots"].tolist() == [2, 0, 0, 0]
    assert any("Every matching shot event is returned" in caption.value for caption in app.caption)
    assert not any("One canonical sequence" in caption.value for caption in app.caption)
    assert filenames["Export replay HTML"] == "replay-9002-1-3-789-3.html"
    assert filenames["Download evidence JSON"] == "evidence-9002-1-3-789-3.json"
    app.checkbox(key="show_static").set_value(True).run()
    assert not app.exception and not app.error
    assert filenames["Download static PNG"] == "pitch-9002-1-3-789-3.png"

    _select_result_row(app, 1)
    assert app.session_state["selected_result"] == rebound.result_key
    assert _displayed_evidence(app)["matched_indices"] == [4]
    assert _displayed_evidence(app)["span_events"][0]["outcome_name"] == "Goal"
    assert filenames["Export replay HTML"] == "replay-9002-1-3-789-4.html"
    assert filenames["Download evidence JSON"] == "evidence-9002-1-3-789-4.json"
    assert filenames["Download static PNG"] == "pitch-9002-1-3-789-4.png"

    # Reconstructing the result objects must retain this shot, rather than
    # finding the first shot sharing its official group/team key.
    for name in tuple(sys.modules):
        if name == "football_sequence_search" or name.startswith("football_sequence_search."):
            monkeypatch.delitem(sys.modules, name)
    app.run()
    assert not app.exception and not app.error
    assert app.session_state["selected_result"] == rebound.result_key
    assert _displayed_evidence(app)["matched_indices"] == [4]

    app.selectbox(key="team_id").set_value(779)
    _submit(app)
    assert [element.value for element in app.subheader] == ["1 matching shot"]
    assert _displayed_evidence(app)["matched_indices"] == [1]


def test_draft_changes_do_not_relabel_or_replace_a_submitted_search(manual_app):
    app = manual_app
    search = _submit(app)
    app.selectbox(key="action_0").set_value("shot").run()
    assert not app.exception
    assert app.session_state["active_search"].query == search.query
    assert app.session_state["active_search"].response.to_dict() == search.response.to_dict()
    assert _displayed_evidence(app)["matched_indices"] == [1, 3, 4]
    _assert_applied_filters(app, 2, "Argentina · Pass → Carry → Shot · Any location · Within 15 s between event starts")
    # Forms keep unsent changes in the browser. AppTest discards a draft on
    # its artificial server rerun, so resend it with the actual submit event.
    app.selectbox(key="action_0").set_value("shot")
    assert _submit(app).response.results == ()
    _assert_applied_filters(app, 0, "Argentina · Shot → Carry → Shot · Any location · Within 15 s between event starts")


def test_zone_filter_uses_selected_start_or_end_coordinate(manual_app):
    app = manual_app
    app.selectbox(key="step_count").set_value(1).run()
    app.selectbox(key="action_0").set_value("pass")
    app.selectbox(key="zone_0").set_value("left_channel")
    app.selectbox(key="point_0").set_value("end")
    search = _submit(app)
    assert len(search.response.results) == 2
    assert search.query.steps[0].point == "end"
    assert [row["Shot outcome"] for row in _result_rows(app)] == ["No shot", "No shot"]
    _assert_applied_filters(app, 2, "Argentina · Pass (end: left channel) · Within 15 s between event starts")
    app.selectbox(key="point_0").set_value("start")
    search = _submit(app)
    assert search.query.steps[0].point == "start"
    assert search.response.results == ()
    _assert_applied_filters(app, 0, "Argentina · Pass (start: left channel) · Within 15 s between event starts")


def test_zero_time_limit_is_not_treated_as_unlimited(manual_app):
    app = manual_app
    app.number_input(key="time_limit_seconds").set_value(0)
    search = _submit(app)
    assert search.query.max_duration_ms == 0
    assert search.response.results == ()
    app.checkbox(key="use_time_limit").uncheck().run()
    assert not app.exception
    assert app.session_state["active_search"] is None
    search = _submit(app)
    assert search.query.max_duration_ms is None
    assert len(search.response.results) == 2
    _assert_applied_filters(app, 2, "Argentina · Pass → Carry → Shot · Any location · No time limit")


def test_changing_step_count_clears_results_instead_of_reusing_old_query(manual_app):
    app = manual_app
    _submit(app)
    app.selectbox(key="step_count").set_value(1).run()
    assert not app.exception
    assert app.session_state["active_search"] is None
    assert not _downloads(app)
    search = _submit(app)
    assert len(search.query.steps) == 1
    assert [result.matched_indices for result in search.response.results] == [(1,), (5,)]


def test_missing_database_is_reported_without_creating_a_database(tmp_path, monkeypatch):
    missing = tmp_path / "not-created.sqlite"
    monkeypatch.setenv("FOOTBALL_DATABASE", str(missing))
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
    assert not app.exception
    assert app.error
    assert not missing.exists()
    assert not _downloads(app)


def _search_example(app, question):
    app.selectbox(key="nl_example").set_value(question).run()
    assert app.text_area(key="nl_question").value == question
    assert app.session_state["active_search"] is None
    app.button(key="nl_search").click().run()
    assert not app.exception


def test_suggested_questions_are_visible_and_search_the_selected_match(app):
    for index, (team_id, steps, limit) in enumerate((
        (779, [("pass", "left_channel", "end")], None),
        (771, [("carry", "right_channel", "start")], None),
        (779, [("pass", None, None), ("carry", None, None)], 10000),
    )):
        button = app.button(key=f"nl_suggestion_{index}")
        assert TEAMS[team_id] in button.label
        assert button.key not in {nested.key for expander in app.expander for nested in expander.button}
        question = button.label
        button.click().run()
        assert app.text_area(key="nl_question").value == question
        assert app.session_state["active_search"] is None
        app.button(key="nl_search").click().run()
        assert not app.exception and not app.error
        active = app.session_state["active_search"]
        assert active.match.match_id == 9001 and active.query.team_id == team_id
        assert [(step.action, step.zone, step.point) for step in active.query.steps] == steps
        assert active.query.max_duration_ms == limit

    app.selectbox(key="match_id").set_value(9002).run()
    assert app.text_area(key="nl_question").value == ""
    assert "Poland" in app.button(key="nl_suggestion_1").label
    app.radio(key="query_mode").set_value("Manual").run()
    assert not any((button.key or "").startswith("nl_suggestion_") for button in app.button)


def test_one_natural_search_matches_manual_and_optional_filters_search_locally(manual_app, monkeypatch):
    app = manual_app
    app.selectbox(key="step_count").set_value(2).run()
    app.selectbox(key="action_0").set_value("pass_or_carry")
    app.selectbox(key="zone_0").set_value("right_channel")
    app.selectbox(key="action_1").set_value("shot")
    manual = _submit(app)
    assert len(manual.response.results) == 2
    calls = []
    original = MockModelClient.propose

    def record(self, question, team_names, **kwargs):
        calls.append(question)
        return original(self, question, team_names, **kwargs)

    monkeypatch.setattr(MockModelClient, "propose", record)
    app.radio(key="query_mode").set_value("Natural language").run()
    example = next(iter(offline_examples(("Argentina", "France"))))
    _search_example(app, example)
    assert app.selectbox(key="nl_zone_0").value == "right_channel"
    assert app.session_state["active_search"].response.to_dict() == manual.response.to_dict()
    assert _displayed_evidence(app)["span_events"][1]["team_name"] == "France"
    criteria = "Argentina · Pass or carry (start: right channel) → Shot · Within 15 s between event starts"
    _assert_applied_filters(app, 2, criteria)
    app.selectbox(key="nl_step_count").set_value(3).run()
    assert app.session_state["active_search"].response.to_dict() == manual.response.to_dict()
    _assert_applied_filters(app, 2, criteria)
    app.selectbox(key="nl_step_count").set_value(2).run()
    app.number_input(key="nl_time_limit_seconds").set_value(0.0)
    app.button(key="nl_submit_filters").click().run()
    edited = app.session_state["active_search"]
    assert edited.match.match_id == 9001 and edited.query.max_duration_ms == 0
    assert not edited.response.results and not _downloads(app)
    assert any(b.key == "nl_submit_filters" for b in app.button)
    assert calls == [example]
    _assert_applied_filters(app, 0, "Argentina · Pass or carry (start: right channel) → Shot · Within 0 s between event starts")


def test_match_change_and_non_ready_questions_clear_stale_results(app):
    _search_example(app, "Show shots by either team.")
    assert app.selectbox(key="nl_team_id").value is None
    assert app.checkbox(key="nl_use_time_limit").value is False
    assert {hit.target_team_id for hit in app.session_state["active_search"].response.results} == {779, 771}
    app.text_area(key="nl_question").set_value("Find dangerous attacks.")
    assert app.selectbox(key="nl_example").value is None
    app.button(key="nl_search").click().run()
    assert app.session_state["active_search"] is None and not _downloads(app)
    assert app.info and "clarify" in app.info[0].value
    _search_example(app, "Show how the formation of all 22 players changed.")
    assert app.warning and not any(b.key == "nl_submit_filters" for b in app.button)
    _search_example(app, "Show shots by either team.")
    app.selectbox(key="match_id").set_value(9002).run()
    assert app.text_area(key="nl_question").value == ""
    assert app.session_state["active_search"] is None
    assert not any(b.key == "nl_submit_filters" for b in app.button)
    assert any("Poland" in example for example in app.selectbox(key="nl_example").options)


def test_source_reload_restores_selected_sequence_with_current_pitch_points(app, monkeypatch):
    question = next(iter(offline_examples(("Argentina", "France"))))
    _search_example(app, question)
    previous = app.session_state["active_search"]
    selected = previous.response.results[1]
    _select_result_row(app, 1)
    expected = previous.response.to_dict()

    # Streamlit evicts watched modules while its resource cache and this session survive.
    for name in tuple(sys.modules):
        if name == "football_sequence_search" or name.startswith("football_sequence_search."):
            monkeypatch.delitem(sys.modules, name)
    app.run()
    assert not app.exception and [error.value for error in app.error] == []
    restored = app.session_state["active_search"]
    assert restored is not previous and restored.response.to_dict() == expected
    assert app.session_state["selected_result"] == selected.result_key
    assert _displayed_evidence(app) == selected.to_dict()
    assert app.text_area(key="nl_question").value == question
    assert "Export replay HTML" in {button.label for button in _downloads(app)}

    app.checkbox(key="show_static").set_value(True).run()
    assert not app.exception and not app.error
    assert "Download static PNG" in {button.label for button in _downloads(app)}
    assert app.session_state["active_search"] is restored


def test_player_and_outcome_filters_reach_search_evidence_and_local_refinement(app, monkeypatch):
    calls = []
    player_id = 7894

    def propose(self, question, team_names, *, players):
        calls.append(question)
        assert team_names == ("Argentina", "Poland")
        assert any(player.player_id == player_id and player.name == "Poland player 4" for player in players)
        return json.dumps({
            "status": "ready", "team": None,
            "steps": [{"action": "shot", "zone": None, "point": None,
                       "player_id": player_id, "shot_outcome": "Goal"}],
            "max_duration_ms": None, "reason": None,
        })

    monkeypatch.setattr(MockModelClient, "propose", propose)
    app.selectbox(key="match_id").set_value(9002).run()
    question = "Show me all the goals scored by Poland player 4 in this match."
    app.text_area(key="nl_question").set_value(question)
    app.button(key="nl_search").click().run()
    assert not app.exception and not app.error
    assert [element.value for element in app.subheader] == ["1 matching shot"]
    assert app.selectbox(key="nl_player_id_0").value == player_id
    assert app.selectbox(key="nl_shot_outcome_0").value == "Goal"
    assert any("Shot (Poland player 4, Goal)" in caption.value for caption in app.caption)
    assert _displayed_evidence(app)["matched_steps"][0]["condition"]["player_id"] == player_id
    assert _result_rows(app)[0]["Shot outcome"] == "Goal"

    app.selectbox(key="nl_shot_outcome_0").set_value("Saved")
    app.button(key="nl_submit_filters").click().run()
    assert not app.exception and not app.error
    assert [element.value for element in app.subheader] == ["0 matching shots"]
    assert calls == [question]


@pytest.fixture
def ambiguous_names_app(tmp_path, monkeypatch):
    def match(match_id, away, date):
        return {
            "match_id": match_id, "match_date": date, "home_score": 2, "away_score": 0,
            "competition": {"competition_id": 43}, "season": {"season_id": 106},
            "competition_stage": {"name": "Synthetic player choice fixture"},
            "home_team": {"home_team_id": 779, "home_team_name": "Argentina"},
            "away_team": {"away_team_id": away, "away_team_name": TEAMS[away]},
        }

    home_scorer = _event(9011, 1, "Shot", 779)
    home_scorer["player"] = {"id": 910001, "name": "Mateo Silva"}
    home_scorer["shot"]["outcome"] = {"id": 97, "name": "Goal"}
    away_shooter = _event(9011, 2, "Shot", 771, possession=3)
    away_shooter["player"] = {"id": 910002, "name": "Louis Silva"}
    other_scorer = _event(9011, 3, "Shot", 779, possession=4)
    other_scorer["player"] = {"id": 910003, "name": "Javier Pérez"}
    other_scorer["shot"]["outcome"] = {"id": 97, "name": "Goal"}
    database = _build_fixture_database(tmp_path, {
        "data/competitions.json": [{"competition_id": 43, "season_id": 106}],
        "data/matches/43/106.json": [match(9011, 771, "2022-12-18"), match(9012, 789, "2022-12-17")],
        "data/events/9011.json": [home_scorer, away_shooter, other_scorer],
        "data/events/9012.json": [_event(9012, 1, "Shot", 779)],
    })
    monkeypatch.setenv("FOOTBALL_DATABASE", str(database))
    monkeypatch.setenv("FOOTBALL_AI_MODE", "mock")
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()


_AMBIGUOUS_QUESTION = "Show me all of Silva’s goals in this match"
_PLAYER_CHOICE_LABELS = {"Mateo Silva · Argentina", "Louis Silva · France"}


def _show_player_choices(app):
    app.text_area(key="nl_question").set_value(_AMBIGUOUS_QUESTION)
    app.button(key="nl_search").click().run()
    assert not app.exception and not app.error
    assert _PLAYER_CHOICE_LABELS <= {button.label for button in app.button}
    assert app.session_state["active_search"] is None
    assert not any(frame.key == "sequence_results" for frame in app.dataframe)
    assert not _downloads(app)


@pytest.mark.parametrize(("label", "player_id", "team_id", "result_count"), [
    ("Mateo Silva · Argentina", 910001, 779, 1),
    ("Louis Silva · France", 910002, 771, 0),
])
def test_surname_choice_searches_original_question_for_only_selected_player(
    ambiguous_names_app, monkeypatch, label, player_id, team_id, result_count,
):
    app = ambiguous_names_app
    calls = []

    def propose(self, question, team_names, *, players, player_selections=()):
        calls.append((question, player_selections))
        assert {910001, 910002} <= {player.player_id for player in players}
        assert team_names == ("Argentina", "France")
        return json.dumps({
            "status": "ready", "team": None,
            "steps": [{"action": "shot", "zone": None, "point": None,
                       "player_id": player_id, "shot_outcome": "Goal"}],
            "max_duration_ms": None, "reason": None,
        })

    monkeypatch.setattr(MockModelClient, "propose", propose)
    _show_player_choices(app)
    assert calls == []
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception and not app.error
    player_name = label.split(" · ", 1)[0]
    resolved_question = f"Show me all of {player_name}’s goals in this match"
    assert calls == [(resolved_question, (("silva", player_id),))]
    assert app.text_area(key="nl_question").value == _AMBIGUOUS_QUESTION
    assert not (_PLAYER_CHOICE_LABELS & {button.label for button in app.button})

    active = app.session_state["active_search"]
    assert active.query.team_id == team_id and active.query.steps[0].player_id == player_id
    assert len(active.response.results) == result_count
    if result_count:
        assert _displayed_evidence(app)["matched_steps"][0]["event"]["player_id"] == player_id
        assert [(row["Players"], row["Shot outcome"]) for row in _result_rows(app)] == [("Mateo Silva", "Goal")]


def test_surname_choices_are_discarded_by_match_change_or_new_submission(ambiguous_names_app):
    app = ambiguous_names_app
    _show_player_choices(app)
    app.selectbox(key="match_id").set_value(9012).run()
    assert not app.exception and not app.error
    assert app.text_area(key="nl_question").value == ""
    assert not (_PLAYER_CHOICE_LABELS & {button.label for button in app.button})

    app.selectbox(key="match_id").set_value(9011).run()
    _show_player_choices(app)
    app.text_area(key="nl_question").set_value("Show shots by either team.")
    app.button(key="nl_search").click().run()
    assert not app.exception and not app.error
    assert not (_PLAYER_CHOICE_LABELS & {button.label for button in app.button})
    assert len(app.session_state["active_search"].response.results) == 3


def test_parser_failure_and_missing_credentials_leave_manual_search_available(app, monkeypatch):
    _search_example(app, "Show shots by either team.")

    def timeout(self, question, team_names, **kwargs):
        raise InterpretationError("The model request timed out.")

    monkeypatch.setattr(MockModelClient, "propose", timeout)
    app.button(key="nl_search").click().run()
    assert app.error and "timed out" in app.error[0].value
    assert not _downloads(app) and not any(b.key == "nl_submit_filters" for b in app.button)
    monkeypatch.setenv("FOOTBALL_AI_MODE", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    app.run()
    assert app.warning and "OPENAI_API_KEY" in app.warning[0].value
    app.radio(key="query_mode").set_value("Manual").run()
    assert len(_submit(app).response.results) == 2


@pytest.mark.parametrize(("mode", "key_name", "client_type"), [
    ("openai", "OPENAI_API_KEY", OpenAIModelClient),
    ("openrouter", "OPENROUTER_API_KEY", OpenRouterModelClient),
])
def test_live_mode_uses_mocked_http_only_on_question_submission(app, monkeypatch, mode, key_name, client_type):
    requests = []

    def respond(request):
        body = json.loads(request.content)
        question_payload = body["input"] if mode == "openai" else body["messages"][1]["content"]
        requests.append(json.loads(question_payload))
        proposal = {
            "status": "ready", "team": "法国", "steps": [{"action": "shot", "zone": "left_channel", "point": "start"}],
            "max_duration_ms": None, "reason": None,
        }
        content = json.dumps(proposal)
        if mode == "openrouter":
            return httpx.Response(200, json={"choices": [{
                "finish_reason": "stop", "message": {"role": "assistant", "content": content},
            }]})
        return httpx.Response(200, json={"status": "completed", "output": [{
            "type": "message", "role": "assistant", "content": [{"type": "output_text", "text": content}],
        }]})

    transport = httpx.MockTransport(respond)
    monkeypatch.setenv("FOOTBALL_AI_MODE", mode)
    monkeypatch.setenv(key_name, "offline-test-only")
    monkeypatch.setattr(model_client, client_type.__name__,
                        lambda key, model: client_type(key, model, transport=transport))
    app.radio(key="query_mode").set_value("Natural language").run()
    suggestion = app.button(key="nl_suggestion_0")
    question_from_button = suggestion.label
    suggestion.click().run()
    assert app.text_area(key="nl_question").value == question_from_button
    assert not requests
    question = "找法国从左路起脚的射门。"
    app.text_area(key="nl_question").set_value(question)
    assert not requests and not any(s.key == "nl_example" for s in app.selectbox)
    app.button(key="nl_search").click().run()
    assert not app.exception and len(requests) == 1
    assert requests[0]["question"] == question
    active = app.session_state["active_search"]
    assert active.query.team_id == 771 and [hit.matched_indices for hit in active.response.results] == [(8,)]
    app.selectbox(key="nl_zone_0").set_value("right_channel")
    app.button(key="nl_submit_filters").click().run()
    assert not app.exception and len(requests) == 1
    assert app.session_state["active_search"].response.results == ()

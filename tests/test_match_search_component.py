from datetime import date
from unittest.mock import Mock

import streamlit as st

from football_sequence_search import match_search_component
from football_sequence_search.catalog import CatalogSeason, CatalogWorkspace
from football_sequence_search.domain import Match


def test_match_search_mounts_catalog_metadata_and_checks_selection(monkeypatch):
    euro_final = Match(
        3795506, 55, 43, date(2021, 7, 11), "Final",
        914, "Italy", 768, "England", 1, 1, "data/matches/55/43.json",
    )
    world_cup_group_match = Match(
        7576, 43, 3, date(2018, 6, 15), "Group Stage",
        780, "Portugal", 772, "Spain", 3, 3, "data/matches/43/3.json",
    )
    workspace = Mock(spec=CatalogWorkspace)
    workspace.matches = (euro_final, world_cup_group_match)
    workspace.season.side_effect = {
        3795506: CatalogSeason("euro-2020", "UEFA Euro", 2020, "complete", 51),
        7576: CatalogSeason("world-cup-2018", "FIFA World Cup", 2018, "complete", 64),
    }.__getitem__

    mount = Mock()
    session_state = {}
    on_select = Mock()
    monkeypatch.setattr(match_search_component, "_renderer", lambda: mount)
    monkeypatch.setattr(st, "session_state", session_state)
    match_search_component.render_match_search(workspace, 3795506, on_select=on_select)

    arguments = mount.call_args.kwargs
    assert arguments["key"] == "global_match"
    data = arguments["data"]
    assert data["selected_id"] == 3795506
    assert [row["id"] for row in data["matches"]] == [3795506, 7576]
    final, group = data["matches"]
    assert final["label"] == "Italy vs England · 11 Jul 2021"
    assert final["details"] == "UEFA Euro 2020 · Final"
    assert "European Championship" in final["search_text"]
    assert group["label"] == "Portugal vs Spain · 15 Jun 2018"
    assert group["details"] == "FIFA World Cup 2018 · Group Stage"
    assert {"2018-06-15", "June", "POR", "ESP", "WC"} <= set(group["search_text"].split())
    workspace.players.assert_not_called()
    workspace.search.assert_not_called()

    callback = arguments["on_select_match_change"]
    callback()
    for invalid_id in (None, False, -1, 9999, "7576", 7576.0):
        session_state["global_match"] = {"select_match": invalid_id}
        callback()
    on_select.assert_not_called()

    session_state["global_match"] = {"select_match": 7576}
    callback()
    on_select.assert_called_once_with(7576)

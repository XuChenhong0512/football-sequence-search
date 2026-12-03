"""Render a match picker backed by the catalog's metadata."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from importlib.resources import files

from football_sequence_search.ai_parser import team_aliases
from football_sequence_search.catalog import CatalogWorkspace
from football_sequence_search.domain import Match


_COMPETITION_ALIASES = {
    "FIFA World Cup": "WC",
    "UEFA Euro": "European Championship",
    "UEFA European Championship": "Euro",
}


def match_label(match: Match) -> str:
    return f"{match.home_team_name} vs {match.away_team_name} · {match.match_date:%d %b %Y}"


def _match_choices(workspace: CatalogWorkspace) -> list[dict[str, int | str]]:
    choices = []
    for match in workspace.matches:
        season = workspace.season(match.match_id)
        label = match_label(match)
        details = f"{season.competition} {season.year} · {match.stage_name}"
        search_text = " ".join((
            label, details, match.match_date.isoformat(), f"{match.match_date:%B}",
            _COMPETITION_ALIASES.get(season.competition, ""),
            *team_aliases(match.home_team_name), *team_aliases(match.away_team_name),
        ))
        choices.append({"id": match.match_id, "label": label, "details": details, "search_text": search_text})
    return choices


@lru_cache(maxsize=1)
def _renderer():
    import streamlit as st

    assets = files("football_sequence_search").joinpath("assets")
    return st.components.v2.component(
        "football_match_search_v1",
        html=assets.joinpath("match_search.html").read_text(encoding="utf-8"),
        css=assets.joinpath("match_search.css").read_text(encoding="utf-8"),
        js=assets.joinpath("match_search.js").read_text(encoding="utf-8"),
        isolate_styles=True,
    )


def render_match_search(
    workspace: CatalogWorkspace, match_id: int, *, on_select: Callable[[int], None], key: str = "global_match",
) -> None:
    import streamlit as st

    def select_match() -> None:
        result = st.session_state.get(key, {})
        selected = result.get("select_match")
        if type(selected) is int and any(match.match_id == selected for match in workspace.matches):
            on_select(selected)

    _renderer()(
        data={"matches": _match_choices(workspace), "selected_id": match_id},
        key=key, width="stretch", height="content", on_select_match_change=select_match,
    )

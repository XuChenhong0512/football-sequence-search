"""Match-scoped sequence search, natural-language interpretation, and evidence review."""

from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path

import streamlit as st

from football_sequence_search.ai_parser import MAX_QUESTION_CHARS, InterpretationError, interpret_question
from football_sequence_search.catalog import CatalogWorkspace, load_catalog
from football_sequence_search.domain import MatchPlayer, PitchPoint
from football_sequence_search.match_search_component import match_label, render_match_search
from football_sequence_search.model_client import configured_client, offline_examples, suggested_examples
from football_sequence_search.pitch import PitchError, draw_pitch, prepare_pitch
from football_sequence_search.player_names import recorded_aliases
from football_sequence_search.query import PatternQuery, QueryStep, QueryValidationError, SHOT_OUTCOMES
from football_sequence_search.replay import ReplayError, build_replay
from football_sequence_search.replay_component import render_replay, replay_html
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.results import SearchResult
from football_sequence_search.workspace import SearchWorkspace, WorkspaceSearch


ROOT = Path(__file__).resolve().parent
ALL_CATALOG_TEAMS = 0  # Match team IDs are positive.
ANY_PLAYER = 0
ANY_OUTCOME = ""
ACTION_LABELS = {"pass": "Pass", "carry": "Carry", "shot": "Shot", "pass_or_carry": "Pass or carry"}
ZONE_LABELS = {None: "Any location", "left_channel": "Left channel", "center_channel": "Center channel", "right_channel": "Right channel"}
PERIOD_NAMES = {1: "First half", 2: "Second half", 3: "Extra time, first half", 4: "Extra time, second half"}
PERIOD_START_MINUTES = {1: 0, 2: 45, 3: 90, 4: 105}
SHOT_OUTCOME_LABELS = {
    "Off T": "Off target", "Saved Off T": "Saved off target",
    "Saved Off Target": "Saved off target", "Saved to Post": "Saved to post",
}


def _clear_search() -> None:
    """Discard result-dependent state before rebuilding any result widgets."""
    st.session_state["active_search"] = None
    st.session_state.pop("sequence_results", None)
    st.session_state.pop("selected_result", None)
    st.session_state.pop("show_static", None)


def _clear_interpretation() -> None:
    _clear_search()
    for key in ("nl_feedback", "nl_error", "nl_pending", "nl_player_pick"):
        st.session_state.pop(key, None)


def _reset_query_scope() -> None:
    _clear_interpretation()
    for key in ("nl_question", "nl_example"):
        st.session_state.pop(key, None)
    for prefix in ("", "nl_"):
        for index in range(5):
            st.session_state.pop(f"{prefix}player_id_{index}", None)
            st.session_state.pop(f"{prefix}shot_outcome_{index}", None)


def _reset_catalog_scope(*keys: str) -> None:
    _reset_query_scope()
    for key in keys:
        st.session_state.pop(key, None)


def _select_example(question: str | None = None) -> None:
    _clear_interpretation()
    if question is None:
        question = st.session_state.get("nl_example") or ""
        st.session_state["nl_example"] = None
    st.session_state["nl_question"] = question


def _select_player(reference: str, player_id: int) -> None:
    st.session_state["nl_player_pick"] = reference, player_id


def _player_choice_buttons(reference: str, players: tuple[MatchPlayer, ...], teams: dict[int, str]) -> None:
    labels = {}
    for player in players:
        common_name = (recorded_aliases(player.player_id) or (player.name,))[0]
        labels[player.player_id] = f"{common_name} · {teams[player.team_id]}"
    label_counts = Counter(labels.values())
    with st.container(horizontal=True):
        for player in sorted(players, key=lambda player: labels[player.player_id]):
            label = labels[player.player_id]
            if label_counts[label] > 1:
                label += f" ({player.name}, #{player.player_id})"
            st.button(label, key=f"nl_choose_{reference}_{player.player_id}",
                      on_click=_select_player, args=(reference, player.player_id))


@st.cache_resource(max_entries=2)
def _workspace(path: str, identity: tuple[int, int, int], runtime_types: tuple[int, int]) -> SearchWorkspace:
    """A database replacement or module reload needs a new set of typed events and indexes."""
    return SearchWorkspace(load_dataset(Path(path)))


def _file_identity(path: Path) -> tuple[str, int, int, int]:
    stat = path.stat()
    return str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino


@st.cache_resource(max_entries=2)
def _catalog_workspace(path: str, directory: str, identities: tuple, runtime_types: tuple[int, int]) -> CatalogWorkspace:
    """Keep catalog metadata cached while match events are loaded on demand."""
    return load_catalog(Path(path), Path(directory))


def _select_catalog_match(workspace: CatalogWorkspace, match_id: int) -> None:
    state = st.session_state
    if state.get("match_id") == match_id:
        return
    match = workspace.match(match_id)
    season = workspace.season(match_id)
    state["catalog_competition"] = season.competition
    state["catalog_year"] = season.year
    if state.get("catalog_team_id") not in (match.home_team_id, match.away_team_id):
        state["catalog_team_id"] = ALL_CATALOG_TEAMS
    state["match_id"] = match_id
    _reset_query_scope()


def _match_selectbox(workspace: SearchWorkspace | CatalogWorkspace, match_ids: list[int], label: str) -> int:
    if st.session_state.get("match_id") not in match_ids:
        st.session_state["match_id"] = match_ids[0]
        _reset_query_scope()
    return st.selectbox(
        label, match_ids, key="match_id", on_change=_reset_query_scope,
        format_func=lambda value: match_label(workspace.match(value)),
    )


def _browse_catalog_match(workspace: CatalogWorkspace) -> int:
    with st.expander("Browse matches"):
        st.caption(f"{len(workspace.matches)} matches in the collection")
        competition_column, year_column, team_column = st.columns([1.5, 1, 1.3])
        competitions = list(dict.fromkeys(workspace.season(match.match_id).competition for match in workspace.matches))
        if st.session_state.get("catalog_competition") not in competitions:
            st.session_state["catalog_competition"] = competitions[0]
        with competition_column:
            competition = st.selectbox(
                "Competition", competitions, key="catalog_competition", on_change=_reset_catalog_scope,
                args=("catalog_year", "match_id"),
            )
        competition_matches = tuple(
            match for match in workspace.matches if workspace.season(match.match_id).competition == competition
        )
        years = sorted({workspace.season(match.match_id).year for match in competition_matches}, reverse=True)
        if st.session_state.get("catalog_year") not in years:
            st.session_state["catalog_year"] = years[0]
        with year_column:
            year = st.selectbox("Year", years, key="catalog_year", on_change=_reset_catalog_scope,
                                args=("match_id",))
        season_matches = tuple(match for match in competition_matches if workspace.season(match.match_id).year == year)
        teams = {
            team_id: team_name for match in season_matches
            for team_id, team_name in ((match.home_team_id, match.home_team_name), (match.away_team_id, match.away_team_name))
        }
        team_ids = [ALL_CATALOG_TEAMS, *sorted(teams, key=teams.get)]
        if st.session_state.get("catalog_team_id") not in team_ids:
            # An explicit selection also replaces the old label in the browser.
            st.session_state["catalog_team_id"] = ALL_CATALOG_TEAMS
        with team_column:
            team = st.selectbox("Team", team_ids, key="catalog_team_id", on_change=_reset_query_scope,
                                format_func=lambda team_id: teams.get(team_id, "All teams"))
        selected = any(workspace.season(match.match_id).coverage == "selected" for match in season_matches)
        coverage = "Selected matches" if selected else "Complete tournament"
        noun = "match" if len(season_matches) == 1 else "matches"
        st.caption(f"{coverage} · {len(season_matches)} available {noun}")
        match_ids = [
            match.match_id for match in season_matches
            if team == ALL_CATALOG_TEAMS or team in (match.home_team_id, match.away_team_id)
        ]
        return _match_selectbox(workspace, match_ids, "Browse match")


@st.cache_data(max_entries=32, show_spinner=False)
def _static_png(timeline_id: str, _result: SearchResult) -> bytes:
    """The replay hash covers the complete evidence and dataset version."""
    figure = draw_pitch(prepare_pitch(_result))
    try:
        buffer = BytesIO()
        figure.savefig(buffer, format="png", dpi=120, facecolor=figure.get_facecolor())
        return buffer.getvalue()
    finally:
        figure.clear()


def _milliseconds(seconds: object) -> int:
    try:
        value = Decimal(str(seconds))
        if not value.is_finite() or value < 0:
            raise ValueError
        return int((value * 1000).to_integral_value(rounding=ROUND_HALF_UP))
    except (InvalidOperation, TypeError, ValueError, OverflowError) as exc:
        raise QueryValidationError("max_duration_ms", "enter a finite, nonnegative number of seconds") from exc


def _period(period: int) -> str:
    return PERIOD_NAMES.get(period, f"Period {period}")


def _match_time(period: int, milliseconds: int) -> str:
    seconds = PERIOD_START_MINUTES[period] * 60 + milliseconds // 1000
    return f"{seconds // 60:02d}:{seconds % 60:02d} · {_period(period)}"


def _location(point: PitchPoint | None) -> str:
    if point is None:
        return "Not recorded"
    values = f"{point.x:g}, {point.y:g}"
    if point.height is not None:
        values += f", {point.height:g}"
    return f"({values})" + (" [outside pitch]" if not point.in_pitch else "")


def _step_label(step: QueryStep, players: dict[int, MatchPlayer]) -> str:
    action = ACTION_LABELS[step.action]
    details = []
    if step.player_id is not None:
        player = players.get(step.player_id)
        details.append(player.name if player else f"Player #{step.player_id}")
    if step.shot_outcome is not None:
        details.append(SHOT_OUTCOME_LABELS.get(step.shot_outcome, step.shot_outcome))
    if step.zone is not None:
        details.append(f"{step.point}: {ZONE_LABELS[step.zone].lower()}")
    return f"{action} ({', '.join(details)})" if details else action


def _criteria(query: PatternQuery, teams: dict[int, str], players: dict[int, MatchPlayer]) -> str:
    steps = " → ".join(_step_label(step, players) for step in query.steps)
    parts = [teams.get(query.team_id, "Either team"), steps]
    if all(step.zone is None for step in query.steps):
        parts.append(ZONE_LABELS[None])
    timing = "No time limit"
    if query.max_duration_ms is not None:
        seconds, milliseconds = divmod(query.max_duration_ms, 1000)
        duration = f"{seconds}.{milliseconds:03d}".rstrip("0").rstrip(".")
        timing = f"Within {duration} s between event starts"
    parts.append(timing)
    return " · ".join(parts)


def _prefill_conditions(query: PatternQuery) -> None:
    """Called only on a new validated proposal, before the editor widgets exist in this run."""
    state = st.session_state
    state["nl_step_count"] = len(query.steps)
    state["nl_team_id"] = query.team_id
    state["nl_use_time_limit"] = query.max_duration_ms is not None
    state["nl_time_limit_seconds"] = (query.max_duration_ms or 0) / 1000
    for index in range(5):
        for field in ("action", "zone", "point", "player_id", "shot_outcome"):
            state.pop(f"nl_{field}_{index}", None)
    for index, step in enumerate(query.steps):
        state[f"nl_action_{index}"] = step.action
        state[f"nl_zone_{index}"] = step.zone
        state[f"nl_point_{index}"] = step.point or "start"
        state[f"nl_player_id_{index}"] = step.player_id or ANY_PLAYER
        state[f"nl_shot_outcome_{index}"] = step.shot_outcome or ANY_OUTCOME


def _question_panel(
    workspace: SearchWorkspace | CatalogWorkspace, match_id: int, teams: dict[int, str], mode: str,
) -> PatternQuery | None:
    try:
        client = configured_client(mode)
    except InterpretationError as exc:
        _clear_interpretation()
        st.warning(str(exc))
        return None
    if mode == "mock":
        st.caption("Offline demo · Try an example or open Search options for manual filters.")
    else:
        service = "OpenRouter" if mode == "openrouter" else "OpenAI"
        st.caption(f"Search sends your question to {service} for interpretation.")
    with st.form("question_form", border=False):
        question = st.text_area("Your question", placeholder="Find a pass or carry from the right followed by a shot",
                                height=80, key="nl_question", max_chars=MAX_QUESTION_CHARS)
        submitted = st.form_submit_button("Search", key="nl_search", type="primary")

    state = st.session_state
    choice = state.pop("nl_player_pick", None)
    pending = state.get("nl_pending")
    search_question, selections = None, {}
    if submitted:
        search_question = question
    elif choice is not None and pending is not None and pending[0] == match_id:
        _, search_question, previous_selections = pending
        reference, player_id = choice
        selections = {**previous_selections, reference: player_id}
    if search_question is not None:
        _clear_interpretation()
        try:
            with st.spinner("Reading the question…", show_time=False):
                proposal = interpret_question(
                    search_question, teams, client, players=workspace.players(match_id), player_selections=selections,
                )
            if proposal.query is not None:
                _prefill_conditions(proposal.query)
                return proposal.query
            state["nl_feedback"] = proposal
            if proposal.player_options:
                state["nl_pending"] = match_id, search_question, selections
        except InterpretationError as exc:
            state["nl_error"] = str(exc)
        except RepositoryError as exc:
            state["nl_error"] = f"Unable to read players for the selected match: {exc}"
    if error := state.get("nl_error"):
        st.error(error)
    if proposal := state.get("nl_feedback"):
        if state.get("nl_pending") is not None and proposal.player_reference is not None:
            st.info(proposal.message)
            _player_choice_buttons(proposal.player_reference, proposal.player_options, teams)
        elif proposal.status == "clarify":
            st.info("Please clarify your question. " + proposal.message)
        else:
            st.warning("This request is outside the search scope. " + proposal.message)
    return None


def _shape(prefix: str) -> tuple[int, bool]:
    state = st.session_state
    count_key, limit_key = prefix + "step_count", prefix + "use_time_limit"
    state.setdefault(count_key, 3)
    state.setdefault(limit_key, True)
    on_change = _clear_search if not prefix else None
    count = st.selectbox("Number of steps", [1, 2, 3, 4, 5], key=count_key, on_change=on_change)
    limited = st.checkbox("Limit sequence duration", key=limit_key, on_change=on_change)
    return count, limited


def _condition_fields(
    teams: dict[int, str], players: dict[int, MatchPlayer], count: int, limited: bool, *, prefix: str,
) -> tuple:
    """Manual searches and optional refinements use the same filter fields."""
    state = st.session_state
    team_key = prefix + "team_id"
    options = [None, *teams]
    if team_key not in state or state[team_key] not in options:
        state[team_key] = next((team for team, name in teams.items() if name == "Argentina"), next(iter(teams)))
    team = st.selectbox("Team", options, key=team_key, format_func=lambda value: teams.get(value, "Either team"))
    player_labels = {player_id: f"{player.name} · {teams[player.team_id]}" for player_id, player in players.items()}
    label_counts = Counter(player_labels.values())
    player_labels = {
        player_id: f"{label} (#{player_id})" if label_counts[label] > 1 else label
        for player_id, label in player_labels.items()
    }
    player_options = [ANY_PLAYER, *sorted(player_labels, key=player_labels.get)]
    outcome_options = [ANY_OUTCOME, *SHOT_OUTCOMES]
    steps = []
    defaults = ("pass", "carry", "shot", "carry", "shot")
    for i in range(count):
        n = i + 1
        action_col, zone_col, point_col = st.columns([1.2, 1.3, 1])
        action_key = f"{prefix}action_{i}"
        state.setdefault(action_key, defaults[i])
        action = action_col.selectbox(f"Action {n}", list(ACTION_LABELS), format_func=ACTION_LABELS.get,
                                      key=action_key)
        zone = zone_col.selectbox(f"Zone {n}", list(ZONE_LABELS), key=f"{prefix}zone_{i}",
                                  format_func=ZONE_LABELS.get)
        point = point_col.selectbox(f"Point {n}", ["start", "end"], key=f"{prefix}point_{i}", format_func=str.title,
                                    help="Applied only when a zone is selected.")
        player_col, outcome_col = st.columns([2, 1.5])
        player_key, outcome_key = f"{prefix}player_id_{i}", f"{prefix}shot_outcome_{i}"
        if state.get(player_key) not in player_options:
            state[player_key] = ANY_PLAYER
        if state.get(outcome_key) not in outcome_options:
            state[outcome_key] = ANY_OUTCOME
        player_id = player_col.selectbox(f"Player {n}", player_options, key=player_key,
                                         format_func=lambda value: player_labels.get(value, "Any player"))
        outcome = outcome_col.selectbox(
            f"Shot outcome {n}", outcome_options, key=outcome_key,
            format_func=lambda value: SHOT_OUTCOME_LABELS.get(value, value) or "Any outcome",
            help="Choose a shot outcome for a Shot step.",
        )
        steps.append({
            "action": action, "zone": zone, "point": point if zone is not None else None,
            "player_id": player_id or None, "shot_outcome": outcome or None,
        })
    seconds = None
    if limited:
        seconds_key = prefix + "time_limit_seconds"
        state.setdefault(seconds_key, 15.0)
        seconds = st.number_input("Time limit (seconds)", min_value=0.0, step=1.0, format="%.3f",
                                  key=seconds_key, help="From the first matched event start to the last.")
    return team, steps, seconds


def _filter_form(teams: dict[int, str], players: dict[int, MatchPlayer], *, prefix: str, label: str) -> tuple | None:
    count, limited = _shape(prefix)
    with st.form(prefix + "filter_form", border=False):
        team, steps, seconds = _condition_fields(teams, players, count, limited, prefix=prefix)
        if st.form_submit_button(label, key=prefix + "submit_filters", type="secondary" if prefix else "primary"):
            return team, steps, seconds, limited
    return None


def _draft_query(team: int | None, steps: list[dict], seconds: float | None, limited: bool) -> dict:
    return {"team_id": team, "steps": steps, "max_duration_ms": _milliseconds(seconds) if limited else None,
            "same_official_possession": True}


def _select_sequence(results: tuple[SearchResult, ...], *, single_shot: bool) -> SearchResult:
    rows = []
    for number, hit in enumerate(results, start=1):
        events = [step.event for step in hit.matched_steps]
        players = dict.fromkeys(event.player_name or "Not recorded" for event in events)
        outcomes = [
            SHOT_OUTCOME_LABELS.get(event.outcome_name, event.outcome_name) or "Not recorded"
            for event in events if event.type_name == "Shot"
        ]
        rows.append({
            "Shot" if single_shot else "Sequence": number,
            "Match time": _match_time(hit.period, events[0].timestamp.milliseconds),
            "Players": ", ".join(players),
            "Shot outcome": " → ".join(outcomes) or "No shot",
            "Team": events[0].team_name,
            "Actions": " → ".join(event.type_name for event in events),
        })

    state = st.session_state
    if "sequence_results" not in state:
        selected_key = state.get("selected_result")
        # Older sessions stored the official group/team key. Restore that group
        # while new sessions retain the specific event, including rebound shots.
        index = next((i for i, hit in enumerate(results) if hit.result_key == selected_key), None)
        if index is None:
            index = next((i for i, hit in enumerate(results) if hit.key == selected_key), 0)
        state["sequence_results"] = {"selection": {"rows": [index]}}

    st.caption("Select a row to review its replay.")
    selection = st.dataframe(
        rows, key="sequence_results", hide_index=True, width="stretch",
        on_select="rerun", selection_mode="single-row-required",
        column_config={
            "Match time": st.column_config.TextColumn(help="Start of the first matched action."),
            "Players": st.column_config.TextColumn(help="Recorded players in the matched actions."),
            "Shot outcome": st.column_config.TextColumn(help="Recorded outcomes of matched shots, in order."),
        },
    ).selection
    hit = results[selection.rows[0]]
    state["selected_result"] = hit.result_key
    return hit


def _search_summary(active: WorkspaceSearch) -> None:
    single_shot = active.query.is_single_shot
    matching = "Matching shots" if single_shot else "Matching sequences"
    result_rule = (
        "Every matching shot event is returned, including multiple shots in the same official group. "
        if single_shot else "One canonical sequence is returned per official group and target team. "
    )
    with st.expander("Search summary"):
        st.caption(
            f"Searched {active.summary.searched_match_count} match and {active.summary.searched_group_count} official groups. "
            + result_rule + "An official group does not establish uninterrupted possession."
        )
        st.dataframe([
            {"Period": _period(period), matching: count}
            for period, count in active.summary.period_counts
        ], hide_index=True, width="stretch")
        st.caption(f"{active.summary.unique_span_event_count} distinct source events occur in the returned spans. Counts cover this submitted query only.")


def _footer(workspace: SearchWorkspace | CatalogWorkspace) -> None:
    source_commit = workspace.source_commit if isinstance(workspace, CatalogWorkspace) else workspace.dataset.version.source_commit
    st.html(f'''<footer class="workspace-footer"><span>Event-based 2D replay · Not continuous tracking data</span><span>Data from <a href="https://github.com/hudl/open-data" target="_blank" rel="noopener noreferrer">StatsBomb Open Data ↗</a> &nbsp;·&nbsp; Source version {escape(source_commit[:12])}</span></footer>''')


st.set_page_config(page_title="Touchline · Sequence Search", page_icon="⚽", layout="wide")
st.html(f"<style>{(ROOT / 'src/football_sequence_search/assets/workspace.css').read_text(encoding='utf-8')}</style>")
st.html('''<header class="workspace-header"><div class="workspace-title"><span class="workspace-brand">Touchline</span><h1>Search match sequences</h1></div></header>''')

explicit_database = os.environ.get("FOOTBALL_DATABASE")
catalog_directory = Path(os.environ.get("FOOTBALL_CATALOG_DIR", str(ROOT / "data/processed/catalog"))).expanduser().resolve()
catalog_mode = explicit_database is None and ("FOOTBALL_CATALOG_DIR" in os.environ or catalog_directory.is_dir())
try:
    if catalog_mode:
        catalog_path = Path(os.environ.get("FOOTBALL_CATALOG_PATH", str(ROOT / "data/match_catalog.json"))).expanduser().resolve()
        if not catalog_directory.is_dir():
            raise RepositoryError(f"catalog directory does not exist: {catalog_directory}")
        paths = (catalog_path, *sorted(catalog_directory.glob("*.sqlite")))
        identities = tuple(_file_identity(path) for path in paths)
        workspace = _catalog_workspace(str(catalog_path), str(catalog_directory), identities,
                                       (id(CatalogWorkspace), id(PitchPoint)))
        snapshot = ("catalog", identities)
    else:
        database = Path(explicit_database or ROOT / "data/processed/dev.sqlite").expanduser().resolve()
        identity = _file_identity(database)[1:]
        # Streamlit retains resource entries when it unloads watched modules.
        workspace = _workspace(str(database), identity, (id(SearchWorkspace), id(PitchPoint)))
        snapshot = ("database", str(database), identity)
except (OSError, RepositoryError, ValueError) as exc:
    _reset_query_scope()
    st.error(f"Unable to load the match dataset: {exc}")
    if catalog_mode:
        st.code("uv run python scripts/build_match_catalog.py")
    else:
        st.code("uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json\n"
                "uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite")
    st.stop()

if st.session_state.get("dataset_snapshot") != snapshot:
    _reset_query_scope()
    st.session_state["dataset_snapshot"] = snapshot
mode = os.environ.get("FOOTBALL_AI_MODE", "mock").strip().lower()
parsed, draft = None, None
players: dict[int, MatchPlayer] = {}
with st.container(border=True, key="search_panel"):
    if catalog_mode:
        match_search_slot = st.container()
        match_id = _browse_catalog_match(workspace)
        with match_search_slot:
            render_match_search(workspace, match_id, on_select=lambda selected: _select_catalog_match(workspace, selected))
    else:
        match_id = _match_selectbox(workspace, [match.match_id for match in workspace.matches], "Match")
    teams = workspace.teams(match_id)
    input_slot = st.container()
    example_slot = st.container()
    with st.expander("Search options"):
        entry = st.radio("Query input", ["Natural language", "Manual"], horizontal=True,
                         key="query_mode", on_change=_reset_query_scope)
        if entry == "Manual":
            st.caption("Zones use the acting team's attacking view. Pass includes incomplete passes.")
    with input_slot:
        if entry == "Manual":
            try:
                players = workspace.players(match_id)
            except RepositoryError as exc:
                st.error(f"Unable to read players for the selected match: {exc}")
            else:
                draft = _filter_form(teams, players, prefix="", label="Search sequences")
        else:
            parsed = _question_panel(workspace, match_id, teams, mode)
    if entry == "Natural language":
        team_names = tuple(teams.values())
        suggestions = suggested_examples(team_names)
        with example_slot:
            st.caption("Try a question · Select one to edit or search.")
            with st.container(key="question_examples"):
                columns = st.columns(len(suggestions), gap="small")
                for index, question in enumerate(suggestions):
                    columns[index].button(question, key=f"nl_suggestion_{index}", width="stretch",
                                          on_click=_select_example, args=(question,))
            if mode == "mock":
                with st.expander("More offline examples"):
                    extra_questions = [q for q in offline_examples(team_names) if q not in suggestions]
                    st.selectbox("Example question", extra_questions, index=None,
                                 placeholder="Choose an example", key="nl_example", on_change=_select_example)

match = workspace.match(match_id)
active = st.session_state.get("active_search")
if entry == "Natural language" and (parsed is not None or active is not None):
    with st.expander("Adjust filters"):
        try:
            players = workspace.players(match_id)
        except RepositoryError as exc:
            st.error(f"Unable to read players for the selected match: {exc}")
        else:
            draft = _filter_form(teams, players, prefix="nl_", label="Apply filters")

search_error = None
try:
    if parsed is not None or draft is not None:
        _clear_search()
        raw_query = parsed.to_dict() if parsed is not None else _draft_query(*draft)
        st.session_state["active_search"] = workspace.search(match_id, raw_query)
    elif active is not None and active.match is not match:
        # A restored session can hold results from the previous in-memory snapshot.
        if active.match.match_id == match_id:
            st.session_state["active_search"] = workspace.search(match_id, active.query.to_dict())
            st.session_state.pop("sequence_results", None)
        else:
            _clear_search()
except QueryValidationError as exc:
    _clear_search()
    search_error = f"Please review the query: {exc}"
except RepositoryError as exc:
    _clear_search()
    search_error = f"Unable to search the selected match: {exc}"

active = st.session_state.get("active_search")
if active is None:
    if search_error:
        st.error(search_error)
    _footer(workspace)
    st.stop()

count = active.summary.result_count
single_shot = active.query.is_single_shot
result_name = "shot" if single_shot else "sequence"
if count != 1:
    result_name += "s"
st.subheader(f"{count} matching {result_name}")
st.caption("Applied filters · " + _criteria(active.query, teams, players))
if not active.response.results:
    st.info("No matching shots. Try changing the team, player, outcome or zone." if single_shot else
            "No matching sequences. Try fewer steps, another zone, or a longer time limit, then search again.")
    _search_summary(active)
    with st.expander("Submitted query"):
        st.json({"match_id": match_id, "query": active.query.to_dict()})
    _footer(workspace)
    st.stop()

hit = _select_sequence(active.response.results, single_shot=single_shot)
try:
    timeline = build_replay(hit).to_dict()
    diagram = prepare_pitch(hit)
except (ReplayError, PitchError) as exc:
    st.error(f"Unable to display this sequence: {exc}")
    _footer(workspace)
    st.stop()

render_replay(timeline, key=f"event-replay-{timeline['timeline_id']}")
_search_summary(active)

with st.expander("Evidence and exports"):
    html_export, json_export = st.columns(2)
    evidence = {"match_id": match_id, "query": active.query.to_dict(), "summary": active.summary.to_dict(), "result": hit.to_dict(), "replay": timeline, "diagram": diagram.to_dict()}
    export_id = f"{hit.match.match_id}-{hit.period}-{hit.possession}-{hit.target_team_id}"
    if single_shot:
        export_id += f"-{hit.matched_indices[0]}"
    html_export.download_button("Export replay HTML", replay_html(timeline), file_name=f"replay-{export_id}.html", mime="text/html", on_click="ignore", width="stretch")
    json_export.download_button("Download evidence JSON", json.dumps(evidence, ensure_ascii=False, indent=2), file_name=f"evidence-{export_id}.json", mime="application/json", on_click="ignore", width="stretch")

    matched_tab, events_tab, query_tab, raw_tab = st.tabs(["Matched steps", "All source events", "Search query", "Full evidence JSON"])
    with matched_tab:
        st.dataframe([
            {"Step": step.step_number, "Condition": _step_label(step.condition, players),
             "Event": step.event.index, "Action": step.event.type_name, "Player": step.event.player_name or "Not recorded",
             "Source time": step.event.timestamp.raw, "Start": _location(step.event.start_location), "End": _location(step.event.end_location),
             "Outcome": step.event.outcome_name or "Not explicitly recorded", "Why matched": "; ".join(step.reasons), "Source event ID": step.event.raw_event_id}
            for step in hit.matched_steps
        ], hide_index=True, width="stretch")
    with events_tab:
        matched = {step.event.index: step.step_number for step in hit.matched_steps}
        st.dataframe([
            {"Event": event.index, "Matched step": f"Step {matched[event.index]}" if event.index in matched else "—",
             "Source time": event.timestamp.raw, "Team": event.team_name, "Player": event.player_name or "Not recorded",
             "Action": event.type_name, "Outcome": event.outcome_name or "Not explicitly recorded", "Start": _location(event.start_location),
             "End": _location(event.end_location), "Source event ID": event.raw_event_id}
            for event in hit.span_events
        ], hide_index=True, width="stretch")
    with query_tab:
        st.json({"match_id": active.match.match_id, "query": active.query.to_dict()})
    with raw_tab:
        st.json({"match_id": active.match.match_id, "query": active.query.to_dict(), "result": hit.to_dict()})

    if st.checkbox("Show static pitch diagram", key="show_static"):
        try:
            png = _static_png(timeline["timeline_id"], hit)
            st.image(png, caption="Arrows join the recorded start and end of each action.", width="stretch")
            st.download_button("Download static PNG", png, file_name=f"pitch-{export_id}.png", mime="image/png", on_click="ignore")
        except (OSError, PitchError, ValueError) as exc:
            st.error(f"Unable to draw the static diagram: {exc}")
_footer(workspace)

"""Manual, match-scoped sequence search and evidence review."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path

import streamlit as st

from football_sequence_search.domain import Match, PitchPoint
from football_sequence_search.pitch import PitchError, draw_pitch, prepare_pitch
from football_sequence_search.query import QueryValidationError
from football_sequence_search.replay import ReplayError, build_replay
from football_sequence_search.replay_component import render_replay, replay_html
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.results import SearchResult
from football_sequence_search.workspace import SearchWorkspace, WorkspaceSearch


ROOT = Path(__file__).resolve().parent
ACTION_LABELS = {"pass": "Pass", "carry": "Carry", "shot": "Shot", "pass_or_carry": "Pass or carry"}
ZONE_LABELS = {None: "Any location", "left_channel": "Left channel", "center_channel": "Center channel", "right_channel": "Right channel"}
PERIOD_NAMES = {1: "First half", 2: "Second half", 3: "Extra time, first half", 4: "Extra time, second half"}
TEAM_CODES = {"Argentina": "ARG", "Poland": "POL", "France": "FRA", "Morocco": "MAR", "Croatia": "CRO", "Netherlands": "NED", "Australia": "AUS", "Mexico": "MEX", "Saudi Arabia": "KSA"}


def _clear_search() -> None:
    """Discard result-dependent state before rebuilding any result widgets."""
    st.session_state["active_search"] = None
    st.session_state.pop("selected_result", None)
    st.session_state.pop("show_static", None)


@st.cache_resource
def _workspace(path: str, identity: tuple[int, int, int]) -> SearchWorkspace:
    """Atomic database rebuilds change identity and create a new snapshot."""
    return SearchWorkspace(load_dataset(Path(path)))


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


def _clock(milliseconds: int) -> str:
    seconds = milliseconds // 1000
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _location(point: PitchPoint | None) -> str:
    if point is None:
        return "Not recorded"
    values = f"{point.x:g}, {point.y:g}"
    if point.height is not None:
        values += f", {point.height:g}"
    return f"({values})" + (" [outside pitch]" if not point.in_pitch else "")


def _match_summary(match: Match, active: WorkspaceSearch | None) -> None:
    summary = active.summary if active is not None else None
    counts = (
        (str(summary.result_count) if summary else "—", "Matching sequences"),
        (str(summary.searched_group_count) if summary else "—", "Groups searched"),
        ("1", "Match in scope"),
    )
    stats = "".join(f'<div class="match-stat"><strong>{escape(value)}</strong><span>{label}</span></div>' for value, label in counts)
    st.html(f'''<section class="match-summary" aria-label="Current match summary"><div><div class="match-title"><span class="team-code">{escape(TEAM_CODES.get(match.home_team_name, 'HOME'))}</span>{escape(match.home_team_name)}<span class="versus">vs</span>{escape(match.away_team_name)}<span class="team-code away">{escape(TEAM_CODES.get(match.away_team_name, 'AWAY'))}</span></div><div class="match-detail">{match.match_date.isoformat()} &nbsp;·&nbsp; {escape(match.stage_name)} &nbsp;·&nbsp; Match {match.match_id}</div></div><div class="match-stats">{stats}</div></section>''')


def _criteria(active: WorkspaceSearch, teams: dict[int, str]) -> str:
    steps = []
    for step in active.query.steps:
        text = ACTION_LABELS[step.action]
        if step.zone is not None:
            text += f" ({step.point}: {ZONE_LABELS[step.zone].lower()})"
        steps.append(text)
    limit = active.query.max_duration_ms
    timing = "No time limit" if limit is None else f"Within {limit / 1000:g} s between event starts"
    return f"{teams.get(active.query.team_id, 'Either team')} · {' → '.join(steps)} · {timing}"


def _search_summary(active: WorkspaceSearch) -> None:
    with st.expander("Search summary and all results"):
        st.caption(
            f"Searched {active.summary.searched_match_count} match and {active.summary.searched_group_count} official groups. "
            "One canonical sequence is returned per official group and target team. "
            "An official group does not establish uninterrupted possession."
        )
        st.dataframe([
            {"Period": _period(period), "Matching sequences": count}
            for period, count in active.summary.period_counts
        ], hide_index=True, width="stretch")
        if active.response.results:
            rows = []
            for number, hit in enumerate(active.response.results, start=1):
                duration = hit.to_dict()["duration_ms"]
                rows.append({"Sequence": number, "Match": f"{hit.match.home_team_name} vs {hit.match.away_team_name}",
                 "Period": _period(hit.period), "Start": _clock(hit.matched_steps[0].event.timestamp.milliseconds),
                 "Team": hit.matched_steps[0].event.team_name,
                 "Actions": " → ".join(step.event.type_name for step in hit.matched_steps),
                 "Source span (s)": duration / 1000 if duration is not None else None,
                 "Official group": hit.possession, "Event indices": ", ".join(map(str, hit.matched_indices))})
            st.dataframe(rows, hide_index=True, width="stretch")
        st.caption(f"{active.summary.unique_span_event_count} distinct source events occur in the returned spans. Counts cover this submitted query only.")


def _footer(workspace: SearchWorkspace) -> None:
    st.html(f'''<footer class="workspace-footer"><span>Event-based 2D replay · Not continuous tracking data</span><span>Data from <a href="https://github.com/hudl/open-data" target="_blank" rel="noopener noreferrer">StatsBomb Open Data ↗</a> &nbsp;·&nbsp; Source version {escape(workspace.dataset.version.source_commit[:12])}</span></footer>''')


st.set_page_config(page_title="Touchline · Sequence Search", page_icon="⚽", layout="wide", initial_sidebar_state="auto")
st.html(f"<style>{(ROOT / 'src/football_sequence_search/assets/workspace.css').read_text(encoding='utf-8')}</style>")
with st.sidebar:
    st.html('''<div class="brand"><div class="brand-mark" aria-hidden="true"></div><div><div class="brand-name">TOUCHLINE</div><div class="brand-sub">MATCH ANALYSIS STUDIO</div></div></div>''')

st.html('''<header class="workspace-header"><div class="workspace-title"><h1>Sequence search</h1><p>Find the pattern. Follow the play.</p></div><div class="workspace-context"><span class="data-status"><i class="status-dot"></i>Recorded match data</span><span class="collection-tag">FIFA WORLD CUP 2022</span></div></header>''')

database = Path(os.environ.get("FOOTBALL_DATABASE", str(ROOT / "data/processed/dev.sqlite"))).expanduser().resolve()
try:
    stat = database.stat()
    identity = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    workspace = _workspace(str(database), identity)
except (OSError, RepositoryError, ValueError) as exc:
    _clear_search()
    st.error(f"Unable to load the match dataset: {exc}")
    st.code("uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json\n"
            "uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite")
    st.stop()

snapshot = (str(database), identity)
if st.session_state.get("dataset_snapshot") != snapshot:
    _clear_search()
    st.session_state["dataset_snapshot"] = snapshot
match_ids = [match.match_id for match in workspace.matches]
if st.session_state.get("match_id") not in match_ids:
    st.session_state["match_id"] = match_ids[0]
    _clear_search()

with st.sidebar:
    st.html('<div class="library-label"><span>QUERY BUILDER</span><span>MANUAL</span></div>')
    match_id = st.selectbox(
        "Match", match_ids, key="match_id", on_change=_clear_search,
        format_func=lambda value: f"{workspace.match(value).home_team_name} vs {workspace.match(value).away_team_name} · {workspace.match(value).match_date:%d %b %Y}",
    )
    step_count = st.selectbox("Number of steps", [1, 2, 3, 4, 5], index=2, key="step_count", on_change=_clear_search)
    use_time_limit = st.checkbox("Limit sequence duration", value=True, key="use_time_limit", on_change=_clear_search)
    teams = workspace.teams(match_id)
    team_options = [None, *teams]
    if "team_id" not in st.session_state or st.session_state["team_id"] not in team_options:
        st.session_state["team_id"] = next((team for team, name in teams.items() if name == "Argentina"), next(iter(teams)))
    with st.form("search_form"):
        team_id = st.selectbox("Team", team_options, key="team_id", format_func=lambda value: teams.get(value, "Either team"))
        draft_steps = []
        defaults = ("pass", "carry", "shot", "carry", "shot")
        for index in range(step_count):
            with st.expander(f"Step {index + 1}", expanded=index == 0):
                action = st.selectbox(f"Action {index + 1}", list(ACTION_LABELS), index=list(ACTION_LABELS).index(defaults[index]), format_func=ACTION_LABELS.get, key=f"action_{index}")
                zone_column, point_column = st.columns([1.3, 1])
                with zone_column:
                    zone = st.selectbox(f"Zone {index + 1}", list(ZONE_LABELS), format_func=ZONE_LABELS.get, key=f"zone_{index}")
                with point_column:
                    point = st.selectbox(f"Point {index + 1}", ["start", "end"], format_func=str.title, key=f"point_{index}", help="Applied only when a zone is selected.")
                draft_steps.append({"action": action, "zone": zone, "point": point if zone is not None else None})
        seconds = st.number_input("Time limit (seconds)", min_value=0.0, value=15.0, step=1.0, format="%.3f", key="time_limit_seconds") if use_time_limit else None
        st.caption("The limit measures time between the first and last matched event starts, not replay duration.")
        submitted = st.form_submit_button("Search sequences", type="primary", width="stretch")
    with st.expander("How matching works"):
        st.caption("Pass includes incomplete passes. Zones use the executing team's attacking view: left 0≤y<32, center 32≤y<48, right 48≤y≤80. All steps share an official group; intervening events, including opponents, remain visible.")
    st.html(f'''<div class="sidebar-data"><div class="sidebar-note-label">CURRENT DATASET</div><div class="data-count"><strong>{len(workspace.matches):02d}</strong><span>real matches</span></div><p>StatsBomb Open Data<br>One selected match per search</p></div>''')

search_error = None
if submitted:
    _clear_search()
    try:
        raw_query = {"team_id": team_id, "steps": draft_steps,
                     "max_duration_ms": _milliseconds(seconds) if use_time_limit else None,
                     "same_official_possession": True}
        st.session_state["active_search"] = workspace.search(match_id, raw_query)
    except QueryValidationError as exc:
        search_error = str(exc)

active = st.session_state.get("active_search")
match = workspace.match(match_id)
_match_summary(match, active)
if active is None:
    if search_error:
        st.error(f"Please review the query: {search_error}")
    st.html('''<section class="query-empty"><div class="query-kicker">YOUR MATCH. YOUR PATTERN.</div><h2>Find a sequence worth reviewing.</h2><p>Choose a match, team and ordered actions in the query panel, then select <strong>Search sequences</strong>.</p><div class="query-flow"><span>01 &nbsp; Select a match</span><i>→</i><span>02 &nbsp; Define the pattern</span><i>→</i><span>03 &nbsp; Review the evidence</span></div><p class="query-hint">You can search 1–5 steps using passes, carries and shots. On narrow screens, open the query panel with the top-left arrow.</p></section>''')
    _footer(workspace)
    st.stop()

st.caption(f"Submitted query: {_criteria(active, workspace.teams(active.match.match_id))}")
if not active.response.results:
    st.info("No matching sequences. Try fewer steps, another zone, or a longer time limit, then search again.")
    _search_summary(active)
    with st.expander("Submitted query"):
        st.json({"match_id": match_id, "query": active.query.to_dict()})
    _footer(workspace)
    st.stop()

hits = {hit.key: hit for hit in active.response.results}
positions = {key: number for number, key in enumerate(hits, start=1)}
def _result_label(key: tuple[int, int, int, int]) -> str:
    hit = hits[key]
    return f"{positions[key]:02d} · {_period(hit.period)} {_clock(hit.matched_steps[0].event.timestamp.milliseconds)} · {hit.matched_steps[0].event.team_name} · {' → '.join(step.event.type_name for step in hit.matched_steps)} · Group {hit.possession}"

selected = st.selectbox("Select a matching sequence", list(hits), format_func=_result_label, key="selected_result")
hit = hits[selected]
try:
    timeline = build_replay(hit).to_dict()
    diagram = prepare_pitch(hit)
except (ReplayError, PitchError) as exc:
    st.error(f"Unable to display this sequence: {exc}")
    _footer(workspace)
    st.stop()

render_replay(timeline, key=f"event-replay-{timeline['timeline_id']}")
_search_summary(active)

info, html_export, json_export = st.columns([5, 1.3, 1.3], vertical_alignment="center")
with info:
    st.html('<div class="evidence-heading"><h2>Sequence evidence</h2></div>')
with html_export:
    st.download_button("Export replay HTML", replay_html(timeline), file_name=f"replay-{hit.match.match_id}-{hit.period}-{hit.possession}-{hit.target_team_id}.html", mime="text/html", on_click="ignore", width="stretch")
with json_export:
    evidence = {"match_id": match_id, "query": active.query.to_dict(), "summary": active.summary.to_dict(), "result": hit.to_dict(), "replay": timeline, "diagram": diagram.to_dict()}
    st.download_button("Download evidence JSON", json.dumps(evidence, ensure_ascii=False, indent=2), file_name=f"evidence-{hit.match.match_id}-{hit.period}-{hit.possession}-{hit.target_team_id}.json", mime="application/json", on_click="ignore", width="stretch")

with st.expander("Event evidence and query details"):
    matched_tab, events_tab, query_tab, raw_tab = st.tabs(["Matched steps", "All source events", "Search query", "Full evidence JSON"])
    with matched_tab:
        st.dataframe([
            {"Step": step.step_number, "Condition": ACTION_LABELS[step.condition.action] + (f" · {step.condition.point} in {ZONE_LABELS[step.condition.zone]}" if step.condition.zone else ""),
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

show_static = st.checkbox("Show static pitch diagram", key="show_static")
if show_static:
    try:
        png = _static_png(timeline["timeline_id"], hit)
        st.image(png, caption="Recorded action endpoints only; separate events are not connected.", width="stretch")
        st.download_button("Download static PNG", png, file_name=f"pitch-{hit.match.match_id}-{hit.period}-{hit.possession}-{hit.target_team_id}.png", mime="image/png", on_click="ignore")
    except (OSError, PitchError, ValueError) as exc:
        st.error(f"Unable to draw the static diagram: {exc}")
_footer(workspace)

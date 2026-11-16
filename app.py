"""Minimal real-event replay preview; full search forms are the next UI stage."""

import json
from html import escape
from pathlib import Path

import streamlit as st

from football_sequence_search.query import QueryValidationError, validate_query
from football_sequence_search.replay import ReplayError, build_replay
from football_sequence_search.replay_component import render_replay, replay_html
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.sequence_index import SequenceIndex


ROOT = Path(__file__).resolve().parent
CASES = {
    "Five-step attack: Otamendi → Mac Allister → Álvarez": ("five_step_query.json", (3857264, 1, 61, 779)),
    "Opponent actions and incomplete passes: Argentina vs France": ("query.json", (3869685, 2, 107, 779)),
    "Single shot: Mac Allister": ("shot_query.json", (3869685, 1, 14, 779)),
}
CASE_LABELS = {
    list(CASES)[0]: "**01  Five-step attack**\nPoland vs Argentina",
    list(CASES)[1]: "**02  Opponent actions**\nArgentina vs France",
    list(CASES)[2]: "**03  Single shot**\nArgentina vs France",
}
TEAM_NAMES = {"Argentina": ("Argentina", "ARG"), "Poland": ("Poland", "POL"), "France": ("France", "FRA")}
PERIOD_NAMES = {1: "First half", 2: "Second half", 3: "Extra time, first half", 4: "Extra time, second half"}


@st.cache_resource
def _dataset(path: str, identity: tuple[int, int, int]):
    """File identity changes on rebuild; each cached index owns that snapshot."""
    data = load_dataset(Path(path))
    return data, SequenceIndex(data)


st.set_page_config(page_title="Touchline · Tactical Replay", page_icon="⚽", layout="wide", initial_sidebar_state="auto")
st.html(f"<style>{(ROOT / 'src/football_sequence_search/assets/workspace.css').read_text(encoding='utf-8')}</style>")

with st.sidebar:
    st.html('''<div class="brand"><div class="brand-mark" aria-hidden="true"></div><div><div class="brand-name">TOUCHLINE</div><div class="brand-sub">MATCH ANALYSIS STUDIO</div></div></div>''')
    st.html('<div class="library-label"><span>MATCH SEQUENCES</span><span>03</span></div>')
    choice = st.radio("Choose a match sequence", list(CASES), format_func=CASE_LABELS.get, label_visibility="collapsed", key="replay_case", width="stretch")
    st.html('''<div class="sidebar-note"><div class="sidebar-note-label">Every action, in context</div><p>Choose a sequence to follow the ball and review each recorded pass, carry and shot.</p></div>''')

st.html('''<header class="workspace-header"><div class="workspace-title"><h1>Tactical replay</h1><p>Follow the sequence. Understand the play.</p></div><div class="workspace-context"><span class="data-status"><i class="status-dot"></i>Recorded match data</span><span class="collection-tag">FIFA WORLD CUP 2022</span></div></header>''')

database = ROOT / "data/processed/dev.sqlite"
try:
    stat = database.stat()
    dataset, engine = _dataset(str(database), (stat.st_mtime_ns, stat.st_size, stat.st_ino))
    query_file, key = CASES[choice]
    raw = json.loads((ROOT / "examples" / query_file).read_text(encoding="utf-8"))
    query = validate_query(raw, dataset.available_teams)
    response = engine.search(query)
    hit = next((hit for hit in response.results if hit.key == key), None)
    if hit is None:
        st.warning("This example is not available in the current database. Rebuild it using the project's development dataset.")
        st.stop()
    timeline = build_replay(hit).to_dict()
except (OSError, UnicodeError, json.JSONDecodeError, QueryValidationError, RepositoryError, ReplayError) as exc:
    st.error(f"Unable to load replay: {exc}")
    st.code("uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json\n"
            "uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite")
    st.stop()

with st.sidebar:
    st.html(f'''<div class="sidebar-data"><div class="sidebar-note-label">CURRENT DATASET</div><div class="data-count"><strong>{len(dataset.matches):02d}</strong><span>real matches</span></div><p>StatsBomb Open Data<br>Pinned version · Traceable evidence</p></div>''')

source = timeline["source_result"]
home, home_code = TEAM_NAMES.get(source["home_team"], (source["home_team"], "HOME"))
away, away_code = TEAM_NAMES.get(source["away_team"], (source["away_team"], "AWAY"))
period = PERIOD_NAMES.get(hit.period, f"Period {hit.period}")
source_start = source["start_timestamp"][3:8]
st.html(f'''<section class="match-summary" aria-label="Current match summary"><div><div class="match-title"><span class="team-code">{escape(home_code)}</span>{escape(home)}<span class="versus">vs</span>{escape(away)}<span class="team-code away">{escape(away_code)}</span></div><div class="match-detail">{escape(source['match_date'])} &nbsp;·&nbsp; {escape(period)} {escape(source_start)} &nbsp;·&nbsp; Official group #{hit.possession} &nbsp;·&nbsp; Match {hit.match.match_id}</div></div><div class="match-stats"><div class="match-stat"><strong>{len(hit.matched_steps):02d}</strong><span>Matched actions</span></div><div class="match-stat"><strong>{len(hit.span_events):02d}</strong><span>Source events</span></div><div class="match-stat"><strong>{timeline['playback_duration_ms'] / 1000:.2f}<small>s</small></strong><span>Playback duration</span></div></div></section>''')

render_replay(timeline, key=f"event-replay-{timeline['timeline_id']}")

info, html_export, json_export = st.columns([5, 1.3, 1.3], vertical_alignment="center")
with info:
    st.html('<div class="evidence-heading" id="evidence"><h2>Sequence evidence</h2></div>')
with html_export:
    st.download_button("Export replay HTML", replay_html(timeline), file_name=f"replay-{hit.match.match_id}-{hit.period}-{hit.possession}.html", mime="text/html", on_click="ignore", width="stretch")
with json_export:
    st.download_button("Download evidence JSON", json.dumps(timeline, ensure_ascii=False, indent=2), file_name=f"replay-{hit.match.match_id}-{hit.period}-{hit.possession}.json", mime="application/json", on_click="ignore", width="stretch")

with st.expander("Event evidence and query details"):
    events_tab, query_tab, raw_tab = st.tabs(["Event details", "Search query", "Full evidence JSON"])
    with events_tab:
        matched = {step.event.index: step.step_number for step in hit.matched_steps}
        st.dataframe([
            {"Event": event.index, "Matched step": f"Step {matched[event.index]}" if event.index in matched else "—",
             "Source time": event.timestamp.raw, "Team": event.team_name, "Player": event.player_name or "—",
             "Action": event.type_name, "Outcome": event.outcome_name or "—", "Source event ID": event.raw_event_id}
            for event in hit.span_events
        ], hide_index=True, width="stretch")
    with query_tab:
        st.json(query.to_dict())
    with raw_tab:
        st.json({"query": query.to_dict(), "result": hit.to_dict()})
st.html(f'''<footer class="workspace-footer"><span>Event-based 2D replay · Not continuous tracking data</span><span>Data from <a href="https://github.com/hudl/open-data" target="_blank" rel="noopener noreferrer">StatsBomb Open Data ↗</a> &nbsp;·&nbsp; Source version {escape(dataset.version.source_commit[:12])}</span></footer>''')

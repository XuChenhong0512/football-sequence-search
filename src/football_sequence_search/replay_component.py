"""One replay renderer shared by the Streamlit preview and standalone exports."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files


def _asset(name: str) -> str:
    return files("football_sequence_search").joinpath("assets", name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _renderer():
    import streamlit as st

    return st.components.v2.component(
        "football_sequence_replay_v1",
        html=_asset("replay.html"), css=_asset("replay.css"), js=_asset("replay.js"),
        isolate_styles=True,
    )


def render_replay(timeline: dict, key: str | None = None):
    """Mount trusted player code with timeline data passed as structured data."""
    return _renderer()(
        data=timeline, key=key or f"replay-{timeline['timeline_id']}", width="stretch", height="content"
    )


def replay_html(timeline: dict) -> str:
    """Export the same self-contained renderer with no CDN or model dependency.

    User/source text is JSON data, never executable markup. Escaping '<'
    prevents an embedded '</script>' from ending the JSON script element.
    The JavaScript renderer inserts names/notices with textContent only.
    """
    payload = json.dumps(timeline, ensure_ascii=True, allow_nan=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>Football event replay</title><style>"
        "body{margin:0;padding:24px;background:#090f1b;color:#edf4ff;font-family:system-ui,sans-serif}"
        "#app{max-width:1200px;margin:0 auto}"
        "#app [data-replay-root]{--pitch-height:clamp(280px,calc(100vh - 240px),440px)}"
        "@media(max-width:600px){body{padding:8px}}\n"
        + _asset("replay.css")
        + "</style></head><body><main id=\"app\">"
        + _asset("replay.html")
        + "</main><script id=\"football-replay-data\" type=\"application/json\">"
        + payload
        + "</script><script type=\"module\">\n"
        + _asset("replay.js")
        + "\nconst cleanup = mountReplay({data: JSON.parse(document.getElementById('football-replay-data').textContent),"
        "parentElement: document.getElementById('app')});\n"
        "window.addEventListener('pagehide', cleanup, {once:true});\n"
        "</script></body></html>\n"
    )

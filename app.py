"""Minimal real-event replay preview; full search forms are the next UI stage."""

import json
from pathlib import Path

import streamlit as st

from football_sequence_search.query import QueryValidationError, validate_query
from football_sequence_search.replay import ReplayError, build_replay
from football_sequence_search.replay_component import render_replay
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.sequence_index import SequenceIndex


ROOT = Path(__file__).resolve().parent
CASES = {
    "五步推进：Otamendi → Mac Allister → Álvarez": ("five_step_query.json", (3857264, 1, 61, 779)),
    "对方动作与失败传球：阿根廷对法国": ("query.json", (3869685, 2, 107, 779)),
    "单次射门：Mac Allister": ("shot_query.json", (3869685, 1, 14, 779)),
}


@st.cache_resource
def _dataset(path: str, identity: tuple[int, int, int]):
    """File identity changes on rebuild; each cached index owns that snapshot."""
    data = load_dataset(Path(path))
    return data, SequenceIndex(data)


st.set_page_config(page_title="Football Event Replay", page_icon="⚽", layout="wide")
st.title("足球事件回放")
st.caption("真实比赛事件驱动的二维示意回放 · 播放、暂停、拖动和倍速 · 不是连续追踪数据")

choice = st.selectbox("选择真实比赛示例", list(CASES))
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
        st.warning("当前数据库中没有这个示例。请使用项目提供的开发集重建数据库。")
        st.stop()
    timeline = build_replay(hit).to_dict()
except (OSError, UnicodeError, json.JSONDecodeError, QueryValidationError, RepositoryError, ReplayError) as exc:
    st.error(f"无法加载回放：{exc}")
    st.code("uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json\n"
            "uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite")
    st.stop()

render_replay(timeline, key=f"event-replay-{timeline['timeline_id']}")

with st.expander("查看当前检索条件和完整事件证据"):
    st.json({"query": query.to_dict(), "result": hit.to_dict()})
st.download_button(
    "下载回放时间线与证据 JSON", json.dumps(timeline, ensure_ascii=False, indent=2),
    file_name=f"replay-{hit.match.match_id}-{hit.period}-{hit.possession}.json", mime="application/json",
)
st.caption(
    f"数据集：{len(dataset.matches)} 场比赛 · StatsBomb Open Data · "
    f"源版本 {dataset.version.source_commit[:12]} · 匹配事件 {list(hit.matched_indices)}"
)

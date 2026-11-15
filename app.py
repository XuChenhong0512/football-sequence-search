"""Streamlit entry point until the search UI is implemented."""

import streamlit as st


st.set_page_config(page_title="Football Sequence Search", page_icon="⚽")
st.title("Football Sequence Search and Review")
st.info("Command-line search with match-event evidence is ready. Interactive browsing and pitch diagrams are planned.")
st.markdown(
    "The planned workflow is: validated query → event sequence search → "
    "source evidence → static 2D pitch diagram."
)
st.caption(
    "Pitch bands use each event team's attacking perspective: left is y < 32, "
    "center is 32 ≤ y < 48, and right is y ≥ 48. Source: StatsBomb Open Data."
)

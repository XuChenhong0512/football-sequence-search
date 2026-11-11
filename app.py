"""Streamlit entry point for the setup stage."""

import streamlit as st


st.set_page_config(page_title="Football Sequence Search", page_icon="⚽")
st.title("Football Sequence Search and Review")
st.info("Project setup is complete. Match data and search are not implemented yet.")
st.markdown(
    "The planned workflow is: validated query → event sequence search → "
    "source evidence → static 2D pitch diagram."
)
st.caption("Planned data source: StatsBomb Open Data")

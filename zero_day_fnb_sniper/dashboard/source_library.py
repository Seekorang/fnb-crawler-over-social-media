"""PAGE 6 — SOURCE LIBRARY & SYSTEM AUDIT LOGS view."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.dashboard.data_loader import load_logs_df, load_sources_df
from zero_day_fnb_sniper.database.models import ProcessingLog, SearchHistory


def render_source_library_page(session: Session, include_demo: bool) -> None:
    st.header("Page 6 — Source Library & Audit Telemetry")
    st.caption(
        "Complete provenance of public URLs, publication vs discovery dates, "
        "source credibility scores, robots/ad gating, and API cost monitoring."
    )

    src_df = load_sources_df(session, include_demo=include_demo)
    if src_df.empty:
        st.info("No indexed web sources available yet.")
    else:
        c1, c2 = st.columns(2)
        cats = sorted(src_df["source_category"].unique().tolist())
        chosen_cats = c1.multiselect("Filter by Source Category", cats, default=cats, key="p6_cat_filter")
        statuses = sorted(src_df["extraction_status"].unique().tolist())
        chosen_status = c2.multiselect("Filter by Extraction Status", statuses, default=statuses, key="p6_status_filter")

        filtered = src_df[
            src_df["source_category"].isin(chosen_cats)
            & src_df["extraction_status"].isin(chosen_status)
        ]

        st.dataframe(
            filtered,
            use_container_width=True,
            hide_index=True,
            column_config={
                "url": st.column_config.LinkColumn("Original Source URL"),
                "credibility_score": st.column_config.NumberColumn("Credibility", format="%.2f"),
            },
            key="p6_sources_table",
        )

    st.divider()
    st.subheader("API Cost & Pipeline Execution Telemetry")
    llm_cost = float(session.scalar(select(func.sum(ProcessingLog.estimated_cost_usd))) or 0.0)
    search_cost = float(session.scalar(select(func.sum(SearchHistory.estimated_cost_usd))) or 0.0)
    total_tokens = int(
        session.scalar(select(func.sum(ProcessingLog.prompt_tokens + ProcessingLog.completion_tokens))) or 0
    )

    m1, m2, m3 = st.columns(3)
    m1.metric("Cumulative LLM Cost", f"${llm_cost:.4f}")
    m2.metric("Cumulative Search Cost", f"${search_cost:.4f}")
    m3.metric("Total LLM Tokens Tracked", f"{total_tokens:,}")

    logs_df = load_logs_df(session, limit=50)
    if not logs_df.empty:
        st.dataframe(logs_df, use_container_width=True, hide_index=True, key="p6_logs_table")

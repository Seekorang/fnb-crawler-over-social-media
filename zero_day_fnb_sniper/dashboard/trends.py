"""PAGE 2 — TREND INTELLIGENCE view."""

from __future__ import annotations

import json

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.dashboard.charts import build_trend_timeline_chart
from zero_day_fnb_sniper.database.models import TrendMetric


def render_trends_page(session: Session, df: pd.DataFrame) -> None:
    st.header("Page 2 — Trend & Diffusion Intelligence")
    st.caption(
        "Distinguishes measured source & geographic observations from AI-estimated commercial adoption signals. "
        "Search result counts are never treated as consumer demand."
    )

    if df.empty:
        st.info("No trend records available under active filters.")
        return

    st.plotly_chart(
        build_trend_timeline_chart(df),
        use_container_width=True,
        key="p2_trend_timeline",
    )

    c1, c2 = st.columns(2)
    with c1:
        country_agg = (
            df.groupby("country_of_origin", as_index=False)
            .agg(discoveries=("id", "count"), avg_trend=("trend_score", "mean"))
            .sort_values("discoveries", ascending=False)
        )
        fig_c = px.bar(
            country_agg,
            x="country_of_origin",
            y="discoveries",
            color="avg_trend",
            color_continuous_scale="Teal",
            title="Mention & Discovery Count by Country",
            template="plotly_dark",
        )
        st.plotly_chart(fig_c, use_container_width=True, key="p2_country_bar")

    with c2:
        stage_counts = df["emerging_vs_established"].value_counts().reset_index()
        stage_counts.columns = ["Maturity Stage", "Count"]
        fig_s = px.pie(
            stage_counts,
            names="Maturity Stage",
            values="Count",
            hole=0.45,
            title="Emerging vs Established Maturity Mix",
            template="plotly_dark",
        )
        st.plotly_chart(fig_s, use_container_width=True, key="p2_stage_pie")

    st.subheader("Measured vs AI-Estimated Trend Ledger")
    ids = df["id"].tolist()
    metrics = list(
        session.scalars(
            select(TrendMetric).where(TrendMetric.discovery_id.in_(ids)).order_by(TrendMetric.recorded_at.desc())
        ).all()
    )
    name_map = dict(zip(df["id"], df["product_name"]))
    rows = []
    for m in metrics:
        rows.append(
            {
                "Product": name_map.get(m.discovery_id, str(m.discovery_id)),
                "Trend Score": m.trend_score,
                "Maturity": m.emerging_vs_established,
                "Measured Independent Sources": m.independent_source_count,
                "Measured 24h Mentions": m.mentions_24h,
                "Measured Countries": ", ".join(json.loads(m.countries_detected_json or "[]")),
                "Verified Engagement": m.verified_engagement_json or "Unavailable",
                "Measured vs AI Summary": m.measured_vs_estimated_summary,
            }
        )
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True, key="p2_trend_table")

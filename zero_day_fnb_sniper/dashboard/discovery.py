"""PAGE 1 — GLOBAL DISCOVERY, POPULARITY LEADERBOARD & CUSTOMER REVIEW RATINGS view."""

from __future__ import annotations

import json
from datetime import timedelta

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.dashboard.charts import (
    build_category_distribution_chart,
    build_country_origin_chart,
)
from zero_day_fnb_sniper.database.models import PopularityReview, utc_now


def render_discovery_page(session: Session, df: pd.DataFrame) -> None:
    st.header("Page 1 — Global Food Discovery, Popularity Ranking & Customer Enjoyment")
    st.caption(
        "Crawling multi-sumber seluruh internet publik (Exa, DuckDuckGo Web+News, Google News RSS, Reddit Communities) "
        "dilengkapi Ranking Popularitas, Rating Kenikmatan Customer, Resep Terdekat, dan Kemiripan Resep Indonesia (90–95%)."
    )

    if df.empty:
        st.info(
            "Belum ada data yang cocok dengan filter aktif. Gunakan fitur 'Deep Crawl Satu Internet' di sidebar "
            "atau klik 'Load [DEMO] Data' untuk melihat tampilan lengkap dashboard."
        )
        return

    now = utc_now()
    cutoff_24h = now - timedelta(hours=24)
    new_24h = int((pd.to_datetime(df["discovered_at"]) >= cutoff_24h).sum())
    high_novelty = int((df["novelty_score"] >= 7.0).sum())
    rated_rows = df["enjoyment_rating_5"].dropna()
    avg_enjoyment = f"{rated_rows.mean():.2f} / 5.0 ★" if not rated_rows.empty else "Unverified"
    countries_cnt = int(df["country_of_origin"].nunique())

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Discoveries", len(df))
    c2.metric("New (Last 24h)", new_24h)
    c3.metric("High-Novelty (>=7.0)", high_novelty)
    c4.metric("Avg Customer Rating", avg_enjoyment)
    c5.metric("Countries Represented", countries_cnt)

    # Popularity & Customer Enjoyment Leaderboard
    st.subheader("Leaderboard Ranking Popularitas & Rating Kenikmatan Customer")
    ranked_df = df.sort_values(
        by=["popularity_score", "enjoyment_score_100", "trend_score", "novelty_score"],
        ascending=[False, False, False, False],
        na_position="last",
    ).reset_index(drop=True)
    ranked_df["Rank"] = [f"#{i}" for i in range(1, len(ranked_df) + 1)]
    ranked_df["Customer Rating (★/5)"] = ranked_df["enjoyment_rating_5"].apply(
        lambda v: f"{v:.2f} ★" if pd.notna(v) else "Belum ada review"
    )
    ranked_df["Kemiripan Resep ID"] = ranked_df["indonesian_similarity_pct"].apply(
        lambda v: f"{v:.1f}%" if pd.notna(v) else "N/A"
    )

    lb_cols = [
        "Rank",
        "data_badge",
        "product_name",
        "country_of_origin",
        "popularity_score",
        "Customer Rating (★/5)",
        "review_count_observed",
        "rating_basis",
        "closest_recipe_title",
        "Kemiripan Resep ID",
        "original_source_url",
    ]
    st.dataframe(
        ranked_df[lb_cols],
        use_container_width=True,
        hide_index=True,
        column_config={
            "popularity_score": st.column_config.NumberColumn("Popularitas (0-100)", format="%.1f"),
            "review_count_observed": st.column_config.NumberColumn("Jml Sinyal Review"),
            "closest_recipe_title": st.column_config.TextColumn("Resep Terdekat"),
            "original_source_url": st.column_config.LinkColumn("Source URL"),
        },
        key="p1_leaderboard_table",
    )

    col_left, col_right = st.columns(2)
    with col_left:
        plot_pop = ranked_df.copy()
        plot_pop["enjoyment_plot"] = plot_pop["enjoyment_score_100"].fillna(50.0)
        plot_pop["size_plot"] = plot_pop["novelty_score"].clip(lower=2.0) * 4.0
        fig_pop = px.scatter(
            plot_pop,
            x="popularity_score",
            y="enjoyment_plot",
            size="size_plot",
            color="food_category",
            hover_name="product_name",
            hover_data=["country_of_origin", "Customer Rating (★/5)", "rating_basis"],
            title="Peta Popularitas (0–100) vs Tingkat Kenikmatan Customer (0–100)",
            labels={"popularity_score": "Skor Popularitas (0-100)", "enjoyment_plot": "Skor Kenikmatan Customer (0-100)"},
            template="plotly_dark",
            range_x=[0, 105],
            range_y=[0, 105],
        )
        st.plotly_chart(fig_pop, use_container_width=True, key="p1_pop_enjoy_chart")
    with col_right:
        st.plotly_chart(
            build_category_distribution_chart(df),
            use_container_width=True,
            key="p1_category_chart",
        )

    st.plotly_chart(
        build_country_origin_chart(df),
        use_container_width=True,
        key="p1_country_chart",
    )

    # Customer Reviews & Highlights Inspector
    st.subheader("Ulasan Kenikmatan Customer, Resep Terdekat & Detail Produk")
    rev_map = {
        r.discovery_id: r
        for r in session.scalars(
            select(PopularityReview).where(PopularityReview.discovery_id.in_(ranked_df["id"].tolist()))
        ).all()
    }

    for _, row in ranked_df.head(8).iterrows():
        rev = rev_map.get(int(row["id"]))
        badge = "[DEMO] " if row["is_demo"] else ""
        header = (
            f"{row['Rank']} | {badge}{row['product_name']} ({row['country_of_origin']}) — "
            f"Popularitas {row['popularity_score']:.1f}/100 | Rating {row['Customer Rating (★/5)']}"
        )
        with st.expander(header):
            st.markdown(f"**Nama Asli:** {row['original_name']} | **Kategori:** {row['food_category']}")
            st.markdown(f"**Deskripsi:** {row['description']}")
            st.markdown(
                f"**BASE:** {row['base_component']} | **FLAVOR:** {row['flavor_summary']} | "
                f"**TEXTURE:** {row['texture_summary']} | **TECHNIQUE:** {row['technique_summary']}"
            )
            closest_link = (
                f"[{row['closest_recipe_title']}]({row['closest_recipe_url']})"
                if row["closest_recipe_url"]
                else row["closest_recipe_title"]
            )
            st.markdown(
                f"**Resep Terdekat:** {closest_link} "
                f"(Kecocokan referensi: `{row['closest_recipe_match_pct']:.1f}%` | "
                f"Benchmark kuliner: `{row['closest_culinary_archetype'] or 'N/A'}` | "
                f"Kemiripan Resep Adjusted Indonesia: `{row['Kemiripan Resep ID']}`)"
            )

            if rev:
                pos = json.loads(rev.positive_highlights_json or "[]")
                neg = json.loads(rev.negative_complaints_json or "[]")
                snips = json.loads(rev.review_snippets_json or "[]")
                rc1, rc2 = st.columns(2)
                with rc1:
                    st.markdown("**Poin Kenikmatan yang Dipuji Customer:**")
                    for p in pos or ["Belum ada highlight spesifik"]:
                        st.markdown(f"- {p}")
                with rc2:
                    st.markdown("**Catatan / Kritik Review Internet:**")
                    for n in neg or ["Tidak ada keluhan tercatat"]:
                        st.markdown(f"- {n}")
                if snips:
                    st.markdown("**Kutipan Review Terverifikasi:**")
                    for sn in snips:
                        st.caption(f"\"{sn.get('quote', '')}\" — [{sn.get('source_url', '')}]({sn.get('source_url', '')})")

            st.markdown(
                f"**Sumber Utama:** [{row['original_source_url']}]({row['original_source_url']}) | "
                f"**Basis Rating:** `{row['rating_basis']}` | **Validasi:** `{row['validation_status']}`"
            )

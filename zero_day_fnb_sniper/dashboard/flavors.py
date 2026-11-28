"""PAGE 3 — FLAVOR INTELLIGENCE & HUMAN TASTING EVALUATION view."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS
from zero_day_fnb_sniper.dashboard.charts import (
    build_flavor_balance_chart,
    build_flavor_radar_chart,
    build_ingredient_contribution_chart,
    build_sensory_intensity_chart,
    build_texture_comparison_chart,
)
from zero_day_fnb_sniper.database.models import HumanTastingResult, SensoryProfile
from zero_day_fnb_sniper.intelligence.sensory_analyzer import compare_human_vs_ai, record_human_tasting


def render_flavors_page(session: Session, df: pd.DataFrame) -> None:
    st.header("Page 3 — Flavor, Sensory & Ingredient Synergy Intelligence")
    st.info(
        "EVIDENCE NOTICE: AI sensory scores are predicted from written recipes, ingredient chemistry, and textures "
        "(AI_PREDICTED_UNTESTED). Record physical tasting trials below to compare bench results against AI predictions."
    )

    if df.empty:
        st.info("No products match the active filters.")
        return

    ids = df["id"].tolist()
    profiles = {
        sp.discovery_id: sp
        for sp in session.scalars(select(SensoryProfile).where(SensoryProfile.discovery_id.in_(ids))).all()
    }
    if not profiles:
        st.warning("No sensory profiles saved yet for the selected discoveries.")
        return

    options = [
        (int(row["id"]), f"{'[DEMO] ' if row['is_demo'] else ''}{row['product_name']}")
        for _, row in df.iterrows()
        if int(row["id"]) in profiles
    ]
    selected_id, selected_label = st.selectbox(
        "Select Product for Deep Sensory Analysis",
        options=options,
        format_func=lambda x: x[1],
        key="p3_product_select",
    )

    sp = profiles[selected_id]
    dims = json.loads(sp.dimensions_json or "{}")
    row_meta = df[df["id"] == selected_id].iloc[0]

    latest_human = session.scalar(
        select(HumanTastingResult)
        .where(HumanTastingResult.discovery_id == selected_id)
        .order_by(HumanTastingResult.tested_at.desc())
    )
    human_scores = json.loads(latest_human.dimensions_scores_json) if latest_human else None

    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(
            build_flavor_radar_chart(dims, selected_label, human_scores=human_scores),
            use_container_width=True,
            key="p3_radar_chart",
        )
    with c2:
        st.plotly_chart(
            build_sensory_intensity_chart(dims, selected_label),
            use_container_width=True,
            key="p3_intensity_chart",
        )

    sci_note_raw = {}
    try:
        sci_note_raw = json.loads(sp.scientific_references_note or "{}")
    except Exception:
        sci_note_raw = {}
    contributions = sci_note_raw.get("ingredient_contributions", {})

    c3, c4 = st.columns(2)
    with c3:
        st.plotly_chart(
            build_ingredient_contribution_chart(
                contributions,
                row_meta["main_ingredients"],
                selected_label,
            ),
            use_container_width=True,
            key="p3_contrib_chart",
        )
    with c4:
        balance_items = [
            {
                "product_name": r["product_name"],
                "food_category": r["food_category"],
                "dimensions": json.loads(profiles[int(r["id"])].dimensions_json or "{}"),
            }
            for _, r in df.iterrows()
            if int(r["id"]) in profiles
        ]
        st.plotly_chart(
            build_flavor_balance_chart(balance_items),
            use_container_width=True,
            key="p3_balance_chart",
        )

    # Texture comparison across up to 4 products
    compare_map = {
        f"{'[DEMO] ' if r['is_demo'] else ''}{r['product_name']}": json.loads(
            profiles[int(r["id"])].dimensions_json or "{}"
        )
        for _, r in df.head(4).iterrows()
        if int(r["id"]) in profiles
    }
    st.plotly_chart(
        build_texture_comparison_chart(compare_map),
        use_container_width=True,
        key="p3_texture_comp_chart",
    )

    st.subheader("Flavor Decomposition & Ingredient Synergy Analysis")
    s1, s2 = st.columns(2)
    with s1:
        st.markdown(f"**BASE:** {sp.base_element}")
        st.markdown(f"**FLAVOR:** {', '.join(json.loads(sp.flavor_elements_json or '[]'))}")
        st.markdown(f"**TEXTURE:** {', '.join(json.loads(sp.texture_elements_json or '[]'))}")
        st.markdown(f"**TECHNIQUE:** {', '.join(json.loads(sp.technique_elements_json or '[]'))}")
    with s2:
        st.markdown(f"**Why Combination Works:** {sp.synergy_explanation}")
        st.markdown(
            f"**Dominant:** {sp.dominant_flavor_ingredient} | "
            f"**Balancing:** {sp.balancing_ingredient} | "
            f"**Aroma:** {sp.aroma_ingredient} | "
            f"**Texture:** {sp.texture_ingredient}"
        )
        if sci_note_raw.get("note"):
            st.caption(sci_note_raw["note"])

    if latest_human and human_scores:
        st.subheader(f"Human Bench Tasting Comparison ({latest_human.panelist_name} — MAE vs AI: {latest_human.mean_absolute_error_vs_ai:.1f} pts)")
        deltas, _mae = compare_human_vs_ai(dims, human_scores)
        if deltas:
            delta_df = pd.DataFrame(
                [{"Dimension": k, **v} for k, v in deltas.items()]
            )
            st.dataframe(delta_df, use_container_width=True, hide_index=True, key="p3_human_delta_table")

    with st.expander("Record Physical Bench Tasting Evaluation (Compare Against AI Predictions)"):
        with st.form(key="p3_human_tasting_form"):
            fc1, fc2, fc3 = st.columns(3)
            panelist = fc1.text_input("Panelist / R&D Chef Name", value="R&D Panelist")
            version_tested = fc2.selectbox("Formulation Version Tested", ["VERSION_A", "VERSION_B", "VERSION_C"])
            overall = fc3.slider("Overall Bench Score (0–100)", 0, 100, 80)

            st.markdown("Enter actual measured sensory intensity scores (0–100):")
            cols = st.columns(3)
            entered_scores: dict[str, float] = {}
            for idx, dim in enumerate(SENSORY_DIMENSIONS):
                default_val = int(round(dims.get(dim, {}).get("estimated_score", 50)))
                entered_scores[dim] = float(
                    cols[idx % 3].slider(
                        dim.replace("_", " ").title(),
                        0,
                        100,
                        max(0, min(100, default_val)),
                        key=f"p3_slider_{selected_id}_{dim}",
                    )
                )
            notes = st.text_area("Physical Tasting Notes & Adjustment Recommendations")
            submitted = st.form_submit_button("Save Bench Tasting Result")
            if submitted:
                res = record_human_tasting(
                    session=session,
                    discovery_id=selected_id,
                    version_tested=version_tested,
                    panelist_name=panelist,
                    dimension_scores=entered_scores,
                    overall_score=float(overall),
                    sensory_notes=notes,
                )
                session.commit()
                st.success(f"Saved bench evaluation! Mean Absolute Error vs AI = {res.mean_absolute_error_vs_ai:.2f} points.")
                st.rerun()

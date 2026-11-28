"""PAGE 5 — PRODUCT OPPORTUNITY, EDITABLE INDONESIAN PRICING & RULES MANAGER."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.dashboard.charts import build_opportunity_bubble_chart
from zero_day_fnb_sniper.database.models import BlacklistRule, CommercialEstimate, Ingredient
from zero_day_fnb_sniper.intelligence.commercial_analyzer import update_ingredient_price_and_recalculate


def render_opportunities_page(session: Session, df: pd.DataFrame) -> None:
    st.header("Page 5 — Commercial Opportunity & Indonesian Pricing Engine")
    st.caption(
        "Evaluates Indonesian HPP, gross margins, scalability, and market fit. "
        "Edit ingredient supplier prices below to verify costs and recalculate margins live."
    )

    if not df.empty:
        st.plotly_chart(
            build_opportunity_bubble_chart(df),
            use_container_width=True,
            key="p5_opp_bubble",
        )

        ids = df["id"].tolist()
        comms = {
            c.discovery_id: c
            for c in session.scalars(
                select(CommercialEstimate).where(CommercialEstimate.discovery_id.in_(ids))
            ).all()
        }

        options = [
            (int(r["id"]), f"{'[DEMO] ' if r['is_demo'] else ''}{r['product_name']}")
            for _, r in df.iterrows()
            if int(r["id"]) in comms
        ]
        if options:
            selected_id, selected_label = st.selectbox(
                "Inspect Commercial Assessment",
                options=options,
                format_func=lambda x: x[1],
                key="p5_comm_select",
            )
            comm = comms[selected_id]
            row = df[df["id"] == selected_id].iloc[0]

            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("Opportunity Score", f"{comm.opportunity_score:.2f}/10")
            k2.metric(
                "Ingredient HPP",
                f"IDR {comm.ingredient_cost_per_portion_idr:,.0f}"
                if comm.ingredient_cost_per_portion_idr is not None
                else "Unverified",
            )
            k3.metric(
                "Total Prod. Cost",
                f"IDR {comm.total_production_cost_idr:,.0f}"
                if comm.total_production_cost_idr is not None
                else "Unverified",
            )
            k4.metric(
                "Suggested Price",
                f"IDR {comm.suggested_selling_price_idr:,.0f}"
                if comm.suggested_selling_price_idr is not None
                else "N/A",
            )
            k5.metric(
                "Gross Margin",
                f"{comm.gross_margin_pct:.1f}%"
                if comm.gross_margin_pct is not None
                else "Unverified",
            )

            if comm.pricing_verification_status != "VERIFIED_LOCAL_PRICES":
                st.warning(
                    f"Pricing Status: `{comm.pricing_verification_status}` "
                    f"({comm.unverified_ingredient_count} unverified/unpriced ingredient line(s)). "
                    "Verify supplier prices below before commercial launch."
                )

            c_left, c_right = st.columns(2)
            with c_left:
                st.markdown(f"**Why it works in Indonesia:** {comm.why_it_works_indonesia}")
                st.markdown(f"**Ingredient Availability:** {comm.indonesian_ingredient_availability}")
                st.markdown(f"**Target Customers:** {', '.join(json.loads(comm.target_customers_json or '[]'))}")
            with c_right:
                st.markdown(f"**Why it might fail / risks:** {comm.why_it_might_fail_indonesia}")
                st.markdown(f"**Shelf-Life Considerations:** {comm.shelf_life_considerations}")
                st.markdown(
                    f"**Production Difficulty:** {comm.production_difficulty}/10 | "
                    f"**Scalability:** {comm.scalability_score:.1f}/10 | "
                    f"**Equipment:** {', '.join(json.loads(comm.equipment_requirements_json or '[]'))}"
                )
    else:
        st.info("No discoveries match the current filters.")

    st.divider()
    st.subheader("Editable Indonesian Local Ingredient Price Catalog (Live HPP Recalculation)")
    ingredients = list(session.scalars(select(Ingredient).order_by(Ingredient.name)).all())
    if ingredients:
        ing_df = pd.DataFrame(
            [
                {
                    "ID": i.id,
                    "Ingredient": i.name,
                    "Category": i.category,
                    "ID Availability": i.indonesian_availability,
                    "Price (IDR)": i.unit_price_idr,
                    "Per Unit": i.pricing_unit,
                    "Verified": i.price_verified,
                    "Source Note": i.price_source_note,
                }
                for i in ingredients
            ]
        )
        st.dataframe(ing_df, use_container_width=True, hide_index=True, key="p5_ingredients_table")

        with st.form("p5_edit_price_form"):
            fc1, fc2, fc3, fc4 = st.columns([2, 1, 2, 1])
            ing_choice = fc1.selectbox(
                "Select Ingredient to Price / Verify",
                options=[(i.id, f"{i.name} ({i.pricing_unit})") for i in ingredients],
                format_func=lambda x: x[1],
                key="p5_ing_choice",
            )
            chosen_obj = next(i for i in ingredients if i.id == ing_choice[0])
            new_price = fc2.number_input(
                "Supplier Price (IDR / kg or L)",
                min_value=0.0,
                step=1000.0,
                value=float(chosen_obj.unit_price_idr or 0.0),
                key="p5_new_price",
            )
            source_note = fc3.text_input(
                "Supplier / Quote Note",
                value="Verified Indonesian wholesale supplier quote",
                key="p5_price_note",
            )
            mark_verified = fc4.checkbox("Verified?", value=True, key="p5_mark_verified")
            if st.form_submit_button("Save Price & Recalculate Recipes"):
                affected = update_ingredient_price_and_recalculate(
                    session,
                    ingredient_id=ing_choice[0],
                    new_price_idr=new_price if new_price > 0 else None,
                    verified=mark_verified,
                    source_note=source_note,
                )
                session.commit()
                st.success(f"Updated '{chosen_obj.name}' price and recalculated {affected} discovery cost model(s).")
                st.rerun()

    st.divider()
    st.subheader("Configurable Discovery Blacklist & Whitelist Rules")
    rules = list(session.scalars(select(BlacklistRule).order_by(BlacklistRule.rule_type, BlacklistRule.term)).all())
    if rules:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "ID": r.id,
                        "Type": r.rule_type,
                        "Target": r.target_field,
                        "Term": r.term,
                        "Active": r.active,
                        "Reason": r.reason,
                    }
                    for r in rules
                ]
            ),
            use_container_width=True,
            hide_index=True,
            key="p5_rules_table",
        )
    with st.form("p5_add_rule_form"):
        rc1, rc2, rc3, rc4 = st.columns([1, 1, 2, 2])
        r_type = rc1.selectbox("Rule Type", ["WHITELIST", "BLACKLIST"])
        r_target = rc2.selectbox("Target Field", ["INGREDIENT", "PRODUCT", "CATEGORY", "TECHNIQUE", "DOMAIN"])
        r_term = rc3.text_input("Term (e.g., pandan, fermentation, dalgona)")
        r_reason = rc4.text_input("Reason / R&D Priority Note")
        if st.form_submit_button("Add Rule") and r_term.strip():
            existing = session.scalar(
                select(BlacklistRule).where(
                    BlacklistRule.rule_type == r_type,
                    BlacklistRule.target_field == r_target,
                    BlacklistRule.term == r_term.strip().lower(),
                )
            )
            if existing:
                existing.active = True
                existing.reason = r_reason
            else:
                session.add(
                    BlacklistRule(
                        rule_type=r_type,
                        target_field=r_target,
                        term=r_term.strip().lower(),
                        reason=r_reason.strip(),
                    )
                )
            session.commit()
            st.success(f"Saved {r_type} rule for '{r_term.strip().lower()}'.")
            st.rerun()

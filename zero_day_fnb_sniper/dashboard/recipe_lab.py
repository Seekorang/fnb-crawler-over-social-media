"""PAGE 4 — RECIPE LAB: CLOSEST RECIPE & 90–95% INDONESIAN SIMILARITY CALIBRATION view."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.database.models import Discovery, Recipe, RecipeIngredient


def _render_ingredient_df(session: Session, recipe_id: int, widget_key: str) -> None:
    ing_rows = list(
        session.scalars(select(RecipeIngredient).where(RecipeIngredient.recipe_id == recipe_id)).all()
    )
    if not ing_rows:
        st.caption("Tidak ada daftar bahan tersimpan.")
        return
    ing_df = pd.DataFrame(
        [
            {
                "Bahan": i.ingredient_name,
                "Gramasi/Vol": i.quantity_value,
                "Unit": i.unit,
                "% Batch": i.percentage_of_total,
                "Peran": i.role,
                "Est. HPP (IDR)": i.estimated_cost_idr,
                "Catatan": i.estimation_note or i.original_measure_text,
            }
            for i in ing_rows
        ]
    )
    st.dataframe(ing_df, use_container_width=True, hide_index=True, key=widget_key)


def render_recipe_lab_page(session: Session, df: pd.DataFrame) -> None:
    st.header("Page 4 — Culinary R&D Recipe Lab (Resep Terdekat & Kalibrasi Indonesia 90–95%)")
    st.caption(
        "Menampilkan referensi resep terdekat di internet, perbandingan berdampingan (Side-by-Side) "
        "antara Resep Asli vs Resep Adjusted Indonesia dengan target kemiripan 90–95%, serta SOP lengkap (A–N)."
    )

    if df.empty:
        st.info("Tidak ada produk yang cocok dengan filter aktif.")
        return

    options = [
        (int(r["id"]), f"{'[DEMO] ' if r['is_demo'] else ''}{r['product_name']}")
        for _, r in df.iterrows()
    ]
    selected_id, selected_label = st.selectbox(
        "Pilih Produk untuk Inspeksi Resep & Penyesuaian Indonesia",
        options=options,
        format_func=lambda x: x[1],
        key="p4_product_select",
    )

    disc_obj = session.get(Discovery, selected_id)
    recipes = list(
        session.scalars(
            select(Recipe).where(Recipe.discovery_id == selected_id).order_by(Recipe.version_code)
        ).all()
    )
    if not recipes:
        st.warning("Belum ada rekonstruksi resep untuk produk ini.")
        return

    by_code: dict[str, list[Recipe]] = {}
    for rec in recipes:
        by_code.setdefault(rec.version_code, []).append(rec)

    # 1. Closest Reference Recipe Banner
    st.subheader("1. Resep Terdekat di Internet & Benchmark Kuliner")
    if disc_obj:
        c_ref1, c_ref2, c_ref3 = st.columns([2, 1, 2])
        with c_ref1:
            if disc_obj.closest_recipe_url:
                st.markdown(
                    f"**Resep Publik Terdekat:** [{disc_obj.closest_recipe_title or disc_obj.product_name}]({disc_obj.closest_recipe_url})"
                )
            else:
                st.markdown(f"**Resep Publik Terdekat:** {disc_obj.closest_recipe_title or 'Menggunakan benchmark dasar'}")
        with c_ref2:
            st.metric("Kecocokan Referensi", f"{disc_obj.closest_recipe_match_pct:.1f}%")
        with c_ref3:
            st.markdown(f"**Archetype / Benchmark Dasar:** `{disc_obj.closest_culinary_archetype or 'Standard R&D Base'}`")

    primary_rec = by_code.get("VERSION_A", recipes)[0]
    refs = json.loads(primary_rec.reference_urls_json or "[]")
    if refs:
        with st.expander(f"Lihat Semua Link Referensi Resep ({len(refs)} sumber terverifikasi)"):
            for idx, u in enumerate(refs, start=1):
                st.markdown(f"{idx}. [{u}]({u})")

    st.divider()

    # 2. Side-by-Side Comparison: Resep Asli vs Resep Adjusted Indonesia (90-95% Similarity)
    ver_a = by_code.get("VERSION_A", [None])[0]
    ver_b = by_code.get("VERSION_B", [None])[0]
    if ver_a and ver_b:
        st.subheader("2. Perbandingan Resep Asli vs Resep Adjusted Indonesia (Target Kemiripan 90–95%)")
        sim_pct = ver_b.similarity_to_original_pct or 0.0
        breakdown = json.loads(ver_b.similarity_breakdown_json or "{}")

        s1, s2, s3, s4, s5 = st.columns(5)
        s1.metric("Kemiripan Total", f"{sim_pct:.1f}%", delta="Target 90–95%")
        s2.metric("Kemiripan Sensori", f"{breakdown.get('sensory_similarity_pct', sim_pct):.1f}%")
        s3.metric("Rasio Makro (Brix/Lemak)", f"{breakdown.get('macro_ratio_similarity_pct', sim_pct):.1f}%")
        s4.metric("Tekstur & Teknik", f"{breakdown.get('texture_technique_similarity_pct', sim_pct):.1f}%")
        s5.metric("Fidelitas Bahan Lokal", f"{breakdown.get('substitution_fidelity_pct', sim_pct):.1f}%")

        st.caption(
            "Catatan Ilmiah: Skor kemiripan dihitung secara kuantitatif dari profil vektor sensori bahan, rasio hidrasi/lemak/gula, "
            "dan fidelitas substitusi bahan Halal lokal Indonesia. Tetap wajib uji cicip dapur (bench triangle test) sebelum rilis komersial."
        )

        mapping_rows = json.loads(ver_b.line_mapping_json or "[]")
        if mapping_rows:
            st.markdown("**Tabel Konversi & Penyesuaian Bahan (Resep Asli -> Bahan Lokal Indonesia):**")
            map_df = pd.DataFrame(
                [
                    {
                        "Bahan Resep Asli": m.get("original_ingredient", ""),
                        "Takaran Asli": f"{m.get('original_qty', '')} {m.get('original_unit', '')}",
                        "Bahan Adjusted Indonesia": m.get("adjusted_ingredient", ""),
                        "Takaran Adjusted": f"{m.get('adjusted_qty', '')} {m.get('adjusted_unit', '')}",
                        "Kemiripan Komponen": f"{m.get('component_similarity_pct', 0):.1f}%",
                        "Alasan Substitusi Lokal / Halal": m.get("substitution_reason", ""),
                    }
                    for m in mapping_rows
                ]
            )
            st.dataframe(map_df, use_container_width=True, hide_index=True, key=f"p4_map_{ver_b.id}")

        col_orig, col_id = st.columns(2)
        with col_orig:
            st.markdown(f"### 🇯🇵/🌍 {ver_a.version_name}")
            st.caption(
                f"Porsi: {ver_a.portion_size_g_or_ml:.1f} g/ml | "
                f"HPP: {'IDR ' + format(ver_a.estimated_portion_cost_idr, ',.0f') if ver_a.estimated_portion_cost_idr else 'Unverified'}"
            )
            _render_ingredient_df(session, ver_a.id, f"p4_sbs_a_{ver_a.id}")
        with col_id:
            st.markdown(f"### 🇮🇩 {ver_b.version_name}")
            st.caption(
                f"Porsi: {ver_b.portion_size_g_or_ml:.1f} g/ml | "
                f"HPP: {'IDR ' + format(ver_b.estimated_portion_cost_idr, ',.0f') if ver_b.estimated_portion_cost_idr else 'Unverified'} | "
                f"Kemiripan: {sim_pct:.1f}%"
            )
            _render_ingredient_df(session, ver_b.id, f"p4_sbs_b_{ver_b.id}")

    st.divider()

    # 3. Full Tabs for SOP A-N across all versions (A, B, C, and Source Refs)
    st.subheader("3. Detail SOP Lengkap (Bagian A–N) & Optimasi Komersial")
    tab_codes = [c for c in ("VERSION_A", "VERSION_B", "VERSION_C", "SOURCE_REF") if c in by_code]
    tabs = st.tabs(
        [
            by_code[c][0].version_name if c != "SOURCE_REF" else f"Referensi Sumber ({len(by_code[c])})"
            for c in tab_codes
        ]
    )

    for tab, code in zip(tabs, tab_codes):
        with tab:
            for rec in by_code[code]:
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Portion Size", f"{rec.portion_size_g_or_ml:.1f} g/ml")
                m2.metric(
                    "Est. Ingredient Cost",
                    f"IDR {rec.estimated_portion_cost_idr:,.0f}" if rec.estimated_portion_cost_idr is not None else "Unverified",
                )
                m3.metric("Complexity", f"{rec.production_complexity}/10")
                m4.metric(
                    "Similarity vs Original",
                    f"{rec.similarity_to_original_pct:.1f}%" if rec.similarity_to_original_pct is not None else "N/A",
                )

                st.caption(f"Validation Status: `{rec.validation_status}` | Model: `{rec.model_used}`")
                if rec.reconstruction_rationale:
                    st.markdown(f"**Formulation Rationale:** {rec.reconstruction_rationale}")

                if code in ("VERSION_B", "VERSION_C"):
                    c_left, c_right = st.columns(2)
                    with c_left:
                        st.markdown("**Ingredient Differences:**")
                        for diff in json.loads(rec.ingredient_differences_json or "[]"):
                            st.markdown(f"- {diff}")
                    with c_right:
                        st.markdown(f"**Expected Sensory Differences:** {rec.expected_sensory_differences}")
                        st.markdown("**Advantages:** " + ", ".join(json.loads(rec.advantages_json or "[]")))
                        st.markdown("**Disadvantages:** " + ", ".join(json.loads(rec.disadvantages_json or "[]")))

                with st.expander(
                    f"Standard Recipe Format SOP (Sections A–N) — {rec.version_code}",
                    expanded=(code in ("VERSION_A", "VERSION_B")),
                ):
                    st.markdown(rec.sop_markdown)
                    st.download_button(
                        "Download SOP (.md)",
                        data=rec.sop_markdown,
                        file_name=f"{selected_id}_{rec.version_code}_sop.md",
                        mime="text/markdown",
                        key=f"p4_dl_{rec.id}",
                    )

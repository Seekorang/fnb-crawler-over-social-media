"""
Main Streamlit Interactive Analytics Dashboard for ZERO-DAY F&B SNIPER 2.0.
Run with:
    streamlit run zero_day_fnb_sniper/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_PARENT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_PARENT not in sys.path:
    sys.path.insert(0, _PROJECT_PARENT)

import streamlit as st
from sqlalchemy import select

from zero_day_fnb_sniper.config import FOOD_CATEGORIES, get_settings
from zero_day_fnb_sniper.dashboard.data_loader import DashboardFilters, load_discoveries_df
from zero_day_fnb_sniper.dashboard.discovery import render_discovery_page
from zero_day_fnb_sniper.dashboard.flavors import render_flavors_page
from zero_day_fnb_sniper.dashboard.opportunities import render_opportunities_page
from zero_day_fnb_sniper.dashboard.recipe_lab import render_recipe_lab_page
from zero_day_fnb_sniper.dashboard.source_library import render_source_library_page
from zero_day_fnb_sniper.dashboard.trends import render_trends_page
from zero_day_fnb_sniper.database.database import get_session, init_db
from zero_day_fnb_sniper.database.demo_seed import clear_demo_data, seed_demo_data
from zero_day_fnb_sniper.database.models import Discovery
from zero_day_fnb_sniper.reports.data_export import export_discoveries_to_csv, export_discoveries_to_json
from zero_day_fnb_sniper.reports.pdf_export import export_discoveries_to_pdf

st.set_page_config(
    page_title="ZERO-DAY F&B SNIPER 2.0",
    page_icon="🔍",
    layout="wide",
)

init_db(seed_reference=True)
settings = get_settings()

PAGES = [
    "1. Global Discovery",
    "2. Trend Intelligence",
    "3. Flavor Intelligence",
    "4. Recipe Lab",
    "5. Product Opportunity",
    "6. Source Library",
]

with st.sidebar:
    st.title("ZERO-DAY F&B SNIPER 2.0")
    st.caption("Autonomous Global Food Intelligence & Culinary R&D")

    selected_page = st.radio("Navigation", PAGES, key="nav_page")

    st.divider()
    st.subheader("Filters")

    with get_session() as _s:
        all_countries = sorted(
            {
                c
                for c in _s.scalars(select(Discovery.country_of_origin)).all()
                if c
            }
        )
        min_dt = _s.scalar(select(Discovery.discovered_at).order_by(Discovery.discovered_at.asc()).limit(1))
        max_dt = _s.scalar(select(Discovery.discovered_at).order_by(Discovery.discovered_at.desc()).limit(1))

    include_demo = st.checkbox("Include [DEMO] UI Preview Data", value=True, key="flt_demo")
    include_rejected = st.checkbox("Include Rejected Candidates", value=False, key="flt_rejected")
    selected_countries = st.multiselect("Countries", options=all_countries, default=[], key="flt_countries")
    selected_categories = st.multiselect("Food Categories", options=list(FOOD_CATEGORIES), default=[], key="flt_categories")

    start_d = min_dt.date() if min_dt else None
    end_d = max_dt.date() if max_dt else None
    date_range = None
    if start_d and end_d:
        date_range = st.date_input("Discovery Date Range", value=(start_d, end_d), key="flt_dates")

    min_novelty = st.slider("Min Novelty Score", 0.0, 10.0, 0.0, 0.5, key="flt_novelty")
    min_trend = st.slider("Min Trend Score", 0.0, 10.0, 0.0, 0.5, key="flt_trend")
    min_commercial = st.slider("Min Commercial Score", 0.0, 10.0, 0.0, 0.5, key="flt_comm")

    st.divider()
    st.subheader("Deep Crawl Satu Internet")
    readiness = settings.api_readiness()
    llm_ready = readiness["groq_configured"] or readiness["ollama_configured"]
    st.caption(
        f"Search: {'Exa + Wide Web' if readiness['exa_configured'] else 'Wide Web (DDG+News+Reddit)'} | "
        f"LLM: {'Groq Ready' if readiness['groq_configured'] else ('Ollama Local' if readiness['ollama_configured'] else 'Missing')} | "
        f"Telegram: {'Ready' if readiness['telegram_configured'] else 'Not set'}"
    )

    hunt_topic = st.text_input(
        "Cari Menu / Tren Spesifik (kosongkan = Global Scan)",
        value="",
        placeholder="Contoh: Dubai Pistachio Kunafa Croissant",
        key="inp_hunt_topic",
    )
    crawl_mode = st.selectbox(
        "Mode Crawling Internet",
        options=["wide_internet", "exa", "duckduckgo"],
        index=0,
        key="sel_crawl_mode",
    )
    if st.button("Mulai Crawl Internet Sekarang", key="btn_run_live", disabled=not llm_ready):
        from zero_day_fnb_sniper.discovery.exa_search import SearchProviderFactory
        from zero_day_fnb_sniper.pipeline import FnBIntelligencePipeline

        chosen_provider = SearchProviderFactory.get_provider(crawl_mode)
        pipeline = FnBIntelligencePipeline(search_provider=chosen_provider)
        if hunt_topic.strip():
            with st.spinner(f"Deep-crawling internet, review & resep untuk '{hunt_topic.strip()}'..."):
                summary = pipeline.run_targeted_hunt(hunt_topic.strip())
        else:
            with st.spinner("Menjalankan global multilingual crawl, review & kalibrasi resep 90-95%..."):
                summary = pipeline.run(max_queries=4)
        if summary.get("errors"):
            st.warning(f"Selesai dengan catatan: {summary['errors'][0]}")
        else:
            st.success(f"Crawl selesai: {summary['qualified_saved']} produk dianalisis & disimpan.")
        st.rerun()

    b1, b2 = st.columns(2)
    if b1.button("Load [DEMO] Data", key="btn_seed_demo"):
        with get_session() as s:
            cnt = seed_demo_data(s)
        st.success(f"Loaded {cnt} [DEMO] preview items.")
        st.rerun()
    if b2.button("Clear [DEMO] Data", key="btn_clear_demo"):
        with get_session() as s:
            cnt = clear_demo_data(s)
        st.info(f"Cleared {cnt} [DEMO] items.")
        st.rerun()

parsed_start = None
parsed_end = None
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    parsed_start, parsed_end = date_range[0], date_range[1]

filters = DashboardFilters(
    countries=selected_countries,
    categories=selected_categories,
    start_date=parsed_start,
    end_date=parsed_end,
    min_novelty=min_novelty,
    min_trend=min_trend,
    min_commercial=min_commercial,
    include_demo=include_demo,
    include_rejected=include_rejected,
)

with get_session() as session:
    df = load_discoveries_df(session, filters)

    if not df.empty and df["is_demo"].any():
        st.warning(
            "DEMONSTRATION DATA VISIBLE: Items badged [DEMO] are synthetic UI preview records "
            "for layout/chart exploration—NEVER live internet discoveries or verified market data."
        )

    with st.sidebar:
        st.divider()
        st.subheader("Export Filtered Reports")
        export_ids = df["id"].tolist() if not df.empty else []
        if export_ids:
            csv_data = export_discoveries_to_csv(session, export_ids)
            json_data = export_discoveries_to_json(session, export_ids)
            pdf_data = export_discoveries_to_pdf(session, export_ids)
            st.download_button(
                "Export CSV",
                data=csv_data,
                file_name="zero_day_fnb_sniper_export.csv",
                mime="text/csv",
                key="dl_csv",
            )
            st.download_button(
                "Export JSON",
                data=json_data,
                file_name="zero_day_fnb_sniper_export.json",
                mime="application/json",
                key="dl_json",
            )
            st.download_button(
                "Export PDF Report",
                data=pdf_data,
                file_name="zero_day_fnb_sniper_report.pdf",
                mime="application/pdf",
                key="dl_pdf",
            )
        else:
            st.caption("Filter at least 1 discovery to enable CSV/JSON/PDF export.")

    if selected_page == "1. Global Discovery":
        render_discovery_page(session, df)
    elif selected_page == "2. Trend Intelligence":
        render_trends_page(session, df)
    elif selected_page == "3. Flavor Intelligence":
        render_flavors_page(session, df)
    elif selected_page == "4. Recipe Lab":
        render_recipe_lab_page(session, df)
    elif selected_page == "5. Product Opportunity":
        render_opportunities_page(session, df)
    elif selected_page == "6. Source Library":
        render_source_library_page(session, include_demo=include_demo)

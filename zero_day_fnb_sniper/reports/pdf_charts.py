"""
Publication-Grade High-DPI (220 DPI) Matplotlib Chart Renderer for Executive PDF Reports.
Styled with modern editorial typography, clean despined axes, subtle gridlines, and
high-contrast cohesive palettes — 100% in English with zero browser/localhost dependency.
"""

from __future__ import annotations

import io
import math
import re
from collections import Counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS

_SHORT_LABELS = {
    "sweetness": "Sweetness",
    "saltiness": "Saltiness",
    "sourness": "Sourness",
    "bitterness": "Bitterness",
    "umami": "Umami",
    "creaminess": "Creaminess",
    "acidity": "Acidity",
    "spiciness": "Spiciness",
    "aroma_intensity": "Aroma",
    "crunchiness": "Crunch",
    "crispiness": "Crispness",
    "chewiness": "Chewiness",
    "smoothness": "Smoothness",
    "richness": "Richness",
    "refreshing_sensation": "Refreshing",
}


def _ascii_chart_label(text: str, max_len: int = 28) -> str:
    """Clean ASCII-friendly label for crisp Matplotlib axis rendering."""
    cleaned = re.sub(r"[^\x20-\x7E]+", "", str(text or "")).strip(" -:|•")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > max_len:
        return cleaned[: max_len - 2].rstrip() + ".."
    return cleaned or "Concept"


def _style_clean_axis(ax: plt.Axes, grid_axis: str = "x") -> None:
    """Apply clean modern editorial styling (despined top/right, subtle slate grid)."""
    ax.set_facecolor("#FFFFFF")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.tick_params(colors="#334155", labelsize=8.3)
    ax.set_axisbelow(True)
    if grid_axis == "both":
        ax.grid(True, linestyle="--", linewidth=0.6, color="#E2E8F0", alpha=0.85)
    elif grid_axis in ("x", "y"):
        ax.grid(axis=grid_axis, linestyle="--", linewidth=0.6, color="#E2E8F0", alpha=0.85)


def _fig_to_png_bytes(fig: plt.Figure, dpi: int = 185) -> io.BytesIO:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", facecolor="white", pad_inches=0.12)
    plt.close(fig)
    buf.seek(0)
    return buf


def render_executive_leaderboard_chart(records: list[dict]) -> io.BytesIO:
    """Dual-panel chart: (Left) Popularity Ranking Bar, (Right) Popularity vs Customer Enjoyment Matrix."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.1))
    fig.patch.set_facecolor("white")

    if not records:
        ax1.text(0.5, 0.5, "No discovery records available", ha="center", va="center")
        ax2.axis("off")
        return _fig_to_png_bytes(fig)

    top = records[:8]
    names = [_ascii_chart_label(r["product_name"], 25) for r in reversed(top)]
    pops = [float(r.get("popularity_score") or 0.0) for r in reversed(top)]
    ratings = [r.get("enjoyment_rating_5") for r in reversed(top)]
    bar_cols = ["#9A3412" if r.get("macro_division") != "MINUMAN" else "#0F766E" for r in reversed(top)]

    _style_clean_axis(ax1, "x")
    bars = ax1.barh(names, pops, color=bar_cols, height=0.56, alpha=0.92)
    ax1.set_xlim(0, 116)
    ax1.set_xlabel("Popularity Index (0 - 100)", fontsize=8.8, fontweight="bold", color="#1E293B")
    ax1.set_title("Top Ranked Innovations (Terracotta=Food, Teal=Drink)", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    for bar, pop_v, rat_v in zip(bars, pops, ratings):
        star_txt = f"  ({rat_v:.1f}★)" if rat_v is not None else ""
        ax1.text(
            bar.get_width() + 1.5,
            bar.get_y() + bar.get_height() / 2.0,
            f"{pop_v:.1f}{star_txt}",
            va="center",
            fontsize=8.0,
            fontweight="bold",
            color="#1E293B",
        )

    _style_clean_axis(ax2, "both")
    x_vals = [float(r.get("popularity_score") or 0.0) for r in records]
    y_vals = [
        float(r["enjoyment_score_100"]) if r.get("enjoyment_score_100") is not None else 75.0
        for r in records
    ]
    sizes = [max(70.0, float(r.get("novelty_score") or 5.0) * 28.0) for r in records]
    opps = [float(r.get("opportunity_score") or 5.0) for r in records]

    sc = ax2.scatter(
        x_vals,
        y_vals,
        s=sizes,
        c=opps,
        cmap="viridis",
        alpha=0.88,
        edgecolors="#0F172A",
        linewidth=0.8,
    )
    for r, xv, yv in zip(records[:6], x_vals[:6], y_vals[:6]):
        ax2.annotate(
            _ascii_chart_label(r["product_name"].replace("[DEMO]", "").strip(), 17),
            (xv, yv),
            textcoords="offset points",
            xytext=(5, 4),
            fontsize=7.5,
            fontweight="bold",
            color="#1E293B",
        )
    ax2.set_xlim(45, 105)
    ax2.set_ylim(55, 102)
    ax2.set_xlabel("Popularity Score (0 - 100)", fontsize=8.8, fontweight="bold", color="#1E293B")
    ax2.set_ylabel("Audience Enjoyment Score (0 - 100)", fontsize=8.8, fontweight="bold", color="#1E293B")
    ax2.set_title("Popularity vs. Audience Enjoyment (Color = Opportunity)", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    cbar = fig.colorbar(sc, ax=ax2, pad=0.02)
    cbar.set_label("Opportunity /10", fontsize=8)

    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_platform_crawl_chart(all_sources: list[dict]) -> io.BytesIO:
    """Stacked bar chart showing crawled URLs per Social/Web Platform and Hop Depth."""
    fig, ax = plt.subplots(figsize=(10.8, 3.2))
    fig.patch.set_facecolor("white")
    _style_clean_axis(ax, "y")

    if not all_sources:
        ax.text(0.5, 0.5, "No crawled sources recorded", ha="center", va="center")
        return _fig_to_png_bytes(fig)

    platforms = sorted({s.get("social_platform") or "Web Culinary" for s in all_sources})
    depth0: Counter[str] = Counter()
    depth1: Counter[str] = Counter()
    depth2p: Counter[str] = Counter()
    for s in all_sources:
        p = s.get("social_platform") or "Web Culinary"
        d = int(s.get("crawl_depth") or 0)
        if d == 0:
            depth0[p] += 1
        elif d == 1:
            depth1[p] += 1
        else:
            depth2p[p] += 1

    d0_vals = np.array([depth0[p] for p in platforms])
    d1_vals = np.array([depth1[p] for p in platforms])
    d2_vals = np.array([depth2p[p] for p in platforms])
    x = np.arange(len(platforms))

    ax.bar(x, d0_vals, label="Hop 0 (Primary Social Post)", color="#0284C7", width=0.48)
    ax.bar(x, d1_vals, bottom=d0_vals, label="Hop 1 (Recipe / Review Ref)", color="#0D9488", width=0.48)
    ax.bar(x, d2_vals, bottom=d0_vals + d1_vals, label="Hop 2+ (Deep Linked Page)", color="#F59E0B", width=0.48)

    ax.set_xticks(x)
    ax.set_xticklabels([_ascii_chart_label(p, 16) for p in platforms], rotation=18, ha="right", fontsize=8.3, fontweight="bold")
    ax.set_ylabel("Verified URLs Crawled", fontsize=8.8, fontweight="bold", color="#1E293B")
    ax.set_title("Multi-Platform Social Media & Multi-Hop Crawl Depth", fontsize=10.2, fontweight="bold", color="#0F172A", pad=10)
    ax.legend(fontsize=8, frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0", loc="upper right")
    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_sensory_radar_png(
    dimensions: dict,
    product_name: str,
    human_scores: dict | None = None,
) -> io.BytesIO:
    """Clean 15-Axis Polar Flavor & Sensory Radar Chart designed for side-by-side embedding."""
    dims = [d for d in SENSORY_DIMENSIONS if dimensions.get(d, {}).get("applicable", True)]
    if len(dims) < 5:
        dims = list(SENSORY_DIMENSIONS)

    labels = [_SHORT_LABELS.get(d, d) for d in dims]
    vals = [float(dimensions.get(d, {}).get("estimated_score", 0.0)) for d in dims]

    angles = np.linspace(0, 2 * math.pi, len(dims), endpoint=False).tolist()
    vals_closed = vals + [vals[0]]
    angles_closed = angles + [angles[0]]

    fig, ax = plt.subplots(figsize=(4.6, 4.1), subplot_kw=dict(polar=True))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("#FAFAF9")

    ax.plot(angles_closed, vals_closed, color="#0F766E", linewidth=2.2, label="Predicted Profile")
    ax.fill(angles_closed, vals_closed, color="#14B8A6", alpha=0.26)

    if human_scores:
        h_vals = [float(human_scores.get(d, 0.0)) for d in dims]
        h_closed = h_vals + [h_vals[0]]
        ax.plot(angles_closed, h_closed, color="#EA580C", linewidth=2.0, linestyle="--", label="Human Panel")
        ax.fill(angles_closed, h_closed, color="#FB923C", alpha=0.18)

    ax.set_xticks(angles)
    ax.set_xticklabels(labels, fontsize=7.6, fontweight="bold", color="#1E293B")
    ax.set_ylim(0, 100)
    ax.set_yticks([25, 50, 75, 100])
    ax.set_yticklabels(["25", "50", "75", "100"], fontsize=6.5, color="#64748B")
    ax.spines["polar"].set_color("#CBD5E1")
    ax.grid(color="#CBD5E1", linestyle="--", linewidth=0.6)
    ax.set_title("15-Axis Flavor & Mouthfeel Radar", fontsize=9.5, fontweight="bold", pad=14, color="#0F172A")
    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_recipe_similarity_and_cost_png(
    similarity_breakdown: dict,
    commercial_estimate: dict | None,
) -> io.BytesIO:
    """Dual-panel R&D chart: (Left) 90-95% Indonesian Adaptation Fidelity, (Right) IDR Unit Economics."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.8, 3.3))
    fig.patch.set_facecolor("white")
    _style_clean_axis(ax1, "y")
    _style_clean_axis(ax2, "y")

    axes_names = ["Overall\nMatch", "Sensory\nVector", "Macro\nBrix/Fat", "Texture &\nTechnique", "Local Sub\nFidelity"]
    sim_vals = [
        float(similarity_breakdown.get("overall_similarity_pct", 0.0)),
        float(similarity_breakdown.get("sensory_similarity_pct", 0.0)),
        float(similarity_breakdown.get("macro_ratio_similarity_pct", 0.0)),
        float(similarity_breakdown.get("texture_technique_similarity_pct", 0.0)),
        float(similarity_breakdown.get("substitution_fidelity_pct", 0.0)),
    ]
    colors = ["#0F766E", "#0284C7", "#2563EB", "#4F46E5", "#059669"]
    ax1.axhspan(90.0, 95.0, color="#DCFCE7", alpha=0.8, label="Target Fidelity Band (90-95%)")
    ax1.axhline(90.0, color="#16A34A", linestyle="--", linewidth=0.9)
    ax1.axhline(95.0, color="#16A34A", linestyle="--", linewidth=0.9)
    bars1 = ax1.bar(axes_names, sim_vals, color=colors, width=0.48)
    ax1.set_ylim(65, 104)
    ax1.set_ylabel("Fidelity (%)", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax1.set_title("Original vs. Localized Recipe Fidelity", fontsize=9.6, fontweight="bold", color="#0F172A", pad=8)
    ax1.legend(fontsize=7.3, loc="lower right", frameon=True, facecolor="white", edgecolor="#E2E8F0")
    for b, v in zip(bars1, sim_vals):
        ax1.text(b.get_x() + b.get_width() / 2.0, v + 0.9, f"{v:.1f}%", ha="center", fontsize=7.8, fontweight="bold", color="#0F172A")

    comm = commercial_estimate or {}
    ing_c = float(comm.get("ingredient_cost_per_portion_idr") or 0.0) / 1000.0
    oh_c = float(comm.get("production_overhead_idr") or 0.0) / 1000.0
    tot_c = float(comm.get("total_production_cost_idr") or 0.0) / 1000.0
    sell_p = float(comm.get("suggested_selling_price_idr") or 0.0) / 1000.0
    gp_v = float(comm.get("gross_profit_per_portion_idr") or 0.0) / 1000.0

    econ_labels = ["Ingredient\nCOGS", "Prep\nOverhead", "Total\nCost", "Gross\nProfit", "Suggested\nPrice"]
    econ_vals = [ing_c, oh_c, tot_c, max(0.0, gp_v), sell_p]
    econ_cols = ["#64748B", "#94A3B8", "#E11D48", "#10B981", "#0284C7"]
    bars2 = ax2.bar(econ_labels, econ_vals, color=econ_cols, width=0.48)
    ax2.set_ylabel("IDR (Thousands)", fontsize=8.5, fontweight="bold", color="#1E293B")
    margin_txt = f"  •  {comm['gross_margin_pct']:.1f}% Margin" if comm.get("gross_margin_pct") is not None else ""
    ax2.set_title(f"Single-Serving Unit Economics{margin_txt}", fontsize=9.6, fontweight="bold", color="#0F172A", pad=8)
    max_y = max(econ_vals + [10.0]) * 1.22
    ax2.set_ylim(0, max_y)
    for b, v in zip(bars2, econ_vals):
        ax2.text(b.get_x() + b.get_width() / 2.0, v + max_y * 0.02, f"Rp{v:.1f}K", ha="center", fontsize=7.8, fontweight="bold", color="#1E293B")

    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_crawl_funnel_and_domain_atlas_png(
    all_crawled_sources: list[dict],
    records: list[dict],
) -> io.BytesIO:
    """End-of-Report Visual: Crawl Validation Funnel & Top Crawled Domains."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.0))
    fig.patch.set_facecolor("white")
    _style_clean_axis(ax1, "x")
    _style_clean_axis(ax2, "x")

    total_crawled = len(all_crawled_sources)
    robots_ok = sum(1 for s in all_crawled_sources if s.get("robots_allowed", True))
    accepted_cnt = sum(
        1
        for s in all_crawled_sources
        if float(s.get("credibility_score") or 0.0) >= 0.45
        or "crawled" in str(s.get("extraction_status") or "").lower()
        or "enriched" in str(s.get("extraction_status") or "").lower()
    )
    deep_or_linked = sum(
        1
        for s in all_crawled_sources
        if int(s.get("crawl_depth") or 0) >= 1 or s.get("discovery_id") is not None
    )
    qualified_cnt = len(records)

    stages = [
        "Curated Hero\nInnovations",
        "Linked Multi-Hop\nEvidence URLs",
        "Validated Social &\nCulinary Posts",
        "Robots & Access\nCompliant URLs",
        "Total Audited\nURLs in Registry",
    ]
    stage_vals = [qualified_cnt, deep_or_linked, accepted_cnt, robots_ok, total_crawled]
    funnel_cols = ["#059669", "#0D9488", "#0284C7", "#2563EB", "#334155"]

    bars_f = ax1.barh(stages, stage_vals, color=funnel_cols, height=0.54)
    max_f = max(stage_vals + [5]) * 1.24
    ax1.set_xlim(0, max_f)
    ax1.set_xlabel("Verified URL / Concept Count", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax1.set_title("Social Crawl Provenance & Validation Funnel", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    for b, v in zip(bars_f, stage_vals):
        ax1.text(b.get_width() + max_f * 0.02, b.get_y() + b.get_height() / 2.0, f"{v}", va="center", fontsize=8.5, fontweight="bold", color="#0F172A")

    dom_counts = Counter(
        (s.get("domain") or "unknown").replace("www.", "") for s in all_crawled_sources if s.get("domain")
    )
    top_doms = dom_counts.most_common(10)
    if not top_doms:
        ax2.text(0.5, 0.5, "No domain data", ha="center", va="center")
    else:
        d_labels = [_ascii_chart_label(d, 24) for d, _c in reversed(top_doms)]
        d_vals = [c for _d, c in reversed(top_doms)]
        bars_d = ax2.barh(d_labels, d_vals, color="#0F766E", height=0.56)
        max_d = max(d_vals + [3]) * 1.25
        ax2.set_xlim(0, max_d)
        ax2.set_xlabel("Pages Audited", fontsize=8.5, fontweight="bold", color="#1E293B")
        ax2.set_title("Top 10 Audited Social & Recipe Domains", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
        for b, v in zip(bars_d, d_vals):
            ax2.text(b.get_width() + max_d * 0.02, b.get_y() + b.get_height() / 2.0, f"{v} URLs", va="center", fontsize=8.0, fontweight="bold", color="#1E293B")

    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_cross_product_sensory_heatmap_png(records: list[dict]) -> io.BytesIO:
    """End-of-Report Visual: 15-Dimension Flavor & Sensory Heatmap Matrix."""
    top_recs = records[:12]
    fig_h = max(3.5, 1.4 + 0.44 * max(1, len(top_recs)))
    fig, ax = plt.subplots(figsize=(11.2, fig_h))
    fig.patch.set_facecolor("white")

    if not top_recs:
        ax.text(0.5, 0.5, "No sensory profiles available", ha="center", va="center")
        return _fig_to_png_bytes(fig)

    matrix_rows: list[list[float]] = []
    prod_labels: list[str] = []
    for idx, r in enumerate(top_recs, start=1):
        tag = "[F]" if r.get("macro_division") != "MINUMAN" else "[B]"
        prod_labels.append(f"#{idx:02d} {tag} {_ascii_chart_label(r.get('product_name', ''), 23)}")
        dims = (r.get("sensory_profile") or {}).get("dimensions") or {}
        row_scores = [float((dims.get(d) or {}).get("estimated_score", 0.0)) for d in SENSORY_DIMENSIONS]
        matrix_rows.append(row_scores)

    arr = np.array(matrix_rows, dtype=float)
    im = ax.imshow(arr, cmap="YlGnBu", aspect="auto", vmin=0, vmax=100)

    col_labels = [_SHORT_LABELS.get(d, d) for d in SENSORY_DIMENSIONS]
    ax.set_xticks(np.arange(len(col_labels)))
    ax.set_xticklabels(col_labels, rotation=28, ha="right", fontsize=8.0, fontweight="bold", color="#1E293B")
    ax.set_yticks(np.arange(len(prod_labels)))
    ax.set_yticklabels(prod_labels, fontsize=8.0, fontweight="bold", color="#0F172A")
    ax.set_title(
        "Cross-Portfolio 15-Axis Flavor & Mouthfeel Intensity Matrix ([F]=Food, [B]=Beverage)",
        fontsize=10.2,
        fontweight="bold",
        color="#0F172A",
        pad=10,
    )

    for i in range(arr.shape[0]):
        for j in range(arr.shape[1]):
            val = arr[i, j]
            txt_col = "white" if val >= 58 else "#0F172A"
            ax.text(j, i, f"{val:.0f}", ha="center", va="center", fontsize=7.2, color=txt_col, fontweight="bold")

    cbar = fig.colorbar(im, ax=ax, pad=0.015)
    cbar.set_label("Intensity (0-100)", fontsize=8)
    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_economics_and_calibration_comparison_png(records: list[dict]) -> io.BytesIO:
    """End-of-Report Visual: Cross-Product Unit Economics & 90-95% Recipe Calibration."""
    top_recs = records[:8]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.0))
    fig.patch.set_facecolor("white")
    _style_clean_axis(ax1, "y")
    _style_clean_axis(ax2, "x")

    if not top_recs:
        ax1.text(0.5, 0.5, "No commercial data", ha="center", va="center")
        ax2.axis("off")
        return _fig_to_png_bytes(fig)

    labels = [f"#{i} {_ascii_chart_label(r['product_name'], 16)}" for i, r in enumerate(top_recs, start=1)]
    x = np.arange(len(labels))
    w = 0.26

    hpp_vals = [
        float((r.get("commercial_estimate") or {}).get("ingredient_cost_per_portion_idr") or 0.0) / 1000.0
        for r in top_recs
    ]
    tot_vals = [
        float((r.get("commercial_estimate") or {}).get("total_production_cost_idr") or 0.0) / 1000.0
        for r in top_recs
    ]
    sell_vals = [
        float((r.get("commercial_estimate") or {}).get("suggested_selling_price_idr") or 0.0) / 1000.0
        for r in top_recs
    ]

    ax1.bar(x - w, hpp_vals, width=w, label="Ingredient COGS", color="#64748B")
    ax1.bar(x, tot_vals, width=w, label="Total Cost (+OH)", color="#E11D48")
    ax1.bar(x + w, sell_vals, width=w, label="Suggested Price", color="#0284C7")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, rotation=22, ha="right", fontsize=7.8, fontweight="bold")
    ax1.set_ylabel("IDR (Thousands)", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax1.set_title("Single-Serving COGS vs. Suggested Retail Price", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    ax1.legend(fontsize=7.5, loc="upper right", frameon=True, facecolor="#F8FAFC", edgecolor="#E2E8F0")

    sim_pcts: list[float] = []
    for r in top_recs:
        vb = next((rx for rx in (r.get("recipes") or []) if rx.get("version_code") == "VERSION_B"), None)
        sim_pcts.append(float(vb.get("similarity_to_original_pct") or 0.0) if vb else 0.0)

    ax2.axvspan(90.0, 95.0, color="#DCFCE7", alpha=0.8, label="Target Band (90-95%)")
    ax2.axvline(90.0, color="#16A34A", linestyle="--", linewidth=0.9)
    ax2.axvline(95.0, color="#16A34A", linestyle="--", linewidth=0.9)
    bars_s = ax2.barh(list(reversed(labels)), list(reversed(sim_pcts)), color="#0F766E", height=0.52)
    ax2.set_xlim(70, 102)
    ax2.set_xlabel("Recipe Similarity Fidelity (%)", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax2.set_title("Original vs. Indonesian Adapted Recipe (90-95% Target)", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    ax2.legend(fontsize=7.5, loc="lower right", frameon=True, facecolor="white", edgecolor="#E2E8F0")
    for b, v in zip(bars_s, reversed(sim_pcts)):
        ax2.text(max(71.0, v + 0.5), b.get_y() + b.get_height() / 2.0, f"{v:.1f}%", va="center", fontsize=8.0, fontweight="bold", color="#0F172A")

    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_global_origin_and_quadrant_png(records: list[dict]) -> io.BytesIO:
    """End-of-Report Visual: Strategic Opportunity Quadrant & Geographic Origin."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.0))
    fig.patch.set_facecolor("white")
    _style_clean_axis(ax1, "both")
    _style_clean_axis(ax2, "x")

    if not records:
        ax1.text(0.5, 0.5, "No discovery records", ha="center", va="center")
        ax2.axis("off")
        return _fig_to_png_bytes(fig)

    novs = [float(r.get("novelty_score") or 0.0) for r in records]
    trends = [float(r.get("trend_score") or 0.0) for r in records]
    opps = [float(r.get("opportunity_score") or 5.0) for r in records]
    pop_s = [max(85.0, float(r.get("popularity_score") or 50.0) * 2.5) for r in records]

    ax1.axvspan(7.0, 10.2, ymin=0.45, ymax=1.0, color="#ECFDF5", alpha=0.8)
    ax1.axvline(7.0, color="#0F766E", linestyle="--", linewidth=0.9, alpha=0.7)
    ax1.axhline(7.0, color="#0284C7", linestyle="--", linewidth=0.9, alpha=0.7)
    sc = ax1.scatter(novs, trends, s=pop_s, c=opps, cmap="plasma", alpha=0.86, edgecolors="#0F172A", linewidth=0.9)
    for idx, (r, nx, ty) in enumerate(zip(records[:8], novs[:8], trends[:8]), start=1):
        ax1.annotate(
            f"#{idx} {_ascii_chart_label(r['product_name'], 15)}",
            (nx, ty),
            textcoords="offset points",
            xytext=(5, 4),
            fontsize=7.5,
            fontweight="bold",
            color="#0F172A",
        )
    ax1.text(7.15, 9.5, "PRIORITY LAUNCH ZONE\n(High Novelty + High Trend)", fontsize=7.4, color="#065F46", fontweight="bold")
    ax1.set_xlim(4.8, 10.2)
    ax1.set_ylim(4.8, 10.2)
    ax1.set_xlabel("Novelty Score (0 - 10)", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax1.set_ylabel("Trend Momentum Score (0 - 10)", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax1.set_title("Strategic Commercial Opportunity Quadrant", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    cbar = fig.colorbar(sc, ax=ax1, pad=0.02)
    cbar.set_label("Opp. Score", fontsize=8)

    origin_counts = Counter(
        f"{r.get('country_of_origin', 'Global')} • {_ascii_chart_label(r.get('food_category', ''), 16)}"
        for r in records
    )
    top_orig = origin_counts.most_common(8)
    o_labels = [k for k, _v in reversed(top_orig)]
    o_vals = [v for _k, v in reversed(top_orig)]
    bars_o = ax2.barh(o_labels, o_vals, color="#2563EB", height=0.54)
    max_o = max(o_vals + [2]) * 1.26
    ax2.set_xlim(0, max_o)
    ax2.set_xlabel("Innovations Count", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax2.set_title("Geographic Origin & Category Breakdown", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    for b, v in zip(bars_o, o_vals):
        ax2.text(b.get_width() + max_o * 0.02, b.get_y() + b.get_height() / 2.0, f"{v}", va="center", fontsize=8.5, fontweight="bold", color="#0F172A")

    fig.tight_layout()
    return _fig_to_png_bytes(fig)


def render_social_engagement_and_division_chart(
    all_crawled_sources: list[dict],
    records: list[dict],
) -> io.BytesIO:
    """
    Executive Social Media Traffic & Portfolio Split Chart:
    (Left) Crawled Posts & Measured Engagement per Social Platform
    (Right) Food & Desserts vs. Specialty Beverages Portfolio Split.
    """
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 3.8))
    fig.patch.set_facecolor("white")
    _style_clean_axis(ax1, "x")
    _style_clean_axis(ax2, "y")

    plat_posts: Counter[str] = Counter()
    plat_interactions: Counter[str] = Counter()
    plat_views: Counter[str] = Counter()
    for s in all_crawled_sources:
        p = s.get("social_platform") or "Culinary Web"
        plat_posts[p] += 1
        inter = (
            int(s.get("likes_count") or 0)
            + int(s.get("comments_extracted_count") or 0)
            + int(s.get("shares_count") or 0)
            + int(s.get("saves_count") or 0)
        )
        plat_interactions[p] += inter
        plat_views[p] += int(s.get("views_count") or 0)

    top_plats = [p for p, _c in plat_posts.most_common(7)]
    if not top_plats:
        ax1.text(0.5, 0.5, "No social platform telemetry", ha="center", va="center")
    else:
        p_labels = [_ascii_chart_label(p, 18) for p in reversed(top_plats)]
        p_cnts = [plat_posts[p] for p in reversed(top_plats)]
        p_ints = [plat_interactions[p] for p in reversed(top_plats)]
        p_vws = [plat_views[p] for p in reversed(top_plats)]

        bars_p = ax1.barh(p_labels, p_cnts, color="#0284C7", height=0.54, alpha=0.92)
        max_p = max(p_cnts + [3]) * 1.58
        ax1.set_xlim(0, max_p)
        ax1.set_xlabel("Audited Posts & Recipe Links", fontsize=8.5, fontweight="bold", color="#1E293B")
        ax1.set_title("Social Media Ecosystems & Measured Engagement", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
        for b, cnt, inter, vws in zip(bars_p, p_cnts, p_ints, p_vws):
            eng_tag = ""
            if vws >= 1000:
                eng_tag = f"  •  {vws / 1000:.1f}K views, {inter:,} eng." if vws < 1_000_000 else f"  •  {vws / 1_000_000:.1f}M views, {inter / 1000:.1f}K eng."
            elif vws > 0 or inter > 0:
                eng_tag = f"  •  {inter:,} interactions"
            ax1.text(
                b.get_width() + max_p * 0.02,
                b.get_y() + b.get_height() / 2.0,
                f"{cnt} URLs{eng_tag}",
                va="center",
                fontsize=7.6,
                fontweight="bold",
                color="#1E293B",
            )

    food_recs = [r for r in records if r.get("macro_division") != "MINUMAN"]
    bev_recs = [r for r in records if r.get("macro_division") == "MINUMAN"]
    div_labels = ["DIVISION I:\nFOOD, BAKERY &\nDESSERTS", "DIVISION II:\nBEVERAGES, COFFEE\n& MATCHA"]
    div_counts = [len(food_recs), len(bev_recs)]
    div_avg_pop = [
        (sum(float(r.get("popularity_score") or 0) for r in food_recs) / len(food_recs)) if food_recs else 0.0,
        (sum(float(r.get("popularity_score") or 0) for r in bev_recs) / len(bev_recs)) if bev_recs else 0.0,
    ]
    bars_div = ax2.bar(div_labels, div_counts, color=["#9A3412", "#0F766E"], width=0.42, alpha=0.92)
    max_div = max(div_counts + [2]) * 1.38
    ax2.set_ylim(0, max_div)
    ax2.set_ylabel("Curated Concepts", fontsize=8.5, fontweight="bold", color="#1E293B")
    ax2.set_title("Curated Portfolio Split & Avg. Popularity", fontsize=9.8, fontweight="bold", color="#0F172A", pad=10)
    for b, cnt, apop in zip(bars_div, div_counts, div_avg_pop):
        ax2.text(
            b.get_x() + b.get_width() / 2.0,
            cnt + max_div * 0.03,
            f"{cnt} Concepts\n(Avg Pop: {apop:.1f}/100)",
            ha="center",
            fontsize=8.2,
            fontweight="bold",
            color="#0F172A",
        )

    fig.tight_layout()
    return _fig_to_png_bytes(fig)

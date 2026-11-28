"""
Visibly labeled Demonstration Dataset (`is_demo=True`) ONLY for UI development,
visual inspection, and Plotly chart verification.
NEVER mixed with live discoveries without explicit [DEMO] tagging, and NEVER sent to Telegram.
"""

from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS
from zero_day_fnb_sniper.database.deduplication import canonicalize_url, compute_content_hash, compute_signature_hash
from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    HumanTastingResult,
    PopularityReview,
    Recipe,
    RecipeIngredient,
    SensoryProfile,
    Source,
    TrendMetric,
    utc_now,
)
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate, FoodCategory
from zero_day_fnb_sniper.recipes.recipe_extractor import StandardizedIngredient, StandardizedRecipeModel, recompute_percentages_and_portion
from zero_day_fnb_sniper.recipes.similarity_calibrator import (
    calculate_recipe_similarity,
    calibrate_indonesian_recipe_to_target,
    find_closest_reference_recipe,
)
from zero_day_fnb_sniper.recipes.sop_generator import generate_standard_sop_markdown


def clear_demo_data(session: Session) -> int:
    """Remove all synthetic demonstration records (`is_demo=True`) from SQLite."""
    demo_ids = list(session.scalars(select(Discovery.id).where(Discovery.is_demo.is_(True))).all())
    session.execute(delete(Source).where(Source.is_demo.is_(True)))
    if demo_ids:
        session.execute(delete(Discovery).where(Discovery.id.in_(demo_ids)))
    session.flush()
    return len(demo_ids)


def seed_demo_data(session: Session) -> int:
    """Idempotently seed 4 rich [DEMO] UI preview records across Tier 1 & Tier 2 hubs."""
    clear_demo_data(session)
    now = utc_now()

    demo_specs = [
        {
            "product_name": "[DEMO] Matcha Strawberry Cream Croissant",
            "original_name": "抹茶いちごクリームクロワッサン",
            "country": "Japan",
            "tier": "Tier 1",
            "category": "Bakery and pastries",
            "description": "Bi-color laminated butter croissant filled with Uji ceremonial matcha mascarpone diplomat, fresh strawberry compote, and tempered white chocolate crunch shell.",
            "base": "Croissant pastry",
            "flavors": ["Matcha", "Strawberry", "White Chocolate"],
            "textures": ["Flaky pastry", "Smooth cream", "Fruit filling"],
            "techniques": ["Layered pastry", "Whipped cream preparation", "Controlled filling assembly"],
            "ingredients": [("bread flour", 70, "g", "Base"), ("unsalted butter", 45, "g", "Base"), ("heavy whipping cream", 45, "ml", "Structure"), ("ceremonial matcha", 4.5, "g", "Flavor"), ("strawberry", 35, "g", "Flavor"), ("white chocolate", 20, "g", "Flavor")],
            "id_ingredients": [("bread flour", 70, "g", "Base"), ("unsalted butter", 45, "g", "Base"), ("heavy whipping cream", 45, "ml", "Structure"), ("ceremonial matcha", 4.5, "g", "Flavor"), ("strawberry", 35, "g", "Flavor"), ("white chocolate", 20, "g", "Flavor")],
            "novelty": 8.4,
            "trend": 8.1,
            "commercial": 7.8,
            "url": "https://demo-example.invalid/tokyo/matcha-strawberry-croissant",
            "source_cat": "Food Publications",
            "hours_ago": 6,
            "dims": {"sweetness": 68, "bitterness": 36, "umami": 42, "creaminess": 78, "acidity": 44, "sourness": 38, "crispiness": 84, "crunchiness": 76, "smoothness": 74, "richness": 79, "aroma_intensity": 82, "refreshing_sensation": 48, "chewiness": 35, "saltiness": 18, "spiciness": 0},
            "synergy": "White chocolate cocoa butter buffers Uji matcha catechin astringency while strawberry malic acid cuts heavy dairy richness.",
            "sell_price": 52000.0,
            "why_works_id": "Matcha and strawberry have high recognition in Jakarta/Surabaya artisan bakeries; laminated pastry elevates perceived ticket price.",
            "why_fail_id": "High tropical humidity softens croissant crust within 3 hours without controlled crispness packaging.",
            "human_tasting": {"sweetness": 64.0, "bitterness": 40.0, "creaminess": 80.0, "crispiness": 82.0, "acidity": 46.0},
        },
        {
            "product_name": "[DEMO] Koji Brown Butter Espresso Cloud",
            "original_name": "누룩 브라운버터 에스프레소 클라우드",
            "country": "South Korea",
            "tier": "Tier 1",
            "category": "Coffee and espresso",
            "description": "Double ristretto layered over chilled rice-koji enzymatic syrup and topped with salted browned-butter cream microfoam.",
            "base": "Espresso Milk Beverage",
            "flavors": ["Espresso", "Koji Umami", "Brown Butter"],
            "textures": ["Silky microfoam", "Clean liquid body"],
            "techniques": ["Koji fermentation", "Brown butter infusion", "Microfoam aeration"],
            "ingredients": [("espresso", 60, "ml", "Base"), ("whole milk", 120, "ml", "Base"), ("koji rice", 20, "g", "Flavor"), ("unsalted butter", 10, "g", "Flavor"), ("heavy whipping cream", 30, "ml", "Texture"), ("sea salt", 1.0, "g", "Flavor")],
            "id_ingredients": [("espresso", 60, "ml", "Base"), ("whole milk", 120, "ml", "Base"), ("gula aren", 18, "g", "Flavor"), ("unsalted butter", 10, "g", "Flavor"), ("heavy whipping cream", 30, "ml", "Texture"), ("sea salt", 1.0, "g", "Flavor")],
            "novelty": 8.9,
            "trend": 7.9,
            "commercial": 8.2,
            "url": "https://demo-example.invalid/seoul/koji-brown-butter-espresso",
            "source_cat": "Commercial Sources",
            "hours_ago": 14,
            "dims": {"sweetness": 52, "bitterness": 58, "umami": 64, "creaminess": 74, "acidity": 30, "sourness": 18, "crispiness": 0, "crunchiness": 0, "smoothness": 86, "richness": 75, "aroma_intensity": 88, "refreshing_sensation": 42, "chewiness": 0, "saltiness": 38, "spiciness": 0},
            "synergy": "Enzymatic koji sugars and nutty diacetyl from browned butter amplify espresso Maillard pyrazines while suppressing harsh roast bitterness.",
            "sell_price": 42000.0,
            "why_works_id": "Builds naturally on Indonesia's popular sea-salt cream coffee segment with higher savory complexity and fast bar assembly.",
            "why_fail_id": "Koji rice must be sourced reliably or substituted carefully with fermented palm-caramel emulsion to keep Halal & cost discipline.",
            "human_tasting": None,
        },
        {
            "product_name": "[DEMO] Black Sesame Mochi Oat Latte",
            "original_name": "黑芝麻麻糬燕麥拿鐵",
            "country": "Taiwan",
            "tier": "Tier 1",
            "category": "Non-coffee beverages",
            "description": "Roasted black sesame oat milk emulsion crowned with drinkable stretched glutinous rice mochi foam and toasted kinako dust.",
            "base": "Plant Milk Beverage",
            "flavors": ["Black Sesame", "Toasted Oat", "Gula Aren"],
            "textures": ["Creamy emulsion", "Elastic drinkable mochi"],
            "techniques": ["Stone-ground sesame emulsification", "Steamed mochi whipping"],
            "ingredients": [("oat milk", 160, "ml", "Base"), ("black sesame paste", 28, "g", "Flavor"), ("rice flour", 18, "g", "Texture"), ("granulated sugar", 14, "g", "Flavor"), ("heavy whipping cream", 30, "ml", "Texture")],
            "id_ingredients": [("oat milk", 160, "ml", "Base"), ("black sesame paste", 26, "g", "Flavor"), ("rice flour", 18, "g", "Texture"), ("gula aren", 16, "g", "Flavor"), ("coconut cream", 30, "ml", "Texture")],
            "novelty": 7.8,
            "trend": 8.4,
            "commercial": 8.6,
            "url": "https://demo-example.invalid/taipei/black-sesame-mochi-latte",
            "source_cat": "Food Communities",
            "hours_ago": 20,
            "dims": {"sweetness": 60, "bitterness": 28, "umami": 48, "creaminess": 85, "acidity": 8, "sourness": 5, "crispiness": 0, "crunchiness": 12, "smoothness": 78, "richness": 82, "aroma_intensity": 84, "refreshing_sensation": 30, "chewiness": 74, "saltiness": 22, "spiciness": 0},
            "synergy": "Oat maltose and coconut/cream lipids suspend nutty sesamol aromatics while gelatinized rice amylopectin provides interactive chew without boba pearls.",
            "sell_price": 38000.0,
            "why_works_id": "Strong dairy-free / oat-milk momentum and visual monochrome contrast make it highly attractive for mall tea & coffee kiosks.",
            "why_fail_id": "Liquid mochi thickens over 4 hours in chillers unless hydration ratio is tuned.",
            "human_tasting": None,
        },
        {
            "product_name": "[DEMO] Miso Honey Yuzu Burnt Tart",
            "original_name": "Miso Honey Yuzu Tart",
            "country": "Australia",
            "tier": "Tier 2",
            "category": "Desserts",
            "description": "Torched savory white-miso custard tart glazed with bright yuzu honey gel inside a crisp browned-butter sablé shell.",
            "base": "Custard Pastry Tart",
            "flavors": ["Yuzu Citrus", "White Miso", "Wildflower Honey"],
            "textures": ["Crisp sable crust", "Silky torched custard"],
            "techniques": ["Bruleed custard finish", "Fermented umami caramelization"],
            "ingredients": [("cake flour", 45, "g", "Base"), ("unsalted butter", 28, "g", "Base"), ("cream cheese", 50, "g", "Structure"), ("white miso", 8, "g", "Flavor"), ("yuzu juice", 22, "ml", "Flavor"), ("honey", 16, "g", "Flavor"), ("egg", 30, "g", "Structure")],
            "id_ingredients": [("cake flour", 45, "g", "Base"), ("unsalted butter", 28, "g", "Base"), ("cream cheese", 50, "g", "Structure"), ("white miso", 8, "g", "Flavor"), ("calamansi", 24, "g", "Flavor"), ("honey", 16, "g", "Flavor"), ("egg", 30, "g", "Structure")],
            "novelty": 8.1,
            "trend": 7.4,
            "commercial": 7.7,
            "url": "https://demo-example.invalid/melbourne/miso-honey-yuzu-tart",
            "source_cat": "Food Publications",
            "hours_ago": 36,
            "dims": {"sweetness": 58, "bitterness": 16, "umami": 56, "creaminess": 72, "acidity": 76, "sourness": 68, "crispiness": 74, "crunchiness": 66, "smoothness": 84, "richness": 70, "aroma_intensity": 80, "refreshing_sensation": 64, "chewiness": 14, "saltiness": 42, "spiciness": 0},
            "synergy": "White miso amino acids deepen honey caramel notes on torching while yuzu/calamansi terpenes cut through baked cream cheese richness.",
            "sell_price": 46000.0,
            "why_works_id": "Swapping imported yuzu for fresh Indonesian jeruk kunci (calamansi) cuts citrus cost by >80% while retaining bright floral acidity.",
            "why_fail_id": "Savory miso dessert positioning requires clear menu storytelling for conservative sweet-tooth shoppers.",
            "human_tasting": None,
        },
    ]

    for idx, spec in enumerate(demo_specs, start=1):
        sig = compute_signature_hash(spec["base"], spec["flavors"], spec["techniques"])
        opp = round(0.35 * spec["novelty"] + 0.30 * spec["trend"] + 0.35 * spec["commercial"], 2)
        disc_time = now - timedelta(hours=spec["hours_ago"])

        d = Discovery(
            product_name=spec["product_name"],
            original_name=spec["original_name"],
            country_of_origin=spec["country"],
            geographic_tier=spec["tier"],
            food_category=spec["category"],
            description=spec["description"],
            main_ingredients_json=json.dumps([i[0] for i in spec["ingredients"]]),
            flavor_combinations_json=json.dumps(spec["flavors"]),
            cooking_techniques_json=json.dumps(spec["techniques"]),
            texture_characteristics_json=json.dumps(spec["textures"]),
            presentation_appearance="Artisan plated/layered presentation [DEMO]",
            original_source_url=spec["url"],
            published_at=disc_time - timedelta(hours=2),
            discovered_at=disc_time,
            last_seen_at=now,
            source_credibility=0.80,
            supporting_references_json=json.dumps([spec["url"]]),
            base_component=spec["base"],
            flavor_summary=", ".join(spec["flavors"]),
            texture_summary=", ".join(spec["textures"]),
            technique_summary=", ".join(spec["techniques"]),
            signature_hash=sig,
            novelty_score=spec["novelty"],
            novelty_breakdown_json=json.dumps({"why_it_matters": spec["synergy"]}),
            trend_score=spec["trend"],
            commercial_score=spec["commercial"],
            opportunity_score=opp,
            status="qualified",
            is_demo=True,
            model_used="demo-preview-generator",
            confidence_level="medium",
            validation_status="DEMONSTRATION_DATA_UI_PREVIEW",
            evidence_urls_json=json.dumps([spec["url"]]),
        )
        session.add(d)
        session.flush()

        demo_platforms = [
            ("Tabelog JP", "YouTube", "Reddit"),
            ("Naver Blog", "Instagram", "TikTok"),
            ("Dcard TW", "TikTok", "YouTube"),
            ("Web Culinary / Blog", "Reddit", "Instagram"),
        ][(idx - 1) % 4]

        for hop_i, plat_name in enumerate(demo_platforms):
            hop_url = spec["url"] if hop_i == 0 else f"{spec['url']}/hop-{hop_i}-{plat_name.lower().split()[0]}"
            session.add(
                Source(
                    discovery_id=d.id,
                    url=hop_url,
                    canonical_url=canonicalize_url(hop_url),
                    content_hash=compute_content_hash(f"{spec['description']}|{hop_i}"),
                    title=f"{spec['product_name']} ({plat_name})",
                    domain="demo-example.invalid",
                    social_platform=plat_name,
                    crawl_depth=hop_i,
                    parent_url=spec["url"] if hop_i > 0 else None,
                    comments_extracted_count=14 if plat_name == "Reddit" else 0,
                    country=spec["country"],
                    language="en",
                    source_category="Social Media" if plat_name in ("TikTok", "Instagram", "YouTube") else spec["source_cat"],
                    published_at=disc_time - timedelta(hours=2 + hop_i),
                    discovered_at=disc_time,
                    last_seen_at=now,
                    raw_content=spec["description"],
                    credibility_score=round(0.84 - 0.05 * hop_i, 2),
                    credibility_notes="Synthetic demonstration source for PDF/UI inspection",
                    extraction_status="demo_preview",
                    is_demo=True,
                )
            )

        # Build 15-dim sensory profile
        dims_json = {}
        for dim in SENSORY_DIMENSIONS:
            score_val = float(spec["dims"].get(dim, 0))
            dims_json[dim] = {
                "estimated_score": score_val,
                "applicable": score_val > 0,
                "confidence_level": "medium",
                "supporting_evidence": f"[DEMO] Derived from {spec['base']} and {', '.join(spec['flavors'])}",
                "reasoning": f"Predicted {dim} score based on demonstration recipe ratios.",
                "validation_status": "AI_PREDICTED_UNTESTED",
            }
        contribs = {
            ing_name: {
                "aroma_intensity": 65.0 if idx_i == 0 else 50.0,
                "sweetness": 60.0 if "sugar" in ing_name or "chocolate" in ing_name or "gula" in ing_name else 20.0,
                "richness": 70.0 if "butter" in ing_name or "cream" in ing_name or "paste" in ing_name else 25.0,
            }
            for idx_i, (ing_name, *_rest) in enumerate(spec["ingredients"][:4])
        }
        session.add(
            SensoryProfile(
                discovery_id=d.id,
                dimensions_json=json.dumps(dims_json),
                base_element=spec["base"],
                flavor_elements_json=json.dumps(spec["flavors"]),
                texture_elements_json=json.dumps(spec["textures"]),
                technique_elements_json=json.dumps(spec["techniques"]),
                synergy_explanation=spec["synergy"],
                dominant_flavor_ingredient=spec["flavors"][0],
                balancing_ingredient=spec["flavors"][-1],
                aroma_ingredient=spec["flavors"][0],
                texture_ingredient=spec["textures"][0],
                scientific_references_note=json.dumps(
                    {
                        "note": "[DEMO] Culinary food-chemistry synergy preview; requires physical panel testing.",
                        "ingredient_contributions": contribs,
                    }
                ),
                model_used="demo-preview-generator",
                confidence_level="medium",
                validation_status="AI_PREDICTED_UNTESTED",
            )
        )

        session.add(
            TrendMetric(
                discovery_id=d.id,
                recorded_at=disc_time,
                independent_source_count=2 if idx % 2 == 0 else 3,
                mentions_24h=2,
                mentions_7d=4,
                mention_growth_rate=None,
                countries_detected_json=json.dumps([spec["country"]]),
                geographic_spread_count=1,
                verified_engagement_json=None,
                commercial_adoption_signals_json=json.dumps(["[DEMO] Specialty flagship seasonal menu"]),
                emerging_vs_established="Emerging",
                trend_score=spec["trend"],
                measured_vs_estimated_summary="[DEMO] Synthetic UI preview record — NOT a real market observation.",
                evidence_urls_json=json.dumps([spec["url"]]),
                model_used="demo-preview-generator",
                confidence_level="medium",
                validation_status="DEMONSTRATION_DATA",
            )
        )

        # Build Versions A, B (calibrated 90-95% similarity), C & calculate HPP from reference catalog
        from zero_day_fnb_sniper.intelligence.commercial_analyzer import compute_recipe_cost

        def _make_base_model(code: str, name: str, lines_raw: list, comp: int) -> StandardizedRecipeModel:
            std_l = [
                StandardizedIngredient(
                    ingredient_name=n,
                    original_measure_text=f"{q}{u}",
                    quantity_value=float(q),
                    unit=u,
                    role=r,
                    is_estimated=True,
                    estimation_note="[DEMO] Preview formulation target",
                )
                for n, q, u, r in lines_raw
            ]
            psz = recompute_percentages_and_portion(std_l)
            return StandardizedRecipeModel(
                version_code=code,
                version_name=name,
                product_overview=f"[DEMO] {spec['description']}",
                ingredients=std_l,
                equipment=["Digital scale (0.1g)", "Standard cafe/pastry station"],
                sop_steps=[
                    "Weigh all base and flavor components to 0.1g precision.",
                    "Prepare emulsion/base following thermal control target.",
                    "Assemble layers immediately prior to quality check.",
                ],
                cooking_temp_c="4C cold assembly / 185C bake where applicable",
                cooking_duration_min="5–18 min",
                assembly_instructions="Layer base, core flavor filling, and crisp finish.",
                expected_yield="1 portion",
                portion_size_g_or_ml=psz,
                indonesian_substitutions=["See Version B local ingredients (Gula Aren, Calamansi, Coconut Cream)"],
                storage_food_safety="Chill dairy/custard components below 4C.",
                reference_urls=[spec["url"]],
                independent_source_count=1,
                production_complexity=comp,
                advantages=["[DEMO] Standardized metric SOP"],
                disadvantages=["[DEMO] Requires physical R&D bench validation"],
                validation_status="DEMONSTRATION_DATA_UNVALIDATED",
            )

        ver_a_model = _make_base_model("VERSION_A", "VERSION A — ORIGINAL RECONSTRUCTION", spec["ingredients"], 7)
        ver_a_model.similarity_to_original_pct = 100.0
        draft_b_model = _make_base_model("VERSION_B", "VERSION B — INDONESIAN LOCALIZED ADAPTATION", spec["id_ingredients"], 5)
        ver_b_model, _sim_rep = calibrate_indonesian_recipe_to_target(
            original=ver_a_model,
            draft_b=draft_b_model,
            target_min=90.0,
            target_max=95.0,
        )
        ver_c_model = _make_base_model("VERSION_C", "VERSION C — COMMERCIAL OPTIMIZATION", spec["id_ingredients"], 3)
        sim_c = calculate_recipe_similarity(ver_a_model, ver_c_model)
        ver_c_model.similarity_to_original_pct = sim_c.overall_similarity_pct
        ver_c_model.similarity_breakdown = {
            "overall_similarity_pct": sim_c.overall_similarity_pct,
            "sensory_similarity_pct": sim_c.sensory_similarity_pct,
            "macro_ratio_similarity_pct": sim_c.macro_ratio_similarity_pct,
            "texture_technique_similarity_pct": sim_c.texture_technique_similarity_pct,
            "substitution_fidelity_pct": sim_c.substitution_fidelity_pct,
        }

        demo_cand = DiscoveredFoodCandidate(
            product_name=spec["product_name"],
            original_name=spec["original_name"],
            country_of_origin=spec["country"],
            food_category=FoodCategory(spec["category"]),
            description=spec["description"],
            main_ingredients=[i[0] for i in spec["ingredients"]],
            flavor_combinations=spec["flavors"],
            cooking_techniques=spec["techniques"],
            texture_characteristics=spec["textures"],
            original_source_url=spec["url"],
            base_component=spec["base"],
            flavor_summary=", ".join(spec["flavors"]),
            texture_summary=", ".join(spec["textures"]),
            technique_summary=", ".join(spec["techniques"]),
        )
        closest = find_closest_reference_recipe(demo_cand, [ver_a_model], ver_a_model)
        d.closest_recipe_title = f"[DEMO] {closest.closest_culinary_archetype}"
        d.closest_recipe_url = spec["url"]
        d.closest_recipe_match_pct = closest.match_pct
        d.closest_culinary_archetype = closest.closest_culinary_archetype

        demo_pop_scores = [89.4, 86.2, 91.5, 81.8]
        demo_ratings_5 = [4.75, 4.68, 4.82, 4.55]
        demo_rev_counts = [42, 28, 65, 19]
        d.popularity_score = demo_pop_scores[(idx - 1) % 4]
        d.enjoyment_rating_5 = demo_ratings_5[(idx - 1) % 4]
        d.enjoyment_score_100 = round(d.enjoyment_rating_5 * 20.0, 1)
        d.review_count_observed = demo_rev_counts[(idx - 1) % 4]
        d.rating_basis = "DEMONSTRATION_PREVIEW_RATING"

        session.add(
            PopularityReview(
                discovery_id=d.id,
                popularity_score=d.popularity_score,
                enjoyment_rating_5=d.enjoyment_rating_5,
                enjoyment_score_100=d.enjoyment_score_100,
                measured_web_rating_5=d.enjoyment_rating_5,
                review_count_observed=d.review_count_observed,
                independent_sources_count=3,
                reddit_upvotes=120 - idx * 15,
                positive_highlights_json=json.dumps(
                    [
                        f"[DEMO] Harmonious flavor balance between {spec['flavors'][0]} and {spec['flavors'][-1]}",
                        f"[DEMO] Signature {spec['textures'][0].lower()} delivers standout mouthfeel contrast",
                    ]
                ),
                negative_complaints_json=json.dumps(
                    ["[DEMO] Premium price point; delicate texture requires strict temperature control"]
                ),
                review_snippets_json=json.dumps(
                    [
                        {
                            "quote": f"[DEMO] The {spec['flavors'][0]} note shines clearly while staying balanced and never cloying.",
                            "source_url": spec["url"],
                            "sentiment": "positive",
                        }
                    ]
                ),
                rating_basis="DEMONSTRATION_PREVIEW_RATING",
                model_used="demo-preview-generator",
            )
        )

        for rec_model in (ver_a_model, ver_b_model, ver_c_model):
            v_code = rec_model.version_code
            v_name = rec_model.version_name
            comp_lvl = rec_model.production_complexity
            std_lines = rec_model.ingredients
            cost_info = compute_recipe_cost(session, rec_model)
            sop_md = generate_standard_sop_markdown(
                spec["product_name"],
                spec["original_name"],
                rec_model,
                estimated_cost_label=(
                    f"IDR {cost_info.ingredient_cost_per_portion_idr:,.0f} ({cost_info.pricing_verification_status})"
                    if cost_info.ingredient_cost_per_portion_idr is not None
                    else "Unverified"
                ),
            )
            rec_row = Recipe(
                discovery_id=d.id,
                version_code=v_code,
                version_name=v_name,
                product_overview=rec_model.product_overview,
                equipment_json=json.dumps(rec_model.equipment),
                sop_steps_json=json.dumps(rec_model.sop_steps),
                cooking_temp_c=rec_model.cooking_temp_c,
                cooking_duration_min=rec_model.cooking_duration_min,
                assembly_instructions=rec_model.assembly_instructions,
                expected_yield=rec_model.expected_yield,
                portion_size_g_or_ml=rec_model.portion_size_g_or_ml,
                estimated_portion_cost_idr=cost_info.ingredient_cost_per_portion_idr,
                indonesian_substitutions_json=json.dumps(rec_model.indonesian_substitutions, ensure_ascii=False),
                formulation_improvements_json=json.dumps(rec_model.formulation_improvements),
                storage_food_safety=rec_model.storage_food_safety,
                reconstruction_rationale=rec_model.reconstruction_rationale,
                ingredient_differences_json=json.dumps(rec_model.ingredient_differences, ensure_ascii=False),
                expected_sensory_differences=rec_model.expected_sensory_differences,
                production_complexity=comp_lvl,
                advantages_json=json.dumps(rec_model.advantages),
                disadvantages_json=json.dumps(rec_model.disadvantages),
                reference_urls_json=json.dumps(rec_model.reference_urls),
                independent_source_count=1,
                sop_markdown=sop_md,
                similarity_to_original_pct=rec_model.similarity_to_original_pct,
                similarity_breakdown_json=json.dumps(rec_model.similarity_breakdown),
                line_mapping_json=json.dumps(rec_model.line_mapping, ensure_ascii=False),
                model_used="demo-preview-generator",
                confidence_level="medium",
                validation_status="DEMONSTRATION_DATA_UNVALIDATED",
            )
            session.add(rec_row)
            session.flush()

            for ln in std_lines:
                session.add(
                    RecipeIngredient(
                        recipe_id=rec_row.id,
                        ingredient_name=ln.ingredient_name,
                        original_measure_text=ln.original_measure_text,
                        quantity_value=ln.quantity_value,
                        unit=ln.unit,
                        percentage_of_total=ln.percentage_of_total,
                        role=ln.role,
                        is_estimated=ln.is_estimated,
                        estimation_note=ln.estimation_note,
                        estimated_cost_idr=ln.estimated_cost_idr,
                        price_verified=ln.price_verified,
                    )
                )

            if v_code == "VERSION_B":
                total_hpp = cost_info.total_production_cost_idr
                sell = spec["sell_price"]
                gp = round(sell - total_hpp, 0) if total_hpp is not None else None
                gm = round((gp / sell) * 100.0, 2) if gp is not None and sell > 0 else None
                session.add(
                    CommercialEstimate(
                        discovery_id=d.id,
                        ingredient_cost_per_portion_idr=cost_info.ingredient_cost_per_portion_idr,
                        production_overhead_idr=cost_info.production_overhead_idr,
                        total_production_cost_idr=total_hpp,
                        suggested_selling_price_idr=sell,
                        gross_profit_per_portion_idr=gp,
                        gross_margin_pct=gm,
                        unverified_ingredient_count=cost_info.unverified_ingredient_count,
                        pricing_verification_status=cost_info.pricing_verification_status,
                        production_difficulty=5,
                        equipment_requirements_json=json.dumps(["Standard cafe/pastry station"]),
                        indonesian_ingredient_availability="High" if cost_info.missing_price_ingredients == [] else "Medium",
                        shelf_life_considerations="24–48h chilled storage for creams/fillings.",
                        scalability_score=8.0,
                        target_customers_json=json.dumps(["Urban Tier-1 Specialty Cafe Consumers", "Gen-Z & Young Professionals"]),
                        opportunity_score=opp,
                        why_it_works_indonesia=spec["why_works_id"],
                        why_it_might_fail_indonesia=spec["why_fail_id"],
                        model_used="demo-preview-generator",
                        confidence_level="medium",
                        validation_status="DEMONSTRATION_DATA_UNVALIDATED",
                    )
                )

        if spec["human_tasting"]:
            session.add(
                HumanTastingResult(
                    discovery_id=d.id,
                    version_tested="VERSION_A",
                    panelist_name="R&D Demo Panel",
                    dimensions_scores_json=json.dumps(spec["human_tasting"]),
                    overall_score=86.0,
                    sensory_notes="[DEMO] Bench preview showing AI-vs-Human radar overlay.",
                    mean_absolute_error_vs_ai=2.8,
                )
            )

    session.flush()
    return len(demo_specs)

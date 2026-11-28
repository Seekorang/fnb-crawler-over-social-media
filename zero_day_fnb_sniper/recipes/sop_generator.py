"""
Standard Operating Procedure (SOP) generator producing the mandatory 14-section
Standard Recipe Format (Sections A through N).
"""

from __future__ import annotations

from zero_day_fnb_sniper.recipes.recipe_extractor import StandardizedRecipeModel


def generate_standard_sop_markdown(
    product_name: str,
    original_name: str,
    recipe: StandardizedRecipeModel,
    estimated_cost_label: str = "Unverified — pending local ingredient pricing",
    indonesian_substitutions: list[str] | None = None,
) -> str:
    """Render complete Standard Recipe Format containing all mandatory sections A through N."""
    subs = indonesian_substitutions or recipe.indonesian_substitutions or [
        "See Version B Indonesian Market Adaptation for local substitutions."
    ]
    improvements = recipe.formulation_improvements or [
        "Run 3 bench trials adjusting sweetness Brix and emulsion stability under 28C ambient service."
    ]

    ing_rows = [
        "| Ingredient | Standardized Qty | Unit | % Batch | Role | Original / Note |",
        "|---|---:|:---:|---:|---|---|",
    ]
    for ing in recipe.ingredients:
        est_flag = " *(Est. starting point)*" if ing.is_estimated else ""
        note_txt = ing.estimation_note or ing.original_measure_text
        ing_rows.append(
            f"| {ing.ingredient_name} | {ing.quantity_value:.1f} | {ing.unit} | "
            f"{ing.percentage_of_total:.1f}% | {ing.role} | {note_txt}{est_flag} |"
        )
    if len(ing_rows) == 2:
        ing_rows.append("| (No ingredients parsed) | 0.0 | g | 0.0% | - | Requires R&D formulation |")

    equip_md = "\n".join(f"- {e}" for e in (recipe.equipment or ["Standard cafe/pastry prep tools"]))
    steps_md = "\n".join(
        f"{idx}. {step}" for idx, step in enumerate(recipe.sop_steps or ["Step 1: Prepare base and test batch."], start=1)
    )
    subs_md = "\n".join(f"- {s}" for s in subs)
    imp_md = "\n".join(f"- {imp}" for imp in improvements)
    refs_md = (
        "\n".join(f"{idx}. {u}" for idx, u in enumerate(recipe.reference_urls, start=1))
        if recipe.reference_urls
        else "No external public recipe URLs found; generated as R&D starting inference."
    )

    sections = [
        f"# {product_name} ({original_name}) — {recipe.version_name}",
        "",
        "## A. Product Overview",
        recipe.product_overview or f"Standardized R&D formulation for {product_name}.",
        "",
        "## B. Ingredient Table (Metric g / ml)",
        "\n".join(ing_rows),
        "",
        "## C. Preparation Equipment",
        equip_md,
        "",
        "## D. Step-by-Step SOP",
        steps_md,
        "",
        "## E. Cooking Temperature and Duration",
        f"- Temperature: {recipe.cooking_temp_c}",
        f"- Duration: {recipe.cooking_duration_min}",
        "",
        "## F. Assembly Instructions",
        recipe.assembly_instructions or "Assemble base, flavor layer, and crisp garnish immediately before service.",
        "",
        "## G. Expected Yield",
        recipe.expected_yield,
        "",
        "## H. Portion Size",
        f"{recipe.portion_size_g_or_ml:.1f} g/ml per batch/portion",
        "",
        "## I. Estimated Ingredient Cost",
        estimated_cost_label,
        "",
        "## J. Local Indonesian Ingredient Substitutions",
        subs_md,
        "",
        "## K. Potential Formulation Improvements",
        imp_md,
        "",
        "## L. Storage and Food Safety Considerations",
        recipe.storage_food_safety or "Keep dairy/emulsion components chilled below 4C; discard after 48h unless pasteurized.",
        "",
        "## M. Original Recipe References",
        f"Independent public references retrieved: {recipe.independent_source_count}",
        refs_md,
        "",
        "## N. Confidence and Validation Status",
        f"- Confidence Level: {recipe.confidence_level}",
        f"- Validation Status: {recipe.validation_status} (NOT commercially or laboratory validated without physical testing)",
    ]
    return "\n".join(sections)

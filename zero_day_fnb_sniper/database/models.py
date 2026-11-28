"""
SQLAlchemy 2.x ORM models for all 12 persistent SQLite tables in ZERO-DAY F&B SNIPER 2.0.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return UTC timestamp stored cleanly in SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Discovery(Base):
    """Primary discovered food/beverage innovation record."""

    __tablename__ = "discoveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    original_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    country_of_origin: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    geographic_tier: Mapped[str] = mapped_column(String(20), nullable=False, default="Tier 2")
    food_category: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    main_ingredients_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    flavor_combinations_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    cooking_techniques_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    texture_characteristics_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    presentation_appearance: Mapped[str] = mapped_column(Text, nullable=False, default="")

    original_source_url: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    original_launch_date: Mapped[str | None] = mapped_column(String(100), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    image_urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    source_credibility: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    supporting_references_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    # Flavor decomposition components for signature hashing
    base_component: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    flavor_summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    texture_summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    technique_summary: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    signature_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    # Multi-dimensional intelligence scores (0-10)
    novelty_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    novelty_breakdown_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    trend_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    commercial_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    opportunity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    whitelisted_boost: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Popularity, customer enjoyment rating, and closest reference recipe metadata
    popularity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    enjoyment_rating_5: Mapped[float | None] = mapped_column(Float, nullable=True)
    enjoyment_score_100: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_count_observed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rating_basis: Mapped[str] = mapped_column(
        String(80), nullable=False, default="NO_PUBLIC_REVIEWS_AVAILABLE"
    )
    closest_recipe_title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    closest_recipe_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    closest_recipe_match_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    closest_culinary_archetype: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    # Provenance & Anti-Hallucination metadata
    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    confidence_level: Mapped[str] = mapped_column(String(30), nullable=False, default="medium")
    validation_status: Mapped[str] = mapped_column(String(80), nullable=False, default="AI_EXTRACTED_UNVERIFIED")
    evidence_urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Relationships
    sources: Mapped[list["Source"]] = relationship(
        back_populates="discovery", cascade="all, delete-orphan"
    )
    recipes: Mapped[list["Recipe"]] = relationship(
        back_populates="discovery", cascade="all, delete-orphan"
    )
    sensory_profile: Mapped["SensoryProfile | None"] = relationship(
        back_populates="discovery", uselist=False, cascade="all, delete-orphan"
    )
    trend_metrics: Mapped[list["TrendMetric"]] = relationship(
        back_populates="discovery", cascade="all, delete-orphan"
    )
    commercial_estimate: Mapped["CommercialEstimate | None"] = relationship(
        back_populates="discovery", uselist=False, cascade="all, delete-orphan"
    )
    human_tastings: Mapped[list["HumanTastingResult"]] = relationship(
        back_populates="discovery", cascade="all, delete-orphan"
    )
    popularity_review: Mapped["PopularityReview | None"] = relationship(
        back_populates="discovery", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_discoveries_status_novelty", "status", "novelty_score"),
        Index("ix_discoveries_country_category", "country_of_origin", "food_category"),
    )


class Source(Base):
    """Crawled or indexed web source linked to discoveries."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="SET NULL"), nullable=True, index=True
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(768), unique=True, nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    domain: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    social_platform: Mapped[str] = mapped_column(
        String(80), nullable=False, default="Web Culinary / Blog", index=True
    )
    crawl_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    parent_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    comments_extracted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    views_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    likes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shares_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    saves_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    engagement_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    creator_handle: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    country: Mapped[str] = mapped_column(String(100), nullable=False, default="Unknown")
    language: Mapped[str] = mapped_column(String(20), nullable=False, default="en")
    source_category: Mapped[str] = mapped_column(String(100), nullable=False, default="Food Publications", index=True)

    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    raw_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extracted_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    credibility_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    credibility_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_advertisement: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    robots_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    extraction_status: Mapped[str] = mapped_column(String(60), nullable=False, default="extracted")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    discovery: Mapped["Discovery | None"] = relationship(back_populates="sources")


class Recipe(Base):
    """Standardized recipe reconstructions (SOURCE_REF, VERSION_A, VERSION_B, VERSION_C)."""

    __tablename__ = "recipes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_code: Mapped[str] = mapped_column(String(30), nullable=False, default="VERSION_A", index=True)
    version_name: Mapped[str] = mapped_column(String(255), nullable=False)
    product_overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    equipment_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    sop_steps_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    cooking_temp_c: Mapped[str] = mapped_column(String(120), nullable=False, default="Not specified")
    cooking_duration_min: Mapped[str] = mapped_column(String(120), nullable=False, default="Not specified")
    assembly_instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expected_yield: Mapped[str] = mapped_column(String(120), nullable=False, default="1 portion")
    portion_size_g_or_ml: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    estimated_portion_cost_idr: Mapped[float | None] = mapped_column(Float, nullable=True)

    indonesian_substitutions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    formulation_improvements_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    storage_food_safety: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reconstruction_rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")

    ingredient_differences_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    cost_difference_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_sensory_differences: Mapped[str] = mapped_column(Text, nullable=False, default="")
    production_complexity: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    advantages_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    disadvantages_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    reference_urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    independent_source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sop_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # Quantitative similarity calibration vs original recipe (target 90-95% for Indonesian adjusted version)
    similarity_to_original_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    similarity_breakdown_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    line_mapping_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    confidence_level: Mapped[str] = mapped_column(String(30), nullable=False, default="medium")
    validation_status: Mapped[str] = mapped_column(
        String(80), nullable=False, default="UNVALIDATED_RND_FORMULATION"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    discovery: Mapped["Discovery"] = relationship(back_populates="recipes")
    ingredients: Mapped[list["RecipeIngredient"]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan"
    )


class Ingredient(Base):
    """Culinary ingredient intelligence & editable Indonesian pricing catalog."""

    __tablename__ = "ingredients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(100), nullable=False, default="General", index=True)

    flavor_characteristics_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    aroma_characteristics_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    texture_contributions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    common_pairings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    indonesian_availability: Mapped[str] = mapped_column(String(80), nullable=False, default="Unknown")
    possible_substitutes_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    allergens_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    unit_price_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    pricing_unit: Mapped[str] = mapped_column(String(20), nullable=False, default="kg")
    price_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    price_source_note: Mapped[str] = mapped_column(
        Text, nullable=False, default="Unverified — requires local supplier input"
    )
    culinary_science_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    recipe_lines: Mapped[list["RecipeIngredient"]] = relationship(back_populates="ingredient_ref")


class RecipeIngredient(Base):
    """Standardized metric line-items belonging to a Recipe."""

    __tablename__ = "recipe_ingredients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ingredient_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ingredient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    original_measure_text: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    quantity_value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    unit: Mapped[str] = mapped_column(String(10), nullable=False, default="g")
    percentage_of_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="Flavor")
    is_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estimation_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    local_substitute: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    estimated_cost_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    recipe: Mapped["Recipe"] = relationship(back_populates="ingredients")
    ingredient_ref: Mapped["Ingredient | None"] = relationship(back_populates="recipe_lines")


class SensoryProfile(Base):
    """15-dimension AI-predicted sensory profile & ingredient synergy analysis."""

    __tablename__ = "sensory_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    dimensions_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    base_element: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    flavor_elements_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    texture_elements_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    technique_elements_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    synergy_explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dominant_flavor_ingredient: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    balancing_ingredient: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    aroma_ingredient: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    texture_ingredient: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    scientific_references_note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    confidence_level: Mapped[str] = mapped_column(String(30), nullable=False, default="medium")
    validation_status: Mapped[str] = mapped_column(
        String(80), nullable=False, default="AI_PREDICTED_UNTESTED"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    discovery: Mapped["Discovery"] = relationship(back_populates="sensory_profile")


class TrendMetric(Base):
    """Longitudinal trend measurements & clearly separated AI adoption estimates."""

    __tablename__ = "trend_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    independent_source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    mentions_24h: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    mentions_7d: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    mention_growth_rate: Mapped[float | None] = mapped_column(Float, nullable=True)

    countries_detected_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    geographic_spread_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    verified_engagement_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    commercial_adoption_signals_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    emerging_vs_established: Mapped[str] = mapped_column(String(50), nullable=False, default="Uncertain")
    trend_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    measured_vs_estimated_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")

    evidence_urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    confidence_level: Mapped[str] = mapped_column(String(30), nullable=False, default="medium")
    validation_status: Mapped[str] = mapped_column(
        String(80), nullable=False, default="MEASURED_AND_AI_ESTIMATED"
    )

    discovery: Mapped["Discovery"] = relationship(back_populates="trend_metrics")


class CommercialEstimate(Base):
    """Indonesian market commercial viability, HPP, pricing, and margin analysis."""

    __tablename__ = "commercial_estimates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    ingredient_cost_per_portion_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    production_overhead_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_production_cost_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    suggested_selling_price_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_profit_per_portion_idr: Mapped[float | None] = mapped_column(Float, nullable=True)
    gross_margin_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    unverified_ingredient_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pricing_verification_status: Mapped[str] = mapped_column(
        String(80), nullable=False, default="UNVERIFIED_NEEDS_USER_INPUT"
    )
    production_difficulty: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    equipment_requirements_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    indonesian_ingredient_availability: Mapped[str] = mapped_column(String(80), nullable=False, default="Medium")
    shelf_life_considerations: Mapped[str] = mapped_column(Text, nullable=False, default="")
    scalability_score: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    target_customers_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    opportunity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    why_it_works_indonesia: Mapped[str] = mapped_column(Text, nullable=False, default="")
    why_it_might_fail_indonesia: Mapped[str] = mapped_column(Text, nullable=False, default="")

    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    confidence_level: Mapped[str] = mapped_column(String(30), nullable=False, default="medium")
    validation_status: Mapped[str] = mapped_column(
        String(80), nullable=False, default="AI_COMMERCIAL_ESTIMATE_UNVALIDATED"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    discovery: Mapped["Discovery"] = relationship(back_populates="commercial_estimate")


class HumanTastingResult(Base):
    """Physical bench tasting results entered by R&D staff to validate AI sensory predictions."""

    __tablename__ = "human_tasting_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_tested: Mapped[str] = mapped_column(String(30), nullable=False, default="VERSION_A")
    panelist_name: Mapped[str] = mapped_column(String(120), nullable=False)
    dimensions_scores_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    overall_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sensory_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mean_absolute_error_vs_ai: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    tested_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    discovery: Mapped["Discovery"] = relationship(back_populates="human_tastings")


class BlacklistRule(Base):
    """Configurable BLACKLIST and WHITELIST rules for filtering & prioritization."""

    __tablename__ = "blacklists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # BLACKLIST / WHITELIST
    target_field: Mapped[str] = mapped_column(String(40), nullable=False)  # PRODUCT/INGREDIENT/CATEGORY/TECHNIQUE/DOMAIN
    term: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("rule_type", "target_field", "term", name="uq_blacklist_rule"),
    )


class SearchHistory(Base):
    """Audit log of executed discovery & recipe queries with cost tracking."""

    __tablename__ = "search_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_string: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(20), nullable=False, default="en", index=True)
    country: Mapped[str] = mapped_column(String(100), nullable=False, default="Global")
    tier: Mapped[str] = mapped_column(String(20), nullable=False, default="Tier 1")
    source_category: Mapped[str] = mapped_column(String(100), nullable=False, default="General")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="exa")
    rolling_window_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    results_returned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_candidates_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)


class ProcessingLog(Base):
    """Pipeline execution, LLM token/cost monitoring, and error recovery logs."""

    __tablename__ = "processing_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    phase_stage: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(20), nullable=False, default="INFO")
    discovery_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    provider: Mapped[str] = mapped_column(String(60), nullable=False, default="system")
    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="SUCCESS")
    detail_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)


class PopularityReview(Base):
    """Popularity score, customer enjoyment / review ratings, and verbatim web review snippets."""

    __tablename__ = "popularity_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discovery_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("discoveries.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    popularity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    enjoyment_rating_5: Mapped[float | None] = mapped_column(Float, nullable=True)
    enjoyment_score_100: Mapped[float | None] = mapped_column(Float, nullable=True)
    measured_web_rating_5: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_count_observed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    independent_sources_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reddit_upvotes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_comments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_shares: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_saves: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_engagement_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    social_posts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    platforms_breakdown_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    positive_highlights_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    negative_complaints_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    review_snippets_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    rating_basis: Mapped[str] = mapped_column(
        String(80), nullable=False, default="NO_PUBLIC_REVIEWS_AVAILABLE"
    )
    model_used: Mapped[str] = mapped_column(String(100), nullable=False, default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    discovery: Mapped["Discovery"] = relationship(back_populates="popularity_review")

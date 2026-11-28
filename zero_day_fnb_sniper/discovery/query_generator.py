"""
Multilingual native-language culinary R&D query generator.
Supports English, Korean, Traditional Chinese, Simplified Chinese, Japanese, and Indonesian
across Tier 1, Tier 2, and Tier 3 geographic priorities without naive "viral" translations.
"""

from __future__ import annotations

from dataclasses import dataclass

from zero_day_fnb_sniper.config import GEOGRAPHIC_TIERS


@dataclass(frozen=True)
class DiscoveryQuery:
    query: str
    language: str
    country: str
    tier: str
    concept_theme: str
    source_category_hint: str


# Native culinary innovation queries grouped by language & concept theme.
# Deliberately focused on menu launches, experimental pairings, fermentation/technique R&D,
# bakery/pastry innovation, and beverage formulation rather than generic "viral" clickbait.
NATIVE_QUERY_TEMPLATES: dict[str, list[tuple[str, str, str]]] = {
    "ko": [
        ("new_menu", "성수동 카페 신메뉴 시그니처 디저트 음료 출시", "Commercial Sources"),
        ("bakery_innovation", "서울 베이커리 페이스트리 신제품 레이어드 크루아상 페스츄리", "Food Publications"),
        ("beverage_formulation", "스페셜티 커피 바리스타 창작 음료 발효 시럽 배합", "Food Publications"),
        ("experimental_pairing", "디저트 셰프 이색 재료 조합 미소 흑임자 유자", "Food Communities"),
        ("unusual_technique", "코지 발효 저온 추출 디저트 베이커리 연구", "Research Sources"),
        ("dessert_concept", "한남동 압구정 신상 파인 디저트 플레이팅 텍스처", "Commercial Sources"),
    ],
    "zh-TW": [
        ("new_menu", "台北 咖啡廳 新品上市 創意甜點 特調飲品", "Commercial Sources"),
        ("bakery_innovation", "台灣 烘焙坊 創新麵包 可頌 千層 季節限定", "Food Publications"),
        ("beverage_formulation", "手搖飲 茶飲 研發 新品 配方 發酵果茶", "Commercial Sources"),
        ("experimental_pairing", "精品甜點 風味搭配 烏龍茶 麻糬 鹹甜", "Food Communities"),
        ("regional_innovation", "台灣在地食材 創意料理 烘焙 應用", "Food Publications"),
    ],
    "ja": [
        ("new_menu", "東京 カフェ 新作スイーツ シグネチャーメニュー 発売", "Commercial Sources"),
        ("bakery_innovation", "ベーカリー 新商品 ペストリー 発酵バター 重層構造", "Food Publications"),
        ("beverage_formulation", "スペシャルティコーヒー 創作ドリンク 日本茶 ペアリング", "Food Publications"),
        ("unusual_technique", "麹 発酵 低温調理 製菓 技術 開発", "Research Sources"),
        ("dessert_concept", "パティスリー 新感覚 食感 ハイブリッドスイーツ", "Commercial Sources"),
    ],
    "zh-CN": [
        ("new_menu", "上海 新式茶饮 咖啡特调 新品发布 门店", "Commercial Sources"),
        ("bakery_innovation", "新中式烘焙 创意面包 酥皮 口感 研发", "Food Publications"),
        ("beverage_formulation", "特调咖啡 果咖 茶底 配方 研发 工艺", "Food Communities"),
        ("experimental_pairing", "跨界风味 甜品 咸甜搭配 发酵风味", "Food Publications"),
        ("novel_ingredient", "食品科学 新原料 植物基 发酵 应用", "Research Sources"),
    ],
    "en": [
        ("new_menu", "specialty cafe new seasonal menu launch signature beverage pastry", "Commercial Sources"),
        ("experimental_pairing", "experimental flavor pairing dessert pastry savory umami chef", "Food Publications"),
        ("beverage_formulation", "coffee roastery signature drink formulation clarified lacto fermented", "Food Publications"),
        ("unusual_technique", "koji fermentation ultrasonic extraction culinary pastry R&D technique", "Research Sources"),
        ("bakery_innovation", "artisan bakery laminated pastry laminated brioche new texture concept", "Food Communities"),
        ("functional_food", "functional beverage adaptogen fermented botanical non-alcoholic formulation", "Food Publications"),
    ],
    "id": [
        ("new_menu", "menu baru kafe specialty kopi artisan pastry peluncuran", "Commercial Sources"),
        ("regional_innovation", "inovasi kuliner nusantara bahan lokal rempah dessert modern", "Food Publications"),
        ("beverage_formulation", "kreasi minuman kopi teh artisan fermentasi lokal", "Food Communities"),
        ("bakery_innovation", "artisan bakery pastry terbaru kombinasi rasa unik Indonesia", "Food Publications"),
    ],
}

_COUNTRY_LOCAL_FLAVOR_HINT: dict[str, str] = {
    "South Korea": "서울 성수",
    "Taiwan": "台北 台中",
    "Japan": "東京 京都",
    "China": "上海 成都",
    "United States": "New York Los Angeles San Francisco",
    "United Kingdom": "London",
    "France": "Paris patisserie boulangerie",
    "Italy": "Milan Rome pasticceria gelato",
    "Australia": "Melbourne Sydney cafe",
    "Singapore": "Singapore cafe bakery",
    "Thailand": "Bangkok specialty cafe",
    "Malaysia": "Kuala Lumpur cafe",
    "Vietnam": "Ho Chi Minh Hanoi specialty coffee",
    "Indonesia": "Jakarta Bandung Bali",
}


class QueryGenerator:
    """Generates targeted multilingual discovery queries across geographic tiers."""

    def generate_queries(
        self,
        tiers: list[str] | None = None,
        languages: list[str] | None = None,
        max_per_country: int = 2,
        include_research_query: bool = True,
    ) -> list[DiscoveryQuery]:
        """Build deduplicated native-language discovery queries prioritized by tier."""
        selected_tiers = tiers or ["Tier 1", "Tier 2", "Tier 3"]
        allowed_langs = set(languages) if languages else None

        queries: list[DiscoveryQuery] = []
        seen_query_strings: set[str] = set()

        for tier_name in selected_tiers:
            for entry in GEOGRAPHIC_TIERS.get(tier_name, []):
                lang = entry["language"]
                country = entry["country"]
                if allowed_langs and lang not in allowed_langs:
                    continue

                templates = NATIVE_QUERY_TEMPLATES.get(lang, NATIVE_QUERY_TEMPLATES["en"])
                city_hint = _COUNTRY_LOCAL_FLAVOR_HINT.get(country, country)
                count = 0
                for theme, base_q, source_cat in templates:
                    if count >= max_per_country:
                        break
                    # Avoid redundant city hint if already present
                    if city_hint.split()[0] in base_q:
                        full_q = base_q
                    else:
                        full_q = f"{city_hint} {base_q}".strip()

                    if full_q not in seen_query_strings:
                        seen_query_strings.add(full_q)
                        queries.append(
                            DiscoveryQuery(
                                query=full_q,
                                language=lang,
                                country=country,
                                tier=tier_name,
                                concept_theme=theme,
                                source_category_hint=source_cat,
                            )
                        )
                        count += 1

        if include_research_query and (not allowed_langs or "en" in allowed_langs):
            research_q = (
                "food science sensory evaluation novel fermentation flavor pairing volatile compounds"
            )
            if research_q not in seen_query_strings:
                queries.append(
                    DiscoveryQuery(
                        query=research_q,
                        language="en",
                        country="Global",
                        tier="Tier 2",
                        concept_theme="food_science_research",
                        source_category_hint="Research Sources",
                    )
                )

        return queries

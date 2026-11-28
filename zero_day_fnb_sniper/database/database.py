"""
Database connection management, WAL initialization, and reference catalog seeding.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.models import Base, BlacklistRule, Ingredient

_ENGINES: dict[str, Engine] = {}
_SESSION_FACTORIES: dict[str, sessionmaker[Session]] = {}


def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def get_engine(db_url: str | None = None) -> Engine:
    """Return or initialize a SQLAlchemy Engine with SQLite WAL & FK enforcement."""
    url = db_url or get_settings().sqlite_url()
    if url not in _ENGINES:
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        engine = create_engine(url, echo=False, future=True, connect_args=connect_args)
        if url.startswith("sqlite"):
            event.listen(engine, "connect", _configure_sqlite_pragmas)
        _ENGINES[url] = engine
    return _ENGINES[url]


def get_session_factory(db_url: str | None = None) -> sessionmaker[Session]:
    """Return sessionmaker configured with expire_on_commit=False."""
    url = db_url or get_settings().sqlite_url()
    if url not in _SESSION_FACTORIES:
        engine = get_engine(url)
        _SESSION_FACTORIES[url] = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
    return _SESSION_FACTORIES[url]


@contextmanager
def get_session(db_url: str | None = None) -> Iterator[Session]:
    """Transactional database session context manager."""
    factory = get_session_factory(db_url)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine_cache() -> None:
    """Dispose cached engines (useful in tests)."""
    for eng in _ENGINES.values():
        eng.dispose()
    _ENGINES.clear()
    _SESSION_FACTORIES.clear()


DEFAULT_BLACKLIST_RULES: list[dict[str, str]] = [
    {
        "rule_type": "BLACKLIST",
        "target_field": "PRODUCT",
        "term": "classic matcha latte",
        "reason": "Mainstream saturated product unless paired with a genuinely novel technique or ingredient",
    },
    {
        "rule_type": "BLACKLIST",
        "target_field": "PRODUCT",
        "term": "brown sugar boba",
        "reason": "Already mainstream across Indonesia",
    },
    {
        "rule_type": "BLACKLIST",
        "target_field": "PRODUCT",
        "term": "dalgona coffee",
        "reason": "Legacy recycled trend",
    },
    {
        "rule_type": "BLACKLIST",
        "target_field": "PRODUCT",
        "term": "plain croffle",
        "reason": "Mainstream bakery item in Indonesia",
    },
    {
        "rule_type": "BLACKLIST",
        "target_field": "PRODUCT",
        "term": "classic basque burnt cheesecake",
        "reason": "Saturated unless modified with novel fermentation, flavor matrix, or texture",
    },
    {
        "rule_type": "WHITELIST",
        "target_field": "TECHNIQUE",
        "term": "koji fermentation",
        "reason": "High R&D potential for savory-sweet enzymatic flavor development",
    },
    {
        "rule_type": "WHITELIST",
        "target_field": "TECHNIQUE",
        "term": "ultrasonic cavitation",
        "reason": "Rapid cold extraction preserving volatile aromatics",
    },
    {
        "rule_type": "WHITELIST",
        "target_field": "TECHNIQUE",
        "term": "clarified milk punch",
        "reason": "Shelf-stable flavor clarification applicable to RTD specialty beverages",
    },
    {
        "rule_type": "WHITELIST",
        "target_field": "INGREDIENT",
        "term": "black garlic",
        "reason": "Strong umami-caramel cross-over potential in pastry and beverages",
    },
    {
        "rule_type": "WHITELIST",
        "target_field": "INGREDIENT",
        "term": "genmaicha",
        "reason": "Toasted rice pyrazines pair well with Indonesian palm sugar and dairy",
    },
    {
        "rule_type": "WHITELIST",
        "target_field": "INGREDIENT",
        "term": "hoji-cha",
        "reason": "Low-bitterness roasted green tea appealing to Indonesian coffee & tea consumers",
    },
]

# Reference ingredient library.
# IMPORTANT: Baseline prices are marked price_verified=False so users know they must
# verify/edit local supplier quotes before commercial commitments.
DEFAULT_REFERENCE_INGREDIENTS: list[dict] = [
    {
        "name": "espresso",
        "category": "Coffee & Tea",
        "flavor": ["roasted", "bitter", "caramelized"],
        "aroma": ["pyrazine", "dark cocoa", "roasted nut"],
        "texture": ["thin liquid", "crema emulsion"],
        "pairings": ["oat milk", "yuzu", "gula aren", "black sesame", "condensed milk"],
        "availability": "High - Local",
        "subs": ["local single-origin Arabica espresso", "concentrated cold brew"],
        "allergens": [],
        "price_idr": 240000.0,
        "unit": "kg",
        "science": "Maillard reaction pyrazines and chlorogenic acids create bitterness balanced by lactose or sucrose.",
    },
    {
        "name": "ceremonial matcha",
        "category": "Coffee & Tea",
        "flavor": ["umami", "vegetal", "mildly bitter", "sweet finish"],
        "aroma": ["grassy", "marine l-theanine", "steamed leaf"],
        "texture": ["fine suspension", "velvety"],
        "pairings": ["strawberry", "white chocolate", "yuzu", "coconut cream", "oat milk"],
        "availability": "Medium - Specialty/Import",
        "subs": ["culinary grade Uji matcha", "roasted hojicha powder"],
        "allergens": [],
        "price_idr": 1650000.0,
        "unit": "kg",
        "science": "L-theanine provides savory umami while catechins add astringency buffered by milk proteins or cocoa butter.",
    },
    {
        "name": "hojicha powder",
        "category": "Coffee & Tea",
        "flavor": ["toasted", "nutty", "low bitterness", "caramel"],
        "aroma": ["roasted tea", "woody", "warm grain"],
        "texture": ["smooth suspension"],
        "pairings": ["gula aren", "black sesame", "mascarpone", "oat milk"],
        "availability": "Medium - Specialty/Import",
        "subs": ["roasted oolong powder", "local roasted green tea"],
        "allergens": [],
        "price_idr": 950000.0,
        "unit": "kg",
        "science": "Roasting lowers catechin astringency and caffeine while creating roasted pyrazines and furans.",
    },
    {
        "name": "whole milk",
        "category": "Dairy",
        "flavor": ["sweet", "milky", "clean"],
        "aroma": ["lactones", "butterfat"],
        "texture": ["creamy", "fluid"],
        "pairings": ["espresso", "matcha", "vanilla", "strawberry", "brown sugar"],
        "availability": "High - Local",
        "subs": ["fresh pasteurized milk", "UHT full cream milk"],
        "allergens": ["dairy"],
        "price_idr": 22000.0,
        "unit": "L",
        "science": "Casein micelles bind polyphenols/tannins, softening bitterness and astringency in tea and coffee.",
    },
    {
        "name": "heavy whipping cream",
        "category": "Dairy",
        "flavor": ["rich", "mildly sweet", "buttery"],
        "aroma": ["dairy lactone", "sweet cream"],
        "texture": ["aerated foam", "velvety richness"],
        "pairings": ["mascarpone", "matcha", "strawberry", "espresso", "sea salt"],
        "availability": "High - Local",
        "subs": ["local dairy whipping cream", "coconut whipping cream"],
        "allergens": ["dairy"],
        "price_idr": 88000.0,
        "unit": "L",
        "science": "35%+ milkfat stabilizes trapped air bubbles and carries fat-soluble volatile aromas.",
    },
    {
        "name": "cream cheese",
        "category": "Dairy",
        "flavor": ["tangy", "savory-sweet", "rich"],
        "aroma": ["cultured dairy", "diacetyl"],
        "texture": ["dense", "spreadable", "creamy"],
        "pairings": ["sea salt", "matcha", "roasted corn", "lemon", "pandan"],
        "availability": "High - Local",
        "subs": ["local spreadable cream cheese", "quark + mascarpone blend"],
        "allergens": ["dairy"],
        "price_idr": 155000.0,
        "unit": "kg",
        "science": "Lactic acid tang balances sugar while high emulsion stability supports cheese foams and baked custards.",
    },
    {
        "name": "mascarpone",
        "category": "Dairy",
        "flavor": ["velvety", "sweet cream", "mild lactic"],
        "aroma": ["rich butterfat"],
        "texture": ["silky", "thick emulsion"],
        "pairings": ["espresso", "pistachio", "black sesame", "yuzu"],
        "availability": "Medium - Specialty/Import",
        "subs": ["whipped cream cheese + heavy cream 2:1"],
        "allergens": ["dairy"],
        "price_idr": 220000.0,
        "unit": "kg",
        "science": "High butterfat (>40%) coats the palate and enhances perceived smoothness without strong tang.",
    },
    {
        "name": "oat milk",
        "category": "Plant Milk",
        "flavor": ["cereal sweet", "malty", "neutral"],
        "aroma": ["toasted grain"],
        "texture": ["silky", "medium body"],
        "pairings": ["espresso", "matcha", "black sesame", "kinako", "cinnamon"],
        "availability": "High - Local",
        "subs": ["barista oat milk", "cashew-oat blend"],
        "allergens": ["oats"],
        "price_idr": 42000.0,
        "unit": "L",
        "science": "Enzymatically hydrolyzed oat starch generates natural maltose sweetness that complements roasted notes.",
    },
    {
        "name": "coconut cream",
        "category": "Plant Milk",
        "flavor": ["tropical sweet", "nutty", "rich"],
        "aroma": ["delta-octalactone", "coconut"],
        "texture": ["thick", "glossy emulsion"],
        "pairings": ["pandan", "gula aren", "mango", "espresso", "matcha"],
        "availability": "High - Local",
        "subs": ["UHT santan kental", "fresh pressed coconut cream"],
        "allergens": ["coconut"],
        "price_idr": 38000.0,
        "unit": "L",
        "science": "Medium-chain triglycerides provide creamy mouthfeel and dairy-free richness well suited to Indonesian palates.",
    },
    {
        "name": "unsalted butter",
        "category": "Fat & Pastry",
        "flavor": ["creamy", "rich", "clean dairy"],
        "aroma": ["diacetyl", "cultured butter"],
        "texture": ["flaky lamination", "tender crumb"],
        "pairings": ["flour", "brown sugar", "sea salt", "pistachio", "miso"],
        "availability": "High - Local",
        "subs": ["cultured butter blend", "Anchor unsalted butter"],
        "allergens": ["dairy"],
        "price_idr": 185000.0,
        "unit": "kg",
        "science": "Controlled butter plasticity (14-18C) creates distinct steam-lifted layers in laminated doughs.",
    },
    {
        "name": "bread flour",
        "category": "Flour & Starch",
        "flavor": ["neutral wheat"],
        "aroma": ["baked cereal"],
        "texture": ["chewy structure", "elastic crumb"],
        "pairings": ["butter", "yeast", "milk"],
        "availability": "High - Local",
        "subs": ["Cakra Kembar high-protein flour"],
        "allergens": ["wheat", "gluten"],
        "price_idr": 16000.0,
        "unit": "kg",
        "science": "12-13% protein forms gluten networks capable of trapping fermentation gases and lamination steam.",
    },
    {
        "name": "cake flour",
        "category": "Flour & Starch",
        "flavor": ["delicate wheat"],
        "aroma": ["mild pastry"],
        "texture": ["tender", "fine crumb"],
        "pairings": ["egg", "sugar", "butter", "matcha"],
        "availability": "High - Local",
        "subs": ["Kunci Biru low-protein flour"],
        "allergens": ["wheat", "gluten"],
        "price_idr": 15000.0,
        "unit": "kg",
        "science": "7-8.5% protein minimizes gluten toughness for sponge cakes and delicate pastries.",
    },
    {
        "name": "rice flour",
        "category": "Flour & Starch",
        "flavor": ["clean", "mildly sweet grain"],
        "aroma": ["steamed rice"],
        "texture": ["crisp exterior", "mochi chewiness"],
        "pairings": ["pandan", "coconut", "black sesame", "kinako"],
        "availability": "High - Local",
        "subs": ["tepung beras", "glutinous rice flour (tepung ketan)"],
        "allergens": [],
        "price_idr": 18000.0,
        "unit": "kg",
        "science": "Amylopectin in glutinous rice flour yields elastic chewy mochi textures upon gelatinization.",
    },
    {
        "name": "granulated sugar",
        "category": "Sweetener",
        "flavor": ["clean sweet"],
        "aroma": ["caramel when heated"],
        "texture": ["moisture retention", "crisp crust"],
        "pairings": ["all"],
        "availability": "High - Local",
        "subs": ["gula pasir halus", "cane sugar"],
        "allergens": [],
        "price_idr": 18500.0,
        "unit": "kg",
        "science": "Sucrose depresses freezing point, stabilizes whipped egg foams, and undergoes caramelization above 160C.",
    },
    {
        "name": "gula aren",
        "category": "Sweetener",
        "flavor": ["smoky caramel", "molasses", "butterscotch"],
        "aroma": ["burnt sugar", "warm palm"],
        "texture": ["syrupy gloss"],
        "pairings": ["espresso", "coconut milk", "pandan", "hojicha", "sea salt"],
        "availability": "High - Local",
        "subs": ["coconut palm sugar (gula kelapa)"],
        "allergens": [],
        "price_idr": 36000.0,
        "unit": "kg",
        "science": "Trace minerals and reducing sugars give complex caramel aromatics at lower perceived harsh sweetness.",
    },
    {
        "name": "white chocolate",
        "category": "Chocolate & Confectionery",
        "flavor": ["sweet", "creamy", "vanilla cocoa butter"],
        "aroma": ["vanillin", "milk fat"],
        "texture": ["snappy shell", "silky ganache"],
        "pairings": ["matcha", "strawberry", "yuzu", "pistachio", "passionfruit"],
        "availability": "High - Local",
        "subs": ["local couverture white chocolate", "compound white ganache"],
        "allergens": ["dairy", "soy"],
        "price_idr": 175000.0,
        "unit": "kg",
        "science": "Cocoa butter coats taste receptors, buffering tart berry acidity and green tea catechin bitterness.",
    },
    {
        "name": "dark chocolate",
        "category": "Chocolate & Confectionery",
        "flavor": ["bittersweet", "roasted cacao", "fruity acid"],
        "aroma": ["theobromine", "roasted cocoa"],
        "texture": ["rich snap", "dense ganache"],
        "pairings": ["espresso", "chili", "sea salt", "orange", "miso"],
        "availability": "High - Local",
        "subs": ["Indonesian single-origin 70% couverture"],
        "allergens": ["soy"],
        "price_idr": 190000.0,
        "unit": "kg",
        "science": "Cocoa flavanols and fat matrix amplify roasted and fermented notes while demanding balanced sweetness.",
    },
    {
        "name": "strawberry",
        "category": "Fruit & Citrus",
        "flavor": ["sweet-tart", "bright berry"],
        "aroma": ["furaneol", "methyl butyrate"],
        "texture": ["juicy maceration", "compote gel"],
        "pairings": ["matcha", "white chocolate", "cream", "basil", "balsamic"],
        "availability": "High - Local",
        "subs": ["Ciwidey/Lembang strawberry", "freeze-dried strawberry powder"],
        "allergens": [],
        "price_idr": 65000.0,
        "unit": "kg",
        "science": "Malic and citric acids cut heavy dairy/chocolate richness while furaneol provides candy-like aroma.",
    },
    {
        "name": "yuzu juice",
        "category": "Fruit & Citrus",
        "flavor": ["bright sour", "floral", "aromatic pith"],
        "aroma": ["yuzunone", "limonene", "mandarin-grapefruit"],
        "texture": ["crisp juice"],
        "pairings": ["espresso", "matcha", "honey", "sparkling water", "shiso"],
        "availability": "Medium - Specialty/Import",
        "subs": ["jeruk kunci (calamansi) + lemon zest 3:1", "limau + bergamot zest"],
        "allergens": [],
        "price_idr": 380000.0,
        "unit": "L",
        "science": "Volatile terpenes and yuzunone lift heavy dairy or roasted beverages with intense perceived freshness.",
    },
    {
        "name": "calamansi",
        "category": "Fruit & Citrus",
        "flavor": ["tart", "floral tangerine", "zingy"],
        "aroma": ["citrus peel oil"],
        "texture": ["light juice"],
        "pairings": ["gula aren", "tea", "espresso", "coconut water", "chili"],
        "availability": "High - Local",
        "subs": ["jeruk kunci", "jeruk nipis + mandarin zest"],
        "allergens": [],
        "price_idr": 28000.0,
        "unit": "kg",
        "science": "Abundant Indonesian citrus delivering bright acidity and aromatic peel oils at low unit cost.",
    },
    {
        "name": "black sesame paste",
        "category": "Nuts & Seeds",
        "flavor": ["deeply nutty", "roasted", "earthy", "mildly bitter"],
        "aroma": ["sesamol", "roasted seed"],
        "texture": ["thick velvety paste"],
        "pairings": ["espresso", "cream", "hojicha", "honey", "mochi"],
        "availability": "Medium - Specialty/Import",
        "subs": ["house-roasted black sesame stone-ground with neutral oil"],
        "allergens": ["sesame"],
        "price_idr": 210000.0,
        "unit": "kg",
        "science": "Roasted sesame lipids emulsify into creams and latte foams, imparting dramatic charcoal color and savory depth.",
    },
    {
        "name": "pistachio paste",
        "category": "Nuts & Seeds",
        "flavor": ["sweet nutty", "buttery", "green herbal"],
        "aroma": ["alpha-pinene", "roasted nut"],
        "texture": ["rich creamy paste"],
        "pairings": ["kataifi", "white chocolate", "raspberry", "espresso", "rose"],
        "availability": "Medium - Specialty/Import",
        "subs": ["roasted cashew + green pandan/pistachio essence blend"],
        "allergens": ["tree nuts"],
        "price_idr": 520000.0,
        "unit": "kg",
        "science": "High oleic fat creates lush mouthfeel and pairs strongly with crisp toasted pastry textures.",
    },
    {
        "name": "kataifi pastry",
        "category": "Flour & Starch",
        "flavor": ["toasted wheat", "buttery"],
        "aroma": ["browned pastry"],
        "texture": ["shatteringly crisp", "fibrous crunch"],
        "pairings": ["pistachio", "dark chocolate", "honey", "tahini"],
        "availability": "Medium - Specialty/Import",
        "subs": ["finely shredded toasted phyllo", "crisp bihun pastry (R&D substitute)"],
        "allergens": ["wheat", "gluten"],
        "price_idr": 180000.0,
        "unit": "kg",
        "science": "Thin wheat filaments toasted in fat stay crisp even when suspended inside low-moisture chocolate or nut pastes.",
    },
    {
        "name": "pandan leaf",
        "category": "Botanicals & Spices",
        "flavor": ["sweet grassy", "vanilla-like", "nutty"],
        "aroma": ["2-acetyl-1-pyrroline"],
        "texture": ["aromatic infusion"],
        "pairings": ["coconut", "gula aren", "espresso", "matcha", "cream cheese"],
        "availability": "High - Local",
        "subs": ["fresh suji + pandan leaf extract"],
        "allergens": [],
        "price_idr": 25000.0,
        "unit": "kg",
        "science": "2-AP shares aromatic molecules with basmati rice and roasted bread, bridging tropical and bakery flavors.",
    },
    {
        "name": "sea salt",
        "category": "Seasoning & Umami",
        "flavor": ["clean saline"],
        "aroma": ["none"],
        "texture": ["flaky crunch"],
        "pairings": ["caramel", "dark chocolate", "cream cheese", "citrus"],
        "availability": "High - Local",
        "subs": ["Kusamba sea salt", "coarse Bali sea salt"],
        "allergens": [],
        "price_idr": 35000.0,
        "unit": "kg",
        "science": "Sodium ions suppress bitterness perception and amplify sweetness and volatile aroma release.",
    },
    {
        "name": "white miso",
        "category": "Seasoning & Umami",
        "flavor": ["sweet umami", "salty", "fermented"],
        "aroma": ["koji ester", "savory malt"],
        "texture": ["smooth paste"],
        "pairings": ["butter", "caramel", "white chocolate", "corn", "mushroom"],
        "availability": "Medium - Specialty/Import",
        "subs": ["Indonesian sweet tauco (tested mild grade)"],
        "allergens": ["soy"],
        "price_idr": 145000.0,
        "unit": "kg",
        "science": "Glutamates and fermented amino acids deepen caramel and dairy bases with complex kokumi persistence.",
    },
    {
        "name": "gochujang",
        "category": "Seasoning & Umami",
        "flavor": ["spicy", "sweet fermented", "umami"],
        "aroma": ["roasted chili", "fermented soybean"],
        "texture": ["glossy paste"],
        "pairings": ["caramel", "dark chocolate", "honey", "garlic", "cheese"],
        "availability": "High - Local",
        "subs": ["fermented chili-palm sugar glaze"],
        "allergens": ["soy", "wheat"],
        "price_idr": 95000.0,
        "unit": "kg",
        "science": "Capsaicin trigeminal heat combined with fermented maltose produces sweet-heat contrast in cookies and glazes.",
    },
    {
        "name": "egg",
        "category": "Egg & Binding",
        "flavor": ["rich yolk", "clean protein"],
        "aroma": ["mild sulfur-lipid"],
        "texture": ["emulsion", "foam aeration", "custard set"],
        "pairings": ["sugar", "flour", "milk", "butter"],
        "availability": "High - Local",
        "subs": ["fresh chicken eggs (telur ayam negeri)"],
        "allergens": ["egg"],
        "price_idr": 30000.0,
        "unit": "kg",
        "science": "Lecithin emulsifies fat-water phases while albumin proteins coagulate between 62C and 80C.",
    },
    {
        "name": "yeast",
        "category": "Fermentation & Leavening",
        "flavor": ["fermented grain"],
        "aroma": ["alcohol esters", "bread aroma"],
        "texture": ["airy crumb"],
        "pairings": ["flour", "sugar", "butter"],
        "availability": "High - Local",
        "subs": ["instant dry yeast (ragi instan)"],
        "allergens": [],
        "price_idr": 95000.0,
        "unit": "kg",
        "science": "Saccharomyces cerevisiae converts sugars to CO2 and organic esters during cold or warm proofing.",
    },
    {
        "name": "sparkling water",
        "category": "Beverage Base",
        "flavor": ["neutral crisp"],
        "aroma": ["carbonic bite"],
        "texture": ["effervescent bubbles"],
        "pairings": ["espresso", "yuzu", "calamansi", "tea", "syrup"],
        "availability": "High - Local",
        "subs": ["carbonated soda water"],
        "allergens": [],
        "price_idr": 12000.0,
        "unit": "L",
        "science": "Dissolved CO2 activates carbonic anhydrase sour receptors, brightening iced tea and espresso tonics.",
    },
    {
        "name": "honey",
        "category": "Sweetener",
        "flavor": ["floral sweet", "mildly acidic"],
        "aroma": ["wildflower", "phenylacetic acid"],
        "texture": ["viscous humectant"],
        "pairings": ["yuzu", "espresso", "cheese", "tea", "lemon"],
        "availability": "High - Local",
        "subs": ["madu hutan Indonesia", "madu kelengkeng"],
        "allergens": [],
        "price_idr": 135000.0,
        "unit": "kg",
        "science": "High fructose content increases perceived cold sweetness and acts as a natural humectant in baked goods.",
    },
    {
        "name": "tapioca starch",
        "category": "Flour & Starch",
        "flavor": ["neutral"],
        "aroma": ["none"],
        "texture": ["glossy bounce", "chewy boba"],
        "pairings": ["gula aren", "milk", "matcha"],
        "availability": "High - Local",
        "subs": ["tepung tapioka / aci"],
        "allergens": [],
        "price_idr": 17000.0,
        "unit": "kg",
        "science": "Pure cassava starch gelatinizes clearly and yields signature elastic chew when boiled.",
    },
    {
        "name": "agar powder",
        "category": "Hydrocolloids",
        "flavor": ["neutral"],
        "aroma": ["none"],
        "texture": ["brittle clean gel", "heat-stable"],
        "pairings": ["pandan", "coconut", "coffee", "fruit"],
        "availability": "High - Local",
        "subs": ["agar-agar swallow / local seaweed agar"],
        "allergens": [],
        "price_idr": 240000.0,
        "unit": "kg",
        "science": "Halal plant hydrocolloid setting at ~35C and remaining stable in warm Indonesian ambient temperatures.",
    },
    {
        "name": "koji rice",
        "category": "Fermentation & Leavening",
        "flavor": ["sweet umami", "sake-like", "enzymatic depth"],
        "aroma": ["amylase sweet grain", "floral ester"],
        "texture": ["tenderizing marinade"],
        "pairings": ["cream", "butter", "chocolate", "poultry", "oats"],
        "availability": "Low - Rare Import",
        "subs": ["Indonesian tape ketan starter (different strain; requires R&D trial)"],
        "allergens": [],
        "price_idr": None,
        "unit": "kg",
        "science": "Aspergillus oryzae proteases and amylases liberate free glutamates and simple sugars without added salt.",
    },
    {
        "name": "shiso leaf",
        "category": "Botanicals & Spices",
        "flavor": ["minty", "citrusy", "anise-basil"],
        "aroma": ["perillaldehyde"],
        "texture": ["crisp garnish", "herbal infusion"],
        "pairings": ["yuzu", "strawberry", "soda", "gin-free botanicals"],
        "availability": "Low - Rare Import",
        "subs": ["daun kemangi + mint leaf micro-blend"],
        "allergens": [],
        "price_idr": None,
        "unit": "kg",
        "science": "Perillaldehyde bridges sweet berry esters and bright citrus acids.",
    },
    {
        "name": "black garlic",
        "category": "Seasoning & Umami",
        "flavor": ["balsamic", "tamarind sweet", "umami", "zero pungency"],
        "aroma": ["molasses", "roasted fruit"],
        "texture": ["soft fudgy puree"],
        "pairings": ["dark chocolate", "espresso", "butter", "brioche"],
        "availability": "Medium - Specialty/Import",
        "subs": ["house-fermented 30-day thermal black garlic"],
        "allergens": [],
        "price_idr": 260000.0,
        "unit": "kg",
        "science": "Extended Maillard aging converts sharp allicin into S-allyl-cysteine and sweet balsamic melanoidins.",
    },
]


def seed_reference_data(session: Session) -> dict[str, int]:
    """Seed configurable blacklists/whitelists and reference F&B ingredient catalog idempotently."""
    rules_added = 0
    for rule in DEFAULT_BLACKLIST_RULES:
        exists = session.scalar(
            select(BlacklistRule).where(
                BlacklistRule.rule_type == rule["rule_type"],
                BlacklistRule.target_field == rule["target_field"],
                BlacklistRule.term == rule["term"],
            )
        )
        if exists is None:
            session.add(BlacklistRule(**rule))
            rules_added += 1

    ingredients_added = 0
    for item in DEFAULT_REFERENCE_INGREDIENTS:
        exists_ing = session.scalar(
            select(Ingredient).where(Ingredient.name == item["name"])
        )
        if exists_ing is None:
            note = (
                "Unverified baseline reference — edit in Dashboard to confirm local supplier price"
                if item["price_idr"] is not None
                else "Unverified — no baseline price available; requires user input"
            )
            session.add(
                Ingredient(
                    name=item["name"],
                    category=item["category"],
                    flavor_characteristics_json=json.dumps(item["flavor"]),
                    aroma_characteristics_json=json.dumps(item["aroma"]),
                    texture_contributions_json=json.dumps(item["texture"]),
                    common_pairings_json=json.dumps(item["pairings"]),
                    indonesian_availability=item["availability"],
                    possible_substitutes_json=json.dumps(item["subs"]),
                    allergens_json=json.dumps(item["allergens"]),
                    unit_price_idr=item["price_idr"],
                    pricing_unit=item["unit"],
                    price_verified=False,
                    price_source_note=note,
                    culinary_science_notes=item["science"],
                )
            )
            ingredients_added += 1

    session.flush()
    return {"rules_added": rules_added, "ingredients_added": ingredients_added}


_INCREMENTAL_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "discoveries": [
        ("popularity_score", "FLOAT NOT NULL DEFAULT 0.0"),
        ("enjoyment_rating_5", "FLOAT"),
        ("enjoyment_score_100", "FLOAT"),
        ("review_count_observed", "INTEGER NOT NULL DEFAULT 0"),
        ("rating_basis", "VARCHAR(80) NOT NULL DEFAULT 'NO_PUBLIC_REVIEWS_AVAILABLE'"),
        ("closest_recipe_title", "VARCHAR(300) NOT NULL DEFAULT ''"),
        ("closest_recipe_url", "TEXT NOT NULL DEFAULT ''"),
        ("closest_recipe_match_pct", "FLOAT NOT NULL DEFAULT 0.0"),
        ("closest_culinary_archetype", "VARCHAR(255) NOT NULL DEFAULT ''"),
    ],
    "recipes": [
        ("similarity_to_original_pct", "FLOAT"),
        ("similarity_breakdown_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("line_mapping_json", "TEXT NOT NULL DEFAULT '[]'"),
    ],
    "sources": [
        ("social_platform", "VARCHAR(80) NOT NULL DEFAULT 'Web Culinary / Blog'"),
        ("crawl_depth", "INTEGER NOT NULL DEFAULT 0"),
        ("parent_url", "TEXT"),
        ("comments_extracted_count", "INTEGER NOT NULL DEFAULT 0"),
        ("views_count", "INTEGER NOT NULL DEFAULT 0"),
        ("likes_count", "INTEGER NOT NULL DEFAULT 0"),
        ("shares_count", "INTEGER NOT NULL DEFAULT 0"),
        ("saves_count", "INTEGER NOT NULL DEFAULT 0"),
        ("engagement_rate_pct", "FLOAT"),
        ("creator_handle", "VARCHAR(120) NOT NULL DEFAULT ''"),
    ],
    "popularity_reviews": [
        ("total_views", "INTEGER NOT NULL DEFAULT 0"),
        ("total_likes", "INTEGER NOT NULL DEFAULT 0"),
        ("total_comments", "INTEGER NOT NULL DEFAULT 0"),
        ("total_shares", "INTEGER NOT NULL DEFAULT 0"),
        ("total_saves", "INTEGER NOT NULL DEFAULT 0"),
        ("avg_engagement_rate_pct", "FLOAT"),
        ("social_posts_count", "INTEGER NOT NULL DEFAULT 0"),
        ("platforms_breakdown_json", "TEXT NOT NULL DEFAULT '{}'"),
    ],
}


def _ensure_sqlite_columns(engine: Engine) -> None:
    """Idempotently add newly introduced columns to existing SQLite databases."""
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.begin() as conn:
        for table_name, cols in _INCREMENTAL_COLUMNS.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            }
            if not existing:
                continue
            for col_name, col_ddl in cols:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}"))


def init_db(db_url: str | None = None, seed_reference: bool = True) -> dict[str, int]:
    """Create all SQLite tables, migrate new columns, and optionally seed reference catalog & rules."""
    engine = get_engine(db_url)
    Base.metadata.create_all(engine)
    _ensure_sqlite_columns(engine)
    if not seed_reference:
        return {"rules_added": 0, "ingredients_added": 0}
    with get_session(db_url) as session:
        return seed_reference_data(session)

# fnb-crawler-over-social-media

![Python](https://img.shields.io/badge/Python-3.10%2B-2563EB?style=flat-square&logo=python&logoColor=white)
![Automation](https://img.shields.io/badge/Workflow-100%25_Automated-0F766E?style=flat-square)
![Data_Source](https://img.shields.io/badge/Sources-Non--AI_Human_Verified-9A3412?style=flat-square)
![Output](https://img.shields.io/badge/Output-Executive_PDF_%26_Analytics-0F172A?style=flat-square)
![Tests](https://img.shields.io/badge/Tests-Pytest_Verified-059669?style=flat-square)

### Automated Global Food & Beverage Trend Discovery, Recipe Localization & Market Intelligence Report Generator

> **Quick Summary (In Plain English):**
> Instead of spending days manually scrolling TikTok, Instagram, YouTube, and cooking blogs to spot the next big cafe or bakery menu item, this software **automatically scans global food & drink trends**, **filters out fake AI-generated posts**, **tracks real audience engagement**, and **generates a ready-to-read PDF business report**—complete with standardized recipes and cost estimates adapted for the Indonesian market.

📄 **[Click Here to View a Sample Generated PDF Report](zero_day_fnb_sniper/output_pdf/ZERO_DAY_FNB_MASTER_REPORT_LATEST.pdf)**  •  📊 **[View Sample Audited Social Links (CSV)](zero_day_fnb_sniper/output_pdf/ZERO_DAY_FNB_CRAWLED_LINKS_LATEST.csv)**

---

## 1. Why This Project Matters (Business Problem vs. Solution)

| Common Industry Challenge | How This System Solves It |
| :--- | :--- |
| **Slow Manual Research:** R&D and marketing teams spend hours manually searching social media across Korea, Japan, Taiwan, the US, and Europe. | **One-Click Global Discovery:** Automatically scans public posts across 6 languages (English, Korean, Japanese, Traditional/Simplified Chinese, Indonesian). |
| **Fake / AI-Generated Food Posts:** Social feeds and Pinterest are flooded with unrealistic AI-generated food photos and untested recipes. | **Non-AI Human Verification:** Automatically filters out AI-labeled/synthetic posts and cross-checks recipes with trusted human test kitchens (*Serious Eats*, *Just One Cookbook*, *King Arthur Baking*, *Reddit*, *Cookpad*). |
| **Guesswork on Popularity:** Hard to tell whether a menu idea actually has audience traction or is just a one-off post. | **Real Engagement Tracking:** Captures public views, likes, comments, shares, saves, and customer star ratings to rank items objectively. |
| **Hard to Recreate Locally:** Overseas recipes often use expensive imported or non-Halal ingredients without local cost clarity. | **Indonesian Recipe & Cost Adaptation:** Converts recipes to single-serving metric weights, adapts ingredients for Indonesia (**90–95% taste match**), and calculates estimated cost per serving (COGS) and gross profit margin in IDR. |
| **Scattered Notes & Links:** Research ends up spread across messy spreadsheets and bookmarks. | **Boardroom-Ready PDF Dossier:** Automatically compiles clean leaderboards, flavor charts, separated **Food vs. Beverage** chapters, and clickable source links into one polished PDF. |

---

## 2. Sample Visual Outputs (Generated Automatically)

No coding is required to read the output—every run produces an executive PDF dossier and standalone high-resolution charts:

### Social Media Reach & Food vs. Beverage Split
![Social Media Ecosystems and Curated Portfolio Split](zero_day_fnb_sniper/output_pdf/visualizations/00_social_engagement_and_division.png)

### Single-Serving Cost vs. Selling Price (IDR) & 90–95% Local Recipe Fit
![Indonesian Unit Economics and Recipe Calibration](zero_day_fnb_sniper/output_pdf/visualizations/04_indonesian_economics_and_calibration.png)

---

## 3. How It Works (5 Simple Steps)

```mermaid
flowchart LR
    A["1. Global Scan\n(Social Media & Chef Sites)"] --> B["2. Authenticity Gate\n(Reject AI / Fake Content)"]
    B --> C["3. Engagement Ranking\n(Views, Likes & Ratings)"]
    C --> D["4. R&D Calibration\n(90-95% Local Recipe & Cost)"]
    D --> E["5. Executive PDF\n(Food vs. Drink Chapters + Charts)"]
```

1. **Discover Emerging Menus:** Scans public creator videos and culinary publications across East Asia, Southeast Asia, Europe, and North America.
2. **Verify Human Authenticity:** Screens out AI-generated images/recipes and prioritizes real creators, chefs, and home-cooking communities.
3. **Score Popularity & Taste Profile:** Ranks each item by social reach and maps a 15-attribute flavor & texture profile (sweetness, creaminess, crunch, aroma, etc.).
4. **Standardize & Localize Recipes:** Reconstructs a single-portion recipe and calibrates Halal/locally available Indonesian ingredient substitutions to maintain a **90–95% similarity score**.
5. **Publish Executive Report:** Exports a clean English PDF separated into **Division I (Food, Bakery & Desserts)** and **Division II (Specialty Beverages, Coffee & Matcha)**, with every source link clickable for instant verification.

---

## 4. Skills & Competencies Demonstrated (For Recruiters & Hiring Managers)

- **End-to-End Product Thinking:** Turned a real-world F&B business and R&D bottleneck into a zero-input automated product that delivers actionable cost, margin, and recipe decisions.
- **Data Engineering & Ethical Web Automation:** Built a multi-hop web & social media crawler with strict `robots.txt` compliance, rate limiting, and 5-layer SQLite deduplication.
- **Applied AI, NLP & Data Quality:** Implemented multilingual entity extraction, synthetic/AI-content filtering, and a resilient 3-tier AI fallback architecture so the pipeline never crashes even without paid API keys.
- **Quantitative & Financial Modeling:** Designed composite popularity scoring, cosine-based recipe similarity calibration (`90–95%` target band), and single-portion IDR unit-economics modeling.
- **Automated Data Visualization & Reporting:** Engineered publication-grade `Matplotlib` charts and dynamic multi-page `fpdf2` executive reports with Unicode/CJK support and embedded hyperlinks.
- **Software Quality & Maintainability:** Clean modular Python package structure, strict `Pydantic` data validation, and automated `pytest` test coverage across all pipeline stages.

---

## 5. Project Structure (At a Glance)

```text
fnb-crawler-over-social-media/
├── README.md                          # Project overview (this guide)
└── zero_day_fnb_sniper/
    ├── start_sniper.bat               # 1-click launcher on Windows (zero user input)
    ├── auto_run.py                    # Autonomous end-to-end runner -> outputs PDF
    ├── discovery/                     # Multilingual social & culinary search engines
    ├── crawler/                       # Multi-hop spider, robots.txt check & Non-AI filter
    ├── intelligence/                  # Classification, sensory radar, popularity & cost analysis
    ├── recipes/                       # Recipe extraction & 90-95% Indonesian calibration
    ├── reports/                       # Magazine-style English PDF & high-DPI chart builders
    ├── output_pdf/                    # Sample generated PDF report, CSVs & PNG charts
    └── tests/                         # Automated unit & integration test suite
```

---

## 6. Quick Start (For Technical Reviewers)

### Install Dependencies
```bash
pip install -r zero_day_fnb_sniper/requirements.txt
```

### Run Automatically (Generates English PDF Report)
```bash
# Cross-platform Python command (zero prompts, no localhost needed)
python zero_day_fnb_sniper/auto_run.py
```
*(On Windows, you can also simply double-click `zero_day_fnb_sniper\start_sniper.bat`.)*

### Run Automated Tests
```bash
pytest zero_day_fnb_sniper/tests -v
```

### Optional API Keys
The system works out-of-the-box with zero API keys. To optionally connect cloud LLMs (Groq Llama 3.3 70B) or Exa Search, copy `zero_day_fnb_sniper/.env.example` to `zero_day_fnb_sniper/.env`.

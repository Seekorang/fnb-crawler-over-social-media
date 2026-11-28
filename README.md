# fnb-crawler-over-social-media

**ZERO-DAY F&B SNIPER 2.0** — An autonomous, Non-AI-verified global Food & Beverage intelligence crawler, recipe reconstruction engine, and magazine-grade Executive PDF Dossier generator.

---

## Overview

`fnb-crawler-over-social-media` continuously discovers emerging F&B concepts across global social media creators, culinary test kitchens, and real-person cooking communities, filters out AI-generated / synthetic food content, reconstructs single-serving metric recipes calibrated to **90–95% fidelity for the Indonesian market**, and compiles a standalone **Executive Master PDF Report** (zero `localhost` server required).

### Key Capabilities
- **Multi-Hop Social Media & Human Culinary Crawler**:
  - **Social Media Creators**: TikTok (public rehydration engagement telemetry + oEmbed), Instagram Reels (public OpenGraph likes/comments/captions), YouTube & Shorts (`ytInitialPlayerResponse` views/likes/descriptions), X/Twitter (official oEmbed), Lemon8, Threads, and Pinterest.
  - **Verified Non-AI Human Test Kitchens & Communities**: *Serious Eats*, *King Arthur Baking*, *Just One Cookbook*, *RecipeTin Eats*, *Sally's Baking Addiction*, *Sprudge Coffee*, *Daily Coffee News*, *Eater*, *Reddit* (`r/Baking`, `r/pastry`, `r/espresso`, `r/Matcha`), *Cookpad*, and *Naver Blog*.
- **Strict Non-AI Authenticity Gate (`crawler/authenticity_filter.py`)**:
  - Automatically blocks posts/pages tagged with generative-AI disclosures (`#aigenerated`, `#aifood`, `#midjourney`, `#dalle`, `#sora`), platform synthetic labels (`aigcLabelType`, `AI-modified`, `isSyntheticMedia`, IPTC `trainedAlgorithmicMedia`), and faceless AI recipe content farms.
  - Extracts `Schema.org` `Person` author names and tags every source with a verifiable provenance badge (`HUMAN_TEST_KITCHEN`, `HUMAN_CREATOR_VERIFIED`, `HUMAN_COMMUNITY_VERIFIED`, `HUMAN_AUTHOR_ATTRIBUTED`).
- **Dish-Matched Recipe Reconstruction & 90–95% Indonesian Calibration**:
  - Extracts real `Schema.org/Recipe` JSON-LD cards and creator caption formulas, normalizes whole-batch yields to **1 single serving**, and calibrates Halal/local Indonesian substitutions within a **90–95% sensory & functional similarity band** alongside IDR COGS and gross-margin estimates.
- **Magazine-Grade English Executive PDF Report (`reports/pdf_export.py`)**:
  - Rounded KPI metric tiles, color-coded chapters separating **Division I: Food, Bakery & Desserts** vs. **Division II: Specialty Beverages, Coffee & Matcha**, side-by-side **15-Axis Flavor Radar + Sensory Progress Bars**, clickable source links, and a 6-chart **Executive Visual Analytics Atlas**.

---

## Quick Start (100% Autonomous — Zero User Input)

### 1. Install Dependencies
```bash
pip install -r zero_day_fnb_sniper/requirements.txt
```

### 2. Run One-Click Autonomous Crawl -> English Master PDF
On Windows (double-click or run in terminal):
```powershell
.\zero_day_fnb_sniper\start_sniper.bat
```
Or directly via Python on any OS:
```bash
python zero_day_fnb_sniper/auto_run.py
```

Outputs are written automatically to `zero_day_fnb_sniper/output_pdf/`:
- `ZERO_DAY_FNB_MASTER_REPORT_LATEST.pdf` — Full Executive R&D Dossier (English)
- `ZERO_DAY_FNB_CRAWLED_LINKS_LATEST.csv` — Complete clickable audit registry with Non-AI provenance & engagement telemetry
- `ZERO_DAY_FNB_LATEST.csv` / `ZERO_DAY_FNB_LATEST.json` — Structured discovery datasets
- `visualizations/*.png` — Standalone high-DPI analytics charts

---

## Optional Configuration (`.env`)

The pipeline runs out-of-the-box with zero API keys using its 3-tier fallback engine (`Groq Llama 3.3 70B -> Local Ollama -> Autonomous Culinary NLP v2`). To enable optional cloud LLM or Exa search keys:

```bash
cp zero_day_fnb_sniper/.env.example zero_day_fnb_sniper/.env
```

---

## Running Tests

```bash
pytest zero_day_fnb_sniper/tests -v
```

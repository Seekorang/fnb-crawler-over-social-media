@echo off
title ZERO-DAY F&B SNIPER 2.0 - Autonomous Social Media ^& Culinary R^&D Crawler
cd /d "%~dp0\.."
echo ============================================================================
echo   ZERO-DAY F^&B SNIPER 2.0 - 100%% AUTONOMOUS (ZERO USER INPUT ^& NO LOCALHOST)
echo   Running Social-Media-First Multi-Hop Crawl ^& Generating English Master PDF...
echo ============================================================================
python -W ignore::RuntimeWarning zero_day_fnb_sniper\auto_run.py
echo ============================================================================
echo   Completed! Executive Master PDF saved ^& opened automatically from:
echo   zero_day_fnb_sniper\output_pdf\ZERO_DAY_FNB_MASTER_REPORT_LATEST.pdf
echo ============================================================================

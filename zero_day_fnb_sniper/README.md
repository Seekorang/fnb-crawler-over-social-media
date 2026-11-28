# ZERO-DAY F&B SNIPER 2.0

See the root [README.md](../README.md) for full documentation, quick-start instructions, and architecture overview.

## Quick Commands

```bash
# Full zero-input autonomous social & non-AI human crawl -> Master PDF Report
python zero_day_fnb_sniper/auto_run.py

# Targeted hunt for a specific emerging F&B concept
python zero_day_fnb_sniper/cli.py --hunt "Pistachio Kunafa Croissant" --crawl-depth 2 --generate-pdf

# Scheduled background daemon (default every 6 hours)
python zero_day_fnb_sniper/cli.py --daemon
```

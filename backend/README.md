# Backend

FastAPI foundation for the AI Job Intelligence Platform, including LinkedIn, Indeed, Naukri, Wellfound, Y Combinator, and Career Site Apify sources.

See the root [README](../README.md) for setup, env vars, and ingestion commands.

```bash
# Unit tests (mocked Apify)
pytest

# Real actors (requires APIFY_API_TOKEN)
python scripts/run_linkedin_ingestion.py --keywords "software engineer" --limit 5
python scripts/run_indeed_ingestion.py --query "software engineer" --location "Austin, TX" --count 40
python scripts/run_naukri_ingestion.py --keywords "software engineer" --location "Bengaluru" --limit 40
python scripts/run_wellfound_ingestion.py --keyword "software engineer" --location "san-francisco" --max-items 40
python scripts/run_yc_ingestion.py --role software-engineer --max-items 40
python scripts/run_career_site_ingestion.py --query "software engineer" --max-items 40
```

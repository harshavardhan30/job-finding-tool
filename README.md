# AI Job Intelligence Platform

Production-style job intelligence backend: source-agnostic ingestion, normalization, and deduplication on FastAPI + PostgreSQL (Supabase-compatible).

## Scope

- FastAPI application foundation
- Supabase/PostgreSQL schema + SQLAlchemy models
- Source-agnostic `JobSource` adapters + `NormalizedJob`
- Async ingestion + deduplication
- **LinkedIn Jobs** via Apify (`valig/linkedin-jobs-scraper`)
- **Indeed Jobs** via Apify (`curious_coder/indeed-scraper`)
- **Naukri Jobs** via Apify (`valig/naukri-jobs-scraper`)
- **Wellfound Jobs** via Apify (`memo23/wellfound-jobs-scraper`)
- **Y Combinator Jobs** via Apify (`memo23/y-combinator-scraper`)
- **Career Site Job Listing API** via Apify (`fantastic-jobs/career-site-job-listing-api`)
- Candidate profile (`GET/PUT /api/v1/profile`) and profile-driven job discovery (`GET/PUT /api/v1/discovery/config`, `POST /api/v1/discovery/run`, `GET /api/v1/discovery/runs/latest`) with Profile and Discovery pages in the UI
- Deterministic requirement extraction and profile-to-job matching (`GET /api/v1/recommendations`) with a Recommended Jobs page
- Job search API over stored jobs (`GET /api/v1/jobs`) and a React search UI (`frontend/`)
- Health/status endpoints and tests

Additional scrapers, AI matching, ranking, embeddings and resume analysis are out of scope for this phase.

### Matching notes

- Requirements (skills required/preferred, experience, seniority, education, work arrangement, location, salary, must-have / nice-to-have lines) are extracted by rules from each job's own fields and text, stored in `job_structured_requirements`, and re-extracted when the job's content or `EXTRACTOR_VERSION` changes. Nothing is inferred beyond what the job states; no LLM is used yet.
- The score is a weighted blend of skills (30%), role (25%), experience (15%), location (15%), salary (10%) and work arrangement (5%). A dimension with missing data on either side is reported as unknown and counted as neutral (0.5), never as a failure.
- Salary is compared only when the profile's `salary_currency` matches the job's currency.
- `GET /api/v1/recommendations?min_score=&sort=score|newest&limit=&offset=` scores all non-duplicate jobs on each call.

### Discovery notes

- Discovery queries each selected source once per target role x preferred location (capped at 6 queries per source) and ingests through the normal ingestion/dedup pipeline. At most 3 sources run at once to stay under Apify's concurrent-run limit.
- Experience, salary, skills, education and work arrangement are saved on the profile but are not pushed to the source actors yet (their filter formats differ per actor).
- There is no auth yet; profile and run history belong to one local user (`DEFAULT_USER_EMAIL`).
- Run `alembic upgrade head` to create the `discovery_runs` table.
- The backend tests TRUNCATE tables, so they run against `<database>_test` (override with `TEST_DATABASE_URL`). Create it once: `CREATE DATABASE jobintel_test;`.

## Quick start

```bash
# Start local Postgres (and Redis for later)
docker compose up -d

# Backend setup
cd backend
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
# source .venv/bin/activate

pip install -e ".[dev]"
copy .env.example .env   # or: cp .env.example .env

alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### Frontend

Requires Node 20+ and the backend running on port 8000.

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173 (proxies /api to http://localhost:8000)
```

Other commands: `npm run build` (typecheck + production build), `npm test` (unit tests), `npm run preview`. Set `VITE_BACKEND_URL` if the API is not on `http://localhost:8000`.

The UI only shows jobs already stored in PostgreSQL, so run an ingestion first (see the source sections below). It lists searchable sources with their stored job counts, and a source with no stored jobs is shown disabled.

## Environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | Yes | Async Postgres DSN (`postgresql+asyncpg://...`) |
| `APIFY_API_TOKEN` | For LinkedIn/Indeed/Naukri/Wellfound/YC/Career Site | Apify API token (never commit real values) |
| `APIFY_LINKEDIN_ACTOR_ID` | No | Default `RIGGeqD6RqKmlVoQU` (`valig/linkedin-jobs-scraper`) |
| `APIFY_INDEED_ACTOR_ID` | No | Default `qA8rz8tR61HdkfTBL` (`curious_coder/indeed-scraper`) |
| `APIFY_NAUKRI_ACTOR_ID` | No | Default `U5tcRMY1heBYd1FYF` (`valig/naukri-jobs-scraper`) |
| `APIFY_WELLFOUND_ACTOR_ID` | No | Default `oGFhzk8YVoybcknKC` (`memo23/wellfound-jobs-scraper`) |
| `APIFY_YC_ACTOR_ID` | No | Default `SrIfcdrKs6VJr7M8W` (`memo23/y-combinator-scraper`) |
| `APIFY_CAREER_SITE_ACTOR_ID` | No | Default `s3dtSTZSZWFtAVLn5` (`fantastic-jobs/career-site-job-listing-api`) |
| `APIFY_BASE_URL` | No | Default `https://api.apify.com/v2` |
| `APIFY_TIMEOUT_SECONDS` | No | Max wait for an Actor run (default `300`) |
| `APIFY_POLL_INTERVAL_SECONDS` | No | Poll backoff between wait windows (default `2`) |
| `REDIS_URL` | No | Reserved for future queue backend |
| `APP_NAME` / `APP_ENV` / `LOG_LEVEL` | No | App metadata |

Legacy alias: `APIFY_TOKEN` is also accepted for the Apify token.

## API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Liveness |
| GET | `/ready` | Readiness (DB ping) |
| GET | `/api/v1/jobs` | Search stored jobs (see below) |
| GET | `/api/v1/jobs/sources` | Searchable sources with stored job counts |
| GET | `/api/v1/ingestion/sources` | Registered sources |
| POST | `/api/v1/ingestion/runs` | Enqueue ingestion (202) |
| GET | `/api/v1/ingestion/runs/{run_id}` | Run status |

### Fake source (offline)

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"fake\", \"params\": {}}"
```

### LinkedIn source (real Apify)

1. Set `APIFY_API_TOKEN` in `backend/.env`.
2. Restart the API.
3. Trigger ingestion:

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"linkedin\", \"params\": {\"query\": \"software engineer\", \"location\": \"United States\", \"limit\": 5, \"extra\": {\"datePosted\": \"r604800\"}}}"
```

`datePosted` must be one of: `""`, `r86400` (24h), `r604800` (week), `r2592000` (month).

4. Poll status:

```bash
curl http://localhost:8000/api/v1/ingestion/runs/<run_id>
```

Generic params map to the LinkedIn actor as:

- `query` → `keywords`
- `location` → `location`
- `limit` → `limit`
- `extra.*` → actor-native keys (`datePosted`, `companyName`, `easyApply`, `titleInclude`, …)

### Indeed source (real Apify)

Actor: `curious_coder/indeed-scraper` (`qA8rz8tR61HdkfTBL`)

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"indeed\", \"params\": {\"query\": \"software engineer\", \"location\": \"Austin, TX\", \"limit\": 40, \"extra\": {\"country\": \"us\", \"postedWithinDays\": \"7\", \"radiusKm\": 25}}}"
```

`postedWithinDays` must be one of: `""`, `1`, `3`, `7`, `14`.

Generic params map to the Indeed actor as:

- `query` → `query`
- `location` → `location`
- `limit` → `count`
- `extra.country` → `country` (default `us`)
- `extra.radiusKm` / `extra.postedWithinDays` → actor-native keys

### Naukri source (real Apify)

Actor: `valig/naukri-jobs-scraper` (`U5tcRMY1heBYd1FYF`)

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"naukri\", \"params\": {\"query\": \"software engineer\", \"location\": \"Bengaluru\", \"limit\": 40, \"extra\": {\"jobAge\": \"7\", \"sort\": \"r\"}}}"
```

`jobAge` must be one of: `1`, `3`, `7`, `15`, `30`. `sort` is `r` (relevance) or `f` (date).

Generic params map to the Naukri actor as:

- `query` → `keywords`
- `location` → `location`
- `limit` → `limit`
- `extra.jobAge` / `extra.wfhType` / `extra.sort` / `extra.experience` → actor-native keys

### Wellfound source (real Apify)

Actor: `memo23/wellfound-jobs-scraper` (`oGFhzk8YVoybcknKC`)

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"wellfound\", \"params\": {\"query\": \"software engineer\", \"location\": \"san-francisco\", \"limit\": 40, \"extra\": {\"startUrls\": [\"https://wellfound.com/role/l/software-engineer/san-francisco\"]}}}"
```

Generic params map to the Wellfound actor as:

- `query` → `keyword`
- `location` → `location`
- `limit` → `maxItems`
- `extra.*` → actor-native keys (`startUrls`, `remoteOnly`, `jobType`, `minSalary`, `maxAgeMinutes`, ...)

Notes:

- Runs can take 60s+; consider `APIFY_TIMEOUT_SECONDS=600`.
- On the free Apify plan the actor partly hides fields (e.g. compensation) and adds a `freePlanNote` to each row. Hidden fields map to `null`; the full row is kept in `raw_data`.
- `skills` is not populated (the actor does not expose a structured skills list).

### Y Combinator source (real Apify)

Actor: `memo23/y-combinator-scraper` (`SrIfcdrKs6VJr7M8W`), run in Jobs mode (Work at a Startup).

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"yc\", \"params\": {\"query\": \"software-engineer\", \"limit\": 40}}"
```

Generic params map to the YC actor as:

- (always) `mode` → `jobs`
- `query` → `role`, only if it is a supported slug: `software-engineer`, `designer`, `product-manager`, `operations`, `marketing`, `sales-manager`, `recruiting-hr`, `support`, `science`
- `location` → `location`, only if one of `san-francisco`, `new-york`, `los-angeles`, `seattle`, `austin`, `chicago`, `india`, `remote`
- `limit` → `maxItems`
- `extra.*` → actor-native keys (`startUrls`, `monitoringMode`, `maxConcurrency`, ...)

Notes:

- The actor has no free-text search; unsupported `query` / `location` values are ignored with a warning (use `extra.startUrls` for other YC job URLs).
- `maxItems` is a cap: a run requesting 40 may return fewer.
- Salary `min`/`max` come straight from the actor and are wrong for some non-USD ranges (e.g. `₹3M - ₹8M INR` → `3`/`3`); the original string is kept in `salary.raw` and the full row in `raw_data`.
- `work_arrangement` is set to `remote` only when every listed location is remote; YC exposes no onsite/hybrid flag. `skills` is not populated.

### Career Site source (real Apify)

Actor: `fantastic-jobs/career-site-job-listing-api` (`s3dtSTZSZWFtAVLn5`). Aggregates postings from employer career sites and ATS platforms (Greenhouse, Workable, SmartRecruiters, ...) with AI-enriched fields.

```bash
curl -X POST http://localhost:8000/api/v1/ingestion/runs \
  -H "Content-Type: application/json" \
  -d "{\"source\": \"career_site\", \"params\": {\"query\": \"software engineer\", \"limit\": 40, \"extra\": {\"timeRange\": \"7d\"}}}"
```

Generic params map to the actor as:

- `query` → `titleSearch` (`["<query>"]`; supports `Soft:*` prefix matching)
- `location` → `locationSearch` (phrase match: use the exact `City, State/Region, Country` form)
- `limit` → `limit` (the actor minimum is 10; smaller limits are raised to 10 and the results truncated client-side)
- `includeCompanyDetails` defaults to `true` (adds `org_linkedin_*` company fields)
- `extra.*` → actor-native keys (`timeRange` `1h|24h|7d|6m`, `ats`, `aiWorkArrangementFilter`, `hasSalary`, `organizationSearch`, ...)

Notes:

- Items have no stable cross-run guarantee beyond the numeric `id`, which is used as `source_job_id`.
- `salary` comes from the AI-extracted `ai_salary_*` fields (about 20% of jobs); a publisher-supplied `salary` object is kept under `salary.raw` when present.
- `work_arrangement` is normalized from `ai_work_arrangement` (`On-site`→`onsite`, `Hybrid`→`hybrid`, `Remote OK`/`Remote Solely`→`remote`); `employment_type` uses the AI enum (`FULL_TIME`, `INTERN`, ...). These are AI-derived, not employer-stated.
- `skills` comes from `ai_key_skills`. Extra AI fields (benefits, responsibilities, taxonomies, ...) stay in `raw_data`.

### Job search (`GET /api/v1/jobs`)

Read-only search over stored jobs; it never calls Apify or an LLM.

| Query param | Meaning |
|---|---|
| `q` | Keywords; every word must appear in the title, company, description or skills (case-insensitive, literal) |
| `location` | City match on the stored location. Only the part before the first comma is used, and common spellings are treated as equal (`Bangalore`/`Bengaluru`, `NYC`/`New York`). `remote` also matches jobs stored as remote |
| `source` | Source key; repeat for several (`?source=yc&source=linkedin`) |
| `experience` | `0-2`, `2-5`, `5-10` or `10+`, matched on the stored `years_min`. Jobs with no stored years of experience (e.g. all Indeed jobs) never match an experience bucket |
| `limit` / `offset` | Pagination (`limit` 1-100, default 20) |
| `include_duplicates` | Default `false`: cross-source duplicates (rows with `canonical_job_id`) are hidden and listed under the canonical job's `also_on` |

Results are ordered by `posted_at` (newest first, jobs without a date last). Fields a source did not provide are returned as `null`, never filled in. `description_snippet` is a plain-text excerpt of the stored description.

## Manual scripts (no HTTP server)

From `backend/` with `APIFY_API_TOKEN` set:

```bash
python scripts/run_linkedin_ingestion.py --keywords "python developer" --location "Remote" --limit 5
python scripts/run_indeed_ingestion.py --query "software engineer" --location "Austin, TX" --count 40
python scripts/run_naukri_ingestion.py --keywords "software engineer" --location "Bengaluru" --limit 40
python scripts/run_wellfound_ingestion.py --keyword "software engineer" --location "san-francisco" --max-items 40
python scripts/run_yc_ingestion.py --role software-engineer --max-items 40
python scripts/run_career_site_ingestion.py --query "software engineer" --max-items 40
```

These call Apify directly, print normalized job summaries, and are excluded from pytest.

## Deduplication

Two layers, both deterministic (no embeddings / LLMs):

1. **Same source** — identity is `(source, source_job_id)` (unique). Re-ingesting a job updates it in place when `content_hash` changes, otherwise it is counted as unchanged.
2. **Cross-source** — before a *new* job row is created, `DeduplicationService.find_cross_source_match` looks for the same underlying job on a **different** source. A match does not merge or delete anything: the new row is stored normally (with its own `raw_data`) and linked via `jobs.canonical_job_id` to the earliest-seen listing, with the matching rule in `jobs.dedup_rule`.

Match rules, strongest first:

| Rule (`dedup_rule`) | Condition |
|---|---|
| `url` | Same canonical job URL (host lowercased, `www.` dropped, tracking params like `utm_*`/`gh_src`/`trk` removed, trailing slash/fragment dropped; LinkedIn `/jobs/view/<id>`, Indeed `jk`, Naukri trailing id are reduced to the job id) |
| `company_title_location` | Same normalized company + title, and compatible locations |
| `company_title` | Same normalized company + title when either side has no location, only if exactly one canonical job is a candidate and no candidate has a conflicting location |

Normalization: company names drop legal suffixes (`Inc`, `LLC`, `Ltd`, `GmbH`, ...); titles drop gender markers (`m/f/d`), workplace tags (`(Remote)`, `- Hybrid`), and a trailing company name, and map `Sr.`→`senior`, `II`→`2`, `Full-Stack`→`fullstack`; locations are split into places (`/`, `;`, `|`), with city aliases (`Bangalore`→`bengaluru`, `NYC`→`new york`, `Greater Seattle Area`→`seattle`), US state and country abbreviations expanded.

Locations are compatible when a listed city of one appears as a city in the other and their countries/regions do not conflict. Broad locations (`India`, `United States`) only equal themselves, and remote places only match remote places with the same scope. Different-city postings of the same title are never linked, and two listings from the same source are never linked (directly or through a third source).

Canonical jobs: `SELECT * FROM jobs WHERE canonical_job_id IS NULL`. Links are decided once, at creation; updates refresh the match keys (`canonical_url`, `company_key`, `title_key`) but do not re-link.

## Tests

```bash
cd backend
pytest
```

Unit tests mock Apify HTTP — they never call the real API.

> **Warning:** the backend tests use the database from `DATABASE_URL` and truncate the `jobs` tables, so running `pytest` empties the jobs the UI shows. Point `DATABASE_URL` at a separate database when running tests if you want to keep your data.

Frontend: `cd frontend && npm test` (Vitest) and `npm run build` (TypeScript check + build).

## Architecture

```text
API → ingestion queue → JobSource (linkedin|indeed|naukri|wellfound|yc|career_site|fake) → Apify actor → dataset
    → NormalizedJob → deduplication (source identity + cross-source link) → PostgreSQL
```

Job sources implement a shared adapter interface and emit `NormalizedJob`. Original payloads are stored in `raw_data` (JSONB). Apify is acquisition-only; core business logic stays in this backend.

# David W — Property Owner Enrichment

Automates the manual "Data Search for Property Owners" workflow: for each property in a Google Sheet, finds the entity's officer from CA Secretary of State records, then enriches that officer with email + mobile phone from public sources. The client (you, David) spot-checks the results in BeenVerified by hand — the script's job is to do the research at scale and let you confirm the high-confidence candidates.

## What it does

Per row in your sheet:

1. **Officer lookup** — if column C is empty, queries OpenCorporates for the entity's officers (matching CA jurisdiction first, then falling back to all states)
2. **Email** — Hunter.io email-finder (pattern + SMTP verification)
3. **Mobile phone** — TruePeopleSearch via headless Camoufox browser, picks the "Wireless" line over landlines
4. **Confidence scoring** — HIGH (officer + verified email + mobile), MEDIUM (officer + email or phone), LOW (officer only), MISS
5. **Writes back** to columns D–J in your sheet, including a hyperlinked officer name and a "spot-check in BV recommended" note

## What it does NOT do

It does **not** log into BeenVerified, scrape BV, or replace BeenVerified. BV stays in your hands — the script's job is to give you pre-verified candidates so your BV step is just confirmation, not research.

## Sheet layout (default)

| Col | Field | Direction |
|---|---|---|
| A | Property address | input |
| B | Entity / owner name on deed | input |
| C | Officer name (if you already have it) | input |
| D | Officer name (with hyperlink to source) | **output** |
| E | Officer email | **output** |
| F | Officer phone (mobile preferred) | **output** |
| G | Confidence (HIGH / MEDIUM / LOW / MISS) | **output** |
| H | Sources used (comma-separated) | **output** |
| I | Notes (verification status, BV suggestion) | **output** |
| J | Last run timestamp | **output** |

## One-time setup

### 1. Install dependencies

```bash
cd ~/Projects/clients/david-w
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Get API keys

| Service | Signup | Free tier | Where to put the key |
|---|---|---|---|
| OpenCorporates | https://opencorporates.com/api_accounts | 500 calls/mo (no key) or higher with key | `OPENCORPORATES_API_TOKEN` in `.env` |
| Hunter.io | https://hunter.io/api | 25 verifications/mo free, $49/mo for 500 | `HUNTER_API_KEY` in `.env` |
| Numverify (optional) | https://numverify.com/ | 100 free/mo | `NUMVERIFY_API_KEY` in `.env` |

### 3. Set up Google Sheets access (one of two ways)

**Option A: Service account (recommended for production)**

1. Create a GCP project: https://console.cloud.google.com/projectselector2/home/dashboard
2. Enable the Google Sheets API
3. Create a service account: IAM & Admin → Service Accounts → Create
4. Download the JSON key file
5. Save it somewhere safe (NOT in this repo — `.gitignore` already blocks `*service-account*.json`)
6. Share your sheet with the SA's email address as Editor
7. Set `GOOGLE_SERVICE_ACCOUNT_JSON=/abs/path/to/key.json` in `.env`
8. Copy the sheet ID from the URL: `https://docs.google.com/spreadsheets/d/SHEET_ID_HERE/edit`

**Option B: OAuth (for prototyping on your own account)**

1. Run the google-workspace skill setup: `python ~/.hermes/skills/productivity/google-workspace/scripts/setup.py`
2. Add `--oauth` flag when running `enrich.py`
3. Note: this only works for sheets *you* own; service account is required for shared sheets

### 4. Copy the env template and fill in

```bash
cp .env.example .env
nano .env  # paste your keys
```

## Daily usage

```bash
cd ~/Projects/clients/david-w
source .venv/bin/activate
python enrich.py --sheet-id YOUR_SHEET_ID --tab Sheet1
```

Useful flags:
- `--limit 5` — process only the first 5 rows (for testing)
- `--dry-run` — don't write to the sheet, just print what would change
- `--force` — overwrite existing outputs (default: skip if column already filled)
- `--rate-limit 5.0` — seconds between officer lookups (default 3.0; bump up if you get rate-limited)
- `--oauth` — use OAuth user creds instead of service account

## Output

After each run, a CSV is saved to `output/run-YYYYMMDD-HHMMSS.csv` with the full audit trail: which source found what, verification status, confidence, and the time of run. Use this to debug or audit any individual row.

## Test it

```bash
source .venv/bin/activate
python tests/test_pipeline.py
```

This runs 24 mocked end-to-end tests covering: address parsing, scoring, full pipeline (entity → officer → email → phone), pre-filled officer handling, missing entity, missing source responses.

## Cost (estimated, for 5-10 rows/day)

- OpenCorporates: $0 (free tier covers it)
- Hunter.io: $0 on free tier, $49/mo if you exceed 25 verifications
- TruePeopleSearch: $0 (uses Camoufox from `/opt/camoufox-venv/`)
- Google Sheets API: $0
- Camoufox: $0 (already installed)

**Total: $0/month at David's volume.**

## Workflow

1. Add 5-10 properties to the sheet each day
2. Run `enrich.py`
3. Open BV, paste each address, confirm the top-candidate officer
4. Send outreach

Estimated time savings: 70-80% of the research work per row. The 30 seconds in BV stays because that's where the highest-trust data lives.

## Troubleshooting

| Problem | Fix |
|---|---|
| `NOT_AUTHENTICATED` | Service account JSON path wrong, or sheet not shared with SA email |
| `captcha hit` in TPS logs | Back off for 30 min, reduce `--rate-limit` to 5+ seconds |
| Hunter returns 429 | Free tier rate limit hit; wait or upgrade |
| OpenCorporates 404 | Entity name might be misspelled in your sheet — try a manual lookup on opencorporates.com first |
| Phone looks wrong (e.g. wrong person) | TruePeopleSearch matched a different "John Smith" — verify in BV, the script's confidence label reflects this |

## Architecture

```
enrich.py          # orchestrator: read sheet → enrich each row → write back
├── sheet.py       # gspread read/write, column mapping, Row dataclass
├── score.py       # confidence scoring (HIGH/MEDIUM/LOW/MISS)
├── extract_town() # "123 Main St, Fresno, CA 93720" → "Fresno, CA"
└── sources/
    ├── opencorporates.py     # entity → officers (uses existing public_apis.py)
    ├── hunter.py             # name+domain → verified email
    ├── truepeoplesearch.py   # Python wrapper for the scraper
    └── truepeoplesearch_scrape.py  # Camoufox browser automation
```

The orchestrator is the only thing you run. Source modules can be re-used or replaced independently — e.g. swap Hunter for Clearbit if Hunter's pricing changes.

## What to tell David

> "I've built the script. It runs against your sheet, finds the officer from CA SOS records, looks up their email and mobile phone from public sources, and writes everything back with a confidence score. You then spot-check the high-confidence rows in BeenVerified by hand. Once you've shared the sheet with the service account email I'll send you, just run `python enrich.py` once a day and it does the rest. Free tier covers your volume; cost is zero per month."

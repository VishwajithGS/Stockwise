# StockWise

Predictive inventory decision platform for small and medium retailers.
Inventory management plus demand forecasting, reorder recommendations, what-if simulation and strategy backtesting,
running on real sales from the UCI Online Retail II dataset (Dec 2009 – Dec 2011, GBP).

> Status: **Phase 3** done: analytics (sales, financial, inventory health, seasonality) and market basket analysis,
> on top of Phase 2 (data pipeline, seeding, simulation clock, sales, purchase orders, background jobs)
> and Phase 1 (foundation, authentication, core inventory).
> See the Progress section of `CLAUDE.md`.

## Prerequisites

- Docker Desktop (for PostgreSQL)
- Python 3.11
- Node.js 20.19+ (tested with Node 24)

## Ports

| Service | Port | Change it in |
|---|---|---|
| PostgreSQL (Docker) | **5433** | root `.env` (`POSTGRES_PORT`) + `backend/.env` URLs |
| FastAPI backend | **8010** | the `uvicorn --port` flag + `frontend/.env.local` (`VITE_API_PROXY_TARGET`) |
| Vite frontend | **5173** | `frontend/vite.config.js` |

Non-default ports are used so StockWise does not clash with other local Postgres/API services.

## Run locally

All commands are from the repo root unless noted. Windows commands shown; on macOS/Linux use
`python3.11 -m venv .venv` and `source .venv/bin/activate`.

### 1. Database

```bash
docker compose up -d db
```

This also creates the `stockwise_test` database used by the tests (only when the volume is first created).

### 2. Backend

```bash
cd backend
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env          # then set JWT_SECRET_KEY to a long random string
alembic upgrade head
uvicorn app.main:app --reload --port 8010
```

- API docs: http://localhost:8010/docs
- Health check: http://localhost:8010/api/health

### 3. Load the dataset (once)

Place `online_retail_II.xlsx` in `data/raw/`, then from `backend/` with the venv active:

```bash
python -m app.data.prepare      # ~2 min the first time (reads the xlsx), ~20 s after that
python -m app.data.seed         # ~45 s; add --reset to wipe dataset data and reload (users are kept)
```

`prepare` writes cleaned Parquet files and `cleaning_report.json` to `data/processed/` (gitignored).
`seed` loads products, categories, synthetic suppliers and costs, the sales history and demo users
(`owner@` / `manager@` / `staff@stockwise.example.com`, password `demo12345`), then sets the simulation
clock to the start date (default 2011-01-03, or `--start-date YYYY-MM-DD`). See `ASSUMPTIONS.md`.

### 4. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Log in with a demo user, or (on an empty database) you are sent to
**Set up StockWise** to create the owner account.

## Tests

PostgreSQL must be running (`docker compose up -d db`). The suite rebuilds the `stockwise_test` database from the
Alembic migrations on every run; it refuses to run against a database whose name doesn't end in `_test`.

```bash
cd backend
.venv\Scripts\activate
pytest            # or: pytest -v
```

## Configuration

`backend/.env` (see `backend/.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://stockwise:stockwise@localhost:5433/stockwise` | App database |
| `TEST_DATABASE_URL` | `…/stockwise_test` | Test database (wiped by tests) |
| `JWT_SECRET_KEY` | dev-only value | **Set this** to a long random string |
| `JWT_EXPIRE_MINUTES` | `480` (8 hours) | Login token lifetime |
| `BCRYPT_ROUNDS` | `12` | Password hashing cost |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed browser origins |
| `SIM_START_DATE` | `2011-01-03` | Default simulation start date (and "today" before the clock is first set) |
| `STARTING_STOCK_DAYS` / `STARTING_STOCK_WINDOW_DAYS` | `14` / `90` | Starting stock = 14 days of average demand over the 90 days before the start date |
| `SYNTHETIC_SEED` | `42` | Random seed for all synthetic values |
| `CURRENCY` | `GBP` | Currency label for money values |
| `JOB_WORKERS` | `2` | Background job threads (APScheduler) |
| `JOBS_RUN_INLINE` | `false` | Run jobs inside the request instead of in the background (the tests use this) |
| `IMPORT_MAX_BYTES` / `IMPORT_MAX_ROWS` | `2000000` / `5000` | Limits for CSV sales imports |

## Simulation clock

The top bar shows the simulated date. Managers advance it by 1, 7 or 30 days; each day receives due purchase orders,
replays that day's real sales up to available stock, and records unmet demand as (estimated) lost sales. Advances and
resets run as background jobs (`job_runs` table, `GET /api/jobs/{id}` for progress); only one clock job runs at a time
(409 otherwise). Owners start a new timeline from **Settings**, which wipes the current one. If the server stops during
a job, the job is marked FAILED on the next start and the clock is unlocked; completed days are kept.

## Analytics

The **Dashboard** and the **Analytics** page (Sales, Financial, Inventory health, Seasonality, Basket) read only data up
to the simulated date. Sales figures come from what the business actually sold (`sales`) plus estimated lost sales;
per-day averages count only days the shop was open (`store_days`). Metrics that use synthetic unit costs or the
synthetic holding cost rate carry a **Synthetic** badge. Health status (Healthy / Low / Overstocked / Dead) is as of
today; the thresholds are shown on the page and listed in `ASSUMPTIONS.md`.

**Market basket analysis** (FP-Growth via `mlxtend`) runs as a background job from the Basket tab or Settings
("Run now"). It mines invoices from the last 365 days of dataset demand up to today, stores the rules with the date
they were computed for, and is marked stale once the clock moves on. A new timeline deletes old rules. Product detail
shows "Frequently bought with" from the latest run.

## Data

Place `online_retail_II.xlsx` in `data/raw/` (gitignored; never commit raw data or large processed files).
Cleaning rules, synthetic values and known limitations are documented in **`ASSUMPTIONS.md`**.
Purchase costs, suppliers, lead times, holding costs and starting inventory are **synthetic** and are labelled
as such in the database and UI. Sales are used as a proxy for demand, so stockouts in the source data hide
true demand.

## Roles

| Role | Can |
|---|---|
| Owner | Everything, including users and settings |
| Inventory manager | Products, suppliers, stock adjustments, advancing the clock, purchase orders (except approval), CSV sales import, lost sales, financial and inventory health analytics, market basket analysis; (later) forecasts and planning tools |
| Sales staff | View products, stock and sales; record sales; sales and seasonality figures on the dashboard; (later) see alerts |

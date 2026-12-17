# StockWise

Predictive inventory decision platform for small and medium retailers.
Inventory management plus demand forecasting, reorder recommendations, what-if simulation and strategy backtesting,
running on real sales from the UCI Online Retail II dataset (Dec 2009 – Dec 2011, GBP).

> Status: **Phase 1** (foundation, authentication, core inventory). See the Progress section of `CLAUDE.md`.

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

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. On first run you are sent to **Set up StockWise** to create the owner account.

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
| `SIM_START_DATE` | `2011-01-01` | Simulated "today" until the clock is moved |
| `CURRENCY` | `GBP` | Currency label for money values |

## Data

Place `online_retail_II.xlsx` in `data/raw/` (gitignored; never commit raw data or large processed files).
Import comes in a later phase. Purchase costs, suppliers, lead times, holding costs and starting inventory are
**synthetic** and are labelled as such in the database and UI. Sales are used as a proxy for demand.

## Roles

| Role | Can |
|---|---|
| Owner | Everything, including users and settings |
| Inventory manager | Products, suppliers, stock adjustments, and (later) purchase orders, forecasts and planning tools |
| Sales staff | View products and stock; (later) record sales and see alerts |

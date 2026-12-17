# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project Summary

**StockWise** is a predictive inventory decision platform for small and medium retailers.

It is a full-stack inventory system (products, sales, suppliers, purchase orders, alerts) with these decision tools on top:

- **Demand forecasting**: gradient boosting compared against baseline models, with uncertainty ranges.
- **Reorder engine**: order-up-to policy that accounts for lead time and safety stock.
- **Stockout prediction**, **dead stock detection**, and **market basket bundle suggestions**.
- **What-if simulator**: Monte Carlo simulation plus a newsvendor model.
- **Strategy backtesting engine**: compares a fixed threshold policy, a moving-average order-up-to policy, and an ML order-up-to policy.
- **Simulation clock**: the app treats a chosen historical date as "today" and replays real sales day by day.

## Data

- **Real sales**: UCI Online Retail II (Dec 2009 to Dec 2011), stored at `data/raw/online_retail_II.xlsx`.
  - `data/raw/` is gitignored. Never commit `data/raw/` or large processed files.
- **Synthetic data**: purchase costs, suppliers, lead times, holding cost rate, and starting inventory.
  - Synthetic values must be clearly labelled, both in the UI and in the database (an `is_synthetic` flag or documented assumptions).
- **Known limitation**: sales are used as a proxy for demand. Stockouts in the source data hide true demand. Keep this limitation documented wherever forecasts are shown or explained.

## Stack

### backend/
- Python 3.11
- FastAPI, Pydantic v2
- SQLAlchemy 2.0, Alembic, PostgreSQL
- JWT auth (python-jose or PyJWT), passlib/bcrypt
- Pandas, NumPy
- XGBoost or LightGBM, scikit-learn, mlxtend, SHAP
- APScheduler
- Pytest

### frontend/
- React + Vite (JavaScript)
- Tailwind CSS
- React Router
- TanStack Query, Axios
- Recharts

### Infrastructure
- `docker-compose` for PostgreSQL, and later for the full app.

## Roles

- `OWNER`
- `INVENTORY_MANAGER`
- `SALES_STAFF`

## Rules

### Backend structure

```
backend/app/
  api/routes/    # FastAPI route handlers (thin: validate, call service, return schema)
  models/        # SQLAlchemy models
  schemas/       # Pydantic v2 request/response schemas
  services/      # All business logic
  ml/            # Forecasting, stockout, dead stock, market basket, SHAP
  simulation/    # Daily replay logic shared by the live clock and backtesting
  jobs/          # APScheduler background jobs
  core/          # config, security, db
```

### Business logic
- Business logic lives in `services/`, **never** in route handlers.
- Every endpoint has a Pydantic schema. Error responses use one consistent format.

### Stock changes
- All stock changes go through **one** inventory service function.
- That function runs inside a DB transaction and writes a `StockMovement` row for every change.
- Stock can **never** go negative.

### Time and the simulation clock
- "Today" **always** comes from the simulation clock service for anything business-related.
- Never use `datetime.now()` (or `date.today()`, etc.) for business logic. Real wall-clock time is only for technical concerns such as logging and token expiry.

### ML and data leakage
- ML code must never use data after the current simulated date.
- Write tests that prove no leakage occurs (for example, training and feature building with a cutoff date must ignore all later rows).

### Simulation and backtesting
- The daily replay logic (sales, deliveries, reorders) lives in `app/simulation/`.
- The live simulation clock and the backtesting engine both use this same code. Do not duplicate it.

### Background jobs
- Heavy work (model training, forecasting, backtests) runs in background jobs.
- Jobs store results in tables. The API reads those tables; it does not compute heavy results inside a request.

### Money
- Store money as `Numeric(12,2)`.
- Keep the dataset's currency, **GBP**, and label it in the API and UI.

### Frontend structure
```
frontend/src/
  pages/
  components/
  hooks/
  lib/           # API client (Axios)
```
- Use TanStack Query for **all** server data.

### Version control
- **Never** run `git add`, `git commit`, `git push`, or any `gh` command.
- **Never** create branches or modify git config.
- The developer handles all version control manually. When a phase is complete, list which files were created or changed.

### Progress tracking
- After each phase, update the **Progress** section at the bottom of this file.

## Progress

### Phase 1: Foundation, authentication, core inventory (done, 2026-12-17)
- **Setup:** docker-compose Postgres 16 on host port **5433** (also creates `stockwise_test`); backend on **8010**; Vite on **5173**, sending `/api` to the backend. Non-default ports avoid clashes with other local projects.
- **Backend:** FastAPI + sync SQLAlchemy 2.0 (psycopg 3); pydantic-settings config (`backend/.env`); CORS; one error format `{"error": {code, message, details}}` for app, validation, HTTP, integrity and unhandled errors; `GET /api/health`.
- **Auth:** PyJWT + `bcrypt` used directly (no passlib). `JWT_EXPIRE_MINUTES` (default 480). The first registered user becomes OWNER; after that only an OWNER can register users, serialised with a Postgres advisory lock. `get_current_user`, `get_optional_current_user`, `require_roles(...)`, `require_manager`, `require_owner` live in `app/api/deps.py`. The last active OWNER can't be demoted or deactivated.
- **Models** (migration `0001`): users, categories, suppliers, products, stock_movements (with `note` and `balance_after`), simulation_state (one row). Enums are VARCHAR + CHECK. Money is `Numeric(12,2)`. `current_stock >= 0` is also a DB CHECK.
- **Inventory:** `services/inventory_service.apply_stock_change` is the only writer of `current_stock`. It uses `SELECT … FOR UPDATE` with `populate_existing`, rejects zero changes, requires a note for ADJUSTMENT, and raises `InsufficientStockError` (409). It flushes but does not commit; the calling service commits.
- **Clock:** `services/clock_service.get_today/get_now` reads `simulation_state`, falling back to `SIM_START_DATE`. Read-only for now. `GET /api/simulation/clock`.
- **API:** auth (setup-status, register, login, me), users (OWNER), categories, suppliers CRUD (delete returns 409 while products use the supplier), products (list with search/filter/sort/pagination, create with `initial_stock` recorded as an INITIAL movement, edit, activate/deactivate, movements, adjustments). Product schemas forbid unknown fields, so `current_stock` can't be set directly.
- **Frontend:** auth context + Axios interceptor (token in localStorage, logout on 401), first-run setup page, role-aware sidebar (`src/lib/nav.js` is the single source for nav and route roles), protected routes with a Forbidden page, placeholders for unbuilt pages, Products list/detail/form, adjust-stock modal, Suppliers, Users.
- **Tests:** 114 Pytest tests against real Postgres (`tests/`): auth, role matrix, inventory service (negative stock, ledger, clock, concurrency with 10 threads). Verified that the concurrency and stale-copy tests fail when the row lock is removed.
- **Known gaps / next:** `httpx` deprecation warning from Starlette's TestClient (harmless); no data import yet; the clock can't be advanced yet; supplier dropdowns load the first 100 suppliers only.

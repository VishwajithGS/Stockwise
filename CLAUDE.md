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

### Phase 2a: Data pipeline and seeding (done, 2026-12-18)
- **Pipeline (`backend/app/data/`):**
  - `python -m app.data.prepare` reads the xlsx once into `data/processed/online_retail_raw.parquet` (~2 min; `--refresh` re-reads it). After that the pipeline takes ~20 s.
  - It writes `sales_clean.parquet`, `products.parquet`, `daily_sales.parquet` (zero-filled from each product's first sale, with a `store_open` flag) and `cleaning_report.json`.
  - Rules are pure DataFrame functions in `cleaning.py`, so 2b's CSV import can reuse them. Order: overlapping sheets, missing fields, cancelled invoices, non-product codes, non-positive quantity, price < £0.01, exact duplicates, cancelled originals. Outliers above `max(20 × the product's p95 line quantity, 500)` are capped, not removed.
  - The constants are in `app/data/config.py`; figures and reasoning are in `ASSUMPTIONS.md`.
  - Forecast products are the top 100 by units sold **before 2011-01-01** (no future information).
- **Seed:** `python -m app.data.seed [--reset] [--start-date] [--demo-password]` (~45 s).
  - Loads 12 keyword categories (`categories.py`), 5 synthetic suppliers and category cost factors (`synthetic.py`, seed 42), 4,697 products, 996,898 `historical_sales` rows (via COPY), `app_settings` (holding cost 20%), 3 demo users (`*@stockwise.example.com` / `demo12345`) and a `data_import_runs` report.
  - Then sets the clock to the start date. Refuses to run on a non-empty database unless `--reset`. Never touches users.
- **Migration `0002`:**
  - `products.is_forecast_product`.
  - `simulation_state.start_date` and `is_running`, plus a `sim_date >= start_date` check. The column is still called `sim_date`, because `current_date` is reserved in SQL.
  - New tables: `app_settings` (one row), `historical_sales` (dataset input, never served by the API), `sales` (source IMPORTED/MANUAL/SIMULATED), `data_import_runs` (JSONB report).
- **Inventory:** `apply_stock_changes(db, [StockChange…])` is now the single writer. It locks rows in id order, applies all or nothing, and writes one movement per change. `apply_stock_change` wraps it for a single change. The only exception is `reset_stock_ledger()`, called only when a new timeline starts.
- **Clock:**
  - `services/simulation_service.set_start_date(D)` wipes sales and movements, copies history strictly before D into `sales` as IMPORTED, sets starting stock to `ceil(14 × units in the 90 days before D / 90)` as INITIAL movements, and sets sim_date = start_date = D.
  - It lives in its own module to avoid an import cycle (inventory_service already imports clock_service). `clock_service` stays read-only and gains `day_start()` and `visible_until()`.
  - Start dates are allowed from first data day + 90 days to the last data day.
- **API/UI:** `ProductRead.is_forecast_product`; `GET /api/products?forecast=true`; a "Forecast product" badge on product detail.
- **Tests:** 186 pass (72 new) for the cleaning rules, aggregation, forecast-selection cutoff, categories, synthetic plan, COPY seed, batch inventory, and the reset/no-leak tests. Breaking the cutoff on purpose makes the leak tests fail.
- **Notes:** the default start 2011-01-03 has no transactions (the shop reopened on 2011-01-04). Times are stored as UTC.

### Phase 2b: Simulation clock, sales, purchase orders, jobs (done, 2026-12-23)
- **Dependencies:** `apscheduler==3.11.4`, `python-multipart==0.0.37`.
- **Migration `0003`:** `job_runs`, `lost_sales`, `purchase_orders`, `purchase_order_items`, `purchase_order_events` (status timeline), and the `manual_sale_invoice_seq` sequence.
- **Replay engine (`app/simulation/`):**
  - `engine.simulate_day(day, stock, arrivals, demand_lines, policy)` is pure. It receives arrivals first, then fills demand in time order up to stock (partial fulfilment), and records the rest as lost. It doesn't mutate its input. `OrderingPolicy` is a no-op hook for Phase 6 backtesting.
  - `db_runner.replay_day(db, day)` loads demand from `historical_sales` (active products only) and ORDERED purchase orders due on or before the day. It saves through one `apply_stock_changes` call and writes SIMULATED sales, lost sales, deliveries and events, then moves `sim_date`. It flushes; the caller commits.
  - `simulation_service.reset_timeline` also replays day D. `advance_days` commits after each day, so a failure leaves the clock on the last completed day; it stops at the end of the data.
- **Jobs (`app/jobs/`):**
  - `registry.register_job_type(name, uses_clock_lock=…)` lets later phases add job types; import their module in `jobs/__init__.register_all()`.
  - `runner` runs jobs on an APScheduler `BackgroundScheduler` (started in the FastAPI lifespan), or inline when `JOBS_RUN_INLINE` is set (tests).
  - `job_service.enqueue` claims the clock lock with an atomic `UPDATE … WHERE NOT is_running` (409 `clock_busy`). On startup, PENDING/RUNNING jobs are marked FAILED and the lock is released.
  - Writes (manual sales, imports, purchase order actions) are refused with 409 while a clock job runs.
- **API:**
  - Clock: `GET /simulation/clock` (today, start date, running flag, active and last job, allowed range, days remaining). `POST /simulation/start-date` (OWNER, needs `confirm: true`) and `POST /simulation/advance {days: 1|7|30}` (managers) return 202 with a job. `GET /jobs`, `GET /jobs/{id}`.
  - `GET /settings`, `GET /data/cleaning-report` (managers).
  - Sales: `GET /sales` (any role; date, product and source filters; GBP totals; never past the end of today). `POST /sales` (any role; multi-line, all-or-nothing, 409 if stock is short, list price, `MAN-######` invoices). `POST /sales/import/preview` and `/confirm` (managers; multipart CSV, the dataset cleaning rules, skipped rows with reasons).
  - `GET /lost-sales` (managers; labelled as an estimate).
  - Purchase orders: list, get, create (DRAFT), PUT (DRAFT only), approve (OWNER), mark-ordered, mark-delivered, cancel. Responses include `allowed_actions`. The lead time is seeded by `[SYNTHETIC_SEED, po id]`.
  - `ProductRead.on_order` = APPROVED + ORDERED quantities.
- **Frontend:**
  - Top bar `ClockWidget`: Advance +1/+7/+30 for managers, polls every second while a job runs, shows a progress bar, then the result or error. `useRefreshWhenClockJobEnds` refreshes every query when a clock job finishes.
  - Settings page (OWNER): start date picker limited to the allowed range, with a reset dialog where you type RESET; recent jobs; assumptions with Synthetic badges; the full cleaning report.
  - Sales page (filters in the URL, totals, Record sale modal) and a CSV import page (preview, then confirm).
  - Purchase order list, create/edit form (products limited to the supplier) and detail page (timeline, role-aware actions).
  - Product detail shows on-order quantity and, for managers, an estimated lost-sales card.
  - `ProductPicker` is a shared search component.
- **Tests:** 283 pass (97 new): pure engine, DB runner and advance (including failure mid-advance), no-leak tests (future rows in `historical_sales`, and future rows inserted directly into `sales` and `lost_sales`), job lifecycle and recovery, concurrent advance 409, purchase order transitions and role matrix, manual sales, CSV preview and confirm.
  - Removing the today filter from the sales or lost-sales service makes the leak test fail.
  - Smoke-tested against a real server with the background scheduler, then the dev DB was reset to 2011-01-03.
- **Real-data timings:** reset about 16 s; advancing 30 days about 19 s.
- **Notes:**
  - `backend/.env` still says `SIM_START_DATE=2011-01-01`, so the Settings "default" date shows 2011-01-01 until it is changed to 2011-01-03.
  - `store_open` exists only in `daily_sales.parquet`, not in the DB. Phase 3 will need it in a table.

### Phase 3: Analytics and market basket analysis (done, 2026-12-23)
- **Dependencies:** `mlxtend==0.25.0` (pulls scikit-learn, scipy); frontend `recharts` ^3 (own `charts` chunk in `vite.config.js`).
- **Migration `0004`:**
  - `store_days` (day, is_open), backfilled from `historical_sales`; the seed rebuilds it (`services/calendar_service.rebuild_store_days`). Missing days count as open.
  - `daily_stock` (day, product, closing_stock): `db_runner.replay_day(D)` snapshots D−1's closing stock first. Today's value is live `current_stock`.
  - `association_rules` (job_id, computed_for, antecedent_ids/consequent_ids int arrays, support, confidence, lift, leverage, conviction).
  - `simulation_state.timeline_id`, incremented by every reset. `reset_timeline` also deletes `daily_stock` and `association_rules`.
- **Analytics (`services/analytics_service.py`, raw SQL):**
  - All endpoints take `date_from`/`date_to` (clamped to today; default last 90 days), `category_id`, `product_id`. They read `sales` + `lost_sales`, never `historical_sales`. Per-day averages use open days only.
  - `GET /analytics/sales` (any role): totals, growth vs the previous equal period, day/week/month series, top products and categories.
  - `GET /analytics/financial` (managers): revenue, gross profit and margin at current synthetic cost, inventory value (live or from `daily_stock`), holding cost, slow-moving capital (DEAD + OVERSTOCKED), lost revenue; flags `costs_are_synthetic`, `holding_cost_is_synthetic`.
  - `GET /analytics/inventory-health` (managers): as of today; status/search/sort/pagination; summary per status; thresholds. Thresholds and pure formulas live in `services/inventory_health.py` (not a separate config module).
  - `GET /analytics/seasonality` (any role): defaults to all history up to today; weekday × month heatmap (revenue per open day), monthly trend by year, Sep–Nov share and peak month.
- **Market basket:**
  - `ml/basket.py` (pure): `load_invoice_lines` (historical_sales, 365 days up to today), `build_baskets` (keeps products in ≥ 30 invoices; support over all invoices), `mine_rules` (FP-Growth + association rules).
  - Job type `analytics.market_basket` (`jobs/analytics_jobs.py`) holds the clock lock; `services/basket_service` stores rules and keeps the last 5 runs. Only runs whose `timeline_id` matches and whose `computed_for` ≤ today are served; stale once today moves on. Runs only on demand.
  - `GET /analytics/basket` (status), `POST /analytics/basket/run` (202, optional thresholds), `GET /analytics/basket/rules` (search, sort, filters), `GET /products/{id}/frequently-bought-with` (managers).
- **Frontend:**
  - Dashboard rewritten (role-aware tiles, 90-day revenue trend, health breakdown, top products, alerts placeholder).
  - Analytics page `/analytics/:tab?` with Sales, Financial, Inventory health, Seasonality and Basket tabs; filters in the URL; every chart has a table view; Synthetic and Estimate badges; link to the cleaning report (Settings anchor for owners, modal for managers).
  - Settings: "Run basket analysis now" in recent jobs; cleaning report extracted to `components/CleaningReport.jsx`. Product detail: "Frequently bought with". Clock widget labels the basket job.
- **Tests:** 348 pass (65 new): health classification and formulas, analytics cutoff (future rows in `sales`, `lost_sales`, `daily_stock` and `historical_sales` change nothing), open-day averages, financial figures by hand, `daily_stock` from the replay, basket format, no future invoices, staleness, timeline invalidation, pruning, 409 while the clock is busy, roles. Removing the today clamp or the basket upper bound makes 4 tests fail.
- **Real-data timings** (after a 30-day advance): sales 0.4 s, financial 0.4–0.6 s, health 0.2–1.2 s, seasonality 0.2–0.8 s, basket job ~14 s (19,533 baskets, 2,438 products, 1,469 rules). Dev DB reset to 2011-01-03 afterwards.
- **Notes:** `backend/.env` may still say `SIM_START_DATE=2011-01-01`. Days of cover counts open days while lead time counts calendar days (LOW is slightly conservative). Gross profit uses today's synthetic cost for all past sales.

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
- In LIVE mode "today" is the real date in the business's time zone, and `clock_service.wall_now` is the **one** place that reads the wall clock for it. Everything else still asks the clock service.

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
- The currency is a setting, and is always labelled in the API and UI: **GBP** (the dataset's currency) in SIMULATION mode, the business's own currency (default INR) in LIVE mode. Read it from `core/business.currency()`, never hard-code it.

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

### Documentation
- `docs/PROJECT_GUIDE.md` is the complete guide to the project (concepts, architecture, data, database, every subsystem, API, frontend, tests, decisions, limitations).
- After each phase, update it as its section 21 describes: status table, the affected sections, and a changelog entry. Take facts from the code, not memory.
- Exact figures and thresholds stay in `ASSUMPTIONS.md`; the guide explains them and links there.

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

### Phase 4: Demand forecasting (done, 2026-12-26)
- **Dependencies:** `lightgbm==4.7.0`, `shap==0.51.0`, `holidays==0.111`, `joblib==1.6.0`.
- **Migration `0005`:** `model_runs` (kind TRAINING/EVALUATION, trained_until, params/metrics JSONB, artifact_path, job_id, timeline_id), `forecasts` (product, run, forecast_date, target_date, model_name, p10/p50/p90 with an ordering CHECK, is_closed), `product_forecast_stats` (group, model, `daily_error_std` for Phase 5, wape/mae/bias), `forecast_explanations` (JSONB per product and horizon), `job_runs.parent_job_id`.
- **ML (`app/ml/`, pure):**
  - `calendar.py`: planned closed days (Saturday, England bank holidays, Easter Sunday, 24 Dec – 3 Jan) and calendar features.
  - `features.py`: open-day panel up to the cutoff; backward-only lags, rolling means/stds, level, intermittency, price, calendar, category; SBA path; scaled model matrix.
  - `forecast.py`: baselines (MA28, seasonal naive, SBA), one global direct multi-horizon LightGBM, groups (fast/slow/intermittent/new), `fit()` with 2 inner validation folds, selection on **weekly WAPE** per group, p10/p90 from scaled validation residuals, `predict()` (0 on closed days, 0 ≤ p10 ≤ p50 ≤ p90).
  - `explain.py`: SHAP grouped into plain-language drivers. `evaluate.py`: rolling-origin CLI (8 validation + 5 test folds), JSON report.
  - `forecast_data.py`: loads `historical_sales` demand and `store_days` up to the cutoff (the only DB code).
- **Jobs:** `JobContext.chain()` queues a follow-up job that inherits the clock lock (`parent_job_id`). `forecast.generate` is chained after every advance and reset (`FORECAST_AFTER_CLOCK_JOBS`), retrains when the model is ≥ 7 simulated days old, stores forecasts and explanations. `forecast.train` retrains on demand. Artifacts in `backend/artifacts/models/` (last 3 kept). A reset deletes TRAINING runs (forecasts cascade) but keeps evaluations. `GET /simulation/clock` gains `followup_job`; `last_job` ignores follow-ups.
- **API (`/forecasts`, managers):** overview, `/{id}?horizon=7|14|30` (90-day history from `historical_sales` up to today), `/{id}/explanation`, `/performance`, `/accuracy?lead=`, `/evaluation` (only folds whose test window ended by today), `POST /train` (202). Every response carries the demand-proxy note.
- **Frontend:** Forecasts page (product list, horizon selector, history + p50 + p10–p90 band, "Why this forecast?"), Model Performance page (validation per group vs baselines, live accuracy, visible evaluation folds, Retrain now); `ForecastChart`; clock widget labels and reports the chained forecast job; the refresh hook also watches the follow-up job.
- **Evaluation (real data, test folds Jul–Dec 2011, run once after freezing the method):** weekly WAPE StockWise 0.570 vs moving average 0.564 (a tie), LightGBM 0.565, seasonal naive 0.710, SBA 0.682; daily WAPE 0.902 vs 0.909; 7-day totals 0.496 vs 0.520; 30-day totals 0.436 vs 0.413; bias −10% vs −11%; p10–p90 coverage 72.9%. LightGBM clearly helps intermittent products; on fast and slow products the moving average is as good. Validation (2010–Mar 2011): 0.637 vs 0.682. Full tables in `ASSUMPTIONS.md` §10.
- **Method change found on validation only:** selecting on daily WAPE gave −47% bias, so selection uses weekly WAPE.
- **Tests:** 398 pass (50 new): calendar, panel, features, no-leak (features, training rows, baselines, end-to-end with future `historical_sales` scaled ×100), chronological folds, non-negative and ordered quantiles, closed days 0, group fallback, job chaining and lock handover, weekly retrain, reset, API roles and fold filtering. Removing the cutoffs makes 5 unit tests fail and the end-to-end test fail.
- **Timings (real data, default start):** train + forecast + SHAP about 25–43 s; advance 1 day + forecasts (no retrain) about 8 s; reset + retrain about 54 s; forecast endpoints about 0.3 s; full evaluation about 7 min.
- **Notes:** the p10–p90 range is too narrow in the autumn peak (coverage 73% vs the 80% target); forecasts still understate demand (negative bias), which Phase 5 safety stock should allow for.

### Phase 5: Decision engines, alerts and the what-if simulator (done, 2026-12-26)
- **Dependency:** `scipy==1.17.1` pinned (already installed with scikit-learn).
- **Migration `0006`:** `recommendations` (timeline_id, created_for_date, product, supplier, type REORDER/STOCKOUT_RISK/DEAD_STOCK, status OPEN/ACCEPTED/DISMISSED, priority, value, details JSONB breakdown, explanation, job_id, purchase_order_id, decided_by/at), `alerts` (timeline_id, stable `key`, type, severity CRITICAL/WARNING/INFO, product/supplier/PO, message, details, is_read, created_for_date, last_seen_on, resolved_on), `purchase_orders.actual_arrival` (backfilled).
- **Purchase orders:** "Mark ordered" sets the promised `expected_arrival = today + ⌈avg lead time⌉` and a hidden `actual_arrival = today + drawn lead time`; the replay delivers on the actual date, so deliveries can be late. `add_draft()` (no commit) is shared by PO creation and recommendations.
- **Pure formulas (`services/decisions.py`):** lead time (ceil), P = L + R, z = norm.ppf (cached), safety stock z·σ·√P, target, inventory position (stock + on order + **drafts**), order = ⌈target − position⌉ (spec example → 142), reorder point; split-normal demand sampler (2,000 paths, seed 42 + product id, days linked by ρ); `run_stock` (arrivals first, like the replay); stockout probability, risk HIGH ≥ 50% / MEDIUM ≥ 20%; days of cover; fast sellers (top 20%), bundle partner (1-to-1 rule either way, highest lift), dead-stock action BUNDLE/DISCOUNT/STOP_REORDERING; newsvendor (Cu/(Cu+Co)); plain-language explanations with SHAP drivers.
- **Phase 4 change:** `fit()` stores `error_correlation` per group (real data: all 0.083, fast 0.125, slow 0.084, intermittent 0.038); default 0.3 until a model has it.
- **Inputs (`services/decision_inputs.py`):** latest forecast set ≤ today for forecast products; 28-open-day moving average of `historical_sales` for every other product; open POs (on order, drafts, arrivals on promised dates, overdue); health rows; last sales; latest valid basket run; drivers. Suppliers missing → None (not NaN).
- **Service (`services/decision_service.py`):** `compute`, `generate` (replaces OPEN recommendations, skips products decided today, syncs alerts, commits), list/status (stale flag), recalculate (slider), dismiss, `create_purchase_orders` (group by supplier, split at 200 lines, all or nothing, clock idle, ACCEPTED + PO id), `product_decision`. `services/alert_service.py`: keyed conditions (STOCKOUT_RISK HIGH per product, REORDER_NOW per supplier when below the reorder point, DEAD_STOCK, OVERDUE_DELIVERY), create/update/resolve, more severe → unread again; staff see STOCKOUT_RISK only.
- **What-if:** `simulation/whatif.py` (pure; 1–4 options + newsvendor; revenue/profit mean p10 p90, stockout probability, lost/sold/leftover, fill rate, holding cost, capital; shared histogram) and `services/whatif_service.py` (defaults; scenarios scale the same seeded paths; runs in the request).
- **Jobs:** `decisions.generate` (`jobs/decision_jobs.py`, clock lock) chained after `forecast.generate`/`forecast.train`, or straight after the clock job when there are no forecast products (`DECISIONS_AFTER_CLOCK_JOBS`, default true). `GET /simulation/clock` adds `followup_jobs` (the chain); `followup_job` is its last job. Reset deletes recommendations and alerts.
- **API:** `/recommendations` (list, status, get, recalculate, dismiss, purchase-orders, refresh), `/alerts` (list, unread-count, read, read-all; any role), `/products/{id}/decision`, `/what-if/defaults`, `POST /what-if` (managers unless noted).
- **Frontend:** Recommendations page (`/recommendations/:tab?`: tabs, filters, "Why?" with `ReorderBreakdown` and the service-level slider, editable quantities, Create purchase orders, Dismiss, Refresh now, stale banner); Alerts page and top bar `AlertBell`; Dashboard top alerts and at-risk products (placeholder replaced); `ProductDecisionPanel` on product detail; What-If page (form, strategy cards, profit histogram, stockout bars, assumptions); clock widget labels and reports the whole chain; nav items built.
- **Tests:** 461 pass (63 new): pure formulas against hand calculations, sampler, risk, dead stock, newsvendor, what-if reproducibility and engine match; DB tests for generation, no future data (future `historical_sales` and future forecast sets change nothing), recalculate, dismiss, PO creation grouped by supplier with the split, all or nothing, drafts counted, alert lifecycle, staff alerts, overdue delivery, the chain clock → forecasts → decisions, reset, product view, what-if API. Removing every cutoff layer of the moving average, or the forecast-date filter, makes the leak tests fail.
- **Real-data timings (default start):** decisions job about 3–7 s for 4,697 products (2,452 reorders, 1,251 stockout risks, 391 dead/overstocked, about 650 alerts on day one); recommendation/alert/what-if requests 0.01–0.15 s; advance 1 day + forecasts + decisions about 15–20 s; reset + retrain + decisions about 63 s. Dev DB left at 2011-01-03.
- **Notes:** safety stocks are large on lumpy products (independent-day √P assumption; Phase 6 will measure the achieved service level); decisions see only the end of a multi-day advance; the newsvendor quantity is generous because leftovers carry over; alert read state is shared. "Real business mode" is deferred until after Phase 6.

### Phase 6a: Strategy backtesting (done, 2026-12-28)
- **Migration `0007`:** `backtest_runs` (config, tuned settings, totals, summary text), `backtest_results` (per strategy and product: metrics and daily stock, lost and ordered series), `backtest_forecasts` (walk-forward forecast cache keyed by a hash of the setup), `app_settings.ordering_cost` (£20, synthetic).
- **Engine (`app/simulation/backtest.py`, pure, in memory):** plugs strategies into `engine.simulate_day`'s policy hook. FIXED_THRESHOLD (s and Q in days of demand, grid 7–42 × 14–84), MA_ORDER_UP_TO (Phase 5 order-up-to on `decisions.moving_average`, now shared), ML_ORDER_UP_TO (Phase 4 forecasts). Identical setup: the Phase 2a starting stock rule, real demand, lead times drawn from `[seed, product, k]`, the same costs and review days. Each strategy is tuned on the tuning period (lowest total cost), then run once on the test period. `FutureDataError` stops a strategy that reads a later day or a forecast made after its use.
- **Walk-forward ML (`app/ml/walk_forward.py`):** retrains every 7 (or 28) days on data before each retrain day; forecasts cached in `backtest_forecasts`.
- **Metrics:** stockout days, fill rate, lost units/revenue/margin, average stock units and value, holding cost, orders, ordering cost, total cost = holding + lost margin + ordering, achieved cycle service level; per product and in total; a plain-language summary from the numbers.
- **Jobs/API/UI:** `backtest.run` job (clock lock, progress); `/backtests` (defaults, list, get, run, products, series); the test period must end by today. Backtesting Lab page (form, strategy cards, metric bars, inventory-over-time chart with stockout days, per-product table, summary, assumptions). Offline report `python -m app.simulation.backtest_report` writes `artifacts/backtests/`.
- **Tests:** 501 at the end of 6a (40 new): engine, strategies, identical demand and lead times, metric arithmetic, grid tuning, no-future guards (removing either guard makes 2 tests fail), cache reuse, job and API.
- **Real result (tuning Mar–Dec 2010, test Jan–Dec 2011, 100 products, weekly retraining, about 80 min the first time):** total cost fixed threshold £68,943, moving-average order-up-to £88,795, ML order-up-to £88,701. The fixed threshold wins only on ordering cost (382 orders vs about 2,800); holding + lost margin is £30,821 ML, £33,015 moving average, £61,303 fixed. Below about £12 per order both order-up-to strategies would win. ML vs moving average is a tie (ML cheaper on 47 of 100 products). All tuned settings sit at the grid edge, and 99.9% service level reaches only about 96% of cycles without a stockout. Details in `ASSUMPTIONS.md` §12.
- **Not done (Phase 6b):** polish, CI, Docker, deployment, demo script, final README.

### Live mode part 1 (L1): modes, the switch, the nightly refresh (done, 2026-12-28)
- **Migration `0008`:** `simulation_state.mode` (SIMULATION/LIVE), `setup_complete`, `live_since`; `app_settings.currency` (default INR), `timezone` (default Asia/Kolkata), `closed_weekdays` (smallint[]), `holiday_country` (default IN), with CHECKs.
- **Business context:** `core/business.py` (a ContextVar: mode, currency, time zone, calendar rules), loaded per request by the async router dependency `api/deps.load_business` and around every job by `business_service.activate`. `ml/calendar.CalendarRules` switches between the dataset calendar and the business's closed weekdays and public holidays (`holidays` country).
- **Clock:** in LIVE `get_today()` is `wall_now(zone).date()`; `day_start` and `local_date` use the business zone. `require_simulation()` (409 `live_mode`) guards advance, reset, start date and `replay_day`.
- **One demand source:** `services/demand_source.py` (`{demand}` placeholder). SIMULATION reads `historical_sales`, LIVE reads `sales`. Used by forecasting, decisions, basket, backtesting, forecast history/accuracy and the calendar; days are grouped `AT TIME ZONE :tz`. Basket analysis ignores lines without an invoice number.
- **Workspace (`services/workspace_service.py`, `/workspace`, OWNER for changes):** live setup (typed `LIVE`, one-way, wipes all business tables but users, settings and clock; demo users deactivated by default), business settings, Go live (needs one active product; selects live forecast products and runs the first nightly refresh), full reset (typed `RESET`, back to SIMULATION, optional `workspace.reload_dataset` job that reruns the seed without touching users).
- **Nightly refresh (`services/live_service.py`):** a scheduler tick every `LIVE_TICK_MINUTES` (15) enqueues `live.nightly` once per local day after `LIVE_NIGHTLY_HOUR` (2), at most 3 failed tries; it snapshots finished days into `daily_stock`, rebuilds `store_days`, reselects forecast products when retraining is due (top 100 with ≥ 90 days of history in the last 365) and chains forecasts → decisions.
- **Other live rules:** recommendations refresh waits for Go live (409 `setup_not_complete`); live purchase orders have no hidden `actual_arrival`; live open-day windows stop at the first recorded day (no false dead stock on day one); CSV sales import dates use the business zone.
- **Frontend:** top bar "Simulation: <date>" / "Live: <date>" (no Advance in live); Settings → Data mode card (switch, business settings, Go live, reset dialogs); money in the business currency (`useBusinessCurrency`, `en-IN` formatting for INR).
- **Tests:** 531 pass (30 new in `test_live_mode.py`): `get_today` in both modes and the IST day boundary, blocked simulation actions, one-way switch and reset, settings validation, nightly once per day and retries, snapshots, live forecast product selection, live no-leak (future sales change nothing), cold start, What-If in INR (the What-If schemas used to accept only GBP; every money label now follows the business currency). Removing the live demand cutoff or the selection cutoff makes the leak tests fail.
- **Smoke test** on a throwaway database: live setup 1.3 s, a manual sale in INR at +05:30, advance refused, Go live → nightly → decisions in under 1 s, reset back to an empty simulation.
- **Next (L2):** done, see below. Use a separate database (`stockwise_live`) for real data, as `docs/RUNNING.md` explains.

### Live mode part 2 (L2): onboarding imports, readiness, evaluation, the wizard (done, 2026-12-28)
- **Migration `0009`:** `onboarding_uploads` (a confirmed sales file waiting for its job: kind, filename, content set to NULL when the job ends, options, status PENDING/IMPORTED/FAILED, report, job_id, created_by).
- **Pure helpers (`app/data/onboarding/`):** `files` (CSV with separator sniffing, UTF-8 or cp1252; `.xlsx` with openpyxl read-only; `.xls` refused; spreadsheet row numbers kept; size and row limits), `fields` (fields, needs and synonyms per import), `columns` (suggested mapping: exact synonyms, then difflib ≥ 0.85, each column once), `values` (numbers: currency symbols, Western and Indian grouping, "(120)", decimal comma refused; 10 date formats detected as ok/ambiguous/partial/unreadable), `wide` (one column per date → one line per product and day), `templates`.
- **Service (`services/onboarding_service.py`):** inspect → preview (rolls back) → confirm, the file sent again each step. Rows end as error / skip / import (+ warning), first problem wins; missing required columns, a column used twice and ambiguous or unreadable dates block. Suppliers (std default 20% of the mean; existing names skipped), products (INITIAL movements through `apply_stock_changes`; missing cost = 0.6 × price, `is_synthetic_cost`; categories created; supplier by name), sales history (dataset cleaning masks reused; C-invoice and non-product rules off by default; date-only lines at midday local, today's at now; future lines refused; lines already imported skipped; unknown SKUs skip or create; COPY as IMPORTED; no stock change; `store_days` rebuilt). Suppliers/products commit in the request; sales go through job `onboarding.import_sales` (clock lock; any failure rolls back and marks the upload FAILED). Limits in config: 10 MB / 20,000 rows, sales 25 MB / 500,000 rows.
- **Readiness (`services/readiness_service.py`):** none / short (< 90 days) / basic (< 365) / seasonal per product, `forecast_method` in words (same rule as Go live), summary messages. **Evaluate on my data:** needs 174 days (90 + 56 + 28), selects live forecast products, queues `backtest.run` (retrain every 28 days by default). Live backtests end yesterday and split 60/40.
- **API (`/onboarding`):** status, templates, readiness (managers); `{kind}/inspect`, `{kind}/preview`, `{kind}/confirm` (managers; sales 202 with a job); uploads/{id}; evaluate (owner, 202).
- **Frontend:** Onboarding page `/onboarding/:step?` (sidebar item only in live mode via `liveOnly`): step list with states; shared `ImportStep` (templates, file and sheet, mapping dropdowns, sales layout / unknown SKUs / dataset rules, date-format chooser, totals, counts, first rows, issue lists, Import, job progress); Readiness table; Evaluate (link to the Lab); Go live. Settings' live-setup hint links to it. Hooks in `hooks/useOnboarding.js` (`useJob` polls a job).
- **Tests:** 584 pass (53 new: 34 pure in `test_onboarding_files.py`, 19 API/DB in `test_onboarding.py`): column detection, number cleaning, date formats incl. ambiguous never guessed, missing columns block, unknown SKUs skip/create, wide format, xlsx = csv, failed product import and failed sales job write nothing, re-import adds nothing, readiness labels, evaluate, wizard status. Breaking the future-date check or the already-imported check makes a test fail.
- **Not checked yet:** the wizard in a browser (the build passes).

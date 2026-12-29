# StockWise: Project Guide

The complete guide to how StockWise works: what it does, why it is built this way, and where each piece lives.
Read it top to bottom once. After that, use it as a reference.

- **Covers:** Phases 1 to 6a and live mode parts 1 and 2 (everything built so far).
- **Last updated:** 2026-12-28, after live mode part 2 (L2).
- **Companion files:**
  - [`ASSUMPTIONS.md`](../ASSUMPTIONS.md): the exact data figures, cleaning counts, synthetic values and thresholds.
  - [`README.md`](../README.md): setup commands.
  - [`docs/RUNNING.md`](RUNNING.md): the everyday run commands.
  - [`CLAUDE.md`](../CLAUDE.md): the project rules and a short progress log.
- **Maintenance:** this guide is updated at the end of every phase (see [section 21](#21-keeping-this-guide-up-to-date)).

---

## Contents

1. [What StockWise is](#1-what-stockwise-is)
2. [Status and roadmap](#2-status-and-roadmap)
3. [The big idea: the simulation clock](#3-the-big-idea-the-simulation-clock)
4. [Glossary](#4-glossary)
5. [Architecture](#5-architecture)
6. [Data: the dataset, the pipeline and the seed](#6-data-the-dataset-the-pipeline-and-the-seed)
7. [Database](#7-database)
8. [Backend foundations](#8-backend-foundations)
9. [Backend subsystems](#9-backend-subsystems)
10. [Analytics and market basket analysis](#10-analytics-and-market-basket-analysis)
11. [Demand forecasting](#11-demand-forecasting)
12. [Decision engines, alerts and the what-if simulator](#12-decision-engines-alerts-and-the-what-if-simulator)
13. [Strategy backtesting](#13-strategy-backtesting)
14. [Live mode: running on a real business's data](#14-live-mode-running-on-a-real-businesss-data)
15. [API reference](#15-api-reference)
16. [Frontend](#16-frontend)
17. [Testing](#17-testing)
18. [Running, configuring and operating](#18-running-configuring-and-operating)
19. [Design decisions and their reasons](#19-design-decisions-and-their-reasons)
20. [Known limitations](#20-known-limitations)
21. [Keeping this guide up to date](#21-keeping-this-guide-up-to-date)
22. [Changelog by phase](#22-changelog-by-phase)

---

## 1. What StockWise is

StockWise is a **predictive inventory decision platform** for small and medium retailers. It is made of two layers.

1. **An inventory system.** It covers products, categories, suppliers, stock levels with a full ledger of every change, sales, purchase orders, users and roles.
2. **Decision tools on top.** These answer the questions a shop owner actually has:
   - What will sell next week? (demand forecasting)
   - What should I reorder, and how much? (reorder engine)
   - What is about to run out? (stockout prediction)
   - What isn't selling? (dead stock)
   - What do customers buy together? (market basket analysis)
   - What if demand rises 20%? (what-if simulator)
   - Which ordering strategy would have worked best? (backtesting)

The data is real: about one million sales lines from a UK online gift retailer, covering December 2009 to December 2011 (the **UCI Online Retail II** dataset). That dataset has no costs, suppliers, lead times or stock levels, so these are **synthetic**: generated from a fixed random seed, and labelled "Synthetic" everywhere they appear.

### Who uses it (roles)

| Role | Who they are | What they can do |
|---|---|---|
| `OWNER` | The business owner | Everything: users, settings, starting a new timeline, approving purchase orders |
| `INVENTORY_MANAGER` | Runs stock and buying | Products, suppliers, stock adjustments, advancing the clock, purchase orders (not approval), CSV imports, lost sales, financial and health analytics, basket analysis, forecasts and model performance |
| `SALES_STAFF` | Shop floor | View products, stock and sales; record sales; sales and seasonality figures |

The first account ever registered becomes the OWNER. After that, only an OWNER can create users. The full role matrix per endpoint is in [section 15](#15-api-reference).

---

## 2. Status and roadmap

| Phase | Content | Status |
|---|---|---|
| 1 | Foundation: project setup, JWT auth with roles, products, suppliers, categories, stock ledger | Done (2026-12-17) |
| 2a | Data pipeline (cleaning the dataset) and seeding the database | Done (2026-12-18) |
| 2b | Simulation clock with daily replay, sales (manual and CSV), purchase orders, background jobs | Done (2026-12-23) |
| 3 | Analytics (sales, financial, inventory health, seasonality) and market basket analysis | Done (2026-12-23) |
| 4 | Demand forecasting: baselines, global LightGBM, per-group selection, p10/p50/p90, SHAP explanations, rolling-origin evaluation | Done (2026-12-26) |
| 5 | Decision engines: reorder (order-up-to with safety stock), stockout risk, dead stock, recommendations and alerts, what-if simulator with newsvendor | Done (2026-12-26) |
| 6a | Strategy backtesting: in-memory replay with three strategies, tuning and test periods, walk-forward ML, Backtesting Lab | Done (2026-12-26) |
| L1 | Live mode part 1: SIMULATION / LIVE modes, business settings (currency, time zone, calendar), one-way switch and full reset, one demand source, nightly refresh, live forecast products | Done (2026-12-28) |
| L2 | Live mode part 2: onboarding imports (CSV and Excel, column mapping, date formats), readiness check, evaluation on the business's own data, onboarding wizard | Done (2026-12-28) |
| 6b | Polish, CI, Docker and deployment, demo script, final README | Not started |

Every sidebar item is now built (`built: true` in `frontend/src/lib/nav.js`).

---

## 3. The big idea: the simulation clock

This is the single most important concept in the project. **Read this section twice.**

### The problem it solves

The dataset is history: it ends in December 2011. A forecasting or reordering tool needs a "today", with a past it can learn from and a future it must *not* see. If we simply loaded all two years, every forecast could "cheat" by looking at the answer.

### The solution

StockWise pretends a chosen historical date is **today**, and replays the real sales one day at a time.

```
 Dec 2009                     start date D        today              Dec 2011
    |----------------------------|------------------|----------------------|
      dataset history before D     replayed by the     not visible yet:
      -> copied into `sales`       clock, day by day   the app can't see it
         as IMPORTED (the past)    (SIMULATED sales)   until the clock reaches it
```

- **Starting a timeline at date D** (OWNER, in Settings):
  1. Wipes the previous timeline.
  2. Copies all history *before* D into the app as past sales.
  3. Gives every product starting stock.
  4. Replays day D.
- **Advancing the clock** (managers, buttons in the top bar: +1, +7 or +30 days) replays each following day:
  1. Purchase orders due that day arrive.
  2. That day's real customer demand is sold, **but only as far as stock allows**.
  3. Whatever couldn't be sold is recorded as a **lost sale**.
- **When the clock shows date D, day D has already been replayed.** You are looking at the end of that day.

### The consequence: the app has its own economy

Because sales are limited by *our* stock, the app's sales diverge from the dataset's sales. If you never reorder, stock runs out after about two weeks, and demand turns into lost sales. Purchase orders (and, later, the reorder engine) are how you keep the shop stocked. That is what makes the decision tools meaningful: their recommendations change the outcome.

### The rules the clock enforces

1. **"Today" always comes from `clock_service`.** Business code never calls `datetime.now()` or `date.today()`. Real wall-clock time is used only for technical things: token expiry, job timestamps, logs.
2. **Nothing after today is visible.** Every query that serves data filters to `< end of simulated today`. Tests prove it by inserting future rows and checking they never appear.
3. **ML never uses data after today.** Basket analysis reads invoices up to today only; forecasting trains and builds features on demand up to today only (see [11.2](#112-what-is-forecast-and-from-which-table)). Even the choice of the 100 "forecast products" uses only sales before 2011-01-01.
4. **Only one clock operation runs at a time.** A lock (`simulation_state.is_running`) stops two advances or resets from overlapping (see [9.4](#94-background-jobs)).

---

## 4. Glossary

| Term | Meaning |
|---|---|
| **Simulated today** | The date the app treats as now. Stored in `simulation_state.sim_date`, read through `clock_service.get_today()`. |
| **Timeline** | Everything from one start date onward. Starting a new timeline deletes the old one. `simulation_state.timeline_id` counts timelines. |
| **Historical sales** (`historical_sales`) | The cleaned dataset: what customers *wanted* (demand input for the replay, and the forecasting target). Never read by sales analytics. The API serves it only as daily totals up to today, on the forecast chart. |
| **Sales** (`sales`) | What the business *actually* sold. Source is IMPORTED (history before the start date, or a CSV import), SIMULATED (sold by the replay) or MANUAL (recorded by a user). |
| **Demand vs sales** | Demand is what customers want; sales are what we could fill. The gap is lost sales. |
| **Lost sale** (`lost_sales`) | Demand the replay couldn't fill because stock was short. Always labelled an **estimate**. |
| **Stock movement** (`stock_movements`) | One row per stock change, with a reason (SALE, DELIVERY, ADJUSTMENT, INITIAL) and the balance after it. This is the ledger. |
| **Synthetic** | Generated, not real: supplier data, lead times, unit costs, holding cost rate, starting stock. Always labelled. |
| **Open day** | A day the shop traded (it had at least one transaction in the dataset). Saturdays and the Christmas closure are closed. Stored in `store_days`. |
| **Clock lock** | `simulation_state.is_running`. Held by advances, resets, basket runs, forecast jobs and decision runs, so they can't overlap. |
| **Job** | Background work recorded in `job_runs` (status, progress, result). |
| **On order** | Units on APPROVED or ORDERED purchase orders: committed but not yet received. |
| **Forecast product** | One of the top 100 products by units sold before 2011-01-01 (`products.is_forecast_product`). These are the products that get forecasts. |
| **Lead time** | Days between ordering from a supplier and the goods arriving. Synthetic, per supplier, with randomness. |
| **Review period** | How often a product's stock is reviewed for reordering (default 7 days, per product). |
| **Days of cover** | How many open days current stock would last at the recent sales rate. |
| **p10 / p50 / p90** | A forecast's low, middle and high values: demand should be below p10 about 10% of the time and above p90 about 10% of the time. p50 is the forecast itself. |
| **WAPE** | Weighted absolute percentage error: sum of absolute errors ÷ sum of actual demand. **Weekly WAPE** sums each product's forecast and actual per week first; it is the selection metric. |
| **Bias** | (total forecast − total actual) ÷ total actual. Negative means forecasting too little. |
| **Baseline** | A simple forecasting rule (moving average, seasonal naive, SBA) that a model must beat to be used. |
| **Horizon / lead** | How many days ahead a forecast is for. |
| **Cutoff / origin** | The last day of data a model may use; the day a forecast is made from. |
| **Association rule** | "Customers who buy A also buy B", with support, confidence and lift (see [10.6](#106-market-basket-analysis)). |
| **Order-up-to policy** | Every review, order enough to bring stock + on order + drafts up to a target: demand over the protection period plus safety stock. |
| **Protection period (P)** | Lead time + review period: the days an order has to cover. |
| **Service level** | The chance of not running out before the next order arrives (default 95%, per product). Sets z in the safety stock. |
| **Safety stock** | Extra stock for forecast error: z × σ × √P. |
| **Inventory position** | Stock on hand + on order + in draft purchase orders. |
| **Reorder point** | The level below which an order is urgent: lead-time demand + its safety stock. |
| **Stockout risk** | The share of 2,000 simulated demand paths that run out before a new order could arrive (LOW / MEDIUM / HIGH). |
| **Recommendation** | A stored suggestion for one product as of one day: REORDER, STOCKOUT_RISK or DEAD_STOCK, with its full formula breakdown. |
| **Alert** | A condition that needs attention (stockout risk, reorder now, dead stock, overdue delivery), kept until it clears. |
| **Promised vs actual arrival** | A purchase order's `expected_arrival` is the supplier's promise; the hidden `actual_arrival` is when the replay delivers it. |
| **Newsvendor** | The classic one-period ordering rule: stock up to the demand quantile Cu / (Cu + Co). |
| **Backtest** | Replaying real past demand with an ordering strategy, in memory, to see what it would have cost (section 13). |
| **Strategy** | An ordering rule plugged into the replay: FIXED_THRESHOLD, MA_ORDER_UP_TO or ML_ORDER_UP_TO. |
| **Tuning / test period** | A strategy's setting is chosen on the tuning period only, then judged once on the later test period. |
| **Walk-forward** | Retraining the model as the replay moves forward, each time on data up to that day only. |
| **Total inventory cost** | Holding cost + lost margin (lost units × (price − cost)) + ordering cost (orders × the fixed cost per order). |
| **Achieved service level** | In a backtest, the share of review cycles with demand that had no stockout. |
| **Mode** | SIMULATION (the dataset, replayed by the clock) or LIVE (a real business's own data, with the real date). See section 14. |
| **Live setup** | The part of LIVE mode before Go live: data is being imported and checked; no recommendations yet. |
| **Business context** | The mode, currency, time zone and closed-day rules in force for a request or job (`core/business.py`). |
| **Demand source** | Where demand history is read from: `historical_sales` in simulation, `sales` when live (`services/demand_source.py`). |
| **Nightly refresh** | Live mode's daily job after 2 AM: closing stock, trading calendar, then forecasts and recommendations. |

---

## 5. Architecture

### Big picture

```
 Browser (React, Vite on :5173)
   |  HTTP /api/...  (Vite dev server proxies /api -> :8010)
   v
 FastAPI (uvicorn on :8010)
   api/routes  ->  services  ->  models (SQLAlchemy)  ->  PostgreSQL 16 (Docker, :5433)
                     |   \
                     |    simulation/ (replay engine)    ml/ (market basket, forecasting, SHAP)
                     v
                   jobs/ (APScheduler thread pool: clock advances, resets, basket runs, forecasts)

 Offline CLI (run by hand):  app.data.prepare (xlsx -> Parquet)  ->  app.data.seed (Parquet -> DB)
```

### Stack

| Layer | Technology |
|---|---|
| Database | PostgreSQL 16 in Docker (`docker-compose.yml`; host port **5433**; also creates `stockwise_test`) |
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0 (sync, psycopg 3), Alembic, PyJWT, bcrypt, APScheduler 3 |
| Data and ML | pandas, NumPy, pyarrow (Parquet), openpyxl (xlsx), mlxtend (FP-Growth), LightGBM, SHAP, holidays, joblib |
| Frontend | React 19, Vite 7, Tailwind CSS, React Router, TanStack Query, Axios, Recharts |
| Tests | Pytest against real PostgreSQL |

Ports are non-default (5433, 8010) to avoid clashes with other local projects.

### Repository layout

```
Stockwise/
  ASSUMPTIONS.md        every data assumption, figure and threshold
  CLAUDE.md             project rules + progress log
  README.md             setup and run commands
  docs/PROJECT_GUIDE.md this guide
  docs/RUNNING.md       everyday run commands
  docker-compose.yml    PostgreSQL
  docker/postgres/init/ creates the stockwise_test database on first start
  data/
    raw/                online_retail_II.xlsx (gitignored)
    processed/          Parquet files + cleaning_report.json (gitignored)
  backend/
    alembic/versions/   migrations 0001-0009
    artifacts/          saved models, evaluation and backtest reports (gitignored)
    app/
      main.py           FastAPI app, CORS, error handlers, lifespan (job recovery + scheduler)
      core/             config, db sessions, errors, security (JWT, bcrypt), business.py (the business context)
      api/              router.py, deps.py (auth and role dependencies), routes/*.py
      models/           SQLAlchemy tables
      schemas/          Pydantic request/response models
      services/         ALL business logic (incl. workspace_service, live_service, business_service, demand_source,
                        onboarding_service, readiness_service)
      simulation/       engine.py (pure replay), db_runner.py (DB load/save), whatif.py,
                        backtest.py (pure strategy backtests), backtest_report.py (offline CLI)
      jobs/             registry, runner (APScheduler), job types
      ml/               basket.py; forecasting: calendar, features, forecast, explain, evaluate (CLI), forecast_data (DB loading);
                        walk_forward.py (retraining during backtests)
      data/             offline pipeline: loading, cleaning, aggregate, categories, synthetic, prepare, seed;
                        onboarding/ (pure file reading, column matching, numbers, dates, wide reshaping, templates)
    tests/              Pytest suite
  frontend/
    src/
      main.jsx, App.jsx routing
      pages/            one file per page (+ pages/analytics/ tabs)
      components/       shared UI (+ components/charts/, components/backtest/, components/workspace/, components/onboarding/)
      hooks/            TanStack Query hooks per area
      lib/              api.js (Axios), nav.js, roles.js, format.js, charts.js, queryClient.js
```

### The layering rule (backend)

```
route handler  ->  service  ->  models / SQL
  (thin)           (logic)
```

- **Routes** (`api/routes/`) only do four things: declare the URL, check the role, parse input into a Pydantic schema, and call one service function. They contain no business logic.
- **Services** (`services/`) hold every rule: validation beyond types, permissions on data, transactions and commits.
- **Models** (`models/`) are tables only.
- **Schemas** (`schemas/`): every endpoint has one, for input and output. The frontend relies on these shapes.

---

## 6. Data: the dataset, the pipeline and the seed

The exact numbers are in [`ASSUMPTIONS.md`](../ASSUMPTIONS.md). This section explains the flow.

### 6.1 The dataset

- UCI Online Retail II: two Excel sheets, 1,067,371 raw rows, 2009-12-01 to 2011-12-09, in GBP.
- Columns: `Invoice, StockCode, Description, Quantity, InvoiceDate, Price, Customer ID, Country`.
- Most customers are wholesalers, so quantities can be large.
- Timestamps have no time zone; StockWise stores them as UTC.

### 6.2 `python -m app.data.prepare` (offline, about 20 s once cached)

Code: `backend/app/data/`.

1. **Load** (`loading.py`): reading the xlsx takes about 2 minutes, so it is done once and cached as `online_retail_raw.parquet`. `--refresh` re-reads it. Column names are normalised (`stock_code`, `invoice_date`, …).
2. **Clean** (`cleaning.py`): each rule is a pure function that returns a boolean mask over the DataFrame. They run in a fixed order, and each removed row is counted under the *first* rule that removes it, so the counts add up.

   | # | Rule | Removes |
   |---|---|---|
   | 1 | `overlapping_sheets` | The two sheets overlap in early Dec 2010; the duplicate copy is dropped |
   | 2 | `missing_fields` | Lines without invoice, code, quantity, date or price |
   | 3 | `cancelled_invoices` | Invoice starts with "C" |
   | 4 | `non_product_codes` | Postage, fees, bank charges, discounts, samples, vouchers… (code not `^\d{5}[A-Z]{0,2}$`, or a fee-like description) |
   | 5 | `non_positive_quantity` | Quantity ≤ 0 |
   | 6 | `invalid_price` | Price below £0.01 |
   | 7 | `duplicate_lines` | Exact duplicates |
   | 8 | `cancelled_originals` | The original order that a later cancellation cancelled (same customer, code and quantity) |

   - **Outliers are capped, not removed.** A line above `max(20 × the product's 95th-percentile line quantity, 500)` is capped to that value. The original is kept in `historical_sales.original_quantity`, and `was_capped` is set.
   - **One description per stock code:** the most frequent normalised description wins.
3. **Aggregate** (`aggregate.py`):
   - `products.parquet` holds one row per product. The list price is the median line price.
   - `daily_sales.parquet` holds units per product per day, zero-filled from each product's first sale, with a `store_open` flag.
4. **Forecast products:** the top 100 by units sold **before 2011-01-01** (`FORECAST_SELECTION_CUTOFF` in `data/config.py`), so the selection uses no future information.
5. **Report:** `cleaning_report.json` records the rows and units removed per rule, the excluded codes and the capped lines. The app shows it in Settings.

All constants are in `backend/app/data/config.py`.

The cleaning rules are reused by the CSV sales import (`first_failing_rule()`), so imported files are cleaned the same way.

### 6.3 `python -m app.data.seed` (about 45 s)

Code: `backend/app/data/seed.py`. It refuses to run on a non-empty database unless given `--reset`, and it never touches users. The steps:

1. **Categories** (`categories.py`): 12 keyword rules on the description, where the first match wins (Christmas, Bags, Candles & Lighting, …), and "Other" otherwise.
2. **Suppliers** (`synthetic.py`, seed 42): 5 fictional suppliers. Each category is bought from one supplier. The mean lead time is 2–10 days, and the spread is the mean × 0.10–0.30.
3. **Products:** 4,697. `unit_cost = unit_price × the category's cost factor`, where the factor is drawn between 0.55 and 0.70 and `is_synthetic_cost` is set.
4. **Historical sales:** 996,898 rows, bulk-loaded with PostgreSQL `COPY` for speed.
5. **Open days:** `store_days` is rebuilt from the history (`calendar_service.rebuild_store_days`).
6. **Settings:** `app_settings`, with a holding cost rate of 20% per year (synthetic).
7. **Demo users:** `owner@`, `manager@` and `staff@stockwise.example.com`, password `demo12345`.
8. **Import report:** a row in `data_import_runs` (JSONB).
9. **Clock:** starts a timeline at `--start-date` (default `SIM_START_DATE`).

Synthetic values are reproducible: the same seed gives the same suppliers, costs and lead times every time.

---

## 7. Database

Migrations are in `backend/alembic/versions/`:

| Migration | Adds |
|---|---|
| `0001` initial schema | users, categories, suppliers, products, stock_movements, simulation_state |
| `0002` sales history and settings | historical_sales, sales, app_settings, data_import_runs; products.is_forecast_product; simulation_state.start_date and is_running |
| `0003` replay, jobs, purchase orders | job_runs, lost_sales, purchase_orders, purchase_order_items, purchase_order_events; the `manual_sale_invoice_seq` sequence |
| `0004` analytics and basket | store_days (backfilled), daily_stock, association_rules; simulation_state.timeline_id |
| `0005` forecasting | model_runs, forecasts, product_forecast_stats, forecast_explanations; job_runs.parent_job_id |
| `0006` decisions and alerts | recommendations, alerts; purchase_orders.actual_arrival (backfilled from expected_arrival) |
| `0007` backtesting | backtest_runs, backtest_results, backtest_forecasts; app_settings.ordering_cost and ordering_cost_is_synthetic |
| `0008` live mode | simulation_state.mode (SIMULATION / LIVE), setup_complete, live_since; app_settings.currency, timezone, closed_weekdays, holiday_country (live only) |
| `0009` onboarding uploads | onboarding_uploads |

### Conventions

- **Money** is `NUMERIC(12,2)`, in GBP in simulation and in the business's currency in live mode. It is never a float.
- **Enums** are stored as `VARCHAR` plus a `CHECK` constraint, not native PostgreSQL enums, so adding a value is a simple migration.
- **Invariants are also enforced in the database**, not only in code. For example: `current_stock >= 0`, `quantity > 0`, `sim_date >= start_date`, and single-row tables (`id = 1`).
- **Times** are `timestamptz`, stored as UTC. Business times (`sold_at`, `occurred_at`) are *simulated* times in simulation and real business times when live; `created_at` and `updated_at` are wall-clock times. Business days are cut at midnight UTC in simulation and at midnight in the business's time zone when live.

### Tables

**Reference data and users**

| Table | Purpose and key columns |
|---|---|
| `users` | name, unique email, bcrypt `password_hash`, `role` (OWNER / INVENTORY_MANAGER / SALES_STAFF), `is_active` |
| `categories` | unique name |
| `suppliers` | name, contact fields, `avg_lead_time_days`, `lead_time_std_days`, `is_synthetic` |
| `products` | unique `sku`, name, category, supplier, `unit_price` (list price), `unit_cost` (synthetic), `current_stock` (≥ 0, **written only by the inventory service**), `service_level` (0.95), `review_period_days` (7), `is_active`, `is_synthetic_cost`, `is_forecast_product` |
| `app_settings` | single row: `holding_cost_rate` (0.20), `holding_cost_is_synthetic`, `ordering_cost` (20.00 per product order, backtests), `ordering_cost_is_synthetic`; live only: `currency` (INR), `timezone` (Asia/Kolkata), `closed_weekdays` (0 = Monday … 6 = Sunday), `holiday_country` (IN) |

**The clock**

| Table | Purpose and key columns |
|---|---|
| `simulation_state` | single row: `sim_date` (today in simulation), `start_date`, `is_running` (the clock lock), `timeline_id`, `mode` (SIMULATION / LIVE), `setup_complete`, `live_since` |
| `store_days` | `day` → `is_open`. A missing day counts as open |

**Sales and stock**

| Table | Purpose and key columns |
|---|---|
| `historical_sales` | the cleaned dataset: product, invoice, `sold_at`, quantity, unit_price, customer, country, `was_capped`, `original_quantity`. Input only |
| `sales` | what the business sold: product, quantity, unit_price, invoice, `sold_at`, `source` (IMPORTED / SIMULATED / MANUAL), user |
| `lost_sales` | unfilled demand: product, `occurred_on`, `demand_at`, quantity, unit_price, invoice, `lost_revenue` |
| `stock_movements` | the ledger: product, `change` (≠ 0), `reason` (SALE / DELIVERY / ADJUSTMENT / INITIAL), `reference_id` (invoice or PO number), user, note, `balance_after` (≥ 0), `occurred_at` |
| `daily_stock` | (day, product) → `closing_stock`: one snapshot per completed day of the timeline |

**Purchasing**

| Table | Purpose and key columns |
|---|---|
| `purchase_orders` | supplier, `status`, notes, created_by, approved_by/at, ordered_at, `lead_time_days` (promised), `expected_arrival` (the supplier's promise), `actual_arrival` (hidden; when the replay delivers), delivered_at, cancelled_at |
| `purchase_order_items` | PO, product (unique per PO), quantity > 0, unit_cost |
| `purchase_order_events` | the status timeline: from_status → to_status, user, simulated `occurred_at`, note |

**Jobs and results**

| Table | Purpose and key columns |
|---|---|
| `job_runs` | `type`, `status` (PENDING / RUNNING / SUCCEEDED / FAILED), `progress`/`total`/`message`, `params`, `result` and `error` (JSONB/text), created_by, `parent_job_id` (set on chained follow-up jobs), timestamps |
| `association_rules` | job_id, `computed_for` (the date the rules describe), `antecedent_ids`/`consequent_ids` (integer arrays), size, support, confidence, lift, leverage, conviction |
| `data_import_runs` | kind, source file, JSONB report (the seed's cleaning summary) |

**Forecasting**

| Table | Purpose and key columns |
|---|---|
| `model_runs` | `kind` (TRAINING / EVALUATION), `model_type`, `trained_until` (the cutoff), `params` and `metrics` (JSONB: validation per group and model, selection reasons, quantiles; or the whole evaluation report), `artifact_path`, job_id, `timeline_id` |
| `forecasts` | product, model_run, `forecast_date` (made on), `target_date`, `model_name`, `p10`/`p50`/`p90` (CHECK 0 ≤ p10 ≤ p50 ≤ p90), `is_closed` |
| `product_forecast_stats` | (model_run, product) → `product_group`, `model_name`, `daily_error_std` (for safety stock), validation wape/mae/bias, n_obs |
| `forecast_explanations` | (model_run, product, forecast_date, horizon) → `model_name`, `explanation` (JSONB drivers and summary) |

**Decisions**

| Table | Purpose and key columns |
|---|---|
| `recommendations` | `timeline_id`, `created_for_date`, product, supplier, `type` (REORDER / STOCKOUT_RISK / DEAD_STOCK), `status` (OPEN / ACCEPTED / DISMISSED), `priority` (sort key), `value` (GBP), `details` (JSONB: the full breakdown), `explanation`, job_id, purchase_order_id (when accepted), decided_by/at |
| `alerts` | `timeline_id`, `key` (stable, e.g. `STOCKOUT_RISK:product:12`), `type`, `severity` (CRITICAL / WARNING / INFO), product / supplier / purchase_order, message, `details` (JSONB), `is_read` (shared by the team), `created_for_date`, `last_seen_on`, `resolved_on` (null while active) |

**Backtesting** (independent of the timeline: a reset keeps them)

| Table | Purpose and key columns |
|---|---|
| `backtest_runs` | job_id, created_by, `tuning_start/end`, `test_start/end`, product_count, `config` (JSONB: products, costs, seed, grids, retrain interval), `tuning` (per strategy: chosen setting, `at_grid_edge`, the whole grid with totals), `summary` (per strategy: test totals and notes), `summary_text`, `details` (forecast cache use, timing), finished_at. Status comes from the job |
| `backtest_results` | (run, `strategy`, product), unique → the test-period metrics (units, fill rate, stockout days, money in NUMERIC(12,2), orders, achieved service level) and the daily `stock_series`, `lost_series`, `ordered_series` (integer arrays) |
| `backtest_forecasts` | the walk-forward forecast cache: (`cache_key`, `forecast_day`) unique → `model_cutoff`, `payload` (JSONB: p50 for the next 30 days and the daily error std per product) |

**Onboarding** (live mode)

| Table | Purpose and key columns |
|---|---|
| `onboarding_uploads` | a confirmed sales history file waiting for its import job: `kind`, `filename`, `content` (the file, set to NULL once the job ends), `options` (JSONB: mapping, layout, date format, unknown-SKU choice), `status` (PENDING / IMPORTED / FAILED), `report` (JSONB: the import result or the error), job_id, created_by, created_at, finished_at |

### Relationships

```
categories 1--* products *--1 suppliers 1--* purchase_orders 1--* purchase_order_items *--1 products
                    |                                  \--* purchase_order_events
                    |--* stock_movements  (ledger)
                    |--* sales            (what we sold)
                    |--* lost_sales       (what we couldn't sell)
                    |--* historical_sales (dataset demand)
                    \--* daily_stock      (closing stock per day)
users --- creates/approves POs, records sales, makes adjustments, starts jobs
job_runs 1--* association_rules
job_runs 1--* job_runs (parent -> chained follow-up)
model_runs 1--* forecasts, product_forecast_stats, forecast_explanations   (ON DELETE CASCADE)
products 1--* recommendations *--0..1 purchase_orders   (an accepted reorder points at its draft)
products / suppliers / purchase_orders 1--* alerts
backtest_runs 1--* backtest_results *--1 products   (ON DELETE CASCADE)
```

---

## 8. Backend foundations

### 8.1 Configuration (`core/config.py`)

- Uses pydantic-settings, which reads environment variables and `backend/.env`.
- `settings` is a cached singleton.
- All variables are listed in [section 18](#18-running-configuring-and-operating).

### 8.2 Database sessions (`core/db.py`)

- `get_db()` gives **one session per request** and closes it afterwards. Anything uncommitted is rolled back.
- **Services commit, not routes.**
- Sessions use `expire_on_commit=False`, so objects stay readable after a commit.

### 8.3 One error format (`core/errors.py`)

Every error, whatever its cause, returns the same shape:

```json
{"error": {"code": "insufficient_stock", "message": "Not enough stock: 3 available, tried to remove 5.", "details": {...}}}
```

- Services raise typed errors:
  - `BadRequestError` (400)
  - `AuthenticationError` (401)
  - `PermissionDeniedError` (403)
  - `NotFoundError` (404)
  - `ConflictError` (409), including `InsufficientStockError`
- These handlers convert to the same shape: Pydantic validation errors (422), HTTP errors, database integrity errors (409) and unhandled exceptions (500).
- The frontend's `errorMessage()` reads `error.message` from any failed request.
- Common codes: `clock_busy`, `insufficient_stock`, `invalid_transition`, `not_editable`, `start_date_out_of_range`, `end_of_data`, `invalid_sort`, `invalid_date_range`, `last_owner`, `email_taken`, `sku_taken`.

### 8.4 Security (`core/security.py`, `api/deps.py`, `services/auth_service.py`)

- **Passwords:** hashed with `bcrypt` (12 rounds; 4 in tests). When the email is unknown, login still runs a dummy hash check, so response time doesn't reveal which emails exist.
- **Tokens:** a JWT (HS256) with `sub` = user id, the role, and `exp`. It lasts 8 hours (`JWT_EXPIRE_MINUTES`). This is the one place wall-clock time is used on purpose.
- **Checks on every request:** the token must be valid and the user must still exist and be active. A deactivated user is rejected immediately, even with an unexpired token.
- **Role dependencies:** `get_current_user`, `require_roles(...)`, `require_manager` (OWNER or INVENTORY_MANAGER) and `require_owner`.
- **First user:** `POST /auth/register` with no users makes the caller OWNER without logging in. After that, only an OWNER may register users. A PostgreSQL advisory lock serialises registrations, so two simultaneous "first" registrations can't both become OWNER.
- **Last owner:** the last active OWNER can't be demoted or deactivated (`last_owner`).

### 8.5 Startup (`main.py`)

1. `register_all()` imports every job type.
2. The lifespan does two things:
   - It **recovers interrupted jobs**: any PENDING or RUNNING job from a previous server can never finish, so it is marked FAILED and the clock lock is released.
   - It **starts the APScheduler** thread pool.
3. CORS is enabled for the Vite origins, the error handlers are registered, and every route is mounted under `/api`.

---

## 9. Backend subsystems

### 9.1 Inventory: the single stock writer (`services/inventory_service.py`)

**Rule:** `apply_stock_changes(db, [StockChange, ...])` is the **only** code that changes `products.current_stock`. Manual adjustments, sales, CSV imports, deliveries, the replay and starting stock all go through it.

What it guarantees:

1. **Validation:** a zero change is rejected, and an ADJUSTMENT needs a note.
2. **Locking:** it runs `SELECT … FOR UPDATE` on every affected product, **in id order**. The order stops two callers from deadlocking. `populate_existing` re-reads rows even if the session holds a stale copy.
3. **All or nothing:** if any change would make stock negative, the whole batch fails with `InsufficientStockError` (409) and nothing is written.
4. **Ledger:** it writes one `StockMovement` per change, with `balance_after`.
5. **Time:** `occurred_at` defaults to the clock's simulated "now".
6. **No commit:** it flushes but does not commit, so the caller commits its whole operation atomically (for example, a sale's rows *and* its stock changes).

- **Wrapper:** `apply_stock_change(...)` does the same for one change.
- **The one exception:** `reset_stock_ledger()` deletes all movements and sets stock to 0. It is called only when a new timeline starts. Stock is then rebuilt with INITIAL movements through the normal function, so the ledger stays complete.

The database `CHECK (current_stock >= 0)` is a second safety net.

### 9.2 The clock (`services/clock_service.py`)

Reading the clock:

| Function | Returns |
|---|---|
| `get_today(db)` | `simulation_state.sim_date`, or `SIM_START_DATE` if no row exists yet; in LIVE mode the real date in the business's time zone (raises if the business context was not loaded) |
| `get_now(db)` | the simulated date combined with the real time of day (the time part only keeps events in order within a day); in LIVE mode the real time in the business's zone |
| `day_start(d)` | midnight of a day: UTC in simulation, the business's zone when live |
| `local_date(t)` | the business day a stored timestamp falls on |
| `wall_now(zone)` | the only wall-clock read for business time (LIVE only); tests replace it to freeze time |
| `is_live(db)`, `require_simulation(db)` | the mode; 409 `live_mode` for simulation-only actions |
| `visible_until(db)` | the end of today, exclusive: the upper bound for anything shown |

The lock:

| Function | Does |
|---|---|
| `try_claim_lock(db)` | one atomic `UPDATE … SET is_running = true WHERE NOT is_running`. Two requests can never both win |
| `release_lock(db)` | clears `is_running` |
| `require_clock_idle(db)` | refuses writes that depend on "today" while the clock is moving (409 `clock_busy`). Used by manual sales, imports and purchase order actions |

`clock_service` only reads the clock and owns the lock. **Moving** the clock is in `simulation_service`, which keeps the imports free of cycles.

### 9.3 Timeline reset and daily replay

#### Starting a timeline (`simulation_service.reset_timeline(db, D)`)

1. Validates D. It must lie between the first data day + 90 days (so a full stock window exists) and the last data day.
2. Deletes basket rules, daily stock snapshots, lost sales, purchase orders (items and events cascade) and sales, then calls `reset_stock_ledger()`.
3. Copies `historical_sales` **strictly before D** into `sales` as IMPORTED.
4. Sets starting stock per active product to `ceil(14 × units sold in the 90 days before D / 90)`, recorded as INITIAL movements. Products with no recent sales start at 0.
5. Sets `sim_date = start_date = D`, increments `timeline_id`, **replays day D**, then commits.

Users, products, suppliers, settings and job history are kept.

#### The replay engine (`simulation/engine.py`, pure)

`simulate_day(day, stock, arrivals, demand_lines, policy)` uses no database, clock or randomness. That makes it easy to test, and lets Phase 6 backtesting reuse exactly the same rules.

```
start:   level = copy of stock
step 1:  for each arrival            -> level[product] += quantity      (deliveries come before opening)
step 2:  for each demand line, in time order:
           sold = min(level[product], line.quantity)
           level[product] -= sold                -> FulfilledSale(sold)
           if sold < line.quantity               -> LostDemand(line.quantity - sold)
step 3:  policy(DayState(day, end stock, fulfilled, lost))  -> OrderRequests   (NoOpPolicy for the live clock)
return:  DayResult(received, fulfilled, lost, end_stock, order_requests)
```

Worked example: a product starts with 5 units and 10 arrive.

| Demand line | Stock before | Sold | Lost | Stock after |
|---|---:|---:|---:|---:|
| 09:15, 8 units | 15 | 8 | 0 | 7 |
| 11:40, 12 units | 7 | 7 | 5 | 0 |
| 14:05, 3 units | 0 | 0 | 3 | 0 |

The **ordering policy hook** is where Phase 6 will plug in strategies: fixed threshold, moving-average order-up-to, and ML order-up-to. The live clock places no orders by itself; people raise purchase orders.

#### The database runner (`simulation/db_runner.py`)

`replay_day(db, day)` does the following:

1. **Snapshots** the previous day's closing stock into `daily_stock`, if that day is part of the timeline.
2. Loads the day's **demand** from `historical_sales`, for active products only. Inactive products aren't on sale, so their demand is neither sold nor lost.
3. Loads **arrivals**: ORDERED purchase orders whose **actual** arrival (`coalesce(actual_arrival, expected_arrival)`) is on or before the day, locked. Since Phase 5 that can be later or earlier than the supplier's promise.
4. Reads the current stock, locked, and calls `simulate_day`.
5. Saves everything:
   - one `apply_stock_changes` call (DELIVERY movements at midnight, then SALE movements at each line's time)
   - SIMULATED `sales` rows and `lost_sales` rows
   - the purchase orders set to DELIVERED, with an event each
6. Sets `sim_date = day` and flushes. The caller commits.

#### Advancing (`simulation_service.advance_days(db, n, progress)`)

- Replays the next n days and **commits after each day**. If something fails on day 5 of 7, the clock stays on day 4, which is consistent.
- Stops early at the last data day (`stopped_at_end_of_data`).
- Returns totals: units sold, lost and received, purchase orders delivered, and lost revenue.
- Through the API, an advance can only be 1, 7 or 30 days.

### 9.4 Background jobs (`jobs/`, `services/job_service.py`)

Heavy work runs outside the request.

```
POST /simulation/advance
  -> simulation_service.request_advance()   validates (days in 1/7/30, clock started, not at end of data)
  -> job_service.enqueue("simulation.advance", {"days": 7})
       - clock job types: try_claim_lock() in the SAME transaction as inserting the job row
         (lock taken -> 409 clock_busy immediately)
       - insert job_runs (PENDING), commit
       - runner.submit(id)  -> APScheduler thread pool   (tests: run inline)
  <- 202 Accepted + the job

runner.run_job(id): PENDING -> RUNNING -> handler(ctx) -> SUCCEEDED (result) / FAILED (error)
                    finally: release the clock lock if the type uses it,
                             unless the handler chained a follow-up job (the lock passes to it)
frontend polls GET /simulation/clock (every second while is_running) and GET /jobs/{id}
```

- **Registering a job type** (`jobs/registry.py`): decorate a handler with `@register_job_type("name", uses_clock_lock=True/False)`, then import its module in `jobs/__init__.register_all()`. The handler receives a `JobContext` (`db`, `params`, `progress(done, total, message)`, `chain(type, params)`) and returns a JSON-serialisable dict, which is stored as `result`.
- **Progress** is written in a separate short transaction, so pollers see it immediately.
- **Current job types:**

  | Type | Clock lock | Does |
  |---|---|---|
  | `simulation.set_start_date` | yes | `reset_timeline` |
  | `simulation.advance` | yes | `advance_days` |
  | `analytics.market_basket` | yes | `basket_service.run` |
  | `forecast.generate` | yes | `forecast_service.generate` (chained after every advance and reset; retrains if due) |
  | `forecast.train` | yes | `forecast_service.generate(force_train=True)` |
  | `decisions.generate` | yes | `decision_service.generate` (chained after the forecasts; also `POST /recommendations/refresh`) |
  | `backtest.run` | **no** | `backtest_service.run` (reads only the dataset and settings, so the clock can keep moving; one backtest at a time) |
  | `live.nightly` | yes | `live_service.nightly` (LIVE only: closing stock, calendar, forecast products; chains forecasts or decisions). Queued by the scheduler tick and by Go live |
  | `workspace.reload_dataset` | yes | `workspace_service.reload_dataset` (after a full reset: the seed, then forecasts) |

- **Chaining:** `ctx.chain(type, params)` queues one follow-up job that inherits the clock lock (see [11.10](#1110-when-forecasts-are-made-jobs)). The full chain after a clock job is `simulation.*` → `forecast.generate` → `decisions.generate` (straight to decisions when there are no forecast products). `GET /simulation/clock` returns the whole chain as `followup_jobs` and its last job as `followup_job`; the frontend waits for the lock to be released before refreshing.

- **Recovery:** on startup, unfinished jobs are marked FAILED ("Interrupted…") and the lock is released.
- **Running without a server:** `simulation_service.set_start_date()` and `advance()` run synchronously for the CLI and the tests, using a `holding_clock` context manager for the lock.

### 9.5 Sales (`services/sale_service.py`, `services/sales_import_service.py`)

- **Listing** (`GET /sales`, any role):
  - Filters: date range, product and source, with pagination.
  - Totals in GBP: lines, units and revenue.
  - Always bounded by `visible_until` (never after today).
- **Manual sale** (`POST /sales`, any role):
  - Takes several lines and uses each product's list price at the simulated "now".
  - Invoice numbers come from a database sequence: `MAN-000001`, `MAN-000002`, …
  - It is all or nothing. If any product is short, nothing is saved (409). The same applies to an inactive product or a duplicate product line.
- **CSV import** (managers), in two steps:
  1. `POST /sales/import/preview` (multipart upload) checks the file and **writes nothing**.
  2. `POST /sales/import/confirm` re-checks with products locked, then imports the valid rows in one transaction: IMPORTED sales and SALE movements.
  - Rows are checked in this order:
    1. The dataset cleaning rules.
    2. The product exists and is active.
    3. The date is between the start date and today.
    4. Enough stock remains, taking rows in time order.
  - Each skipped row comes with a reason.
  - Limits: 2 MB and 5,000 rows.

### 9.6 Purchase orders (`services/purchase_order_service.py`)

State machine:

```
DRAFT --approve (OWNER)--> APPROVED --mark ordered--> ORDERED --mark delivered / arrival day--> DELIVERED
  \                           \                          \
   \------------------------- cancel (any non-final status) ---------------------------------> CANCELLED
```

- **Creating** (managers): makes a DRAFT. Every item must be an active product **from the order's supplier**, with no duplicate products. The unit cost defaults to the product's synthetic cost.
- **Editing:** DRAFT only (`not_editable` otherwise).
- **Approving:** OWNER only.
- **Marking ordered:**
  - The supplier **promises** `expected_arrival = today + ⌈average lead time⌉` (`promised_lead_time`), stored with `lead_time_days`.
  - Draws the real lead time as `max(1, round(Normal(supplier mean, supplier std)))`, seeded with `[SYNTHETIC_SEED, po_id]`, so the same order always gets the same lead time. It sets the hidden `actual_arrival = today + drawn lead time`, which the API does not return.
  - So a delivery can be late against the promise (an OVERDUE_DELIVERY alert, [12.5](#125-recommendations-and-alerts)) or early. Before Phase 5 the drawn time was the promise.
- **Delivering:** happens automatically in the replay on the actual arrival day. A manager can also "Mark delivered" early, which adds the stock at the simulated now.
- **Every transition:**
  - Checks that the clock is idle.
  - Locks the order.
  - Is validated against `TRANSITIONS` (otherwise 409 `invalid_transition`, with the allowed targets).
  - Writes a `purchase_order_events` row, which forms the timeline on the detail page.
- **Allowed actions:** each response includes `allowed_actions`, so the UI shows only the valid buttons.
- **On order:** `on_order` = quantities on APPROVED + ORDERED orders. It appears on product list and detail.
- **Drafts from recommendations:** `add_draft(db, data, user, note)` validates and adds a DRAFT without committing; `create_purchase_order` and the recommendation service ([12.5](#125-recommendations-and-alerts)) both use it.

### 9.7 Products, suppliers, categories, users

- **Products** (`product_service.py`):
  - The list has search (SKU or name), category, supplier, status (active / inactive / all), forecast flag, sort (`name`, `sku`, `current_stock`, `unit_price`, `unit_cost`, `created_at`, `updated_at`; prefix `-` for descending) and pagination.
  - Creating a product with `initial_stock` records an INITIAL movement.
  - Schemas forbid unknown fields, so `current_stock` can't be set directly. Use an adjustment, which needs a reason.
  - Products are deactivated, not deleted.
- **Suppliers:** full create, read, update and delete for managers. Deleting a supplier returns 409 while products still use it.
- **Users:** OWNER only. Changing a role or deactivating a user is protected by the last-owner rule.

---

## 10. Analytics and market basket analysis

### 10.1 Rules every analytics query follows

1. **Cutoff:** data up to the end of simulated today only. A `date_to` after today is clamped to today.
2. **Sources:** `sales` (what the business actually sold) plus `lost_sales`. **Never `historical_sales`**, except basket analysis, which deliberately uses customer demand (see 10.6), and forecasting (see section 11).
3. **Open days:** per-day averages divide by **open days only** (from `store_days`), so Saturdays and holidays don't drag averages down. Charts show closed days as gaps.
4. **Filters:** every endpoint accepts `date_from`, `date_to`, `category_id` and `product_id`. The default period is the **last 90 days**.
5. **Speed:** aggregates are computed in SQL (raw SQL through `text()` in `services/analytics_service.py`). They take well under 1.5 s on the full data, so they run inside the request. Basket analysis is heavy, so it is a job.
6. **Labels:** anything that depends on synthetic costs is flagged (`costs_are_synthetic`, `holding_cost_is_synthetic`) and gets a **Synthetic** badge in the UI. Lost revenue gets an **Estimate** badge.

### 10.2 Sales analytics (`GET /analytics/sales`, any role)

- **Totals:** lines, units, revenue, invoices and revenue per open day.
- **Growth:** versus the **previous period of equal length**. For example, the last 28 days are compared with the 28 days before them.
- **Series:** by day, week or month (`granularity`). Each point carries its number of open days.
- **Top products and categories:** the top 10 by revenue, each with its share of the total.

### 10.3 Financial analytics (`GET /analytics/financial`, managers)

| Metric | Formula |
|---|---|
| Revenue | Σ quantity × unit_price (sales in the period) |
| COGS | Σ quantity × the product's **current** synthetic unit_cost |
| Gross profit / margin | revenue − COGS; gross profit / revenue |
| Inventory value | Σ stock × unit_cost: live stock if the period ends today, otherwise from `daily_stock` |
| Holding cost (period) | Σ over days (inventory value that day) × rate / 365 |
| Holding cost (annual estimate) | today's inventory value × rate (20%) |
| Slow-moving capital | inventory value of products currently DEAD or OVERSTOCKED |
| Lost revenue | Σ lost quantity × unit price (estimate) |

Example: £10,000 of stock held for 30 days at a 20% annual rate costs `10,000 × 0.20 × 30 / 365 ≈ £164`.

### 10.4 Inventory health (`GET /analytics/inventory-health`, managers)

This is computed **as of today** for every active product.

- The inputs are gathered in one SQL query in `analytics_service`.
- The formulas and thresholds are pure functions in `services/inventory_health.py`, tested separately.

| Measure | Definition | Intuition |
|---|---|---|
| Average daily sales | units sold in the last **28 open days** / 28 (or fewer, early in a timeline) | the current sales rate |
| Days of cover | current stock / average daily sales | "how long until we run out" |
| Sell-through | sold / (sold + stock), over those 28 days | what share of available goods sold |
| Turnover ratio | units sold in the last 90 days / average stock, annualised | how many times a year stock is replaced |
| Stockout days | open days in the last 28 that ended with zero stock | how often we were empty |

Classification (the first match wins):

1. **DEAD:** no demand at all (sold + lost) in the last **90 open days**.
2. **LOW:** out of stock, or days of cover below *the supplier's mean lead time + the product's review period*. In other words, stock runs out before a new order could arrive.
3. **OVERSTOCKED:** stock but no recent sales, or more than **90** days of cover.
4. **HEALTHY:** everything else.

Example:
- A product has 60 units in stock and sold 84 units in the last 28 open days, so 3 a day.
- Days of cover = 20.
- The supplier's lead time is 9 days and the review period 7, so the horizon is 16 days.
- 20 ≥ 16 and 20 ≤ 90, so the product is **HEALTHY**. With 40 units, cover would be 13.3 days, which is below 16, so it would be **LOW**.

Why the "LOW" bucket is large early in a timeline: starting stock is only 14 days of cover, and lead times plus review periods often exceed that. That is the point: it tells you to reorder.

### 10.5 Seasonality (`GET /analytics/seasonality`, any role)

- By default this covers **all history up to today**, including the imported past.
- **Heatmap:** weekday × month, showing revenue per **open** day. Saturdays are empty, because the shop is closed.
- **Monthly trend** by year (up to 3 lines), with September–November shaded.
- **Pre-Christmas peak:** the share of the year's revenue earned in September–November (about 36% in 2010), plus the peak month.

### 10.6 Market basket analysis

**Question:** which products are bought together? This can drive bundles, shelf placement and "frequently bought with" suggestions.

**Data** (`ml/basket.py`):
- A basket is one invoice from `historical_sales`, within the **365 days up to today**.
- `historical_sales` is used on purpose: it is customer *demand*, not limited by our stock. If we were out of B, customers still *wanted* A and B together.
- Nothing after today is read.
- To keep the run fast, only products appearing in at least **30 invoices** are mined. Support is still measured against *all* invoices in the window.

**Algorithm:** FP-Growth from `mlxtend`. It finds frequent itemsets without generating every combination, then turns them into rules A → B.

**The three numbers.** Suppose there are 1,000 invoices: A appears in 50, B in 40, and A and B together in 20.

| Measure | Formula | Example | Meaning |
|---|---|---|---|
| Support | P(A and B) | 20/1000 = **0.02** | how common the pair is |
| Confidence | P(B given A) | 20/50 = **0.40** | of A-buyers, 40% also buy B |
| Lift | confidence / P(B) | 0.40 / 0.04 = **10** | 10× more likely than chance; > 1 means a real association |

Leverage and conviction are stored too.

**Defaults:** support ≥ 0.01, confidence ≥ 0.2, lift ≥ 1.2, at most 3 items per rule, and at most 2,000 rules kept (highest lift first). All of these can be changed per run, within validated limits.

**Lifecycle** (`services/basket_service.py`, job `analytics.market_basket`):
- **Runs only on demand.** The trigger is "Run now" on the Basket tab or in Settings.
- **Holds the clock lock** during the run (about 14 s on the real data), so today can't change mid-run.
- **Stores** the rules with the job id and `computed_for` (today), and keeps the last 5 runs.
- **Serves** only a run whose `timeline_id` matches the current timeline and whose `computed_for ≤ today`.
- **Goes stale** once the clock moves on; the UI labels the rules "stale". A new timeline deletes them.

**Endpoints** (managers):
- `GET /analytics/basket`: status (latest run, stale or not, active job, defaults).
- `POST /analytics/basket/run`: optional thresholds; returns 202 with a job.
- `GET /analytics/basket/rules`: search by product, sort by lift, confidence, support or leverage, minimum lift and confidence, pagination.
- `GET /products/{id}/frequently-bought-with`: the top 5 single-item rules from that product.

Real result: CHILDS GARDEN FORK BLUE → CHILDS GARDEN TROWEL BLUE, with confidence 0.91 and lift 66.

---

## 11. Demand forecasting

Exact settings, thresholds and the full evaluation tables are in [`ASSUMPTIONS.md` section 10](../ASSUMPTIONS.md#10-demand-forecasting-phase-4). This section explains how the pieces fit and why.

### 11.1 The question and the honest answer

**Question:** how many units of each forecast product will customers want on each of the next 30 days?

**Short answer from the evaluation:** on held-out 2011 data, the StockWise forecast is about as good as a 28-day moving average on weekly totals (weekly WAPE 0.570 vs 0.564), better on single days and on 7-day totals, and slightly worse on 30-day totals. The gradient boosting model clearly helps **intermittent** products; for regular products the simple average is hard to beat. Both forecast too little on average (bias about −10%). See [11.8](#118-evaluation-how-good-is-it).

That is a normal result for lumpy retail demand, and the system is built to say it plainly rather than hide it: every model is compared with baselines, per group, and a group uses a baseline when the model doesn't win.

### 11.2 What is forecast, and from which table

- **Products:** the 100 forecast products (active ones).
- **Target:** units per product per day from **`historical_sales`**, the dataset's customer demand.
- **Why not `sales`:** `sales` is what *our simulated shop* sold, capped by its stock. During a simulated stockout it records less than customers wanted. A model trained on it would learn our own stockouts and forecast them again: a vicious circle. `historical_sales` is what customers bought from the real shop, independent of our simulated stock.
- **The limitation that remains:** the real shop also ran out sometimes, and those days hide demand in `historical_sales` too. Every forecast page and API response carries this note (`DEMAND_NOTE` in `schemas/forecast.py`).
- **The cutoff:** `ml/forecast_data.py` is the only module that touches the database. Its queries stop at the end of the cutoff day (`sold_at < day_start(cutoff + 1)`; `store_days` up to the cutoff). Every function after it filters to the cutoff again (defence in depth, see [section 17](#17-testing)).

### 11.3 Open days and the planning calendar

The shop doesn't trade on Saturdays or over Christmas. Treating those days as "zero demand" would wreck every average, so:

- **History** uses `store_days`: features are computed over **open days only** (lags count open days back, not calendar days).
- **The future** isn't in `store_days`, so `ml/calendar.py` has a rule: **closed = Saturday, England bank holiday, Easter Sunday, or 24 Dec – 3 Jan**. A test checks this rule against the dataset's real open days.
- **Every model predicts 0 on planned closed days**, and closed days are left out of all scores.

### 11.4 Features (`ml/features.py`)

`build_panel()` makes one row per product per open day, from its first sale to the cutoff, with missing days filled with 0. `add_state_features()` then adds features that look **only backwards** (shifts, rolling windows, forward-fill within a product), so a feature on day *d* is identical whether or not later rows exist. Tests prove this by computing features on full data and on cut data and comparing them.

| Kind | Features |
|---|---|
| Recent demand | lags 1/7/14/28 open days; rolling means and stds over 7/14/28 open days; same-weekday mean |
| Level and pattern | 90-day level, zero-demand share over 180 open days, open days since the last sale, history length, the SBA estimate |
| Price | 28-day average price and its change vs 90 days |
| Calendar (of the target day) | weekday, month, week of year, days until Christmas, pre-Christmas flag, near a bank holiday |
| Other | category, horizon (days ahead) |

**Scaling:** demand features and the target are divided by the product's **scale** (its 90-day level, at least 0.5). A product selling 500 a day and one selling 5 a day then look alike to the model, which can learn shared patterns. Rows are weighted by scale, so big sellers still count more in the loss.

### 11.5 The models (`ml/forecast.py`)

| Model | Idea | Good at |
|---|---|---|
| Moving average | mean of the last 28 open days, carried forward | stable products; a strong, honest baseline |
| Seasonal naive | same weekday last week | strong weekly patterns (rare here) |
| Croston / SBA | estimates how big and how often orders are | intermittent demand, in theory |
| LightGBM | one **global** model for all 100 products, trained on the scaled features | sharing patterns across products; seasonality; intermittent products |

**Direct, not recursive.** A recursive model forecasts tomorrow, feeds that forecast back in as a lag, then forecasts the day after, so errors compound over 30 steps. A direct model predicts each day ahead straight from what is known at the origin, with "days ahead" (*h*) as a feature. StockWise trains one direct model for all horizons: each training row is (origin day, target day *h* days later). Origins are sampled every 3rd open day, targets are open days only, and **both origin and target must be on or before the cutoff**.

### 11.6 Choosing a model per group (`fit()`)

1. **Groups** are set from each product's history at the cutoff: *new* (< 56 open days), *intermittent* (≥ 30% zero days), *fast* (≥ 40 units per open day), otherwise *slow*.
2. **Inner validation:** two origins 30 and 60 days before the cutoff. At each, LightGBM is trained on data up to that origin (once with `l1` loss, once with `tweedie`), and every model forecasts the next 30 days, which are still before the cutoff.
3. **Score on weekly WAPE:** per product, sum forecast and actual over each week ahead, then sum |error| ÷ sum actual.
4. Keep the loss with the lower weekly WAPE; then each group uses whichever model has the lowest weekly WAPE (new products always use the moving average). The reason is stored and shown ("SBA beat LightGBM on validation weekly WAPE, so this group uses the baseline").
5. Train the final LightGBM model on everything up to the cutoff.

**Why weekly WAPE.** The first version selected on daily WAPE. On the validation folds that picked an `l1` model with −47% bias: daily demand is so lumpy that the error-minimising *daily* forecast is close to the median, which is about half the mean. It "won" on daily error while being worse than the moving average on 7- and 30-day totals, which is what ordering needs. Selection was switched to weekly WAPE using **validation folds only**; the test folds were run once, afterwards.

### 11.7 Uncertainty: p10, p50, p90

- **p50** is the selected model's forecast.
- **p10 and p90** come from the selected model's validation errors, divided by scale, per group and lead window (1–7, 8–14, 15–30 days): their 10th and 90th percentiles, times the product's scale, are added to p50. The range is wider for volatile groups and further ahead.
- Clipped so that **0 ≤ p10 ≤ p50 ≤ p90**, and all are 0 on closed days.
- **`daily_error_std`** per product (in `product_forecast_stats`) is the spread of its daily validation errors. Phase 5 safety stock uses it as σ.
- **`error_correlation`** (in the training run's `metrics`, per group) measures how much errors on nearby days move together, from weekly sums of the validation residuals. The Phase 5 demand sampler uses it ([12.4](#124-stockout-risk-dead-stock-and-the-shared-sampler)).
- **Coverage** (how often actual demand fell inside p10–p90) should be about 80%. It was 79% on validation and 73% on test: the ranges are too narrow in the autumn peak.

### 11.8 Evaluation: how good is it?

`python -m app.ml.evaluate` re-runs the whole pipeline (groups, selection, quantiles and all) at fixed past origins, like a time machine: train on data up to the origin, forecast 30 days, compare with what happened. Never shuffled.

- **Validation folds** (8, Sep 2010 – Mar 2011): used while designing the method.
- **Test folds** (5, Jul – Nov 2011, the last ending on 9 Dec 2011): run **once**, after the method was frozen.
- The 2010 folds have some selection bias (the 100 products were picked on 2010 sales); the 2011 folds don't.

Test results, all products (lower WAPE is better):

| Model | Weekly WAPE | Daily WAPE | 7-day totals | 30-day totals | Bias |
|---|---|---|---|---|---|
| StockWise (selected) | 0.570 | 0.902 | 0.496 | 0.436 | −10% |
| LightGBM everywhere | 0.565 | 0.869 | 0.488 | 0.452 | −19% |
| Moving average | 0.564 | 0.909 | 0.520 | 0.413 | −11% |
| Seasonal naive | 0.710 | 1.198 | 0.655 | 0.601 | −1% |
| SBA | 0.682 | 1.022 | 0.637 | 0.528 | −1% |

How to read it:
- A weekly WAPE of 0.57 means the weekly forecast for a product is off by 57% of its demand on average. Product-level weekly demand in this gift shop is genuinely hard to predict; the baselines show the floor.
- **Intermittent products:** LightGBM 0.647 vs moving average 0.713. This is where the model earns its place.
- **Fast and slow products:** the moving average is as good or slightly better on weekly totals.
- Seasonal naive and SBA are clearly worse overall. SBA does worst on the intermittent group (weekly WAPE 1.125, bias +20%).

The report is stored in `model_runs` (kind EVALUATION) and as JSON in `backend/artifacts/evaluation/`. The Model Performance page shows **only folds whose 30 test days ended by simulated today**, so the app never reveals results from its own future. At the default start (3 Jan 2011) that means 4 validation folds.

### 11.9 Explanations: "Why this forecast?" (`ml/explain.py`)

- For LightGBM products, SHAP values are computed for every forecast day, averaged over the horizon (7, 14 or 30 days), and grouped into plain drivers: recent days, recent weeks, level, volatility, weekday, season, bank holiday, price, category, intermittency, horizon and history.
- With the `l1` loss, effects are converted to **units per day** (SHAP works on the scaled target, so it is multiplied by the product's scale). With `tweedie`, the model works on a log scale, so effects are shown as **percentages**.
- The top 5 drivers are stored with a sentence each, e.g. "Demand over the last 2 to 4 weeks (28-day average 19.4 a day) lowers the forecast by about 6.6 units a day."
- Products on a baseline get a plain description of the rule and why their group uses it.
- SHAP runs in the job and is stored in `forecast_explanations`; the API only reads it.

### 11.10 When forecasts are made (jobs)

```
advance / reset job (holds the clock lock)
  -> replay days ...
  -> ctx.chain("forecast.generate")       the lock passes to the follow-up; it is never released in between
forecast.generate
  -> model missing or >= 7 simulated days old?  -> train (fit, save artifact, stats)
  -> predict the next 30 days, SHAP, replace today's forecasts and explanations
  -> ctx.chain("decisions.generate")      Phase 5: recommendations and alerts (section 12)
decisions.generate
  -> release the clock lock
```

- `JobContext.chain(type, params)` (in `jobs/registry.py`) is generic: the runner creates the child job with `parent_job_id`, hands it the lock, and submits it after the parent's session closes. If the child can't start, it is marked FAILED and the lock is released.
- `GET /simulation/clock` reports `last_job` (the job a person started), `followup_jobs` (the chain after it) and `followup_job` (the last of them). The clock widget shows "Updating forecasts", "Retraining forecasts" or "Updating recommendations" while they run.
- `POST /forecasts/train` (managers) forces a retrain.
- Models are saved as joblib files in `backend/artifacts/models/` (the newest 3 are kept). A reset deletes the timeline's training runs, and their forecasts, stats and explanations go with them through cascades. Evaluation reports stay.
- `FORECAST_AFTER_CLOCK_JOBS=false` turns the chaining off (used by tests that don't need forecasts).

### 11.11 Reading endpoints (`services/forecast_service.py`)

All are for managers and read stored results only:
- `GET /forecasts`: every forecast product with its group, model, error spread and next 7/30-day totals.
- `GET /forecasts/{id}?horizon=7|14|30`: 90 days of daily demand up to today (from `historical_sales`, aggregated per day, closed days null) plus the forecast. This is the only place the API shows `historical_sales` data, and it never goes past today.
- `GET /forecasts/{id}/explanation?horizon=`: the stored drivers.
- `GET /forecasts/performance`: the current model's validation per group and model.
- `GET /forecasts/accuracy?lead=1-7|8-14|15-30|all`: **live accuracy**. For each past day, the latest stored forecast made that many days before it, against actual demand. It grows as the clock advances.
- `GET /forecasts/evaluation`: the offline report, limited to visible folds.

---

## 12. Decision engines, alerts and the what-if simulator

Phase 5 turns forecasts into actions: what to reorder and how much, what is about to run out, what isn't selling, and "what if I order this much instead?". Exact thresholds are in [`ASSUMPTIONS.md` §11](../ASSUMPTIONS.md); this section explains them.

### 12.1 Where the code lives

| File | Role |
|---|---|
| `services/decisions.py` | **Pure formulas**: reorder, safety stock, reorder point, the demand sampler, stockout probability, risk levels, dead-stock action, bundle partner, newsvendor, and the plain-language explanations. No database, no clock; randomness only through a seed. Phase 6 backtesting will reuse it. |
| `services/decision_inputs.py` | Loads everything the formulas need **as of today** (the only DB code): products, demand per product, open purchase orders, health rows, last sale dates, basket rules, forecast drivers. |
| `services/decision_service.py` | `compute()` applies the formulas to the inputs; `generate()` stores recommendations and syncs alerts; reading, recalculating, dismissing and creating purchase orders. |
| `services/alert_service.py` | Alert conditions, create / update / resolve, and reading (role-filtered). |
| `simulation/whatif.py` | **Pure** Monte Carlo for the what-if simulator, using the replay engine's day rules. |
| `services/whatif_service.py` | Gathers one product's numbers and runs `whatif.run()` inside the request. |
| `jobs/decision_jobs.py` | Registers the `decisions.generate` job. |

### 12.2 Demand: forecast or moving average

Every active product gets a demand estimate for the next 30 days (`decision_inputs.Demand`):
- **Forecast products** use the latest forecast set made on or before today: p50 per day, the p10/p90 band, and σ = the product's `daily_error_std` from Phase 4.
- **All other products** (about 4,600) use the **28-open-day moving average** of `historical_sales` demand, put on the planned open days ahead, with σ = the spread of those 28 days. Their explanations say so.

Both read demand, not our capped sales, and never anything after today.

### 12.3 The reorder engine (order-up-to)

```
L  = supplier's average lead time, rounded up        e.g. 3
R  = product's review period                          e.g. 7
P  = L + R                                            10 days
z  = norm.ppf(service level)                          1.645 for 95%
safety stock = z × σ × √P                             1.645 × 6 × √10 = 31.2
target       = Σ p50 over the next P days + safety    200 + 31.2 = 231.2
position     = stock + on order + in draft            80 + 10 + 0 = 90
order        = max(0, ⌈target − position⌉)            ⌈141.2⌉ = 142
```

- `reorder()` returns every intermediate value. The breakdown is stored in the recommendation and shown step by step in the UI (`ReorderBreakdown.jsx`).
- **In draft** counts DRAFT purchase orders, so accepting a suggestion today stops it being suggested again tomorrow.
- The **reorder point** (lead-time demand + z × σ × √L) marks urgent products ("below reorder point"); it drives the REORDER_NOW alert.
- The **service-level slider** calls `POST /recommendations/{id}/recalculate`: the same pure function on the stored inputs with another service level. Nothing is saved.
- `explain_reorder()` writes the sentence, for example: "Order 142 units: forecast demand over the next 10 days (3-day lead time + 7-day review) is 200, from the forecast; safety stock for 95% service is 31 (1.64 × 6.0 × √10); so the target is 231. You have 80 in stock and 10 on order, so 231 − 90 = 141.2, rounded up to 142." Top SHAP drivers are appended when the product has a forecast.

### 12.4 Stockout risk, dead stock and the shared sampler

- **The sampler** (`sample_demand`) draws 2,000 daily demand paths. Each day follows its own forecast (a split normal that reproduces p10/p50/p90), and days are linked by a shared factor with correlation ρ, because forecast errors come in streaks. ρ is measured per product group in Phase 4 (`error_correlation` in the model run's metrics; 0.04–0.13 on the real data), with 0.3 as the default before such a model exists. The seed is 42 + product id.
- **Stockout risk:** the paths over the next L days are played against stock day by day (`run_stock`: deliveries first, then demand, like the replay). The probability is the share of paths that run out. HIGH ≥ 50%, MEDIUM ≥ 20%, else LOW. Expected lost units and revenue come from the same paths.
- **Days of cover** = stock ÷ average forecast daily demand.
- **Dead stock:** a product with stock that the Phase 3 health table calls DEAD (no demand in 90 open days) or OVERSTOCKED (more than 90 open days of cover). Actions: BUNDLE (dead, with a partner), DISCOUNT (dead, no partner), STOP_REORDERING (overstocked). The bundle partner is the highest-lift one-to-one basket rule linking the product with a **fast seller** (top 20% by demand). Without a basket run there are no partners.

### 12.5 Recommendations and alerts

```
clock job (advance / reset)
  -> forecast.generate   (if there are forecast products)
  -> decisions.generate  (lock released at the end)
       decision_inputs.load(db)         as of today
       decision_service.compute(inputs) every active product
       replace OPEN recommendations     decided-today products are skipped
       alert_service.sync()             create / update / resolve
```

- About 3–7 s for 4,697 products. Run on demand with `POST /recommendations/refresh` (202, takes the clock lock).
- **Recommendations** (`recommendations` table): REORDER when the order quantity is above 0; STOCKOUT_RISK for HIGH and MEDIUM; DEAD_STOCK when there is an action. `priority` sorts them (stockout probability, or value tied up), `value` is GBP at synthetic cost, `details` holds the breakdown. Only the current timeline's rows are served; `status_summary` reports `computed_for` and `is_stale` (computed for an earlier day than today).
- **Decisions:** "Dismiss" hides a suggestion until tomorrow. "Create purchase orders" (`create_purchase_orders`) takes OPEN reorder recommendations (quantities may be changed), groups them **by supplier**, splits at 200 lines, creates DRAFT orders through `purchase_order_service.add_draft`, and marks the recommendations ACCEPTED with the order id. It is one transaction, all or nothing, refused while the clock runs. An owner then approves the drafts as usual.
- **Alerts** (`alerts` table), one per condition key, so a condition that lasts is one alert updated each day:
  - STOCKOUT_RISK per product with HIGH risk (CRITICAL when out of stock),
  - REORDER_NOW **once per supplier** when any of its products is below the reorder point,
  - DEAD_STOCK per DEAD product (INFO),
  - OVERDUE_DELIVERY per ORDERED purchase order past its promised date.
  An alert that becomes more severe is marked unread again; one whose condition clears gets `resolved_on`. Read state is shared by the team. Sales staff see only stockout-risk alerts.
- Decisions see the state at the **end** of a clock job, so a 30-day advance doesn't report conditions that came and went inside it.
- **Product view:** `GET /products/{id}/decision` computes the same thing live for one product (same formulas and seeds; fast sellers over all products), plus its open recommendations.

### 12.6 The what-if simulator

- `GET /what-if/defaults?product_id=` gives the form's starting values: stock, on order, lead time, synthetic unit cost, price, holding rate (20%), suggested quantities (0, the reorder quantity, 50% more) and the demand source.
- `POST /what-if` compares 1–4 order quantities over 7–30 days, under a scenario (pessimistic −20%, expected, optimistic +20%, custom %). The demand paths come from the same sampler and seed as the stockout risk; the scenario scales the same paths, so options and scenarios compare like with like.
- Each path is played day by day: existing orders arrive on their promised days, the new order after the lead time, then demand is filled from stock. Per option: revenue and gross profit (mean, p10, p90), stockout probability, lost / sold / leftover units, fill rate, holding cost and capital invested. Leftovers carry over (not written off), so only their holding cost counts.
- A **newsvendor** option is always added: critical ratio Cu / (Cu + Co) with Cu = price − cost and Co = holding cost of one unit over the period; order up to that quantile of total demand, less what is available. Because leftovers carry over, Co is small and the newsvendor quantity is generous; the page labels it "Recommended" as a reference, with the assumptions listed underneath.
- It runs inside the request (milliseconds) and stores nothing.

---

## 13. Strategy backtesting

Phase 6 answers the question the whole project builds towards: **would ordering with the forecasts actually have been better?** A backtest replays real past demand, day by day, with three ordering strategies, and compares what each would have cost. Exact grids, defaults and costs are in [`ASSUMPTIONS.md` §12](../ASSUMPTIONS.md); this section explains how it works.

### 13.1 Where the code lives

| File | Role |
|---|---|
| `simulation/backtest.py` | **Pure** engine: the strategies, the daily loop over `engine.simulate_day`, metrics, tuning, the per-product comparison and the summary text. No database, no clock. |
| `ml/walk_forward.py` | **Pure** walk-forward forecasts: retrain on a fixed calendar grid, predict on each review day, both cut at that day. |
| `services/backtest_service.py` | Validates a request, creates the run, and in the job loads inputs, fills the forecast cache, runs the engine and stores results; the read endpoints. |
| `jobs/backtest_jobs.py` | The `backtest.run` job type (no clock lock; one backtest at a time). |
| `simulation/backtest_report.py` | Offline CLI (`python -m app.simulation.backtest_report`) on the standard periods, like the forecast evaluation. |

### 13.2 The replay: the same rules as the live clock

The backtest calls the same `engine.simulate_day(day, stock, arrivals, demand_lines, policy)` as the live clock (section 9.3), entirely in memory, and plugs each strategy into its **ordering-policy hook** (the `policy` argument that the live clock leaves as a no-op). One day:

1. Orders due today arrive (before the shop opens).
2. That day's real demand lines from `historical_sales` are filled from stock in time order; the rest is lost.
3. The strategy looks at end-of-day stock and may order. An order placed at the end of day d arrives at the start of day d + lead time.

It never touches the live tables: no stock movements, sales or purchase orders are written, and the timeline is untouched.

**Identical setup for every strategy**, so differences come from the strategy alone:

- the Phase 2a starting stock (14 days of the average demand over the 90 days before the period), with nothing on order;
- the same demand lines, review days, costs and prices;
- **the same lead times:** the k-th order of product p takes `max(1, round(N(mean, std)))` days, drawn with the seed `[42, p, k]`, whichever strategy places it. Strategies plan with the supplier's average rounded up, like Phase 5.

The engine also checks at the end that every strategy faced exactly the same demand, product by product.

### 13.3 The three strategies

| Strategy | When it decides | How much it orders |
|---|---|---|
| **FIXED_THRESHOLD** (s, Q) | Every day | Q when stock + on order ≤ s. s and Q are in **days of demand**: multiples of the product's average daily demand over the 90 days before the period, fixed for the whole period. |
| **MA_ORDER_UP_TO** (service level) | Every review period R (7 days) | The Phase 5 formula `decisions.reorder()`: demand over P = L + R from the 28-open-day moving average (`decisions.moving_average`, shared with Phase 5's fallback), σ = its spread, safety stock z·σ·√P. |
| **ML_ORDER_UP_TO** (service level) | Every review period | The same formula, with the model's p50 summed over the next P days and σ = the model's daily error std. A product with no forecast yet (too little history) uses the moving average for that review; the count is reported. |

### 13.4 Walk-forward forecasts and the cache

On each review day d the ML strategy needs the forecast the app would have had at the end of d:

```
model     fit() on panel rows up to the latest retrain day r <= d
forecast  predict() at d from panel rows up to d
```

- **Retrain days** lie on a fixed calendar grid (every 7 days, or 28 for a quicker run, counted from Monday 2009-12-07), so a forecast for a given day is the same whatever the backtest period.
- **The cache** (`backtest_forecasts`) keeps one row per forecast day for a key made of the model settings, the retrain interval, the forecast products and a fingerprint of the dataset (row count, units, last sale, closed days). A run trains only the days missing from the cache and commits each one as it goes, so an interrupted run keeps its work and later runs with other costs or periods take seconds.
- **The model is trained on all 100 forecast products** (like the live app), even when a run uses only some of them, so the cache is shared.

### 13.5 Tuning, then testing

1. **Tuning period** (default 1 Mar – 23 Dec 2010): every setting in the grid is replayed for all products. Fixed threshold tries s ∈ {7, 14, 21, 28, 42} × Q ∈ {14, 28, 42, 56, 84} days; both order-up-to strategies try service levels {0.80 … 0.999}. The setting with the **lowest total inventory cost** wins (one setting per strategy for all products).
2. **Test period** (default 4 Jan – 9 Dec 2011): each strategy runs once with its tuned setting. The test period never influences the choice (a test proves it: multiplying test-period demand by 10 changes no tuned setting).
3. If the chosen setting is the highest or lowest value tried, the run flags it (`at_grid_edge`): the best value may lie outside the grid.

**Metrics** per strategy and product: units demanded, sold and lost, fill rate, stockout days (days with lost demand), revenue, lost revenue, lost margin (lost units × (price − cost)), average stock in units and at cost, holding cost (end-of-day stock × cost × 20% / 365), orders and ordering cost (orders × £20 by default), **total inventory cost** = holding + lost margin + ordering, and the **achieved service level** (share of review cycles with demand that had no stockout), which shows how well the safety-stock formula's target is really met.

### 13.6 No future data, and periods up to today

- Strategies see demand only through a `HistoryView` bound to the current day; reading any later day raises `FutureDataError`. A forecast set must be made on or before the day it is used, by a model trained on or before that day, or it raises too. Removing either check makes the leak tests fail.
- `fit()` and `predict()` are only handed panel rows up to their cutoff (`walk_forward.rows_up_to`), and a test scales all demand after a forecast day by 100 and checks that the forecast does not change.
- The job reads `historical_sales` only up to the end of the test period.
- **A backtest's test period must end on or before simulated today** (or the last data day): the app never shows its own future. After a reset to an earlier date, runs that end after the new today are hidden (not deleted) and reappear when the clock passes them. At the default start (3 Jan 2011) the Lab therefore offers a shorter default (tuning Mar–Sep 2010, test Sep 2010 – 3 Jan 2011); the standard 2011 test period needs the clock at 9 Dec 2011, or the offline report.
- **The offline report** (`python -m app.simulation.backtest_report`) runs the standard periods outside the clock, like `python -m app.ml.evaluate`, writes `artifacts/backtests/backtest_<time>.json` and never creates a run in the app.

### 13.7 Results (real data)

The offline report (`python -m app.simulation.backtest_report`, weekly retraining) on the standard periods: tuning 1 Mar – 23 Dec 2010, test 4 Jan – 9 Dec 2011, the 100 forecast products, synthetic costs (20% holding a year, £20 per order).

| Strategy (tuned setting) | Total cost | Holding | Lost margin | Ordering (orders) | Fill rate | Stockout days | Cycles without stockout | Average stock at cost |
|---|---|---|---|---|---|---|---|---|
| Fixed threshold (s = 28, Q = 84 days of demand) | **£68,943** | £55,911 | £5,392 | £7,640 (382) | 99.3% | 72 | 99.3% | £300,109 |
| Moving-average order-up-to (service level 99.9%) | £88,795 | £16,963 | £16,052 | £55,780 (2,789) | 97.2% | 345 | 96.5% | £91,053 |
| ML order-up-to (service level 99.9%) | £88,701 | £15,180 | £15,641 | £57,880 (2,894) | 97.0% | 362 | 96.2% | £81,482 |

How to read it:
- **Ordering cost decides the winner.** The fixed threshold orders rarely and in bulk (382 orders, holding £300k of stock on average); the order-up-to strategies review weekly (about 2,800 orders). At £20 an order, ordering is about two thirds of their total. Below about **£12 per order** both order-up-to strategies would beat the fixed threshold.
- **Leaving out ordering, ML is cheapest:** holding plus lost margin £30,821 (ML), £33,015 (moving average), £61,303 (fixed). ML also holds the least stock.
- **ML vs the moving average is a tie** (£94 apart; ML wins on 47 of 100 products), as in the Phase 4 evaluation.
- **All tuned settings sit at the grid edge**, and even 99.9% service level reaches only about 96% of review cycles without a stockout: the √P safety stock is too small for lumpy demand.
- On the 2010 tuning period the ranking was reversed (ML £93.8k, moving average £104.3k, fixed £185.3k), so the result is not stable across years.

The exact figures and the full discussion are in `ASSUMPTIONS.md` §12.

### 13.8 The Backtesting Lab (`/backtesting/:runId?`, managers)

- **Form:** products (all forecast products, or a chosen subset), tuning and test periods (limited to the allowed range), ordering cost and holding rate (with Synthetic badges), retrain weekly or every 4 weeks. One backtest runs at a time (409 `backtest_running`).
- **While it runs:** a progress bar with the job's message (the page polls every 2 seconds).
- **Results:** the generated summary paragraph; one card per strategy (total cost and its three parts, fill rate, stockout days, achieved service level, lost sales, average stock); small-multiple bar charts of the key metrics (one axis each, with a table view); stock over the test period for one product with the three strategies overlaid and a strip of stockout days per strategy; the per-product table sorted by how much ML saved against the moving average ("helps most / least first"); how each strategy was tuned (the whole grid); and the assumptions and limitations box.

---

## 14. Live mode: running on a real business's data

Everything up to section 13 runs on the 2011 dataset, replayed by the simulation clock. **Live mode** lets a real business run StockWise on its own data, with the real date. It was planned after Phase 6 and is built in two parts:
- **L1 (done):** the two modes, business settings, the one-way switch and the full reset, live day boundaries and currency, one demand source for every reader, the nightly refresh, live forecast products.
- **L2 (done):** onboarding imports (suppliers, products, sales history from CSV or Excel, column mapping, date formats), the readiness check, "Evaluate on my data" and the onboarding wizard (sections 14.7 to 14.10).

A live business can still add suppliers and products on their normal pages and record sales by hand; the wizard is for bringing existing data in at once.

### 14.1 Two modes

`simulation_state.mode` is `SIMULATION` or `LIVE`:

| | SIMULATION | LIVE |
|---|---|---|
| Today | `sim_date`, moved by Advance | the real date in the business's time zone |
| Day boundaries | midnight UTC (the dataset's times) | midnight in the business's time zone (default Asia/Kolkata) |
| Currency | GBP | the business's (default INR); amounts are never converted |
| Closed days | the dataset calendar (Saturday, England bank holidays, Easter Sunday, 24 Dec – 3 Jan) | the business's closed weekdays; its country's public holidays are forecast features only |
| Demand history | `historical_sales` (the dataset's demand) | `sales` (imported history plus every sale recorded since) |
| What moves time | the replay (Advance, new start date) | the calendar; Advance, the replay and new start dates return 409 `live_mode` |
| Refresh | forecasts and recommendations after every clock job | a nightly job after 2 AM (section 14.5) |
| Lost sales | estimated by the replay | unknown (there is no replay); forecasts learn from what was sold |
| Purchase order arrival | the replay delivers on the hidden `actual_arrival` | when someone marks the order delivered (`actual_arrival` stays empty) |

`setup_complete` splits LIVE into **setup** (importing data, checking it; recommendations refuse with 409 `setup_not_complete`) and **running** (after Go live). `live_since` is the day setup started; `start_date` and `sim_date` are set to it, so code that asks "when did this timeline start?" still gets a sensible answer.

### 14.2 The business context (`core/business.py`, `services/business_service.py`)

Some code that depends on the mode has no database session: `day_start()`, money labels in schemas, the closed-day rule deep inside forecasting and backtests. So the mode, currency, time zone and calendar rules are held in a **context variable**, `BusinessContext`:

- **Per request:** the router dependency `api/deps.load_business` loads it from the database. It is async on purpose: a context variable set in a threadpool (sync) dependency would not reach the endpoint.
- **Per job:** `jobs/runner.run_job` wraps every handler in `business_service.activate(db)`.
- **Scripts and tests:** call `business_service.refresh(db)` or `activate(db)`.
- **Fail loudly:** in LIVE mode `clock_service.get_today()` raises if the context was not loaded, so code can never silently use simulation rules on live data.
- **The calendar rules** (`ml/calendar.CalendarRules`) live in their own context variable, set together with the business context. `DATASET_RULES` is the default.

SIMULATION always gets the simulation context, whatever `app_settings` says, so the dataset's results cannot change.

### 14.3 One demand source (`services/demand_source.py`)

Every reader of demand history writes its SQL against the placeholder `{demand}`, which `demand_source.sql(db, …)` replaces with `historical_sales` (simulation) or a view of `sales` (live). Day grouping uses `AT TIME ZONE :tz`. The readers: forecasting (`ml/forecast_data.py`), the forecast chart and live accuracy (`forecast_service`), the moving-average fallback (`decision_inputs`), market basket analysis (`ml/basket.py`), backtesting (`backtest_service`) and the live trading calendar (`calendar_service`). Each keeps its own date cutoff. The backtest forecast cache key is unchanged in simulation (so the existing cache stays valid) and gains the live settings when live.

### 14.4 Switching (`services/workspace_service.py`, `/workspace`)

```
SIMULATION --start_live_setup (OWNER, type LIVE)--> LIVE, setting up --go_live (OWNER)--> LIVE, running
     ^                                                                                       |
     +--------------------------- full_reset (OWNER, type RESET) ----------------------------+
```

- **Start live setup:** deletes every business table (`cleared_tables()`: every table of the models except `users`, `app_settings` and `simulation_state`, so a table added later is cleared too), stores the business settings (currency, time zone, closed weekdays, holiday country, holding cost rate, ordering cost; the two costs are then the owner's figures, not synthetic), deactivates the demo accounts (`…@stockwise.example.com`, whose password is public) except the owner's own, and deletes saved model files. It is one-way.
- **Go live:** needs at least one active product; chooses the forecast products (section 14.6), sets `setup_complete` and runs the first nightly refresh at once.
- **Full reset:** deletes all business data again, keeps users, resets the settings to the defaults, and returns to SIMULATION at the default start date. When the dataset files are on the server, the `workspace.reload_dataset` job loads the dataset again (without demo accounts); otherwise the response gives the seed command.
- **Safety:** every switch holds the clock lock and refuses (409 `jobs_running`) while any job is pending or running. Each ends by committing its last read, so it never leaves locks behind.
- **Settings later:** `PUT /workspace/settings` (OWNER, live only) changes them; changing the currency only relabels amounts.
- **Use a separate database for real data.** Both switches wipe the database they run on, so keep the simulation demo in `stockwise` and point `DATABASE_URL` at a second database (`stockwise_live`) for a real business. The commands are in `docs/RUNNING.md` ("Live mode").

### 14.5 The nightly refresh (`services/live_service.py`, job `live.nightly`)

What the replay did at the end of each simulated day, the nightly job does for real days:
1. **Closing stock:** for every finished day since setup (or since the last recorded day) up to yesterday, closing stock = current stock − every stock change after that day, written to `daily_stock`. Products whose first movement came later are skipped.
2. **Trading calendar:** `store_days` is rebuilt from the recorded sales: a day is open when it had a sale or is not a closed weekday.
3. **Forecast products** are chosen again when the model is due for retraining (weekly).
4. **Chain:** `forecast.generate` (which retrains weekly and chains `decisions.generate`), or `decisions.generate` directly when no product qualifies for forecasts.

`live_service.tick()` runs every `LIVE_TICK_MINUTES` (15) on the scheduler and once at startup. It queues the job once per business date, at the first tick after `LIVE_NIGHTLY_HOUR` (2 AM): a night missed while the server was down runs at the next tick, and a failing night is retried at most 3 times. The job holds the clock lock, like every clock job.

### 14.6 Forecast products and short histories

- **Live forecast products** (`forecast_service.select_live_forecast_products`): the top 100 active products by units over the last 365 days, among products whose recorded history spans at least 90 days. Chosen at Go live and before every retrain. Every other product uses the 28-open-day moving average, and its explanation says so.
- **Short histories:** in live mode, open-day windows (`calendar_service.last_open_days`, `open_days_between`) stop at the first recorded trading day. Without this, a business with two days of records would have its moving average divided by 28 days, 26 of them invented zeros before its data began, and every product would look overstocked.

### 14.7 Onboarding imports (`app/data/onboarding/`, `services/onboarding_service.py`, `/onboarding`)

A live business brings its existing data in with three imports, in this order: **suppliers → products → sales history** (products link to suppliers by name, sales to products by SKU). Managers can import; only in live mode (409 `not_live` otherwise). Every limit, default and threshold is in [`ASSUMPTIONS.md` §14](../ASSUMPTIONS.md).

**Three steps, and the browser sends the file each time.** Nothing is stored before confirm, so abandoning a preview leaves no trace.

| Step | Endpoint | What happens |
|---|---|---|
| Inspect | `POST /onboarding/{kind}/inspect` | Read the file; return its sheets, columns, the first 5 rows, the fields with their need (required / recommended / optional) and the **suggested mapping**. For sales, suggest the wide layout when there are date-like headers and no date column. |
| Preview | `POST /onboarding/{kind}/preview` | Apply the mapping and options; return **blocking** problems (missing required columns, a column used twice, ambiguous or unreadable dates), notices (a recommended column is missing), the date format detected, totals, counts by code, the first 20 rows as they will be imported, and up to 200 errors / skips / warnings with their row numbers. Reads only, then rolls back. |
| Confirm | `POST /onboarding/{kind}/confirm` | Analyse again (the database may have changed) and write. Suppliers and products: in the request, one transaction (201). Sales history: stored in `onboarding_uploads` and written by the `onboarding.import_sales` job (202), also one transaction. |

**The pure part (`app/data/onboarding/`, no database):**
- `files.py` reads CSV (separator sniffed, UTF-8 or Windows-1252) and `.xlsx` (openpyxl, read-only; Excel dates become ISO text) into a table of text with each row's spreadsheet row number. It enforces the size and row limits.
- `fields.py` lists each import's fields with their synonyms (`Item Code`, `Bill Date`, `Qty`, `Rate`, `Bill No`…). `columns.py` suggests a mapping: exact names first, then close spellings (similarity ≥ 0.85), each column used once.
- `values.py` cleans numbers (currency symbols, Western and Indian thousands grouping, "(120)" negatives; a decimal comma is refused) and dates: it tries every supported format on all the dates and returns **ok**, **ambiguous** (several formats read them all, with different results), **partial** or **unreadable**. Ambiguous dates block the import until the user picks a format.
- `wide.py` reshapes one-row-per-product files (one column per date) into one line per product and date.
- `templates.py` holds the example CSV files (`GET /onboarding/templates`), which map exactly onto the fields.

**Row outcomes.** Every row is checked in a fixed order and the first problem decides: **error** (fix the file; for example a missing value or a price below 0.01), **skip** (by design: an existing supplier or SKU, a return, an unknown SKU you chose to skip, a line already imported) or **import**, possibly with a **warning** (something was assumed: an estimated cost, an unknown supplier, a new product). Rows that can't be imported never block the others; only file-level problems block the whole import.

**What each import writes:**
- **Suppliers:** new suppliers (`is_synthetic = false`); the lead-time spread defaults to 20% of the average.
- **Products:** new categories, products, then one INITIAL stock movement per product through `inventory_service.apply_stock_changes` (the single writer of stock). A missing cost is estimated at 60% of the price and the product is flagged `is_synthetic_cost`.
- **Sales history:** IMPORTED rows in `sales`, written with COPY in chunks; **stock is not changed** (current stock comes from the products import); unknown SKUs are created when chosen (stock 0, estimated cost); then `store_days` is rebuilt. Lines already imported are skipped, so importing the same file twice adds nothing.
- The dataset cleaning functions (`data/cleaning.py`) are reused for returns, bad prices and duplicate lines; the dataset-specific rules (cancellation invoices, non-product codes) are an option, off by default.

**Failures write nothing.** Suppliers and products are one transaction in the request. The sales job holds the clock lock (so the nightly refresh never sees half an import), rolls back on any error, then records FAILED with the message on the upload; the stored file is deleted either way.

### 14.8 The readiness check (`services/readiness_service.py`, `GET /onboarding/readiness`)

For every active product: first and last recorded sale, days of history (first sale to today), days with sales, units, and a label — **none**, **short** (under 90 days), **basic** (90 days to a year) or **seasonal** (a year or more). `forecast_method` says in words what its forecasts will use, following the same rule as Go live (section 14.6): the model for the top 100 by units over the last year among products with 90+ days, the 28-open-day moving average for the rest. The summary adds the history's range, lines without an invoice number (ignored by basket analysis) and plain warnings. The page filters by label and searches by SKU or name.

### 14.9 Evaluate on my data (`POST /onboarding/evaluate`, owner)

Runs the Phase 6 backtest (section 13) on the business's own history, so the owner can compare the fixed threshold, the moving-average order-up-to and the ML order-up-to strategies before relying on recommendations. It needs **174 days** of history (90 for the starting stock, 56 to tune, 28 to test; else 400 `not_enough_history`), chooses the forecast products as Go live would, and queues `backtest.run` with live defaults: the first 60% of the history up to **yesterday** to tune, the rest to test, retraining every 28 days (7 optional). Results open in the Backtesting Lab. In live mode the Lab's own form uses the same periods.

### 14.10 The onboarding wizard (`/onboarding/:step?`)

`GET /onboarding/status` returns six steps with a state worked out from the data (todo, done, optional, warning, blocked) and a one-line summary each: **Suppliers → Products → Sales history → Readiness check → Evaluate on my data → Go live**. The page shows them as a list beside the current step:
- The three import steps share `components/onboarding/ImportStep.jsx`: template downloads, file picker (and sheet), the mapping table with dropdowns, sales options (layout, unknown SKUs, dataset rules), the date-format chooser (highlighted when the dates are ambiguous), totals, counts by reason, the first rows as interpreted and the issue lists; the preview reruns whenever an option changes; "Import N rows" is disabled while anything blocks. The sales import shows the job's progress.
- Readiness shows the table above; Evaluate starts a run (owner) and links to the Lab; Go live calls the same endpoint as Settings.
- The sidebar shows Onboarding only in live mode (`liveOnly` in `lib/nav.js`); in simulation the page explains how to switch.

### 14.11 What live mode does not do yet

- Estimate lost sales: without a replay, unmet demand is unknown.
- Run the nightly job while the server is asleep: the scheduler is in the API process, so the server must be running at night (a sleeping free hosting tier needs an external trigger; Phase 6b).
- Run several API processes: the scheduler and the tick assume one process.

---

## 15. API reference

All paths start with `/api`. Interactive docs are at http://localhost:8010/docs.

- **Public** = no login.
- **Any** = any logged-in user.
- **Mgr** = OWNER or INVENTORY_MANAGER.
- **Owner** = OWNER only.

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `/health` | Public | API and database check |
| GET | `/auth/setup-status` | Public | Whether an owner exists yet |
| POST | `/auth/register` | Public for the first user, then Owner | The first user becomes OWNER |
| POST | `/auth/login` | Public | Returns `access_token` and the user |
| GET | `/auth/me` | Any | |
| GET / PATCH | `/users`, `/users/{id}` | Owner | Role and active flag |
| GET | `/categories` | Any | |
| POST | `/categories` | Mgr | |
| GET | `/suppliers`, `/suppliers/{id}` | Mgr | |
| POST / PATCH / DELETE | `/suppliers…` | Mgr | DELETE returns 409 if products use the supplier |
| GET | `/products`, `/products/{id}` | Any | Includes `on_order` |
| POST / PATCH | `/products`, `/products/{id}` | Mgr | |
| POST | `/products/{id}/activate`, `/deactivate` | Mgr | |
| GET | `/products/{id}/movements` | Any | The stock ledger |
| POST | `/products/{id}/adjustments` | Mgr | Needs a reason |
| GET | `/products/{id}/frequently-bought-with` | Mgr | |
| GET | `/products/{id}/decision` | Mgr | Health, stockout risk, live reorder breakdown, dead-stock action, open recommendations |
| GET | `/simulation/clock` | Any | mode, setup_complete, live_since, currency, timezone, today, start date, running flag, active job, last job, its chain `followup_jobs` and the last of them `followup_job`, allowed range, days remaining (null when live) |
| POST | `/simulation/start-date` | Owner | 202 + job; needs `confirm: true` |
| POST | `/simulation/advance` | Mgr | `{days: 1, 7 or 30}`; 202 + job; 409 `clock_busy`; 409 `live_mode` when live (also start-date) |
| GET | `/workspace` | Mgr | Mode, setup progress, today, currency, timezone, business settings, data counts, whether the dataset files exist, active demo accounts |
| GET | `/workspace/options` | Mgr | Time zones, holiday countries, common currencies |
| POST | `/workspace/live-setup` | Owner | `{confirm: "LIVE", settings, deactivate_demo_users}`; one-way; 409 `already_live`, `clock_busy`, `jobs_running`; 400 `confirmation_required`, `invalid_timezone`, `invalid_country` |
| PUT | `/workspace/settings` | Owner | Business settings (live only; 409 `not_live`) |
| POST | `/workspace/go-live` | Owner | 202 `{workspace, job}` (the first nightly refresh); 400 `no_products`; 409 `already_live`, `not_live` |
| POST | `/workspace/reset` | Owner | `{confirm: "RESET", reload_dataset}`; 202 `{workspace, job}` (the dataset reload, if the files exist) |
| GET | `/onboarding/status` | Mgr | The wizard's six steps with state and summary, data counts, latest backtest, recent uploads (in simulation every step is blocked) |
| GET | `/onboarding/templates` | Mgr | Example CSV files: suppliers, products, sales, sales (wide) |
| POST | `/onboarding/{kind}/inspect` | Mgr | `kind` = suppliers, products or sales; multipart `file` (+ `sheet`); columns, sample, fields, suggested mapping and layout; 400 `unsupported_file`, `empty_file`, `file_too_large`, `too_many_rows`, `unknown_sheet`, `invalid_file`; 409 `not_live` |
| POST | `/onboarding/{kind}/preview` | Mgr | multipart `file` + `options` (JSON: mapping, sheet, layout, date_format, unknown_skus, apply_dataset_rules); the rows as interpreted, blocking problems, totals, counts and issues; writes nothing; 400 `invalid_options` |
| POST | `/onboarding/{kind}/confirm` | Mgr | Suppliers and products: 201 with the result; sales: 202 `{upload_id, job, message}`; 400 when something blocks or nothing can be imported; 409 `clock_busy` |
| GET | `/onboarding/uploads/{id}` | Mgr | A sales upload's status and report |
| GET | `/onboarding/readiness` | Mgr | `readiness` (none, short, basic, seasonal), `search`, paging; the summary and history per product |
| POST | `/onboarding/evaluate` | Owner | `{retrain_every_days: 7 or 28}`; 202 `{run, job, forecast_products}`; 400 `not_enough_history`, `no_forecast_products` |
| GET | `/jobs` | Mgr | Recent jobs |
| GET | `/jobs/{id}` | Any | Progress and result |
| GET | `/settings` | Mgr | Holding cost rate, currency, starting stock rule, synthetic seed, default start date |
| GET | `/data/cleaning-report` | Mgr | |
| GET | `/sales` | Any | Filters and GBP totals |
| POST | `/sales` | Any | Manual sale, all or nothing |
| POST | `/sales/import/preview`, `/confirm` | Mgr | Multipart CSV |
| GET | `/lost-sales` | Mgr | Estimate |
| GET / POST | `/purchase-orders` | Mgr | List and create (DRAFT) |
| GET / PUT | `/purchase-orders/{id}` | Mgr | PUT on DRAFT only |
| POST | `/purchase-orders/{id}/approve` | Owner | |
| POST | `/purchase-orders/{id}/mark-ordered`, `/mark-delivered`, `/cancel` | Mgr | |
| GET | `/analytics/sales`, `/analytics/seasonality` | Any | |
| GET | `/analytics/financial`, `/analytics/inventory-health` | Mgr | |
| GET / POST | `/analytics/basket`, `/basket/run`, `/basket/rules` | Mgr | |
| GET | `/forecasts` | Mgr | Forecast products, group, model, next 7/30 days |
| GET | `/forecasts/{id}?horizon=7\|14\|30` | Mgr | History up to today + forecast; 400 `invalid_horizon` otherwise |
| GET | `/forecasts/{id}/explanation?horizon=` | Mgr | Stored SHAP drivers in plain words |
| GET | `/forecasts/performance` | Mgr | Current model's validation per group |
| GET | `/forecasts/accuracy?lead=1-7\|8-14\|15-30\|all` | Mgr | Stored forecasts vs demand since |
| GET | `/forecasts/evaluation` | Mgr | Offline report, folds ended by today only |
| POST | `/forecasts/train` | Mgr | 202 + job; 409 `clock_busy` |
| GET | `/recommendations?type=REORDER\|STOCKOUT_RISK\|DEAD_STOCK` | Mgr | status (OPEN / ACCEPTED / DISMISSED), supplier_id, search, sort (urgency / value / quantity / name), pagination; counts per supplier and per type, `computed_for`, `is_stale` |
| GET | `/recommendations/status` | Mgr | `computed_for`, `is_stale`, counts, last run |
| GET | `/recommendations/{id}` | Mgr | One recommendation with its breakdown |
| POST | `/recommendations/{id}/recalculate` | Mgr | `{service_level: 0.5–0.999}`; nothing saved; 400 `not_reorder` for other types |
| POST | `/recommendations/{id}/dismiss` | Mgr | 409 `not_open` if already decided |
| POST | `/recommendations/purchase-orders` | Mgr | `{items: [{recommendation_id, quantity?}]}` → DRAFT orders per supplier (201); all or nothing; 409 `not_open_reorder`, `clock_busy` |
| POST | `/recommendations/refresh` | Mgr | 202 + `decisions.generate` job; 409 `clock_busy` |
| GET | `/alerts` | Any | active (default) or resolved, type, unread, pagination; unread count. Staff see stockout risk only |
| GET | `/alerts/unread-count` | Any | For the bell |
| POST | `/alerts/{id}/read`, `/alerts/read-all` | Any | Read state is shared by the team |
| GET | `/what-if/defaults?product_id=` | Mgr | Form defaults for one product |
| POST | `/what-if` | Mgr | 1–4 quantities, 7–30 days, scenario; options + newsvendor, histograms, assumptions; 400 `invalid_scenario`, `no_demand` |
| GET | `/backtests/defaults` | Mgr | Default periods, allowed range (up to today), costs, forecast products, the running job |
| GET | `/backtests` | Mgr | Runs whose test period ended by today, newest first; `hidden_future_runs` |
| POST | `/backtests` | Mgr | 202 `{run, job}`; all fields optional (products, periods, `ordering_cost`, `holding_cost_rate`, `retrain_every_days` 7 or 28); 400 `invalid_backtest_period`, `not_forecast_products`; 409 `backtest_running` |
| GET | `/backtests/{id}` | Mgr | Config, status and job, tuning (grid, chosen, edge flag), test totals per strategy, summary text, assumptions; 404 if hidden |
| GET | `/backtests/{id}/products` | Mgr | Per-product metrics per strategy, `ml_saving_vs_ma`, `ml_saving_vs_fixed`, cheapest strategy |
| GET | `/backtests/{id}/products/{pid}/series` | Mgr | Days and, per strategy, end-of-day stock, lost units and units ordered |

Lists return `{items, total, page, page_size}`. Errors use the format in [8.3](#83-one-error-format-coreerrorspy).

---

## 16. Frontend

### 16.1 Boot and routing

- `main.jsx` wraps the app in `QueryClientProvider`, then `BrowserRouter`, then `AuthProvider`.
- `App.jsx` declares the routes:
  - `/login` and `/setup` are public.
  - Everything else sits inside `<ProtectedRoute>` (redirects to login) and `<Layout>` (sidebar and top bar).
  - Nested `<ProtectedRoute roles={MANAGERS}>` and `<ProtectedRoute roles={OWNER_ONLY}>` show a Forbidden page when a URL is typed directly.
- `lib/nav.js` is the **single source** for sidebar items and their roles. Unbuilt pages (`built: false`) render a placeholder.

| Path | Page | Roles |
|---|---|---|
| `/` | Dashboard | all (tiles differ by role) |
| `/products`, `/products/:id` | Products list and detail | all |
| `/products/new`, `/products/:id/edit` | Product form | managers |
| `/sales` | Sales list + Record sale | all |
| `/sales/import` | CSV import (preview, then confirm) | managers |
| `/suppliers` | Suppliers | managers |
| `/purchase-orders`, `/new`, `/:id`, `/:id/edit` | Purchase order list, form and detail | managers |
| `/analytics/:tab?` | Sales, Financial, Health, Seasonality and Basket tabs | managers |
| `/forecasts?product=&horizon=` | Product list, demand + forecast chart, "Why this forecast?" | managers |
| `/model-performance` | Validation vs baselines per group, live accuracy, visible evaluation folds, Retrain now | managers |
| `/recommendations/:tab?` (`reorder`, `stockout`, `dead-stock`) | Recommendations centre: search, supplier, sort and status filters; expandable "Why?" with the formula breakdown and forecast drivers; service-level slider; select and edit quantities, then Create purchase orders; Dismiss; Refresh now; stale warning | managers |
| `/what-if?product=` | What-if simulator: form, strategy cards, profit distribution, stockout chances, assumptions | managers |
| `/onboarding/:step?` | Live mode only: the onboarding wizard (suppliers, products, sales history, readiness, evaluate, go live; section 14.10) | managers (evaluate and go live: owner) |
| `/backtesting/:runId?` | Backtesting Lab: settings form, past runs, progress, summary, strategy cards, metric charts, stock chart with stockout strips, per-product table, tuning grid, assumptions (section 13.8) | managers |
| `/alerts` | Active / resolved alerts with filters, mark read, mark all read | all (staff: stockout risk only) |
| `/settings` | Start date, jobs, assumptions, cleaning report | owner |
| `/users` | Users | owner |

### 16.2 Auth flow

- `useAuth()` provides `user`, `login`, `logout` and `can(roles)`.
- The token is kept in `localStorage` (`stockwise.token`) and attached by an Axios interceptor (`lib/api.js`).
- Any 401 on a logged-in request clears the token and logs out. `['me']` holds the current user.
- On an empty database the login page sends you to `/setup` to create the owner.

### 16.3 Server data: TanStack Query everywhere

- **All server data** goes through TanStack Query hooks in `hooks/`: `useProducts`, `useSales`, `usePurchaseOrders`, `useClock`, `useAnalytics`, … These call functions in `lib/api.js`.
- Defaults (`lib/queryClient.js`): `staleTime` 30 s, no refetch on window focus, one retry for network or server errors, and none for 4xx.
- Mutations invalidate the queries they affect.
- **Clock refresh:**
  - `useClock()` polls every second while `is_running` is true.
  - `useRefreshWhenClockJobEnds()` is mounted once, in the layout. When a clock job **and its chained follow-up** finish, it **invalidates every query**, because a day of replay changes sales, stock, lost sales, purchase orders, analytics and forecasts.

### 16.4 Key components

- **`ClockWidget`** (top bar): shows "Simulation: <date>" or "Live: <date>" (with "setting up" before Go live); in live mode there are no Advance buttons; Advance +1/+7/+30 for managers; a progress bar and the job message while running (including the chained forecast and recommendation jobs); then the result or error, with each chained job's outcome appended.
- **`AlertBell`** (top bar): unread alert count (refetched every minute and after every clock job), linking to `/alerts`.
- **`ReorderBreakdown`:** the order-up-to calculation as a table, the forecast drivers and the service-level slider (debounced; calls `recalculate`). Used on the Recommendations page and in the product's decision panel.
- **`ProductDecisionPanel`** (product detail, managers): health, stockout risk, days of cover, suggested order, the breakdown, the dead-stock action, and a link to the what-if simulator.
- **Dashboard:** "Top alerts" (5, any role) and, for managers, "Products at risk of running out" (8, by stockout probability) replace the Phase 3 placeholder.
- **`hooks/useDecisions.js`, `lib/decisions.js`:** the recommendation, alert and what-if hooks; labels and tones for risk levels, actions, alert types and severities.
- **`components/backtest/`, `hooks/useBacktests.js`, `lib/backtests.js`:** the Lab's form, strategy cards, metric bars, stock chart and per-product table; the strategies' fixed order, colours and wording.
- **`ProductPicker`:** a shared product search box, used in sales, purchase orders and filters.
- **`RecordSaleModal`, `AdjustStockModal`, `Modal`:** dialogs.
- **`Money`, `format.js`:** money in the business currency: `useBusinessCurrency()` (in the layout) sets the default from the clock (GBP in simulation; Indian digit grouping for INR); `currencyCode()` for labels.
- **`components/onboarding/ImportStep.jsx`, `pages/OnboardingPage.jsx`, `hooks/useOnboarding.js`:** the onboarding wizard (section 14.10). `useJob(id)` polls one job every second until it ends, then refreshes every query.
- **`components/workspace/WorkspaceSection.jsx`, `hooks/useWorkspace.js`:** the Settings "Data mode" card: the mode, Switch to live mode (business settings form, typed LIVE), Go live, Full reset to simulation (typed RESET), and the live business settings form. In live mode Settings hides the simulation clock, the dataset assumptions and the cleaning report.
- **`StatTile`, `AnalyticsFilters`:** the period, category and product filter row, kept in the URL so views can be shared.
- **`CleaningReport`:** used in Settings and in the Analytics modal.
- **`charts/`:** `TrendChart`, `YearLines`, `RankedBars`, `StatusBar`, `Heatmap`, `ForecastChart` (actual line, p50 line, shaded p10–p90 band, optional dashed baseline, a Today marker) and `ChartCard`. Every chart has a **table view** toggle.

### 16.5 Chart conventions

- Recharts is bundled into its own `charts` chunk (`vite.config.js`).
- **Colours** (`lib/charts.js`):
  - A fixed categorical order (`#257de0`, `#f47230`, `#00b894`), at most 3 lines.
  - A single-hue blue ramp for the heatmap.
  - Status colours (LOW red, OVERSTOCKED amber, HEALTHY green, DEAD grey), always shown **with a text label**, never colour alone. Risk levels and alert severities use the same reserved tones as badges with text.
  - The what-if profit histogram and stockout bars are single-series (the first categorical colour); the option is named in the title and rows, not by colour.
  - Backtesting: the three strategies always use the first three categorical colours in the same order (fixed threshold, moving average, ML), on every chart and card, with a legend and the name in every tooltip and row. The metric bars are small multiples, one axis per metric.
- Marks are thin 2px lines with hover tooltips. Closed days appear as gaps.
- There are never dual axes.

### 16.6 Dev proxy

In development the browser calls `/api` on Vite (:5173), which forwards to FastAPI (:8010). Override the target with `VITE_API_PROXY_TARGET`, or set `VITE_API_BASE_URL` for a deployed API.

---

## 17. Testing

```bash
docker compose up -d db
cd backend && .venv\Scripts\activate && pytest        # 461 tests, about 2 minutes
```

### How the test setup works (`tests/conftest.py`)

- Tests run against a **real PostgreSQL** (`stockwise_test`), because row locks (`FOR UPDATE`) and advisory locks can't be tested on SQLite.
- Safety: the suite refuses to run unless the database name ends in `_test` and differs from the app database.
- The schema is rebuilt from the **Alembic migrations** once per run, which also tests the migrations. Every table is truncated after each test.
- `JOBS_RUN_INLINE=True` makes jobs run inside the request, so tests are deterministic. `BCRYPT_ROUNDS=4` keeps hashing fast.
- Fixtures provide users per role, auth headers, products and a clock.

### What each test file proves

| File | Proves |
|---|---|
| `test_auth.py`, `test_roles.py` | Login, tokens, first-user owner, last-owner rule, the role matrix per endpoint |
| `test_products_api.py` | Product list, filters, create and edit; `current_stock` can't be set directly |
| `test_inventory_service.py`, `test_inventory_batch.py` | Stock never negative, ledger correctness, all-or-nothing batches, **concurrency with 10 threads**, stale session copies |
| `test_cleaning.py`, `test_data_aggregate.py`, `test_seed.py` | Each cleaning rule, outlier capping, daily table, forecast cutoff, categories, synthetic plan, COPY seed |
| `test_simulation_reset.py` | Reset imports only history before D, starting stock, nothing leaks |
| `test_engine.py` | The pure replay: deliveries first, capped sales, partial fills, lost sales, no input mutation, policy hook |
| `test_replay.py` | DB runner, deliveries on the arrival day, commit per day, failure mid-advance, end of data |
| `test_jobs.py` | Job lifecycle, failure recording, startup recovery, concurrent advance returns 409 |
| `test_sales_api.py`, `test_sales_import.py` | Manual sales (409 when short, nothing written), filters and totals, CSV preview and confirm, each skip reason |
| `test_purchase_orders.py` | Every allowed and forbidden transition, approve is owner-only, supplier match, seeded lead time, promised vs actual arrival (late deliveries arrive after the promise), on order |
| `test_inventory_health.py` | Classification at every threshold boundary, formula edge cases |
| `test_analytics.py` | Cutoff, open-day averages, financial figures checked by hand, `daily_stock` from the replay |
| `test_basket.py` | Basket format, no future invoices, staleness, timeline invalidation, pruning, 409, roles |
| `test_forecast_features.py` | Planning calendar (and against the dataset's open days), panel, open-day lags, SBA, features and training rows ignore rows after the cutoff |
| `test_forecast_models.py` | Metrics and weekly WAPE, baselines never look past the origin, groups, ordered non-negative quantiles, closed days 0, selection and baseline fallback, a future demand shock changes nothing, chronological evaluation folds |
| `test_forecast_service.py` | Chaining after reset and advance, weekly retrain, lock handover (also when the follow-up fails), end-to-end leak test, reset cleanup, API roles, fold filtering |
| `test_decisions.py` | The pure formulas against hand calculations (the spec's example: safety stock 31.2, order 142), service levels, edge cases, explanation wording, the sampler (reproducible, reproduces p10/p50/p90, correlated days), stockout probability edges, risk thresholds, dead-stock actions and bundle partners, newsvendor quantity |
| `test_whatif.py` | Reproducible with a seed, more stock never means more stockouts, matches the replay engine's `simulate_day`, a late order, holding cost by hand, scenarios, the 4-option limit |
| `test_backtest.py` | Pure engine: metrics by hand (no orders; a fixed-threshold order and its delivery), totals, the starting-stock rule, lead-time draws, review days, **a strategy that peeks ahead and a forecast from the future are stopped**, tuning ignores test-period demand (×10), every strategy sees the same demand, the same orders give identical results, the order-up-to formulas by hand, ML fallback, forecast sets, grid edges, the summary text, walk-forward retrain days and **forecasts unchanged when later demand is ×100** |
| `test_backtest_service.py` | The job end to end (results per strategy and product, series, product table), identical demand, the forecast cache reused, **demand after the test period changes nothing**, roles, defaults, every period rule, forecast products only, one backtest at a time, product subsets, runs after today hidden, a job after a reset fails cleanly, the ordering cost in settings |
| `test_live_mode.py` | `get_today()` in both modes (the real date in India, not the UTC date), a missing business context fails loudly, the clock endpoint's mode fields, the live calendar, the switch (wipes business data, keeps users, deactivates demo accounts, stores settings), owner-only, typed confirmations and settings validation, one-way, advance / start date / replay blocked, refused while a job runs, the full reset (and its message without the dataset), cleared tables, **a sale at 00:30 India time counts on that day**, **live demand from recorded sales never past today**, currency labels, live store days, no hidden arrival for live orders, Go live, the nightly closing stock rebuilt from the ledger, the tick (after 2 AM, once per night), **forecast products need 90 days of history and ignore future sales**, settings changes, a short history not padded with empty days, What-If answering in the business currency |
| `test_onboarding_files.py` | Pure import helpers: CSV cells read as text with the spreadsheet's row numbers, semicolon and tab separators, xlsx equals CSV, unusable files rejected with a reason; the column suggestions (synonyms, close spellings, each column once) and mapping checks; **numbers** (₹1,200.50, Indian grouping, negatives, a decimal comma refused); **date formats**, including **ambiguous dates never guessed**, partial and unreadable; wide-format reshaping; templates map exactly |
| `test_onboarding.py` | The imports through the API: refused in simulation, roles, suppliers previewed then written, **missing required columns block**, a column used twice, products with opening stock as INITIAL movements and estimated (synthetic) costs, **a failed product import writes nothing**, xlsx and CSV give the same preview, **ambiguous dates block until a format is chosen**, the sales job (no stock change, future lines and bad prices refused, **a second import adds nothing**), **unknown SKUs skipped or created with both counts shown**, the wide layout, **a failed sales job writes nothing**, dataset rules off by default, templates import cleanly, readiness labels, evaluate (history needed, owner only), the wizard's steps |
| `test_decision_service.py` | The daily run (moving-average fallback, breakdown equals the pure formula), bundle partners from basket rules (and rules computed for a later day ignored), **future demand and future forecast sets change nothing**, list / status / roles, recalculate, dismiss, purchase orders grouped by supplier with the 200-line split, all or nothing, drafts counted the next day, clock busy, the alert lifecycle (deduplicated, more severe → unread, resolved), staff alerts, overdue deliveries, the job chain clock → forecasts → decisions, stale status, reset cleanup, the product view, the what-if API |

### Leak tests: the most important tests

The rule "never use data after today" is proven, not just stated:

1. Insert rows dated **after** today (in `historical_sales`, `sales`, `lost_sales` and `daily_stock`) that would change the answer.
2. Check that no API figure changes.
3. **Check the check:** temporarily remove the cutoff from the code and confirm the tests *fail*. This was done in Phases 2a, 2b, 3, 4 and 5. Forecasting re-applies the cutoff at every layer (SQL, panel, training rows, forecast origin, `fit`); removing the cutoffs made 5 unit tests and the end-to-end test (future `historical_sales` scaled ×100 must not change any p50) fail. In Phase 5 the moving-average demand has three layers (the SQL bound, the open-day filter and the reindex onto past open days): removing one or two still passed, removing all three made the future-demand test fail; removing the `forecast_date <= today` filter made the future-forecast test fail. In Phase 6, removing the `HistoryView` day check or the forecast-set check each made 2 backtest leak tests fail. In live mode L1, removing the cutoff from the demand query made the live demand test fail, and removing it from the forecast-product selection made the selection test fail (after the test was strengthened: its first version still passed).

---

## 18. Running, configuring and operating

### First-time setup

```bash
docker compose up -d db                       # PostgreSQL on :5433 (+ stockwise_test)
cd backend
py -3.11 -m venv .venv && .venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env                        # set JWT_SECRET_KEY
alembic upgrade head
python -m app.data.prepare                    # needs data/raw/online_retail_II.xlsx
python -m app.data.seed
uvicorn app.main:app --reload --port 8010
cd ../frontend && npm install && npm run dev  # http://localhost:5173
```

Log in as `manager@stockwise.example.com` / `demo12345`, or as the owner or staff equivalents.

### A typical session

1. Owner: Settings → choose a start date → type RESET → confirm.
2. Manager: advance +7 days, then look at Analytics → Inventory health and see the LOW products.
3. Manager: create a purchase order for a LOW product. Owner: approve it. Manager: mark it ordered, which shows the expected arrival.
4. Advance until the arrival date. The order becomes DELIVERED and the stock goes up.
5. Basket tab → Run now → open a product → "Frequently bought with".
6. Forecasts → pick a product → switch 7/14/30 days → read "Why this forecast?". Model performance → compare with the baselines; advance a week and watch live accuracy appear.
7. Recommendations → Reorder → open "Why?" on a row, move the service-level slider, tick a few rows from two suppliers → Create purchase orders → two DRAFT orders. Advance a day: those products are no longer suggested (the drafts count).
8. Alerts (bell in the top bar): stockout risks and "reorder now" per supplier. Order a product, mark it ordered and advance day by day; if the supplier is late, an "Overdue delivery" alert appears and resolves when it arrives.
9. What-If → pick a product → compare quantities and scenarios; the newsvendor option is added automatically.

### Configuration (`backend/.env`)

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://stockwise:stockwise@localhost:5433/stockwise` | App database |
| `TEST_DATABASE_URL` | `…/stockwise_test` | Test database (wiped by the tests) |
| `JWT_SECRET_KEY` | dev value | **Must be set** |
| `JWT_EXPIRE_MINUTES` | 480 | Token lifetime |
| `BCRYPT_ROUNDS` | 12 | Hashing cost |
| `CORS_ORIGINS` | Vite origins | Allowed browser origins |
| `SIM_START_DATE` | 2011-01-03 | Default start date |
| `STARTING_STOCK_DAYS` / `STARTING_STOCK_WINDOW_DAYS` | 14 / 90 | Starting stock rule |
| `SYNTHETIC_SEED` | 42 | Seed for all synthetic values |
| `JOB_WORKERS` | 2 | Job threads |
| `JOBS_RUN_INLINE` | false | Run jobs in the request (tests) |
| `IMPORT_MAX_BYTES` / `IMPORT_MAX_ROWS` | 2,000,000 / 5,000 | CSV import limits |
| `ONBOARDING_MAX_BYTES` / `ONBOARDING_MAX_ROWS` | 10,000,000 / 20,000 | Onboarding supplier and product files |
| `ONBOARDING_SALES_MAX_BYTES` / `ONBOARDING_SALES_MAX_ROWS` | 25,000,000 / 500,000 | Onboarding sales history files |
| `CURRENCY` | GBP | The simulation's currency (live mode uses `app_settings.currency`) |
| `ARTIFACTS_DIR` | `backend/artifacts` | Saved models and evaluation reports |
| `FORECAST_AFTER_CLOCK_JOBS` | true | Chain `forecast.generate` after every advance and reset |
| `LIVE_NIGHTLY_HOUR` / `LIVE_TICK_MINUTES` | 2 / 15 | Live mode: the nightly refresh runs at the first scheduler tick after this hour (business time zone) |
| `DECISIONS_AFTER_CLOCK_JOBS` | true | Chain `decisions.generate` after the forecasts (or after the clock job when there are none); tests turn it off except in `test_decision_service.py` |

### Typical timings (real data)

| Operation | Time |
|---|---|
| `prepare` | about 2 min the first time, then about 20 s |
| `seed` | about 45 s |
| Timeline reset | about 16 s |
| Advance 30 days | about 19 s |
| Analytics requests | 0.2–1.2 s |
| Basket job | about 14 s |
| Forecast job with retrain (train + forecast + SHAP) | about 25–43 s |
| Advance 1 day + forecasts (no retrain) | about 8 s |
| Reset + retrain | about 54 s |
| Forecast endpoints | about 0.3 s |
| Decisions job (4,697 products: load, simulate, store, alerts) | about 3–7 s |
| Advance 1 day + forecasts + decisions (no retrain) | about 15–20 s |
| Recommendation, alert, product decision and what-if requests | 0.01–0.15 s |
| `python -m app.ml.evaluate` (13 folds) | about 7 min |
| Backtest, short default at 3 Jan 2011 (100 products, retrain every 4 weeks, 45 forecast days, 11 fits) | about 5.5 min the first time, about 20 s from the cache |
| Backtest, standard periods, weekly retraining (92 forecast days and fits) | about 80 min the first time (92 fits), about 1–2 min from the cache (the replays take about 30 s) |
| Backtest requests (defaults, list, run, products, series) | 0.2–0.3 s |

### Troubleshooting

| Symptom | Cause and fix |
|---|---|
| API won't connect to the database | Docker isn't running: `docker compose up -d db` |
| 409 `clock_busy` | A clock job is running; wait for it. If the server crashed, restarting it recovers the lock |
| Settings shows default date 2011-01-01 | `backend/.env` has `SIM_START_DATE=2011-01-01`; change it to 2011-01-03 |
| Seed refuses to run | The database isn't empty; use `--reset` (users are kept) |
| Tests refuse to run | `TEST_DATABASE_URL` must end in `_test` |
| Basket rules marked stale | The clock moved since the last run; click Run now |
| Forecasts page empty after a reset | The forecast job is still running (see the clock widget), or it failed: check Settings → recent jobs |
| Model performance shows no evaluation | Run `python -m app.ml.evaluate` from `backend/`; folds appear once simulated today passes their end |
| 400 `model_missing` | The model file was deleted from `backend/artifacts/models/`; use Retrain now |
| Recommendations marked stale | Today moved without a decisions run (it failed, or chaining is off); click Refresh now |
| No bundle suggestions for dead stock | No valid basket run for this timeline; run it from Analytics → Basket, then Refresh now |
| Backtesting Lab says "not available yet" | Too little history before simulated today (56 tuning + 28 test days after 1 Mar 2010); advance the clock |
| A backtest run disappeared | Its test period ends after simulated today (the clock was reset earlier); it reappears when the clock passes it |
| The first backtest is slow | It trains the model for every week of the replay; later runs reuse the cached forecasts. Use "every 4 weeks" for a quick look |

### Version control

Version control is done by the developer manually (see CLAUDE.md). `data/raw/`, `data/processed/`, `*.parquet`, `.env`, `backend/artifacts/` (models, evaluation and backtest reports) and `node_modules/` are gitignored.

---

## 19. Design decisions and their reasons

| Decision | Why |
|---|---|
| A simulation clock that replays real data | Gives a realistic "today" with an honest past and a hidden future, so forecasts and strategies can be judged fairly |
| `historical_sales` (demand) separate from `sales` (what we sold) | The replay needs true customer demand as input; the business only sees what it could fill. The difference is lost sales |
| One stock-writing function, with row locks in id order | Stock can never go negative or drift from the ledger, even with concurrent requests; id order prevents deadlocks |
| Pure replay engine plus a separate DB runner | The rules exist once, are easy to test, and Phase 6 backtesting reuses them without the database |
| Commit after each simulated day | A failure never leaves a half-replayed day; the clock is always consistent |
| Clock lock claimed with one atomic UPDATE in the enqueue transaction | Two advances can never both start, and the second one fails fast with 409 |
| Basket job also takes the clock lock | "Today" can't change mid-run, so the stored `computed_for` is exact |
| `timeline_id` on the clock | Results from an old timeline can never be served after a reset |
| Starting stock = 14 days of demand | Realistic cover that forces reordering, so the decision tools matter |
| Forecast products chosen from pre-2011 sales only | Picking on the whole dataset would leak knowledge of future winners |
| Outliers capped, not removed | Big wholesale orders are real demand; capping limits distortion without inventing zeros |
| Cleaning rules as pure functions | Testable on their own, and reused by the CSV import |
| Gross profit at current synthetic cost | There is no cost history; this is labelled Synthetic |
| Open-day averages (`store_days`) | Saturdays and the Christmas closure would otherwise deflate every daily rate |
| Enums as VARCHAR + CHECK | Simple to migrate; still enforced by the database |
| Analytics in SQL inside the request; basket as a job | Aggregates are fast (< 1.5 s); FP-Growth isn't |
| Synthetic values seeded and labelled | Reproducible, and honest about what isn't real |
| Real PostgreSQL in tests | Locks and constraints behave exactly as in production |
| Forecast target from `historical_sales`, not `sales` | `sales` is capped by our simulated stock; training on it would teach the model our own stockouts |
| One global direct LightGBM model | Shares patterns across 100 products; direct horizons avoid compounding errors of a recursive loop |
| Baselines compared per group, with fallback | The model is used only where it wins; otherwise the simplest good rule |
| Selection on weekly WAPE | Daily WAPE rewarded a median forecast with −47% bias; orders depend on weekly totals |
| Test folds run once, after freezing | Tuning on the test period would make the results meaningless |
| Planned closed days from a calendar rule | The future isn't in `store_days`; every model predicts 0 on those days |
| Quantiles from scaled validation errors | Simple, honest, per group and lead; no extra models to train |
| SHAP computed in the job and stored | Requests stay fast; heavy work belongs in jobs |
| Follow-up jobs inherit the clock lock | Forecasts are made for exactly the day the advance ended on; nothing can move the clock in between |
| Evaluation folds hidden until they end in simulated time | The app must never reveal its own future |
| All decision formulas pure, in `services/decisions.py` | Unit-tested against hand calculations, every intermediate value shown to the user, and reusable by Phase 6 backtesting |
| Order quantity rounded up | The target is always reached; the spec's 141.2 becomes 142 |
| DRAFT purchase orders count in the inventory position | Accepting a suggestion stops it reappearing tomorrow |
| Moving-average fallback for non-forecast products | Every active product gets a decision; the explanation says which source was used |
| One demand sampler with correlated days for risk and what-if | The same uncertainty everywhere; independent days would make multi-day risks look far too certain |
| Promised vs hidden actual arrival | Without it deliveries could never be late, and OVERDUE_DELIVERY couldn't exist |
| REORDER_NOW once per supplier | Hundreds of per-product reorder alerts would drown the useful ones |
| Alerts keyed by condition and resolved, not deleted | A lasting condition is one alert; history stays visible |
| What-if and the slider in the request | Milliseconds of work; the heavy daily run stays a job |
| Backtests reuse `engine.simulate_day` through its policy hook | One set of replay rules for the live clock and the backtest, as CLAUDE.md requires |
| The same lead-time draws for every strategy (seed per product and order number) | Differences in results come from the strategy, not from luck with deliveries |
| s and Q in days of demand; one tuned setting per strategy | One setting works for products of every size; per-product tuning on one period would overfit |
| Tuning only on the tuning period, by total cost | The test period stays unseen, as in the forecast evaluation |
| Walk-forward retraining on a fixed calendar grid, cached | Honest (each forecast uses data up to its day only) and affordable (forecasts don't depend on costs or settings, so they are computed once) |
| Backtest periods end by simulated today; an offline CLI for the standard periods | The app never shows its own future; the full-year comparison is still available, like the forecast evaluation |
| Backtests don't take the clock lock | They read only the dataset and settings, and a full run can take half an hour |
| One `mode` flag, the same code for both modes | Every subsystem keeps working on live data; the differences (today, day boundaries, currency, calendar, demand table) sit behind the clock, the business context and the demand source |
| Live setup before Go live, inside LIVE mode | Imports need the real date and an empty database; recommendations wait until the data is complete |
| One-way switch; back only through a full reset | Mixing dataset rows with a business's rows would corrupt every figure |
| The business context in a context variable, loaded per request and per job | Day boundaries, money labels and the closed-day rule are needed in code without a database session; `get_today` refuses to answer in live mode without it |
| Live demand = recorded `sales` | There is no hidden future in a real business; the stockout limitation is the same as the dataset's |
| A nightly job instead of a cron trigger alone | A tick every 15 minutes handles missed nights and time-zone changes with one rule (once per business date, after 2 AM) |
| Demo accounts deactivated when going live | Their password is public |
| Imports send the file again at each step; only a confirmed sales file is stored, until its job ends | Nothing half-imported or forgotten is left in the database; previews are free to repeat |
| The user confirms every column mapping; ambiguous dates block the import | A wrong guess (3 April read as 4 March) would silently corrupt the history the forecasts learn from |
| Existing suppliers and SKUs are skipped, never overwritten; lines already imported are skipped | Importing a file twice is safe, and an import never changes data the business has already corrected by hand |
| Sales history does not change stock | Stock today is a fact the business enters with its products; replaying old sales against it would double-count |
| Unknown SKUs are skipped by default | Creating products from a sales file gives them no stock and an estimated cost; the user opts in and sees both counts |

---

## 20. Known limitations

1. **Sales are used as a proxy for demand.** The dataset only records what was sold; when the real shop was out of stock, demand is hidden. Forecasts built on it inherit this bias. This must be stated wherever forecasts appear.
2. **Lost revenue is an estimate.** It assumes the customer would have bought the full quantity at that price.
3. **Synthetic costs, suppliers and lead times.** Margins, holding costs and lead times are plausible, not real.
4. **Categories come from keywords**, so some products are misfiled (about 7% are "Other").
5. **Days of cover counts open days while lead times count calendar days,** which makes LOW slightly conservative.
6. **Gross profit uses today's cost for all past sales.**
7. **Dataset times are treated as UTC;** the dataset has no time zone. (Live mode uses the business's time zone.)
8. **Supplier dropdowns** load the first 100 suppliers (fine for 5).
9. **A harmless `httpx` deprecation warning** appears in tests.
10. **Forecasts are only about as good as a moving average** for regular products (they help on intermittent ones) and **understate demand** by about 10% on average. Phase 5 safety stock should allow for this.
11. **The p10–p90 range is too narrow in the autumn peak** (73% coverage on test vs the 80% target).
12. **The planning calendar is a rule**, so a one-off closure the shop never announced would still get a forecast.
13. **Only the 100 forecast products** get forecasts; the other products' decisions use a 28-open-day moving average.
14. **Safety stock assumes independent daily errors** (z × σ × √P). On this lumpy data σ is often several times the daily mean, so safety stocks are large; Phase 6 backtesting will measure the service level actually achieved.
15. **Decisions see only the end of a clock job,** so a 7- or 30-day advance doesn't raise alerts for conditions that came and went inside it. Advance one day at a time to watch them.
16. **Many alerts at the start of a timeline:** starting stock is only 14 days of demand, so on the default start about 560 products show a stockout-risk warning.
17. **The newsvendor quantity is generous** because leftovers carry over (only holding cost counts as overage); it is a reference, not an automatic order.
18. **Alert read state is shared** by the whole team, not per user.
19. **Backtests are simulations on proxy demand.** They replay recorded sales, so demand hidden by the real shop's own stockouts is missing, and all money figures rest on synthetic costs and lead times.
20. **Backtest cost model is simple:** each product is ordered separately at a fixed cost per order (£20 by default), with no minimum order quantities, shared deliveries, capacity limits or price breaks. Lost margin ignores lost customers.
21. **One setting per strategy for all products,** chosen by total cost on the tuning period; per-product or per-group tuning might do better for every strategy.
22. **The standard 2011 test period needs the clock at 9 Dec 2011** to appear in the app; at the default start the Lab offers a shorter, earlier test period, and the full-year result comes from the offline report.
23. **Live mode does not know lost sales:** with no replay, unmet demand is never recorded, so live forecasts learn only from what was sold.
24. **Live mode needs the server running at night** for the nightly refresh, and one API process (the scheduler lives in it).
25. **Changing the live currency only relabels amounts;** nothing is converted.
26. **A short live history gives noisy averages:** the moving average uses only the days recorded so far, and products with under 90 days of history get no ML forecast.
27. **Imports add, they don't update:** an existing supplier or SKU in an import file is skipped, so corrections to existing records are made on their pages.
28. **Estimated costs:** products imported without a cost get 60% of the price (labelled synthetic) until the real cost is entered, so profit, holding cost and backtests for them are estimates.
29. **A sales file without invoice numbers** gives market basket analysis nothing to work with, and duplicate lines can't be told apart from two real sales of the same amount.

---

## 21. Keeping this guide up to date

At the end of **every phase**, before the phase is reported done, update this guide:

1. **Header:** the "Covers" and "Last updated" lines.
2. **Section 2:** the status table.
3. **The relevant sections** for anything new or changed: new tables (section 7 and its migrations table), new services or subsystems (9–14, or a new section), new endpoints (section 15), new pages (section 16), new tests (section 17), new config (section 18), new decisions (section 19), new limitations (section 20).
4. **Section 22:** add a changelog entry.
5. **Facts must come from the code,** not memory. Exact figures (cleaning counts, synthetic values, thresholds) belong in `ASSUMPTIONS.md`; this guide explains them and links there.

---

## 22. Changelog by phase

### Live mode part 2 (L2): onboarding imports, readiness, evaluation, the wizard (2026-12-28)
- Added `onboarding_uploads` (migration 0009).
- Added the pure import helpers (`app/data/onboarding/`: files, fields, columns, values, wide, templates) and `services/onboarding_service.py`: inspect, preview and confirm for suppliers, products and sales history; column mapping, date-format detection that never guesses ambiguous dates, number cleaning, the wide layout, unknown SKUs (skip or create), the dataset cleaning functions reused; one transaction per import; the sales history through the `onboarding.import_sales` job.
- Added the readiness check (`services/readiness_service.py`) and "Evaluate on my data" (a backtest on the business's own history; live backtest periods end yesterday and split 60/40).
- Added the `/onboarding` endpoints and the Onboarding wizard page (live mode only); the Settings live-setup hint links to it.
- 584 tests (53 new).

### Live mode part 1 (L1): modes, the switch, the nightly refresh (2026-12-28)
- Added `simulation_state.mode`, `setup_complete`, `live_since` and the live business settings in `app_settings` (migration 0008).
- Added the business context (`core/business.py`, `services/business_service.py`), loaded per request and per job; calendar rules switchable in `ml/calendar.py`; the clock returns the real date in the business's time zone when live.
- One demand source (`services/demand_source.py`) for forecasting, decisions, basket analysis, backtesting and the calendar; day grouping in the business time zone; currency from the context.
- Added the workspace switch (`services/workspace_service.py`, `/workspace`), the nightly refresh (`services/live_service.py`, `live.nightly`, a scheduler tick) and the dataset reload job; simulation-only actions refuse in live mode; recommendations wait for Go live; live purchase orders have no hidden arrival.
- Live forecast products (top 100 with 90+ days of history); live open-day windows stop at the first recorded day.
- Frontend: the mode in the top bar, the Data mode card in Settings, money in the business currency.
- Currency labels: every API response, the What-If schemas, the SHAP price driver, the backtest summary text and the page labels follow the business currency (the What-If schemas used to accept only GBP).
- 531 tests (30 new).

### Phase 6a: Strategy backtesting (2026-12-26)
- Added `backtest_runs`, `backtest_results`, `backtest_forecasts` and `app_settings.ordering_cost` (migration 0007).
- Added the pure backtest engine (`simulation/backtest.py`) on top of `engine.simulate_day`'s policy hook, with three strategies, identical setup, tuning and test periods, metrics and the summary text; walk-forward forecasts (`ml/walk_forward.py`) with a database cache.
- Phase 5's moving-average fallback is now one shared function (`decisions.moving_average`).
- Added the `backtest.run` job, `/backtests` endpoints, the offline report (`python -m app.simulation.backtest_report`) and the Backtesting Lab page.
- Standard-period result (section 13.7): the fixed threshold had the lowest total cost because it places far fewer orders; without ordering costs ML was cheapest, and ML tied with the moving average.
- 501 tests (40 new).

### Phase 5: Decision engines, alerts and the what-if simulator (2026-12-26)
- Added `recommendations`, `alerts` and `purchase_orders.actual_arrival` (migration 0006). Purchase orders now have a promised and a hidden actual arrival date.
- Added the pure decision formulas (`services/decisions.py`): order-up-to reorder with safety stock, reorder point, a correlated demand sampler, stockout risk, dead-stock actions with bundle partners, newsvendor; and the what-if Monte Carlo (`simulation/whatif.py`).
- Phase 4 `fit()` now measures the error correlation per group.
- Added the `decisions.generate` job, chained after the forecasts on every advance and reset; alerts are created, updated and resolved by it.
- Added `/recommendations`, `/alerts`, `/what-if` and `/products/{id}/decision`; the Recommendations, Alerts and What-If pages, the alert bell, the dashboard's top alerts and at-risk products, and the product decision panel.
- 461 tests (63 new).

### Phase 4: Demand forecasting (2026-12-26)
- Added `model_runs`, `forecasts`, `product_forecast_stats`, `forecast_explanations` and `job_runs.parent_job_id` (migration 0005).
- Added the planning calendar, features, baselines, the global LightGBM model, per-group selection on weekly WAPE, p10/p50/p90, SHAP explanations and the rolling-origin evaluation CLI.
- Added job chaining with lock handover: forecasts are regenerated after every advance and reset, retrained weekly.
- Added the `/forecasts` endpoints, the Forecasts and Model Performance pages, and `docs/RUNNING.md`.
- Real result on 2011 test folds: about level with the moving average on weekly totals; better on intermittent products.
- 398 tests (50 new).

### Phase 3: Analytics and market basket analysis (2026-12-23)
- Added `store_days`, `daily_stock`, `association_rules` and `simulation_state.timeline_id` (migration 0004).
- Added the sales, financial, inventory health and seasonality analytics endpoints; market basket analysis as a background job.
- Rewrote the Dashboard; added the Analytics page with 5 tabs, "Frequently bought with" on product detail, and "Run now" in Settings.
- 348 tests (65 new).

### Phase 2b: Simulation clock, sales, purchase orders, jobs (2026-12-23)
- Added the pure replay engine and DB runner, timeline reset with day-D replay, and advances of 1, 7 or 30 days.
- Added the job system (APScheduler) with the clock lock and startup recovery.
- Added lost sales, manual sales, CSV import, the purchase order workflow and on-order quantities.
- Frontend: clock widget, Settings, Sales and import pages, purchase order pages.
- 283 tests (97 new).

### Phase 2a: Data pipeline and seeding (2026-12-18)
- Added the cleaning pipeline (8 rules plus outlier capping), Parquet outputs and the cleaning report.
- Added the seed: categories, synthetic suppliers and costs, 4,697 products, about 1M historical sales, demo users.
- Added timeline reset with starting stock, and the batch inventory function.
- 186 tests (72 new).

### Phase 1: Foundation (2026-12-17)
- Docker Postgres, FastAPI, the error format, JWT auth with roles, users, categories, suppliers, products, the stock ledger and a read-only clock.
- Frontend auth, layout, and the product, supplier and user pages.
- 114 tests.

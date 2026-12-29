# StockWise: data assumptions

This file records every assumption behind StockWise's data: how the real dataset is cleaned, which values are synthetic, and the known limitations.

The constants live in code:
- `backend/app/data/config.py` (cleaning)
- `backend/app/data/synthetic.py` and `backend/app/data/categories.py` (synthetic values)
- `backend/app/core/config.py` (simulation clock)

If you change one, update this file.

The figures below come from the current pipeline run, which is also stored in `data/processed/cleaning_report.json` and in the `data_import_runs` table.

## 1. Real data: UCI Online Retail II

- **Source:** `data/raw/online_retail_II.xlsx`, sheets "Year 2009-2010" and "Year 2010-2011". This covers transactions of a UK online gift retailer from 2009-12-01 to 2011-12-09.
- **Customers:** most customers are wholesalers. Prices are wholesale prices.
- **Currency:** all money is in **GBP**, the dataset's currency.
- **Timestamps:** invoice timestamps have no time zone. They are stored as **UTC**.

### Known limitation: sales are used as a proxy for demand

The dataset only records what was sold. On days when an item was out of stock, customers could not buy it, so recorded sales understate true demand. Forecasts and stockout estimates built on this data inherit that bias. This must be said wherever forecasts are shown or explained.

## 2. Cleaning rules

Run with `python -m app.data.prepare`. Rules run in this order. Each removed row is counted under the **first** rule that removes it, so the counts add up.

| # | Rule | What it removes | Rows | Units* |
|---|------|-----------------|-----:|------:|
| 1 | `overlapping_sheets` | The two sheets both contain 2010-12-01 to 2010-12-09 (1,088 invoices). The copy in the later sheet is dropped. | 22,523 | 182,448 |
| 2 | `missing_fields` | Lines missing an invoice, stock code, quantity, date or price. A missing customer id is allowed. | 0 | 0 |
| 3 | `cancelled_invoices` | Invoice number starts with "C". | 19,165 | 1 |
| 4 | `non_product_codes` | See below. | 4,921 | 25,737 |
| 5 | `non_positive_quantity` | Quantity ≤ 0 (returns, damages, write-offs). | 3,347 | 0 |
| 6 | `invalid_price` | Price below £0.01 (zero, negative, or rounding artefacts such as £0.001). | 2,550 | 242,794 |
| 7 | `duplicate_lines` | Exact duplicate lines (every field identical). The first copy is kept. | 11,731 | 33,896 |
| 8 | `cancelled_originals` | See below. | 6,236 | 406,663 |

\* Units counted on positive-quantity lines only.

**Result:**
- Raw data: 1,067,371 rows (11,672,570 units).
- After the removal rules: 996,898 rows (10,485,510 units after outlier capping).
- 4,697 products and 39,244 invoices remain.

**Non-product codes (rule 4).**
- A real product has a code of 5 digits followed by up to 2 letters, matched by `^\d{5}[A-Z]{0,2}$` (e.g. `85123A`, `15056BL`).
- Every other code is treated as a non-product: POST, DOT, M, C2, D, S, BANK CHARGES, AMAZONFEE, ADJUST, B, CRUK, PADS, TEST001, gift vouchers `GIFT_0001_*`, and dotcom codes `DCGS*`.
- A line is also removed when its description names a fee or an adjustment, even if its code looks valid. The description terms are: POSTAGE, CARRIAGE (alone), NEXT DAY CARRIAGE, MANUAL (alone), DISCOUNT, BANK CHARGES, SAMPLES, ADJUST/ADJUSTMENT, AMAZON FEE, TEST (alone), TEST PRODUCT, GIFT VOUCHER, CRUK COMMISSION.
- The patterns are anchored so that real products such as "FRENCH CARRIAGE LANTERN" and "CARRIAGE CLOCK" are kept.
- A few rarely sold real items with non-standard codes are also excluded (`DCGS…` and `SP1002`, together under 300 rows).
- The report lists every excluded code (97 codes) with its description, rows and units.

**Cancelled originals (rule 8).**
- Removing cancellation lines alone would leave the original orders in the data and count them as demand.
- So a positive line is also removed when a later cancellation has the same customer, stock code and exact quantity.
- Matching is one-to-one: each cancellation removes the most recent unmatched original before it.
- Lines without a customer id and partial cancellations are not matched.
- This rule removes, for example, the cancelled 80,995-unit "PAPER CRAFT, LITTLE BIRDIE" order and the 74,215-unit "MEDIUM CERAMIC TOP STORAGE JAR" order.

### Outlier quantities (capped, not removed)

- **Rule:** a line is an outlier when its quantity is above `max(20 × the product's 95th-percentile line quantity, 500)`.
- **Handling:** the line is **capped** to that threshold. The original value is kept in `historical_sales.original_quantity`, and `was_capped` is set.
- **Why the 95th percentile rather than the median:** some wholesale customers regularly order hundreds of units at once. That is normal behaviour for this dataset, not an anomaly. A median-based rule flagged those regular buyers (up to 20 lines per product). With this rule, no product has more than 3 lines flagged.
- **Result:** 259 lines capped, removing 295,521 units. Example: one invoice ordered 12,960 "SET/6 WOODLAND PAPER PLATES", which was capped to 1,415.

### Descriptions

Each stock code gets one canonical name:
1. Descriptions are normalised: upper-cased, whitespace collapsed.
2. The most frequent normalised description wins.
3. Ties go to the most recently used description.

### Daily sales table (`data/processed/daily_sales.parquet`)

- One row per product per calendar day, from the product's **first sale** to 2011-12-09, with missing days filled as 0.
- Days before a product's first sale are not included, so a product launch doesn't look like weeks of zero demand.
- `store_open` is false on the 135 days with no transactions in the whole dataset:
  - 104 Saturdays (the shop almost never trades on Saturdays).
  - Christmas closures.
  - UK bank holidays.
- Forecasting should treat those zeros differently from days when the shop was open and nobody bought.

### Forecast products

- `Product.is_forecast_product` marks the **top 100 products by units sold before 2011-01-01**, measured after cleaning.
- Sales on or after 2011-01-01 are **not** used. That way the choice of which products to forecast carries no information from the simulated period. Selecting on the whole dataset would favour products that we already "know" will sell well later.
- Units sold before the cutoff range from 9,088 to 61,986 across the 100 selected products.

### Other product master data

- `unit_price` is the median line price of the product over the whole dataset, rounded to pence.
- This is treated as static catalogue data (a list price). It is not used as a demand signal.
- `historical_sales.unit_price` keeps each line's real price.

## 3. Synthetic data (fixed random seed 42)

The dataset has no costs, suppliers, lead times or stock levels, so these are generated. All of them come from one generator seeded with `SYNTHETIC_SEED = 42`, so re-seeding reproduces the same values. They are marked as synthetic in the database (`suppliers.is_synthetic`, `products.is_synthetic_cost`, `app_settings.holding_cost_is_synthetic`) and labelled "Synthetic" in the UI.

### Categories (derived, not synthetic)

- Categories are derived from description keywords (`backend/app/data/categories.py`).
- The first matching rule wins, in this order: Christmas, Bags, Candles & Lighting, Jewellery & Accessories, Party & Gifts, Stationery & Cards, Toys, Games & Crafts, Garden & Outdoor, Kitchen & Dining, Storage, Home Decor. Anything else is "Other".
- About 7% of products end up in "Other".
- This is a simple heuristic, and some products will be misfiled.

### Suppliers and lead times

- There are 5 fictional suppliers. Each category is bought from exactly one of them.
- Mean lead time is an integer from 2 to 10 days.
- Lead time variability (standard deviation) is the mean × a random fraction between 0.10 and 0.30.

| Supplier | Categories | Mean lead time | Std |
|----------|------------|---------------:|----:|
| Supplier A - Seasonal & Party | Christmas, Party & Gifts | 9 days | 2.4 |
| Supplier B - Kitchen & Storage | Kitchen & Dining, Storage | 7 days | 1.3 |
| Supplier C - Home & Lighting | Home Decor, Candles & Lighting | 6 days | 1.3 |
| Supplier D - Bags & Accessories | Bags, Jewellery & Accessories, Stationery & Cards | 4 days | 0.5 |
| Supplier E - Toys, Garden & General | Toys, Games & Crafts, Garden & Outdoor, Other | 9 days | 2.0 |

Supplier emails use the reserved `example.com` domain.

### Unit costs

`unit_cost = unit_price × the category's cost factor`, rounded to pence, with a minimum of £0.01. Each category's factor is drawn once, uniformly between 0.55 and 0.70:

| Category | Factor | | Category | Factor |
|----------|-------:|-|----------|-------:|
| Christmas | 0.67 | | Toys, Games & Crafts | 0.66 |
| Bags | 0.62 | | Garden & Outdoor | 0.67 |
| Candles & Lighting | 0.68 | | Kitchen & Dining | 0.57 |
| Jewellery & Accessories | 0.65 | | Storage | 0.62 |
| Party & Gifts | 0.56 | | Home Decor | 0.61 |
| Stationery & Cards | 0.70 | | Other | 0.69 |

### Holding cost

The holding cost rate is **20% of unit cost per year**. It is stored in `app_settings.holding_cost_rate`.

### Demo users

The seed creates one demo user per role, all with the password `demo12345` (change it with `--demo-password`):
- owner@stockwise.example.com
- manager@stockwise.example.com
- staff@stockwise.example.com

## 4. Simulation clock and starting stock

- **What the clock date means:** when the clock shows date D, day D has been replayed (an end-of-day view).
- **Default start date:** 2011-01-03, a Monday. The shop had no transactions that day (the Christmas closure ended on 2011-01-04), so the first replayed day has no sales.
- **Setting the start date to D starts a new timeline:**
  - It deletes all sales, lost sales, purchase orders and stock movements (including manual sales and CSV imports).
  - It copies dataset history **strictly before D** into `sales` (source IMPORTED).
  - It sets starting stock.
  - It replays day D itself (see section 5).
  - Nothing on or after D is visible to the app until the clock reaches it.
  - Users, products, suppliers and settings are kept.
- **Starting stock:** `ceil(14 × average daily units over the 90 calendar days before D)` per active product, recorded as INITIAL stock movements.
  - Products with no sales in those 90 days start at 0.
  - Calendar days are used, including days the shop was closed. So "14 days" means two calendar weeks of cover.
- **Allowed start dates:** from the first data day + 90 days (so a full window exists) to the last data day.

## 5. Daily replay (Phase 2b)

The replay code is in `backend/app/simulation/` (`engine.py` is pure; `db_runner.py` loads and saves). Phase 6 backtesting will reuse the same engine.

- **Order within a day:**
  1. Purchase orders that are ORDERED with an expected arrival on or before the day are received first (DELIVERY movements dated at midnight UTC).
  2. The day's dataset demand lines (`historical_sales`) are processed in time order. Each line takes `min(stock, quantity)`. Partial fulfilment is allowed.
  3. The unfilled remainder of a line is recorded in `lost_sales`.
- **Demand comes from `historical_sales`,** which holds what customers actually bought. Replayed sales are written to `sales` with source SIMULATED, at the dataset's price and time.
- **Inactive products are skipped.** Their demand is neither sold nor counted as lost.
- **Manual sales and CSV imports** reduce the same stock, so they can cause later replayed demand to be lost.
- **Each day is committed on its own.** If an advance fails part-way, the clock stays on the last completed day.
- **Advance steps** are 1, 7 or 30 days. An advance stops at the last day of the data.
- **Ordering policy hook:** the engine accepts an ordering policy (currently a no-op). The live clock never places orders by itself; purchase orders are created by users.

### Lost sales are an estimate

`lost_revenue = unfilled quantity × the dataset's unit price`. This assumes the customer would have bought the full quantity at that price had the item been in stock. In reality some customers would wait, substitute or buy less. Lost sales are labelled "Estimated" in the API and UI.

With no purchase orders, stock runs out after the 14-day starting cover. That is expected: replenishment comes from purchase orders (and, in later phases, from the reorder engine).

## 6. Purchase orders

- **Statuses:** DRAFT → APPROVED → ORDERED → DELIVERED. DRAFT, APPROVED and ORDERED can also go to CANCELLED. Every change is recorded in `purchase_order_events` with the simulated time.
- **Roles:** inventory managers and owners create, edit (drafts only), mark ordered, mark delivered and cancel. Only owners approve.
- **Items** must be active products whose supplier is the order's supplier. Unit cost defaults to the product's (synthetic) unit cost.
- **Lead time (synthetic):** "Mark ordered" draws `max(1, round(Normal(supplier mean, supplier std)))` days, with a generator seeded by `[SYNTHETIC_SEED, purchase order id]`, so the same order always gets the same lead time. Since Phase 5 the supplier **promises** `expected_arrival = simulated today + ⌈mean⌉`, and the drawn lead time sets the hidden `actual_arrival` (see §11).
- **Delivery:** the replay receives the order on its actual arrival day (late or early against the promise). A manager can also "Mark delivered" earlier, which receives everything at the simulated current time.
- **On order** for a product = quantities on APPROVED and ORDERED orders.

## 7. Manual sales and CSV import

- **Manual sales** (any role) use the product's list price and the simulated current time, with invoice numbers `MAN-000001`, `MAN-000002`, … A sale with several lines is all-or-nothing: if any product lacks stock, nothing is saved (409).
- **CSV import** (managers): same columns as the dataset (`Invoice, StockCode, Quantity, InvoiceDate, Price`; optional `Description, Customer ID, Country`).
  - The dataset's row cleaning rules are applied, except the sheet-overlap rule. Outlier capping is not applied to imports.
  - A row is also skipped when its stock code doesn't match an active product's SKU (case-insensitive), when it is dated before the timeline start or after simulated today, or when stock runs out (rows are applied in date order).
  - Preview saves nothing. Confirm re-checks the file under row locks and imports only the valid rows.
  - Imported rows keep their own date in `sales` (source IMPORTED). Their stock movement is dated at the simulated current time, because stock can't change in the past.
  - Limits: 2 MB and 5,000 rows per file.

## 8. Analytics (Phase 3)

- **Cutoff:** every figure uses data up to the end of simulated today. A `date_to` after today is clamped to today.
- **Sources:** sales and revenue come from the `sales` table (IMPORTED, SIMULATED and MANUAL rows: what the business
  actually sold) plus `lost_sales`. Analytics never read `historical_sales`.
- **Open days (`store_days`):** a day is open when the dataset has at least one transaction that day (rebuilt by the
  seed; migration `0004` backfills it). Days missing from the table count as open. Saturdays and the Christmas
  closure are closed. Every per-day average divides by open days only; charts show closed days as gaps.
- **Default period:** the last 90 days up to today. Growth compares with the previous period of the same length.
- **Gross profit** = revenue − units × the product's **current** synthetic `unit_cost` (there is no cost history).
  Margin = gross profit / revenue. Both are labelled Synthetic.
- **Inventory value** = stock × synthetic unit cost. Today's value uses live stock; earlier dates use `daily_stock`.
- **`daily_stock`:** the closing stock of every product for each completed day of the timeline, written by the replay
  at the start of the next day (today's value is the live stock). There are no snapshots before the timeline start.
- **Holding cost** for a period = Σ daily inventory value × holding cost rate (20%, synthetic) / 365, over the days
  that have snapshots. The annual estimate = today's inventory value × rate.
- **Capital in slow-moving stock** = inventory value of products currently classed DEAD or OVERSTOCKED.
- **Lost revenue** = lost units × list price (an estimate; see section 5).
- **Seasonality** defaults to all history up to today (including imported history before the timeline start).
  The heatmap shows revenue per open day for each weekday × month. The pre-Christmas peak is the share of the year's
  revenue earned in September–November.

### Inventory health (as of today, active products)

| Measure | Definition |
|---|---|
| Average daily sales | units sold over the last **28 open days** / number of those open days |
| Days of cover | current stock / average daily sales (none when there were no sales) |
| Sell-through | units sold / (units sold + current stock), over the last 28 open days |
| Turnover ratio | units sold over the last 90 calendar days (limited to the timeline, since earlier stock is unknown) / average stock, annualised (none with less than 14 days of history) |
| Stockout days | open days in the last 28 with zero closing stock |

Status, checked in this order:

1. **DEAD:** no demand (sales + lost sales) in the last **90 open days**.
2. **LOW:** stock is zero, or days of cover is below the supplier's mean lead time + the product's review period
   (stock would run out before a new order could arrive).
3. **OVERSTOCKED:** stock but no recent sales, or days of cover above **90**.
4. **HEALTHY:** everything else.

Days of cover counts open days while lead time counts calendar days, which makes LOW slightly conservative.
The thresholds live in `backend/app/services/inventory_health.py`.

## 9. Market basket analysis

- **Baskets** are invoices from `historical_sales` (customer demand, not limited by our stock) with `sold_at` in the
  **365 days** up to the end of simulated today. Nothing after today is read.
- Only products appearing in at least **30 invoices** in that window are mined, to keep FP-Growth fast. Support is
  still measured against **all** invoices in the window, including those left with no kept product.
- Defaults: min support 0.01, min confidence 0.2, min lift 1.2, at most 3 items per rule, at most 2,000 rules kept
  (highest lift first). All can be changed per run within validated limits.
- The job holds the clock lock, so the clock can't advance or reset while it runs. Results are stored in
  `association_rules` with the job id and the date they were computed for; the last 5 runs are kept.
- Rules are **stale** once today moves past their date; they are never shown if computed for a date after today, or
  for a previous timeline (`simulation_state.timeline_id` increases on every reset, which also deletes all rules).
- Runs happen only on demand ("Run now"), not automatically after each advance.


## 10. Demand forecasting (Phase 4)

### What is forecast, and from what
- **Products:** the 100 forecast products (`is_forecast_product`, chosen from sales before 2011-01-01), active only.
- **Target:** daily customer demand = units in `historical_sales` per product per (UTC) day. **Not** the `sales` table:
  that one is capped by our simulated stock, so during a simulated stockout it would record less than customers
  wanted, and a model trained on it would learn to forecast our own stockouts.
- **Known limitation:** `historical_sales` is itself what the real shop sold. When the real shop was out of stock,
  demand is hidden there too. This is shown on every forecast page.
- **Cutoff:** every query, feature and training row stops at the end of the cutoff day (simulated today, or an
  evaluation origin). Nothing later is read.

### Open and closed days
- History: a day is closed if `store_days.is_open` is false (Saturdays and the Christmas closure in the dataset).
  Features and training use **open days only**; closed days are not zeros in the series.
- Future: closed days come from a planning calendar, because `store_days` only knows the past:
  **Saturday, England bank holidays (`holidays` library), Easter Sunday, and 24 Dec – 3 Jan**. Every model
  forecasts **0** on those days, and they are left out of all scores.

### Features (`app/ml/features.py`), all known at the forecast origin
| Feature | Definition |
|---|---|
| Lags | demand 1, 7, 14 and 28 open days back |
| Rolling means and stds | over the last 7, 14 and 28 open days |
| Same weekday | mean of the last 4 same-weekday open days |
| Level | mean over the last 90 open days; with a floor of 0.5 this is the product's **scale** |
| Intermittency | share of zero-demand open days in the last 180 open days; open days since the last sale |
| History | open days since the product's first sale |
| Price | average price over 28 open days; change vs the 90-day average |
| Calendar (target day) | day of week, month, ISO week, days until Christmas, pre-Christmas flag (1 Sep – 23 Dec), bank holiday within ±3 days |
| Category, horizon | category id (categorical); days ahead, capped at 30 |

Demand-like features and the target are divided by the scale, so one model fits fast and slow products; rows are
weighted by the scale.

### Models (`app/ml/forecast.py`)
| Model | Rule |
|---|---|
| `moving_average` | mean of the last 28 open days, flat |
| `seasonal_naive` | demand on the same weekday 1 week back (2, 3 … weeks back beyond 7 days, never after the origin); the 28-day mean if that day was closed |
| `sba` | Croston's method with the Syntetos–Boylan correction, smoothing 0.1 |
| `lightgbm` | one **global, direct, multi-horizon** LightGBM model for all products: horizon is a feature, so each day ahead is predicted directly from origin features (no recursion, so errors don't feed on themselves) |

LightGBM settings (fixed, seeded, deterministic): learning rate 0.05, 31 leaves, min 100 rows per leaf, feature and
bagging fraction 0.8, L2 1.0, 300 rounds, seed 42. Training origins every 3rd open day with at least 56 open days of
history; targets are open days within 30 days and on or before the cutoff. The **only** tuned setting is the loss,
`l1` or `tweedie` (variance power 1.2).

### Product groups (recomputed at every cutoff)
| Group | Rule (checked in this order, last match wins) |
|---|---|
| fast | mean ≥ 40 units per open day over the last 180 open days |
| intermittent | zero-demand share ≥ 30% over the last 180 open days |
| new | fewer than 56 open days of history (always uses the moving average) |
| slow | everything else |

### Model selection (validation only)
- Inside every training run, two inner validation folds at origins **30 and 60 days before the cutoff** score every
  model on the following 30 days (all within the cutoff; LightGBM is retrained at each origin, once per loss).
- **Selection metric: weekly WAPE.** For each product, forecast and actual are summed per week ahead (days 1–7,
  8–14, 15–21, 22–28), then WAPE = sum |error| ÷ sum actual.
- **Why weekly, not daily:** daily demand here is very lumpy, and daily WAPE rewards forecasting the daily *median*,
  which is far below the mean. On the validation folds, selecting on daily WAPE gave a model with **−47% bias**
  (forecasting about half the real demand) that was worse than the moving average on 7- and 30-day totals. Orders
  are placed for a week or more, so weekly totals are what matter. This was found and changed on validation folds
  only, before the test folds were ever run.
- The loss with the lower weekly WAPE is kept; then each group uses the model with the lowest weekly WAPE, so a
  group falls back to a baseline when LightGBM doesn't beat it. Daily WAPE, MAE and bias are reported too.

### Uncertainty
- p50 is the selected model's forecast. p10 and p90 add the 10th and 90th percentiles of that model's
  **validation errors divided by scale**, per group and lead window (1–7, 8–14, 15–30 days), times the product's
  scale. Fewer than 30 errors: the group's pooled band, then all groups', then ±0.5 × scale.
- Clipped so that 0 ≤ p10 ≤ p50 ≤ p90.
- Each product's **daily error std** (validation errors, at least 10; otherwise the group's median relative spread
  × scale) is stored in `product_forecast_stats` for Phase 5 safety stock.

### Retraining and storage
- `forecast.generate` runs after **every** clock advance and reset (chained onto the clock job, keeping the clock
  lock). It retrains when the current model is **7 or more simulated days** old (or missing), then stores today's
  30-day forecasts and SHAP explanations. `POST /forecasts/train` retrains on demand.
- Models are saved to `backend/artifacts/models/` (gitignored); the last 3 are kept. A reset deletes the timeline's
  models and forecasts; offline evaluation reports are kept.

### Offline evaluation (`python -m app.ml.evaluate`)
- Rolling origin, never shuffled. Each fold trains on data up to its origin (selection included) and is scored on
  the next 30 days.
- **Validation folds:** 8 origins every 28 days from 2010-09-08 to 2011-03-23. Used while designing the method.
- **Test folds:** 5 origins 2011-07-20, 08-17, 09-14, 10-12, 11-09 (the last ends 2011-12-09, the end of the data).
  Run **once**, after the method was frozen; nothing was changed afterwards.
- 2010 folds carry some selection bias (the products were picked on 2010 sales); 2011 test folds do not.

Results of the report from 2026-12-26 (all products; WAPE lower is better; bias negative = forecasts too low):

| Split | Model | Weekly WAPE | Daily WAPE | MAE (units/day) | Bias | 7-day total WAPE | 30-day total WAPE |
|---|---|---|---|---|---|---|---|
| Validation | StockWise (selected) | **0.637** | 0.921 | 48.0 | −21.9% | **0.607** | 0.498 |
| Validation | LightGBM | 0.661 | **0.893** | **46.6** | −34.9% | 0.640 | 0.554 |
| Validation | Moving average | 0.682 | 1.030 | 53.7 | −0.1% | 0.628 | **0.477** |
| Validation | Seasonal naive | 0.865 | 1.311 | 68.3 | +6.2% | 0.775 | 0.742 |
| Validation | SBA | 0.773 | 1.107 | 57.7 | +4.8% | 0.709 | 0.571 |
| Test | StockWise (selected) | 0.570 | 0.902 | 42.8 | −10.3% | 0.496 | 0.436 |
| Test | LightGBM | 0.565 | **0.869** | **41.3** | −18.9% | **0.488** | 0.452 |
| Test | Moving average | **0.564** | 0.909 | 43.2 | −11.0% | 0.520 | **0.413** |
| Test | Seasonal naive | 0.710 | 1.198 | 56.9 | −0.6% | 0.655 | 0.601 |
| Test | SBA | 0.682 | 1.022 | 48.5 | −0.6% | 0.637 | 0.528 |

p10–p90 coverage (target 80%): 78.6% on validation, **72.9% on test** (the ranges are too narrow in the
autumn peak). Per-group test results: LightGBM helps clearly on **intermittent** products (weekly WAPE 0.647 vs
0.713 for the moving average); on **fast** and **slow** products the moving average is as good or slightly better
on weekly totals. No product was "new" in the test folds.

## 11. Decision engines, alerts and the what-if simulator (Phase 5)

All formulas are pure functions in `backend/app/services/decisions.py` (and `app/simulation/whatif.py`), unit-tested against hand calculations. "Today" is the simulated today; nothing after it is read (forecast sets made after today, `historical_sales` after today and basket runs computed for a later day are all ignored, and tests prove it).

### Demand used by the decisions
- **Forecast products:** the latest stored forecast set made on or before today (p10/p50/p90 for the next 30 days; closed days are 0). σ is the product's `daily_error_std` from Phase 4.
- **Every other active product:** the **moving average** of demand (`historical_sales`) over the last **28 open days**, applied to the planned open days ahead; σ is the standard deviation of those 28 days. Explanations say "28-day moving average … (this product has no forecast model)".
- Demand is sales in the dataset, so it is understated wherever the shop ran out (the known limitation; shown on every page that uses it).

### Reorder (order-up-to, periodic review)
| Quantity | Formula |
|---|---|
| Lead time L | supplier's average lead time, rounded **up** to whole days (at least 1) |
| Protection period P | L + review period R (product's `review_period_days`, default 7) |
| z | `scipy.stats.norm.ppf(service level)` (product's `service_level`, default 0.95) |
| Safety stock | z × σ × √P (floored at 0) |
| Target | forecast p50 summed over the next P days + safety stock |
| Inventory position | stock + on order (APPROVED + ORDERED) + **in draft** (DRAFT purchase orders) |
| Order quantity | max(0, ⌈target − inventory position⌉) |
| Reorder point | demand over L + z × σ × √L; "below reorder point" when stock + on order is under it |

- Worked example (a test): stock 80, on order 10, L = 3, R = 7, forecast 200 over 10 days, σ = 6, 95% → z = 1.645, safety stock = 1.645 × 6 × √10 = 31.2, target 231.2, order ⌈231.2 − 90⌉ = **142** (the spec's "about 141" is the unrounded 141.2; we round up so the target is always reached).
- DRAFT orders count so the same order isn't suggested again the next day.
- **Assumption:** √P treats each day's forecast error as independent (textbook). Lumpy products therefore get large safety stocks (σ is often several times the daily mean in this dataset). Phase 6 backtesting will measure the service level actually achieved.

### Shared demand sampler (stockout risk and what-if)
- 2,000 paths per product, generator seeded with **42 + product id** (same inputs → same answer).
- Each day is a **split normal**: below p50 the spread is (p50 − p10)/1.2816, above it (p90 − p50)/1.2816, so the stored p10/p50/p90 are reproduced. Without quantiles (moving average) it is symmetric with σ. Negative draws are cut to 0; closed days stay 0.
- Days are linked by one shared factor with correlation **ρ**, because forecast errors come in streaks. ρ is measured per product group in Phase 4 `fit()` from the validation residuals (weekly sums vs daily variance) and stored in the model run's metrics as `error_correlation`; the default **0.3** is used until a model with that metric exists. Measured on the real data (model trained to 2011-01-03): all 0.083, fast 0.125, slow 0.084, intermittent 0.038. Moving-average products use the "all" value.

### Stockout risk
- Paths over the next **L** days (the earliest a new order could arrive). Day by day: purchase orders already ORDERED arrive on their promised day (overdue ones tomorrow), then demand is filled from stock (the replay engine's rules).
- Probability = share of paths with any unmet demand. Expected lost units and lost revenue (at list price) are reported too.
- Levels: **HIGH** ≥ 50%, **MEDIUM** ≥ 20%, **LOW** below. STOCKOUT_RISK recommendations are created for HIGH and MEDIUM.
- Days of cover = stock ÷ average forecast daily demand (calendar days, closed days included as 0 demand).

### Dead stock
- Considered when stock > 0 and the Phase 3 health status is **DEAD** (no demand in the last 90 open days) or **OVERSTOCKED** (more than 90 open days of cover).
- Action: DEAD with a bundle partner → **BUNDLE**; DEAD without → **DISCOUNT**; OVERSTOCKED → **STOP_REORDERING**.
- Bundle partner: a one-to-one association rule from the latest valid basket run (same timeline, computed for today or earlier), in either direction, whose other product is a **fast seller** (top 20% of active products by demand, sold + lost, in the 90-open-day window); highest lift wins. No basket run → no partner.
- Also shown: days since the last sale, sell-through, the 30-day forecast, excess units (stock − 30-day forecast) and value tied up (stock × synthetic unit cost).

### Recommendations and alerts
- Job `decisions.generate` runs after the forecasts on **every** clock advance and reset (chain: clock job → `forecast.generate` → `decisions.generate`, holding the clock lock; straight after the clock job when there are no forecast products), and on demand (`POST /recommendations/refresh`). It takes about 3–7 s for the 4,697 products.
- OPEN recommendations are replaced on each run. Accepted or dismissed ones stay; a product decided today is not offered the same type again until tomorrow.
- Decisions see the state **at the end** of a clock job: a 7- or 30-day advance does not raise alerts for conditions that came and went inside it.
- Alerts (one row per condition, keyed, so they are updated rather than duplicated; resolved when the condition clears):
  | Type | When | Severity |
  |---|---|---|
  | STOCKOUT_RISK | per product with HIGH risk | CRITICAL if out of stock, else WARNING |
  | REORDER_NOW | **one per supplier**, when any of its products is below its reorder point | WARNING |
  | DEAD_STOCK | per product with health status DEAD | INFO |
  | OVERDUE_DELIVERY | per ORDERED purchase order past its promised date | WARNING |
- An alert that gets more severe becomes unread again. Read state is shared by the team. Sales staff see STOCKOUT_RISK alerts only.
- "Create purchase orders" turns selected OPEN reorder recommendations into **DRAFT** orders, one per supplier, split at **200** lines, in one transaction (all or nothing; refused while the clock runs). Quantities can be changed first.

### Purchase order arrival (changed in Phase 5)
- "Mark ordered" now stores the supplier's **promised** date, `expected_arrival = today + ⌈average lead time⌉`, and a hidden **actual** date, `actual_arrival = today + drawn lead time` (the Phase 2b draw, seeded by `[SYNTHETIC_SEED, purchase order id]`). The replay delivers on the actual date, so a delivery can be late (OVERDUE_DELIVERY) or early. Orders from before migration 0006 have actual = expected.

### What-if simulator
- Inputs: product, 1–4 order quantities, planning period 7–30 days (default 14), demand scenario (pessimistic −20%, expected, optimistic +20%, or custom −90% to +300%), lead time (default the supplier's rounded-up average; 7 days without a supplier), unit cost (default synthetic), price, holding cost rate (default `app_settings`, 20% a year).
- Same sampler and seed as the stockout risk; the scenario scales the same paths, so scenarios compare like with like.
- The new order arrives after the lead time (on day 1 with lead time 0; never within the period if the lead time is longer). Existing ORDERED purchase orders arrive on their promised dates.
- Per option: revenue and gross profit (mean, p10, p90), stockout probability, expected lost, sold and leftover units, fill rate, holding cost (closing stock × unit cost × rate / 365, every day), capital invested (quantity × unit cost).
- Gross profit = revenue − cost of units sold − holding cost. **Leftover stock carries over** (it isn't written off).
- **Newsvendor option:** critical ratio Cu / (Cu + Co) with Cu = price − cost and Co = holding cost of one unit over the period; order up to that quantile of total demand (rounded up) minus the stock available and arriving. Because leftovers carry over, Co is small and the ratio is usually close to 1, so the newsvendor quantity is generous; it is a reference point, not an automatic decision.
- Runs inside the request (a few milliseconds); nothing is stored.

## 12. Strategy backtesting (Phase 6)

All figures here are **simulated**: real recorded demand is replayed, but stock, orders and deliveries are simulated, and costs and lead times are synthetic. Sales stand in for demand, so demand hidden by the real shop's own stockouts is missing.

### Setup (identical for every strategy)
- Products: the forecast products (all 100 by default, or a chosen subset). The ML model is always trained on all 100.
- Starting stock at the start of each period: `ceil(14 × units demanded in the 90 days before / 90)` (the Phase 2a rule), nothing on order.
- Demand: the real `historical_sales` lines of each day, filled in time order through `engine.simulate_day` (the live replay rules); unmet demand is lost.
- Lead times: the k-th order of product p takes `max(1, round(Normal(supplier mean, supplier std)))` days, drawn with the seed `[42, p, k]`, the same for every strategy. Strategies plan with the mean rounded up. An order placed at the end of day d arrives at the start of day d + lead time.
- Review period: each product's `review_period_days` (7 for all forecast products); review days are every 7 days from the period start.
- Costs (synthetic): holding cost **20% a year** of unit cost on end-of-day stock (`app_settings.holding_cost_rate`); ordering cost **£20.00 per product order** (`app_settings.ordering_cost`, new in Phase 6); lost margin = lost units × (selling price − unit cost). Both rates can be changed per run.

### Strategies
| Strategy | Rule | Setting tuned |
|---|---|---|
| FIXED_THRESHOLD | Every day: when stock + on order ≤ s, order Q. s and Q are multiples of the product's average daily demand over the 90 days before the period (fixed for the period). | s ∈ {7, 14, 21, 28, 42} days × Q ∈ {14, 28, 42, 56, 84} days (25 settings) |
| MA_ORDER_UP_TO | Every review: Phase 5 order-up-to (`decisions.reorder`) with demand over P = L + R from the 28-open-day moving average (× planned open days), σ = the spread of those 28 days. | service level ∈ {0.80, 0.85, 0.90, 0.95, 0.98, 0.99, 0.995, 0.999} |
| ML_ORDER_UP_TO | Every review: the same formula with the walk-forward model's p50 summed over the next P days and σ = its daily error std; the moving average for a product with no forecast yet. | the same service levels |

- The grids reach high stock levels on purpose: a lost unit costs its margin (about 30–60% of the price), while holding a unit for a week costs about 0.4% of its cost, so the cheapest settings hold a lot of stock. A chosen setting at the edge of its grid is flagged.
- One setting per strategy for all products, chosen by the **lowest total inventory cost** on the tuning period (ties: the first in grid order).

### Periods
- Defaults: tuning **1 Mar – 23 Dec 2010** (the first day with 90 days of history before it, to the last trading day before Christmas), test **4 Jan – 9 Dec 2011** (the shop's reopening to the last data day).
- Rules: tuning starts on or after first data day + 90 days (1 Mar 2010); tuning at least **56** days; test at least **28** days, starting after the tuning period; **the test period ends on or before simulated today** (and the last data day). When the standard periods don't fit yet, the Lab defaults to the whole allowed range split 60% tuning / 40% test (at the default start, 3 Jan 2011: tuning 1 Mar – 1 Sep 2010, test 2 Sep 2010 – 3 Jan 2011).
- Runs whose test period ends after simulated today are hidden, not deleted.

### Walk-forward ML
- On each review day d: the model trained at the latest retrain day r ≤ d (on data up to r), forecasting from data up to d.
- Retrain days every **7** days (default; as the live app) or **28** days (quick), on a fixed grid from Monday 2009-12-07.
- Forecasts are cached in `backtest_forecasts` per (cache key, forecast day). The key covers the forecast settings, the retrain interval, the forecast product ids and a dataset fingerprint (rows, units, last sale, closed days).

### Metrics
- Stockout day: a day with lost demand. Fill rate: units sold ÷ units demanded.
- Holding cost: Σ end-of-day stock × unit cost × rate / 365. Average stock: mean end-of-day stock (units and at cost).
- Orders: one per product order; ordering cost = orders × ordering cost.
- **Total inventory cost = holding cost + lost margin + ordering cost.**
- Achieved service level: the share of review cycles (7-day blocks from the period start) with demand that had no stockout.

### Results (real data, standard periods)
Offline report, run once with weekly retraining: tuning 1 Mar – 23 Dec 2010, test 4 Jan – 9 Dec 2011, the 100 forecast products, holding cost 20% a year and £20 per order (both synthetic). Report: `backend/artifacts/backtests/backtest_20261228-002408.json`.

| Strategy (tuned setting) | Total cost | Holding | Lost margin | Ordering (orders) | Fill rate | Stockout days | Cycles without stockout | Average stock at cost |
|---|---|---|---|---|---|---|---|---|
| Fixed threshold (s = 28, Q = 84 days of demand) | **£68,943** | £55,911 | £5,392 | £7,640 (382) | 99.3% | 72 | 99.3% | £300,109 |
| Moving-average order-up-to (service level 99.9%) | £88,795 | £16,963 | £16,052 | £55,780 (2,789) | 97.2% | 345 | 96.5% | £91,053 |
| ML order-up-to (service level 99.9%) | £88,701 | £15,180 | £15,641 | £57,880 (2,894) | 97.0% | 362 | 96.2% | £81,482 |

What this shows:
- **The fixed threshold has the lowest total cost, but only because of the ordering cost.** It orders about 84 days of demand at a time (382 orders), while the order-up-to strategies review every product every week (about 2,800 orders). At £20 an order, ordering is 63–65% of their total cost.
- **Without ordering costs, ML is the cheapest:** holding plus lost margin is £30,821 for ML, £33,015 for the moving average (7% more) and £61,303 for the fixed threshold (99% more). ML holds the least stock (£81k on average, against £91k and £300k).
- **Break-even ordering cost:** below about **£12 per order**, both order-up-to strategies cost less than the fixed threshold (ML £12.13, moving average £11.75). The ranking therefore depends on a synthetic number; a real business should use its own ordering cost.
- **ML vs moving average is close:** £94 apart in total (0.1%). ML costs less on 47 of the 100 products and less than the fixed threshold on 14. It helped most on PAPER CHAIN KIT 50'S CHRISTMAS (£1,910 less than the moving average) and did worst on SMALL POPCORN HOLDER (£1,413 more). This matches Phase 4: ML and the moving average forecast about equally well.
- **Every tuned setting is at the edge of its grid** (service level 99.9%, the highest tried; Q = 84 days, the largest tried). Even at 99.9% the order-up-to strategies reach only 96–97% of cycles without a stockout, so the √P safety stock is too small for this lumpy demand (the Phase 5 note). Wider grids or a longer review period could change the ranking.
- **Tuning and test disagree:** on the 2010 tuning period ML was cheapest (£93,836, against £104,282 for the moving average and £185,250 for the fixed threshold). The fixed threshold improves the most in 2011, when its large orders cover the autumn peak.
- Run time: about 80 minutes the first time (92 weekly fits; it ran in two parts from the cache).

## 13. Live mode (real business data)

Live mode runs StockWise on a real business's own data. Nothing in this section is synthetic: every figure comes from the business, or is a setting the owner chooses.

### Defaults (all changeable by the owner)
| Setting | Default | Used for |
|---|---|---|
| Currency | INR | Label of every amount. Amounts are never converted. |
| Time zone | Asia/Kolkata | "Today" and day boundaries (midnight in this zone). |
| Closed weekdays | none | Forecasts predict 0 on them; trading calendar. |
| Holiday country | IN (the `holidays` library) | The "near a public holiday" forecast feature only. A holiday is not a closed day. |
| Holding cost rate | 20% per year | Holding cost, what-if, backtests. Marked as the owner's figure, not synthetic. |
| Ordering cost | 20.00 per product order | Backtests. Marked as the owner's figure. |

The simulation always keeps GBP, UTC and the dataset calendar (section 10), whatever these settings say.

### Rules
- **Demand history** is the recorded `sales` (imported history plus every sale since). With no replay, lost sales are unknown, so sales stand in for demand (the same limitation as the dataset).
- **Trading calendar:** a day is open when it has a recorded sale or is not a closed weekday. It covers the first recorded sale to today.
- **Short histories:** open-day windows (for example the 28-open-day moving average) stop at the first recorded trading day, so a business with 2 days of records averages over those 2 days, not 28.
- **Forecast products:** the top **100** active products by units over the last **365** days, among those whose recorded history spans at least **90** days (first sale to today). Chosen at Go live and before every weekly retrain. All other products use the 28-open-day moving average.
- **Nightly refresh:** once per business date, at the first scheduler tick (every **15** minutes) after **2 AM** in the business's time zone; a missed night runs at the next tick; at most **3** attempts per night. It records closing stock for each finished day as current stock minus every later stock change.
- **Purchase orders** arrive when marked delivered; there is no hidden simulated arrival date. The supplier's promise is today + ⌈average lead time⌉, as in simulation.
- **Switching to live** deletes all simulation business data, keeps users, and deactivates the demo accounts (`…@stockwise.example.com`) except the owner's own, because their password is public. Only a full reset goes back to simulation.

## 14. Onboarding imports and the readiness check (live mode part 2)

Everything here applies to a business's own files in live mode. Imported values are the business's real data (`is_synthetic = false`); the only synthetic values an import can create are the estimates listed below, and they are labelled as such.

### Files
| Limit | Suppliers, products | Sales history |
|---|---|---|
| File size | 10 MB | 25 MB |
| Data rows | 20,000 | 500,000 |

- **Formats:** `.csv` (separator detected among `,` `;` tab `|`; UTF-8, with or without a BOM) and `.xlsx` (first sheet by default; another can be chosen). Old `.xls` files are refused: save them as `.xlsx` or CSV.
- **Header row:** the first non-empty row. Empty rows are ignored; row numbers in messages are the spreadsheet's own (the header is row 1). Repeated headers become "Name (2)". Columns not mapped are ignored; column order doesn't matter.
- **Column mapping:** suggested from the header names (exact synonyms first, for example Item Code / Product Code -> SKU, Bill Date / Invoice Date -> date, Qty -> quantity, Rate / Price / MRP -> unit price, Bill No -> invoice number; then close spellings with a similarity of at least 0.85). The user confirms every mapping. A missing required column blocks the import.

### Numbers and dates
- **Numbers:** currency symbols and codes (₹ £ $ € Rs INR GBP USD EUR) and spaces are removed. Thousands separators are accepted in Western (1,234,567.50) and Indian (12,34,567.50) grouping; "(120)" means -120. A decimal comma ("12,5") is refused with "use a dot for decimals", because "1,200" would otherwise be ambiguous.
- **Date formats:** YYYY-MM-DD, DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY, MM/DD/YYYY, MM-DD-YYYY, DD-Mon-YYYY, DD Mon YYYY, DD/MM/YY, MM/DD/YY, each optionally followed by a time. Excel date cells are read as dates directly.
- **Ambiguous dates are never guessed.** When every date in the file fits more than one format with different results (for example 03/04/2025 as DD/MM or MM/DD), the import is blocked until the user chooses the format. When only one format reads them, it is used and shown.
- **A date without a time** is placed at **12:00** in the business's time zone; a date-only line dated today is placed at the current time, so it is never "in the future". Lines dated after now are refused.

### Suppliers
- Required: name, average lead time (0-365 days). Optional: lead-time standard deviation (default **20% of the average**), contact name, email (an invalid email is dropped with a warning), phone.
- A name that already exists (ignoring case) is skipped, never overwritten; a name repeated in the file is an error.

### Products
- Required: SKU, name, selling price, current stock (a whole number, 0 or more). Recommended: category, unit cost, supplier.
- **Current stock** becomes an INITIAL stock movement through the inventory service ("Opening stock (import)").
- **Missing unit cost:** estimated as **60% of the price**, stored with `is_synthetic_cost = true` and labelled Synthetic (the dataset's cost factors are 0.55-0.70; section 3). A cost above the price is a warning.
- **Supplier:** matched by name, ignoring case; an unknown name leaves the product without a supplier (warning), so it uses no lead time until one is set.
- **Category:** created when new. Existing SKUs are skipped, never overwritten; a SKU repeated in the file is an error.

### Sales history
- Required: date, SKU, quantity, unit price. Recommended: invoice / bill number (market basket analysis groups lines by it; lines without one are stored without an invoice number and ignored by it). Optional: product name (used when creating unknown SKUs).
- **Wide layout** (one row per product, one column per date): reshaped to one line per product and date; blank and zero cells are dropped; the price comes from a price column or, failing that, the product's list price. Each wide line has no invoice number.
- **Cleaning (the dataset's functions, reused):** quantities of 0 or less (returns) are skipped; prices below 0.01 are errors; exact duplicate lines are skipped when invoice numbers are present. The Online Retail II rules for cancellations ("C" invoices) and non-product codes are **off by default** and can be turned on.
- **Unknown SKUs:** skipped by default; or, if chosen, created as products (price = the median price of their lines, cost estimated at 60% and labelled synthetic, stock 0, no supplier). The preview shows how many lines each choice imports.
- **Inactive products'** lines are skipped. **Lines already imported** (same product, time, quantity and invoice number) are skipped, so a file can be imported twice safely.
- History is stored as IMPORTED sales and **does not change stock**: current stock comes from the products import. Afterwards the trading calendar is rebuilt.
- The whole file is written in one transaction by a background job; if anything fails, nothing is written.

### Readiness thresholds
| Label | History (first recorded sale to today) | What the forecasts use |
|---|---|---|
| No sales | none | 28-open-day moving average (0 until sales are recorded) |
| Under 90 days | 1-89 days | 28-open-day moving average |
| 90 days to 1 year | 90-364 days | the model, if among the top 100 by units in the last 365 days; no yearly patterns |
| 1 year or more | 365+ days | the model, if among the top 100; can learn yearly patterns |

**Evaluate on my data** needs **174 days** of history: 90 days to set the starting stock, then at least 56 days to tune and 28 days to test. It backtests the three strategies (section 12) on the business's own history, tuning on the first 60% of the period up to yesterday and testing on the rest, retraining every 28 days by default (7 optional).

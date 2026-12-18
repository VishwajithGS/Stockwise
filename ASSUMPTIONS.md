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

- **What the clock date means:** when the clock shows date D, day D has been replayed (an end-of-day view). The replay itself arrives in Phase 2b.
- **Default start date:** 2011-01-03, a Monday. The shop had no transactions that day (the Christmas closure ended on 2011-01-04), so the first replayed day has no sales.
- **Setting the start date to D starts a new timeline:**
  - It deletes all sales and stock movements.
  - It copies dataset history **strictly before D** into `sales` (source IMPORTED).
  - It sets starting stock.
  - Nothing on or after D is visible to the app until the clock reaches it.
  - Users, products, suppliers and settings are kept.
- **Starting stock:** `ceil(14 × average daily units over the 90 calendar days before D)` per active product, recorded as INITIAL stock movements.
  - Products with no sales in those 90 days start at 0.
  - Calendar days are used, including days the shop was closed. So "14 days" means two calendar weeks of cover.
- **Allowed start dates:** from the first data day + 90 days (so a full window exists) to the last data day.

# Running StockWise

How to start, stop and maintain StockWise on a development machine (Windows, PowerShell).
For first-time setup from a fresh clone, see the "Run locally" section of [`README.md`](../README.md).
For how the system works, see [`PROJECT_GUIDE.md`](PROJECT_GUIDE.md).

All paths below assume the repo is at `d:\SEM 6\Stockwise`.

## Prerequisites

- **Docker Desktop running.** The database lives in a Docker container.
- The backend virtual environment exists (`backend\.venv`) and the frontend packages are installed (`frontend\node_modules`). If not, see [Only when needed](#only-when-needed).

## Every time: three terminals

**Terminal 1: database (PostgreSQL on port 5433)**

```powershell
cd "d:\SEM 6\Stockwise"
docker compose up -d db
```

**Terminal 2: backend (API on port 8010)**

```powershell
cd "d:\SEM 6\Stockwise\backend"
.venv\Scripts\activate
alembic upgrade head
uvicorn app.main:app --reload --port 8010
```

`alembic upgrade head` only does something after a phase adds a migration, but it is safe to run every time.

**Terminal 3: frontend (port 5173)**

```powershell
cd "d:\SEM 6\Stockwise\frontend"
npm run dev
```

Then open **http://localhost:5173** and log in with one of the demo users:

| Email | Role | Password |
|---|---|---|
| `owner@stockwise.example.com` | Owner | `demo12345` |
| `manager@stockwise.example.com` | Inventory manager | `demo12345` |
| `staff@stockwise.example.com` | Sales staff | `demo12345` |

- API docs (Swagger): http://localhost:8010/docs
- Health check: http://localhost:8010/api/health

## Only when needed

Run these in `backend\` with the virtual environment active, unless noted.

| When | Command |
|---|---|
| After pulling code that changed backend dependencies | `pip install -r requirements-dev.txt` |
| After pulling code that changed frontend dependencies | `npm install` (in `frontend\`) |
| First setup, or after changing the cleaning rules | `python -m app.data.prepare` (about 2 min the first time, then about 20 s) |
| First load of the database | `python -m app.data.seed` (about 45 s) |
| Reload the dataset from scratch (users are kept) | `python -m app.data.seed --reset` |
| Run the tests (database must be running) | `pytest` |
| Run the forecast evaluation (Phase 4) | `python -m app.ml.evaluate` (about 7 min; the report then appears on Model performance) |
| Run the backtest on the standard periods (Phase 6) | `python -m app.simulation.backtest_report` (about an hour the first time, then about a minute; writes a JSON report to `backend\artifacts\backtests\`). Add `--retrain-every 28` for a quicker run |
| Stop the database (from the repo root) | `docker compose stop db` |

The dataset file must be at `data\raw\online_retail_II.xlsx` before running `prepare`.

## Live mode: using your own business data

StockWise has two modes. **Simulation** (the default) replays the 2011 dataset with a clock you advance. **Live** uses the real date in your time zone and your own data. The switch is in **Settings → Data mode** (owner only).

**Use a separate database for live mode.** Switching to live wipes all business data in the database it runs on (users are kept), and going back to simulation wipes it again. Keep the simulation demo in `stockwise` and put your real data in its own database, `stockwise_live`:

```powershell
# once: create the database (from any folder, database running)
docker exec stockwise-db createdb -U stockwise stockwise_live

# every time: start the backend against it (backend\, venv active)
$env:DATABASE_URL = "postgresql+psycopg://stockwise:stockwise@localhost:5433/stockwise_live"
alembic upgrade head
uvicorn app.main:app --reload --port 8010
```

The environment variable overrides `backend\.env` for that terminal only. Close the terminal, or run `Remove-Item Env:DATABASE_URL`, to go back to the simulation database. The frontend needs no change.

First start on the empty database:
1. Open http://localhost:5173. The first registered user becomes the owner.
2. **Settings → Data mode → Switch to live**: choose currency, time zone, closed weekdays and holiday country, then type `LIVE`.
3. Open **Onboarding** in the sidebar (it appears in live mode) and follow the steps:
   - **Suppliers**, **Products** (with their current stock), **Sales history**: download a template or use your own `.csv` / `.xlsx` file, check the column mapping, read the preview, then click **Import**. Nothing is saved before that.
   - **Readiness check**: how much history each product has. Under 90 days a product uses the moving average.
   - **Evaluate on my data** (owner, needs 174 days of history): backtests the three ordering strategies on your sales.
   You can also add suppliers and products one at a time on their pages.
4. Click **Go live** (last wizard step, or Settings). Forecasts, recommendations and alerts are then refreshed every night after 2 AM (local time) while the backend runs. Record sales as they happen.

To leave live mode: **Settings → Data mode → Reset** and type `RESET`. It deletes all business data and goes back to simulation.

## Troubleshooting

| Problem | Fix |
|---|---|
| PowerShell refuses `.venv\Scripts\activate` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and use `.venv\Scripts\python -m uvicorn app.main:app --reload --port 8010` |
| The backend can't connect to the database | Docker Desktop isn't running, or the container is stopped: `docker compose up -d db` |
| Port 8010 or 5173 is already in use | Stop the other process using it, or close an earlier terminal still running the server |
| 409 "clock busy" | A clock job (advance, reset, basket analysis or forecasting) is running. Wait for it. If the server crashed mid-job, restarting the backend releases the lock |
| Settings shows the default start date as 2011-01-01 | In `backend\.env`, set `SIM_START_DATE=2011-01-03` |
| `seed` refuses to run | The database isn't empty. Use `--reset` |
| Onboarding is missing from the sidebar | It appears only in live mode. Switch in **Settings → Data mode** first |
| An import says the dates are ambiguous | Every date in the file fits two formats (for example 03/04/2025). Choose the right one in the **Date format** box under the mapping |
| "Use a dot for decimals" on numbers | The file uses a decimal comma (12,5). Save it with dots as decimal separators |
| "live_mode" 409 when advancing or resetting the clock | The workspace is in live mode, where the clock follows the real date. Use **Settings → Data mode → Reset** to go back to simulation |
| The backend is using the wrong database | Check `$env:DATABASE_URL` in that terminal; it overrides `backend\.env` |
| The tests refuse to run | `TEST_DATABASE_URL` must point to a database whose name ends in `_test` |

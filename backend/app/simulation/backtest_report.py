"""Offline backtest on the standard periods: python -m app.simulation.backtest_report

Like the forecast evaluation (python -m app.ml.evaluate), this runs outside the
simulation clock on the whole dataset: tuning on 2010, testing on 2011, whatever day
the clock shows. It writes a JSON report (artifacts/backtests/) and prints a summary;
it never creates a run in the app, because the app only shows backtests whose test
period ended by simulated today. The Backtesting Lab runs exactly the same code
(services/backtest_service.execute) on periods up to today.

Walk-forward forecasts are cached in backtest_forecasts and shared with the app.
"""

import argparse
import json
import logging
import time
from datetime import date, datetime, timezone

from app.core.config import settings
from app.core.db import SessionLocal
from app.models import AppSettings
from app.services import backtest_service as bs
from app.simulation import backtest as bt

logger = logging.getLogger("stockwise.backtest_report")


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline strategy backtest on the standard periods.")
    parser.add_argument("--retrain-every", type=int, choices=bs.RETRAIN_CHOICES, default=7)
    parser.add_argument("--tuning", nargs=2, metavar=("START", "END"), default=[d.isoformat() for d in bs.DEFAULT_TUNING])
    parser.add_argument("--test", nargs=2, metavar=("START", "END"), default=[d.isoformat() for d in bs.DEFAULT_TEST])
    parser.add_argument("--ordering-cost", type=float, help="GBP per product order (default: app settings)")
    parser.add_argument("--out", help="Report path (default: artifacts/backtests/backtest_<time>.json)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    started = time.perf_counter()

    with SessionLocal() as db:
        s = db.get(AppSettings, 1)
        config = bt.BacktestConfig(
            tuning=bt.Period(date.fromisoformat(args.tuning[0]), date.fromisoformat(args.tuning[1])),
            test=bt.Period(date.fromisoformat(args.test[0]), date.fromisoformat(args.test[1])),
            costs=bt.CostSettings(
                holding_cost_rate=float(s.holding_cost_rate) if s else 0.20,
                ordering_cost=args.ordering_cost if args.ordering_cost is not None else (float(s.ordering_cost) if s else 20.0),
            ),
            seed=settings.SYNTHETIC_SEED,
            starting_stock_days=settings.STARTING_STOCK_DAYS,
            starting_stock_window_days=settings.STARTING_STOCK_WINDOW_DAYS,
        )
        ids = [p["id"] for p in bs.forecast_product_list(db)]
        ex = bs.execute(db, config, ids, args.retrain_every,
                        lambda done, total, msg: logger.info("[%s/%s] %s", done, total, msg))
    outcome, info = ex["outcome"], ex["info"]
    names = {pid: f"{v['name']} ({v['sku']})" for pid, v in info.items()}
    rows = bt.product_rows(outcome.test)
    test = {n: outcome.test[n].totals for n in bt.STRATEGIES}
    text = bt.summary_text(test, config.tuning, config.test, len(ids), rows, names)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tuning": {"start": config.tuning.start.isoformat(), "end": config.tuning.end.isoformat()},
        "test": {"start": config.test.start.isoformat(), "end": config.test.end.isoformat()},
        "products": len(ids),
        "retrain_every_days": args.retrain_every,
        "costs": {"holding_cost_rate": config.costs.holding_cost_rate, "ordering_cost": config.costs.ordering_cost,
                  "currency": settings.CURRENCY, "synthetic": True},
        "tuned": {n: {k: v for k, v in t.items() if k != "grid"} | {"grid": [
            {"params": g["params"], "total_cost": round(g["totals"]["total_cost"], 2),
             "fill_rate": g["totals"]["fill_rate"]} for g in t["grid"]]} for n, t in outcome.tuning.items()},
        "test_totals": test,
        "test_notes": {n: outcome.test[n].notes for n in bt.STRATEGIES},
        "summary": text,
        "per_product": [{"product_id": r["product_id"], "name": names.get(r["product_id"]),
                         "ml_saving_vs_ma": round(r["ml_saving_vs_ma"], 2),
                         "ml_saving_vs_fixed": round(r["ml_saving_vs_fixed"], 2),
                         "total_cost": {n: round(r["metrics"][n]["total_cost"], 2) for n in bt.STRATEGIES}}
                        for r in sorted(rows, key=lambda r: -r["ml_saving_vs_ma"])],
        "forecasts": ex["forecasts"],
        "seconds": round(time.perf_counter() - started, 1),
        "notes": bs.ASSUMPTIONS,
    }
    out = args.out or (settings.ARTIFACTS_DIR / "backtests" / f"backtest_{datetime.now():%Y%m%d-%H%M%S}.json")
    from pathlib import Path
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print("\n" + text)
    print(f"\n{'strategy':<28}{'setting':<28}{'total':>10}{'holding':>10}{'lost mrg':>10}{'ordering':>10}"
          f"{'fill':>8}{'SO days':>9}{'cycle SL':>9}")
    for n in bt.STRATEGIES:
        t = test[n]
        print(f"{bt.LABELS[n]:<28}{json.dumps(outcome.tuning[n]['chosen']):<28}{t['total_cost']:>10,.0f}"
              f"{t['holding_cost']:>10,.0f}{t['lost_margin']:>10,.0f}{t['ordering_cost']:>10,.0f}"
              f"{t['fill_rate']:>8.1%}{t['stockout_days']:>9,}{t['service_level_achieved']:>9.1%}")
    print(f"\nReport: {out}  ({report['seconds']} s)")


if __name__ == "__main__":
    main()

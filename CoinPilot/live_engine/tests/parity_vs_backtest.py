"""Days replayed through the LIVE engine must produce the same trades as the
backtest (entry/exit times, sides, reasons, levels).

  python -m live_engine.tests.parity_vs_backtest                 synthetic data
  python -m live_engine.tests.parity_vs_backtest 2026-09-01 2026-09-07   your stored BTCUSD history
"""

import sys

import pandas as pd

from config_files.project_config import ACCOUNTS_DIR
from live_engine.replay import replay_day
from live_engine.tests.synthetic import synthetic_minutes
from shared.data_fetcher.history_loader import load_one_minute
from shared.runner.backtest import run_backtest

EXAMPLE_RISK = ACCOUNTS_DIR / "master_risk_config.example.json"


def compare_days(one, days, risk_path):
    bt = run_backtest(["ema_segment"], {"BTCUSD": one}, risk_config_path=risk_path)["trades"]
    bt["time"] = pd.to_datetime(bt["time"], utc=True)
    checked = 0
    for day in days:
        d0 = pd.Timestamp(day, tz="UTC")
        d1 = d0 + pd.Timedelta(days=1)
        exp = bt[(bt.time >= d0) & (bt.time < d1)]
        # skip days that start with a backtest position still open (replay starts flat)
        before = bt[bt.time < d0]
        if len(before[before.intent == "open"]) != len(before[before.intent == "close"]):
            continue
        got = replay_day(day, frames={"BTCUSD": one.loc[:d1 - pd.Timedelta(minutes=1)]}, risk_config_path=risk_path)["trades"]
        got_rows = [] if got.empty else list(zip(pd.to_datetime(got.ts, utc=True), got.side, got.intent, got.reason))
        exp_rows = list(zip(exp.time, exp.side, exp.intent, exp.reason))
        if got_rows and exp_rows and len(got_rows) == len(exp_rows) + 1 and got_rows[-1][2] == "open":
            pass
        assert [r for r in got_rows if r[0] < d1] == exp_rows, f"{day}: live {got_rows} vs backtest {exp_rows}"
        if not got.empty:
            for (_, g), (_, e) in zip(got[got.intent == "open"].iterrows(), exp[exp.intent == "open"].iterrows()):
                assert abs(g.sl - e.sl) < 1e-6 and abs(g.tp - e.tp) < 1e-6, (g.sl, e.sl, g.tp, e.tp)
        checked += 1
        print(f"  {day}: {len(exp_rows)} fills match")
    return checked


def test_parity_synthetic():
    one = synthetic_minutes(days=20, gaps=40)
    days = [str(d.date()) for d in pd.date_range("2026-08-04", "2026-08-20", freq="D")]
    assert compare_days(one, days, EXAMPLE_RISK) >= 5


if __name__ == "__main__":
    if len(sys.argv) == 3:
        from client_manager.loaders.account_risk_loader import MASTER_RISK_CONFIG_PATH
        one = load_one_minute("BTCUSD")
        days = [str(d.date()) for d in pd.date_range(sys.argv[1], sys.argv[2], freq="D")]
        n = compare_days(one.loc[: pd.Timestamp(sys.argv[2], tz="UTC") + pd.Timedelta(days=1)], days, MASTER_RISK_CONFIG_PATH)
    else:
        test_parity_synthetic()
        n = "synthetic"
    print("PASS", n)

"""End-to-end backtest through the real order path on synthetic data."""

from config_files.project_config import ACCOUNTS_DIR
from live_engine.tests.synthetic import synthetic_minutes
from shared.runner.backtest import run_backtest

EXAMPLE_RISK = ACCOUNTS_DIR / "master_risk_config.example.json"


def test_backtest_runs_and_pairs_fills():
    res = run_backtest(["ema_segment"], {"BTCUSD": synthetic_minutes(days=20, gaps=40)}, risk_config_path=EXAMPLE_RISK)
    t = res["trades"]
    assert not t.empty
    assert (t["size"] > 0).all()
    # walk the fills: each trade opens from flat, every close (partial or final) goes the
    # opposite way to its open and never flips the position
    pos, side, open_trades = 0, None, 0
    for _, f in t.iterrows():
        q = f["size"] if f.side == "BUY" else -f["size"]
        if f.intent == "open":
            assert pos == 0
            side, open_trades = f.side, open_trades + 1
        else:
            assert f.side != side and abs(q) <= abs(pos)
        pos += q
    assert open_trades                                       # the last trade may still be open
    assert set(t[t.intent == "close"]["reason"]) <= {"partial_target", "take_profit", "stop_loss", "stop_at_cost"}
    print(t[["time", "side", "intent", "price", "size", "sl", "tp", "reason"]].to_string())
    print("equity", res["account"].equity)


if __name__ == "__main__":
    test_backtest_runs_and_pairs_fills()
    print("PASS")

"""End-to-end backtest through the real order path on synthetic data."""

from config_files.project_config import ACCOUNTS_DIR
from live_engine.tests.synthetic import synthetic_minutes
from shared.runner.backtest import run_backtest

EXAMPLE_RISK = ACCOUNTS_DIR / "master_risk_config.example.json"


def test_backtest_runs_and_pairs_fills():
    res = run_backtest(["ema_segment"], {"BTCUSD": synthetic_minutes(days=20, gaps=40)}, risk_config_path=EXAMPLE_RISK)
    t = res["trades"]
    assert not t.empty
    opens, closes = t[t.intent == "open"], t[t.intent == "close"]
    assert len(opens) - len(closes) in (0, 1)        # at most the last trade still open
    assert (t["size"] > 0).all()
    # every close goes the opposite way to its open
    for (_, o), (_, c) in zip(opens.iterrows(), closes.iterrows()):
        assert o.side != c.side
    print(t[["time", "side", "intent", "price", "size", "sl", "tp", "reason"]].to_string())
    print("equity", res["account"].equity)


if __name__ == "__main__":
    test_backtest_runs_and_pairs_fills()
    print("PASS")

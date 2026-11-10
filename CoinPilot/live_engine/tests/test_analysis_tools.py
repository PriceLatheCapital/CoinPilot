"""Notebook building blocks: backtest-only strategy overrides, trade features, variable-importance tables."""

import numpy as np
import pandas as pd
import pytest

from config_files.project_config import ACCOUNTS_DIR
from live_engine.strategy_factory import load_strategy_config
from live_engine.tests.synthetic import synthetic_minutes
from shared.runner.backtest import run_backtest
from shared.trade_manager.trade_evaluation import (
    compute_trade_horizon_returns, make_groups, trade_outcome_table, variable_effect_table, variable_importance,
)

EXAMPLE_RISK = ACCOUNTS_DIR / "master_risk_config.example.json"


def test_overrides_apply_to_one_run_only():
    _, base = load_strategy_config("ema_segment")
    _, over = load_strategy_config("ema_segment", {"BTCUSD": {"reward_risk_ratio": 3.0}})
    assert over["BTCUSD"]["reward_risk_ratio"] == 3.0 and base["BTCUSD"]["reward_risk_ratio"] == 2.5
    assert load_strategy_config("ema_segment")[1]["BTCUSD"]["reward_risk_ratio"] == 2.5   # no leak into the shared dict
    res = run_backtest(["ema_segment"], {"BTCUSD": synthetic_minutes(days=20, gaps=40)}, risk_config_path=EXAMPLE_RISK,
                       strategy_overrides={"ema_segment": {"BTCUSD": {"reward_risk_ratio": 3.0}}})
    assert res["strategies"][0].config["BTCUSD"]["reward_risk_ratio"] == 3.0


def test_features_and_importance_on_a_real_backtest():
    from analysis.ema_segment_features import ENTRY_FEATURES, add_context_features, add_excursions, build_trades
    one = synthetic_minutes(days=20, gaps=40)
    res = run_backtest(["ema_segment"], {"BTCUSD": one}, risk_config_path=EXAMPLE_RISK)
    trades, _ = build_trades(res)
    assert len(trades) and set(trades["exit_group"]) <= {"stop", "target", "partial + stop at cost"}
    assert trades["Touch_200_Time"].notna().all() and (trades["stop_points"] >= 299).all()
    # a stop-out loses about 1R (plus costs); R is net PnL over the risk at the stop
    stops = trades[trades["exit_group"] == "stop"]
    assert ((stops["r_multiple"] < -0.9) & (stops["r_multiple"] > -2)).all()
    t = add_excursions(add_context_features(trades, one), one)
    for f in ENTRY_FEATURES:
        assert f in t.columns
    assert t["is_ema_5_stack_favors_side"].dtype == bool and (t["mfe_points"] >= 0).all()
    imp = variable_importance(t, ENTRY_FEATURES, n_bins=2, min_bin_trades=1)
    assert len(imp) and (imp["R_spread"] >= 0).all()


def _toy():
    rng = np.random.default_rng(1)
    n = 200
    good = rng.random(n) > 0.5
    r = np.where(good, rng.normal(1.0, 0.5, n), rng.normal(-0.5, 0.5, n))
    return pd.DataFrame({"good": good, "noise": rng.random(n), "r_multiple": r, "net_pnl": r * 10, "points": r * 300})


def test_importance_ranks_the_informative_feature_first():
    t = _toy()
    imp = variable_importance(t, ["noise", "good"], n_bins=4, min_bin_trades=10)
    assert imp.iloc[0]["feature"] == "good" and imp.iloc[0]["best_bin"] == "True"
    tab = trade_outcome_table(t, "good")
    assert tab.loc[True, "avg_R"] > 0 > tab.loc[False, "avg_R"] and tab["trades"].sum() == 200


def test_make_groups_and_horizon_table():
    assert make_groups(pd.Series([True, False, True]), 4).tolist() == [True, False, True]
    assert make_groups(pd.Series(range(100)), 4).nunique() == 4
    idx = pd.date_range("2026-01-01", periods=120, freq="1min", tz="UTC")
    price = pd.DataFrame({"close": np.linspace(100, 112, 120)}, index=idx)
    trades = pd.DataFrame({"Entry_Time": [idx[0], idx[0]], "Entry_Price": [100.0, 100.0], "Side": ["Long", "Short"],
                           "flag": [True, False]})
    hr = compute_trade_horizon_returns(trades, price, horizons_minutes=[10, 60])
    assert hr.loc[0, "10m"] == pytest.approx(1.0084, abs=1e-3) and hr.loc[1, "10m"] < 0
    tab = variable_effect_table(trades, hr, "flag", metric="win_rate", n_bins=4)
    assert tab.loc["1h", True] == 100 and tab.loc["1h", False] == 0

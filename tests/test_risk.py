from app.trading.risk import (
    compute_bracket_levels,
    compute_position_size,
    compute_stop_loss,
    compute_take_profit,
)


def test_long_stop_uses_ema_when_tighter_than_cap():
    # EMA200(5m) + buffer is only 0.2% away from entry, well inside the 0.5% cap.
    stop = compute_stop_loss(
        "Long",
        entry_price=100_000,
        ema200_5m=99_780,
        buffer_points=20,
        max_risk_pct=0.5,
    )
    assert stop == 99_800  # ema_based (99780 + 20), tighter than the 0.5% cap (99500)


def test_long_stop_falls_back_to_cap_when_ema_is_far():
    # EMA200(5m) is far below entry -> risk would exceed 0.5%, so cap wins.
    stop = compute_stop_loss(
        "Long",
        entry_price=100_000,
        ema200_5m=95_000,
        buffer_points=20,
        max_risk_pct=0.5,
    )
    assert stop == 99_500  # 0.5% below entry


def test_short_stop_mirrors_long():
    stop = compute_stop_loss(
        "Short",
        entry_price=100_000,
        ema200_5m=100_220,
        buffer_points=20,
        max_risk_pct=0.5,
    )
    assert stop == 100_200  # ema_based (100220 - 20), tighter than the 0.5% cap (100500)


def test_take_profit_uses_reward_risk_ratio():
    tp = compute_take_profit("Long", entry_price=100_000, stop_loss=99_500, reward_risk_ratio=2)
    assert tp == 101_000  # 2x the 500-point risk, above entry

    tp_short = compute_take_profit("Short", entry_price=100_000, stop_loss=100_500, reward_risk_ratio=2)
    assert tp_short == 99_000


def test_bracket_levels_bundle():
    levels = compute_bracket_levels(
        "Long",
        entry_price=100_000,
        ema200_5m=99_780,
        buffer_points=20,
        max_risk_pct=0.5,
        reward_risk_ratio=2,
    )
    assert levels.stop_loss == 99_800
    assert levels.take_profit == 100_400
    assert levels.risk_points == 200
    assert round(levels.risk_pct, 2) == 0.2


def test_position_size_respects_risk_budget():
    # $10,000 balance, 10% risk -> $1000 risk budget.
    # Risk per BTC is $500 (entry 100000, stop 99500). -> 2 BTC.
    # contract_value=0.001 BTC/contract -> 2000 contracts.
    size = compute_position_size(
        balance=10_000,
        risk_pct_per_trade=10,
        entry_price=100_000,
        stop_loss=99_500,
        contract_value=0.001,
        leverage=100,
        position_size_limit=5000,
    )
    assert size == 2000


def test_position_size_capped_by_margin():
    # Risk budget alone would ask for a huge position, but 100x leverage margin caps it.
    size = compute_position_size(
        balance=1_000,
        risk_pct_per_trade=50,
        entry_price=100_000,
        stop_loss=99_990,  # tiny 10-point stop -> risk budget wants a massive position
        contract_value=0.001,
        leverage=100,
    )
    # margin cap: balance*leverage/entry = 1000*100/100000 = 1 BTC -> 1000 contracts
    assert size == 1000


def test_position_size_capped_by_exchange_limit():
    size = compute_position_size(
        balance=1_000_000,
        risk_pct_per_trade=10,
        entry_price=100_000,
        stop_loss=99_500,
        contract_value=0.001,
        leverage=100,
        position_size_limit=5000,
    )
    assert size == 5000


def test_position_size_zero_when_no_risk_distance():
    size = compute_position_size(
        balance=10_000,
        risk_pct_per_trade=10,
        entry_price=100_000,
        stop_loss=100_000,
        contract_value=0.001,
        leverage=100,
    )
    assert size == 0

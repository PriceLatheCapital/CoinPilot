"""Exit checks run on every closed 1-minute bar -- the SAME function in the
backtest and in the live engine.

Stop and target are checked on the bar's high/low. If one bar touches both,
the stop is assumed first (pessimistic). The fill is assumed at the level.

Known live difference: in paper/live mode the exchange's bracket order is
what actually exits, at the exchange's fill price; the engine then records
that fill when it reconciles. In signal mode the engine uses this function
exactly like the backtest.
"""


def check_sl_tp(position, bar):
    """position: {"side": "Long"/"Short", "sl", "tp"}; bar: row with high/low.
    Returns (exit_price, reason) or None."""
    high, low = float(bar["high"]), float(bar["low"])
    sl, tp = position.get("sl"), position.get("tp")
    if position["side"] == "Long":
        if sl is not None and low <= sl:
            return float(sl), "stop_loss"
        if tp is not None and high >= tp:
            return float(tp), "take_profit"
    else:
        if sl is not None and high >= sl:
            return float(sl), "stop_loss"
        if tp is not None and low <= tp:
            return float(tp), "take_profit"
    return None

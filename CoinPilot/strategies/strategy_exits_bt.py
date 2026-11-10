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


def check_scale_out(position, bar):
    """Scale-out bracket: book part of the position at `partial_tp`, then move the
    stop on the rest to cost (the entry price) and let it run to `tp`.

    position: {"side", "entry_price", "sl", "tp", "partial_tp", "partial_done"}.
    Returns a list of (exit_price, reason, kind) in the order they happen on this
    bar; kind is "partial" (book the partial fraction) or "full" (close the rest).
    Same pessimistic rule as check_sl_tp: the stop is checked first. After the
    partial fills, the new stop at cost is NOT checked on that same bar (we
    cannot tell the order of high and low inside one minute); the final target is.
    """
    high, low = float(bar["high"]), float(bar["low"])
    long = position["side"] == "Long"
    sl, tp, ptp = position.get("sl"), position.get("tp"), position.get("partial_tp")
    stop_reason = "stop_at_cost" if position.get("partial_done") else "stop_loss"
    if sl is not None and (low <= sl if long else high >= sl):
        return [(float(sl), stop_reason, "full")]
    out = []
    if not position.get("partial_done") and ptp is not None and (high >= ptp if long else low <= ptp):
        out.append((float(ptp), "partial_target", "partial"))
    if tp is not None and (high >= tp if long else low <= tp):
        out.append((float(tp), "take_profit", "full"))
    return out

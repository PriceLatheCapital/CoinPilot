"""Shared strategy helpers (backtest AND live).

compute_stop_loss / compute_take_profit / compute_bracket_levels are copied
unchanged from the old bot's app/trading/risk.py -- they are what its real
orders used. compute_position_size is kept for reference only; sizing now
goes through shared/risk_core (PositionSizer -> RiskManager -> LimitGuard).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BracketLevels:
    stop_loss: float
    take_profit: float
    risk_points: float
    risk_pct: float


def compute_stop_loss(
    side: str,
    entry_price: float,
    ema200_5m: float,
    buffer_points: float,
    max_risk_pct: float,
) -> float:
    """Stop-loss sits just beyond the 5-minute EMA200, unless that is further
    from entry than max_risk_pct allows - whichever stop is tighter (closer
    to entry, i.e. smaller loss) is used.
    """
    capped_distance = entry_price * (max_risk_pct / 100)

    if side == "Long":
        ema_based = min(ema200_5m + buffer_points, entry_price)
        capped = entry_price - capped_distance
        return max(ema_based, capped)

    if side == "Short":
        ema_based = max(ema200_5m - buffer_points, entry_price)
        capped = entry_price + capped_distance
        return min(ema_based, capped)

    raise ValueError(f"Unknown side: {side}")


def compute_take_profit(
    side: str,
    entry_price: float,
    stop_loss: float,
    reward_risk_ratio: float,
) -> float:
    risk_points = abs(entry_price - stop_loss)
    reward_points = risk_points * reward_risk_ratio

    if side == "Long":
        return entry_price + reward_points
    if side == "Short":
        return entry_price - reward_points

    raise ValueError(f"Unknown side: {side}")


def compute_bracket_levels(
    side: str,
    entry_price: float,
    ema200_5m: float,
    buffer_points: float,
    max_risk_pct: float,
    reward_risk_ratio: float,
) -> BracketLevels:
    stop_loss = compute_stop_loss(
        side, entry_price, ema200_5m, buffer_points, max_risk_pct
    )
    take_profit = compute_take_profit(side, entry_price, stop_loss, reward_risk_ratio)
    risk_points = abs(entry_price - stop_loss)
    risk_pct = (risk_points / entry_price) * 100 if entry_price else 0.0
    return BracketLevels(
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_points=risk_points,
        risk_pct=risk_pct,
    )


def compute_position_size(
    balance: float,
    risk_pct_per_trade: float,
    entry_price: float,
    stop_loss: float,
    contract_value: float,
    leverage: float,
    position_size_limit: int | None = None,
) -> int:
    """Size (in exchange contracts) so a stop-loss fill risks
    risk_pct_per_trade of balance, capped so required margin never exceeds
    the available balance.
    """
    risk_points = abs(entry_price - stop_loss)
    if risk_points <= 0 or balance <= 0 or contract_value <= 0 or entry_price <= 0:
        return 0

    risk_amount = balance * (risk_pct_per_trade / 100)
    underlying_qty = risk_amount / risk_points
    size = int(underlying_qty / contract_value)

    if leverage > 0:
        max_underlying_qty_by_margin = (balance * leverage) / entry_price
        max_size_by_margin = int(max_underlying_qty_by_margin / contract_value)
        size = min(size, max_size_by_margin)

    if position_size_limit is not None:
        size = min(size, position_size_limit)

    return max(size, 0)


# ---------------------------------------------------------------------------
# Point-based bracket (Abhi, 2026-10-04). Added below the old risk.py helpers,
# which stay as they were.
#   stop   = 5m EMA200 (+buffer), distance clamped to [sl_min_points, sl_max_points]
#            (an EMA200 already past entry gives the minimum distance)
#   target = reward_risk_ratio x risk, floored at tp_min_points and capped at
#            tp_max_points (None = no cap)
# ---------------------------------------------------------------------------
def compute_point_bracket_levels(
    side: str,
    entry_price: float,
    ema200_5m: float,
    buffer_points: float,
    sl_min_points: float,
    sl_max_points: float,
    reward_risk_ratio: float,
    tp_min_points: float,
    tp_max_points: float | None = None,
) -> BracketLevels:
    if side == "Long":
        ema_distance = entry_price - (ema200_5m + buffer_points)
    elif side == "Short":
        ema_distance = (ema200_5m - buffer_points) - entry_price
    else:
        raise ValueError(f"Unknown side: {side}")

    risk_points = min(max(ema_distance, sl_min_points), sl_max_points)
    reward_points = max(risk_points * reward_risk_ratio, tp_min_points)
    if tp_max_points is not None:
        reward_points = min(reward_points, tp_max_points)

    sign = 1 if side == "Long" else -1
    return BracketLevels(
        stop_loss=entry_price - sign * risk_points,
        take_profit=entry_price + sign * reward_points,
        risk_points=risk_points,
        risk_pct=(risk_points / entry_price) * 100 if entry_price else 0.0,
    )

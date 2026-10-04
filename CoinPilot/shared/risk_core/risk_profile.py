from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskProfile:
    """One (account, strategy)'s risk appetite. Percentages are fractions (0.01 = 1%).
    None = that limit is not checked."""

    capital_allocation_pct: float
    risk_pct_per_trade: float
    max_risk_per_trade_abs: Optional[float] = None
    max_open_positions: Optional[int] = 1
    max_leverage: float = 1.0                     # crypto: never exceeded on any order
    max_loss_per_day_pct: Optional[float] = None
    max_profit_per_day_pct: Optional[float] = None
    max_trades_per_day: Optional[int] = None
    max_exposure_per_underlying_pct: Optional[float] = None   # on NOTIONAL
    max_total_exposure_pct: Optional[float] = None            # on NOTIONAL
    max_drawdown_pct_pause: Optional[float] = None
    consecutive_loss_pause: Optional[int] = None

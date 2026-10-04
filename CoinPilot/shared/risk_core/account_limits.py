from dataclasses import dataclass, fields
from typing import Optional


@dataclass
class AccountLimits:
    """Guardrails across EVERY strategy of one account, measured against the
    account's starting capital. Exposure is measured on notional."""

    max_open_positions: Optional[int] = None
    max_risk_per_trade_abs: Optional[float] = None
    max_loss_per_day_pct: Optional[float] = None
    max_profit_per_day_pct: Optional[float] = None
    max_trades_per_day: Optional[int] = None
    max_exposure_per_underlying_pct: Optional[float] = None
    max_total_exposure_pct: Optional[float] = None
    max_drawdown_pct_pause: Optional[float] = None
    consecutive_loss_pause: Optional[int] = None


LIMIT_KEYS = [f.name for f in fields(AccountLimits)]

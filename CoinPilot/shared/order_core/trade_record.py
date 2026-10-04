import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class TradeRecord:
    strategy_id: str
    symbol: str
    time: dt.datetime
    side: str                      # BUY / SELL
    price: float
    size: float                    # contracts
    status: str                    # 'filled' is what reporting keeps
    contract: Optional[str] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    reason: Optional[str] = None
    entry_number: Optional[int] = None
    intent: str = "open"           # open / close
    leverage: float = 1.0
    fees: float = 0.0
    funding: float = 0.0
    order_id: Optional[str] = None
    analysis: Dict[str, Any] = field(default_factory=dict, repr=False)

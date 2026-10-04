from config_files.instrument_config import get_tick_size


class SlippageModel:
    """Moves every fill against you by max(slippage_pct x price, min_ticks x tick)."""

    def __init__(self, slippage_pct=0.0002, min_ticks=1):
        self.slippage_pct = slippage_pct
        self.min_ticks = min_ticks

    def apply(self, price, side, symbol):
        try:
            tick = get_tick_size(symbol)
        except KeyError:
            tick = 0.0
        s = max(price * self.slippage_pct, self.min_ticks * tick)
        return price + s if side.upper() == "BUY" else price - s

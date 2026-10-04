class DeltaCostModel:
    """Delta Exchange India futures fees. Pessimistic: market orders pay taker.

    Assumed rates (NOT yet verified against the current rate card -- confirm
    at https://www.delta.exchange/fees and update the constants):
      taker 0.05% of notional, maker 0.02% of notional, + 18% GST on the fee.
    Funding is not modelled yet (no funding history stored) -- backtest PnL
    for positions held across 8-hourly funding times is therefore optimistic
    by the funding paid.
    """

    TAKER_FEE = 0.0005
    MAKER_FEE = 0.0002
    GST_ON_FEES = 0.18

    def __init__(self, taker=TAKER_FEE, maker=MAKER_FEE, gst=GST_ON_FEES):
        self.taker, self.maker, self.gst = taker, maker, gst

    def fee(self, notional, maker=False):
        rate = self.maker if maker else self.taker
        return abs(notional) * rate * (1 + self.gst)

"""The one loop that drives strategies, minute by minute. The backtest and the
live engine both call step(); only where bars come from and where orders go
differ.

For every closed 1-minute bar M:
  1. every strategy: on_minute(symbol, M)   (exits + armed entries on bar M)
  2. if M closes a bar of the strategy's timeframe: on_bar(symbol, tf, M)
"""

import pandas as pd


class StrategyRunner:
    def __init__(self, strategies, contexts):
        self.strategies = strategies          # list of BaseStrategy
        self.contexts = contexts              # symbol -> SymbolContextManager

    def step(self, symbol, minute):
        ctx = self.contexts[symbol]
        ctx.advance(minute)
        for s in self.strategies:
            if symbol in s.ctx:
                s.on_minute(symbol, minute)
        for s in self.strategies:
            if symbol in s.ctx and ctx.closes_bar(s.timeframe, minute):
                s.on_bar(symbol, s.timeframe, minute)

    def run(self, start=None, end=None):
        """Backtest / replay: walk every stored 1m bar in order."""
        for symbol, ctx in self.contexts.items():
            idx = ctx.one_minute.index
            if start is not None:
                idx = idx[idx >= pd.Timestamp(start)]
            if end is not None:
                idx = idx[idx <= pd.Timestamp(end)]
            for minute in idx:
                self.step(symbol, minute)

"""What an account (or one strategy of it) has done so far, rebuilt from its
order managers' trade logs. Crypto: positions are SIGNED (short < 0), matched
at average cost on both sides; exposure is NOTIONAL (|size| x price x
contract_value). PnL is realised and before costs, plus any funding recorded
on the trade records. Only 'filled' records count."""

from collections import defaultdict

import pandas as pd

EPS = 1e-9


class LedgerStats:
    def __init__(self):
        self.open_contracts = {}      # contract -> {"size" (signed), "avg_price", "symbol", "strategy", "leverage"}
        self.opens_by_day = defaultdict(int)
        self.realised_by_day = defaultdict(float)
        self.closed_positions = []    # [(day, pnl)]
        self.cum_pnl = 0.0
        self.peak_pnl = 0.0
        self.exposure_by_underlying = defaultdict(float)
        self.exposure_total = 0.0
        self.margin_total = 0.0

    @property
    def open_count(self):
        return len(self.open_contracts)

    def is_open(self, contract):
        return contract in self.open_contracts

    def opens_on(self, day):
        return self.opens_by_day.get(day, 0)

    def realised_on(self, day):
        return self.realised_by_day.get(day, 0.0)

    def losing_streak_on(self, day):
        n = 0
        for d, pnl in reversed(self.closed_positions):
            if d != day or pnl >= 0:
                break
            n += 1
        return n

    @property
    def drawdown(self):
        return self.peak_pnl - self.cum_pnl


class PositionLedger:
    def __init__(self, contract_value_fn, day_fn=None):
        self.contract_value_fn = contract_value_fn
        # day_fn maps a timestamp to its trading day (trading_day_reset_utc)
        self.day_fn = day_fn or (lambda t: pd.Timestamp(t).date())
        self._managers = []

    def register(self, order_manager):
        if order_manager not in self._managers:
            self._managers.append(order_manager)

    def _records(self, strategy=None):
        rows = []
        for om in self._managers:
            if strategy is not None and om.strategy_id != strategy:
                continue
            for r in om.get_trade_log():
                rows.append((pd.Timestamp(r.time), om.strategy_id, r))
        rows.sort(key=lambda x: x[0])
        return rows

    def stats(self, strategy=None):
        s = LedgerStats()
        pos_pnl = {}
        for t, strat, r in self._records(strategy):
            if str(r.status).lower() != "filled" or r.size is None or float(r.size) <= 0:
                continue
            qty = float(r.size) * (1 if (r.side or "").upper() == "BUY" else -1)
            price, contract, day = float(r.price), r.contract or r.symbol, self.day_fn(t)
            cv = self.contract_value_fn(r.symbol)
            pos = s.open_contracts.get(contract)
            funding = float(getattr(r, "funding", 0) or 0)

            if pos is None or pos["size"] == 0 or (pos["size"] > 0) == (qty > 0):
                # open or add in the same direction
                if pos is None:
                    pos = s.open_contracts[contract] = {"size": 0.0, "avg_price": 0.0, "symbol": r.symbol,
                                                        "strategy": strat, "leverage": float(r.leverage or 1)}
                    pos_pnl[contract] = 0.0
                    s.opens_by_day[day] += 1
                new = pos["size"] + qty
                pos["avg_price"] = (pos["avg_price"] * abs(pos["size"]) + price * abs(qty)) / abs(new)
                pos["size"] = new
                continue

            # reduce / close (any excess beyond the open size is ignored, never flips)
            close_qty = min(abs(qty), abs(pos["size"]))
            direction = 1 if pos["size"] > 0 else -1
            pnl = (price - pos["avg_price"]) * close_qty * cv * direction + funding
            pos["size"] -= direction * close_qty
            pos_pnl[contract] += pnl
            s.realised_by_day[day] += pnl
            s.cum_pnl += pnl
            s.peak_pnl = max(s.peak_pnl, s.cum_pnl)
            if abs(pos["size"]) <= EPS:
                s.closed_positions.append((day, pos_pnl.pop(contract)))
                del s.open_contracts[contract]

        for pos in s.open_contracts.values():
            notional = abs(pos["size"]) * pos["avg_price"] * self.contract_value_fn(pos["symbol"])
            s.exposure_total += notional
            s.exposure_by_underlying[pos["symbol"]] += notional
            s.margin_total += notional / max(pos["leverage"], 1.0)
        return s

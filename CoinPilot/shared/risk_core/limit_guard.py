import math


class LimitGuard:
    """Account scope, then strategy scope, on every ENTRY. Exits are never blocked.
    Blocking: max_open_positions / max_trades_per_day (new positions only),
    daily loss/profit, drawdown pause, consecutive-loss pause.
    Sizing (shrink to fit): total / per-underlying exposure, on NOTIONAL."""

    def __init__(self, ledger, account_limits, starting_capital_fn, contract_value_fn):
        self.ledger = ledger
        self.account_limits = account_limits
        self.starting_capital_fn = starting_capital_fn
        self.contract_value_fn = contract_value_fn

    def _scopes(self, strategy_id, profile, allocated_capital):
        scopes = []
        if self.account_limits is not None:
            scopes.append(("Account", None, self.account_limits, self.starting_capital_fn()))
        if profile is not None:
            scopes.append((strategy_id, strategy_id, profile, allocated_capital))
        return scopes

    def apply(self, order, size, strategy_id, profile, allocated_capital, now):
        symbol = order["symbol"]
        contract = order.get("contract", symbol)
        notional_per_contract = float(order["price"]) * self.contract_value_fn(symbol)
        day = self.ledger.day_fn(now)

        for label, scope_strategy, lim, base in self._scopes(strategy_id, profile, allocated_capital):
            st = self.ledger.stats(strategy=scope_strategy)
            is_new = not st.is_open(contract)
            if is_new and lim.max_open_positions is not None and st.open_count >= lim.max_open_positions:
                return False, f"{label} limit: max open positions reached ({lim.max_open_positions}).", 0
            if is_new and lim.max_trades_per_day is not None and st.opens_on(day) >= lim.max_trades_per_day:
                return False, f"{label} limit: max trades per day reached ({lim.max_trades_per_day}).", 0
            if base:
                if lim.max_loss_per_day_pct is not None and st.realised_on(day) <= -lim.max_loss_per_day_pct * base:
                    return False, f"{label} limit: daily loss limit hit ({st.realised_on(day):.2f}).", 0
                if lim.max_profit_per_day_pct is not None and st.realised_on(day) >= lim.max_profit_per_day_pct * base:
                    return False, f"{label} limit: daily profit target reached ({st.realised_on(day):.2f}).", 0
                if lim.max_drawdown_pct_pause is not None and st.drawdown >= lim.max_drawdown_pct_pause * base:
                    return False, f"{label} limit: paused, drawdown {st.drawdown:.2f}.", 0
            if lim.consecutive_loss_pause is not None and st.losing_streak_on(day) >= lim.consecutive_loss_pause:
                return False, f"{label} limit: paused after {lim.consecutive_loss_pause} losses in a row today.", 0
            if base and notional_per_contract > 0:
                caps = []
                if lim.max_total_exposure_pct is not None:
                    caps.append(("total exposure", lim.max_total_exposure_pct * base - st.exposure_total))
                if lim.max_exposure_per_underlying_pct is not None:
                    caps.append((f"{symbol} exposure",
                                 lim.max_exposure_per_underlying_pct * base - st.exposure_by_underlying.get(symbol, 0.0)))
                for name, headroom in caps:
                    fit = math.floor(max(headroom, 0) / notional_per_contract)
                    if fit < 1:
                        return False, f"{label} limit: {name} cap leaves no room for 1 contract.", 0
                    size = min(size, fit)
        return True, "Within account and strategy limits.", size

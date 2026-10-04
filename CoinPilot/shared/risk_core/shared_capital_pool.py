from shared.risk_core.capital_allocation import CapitalAllocationManager


class SharedCapitalPool:
    """One pool per ACCOUNT (shared_capital_pct x balance, pinned once).
    ceiling  = capital_allocation_pct x pool
    usable   = min(ceiling, pool - MARGIN held by the account's OTHER strategies)
    Crypto: capital held by an open position is its margin (notional / leverage)."""

    def __init__(self, account_id, shared_capital_pct, capital_allocation_mgr: CapitalAllocationManager, ledger):
        self.account_id = account_id
        self.shared_capital_pct = shared_capital_pct
        self.capital_allocation_mgr = capital_allocation_mgr
        self.ledger = ledger
        self.key = CapitalAllocationManager.shared_pool_key(account_id)

    def pool(self, current_balance):
        return self.capital_allocation_mgr.get_or_create(self.key, current_balance, self.shared_capital_pct)

    def pinned_pool(self):
        return self.capital_allocation_mgr.get_pinned_value(self.key)

    def ceiling(self, pool, risk_profile):
        return risk_profile.capital_allocation_pct * pool

    def pinned_ceiling(self, risk_profile):
        pool = self.pinned_pool()
        return None if pool is None else self.ceiling(pool, risk_profile)

    def deployed(self, strategy_id):
        own = others = 0.0
        for pos in self.ledger.stats().open_contracts.values():
            margin = abs(pos["size"]) * pos["avg_price"] * self.ledger.contract_value_fn(pos["symbol"]) / max(pos["leverage"], 1.0)
            if pos["strategy"] == strategy_id:
                own += margin
            else:
                others += margin
        return own, others

    def usable(self, strategy_id, risk_profile, current_balance):
        pool = self.pool(current_balance)
        ceiling = self.ceiling(pool, risk_profile)
        own, others = self.deployed(strategy_id)
        return max(0.0, min(ceiling, pool - others)), ceiling, own

    @staticmethod
    def deployable(usable_capital, own_deployed):
        return max(0.0, usable_capital - own_deployed)

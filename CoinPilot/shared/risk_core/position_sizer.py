import math

from shared.risk_core.capital_allocation import CapitalAllocationManager


class PositionSizer:
    """RiskProfile -> contract count for one entry. Sizes off PINNED capital
    (fixed slice, or usable share of the shared pool), never the live balance."""

    def __init__(self, risk_manager, capital_allocation_mgr: CapitalAllocationManager, shared_pool=None):
        self.risk_manager = risk_manager
        self.capital_allocation_mgr = capital_allocation_mgr
        self.shared_pool = shared_pool

    def get_risk_budget(self, account_id, strategy_id, risk_profile, current_balance):
        if self.shared_pool is not None:
            usable, ceiling, _ = self.shared_pool.usable(strategy_id, risk_profile, current_balance)
            base, allocated = usable, ceiling
        else:
            key = CapitalAllocationManager.allocation_key(account_id, strategy_id)
            allocated = self.capital_allocation_mgr.get_or_create(key, current_balance, risk_profile.capital_allocation_pct)
            base = allocated
        budget = base * risk_profile.risk_pct_per_trade
        if risk_profile.max_risk_per_trade_abs is not None:
            budget = min(budget, risk_profile.max_risk_per_trade_abs)
        return budget, allocated

    def size_order(self, order, account_id, strategy_id, risk_profile, current_balance, leverage):
        usable_capital = own_deployed = None
        if self.shared_pool is not None:
            usable_capital, _, own_deployed = self.shared_pool.usable(strategy_id, risk_profile, current_balance)
        risk_budget, allocated_capital = self.get_risk_budget(account_id, strategy_id, risk_profile, current_balance)

        price = float(order["price"])
        stop_points = abs(price - float(order["sl"]))
        requested = self.risk_manager.calculate_quantity(order["symbol"], risk_budget, stop_points)
        ok, message, allowed = self.risk_manager.validate_order(order, risk_budget, leverage)

        if ok and usable_capital is not None:
            margin_per_contract = price * self.risk_manager.get_contract_value_fn(order["symbol"]) / max(leverage, 1.0)
            if margin_per_contract > 0:
                fit = math.floor(self.shared_pool.deployable(usable_capital, own_deployed) / margin_per_contract)
                if fit < 1:
                    ok, allowed = False, 0
                    message = (f"Shared pool: no free margin for 1 contract (usable {usable_capital:.2f}, "
                               f"held {own_deployed:.2f}, 1 contract {margin_per_contract:.2f}).")
                else:
                    allowed = min(allowed, fit)

        return {
            "ok": ok, "message": message,
            "requested_contracts": requested, "allowed_contracts": allowed,
            "fill_coefficient": (allowed / requested) if requested else 0.0,
            "risk_budget": risk_budget, "allocated_capital": allocated_capital,
            "usable_capital": usable_capital, "leverage": leverage,
        }

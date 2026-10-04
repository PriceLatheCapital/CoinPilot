import math

# Rough isolated-margin liquidation estimate; Delta's real figure also depends
# on fees and the product's maintenance margin tiers. Used only to REJECT an
# entry whose stop sits beyond liquidation, so being conservative is fine.
DEFAULT_MAINTENANCE_MARGIN = 0.005


def estimate_liquidation_price(side, entry, leverage, maintenance_margin=DEFAULT_MAINTENANCE_MARGIN):
    lev = max(float(leverage), 1.0)
    if side == "BUY":
        return entry * (1 - 1 / lev + maintenance_margin)
    return entry * (1 + 1 / lev - maintenance_margin)


class RiskManager:
    """Broker-agnostic. Crypto: the cash check is MARGIN (notional / leverage)
    against available margin; size shrinks until it fits instead of erroring."""

    def __init__(self, get_balance_fn, get_contract_value_fn, max_open_positions=None, get_open_positions_fn=None):
        self.get_balance_fn = get_balance_fn
        self.get_contract_value_fn = get_contract_value_fn
        self.max_open_positions = max_open_positions
        self.get_open_positions_fn = get_open_positions_fn or (lambda: 0)

    def calculate_quantity(self, symbol, risk_budget, stop_points):
        cv = self.get_contract_value_fn(symbol)
        if stop_points <= 0 or cv <= 0:
            return 0
        return max(math.floor(risk_budget / (stop_points * cv)), 0)

    def validate_order(self, order, risk_budget, leverage):
        """(ok, message, allowed_contracts)."""
        symbol = order["symbol"]
        price = float(order["price"])
        sl = float(order["sl"])
        side = order["side"].upper()
        stop_points = abs(price - sl)
        cv = self.get_contract_value_fn(symbol)
        allowed = self.calculate_quantity(symbol, risk_budget, stop_points)
        if allowed == 0:
            if stop_points <= 0 or cv <= 0:
                return False, "Invalid stop loss or contract value; cannot size.", 0
            return False, (f"Risk budget {risk_budget:.2f} is below one contract's risk "
                           f"({stop_points:.2f} x {cv} = {stop_points * cv:.4f})."), 0

        if (side == "BUY" and sl >= price) or (side == "SELL" and sl <= price):
            return False, f"Stop {sl} is on the wrong side of entry {price} for a {side}.", 0

        liq = estimate_liquidation_price(side, price, leverage)
        if (side == "BUY" and sl <= liq) or (side == "SELL" and sl >= liq):
            return False, f"Stop {sl} is beyond the estimated liquidation price {liq:.2f} at {leverage}x.", 0

        if self.max_open_positions is not None and self.get_open_positions_fn() >= self.max_open_positions:
            return False, f"Max open positions reached ({self.max_open_positions})", 0

        available = float(self.get_balance_fn())
        margin_per_contract = price * cv / max(float(leverage), 1.0)
        fit = math.floor(available / margin_per_contract) if margin_per_contract > 0 else 0
        if fit < 1:
            return False, (f"Insufficient margin for 1 contract (needs {margin_per_contract:.2f}, "
                           f"available {available:.2f})."), 0
        allowed = min(allowed, fit)
        return True, "Order risk check passed.", allowed

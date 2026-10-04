"""Four distinct return metrics -- never substitute one for another."""


def return_on_capital_used(pnl, margin_used):
    return pnl / margin_used if margin_used else 0.0


def plain_return(entry, exit_, side):
    if not entry:
        return 0.0
    r = (exit_ - entry) / entry
    return r if side.upper() in ("BUY", "LONG") else -r


def return_on_allocated_capital(period_pnl, allocated_capital):
    return period_pnl / allocated_capital if allocated_capital else 0.0


def return_on_starting_capital(period_pnl, starting_capital):
    return period_pnl / starting_capital if starting_capital else 0.0


def position_coefficient(invested, allocated):
    return invested / allocated if allocated else 0.0

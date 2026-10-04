class AccountManager:
    """In-memory account for backtests: same get_cash_balance() interface as a
    real broker client. Cash = equity; available = equity - margin locked."""

    def __init__(self, init_cash):
        self.init_cash = float(init_cash)
        self.realised = 0.0
        self.fees = 0.0
        self.margin_locked = 0.0

    @property
    def equity(self):
        return self.init_cash + self.realised - self.fees

    def get_cash_balance(self):
        return self.equity - self.margin_locked

    def get_positions(self):
        return []

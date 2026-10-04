import datetime as dt

from shared.utils.state_manager import load_json, save_json_atomic


class CapitalAllocationManager:
    """Pins a capital figure once per key and returns that same figure on every
    later lookup -- never recomputed from a fluctuating balance. reset() is the
    only way to change it and is never called as a side effect of trading;
    every reset is kept in the key's history."""

    def __init__(self, state_file_path):
        self.state_file_path = state_file_path

    @staticmethod
    def allocation_key(account_id, strategy_id):
        return f"{account_id}__{strategy_id}__allocated_capital"

    @staticmethod
    def shared_pool_key(account_id):
        return f"{account_id}__shared_pool__allocated_capital"

    @staticmethod
    def starting_capital_key(account_id):
        return f"{account_id}__starting_total_capital"

    def _load_all(self):
        return load_json(self.state_file_path, {})

    def _save_all(self, data):
        save_json_atomic(self.state_file_path, data)

    @staticmethod
    def _now():
        return dt.datetime.now(dt.timezone.utc).isoformat()

    def get_or_create(self, key, current_balance, pct_of_balance):
        data = self._load_all()
        entry = data.get(key)
        if entry is not None:
            return entry["value"]
        value = pct_of_balance * current_balance
        data[key] = {"value": value, "pct_of_balance": pct_of_balance, "balance_at_set": current_balance,
                     "set_at": self._now(), "history": []}
        self._save_all(data)
        return value

    def reset(self, key, current_balance, pct_of_balance):
        data = self._load_all()
        old = data.get(key)
        new_value = pct_of_balance * current_balance
        history = list((old or {}).get("history", []))
        if old is not None:
            history.append({"old_value": old["value"], "new_value": new_value, "reset_at": self._now()})
        data[key] = {"value": new_value, "pct_of_balance": pct_of_balance, "balance_at_set": current_balance,
                     "set_at": self._now(), "history": history}
        self._save_all(data)
        return new_value

    def get_pinned_value(self, key):
        entry = self._load_all().get(key)
        return entry["value"] if entry is not None else None

    def get_entry(self, key):
        return self._load_all().get(key)

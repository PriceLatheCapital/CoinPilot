"""Read-only capital lookups for reporting and the dashboard."""

from config_files.project_config import CAPITAL_ALLOCATION_STATE_PATH
from shared.risk_core.capital_allocation import CapitalAllocationManager


def pinned_entries(state_path=CAPITAL_ALLOCATION_STATE_PATH):
    return CapitalAllocationManager(state_path)._load_all()


def starting_capital(account_id, state_path=CAPITAL_ALLOCATION_STATE_PATH):
    return CapitalAllocationManager(state_path).get_pinned_value(
        CapitalAllocationManager.starting_capital_key(account_id))

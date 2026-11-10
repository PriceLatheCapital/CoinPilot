# Project instructions

CoinPilot is a Delta Exchange crypto trading system with shared backtest and live
strategy execution, account risk controls, Telegram notifications, and a dashboard.

## Required reading

- Read `CLAUDE.md` and `CoinPilot/README.md` before making changes.
- Read `docs/ARCHITECTURE.md` before changing structure, risk, sizing, or order routing.
- Read the relevant component README and strategy rules before editing that component.

## Keep changes necessary

- Add only the code required to complete the requested task.
- Do not add speculative features, unused helpers, abstractions, or dependencies.
- Do not update unrelated code, formatting, configuration, or documentation.
- Reuse existing implementations and follow the project's established patterns.
- Preserve existing user changes; do not overwrite or revert unrelated work.
- Validate changes with relevant checks; keep verification proportional to the change.

## Preserve project contracts

- Put new application code in `CoinPilot/` and run application commands from that folder.
- Keep `app/` and `python_classes/` as legacy reference code; do not add to them.
- Preserve the shared backtest/live strategy, exit, sizing, and limit-check code path.
- Wrap the existing Delta candle code in `CoinPilot/shared/data_fetcher/`; do not rewrite it.
- Follow the architecture contract for risk, sizing, and order routing; clarify ambiguous requirements before changing them.

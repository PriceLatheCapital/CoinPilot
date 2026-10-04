# Crypto Bot — Requirements & Architecture Spec

> **Purpose of this document.** This spec describes how the existing **TradePilot** project (Indian
> index options, Angel One / Zerodha) is structured, and how the new **crypto project (Delta
> Exchange)** must copy that structure. Hand this file to the coding agent working on the crypto
> project, ideally as `docs/ARCHITECTURE.md` and referenced from that repo's `CLAUDE.md`.
>
> Rules for the agent reading this:
> 1. **Copy the structure and the contracts between layers exactly.** Folder names, config shapes,
>    the order dict, the risk pipeline, the store schema and the dashboard API are all specified
>    below. Do not invent a different architecture.
> 2. **Where crypto differs from Indian options, this document says so explicitly** (marked
>    **⚠ CRYPTO DIFFERENCE**). Follow those notes rather than copying TradePilot literally.
> 3. **Candle formation and Delta-specific market-data code already exist in the crypto project.
>    Do not rewrite them.** Wrap them behind the interfaces described in §7. See §7 before
>    touching any data code.
> 4. When something here is ambiguous, ask. Do not guess on risk, sizing or order routing.

---

## 0. Contents

1. Core principles (non-negotiable)
2. Folder structure
3. Accounts, credentials and config files
4. Risk & capital allocation
5. Order pipeline (strategy → order manager → broker)
6. Execution modes: signal / paper (Delta testnet) / live
7. Market data & candle formation (**existing Delta code — keep it**)
8. Strategy layer
9. Live engine
10. Persistence: live store (SQLite), state files, backtest results
11. Dashboard
12. Notifications (Telegram)
13. Backtesting & reporting
14. Launch scripts, logging, tests
15. Libraries
16. Build order (phases)
17. Things to avoid (lessons from TradePilot)

---

## 1. Core principles (non-negotiable)

These are what make TradePilot work. Keep all of them.

1. **One code path for backtest and live.** Strategies, exits, sizing and limit checks are the
   *same functions* in both. Live only differs in where bars come from and where orders go. A
   parity test (§14) proves a replayed day matches the backtest.
2. **Layers talk through small, duck-typed interfaces**: strategy → `OrderManager.process_order(order_dict)`
   → `broker_order.place_order(...)`. A strategy never knows which broker, which account, or
   whether the fill is real.
3. **Credentials, risk config and strategy config are separate files.** Nothing risk-related lives
   in a credentials file; no secret ever lives in a risk or strategy file.
4. **Capital is pinned, never recomputed from a fluctuating balance.** Sizing uses a pinned figure
   that only changes on an explicit, logged re-pin (§4.4).
5. **Master + clients.** "master" is the account that generates signals; clients copy it. Master
   is not special in the risk layer — it's sized through the exact same mechanism as a client.
6. **One broker connection per account, one OrderManager per (account, strategy), one
   LimitGuard + PositionLedger per account.** So every strategy of an account sees the same cash
   and the same open positions.
7. **Mode is decided when a position opens and sticks to it.** An exit always goes the way its
   entry went (paper exit for a paper entry, real exit for a real entry), even if the switch is
   flipped mid-trade.
8. **Everything that happens is recorded** (SQLite store + daily log file + Telegram), and the
   engine can restart mid-session and rebuild its state.
9. **Config edits are atomic** (write temp file → `os.replace`) with a `.bak` and an audit log.
10. **Pessimistic costs.** Backtest results include fees + slippage, choosing the more expensive
    reading when ambiguous.

---

## 2. Folder structure

TradePilot's layout (repo root → `TradePilot/` package dir). Reproduce it with crypto names.
Run everything from the inner package dir (`python -m live_engine.run`, `uvicorn dashboard.app.main:app`).

```
CryptoPilot/                         # repo root
├── requirements.txt
├── run_live.bat                     # starts live engine
├── run_dashboard.bat                # starts dashboard on a fixed port, opens browser
├── run_check.bat                    # read-only pre-flight check (no orders, no Telegram)
├── stop_dashboard.bat               # kills whatever listens on the dashboard port
├── .gitignore
└── CryptoPilot/                     # python package root (cwd for all commands)
    ├── brokers/
    │   ├── delta/                   # Delta Exchange (prod + testnet, same code, different base URL)
    │   │   ├── delta_client.py      # auth, balances, positions, instruments, history
    │   │   ├── delta_orders.py      # place/modify/cancel/get_order_details/get_executed_price
    │   │   └── delta_websocket.py   # EXISTING ws code goes here / is imported from here
    │   └── backtester/              # simulated broker for backtests
    │       ├── account_manager.py   # in-memory cash/positions (TradePilot: vectorbtpro AccountState)
    │       └── backtest_orders.py   # same interface as delta_orders.py
    ├── client_manager/
    │   ├── client_config.py         # ClientAccountConfig
    │   ├── loaders/
    │   │   ├── account_credentials_loader.py
    │   │   ├── account_risk_loader.py
    │   │   └── account_capital_loader.py    # read-only capital lookups for reporting/dashboard
    │   ├── runtime/
    │   │   ├── master_broker_builder.py
    │   │   ├── client_broker_builder.py
    │   │   └── strategy_runtime.py          # build_multi_strategy_runtime([...])
    │   └── state/
    │       ├── capital_allocation_state.json  # pinned capital (gitignored)
    │       └── risk_config_audit.jsonl        # dashboard edit audit (gitignored)
    ├── config_files/
    │   ├── project_config.py        # timezone, data dirs, reporting constants
    │   ├── instrument_config.py     # per-symbol contract_value / tick_size / fallback values
    │   ├── live_config.json         # per-strategy enabled / execution mode, engine settings
    │   ├── telegram_config.json     # (gitignored)
    │   └── accounts/
    │       ├── master_credentials.json   # (gitignored)
    │       ├── client_credentials.json   # (gitignored)
    │       ├── master_risk_config.json   # (gitignored — contains balances)
    │       └── client_risk_config.json   # (gitignored)
    ├── shared/
    │   ├── risk_core/               # §4 — copy this module's design 1:1
    │   │   ├── risk_profile.py
    │   │   ├── account_limits.py
    │   │   ├── capital_allocation.py
    │   │   ├── shared_capital_pool.py
    │   │   ├── position_sizer.py
    │   │   ├── position_ledger.py
    │   │   ├── limit_guard.py
    │   │   ├── risk_manager.py
    │   │   └── returns.py
    │   ├── order_core/
    │   │   ├── trade_record.py
    │   │   ├── order_manager_plus.py    # OrderManager
    │   │   └── smart_order_manager.py   # master → clients copy
    │   ├── execution_cost/
    │   │   ├── cost_model.py            # Delta maker/taker fees + GST, funding
    │   │   └── slippage_model.py
    │   ├── trade_manager/
    │   │   ├── trade_filter.py          # pairs fills into trades, builds return chain
    │   │   ├── trade_summary.py         # performance stats
    │   │   ├── results_store.py         # backtest result files
    │   │   └── excursions.py            # MAE/MFE
    │   ├── data_fetcher/                # history loaders (EXISTING Delta candle code lives/is wrapped here)
    │   ├── indicators/
    │   ├── sender/telegram_manager.py
    │   └── utils/state_manager.py       # JSON load/save helpers
    ├── strategy_manager/
    │   └── symbol_context_manager.py    # per-symbol indicator context at a timeframe
    ├── strategies/
    │   ├── base_strategy.py
    │   ├── strategy_utils.py
    │   ├── strategy_exits_bt.py         # exit checks (used by backtest AND live)
    │   └── <strategy_name>/
    │       ├── __init__.py
    │       ├── <strategy_name>.py
    │       ├── <strategy_name>_config.py
    │       └── exit_rules.md            # human-readable rules for this strategy
    ├── live_engine/
    │   ├── README.md
    │   ├── run.py               # CLI: (default) live | --replay YYYY-MM-DD | --check
    │   ├── settings.py          # live_config.json load/save + shared paths
    │   ├── live_session.py      # one live session start→finish
    │   ├── engine.py            # LiveEngine.step(bar_time) etc.
    │   ├── market_data.py       # BarStore + feed adapters (wraps existing candle code)
    │   ├── broker_router.py     # signal / paper / live execution per order
    │   ├── strategy_factory.py  # builds strategies exactly like the backtest notebooks do
    │   ├── store.py             # SQLite LiveStore
    │   ├── notifier.py          # Telegram, background thread
    │   ├── messages.py          # every Telegram message template
    │   ├── clock.py             # RealClock (swappable for tests)
    │   ├── replay.py            # run a past day through the live engine
    │   ├── check.py             # read-only pre-flight
    │   └── tests/
    ├── dashboard/
    │   ├── app/main.py          # FastAPI app
    │   ├── app/serialize.py     # NaN/numpy/Timestamp → JSON-safe
    │   ├── analytics/metrics.py # all stats/curves, shared by backtest & live
    │   ├── backtest/backtest_source.py
    │   ├── live/live_source.py
    │   ├── config_handler/risk_config_handler.py
    │   └── frontend/            # static, no build step
    │       ├── index.html
    │       ├── css/app.css
    │       └── js/{app,api,ui,format,charts}.js + js/pages/*.js
    ├── dev_strategies/          # research notebooks (dev_<name>_risk_wired.ipynb)
    ├── analysis/                # one-off study scripts
    ├── strategies_data/         # backtest outputs (gitignored)
    ├── live_data/               # live.db, live_capital_state.json (gitignored)
    └── logs/                    # live_YYYY-MM-DD.log (gitignored)
```

---

## 3. Accounts, credentials and config files

### 3.1 Account model

- `master` — the signal-generating account. Can hold credentials for **several environments at
  once** with one `active_broker` switch, so you can flip between testnet, production and the
  backtester by editing one field.
- **clients** — copy-trade accounts, each with exactly **one** broker connection.

**⚠ CRYPTO DIFFERENCE:** Delta has a separate **testnet (paper) environment** with its own API
keys and its own base URLs. Model it as its own broker option, not as a flag on the same keys:

### 3.2 `config_files/accounts/master_credentials.json` (gitignored)

```json
{
  "master": {
    "active_broker": "DeltaTestnet",
    "broker_options": {
      "DeltaTestnet":    { "api_key": "...", "api_secret": "..." },
      "DeltaProduction": { "api_key": "...", "api_secret": "..." }
    }
  }
}
```
`active_broker` ∈ `"DeltaTestnet" | "DeltaProduction" | "BackTester"`. Switching is a one-line
edit, never code. Base URLs for each environment live in code (`brokers/delta/delta_client.py`),
not in the credentials file — verify the current India prod/testnet REST and websocket URLs
against Delta's API docs when implementing.

### 3.3 `config_files/accounts/client_credentials.json` (gitignored)

```json
{
  "ClientA": {
    "broker": "DeltaProduction",
    "live": true,
    "broker_credentials": { "api_key": "...", "api_secret": "..." }
  },
  "ClientB_paper": {
    "broker": "DeltaTestnet",
    "live": false,
    "broker_credentials": { "api_key": "...", "api_secret": "..." }
  }
}
```

Loader (`account_credentials_loader.py`) — two functions only:
- `load_account_credentials(account_id, path=CLIENT_CREDENTIALS_PATH)` → raises `KeyError` if missing.
- `load_master_broker_credentials(path=MASTER_CREDENTIALS_PATH)` → `(active_broker, credentials)`.

### 3.4 Risk config (same shape for master and clients, different files)

`master_risk_config.json` / `client_risk_config.json`, keyed by account id:

```json
{
  "master": {
    "account_balance": 10000,
    "allocation_mode": "shared",
    "shared_capital_pct": 0.9,
    "enabled_strategies": ["StratA", "StratB"],
    "account_limits": {
      "max_open_positions": null,
      "max_risk_per_trade_abs": null,
      "max_loss_per_day_pct": null,
      "max_profit_per_day_pct": null,
      "max_trades_per_day": null,
      "max_exposure_per_underlying_pct": null,
      "max_total_exposure_pct": null,
      "max_drawdown_pct_pause": null,
      "consecutive_loss_pause": null
    },
    "strategies": {
      "StratA": {
        "capital_allocation_pct": 1.0,
        "risk_pct_per_trade": 0.01,
        "max_open_positions": 3,
        "max_leverage": 5,
        "max_risk_per_trade_abs": null,
        "max_loss_per_day_pct": null,
        "max_profit_per_day_pct": null,
        "max_trades_per_day": null,
        "max_exposure_per_underlying_pct": null,
        "max_total_exposure_pct": null,
        "max_drawdown_pct_pause": null,
        "consecutive_loss_pause": null
      }
    }
  }
}
```

- `account_balance` is in the **account's settlement currency** (USD/USDT on Delta — see §4.6).
- `null` = limit not checked. Percentages are fractions (`0.01` = 1%).
- `max_leverage` is **new for crypto** (§4.6).
- Loader functions (`account_risk_loader.py`): `load_account_risk_entry`, `get_account_balance`,
  `get_enabled_strategies`, `get_allocation_mode` (→ `(mode, shared_capital_pct)`, mode ∈
  `fixed|shared`, default `fixed`, raise on anything else), `load_risk_profile(account, strategy)`
  (**raise `KeyError` if the strategy has no entry — never silently default**),
  `load_account_limits(account)` (missing block/field = no limit).

### 3.5 `config_files/live_config.json`

Read by the engine at start **and re-read while running** (so a dashboard toggle applies to the
next order without restart). Only the dashboard or a human writes it; the engine never does.

```json
{
  "account_id": "master",
  "strategies": {
    "StratA": { "enabled": true, "execution": "signal" },
    "StratB": { "enabled": true, "execution": "paper" }
  },
  "telegram_signals": true,
  "telegram_alerts": false,
  "copy_to_clients": false,
  "sizing_capital_override": null,
  "max_contracts_per_order": 1000,
  "order_fill_timeout_sec": 15,
  "flatten_time_utc": null,
  "trading_day_reset_utc": "00:00",
  "history_bars": 3000,
  "feed_stale_alert_sec": 30
}
```

- **⚠ CRYPTO DIFFERENCE:** TradePilot has a boolean `real_orders`. Crypto uses
  `execution ∈ "signal" | "paper" | "live"` (§6).
- **⚠ CRYPTO DIFFERENCE:** markets run 24/7. There is no market open/close. `flatten_time_utc`
  (optional, `null` = never) replaces TradePilot's `square_off_time`. `trading_day_reset_utc`
  defines where a "day" starts for daily limits (max loss per day, trades per day, etc.).
- `settings.py` holds `DEFAULTS` and deep-merges the file over them; `save_live_config` writes
  atomically (temp + `os.replace`).

### 3.6 `config_files/project_config.py` / `instrument_config.py`

- `project_config.py`: storage timezone (**UTC**), display timezone (Asia/Kolkata), data
  directory, `risk_free_rate`, etc. No secrets.
- `instrument_config.py`: single source of truth for per-symbol constants used by backtest and
  as a live fallback — `contract_value` (Delta's equivalent of lot size: underlying per contract),
  `tick_size`, `min_order_size`. Raises `KeyError` for unknown symbols. Live should prefer values
  from Delta's products endpoint and fall back to this file.

### 3.7 Secrets rules

- All `*credentials*.json`, `telegram_config.json`, risk configs, `state/`, `live_data/`, `logs/`
  are in `.gitignore`. Add a `*.example.json` for each with dummy values, committed.
- The dashboard reads credentials files **only for account names**, never returns or writes
  secrets.
- Testnet and production keys must never be interchangeable by accident: the Delta client should
  log which environment it connected to on startup and `run_check` must print it prominently.

---

## 4. Risk & capital allocation

Copy `shared/risk_core` from TradePilot's design. This section is the full contract.

### 4.1 `RiskProfile` (dataclass, per account × strategy)

Fields: `capital_allocation_pct`, `risk_pct_per_trade`, `max_risk_per_trade_abs`,
`max_open_positions`, `max_loss_per_day_pct`, `max_profit_per_day_pct`, `max_trades_per_day`,
`max_exposure_per_underlying_pct`, `max_total_exposure_pct`, `max_drawdown_pct_pause`,
`consecutive_loss_pause`, **+ `max_leverage` (crypto)**.

### 4.2 `AccountLimits` (dataclass, per account)

Same guardrail fields (all optional) applied across **all** strategies of the account, measured
against the account's **starting capital**. `LIMIT_KEYS = [f.name for f in fields(AccountLimits)]`.
The account's `max_risk_per_trade_abs` caps every strategy's own cap (take the min).

### 4.3 Allocation modes

- **fixed**: each strategy is sized off its own pinned slice = `capital_allocation_pct × account_balance`.
- **shared** (TradePilot's default in use): one pool per account = `shared_capital_pct × balance`,
  pinned once. Each strategy's **ceiling** = `capital_allocation_pct × pool`. **Usable capital** =
  `min(ceiling, pool − capital held by the account's OTHER strategies)`. A strategy's own open
  capital is not removed from usable (so split entries size off the same base) but is removed
  from what the *next* order may add (`deployable = usable − own_deployed`).

### 4.4 `CapitalAllocationManager` (pinning)

- Persists to `client_manager/state/capital_allocation_state.json`.
- Keys: `"{account}__{strategy}__allocated_capital"`, `"{account}__shared_pool__allocated_capital"`,
  `"{account}__starting_total_capital"`.
- `get_or_create(key, current_balance, pct)` → returns the pinned value if present (ignores
  `current_balance`), else computes, saves, returns.
- `reset(key, current_balance, pct)` → explicit re-pin; appends `{old_value,new_value,reset_at}` to
  the key's `history`. **Never called as a side effect of trading.**
- Each entry: `{value, pct_of_balance, balance_at_set, set_at, history: []}`.
- Live engine pins its own day/session pool in `live_data/live_capital_state.json` from the
  broker's available balance (or `sizing_capital_override`).

### 4.5 Sizing pipeline (`PositionSizer` → `RiskManager` → `LimitGuard`)

Per BUY/entry order:
1. `risk_budget = usable_or_allocated_capital × risk_pct_per_trade × order.risk_pct`, capped by
   `max_risk_per_trade_abs`.
2. `requested = floor(risk_budget / (|entry − sl| × contract_value))`.
3. `RiskManager.validate_order` — rejects zero stop/zero size with a clear message ("risk budget X
   is below one contract's risk Y"); checks `max_open_positions`; **downgrades size until the
   required capital fits available balance** (don't error, shrink).
4. Shared pool: shrink to what `deployable` allows; reject if not even 1 contract fits.
5. `LimitGuard.apply(order, size, strategy, profile, allocated_capital, now)` — checks the
   **account scope then the strategy scope**:
   - Blocking (order refused): `max_open_positions`, `max_trades_per_day` (both only for a NEW
     position; adding to an open one passes), `max_loss_per_day_pct`, `max_profit_per_day_pct`,
     `max_drawdown_pct_pause`, `consecutive_loss_pause`.
   - Sizing (shrink to fit, refuse only if < 1): `max_total_exposure_pct`, `max_exposure_per_underlying_pct`.
   - Exits/reduce orders are **never** blocked.
6. Return a sizing dict: `ok, message, requested_lots, allowed_lots, fill_coefficient,
   risk_budget, allocated_capital, usable_capital` and attach it to the trade record's `analysis`.

`fixed_size` on the order bypasses risk sizing (used for re-entry legs sized as % of original).

### 4.6 ⚠ CRYPTO DIFFERENCES in risk (must implement)

TradePilot only **buys options**: no leverage, no shorts, capital used = premium paid. Crypto
perpetuals/futures differ:

| Topic | TradePilot | Crypto (required) |
|---|---|---|
| Direction | long only (BUY opens, SELL closes) | **long and short**. Order dict carries `side` (BUY/SELL) **and** intent (`open`/`close` or `reduce_only`). Ledger tracks signed position per contract. |
| Size unit | lots × lot_size | contracts × `contract_value` (from Delta product data) |
| Capital used per position | premium = price × qty | **margin** = notional / leverage, where notional = price × contracts × contract_value |
| Exposure limits | measured on premium | measured on **notional** (state it in the dashboard help text) |
| Cash check in RiskManager | qty × lot × price ≤ cash | required **margin** ≤ available margin |
| Leverage | n/a | `max_leverage` per strategy; set leverage on Delta per product before ordering; never exceed |
| Liquidation | n/a | reject any entry whose stop is beyond the estimated liquidation price |
| PnL | (exit − entry) × qty | sign by direction: short PnL = (entry − exit) × qty; **include funding payments** |
| Day boundary | IST trading session | `trading_day_reset_utc` |
| Currency | INR | Delta India settles in USD; store USD, display INR optionally via a configured rate |

Risk-per-trade math stays the same idea: risk = |entry − stop| × size. Leverage only changes how
much margin is locked, not how much is risked at the stop.

### 4.7 `PositionLedger` / `LedgerStats`

Per account. Every OrderManager registers with it; `stats(strategy=None)` rebuilds from the trade
logs: open contracts `{size, cost, symbol, strategy}`, opens per day, realised PnL per day, closed
positions list, cum/peak PnL (drawdown), exposure by underlying and total. Only `filled` records
count. **Crypto:** support signed size (short) and average-cost matching for both sides.

### 4.8 Return metrics (`returns.py`)

Four distinct metrics, never substitute one for another: `return_on_capital_used` (per trade, vs
margin/capital actually locked), `plain_return` (price only), `return_on_allocated_capital` (per
period, vs pinned allocation), `return_on_starting_capital` (per period, vs pinned starting
capital). Plus `position_coefficient = invested / allocated`.

---

## 5. Order pipeline

### 5.1 The order dict (strategy → order manager)

Strategies emit plain dicts. Keep these keys; crypto additions marked ★.

| key | meaning |
|---|---|
| `symbol` | underlying, e.g. `BTCUSD` (used for contract_value lookup) |
| `contract` | exact tradable product symbol |
| `side` | `BUY` / `SELL` |
| ★`intent` | `open` / `close` (close orders sent as reduce-only) |
| `price` | intended price (trigger / last close) |
| `sl`, `tp` | stop / target (required for opens — sizing needs `sl`) |
| `order_type` | `MARKET` (default) / `LIMIT` |
| `strategy_id`, `bar_time`, `reason`, `entry_number`, `analysis` | bookkeeping |
| `risk_pct` | fraction of the per-trade risk for this leg (split entries) |
| `fixed_size` | bypass risk sizing |
| ★`leverage` | optional per-order leverage, ≤ `max_leverage` |
| ★`exit_fraction` | for partial closes: fraction of the open position |

### 5.2 `TradeRecord` (dataclass)

`strategy_id, symbol, time, side, price, size, status, contract, sl, tp, reason, entry_number,
analysis` + ★`intent`, ★`leverage`, ★`fees`, ★`funding`. Status `"filled"` is what reporting keeps.

### 5.3 `OrderManager` (one per account × strategy)

`process_order(order)` → sizes (§4.5) → `broker_order.place_order(...)` → logs a `TradeRecord` →
returns status. Also `get_trade_log()`, `cancel_order`, `modify_order`, `get_order_status`.

### 5.4 `SmartOrderManager` (master → clients)

Places on master first, then copies to each enabled client through that client's own
OrderManager (**clients size themselves** — do not pre-compute client size). For partial exits:
track master's open size per contract, compute the **fraction** of master's position being
closed, apply that fraction to each client's own size. Skip clients with no open position for that
contract. **Fix TradePilot's known gap:** a `fixed_size` order must be re-scaled per client, not
copied as an absolute size.

### 5.5 Broker interface (duck-typed, all brokers implement)

`place_order(order_dict) → order_id`, `get_order_details(id)`, `get_executed_price(id)`,
`get_executed_size(id)`, `cancel_order(...)`, `modify_order(...)`. Client objects:
`get_cash_balance()` (crypto: available margin balance), `get_positions()`, `get_products()`.

### 5.6 Runtime wiring (`strategy_runtime.build_multi_strategy_runtime(strategy_ids)`)

1. Build master broker once (from `active_broker`).
2. Build each enabled client's broker once (union across strategies).
3. One `LimitGuard` + `PositionLedger` per account.
4. For each strategy × account: `build_order_manager_for(...)` → RiskManager + CapitalAllocationManager
   + optional SharedCapitalPool + PositionSizer + OrderManager.
5. Per strategy: `SmartOrderManager(master_om, client_configs)`.
Returns `{"strategies": {sid: {"order_manager", "master_om", "client_configs"}}, "active_broker", ...}`.

---

## 6. Execution modes — signal / paper / live

**⚠ CRYPTO DIFFERENCE — the big advantage of this project.** TradePilot only has *signal* (fake
fill at live price) and *real*. Delta gives a real **testnet**, so there are three modes:

| mode | where the order goes | recorded `account` / `mode` | use |
|---|---|---|---|
| `signal` | nowhere; filled at live price by `PaperExecution` | `signals` / `signal` | quick validation, Telegram signals |
| `paper` | **real order on Delta testnet** (`DeltaExecution(env="testnet")`) | `master_paper` / `paper` | realistic fills, rejections, margin, slippage — before risking money |
| `live` | real order on Delta production | `master` / `live` | real money |

Rules:
- `LiveBrokerRouter` (one per strategy) is the OrderManager's `broker_order`. It decides the mode
  **when a position opens** and stores it; every exit of that position uses the same mode.
- Switching `execution` in the dashboard applies to the **next entry** only.
- A strategy should normally graduate `signal → paper → live`. The dashboard must require an
  explicit confirm when switching anything to `live`.
- Paper and live use separate sizing pools (testnet balance vs production balance) and separate
  account ids in the store, so the dashboard can compare paper vs live results side by side.
- Large orders are sliced by `max_contracts_per_order`; each slice waits up to
  `order_fill_timeout_sec`. `FillResult(status, price, size, broker_status, order_ids, message)`.

---

## 7. Market data & candle formation — ⚠ KEEP THE EXISTING DELTA CODE

**The crypto project already has candle-formation and Delta data code. Delta builds and labels
candles differently from Angel One, and that code is already working. Do NOT replace it with
TradePilot's tick→minute builder.** TradePilot's `MinuteCandleBuilder` / `_MinuteBuilder` exist
because Angel One only streams ticks; they are reference only.

What to do instead: **wrap** the existing code behind the interface the engine needs.

### 7.1 What the engine needs from the data layer (the contract)

```python
class BarStore:
    def set_history(self, symbol, df): ...          # warm-up bars
    def add_bar(self, symbol, ts, o, h, l, c, v): ...  # one CLOSED bar
    def frame(self, symbol, upto=None) -> pd.DataFrame: ...  # columns open/high/low/close/volume, UTC index
    def has_bar(self, symbol, ts) -> bool: ...
    def last_bar_time(self, symbol): ...

class Feed:                       # live adapter around the existing Delta ws/candle code
    def connect(self): ...
    def close(self): ...
    def reconnect(self): ...
    def subscribe(self, symbols): ...
    def finalize_upto(self, minute): ...   # push all CLOSED bars ≤ minute into BarStore
    def seconds_since_update(self) -> float: ...
    def fetch_history(self, symbol, start, end) -> pd.DataFrame: ...
    def ltp(self, symbol) -> float: ...    # for live entry triggers & signal fills

class ReplayFeed:                 # tests: replays stored history bar by bar, same interface
```

### 7.2 Invariants the wrapper must guarantee (check the existing code against these, adapt only the wrapper)

1. A bar is handed to strategies **only after it is closed**. If Delta pushes in-progress candle
   updates, the wrapper keeps the latest update per bucket and emits it only once the bucket's end
   time has passed (plus a small grace delay — TradePilot waits ~1:03 after the minute start).
2. Bars are **labelled by their start time** (the 10:15 bar = 10:15:00–10:15:59), index in **UTC**.
   Convert whatever Delta returns (e.g. epoch seconds) once, at the edge.
3. Live bars and history bars must be **identical in shape and labelling**, so a strategy can't
   tell them apart, and so a restart can refetch history and replay it (§9.3).
4. Higher timeframes (3m/5m/15m) are **resampled from 1-minute bars by `SymbolContextManager`**,
   the same way in backtest and live — or, if the existing code already builds higher timeframes
   from Delta, document which and use the same source in backtest. **Never mix sources** between
   backtest and live.
5. Gaps (no trades in a minute, ws disconnect) are handled explicitly: on reconnect, refetch the
   missing range via REST before continuing.
6. Stale feed → alert after `feed_stale_alert_sec`.

Write a short `market_data/README.md` in the crypto repo documenting how the existing Delta
candle code labels and closes bars, so the next agent doesn't "fix" it.

---

## 8. Strategy layer

- `strategies/<name>/<name>.py` — class extends `BaseStrategy(strategy_id, order_manager_obj,
  context_manager_obj, ...)`.
- `strategies/<name>/<name>_config.py` — a single dict `<name>_config_dict`, with global keys and a
  per-symbol block:
  ```python
  stratA_config_dict = {
      "trade_not_allowed_after": None,   # crypto: usually None (24/7), or a UTC time window
      "BTCUSD": {
          "rr": 3,
          "ema_periods": [9, 20, 50, 200],
          "sl_points": 150,
          "entry_mode": "waiting",       # 'close' | 'close_waiting' | 'waiting'
          "entry_buffer": 5,
          "total_trades": 2,
      }
  }
  ```
- `exit_rules.md` per strategy — plain-English exit rules (the code is checked against it).
- Methods: `on_bar(ohlc, bar_time, ...)` runs on a timeframe close and emits entries;
  exits are checked every 1-min bar by functions in `strategy_exits_bt.py` (**the same functions
  in live**); `send_order(signal)` → `order_manager_obj.process_order`; `on_order_filled(status)`
  updates the strategy's own position state.
- Pending ("armed") breakout entries: in backtest checked per bar; in live checked every second on
  `ltp` so a breakout isn't chased a bar late.
- `live_engine/strategy_factory.py` builds each strategy **exactly** like its dev notebook does
  (same constructor args, same context managers, deep-copied config).
- Research lives in `dev_strategies/dev_<name>_risk_wired.ipynb`; one-off studies in `analysis/`.

---

## 9. Live engine

### 9.1 Per-bar loop (`LiveEngine.step(bar_time)`)

After 1-min bar M is closed:
1. bars up to M → the same data shapes the backtest uses;
2. refresh every `SymbolContextManager`;
3. check exits + armed entries on bar M with the **backtest** exit functions;
4. on a strategy-timeframe close, call `on_bar(M)`.

Every second between bars: live entry triggers on `ltp`, process dashboard commands, publish a
status snapshot (heartbeat) to the store.

Known live difference to document: a stop touched intra-bar is acted on at bar close at market
price (backtest assumes fill at the stop). **Crypto option:** place a real stop-loss order on
Delta (bracket/stop order) in `paper`/`live` mode so the exchange enforces the stop even if the
engine dies — recommended, and record it in the README either way.

### 9.2 Session (`live_session.py`)

Crypto has no session open/close, so "session" = engine process lifetime with a daily rollover at
`trading_day_reset_utc` (daily summary to Telegram, daily limits reset, new log file).
Startup: login → products/instruments → set leverage → history warm-up (`history_bars`) →
subscribe → build strategies → loop. Watchdog: stale feed, ws reconnect, engine heartbeat.

### 9.3 Restart / crash recovery

On start: refetch recent history, **replay the bars since the last recorded state with orders
suppressed** so strategies rebuild internal state, then **reconcile** with (a) trades recorded in
the store and (b) **actual open positions on Delta** (paper and live). Positions opened before the
restart keep being managed; any mismatch → Telegram alert + dashboard event, never a silent
auto-fix.

### 9.4 Dashboard commands

`COMMAND_TYPES = {close_position, close_strategy, close_all, pause_strategy, resume_strategy,
pause_all, resume_all}`. A manual close blocks that strategy's new entries until Resume.
Commands are rejected by the API (409) if the engine heartbeat is stale.

---

## 10. Persistence

### 10.1 Live store — SQLite `live_data/live.db`, WAL mode, short per-call connections

```sql
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,            -- fill time ISO, UTC
  trade_date TEXT NOT NULL,    -- per trading_day_reset_utc
  account TEXT NOT NULL,       -- 'signals' | 'master_paper' | 'master' | client id
  mode TEXT NOT NULL,          -- 'signal' | 'paper' | 'live'
  strategy_id TEXT NOT NULL,
  symbol TEXT, contract TEXT, side TEXT, intent TEXT,
  size REAL,                   -- contracts
  contract_value REAL,
  price REAL, intended_price REAL,
  leverage REAL, fees REAL, funding REAL,
  sl REAL, tp REAL, reason TEXT, entry_number INTEGER,
  status TEXT, broker_status TEXT, order_ids TEXT, analysis TEXT
);
CREATE TABLE IF NOT EXISTS events   (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, level TEXT NOT NULL,
                                     kind TEXT NOT NULL, strategy_id TEXT, message TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS commands (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, type TEXT NOT NULL,
                                     payload TEXT, status TEXT NOT NULL DEFAULT 'pending', result TEXT, done_ts TEXT);
CREATE TABLE IF NOT EXISTS kv       (key TEXT PRIMARY KEY, value TEXT, ts TEXT);   -- status/heartbeat snapshots
```
Engine writes; dashboard reads and inserts `commands`. The trades table carries the same fields as
`TradeRecord` so `TradeFilter`/`TradeSummary` can read it unchanged.

### 10.2 JSON state

`capital_allocation_state.json`, `live_capital_state.json`, `risk_config_audit.jsonl`. All JSON
writes are atomic.

### 10.3 Backtest results (`results_store.py`)

Under `strategies_data/<strategy>/`:
```
dataset/          <account>/<strategy>_dataset_<YYYYMMDD_YYYYMMDD>.xlsx    raw fills
trade_summary/    <account>/<strategy>_summary_<period>.xlsx               Metric | Value
backtest_results/ <account>/<strategy>_results_<period>.xlsx               full filtered trades
tradervue/        <account>/<strategy>_dashboard_<period>.xlsx             short dashboard table
```
Every workbook has a second sheet **`run_info`** with the settings and capital figures used
(total capital, pinned allocation, risk %, contract_value, fee rates, leverage). Period is derived
from the data, never typed. One call per account: `BacktestResultsStore().save(account, df_trade, start, end)`.

---

## 11. Dashboard

### 11.1 Stack (keep exactly this — same as TradePilot)

- **Backend:** FastAPI + uvicorn + pydantic (v2). Single app: `dashboard/app/main.py`.
  Run: `python -m uvicorn --app-dir CryptoPilot dashboard.app.main:app --port 8765`.
- **Frontend:** static files served by FastAPI from `dashboard/frontend/`. **Vanilla JS ES modules,
  no framework, no build step, no npm, no CDN** — works offline. Hand-built SVG charts in
  `charts.js` (line/area equity curve, calendar heatmap, bars, sparklines) with a shared tooltip.
  Hash routing (`#/overview`), one shared state object, persisted to `localStorage`.
- Static responses sent with `Cache-Control: no-cache` (index `no-store`) so edits show on a
  normal refresh.
- `serialize.clean()` makes NaN/inf/numpy/Timestamp JSON-safe on every response.
- OpenAPI docs at `/api/docs`.

### 11.2 Data sources

`SOURCES = {"backtest": BacktestSource(), "live": LiveSource()}` — **add `"paper"`** for crypto
(reads the same live.db filtered to `mode='paper'`; `live` filtered to `mode='live'`; signal rows
viewable under live or as their own account). Each source implements: `available`, `message`,
`accounts()`, `strategies(account)`, `trades(account, strategy)`, `runs(account)`,
`date_bounds()`, `anchor_today`. **All pages run the same analytics on whichever source** — no
mode-specific page logic.

### 11.3 API

| method & path | purpose |
|---|---|
| `GET /api/meta` | per mode: available, accounts, strategies, date bounds, runs |
| `GET /api/results?mode&account&strategy&preset&start&end&basis` | stats, equity curve, daily/monthly/weekday PnL, by-strategy, trades table |
| `GET /api/accounts?mode&preset&start&end&basis` | one card per account |
| `GET /api/risk` | risk & allocation snapshot (all accounts, fields, pinned values, audit) |
| `PUT /api/risk/{account}` | body `{balance?, enabled_strategies?, strategies?, limits?, repin[], dry_run}` → validated diff, warnings, saved snapshot; 422 with `errors` |
| `POST /api/risk/{account}/{strategy}/repin` | explicit re-pin |
| `GET /api/live/status` | heartbeat age, running flag, config, events, commands, today's per-strategy summary, recent fills, **open positions with unrealised PnL, margin used, liquidation price** (crypto) |
| `POST /api/live/command` | queue a command (409 if engine not running) |
| `PUT /api/live/config` | `{strategy, enabled?, execution?}`; switching to `live` requires `confirm: true` |

### 11.4 Pages

1. **Overview** — headline cards, equity curve, calendar heatmap of daily PnL.
2. **Results** — filters (mode, account, strategy, date preset/range, basis = capital vs
   allocated), stats, equity, monthly/weekday bars, by-strategy table, trades table.
3. **Accounts** — one card per account (master, paper, clients).
4. **Risk & Allocation** — edit form per account (§11.5).
5. **Live Control** — engine status/heartbeat, per-strategy enable + **execution mode selector
   (signal / paper / live)**, open positions with close buttons, pause/resume, close all, event
   feed, fills today.
6. *(Coming next placeholders: Compare — e.g. paper vs live of the same strategy; Manual Trading.)*

### 11.5 Risk config handler (`risk_config_handler.py`)

- Edits **only** the two risk config files and the pinned-allocation state. Never credentials,
  never strategy configs.
- A `FIELDS` table drives both validation and the form: `{key, label, kind: pct|int|money|leverage,
  required, enforced, core, help}`. Separate `ACCOUNT_FIELDS` for account-level limits with their
  own help text (measured vs starting capital).
- Every save: validate → merge → warnings (e.g. allocation % sum > 1 in fixed mode, risk per trade
  > X) → `dry_run` returns the diff without writing → atomic write with `.bak` → append diff rows to
  the audit JSONL → optional re-pin.
- Show for each strategy: configured %, pinned value, balance when pinned, pinned-at, number of
  resets, and a drift warning when the configured balance no longer matches the pinned basis.
- `TRADEPILOT_RISK_SANDBOX`-style env var so tests edit a copy of the configs.
- Saved changes apply on the next engine/backtest start (say so in the UI).

### 11.6 Metrics (`analytics/metrics.py`)

`resolve_range`, `apply_range`, `base_capital`, `equity_curve(basis)`, `daily_pnl`, `monthly_pnl`,
`weekday_pnl`, `stats`, `by_strategy`, `trades_table`, `account_card`. Pure pandas, no I/O.
**Crypto:** daily buckets by `trading_day_reset_utc`; weekday includes Sat/Sun.

---

## 12. Notifications (Telegram)

- `TelegramNotifier(token, chat_id)` sends from a **background thread queue**; a slow/failed send
  never delays an order; failures are logged, never raised; HTML parse error → resend as plain text.
  `NullNotifier` for replay/tests. `flush()` on shutdown.
- All message templates in `messages.py` (HTML, escape every dynamic value).
- Two channels of content: `telegram_signals` (entries/exits/day summary — **no PnL amounts or
  sizes**, since members read it; exits as %) and `telegram_alerts` (rejections, errors, capital,
  feed, dashboard actions). Alerts are always visible on the dashboard event list regardless.
- Prefix every message with the mode badge (SIGNAL / PAPER / LIVE) so testnet fills are never
  mistaken for real ones.

---

## 13. Backtesting & reporting

- Backtests run in notebooks/scripts using the simulated broker (`brokers/backtester`), the same
  strategies, OrderManagers, PositionSizer and LimitGuard — via `build_multi_strategy_runtime`
  with `active_broker = "BackTester"`.
- TradePilot uses **vectorbtpro** for data objects and the paper `AccountState`. Use it in crypto
  too if available; otherwise a plain in-memory account manager with the same
  `get_cash_balance()` interface.
- `TradeFilter` pairs fills into trades and builds the return chain: effective entry/exit prices
  (fees + slippage folded in) → Net Result → Pos Coff → Return On Allocated → Return On Capital.
- `TradeSummary(use_net=True)` — all stats on net numbers.
- **Cost model (⚠ CRYPTO):** Delta maker/taker fee % on notional per leg + GST on fees (India),
  **funding payments** for perpetuals held across funding times, and slippage
  (`slippage_pct` with a min in ticks). Pessimistic: assume taker for market orders. Keep the rates
  as class constants with a docstring citing the rate card date.
- Historical data storage: partitioned **parquet** per symbol/month (pandas + pyarrow), loaded
  through `shared/data_fetcher`. (TradePilot uses PyStore; parquet is simpler and maintained.)
- Fixed out-of-sample discipline: freeze rules before testing on OOS data; keep the study script
  path and pass criteria written down.

---

## 14. Launch scripts, logging, tests

### 14.1 `.bat` launchers (Windows, run from repo root, use the project venv's python)

- `run_dashboard.bat` — `cd /d "%~dp0"`, open browser after 3 s, run uvicorn on port 8765.
- `run_live.bat` — `chcp 65001`, `PYTHONIOENCODING=utf-8`, `cd CryptoPilot`, `python -m live_engine.run`.
- `run_check.bat` — `python -m live_engine.run --check`: login, **which environment (TESTNET /
  PRODUCTION)**, balances, open positions, product specs, leverage, history fetch, ws feed. No
  orders, no Telegram, writes nothing.
- `stop_dashboard.bat` — find PID listening on 8765 via `netstat`, `taskkill`.

### 14.2 Logging

`logs/live_YYYY-MM-DD.log`, format `%(asctime)s %(levelname)s %(name)s: %(message)s`, named
loggers per module (`live.data`, `live.router`, `live.notifier`, ...).

### 14.3 Tests (`live_engine/tests/`)

- `test_live_units` — order path against a fake Delta API (slicing, timeouts, rejects, reduce-only).
- `parity_vs_backtest START END` — replayed days through the live engine produce the same trades
  as the backtest.
- `test_restart DAY HH:MM` — crash mid-day, restart, verify state and positions reconcile.
- `test_live_session_sim DAY` — the real live loop with a fast clock.
- `python -m live_engine.run --replay YYYY-MM-DD` — dry-run a past day.
- Risk-core unit tests: long/short ledger PnL, margin-based cash check, shared pool, every
  LimitGuard limit, re-pin history.

---

## 15. Libraries

| purpose | library |
|---|---|
| data | `pandas`, `numpy`, `pyarrow` (parquet) |
| time | `pytz` (or stdlib `zoneinfo`) — store UTC, display Asia/Kolkata |
| Delta REST | official `delta-rest-client` **or** the client already in the crypto project — keep whichever the existing code uses; `requests` for anything it lacks |
| Delta websocket | `websocket-client` (or whatever the existing candle code uses — don't switch) |
| dashboard | `fastapi`, `uvicorn`, `pydantic>=2` |
| frontend | none — vanilla JS ES modules + hand-built SVG |
| backtest | `vectorbtpro` (if licensed in that env), else plain pandas |
| reports | `openpyxl` (Excel results store) |
| notifications | `requests` (Telegram Bot API) |
| storage | stdlib `sqlite3` (WAL), `json` |
| tests | stdlib runnable modules (`python -m ...tests.x`), `pytest` optional |

Pin exact versions in `requirements.txt`.

---

## 16. Build order (phases)

1. **Skeleton + configs:** folder tree, `.gitignore`, example JSON configs, loaders, `instrument_config`.
2. **Data layer:** wrap the existing Delta candle code behind `BarStore`/`Feed`/`ReplayFeed` (§7);
   history to parquet.
3. **risk_core** with crypto changes (§4.6) + unit tests.
4. **order_core** + backtester broker + `strategy_runtime`; run one strategy in a notebook backtest.
5. **trade_manager** (TradeFilter, TradeSummary, cost model, results_store).
6. **Dashboard** read-only: Overview, Results, Accounts on backtest data.
7. **Risk & Allocation page** + handler.
8. **Live engine in `signal` mode** + store + Telegram + Live Control page + replay/parity tests.
9. **`paper` mode on Delta testnet** + exchange-side stop orders + restart/reconcile against
   testnet positions. Run for a meaningful period.
10. **`live` mode**, with confirm-to-enable, small `max_risk_per_trade_abs`, then scale.
11. Client copy-trading (`copy_to_clients`) last.

---

## 17. Things to avoid (lessons from TradePilot)

- Don't size off the live balance on every trade — pin it (§4.4).
- Don't let a SmartOrderManager pre-compute client sizes; clients size themselves.
- Don't copy partial exits as raw sizes — copy the **fraction** of master's position.
- Don't copy `fixed_size` orders as an absolute size to clients (known TradePilot gap — fix it here).
- Don't block exits with risk limits.
- Don't count rejected/cancelled orders as positions in the ledger (only `filled`).
- Don't let Telegram/network failures propagate into the order path.
- Don't write config files non-atomically; the engine may read mid-write.
- Don't change which bar a strategy sees between backtest and live (closed bars only, start-labelled).
- Don't rewrite the existing Delta candle code — wrap it.
- Don't mix testnet and production keys, balances, or store rows.
- Don't hardcode secrets anywhere in code or notebooks; don't commit any credentials JSON.

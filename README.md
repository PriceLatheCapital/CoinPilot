# Delta Segment Live Bot v2

This is a live-only strategy and Telegram-alert project with persistent market data.

## Data flow

```text
Delta Exchange
    -> fetch missing 1-minute OHLC
    -> append BTCUSD_1m.parquet
    -> create only fully closed 5-minute candles
    -> create only fully closed 15-minute candles
    -> calculate sessions, EMAs and R1-R5
    -> run the EMA200-to-EMA50 segment strategy
    -> send Telegram alerts
```

## Closed-candle protection

A 5-minute candle stamped `10:00` is used only after `10:05`.
A 15-minute candle stamped `10:00` is used only after `10:15`.

The project also requires every expected 1-minute candle to exist inside the bucket.
A higher-timeframe candle with a missing minute is not saved or evaluated.

## Entry confirmation

The EMA200-to-EMA50 segment strategy is built on 15-minute candles, but the
final breakout entry is confirmed on 1-minute closes. Once a candle touches
EMA50 in the segment's direction, every 1-minute candle from that 15-minute
candle's close onward is checked, and the trade is confirmed the instant a
1-minute candle *closes* beyond the breakout level - not 15 minutes later
when the whole 15-minute candle finishes (by which point price has usually
already moved well past the level).

## Order execution

Set `ORDER_EXECUTION_ENABLED=true` to place bracket orders (entry + stop-loss
+ take-profit) on Delta Exchange via `delta-rest-client`, using the
`DELTA_API_KEY` / `DELTA_API_SECRET` / `DELTA_ENVIRONMENT` credentials in
`.env`. This is off by default; historical signals discovered during bootstrap
never trigger orders, only newly detected signals after initialization do.

- **Sizing**: `RISK_PCT_PER_TRADE` percent of available balance is risked per
  trade, based on the entry/stop-loss distance, converted to exchange
  contracts using the product's `contract_value`. Size is also capped so the
  required margin at `LEVERAGE` never exceeds the balance, and by the
  exchange's `position_size_limit`.
- **Stop-loss**: placed just beyond the 5-minute EMA200 (`SL_EMA5_BUFFER_POINTS`
  buffer), unless that is further from entry than `SL_MAX_RISK_PCT` of entry
  price allows, in which case the tighter (closer to entry) level is used.
- **Take-profit**: `REWARD_RISK_RATIO` times the stop-loss distance.
- **Leverage**: set on the product before the first order each run.

This places real orders on whatever `DELTA_ENVIRONMENT` points to. Keep it on
`india_testnet` until you've verified the bracket order payload and sizing
against your account.

## Files created automatically

Inside `DATA_DIR`:

```text
BTCUSD_1m.parquet
BTCUSD_5m.parquet
BTCUSD_15m.parquet
```

No initial Parquet file is required. On first run, the bot downloads the previous
`BOOTSTRAP_DAYS` of 1-minute history from Delta Exchange.

## Setup

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Add Telegram credentials to `.env`.

## Commands

```powershell
python main.py telegram-test
python main.py status
python main.py run-once
python main.py run
```

`python main.py --once` also runs one cycle.

## Default data location

From the project root:

```text
data\market
```

Example:

```text
C:\Users\bhand\Downloads\Private\Delta_Trading_Bot\data\market
```

You can instead use:

```env
DATA_DIR=C:\TradingData\Delta
```

## What is saved for diagnosis

- Raw 1-minute candles
- Closed 5-minute candles
- Closed 15-minute candles
- Bot logs
- Last cycle diagnostics
- Sent Telegram signal IDs
- Last daily-level date

Live order execution is intentionally disabled in this release.


## Historical alert protection

On the first successful run, the project may discover signals inside the downloaded bootstrap history.
Those signals are recorded in `data/state.json` but are not sent to Telegram.

After initialization, only newly appearing signal IDs are sent.

## Minute-synchronized live loop

Continuous mode no longer polls every 20 seconds. It runs once immediately at
startup, then aligns every later cycle to the next UTC minute boundary plus
`CANDLE_CLOSE_DELAY_SECONDS` (default: 3 seconds).

Example in India:

```text
18:55:29  startup cycle runs
18:56:03  next aligned fetch
18:57:03  next aligned fetch
```

The small delay gives Delta Exchange time to publish the candle that just
closed. `API_LAG_SECONDS` is still applied by the candle pipeline to avoid
accepting a forming candle.

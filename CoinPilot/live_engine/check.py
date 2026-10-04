"""Read-only pre-flight. No orders, no Telegram, writes nothing (except the
market-data parquet the history fetch keeps up to date).

  python -m live_engine.run --check
"""

import datetime as dt
import traceback

import pandas as pd

from live_engine.settings import LiveConfig


def _line(ok, text):
    print(("  OK   " if ok else "  FAIL ") + text)
    return ok


def run_check():
    cfg = LiveConfig()
    all_ok = True
    print("=" * 70)
    print("CoinPilot pre-flight check  ", dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "UTC")
    print("=" * 70)

    print("\n[1] Config files")
    try:
        from client_manager.loaders.account_risk_loader import MASTER_RISK_CONFIG_PATH, load_risk_profile
        for sid in cfg.enabled_strategies():
            p = load_risk_profile("master", sid, path=MASTER_RISK_CONFIG_PATH)
            _line(True, f"{sid}: execution={cfg.execution(sid)}  risk/trade={p.risk_pct_per_trade:.2%}  max_leverage={p.max_leverage}")
    except Exception as e:
        all_ok &= _line(False, f"risk config: {e}")

    print("\n[2] Delta public market data (existing candle pipeline)")
    from live_engine.market_data import DeltaCandleFeed
    feed = DeltaCandleFeed(cfg.get("symbols"), cfg.get("history_days", 60), cfg.get("api_lag_seconds", 2))
    for s in cfg.get("symbols"):
        try:
            h = feed.fetch_history(s)
            r = feed.last_result[s]
            lag = pd.Timestamp.now(tz="UTC") - h.index.max()
            all_ok &= _line(lag < pd.Timedelta(minutes=3), f"{s}: {len(h)} closed 1m bars, last {h.index.max()} "
                            f"({lag.total_seconds():.0f}s ago), missing minutes {r.missing_1m_count}")
            ltp = feed.ltp(s)
            all_ok &= _line(ltp is not None, f"{s}: last price {ltp}")
        except Exception as e:
            all_ok &= _line(False, f"{s}: {e}")

    print("\n[3] Delta accounts")
    try:
        from live_engine.live_session import build_exchange_clients
        ex = build_exchange_clients(cfg)
        if not ex:
            print("  --   no Delta keys in config_files/accounts/master_credentials.json -> signal mode only")
        for mode, (client, _) in ex.items():
            print(f"\n  >>> {mode.upper()} = {client.env_label}  {client.base_url}")
            try:
                bal = client.get_cash_balance()
                _line(True, f"available balance (USD): {bal:.2f}")
                for s in cfg.get("symbols"):
                    p = client.get_product(s)
                    _line(True, f"{s}: product id {p['id']} contract_value {p['contract_value']} tick {p['tick_size']}")
                    lev = client.rest.get_order_leverage(p["id"])
                    _line(True, f"{s}: current order leverage {lev.get('leverage') if isinstance(lev, dict) else lev}")
                pos = [x for x in client.get_positions() if int(x.get("size") or 0)]
                _line(True, f"open positions: {len(pos)} " + ", ".join(f"{x.get('product_symbol')} {x.get('size')}" for x in pos))
            except Exception as e:
                all_ok &= _line(False, f"{mode}: {e}")
                traceback.print_exc()
    except Exception as e:
        all_ok &= _line(False, f"credentials: {e}")

    print("\n[4] Telegram")
    from config_files.project_config import TELEGRAM_CONFIG_PATH
    _line(TELEGRAM_CONFIG_PATH.exists(), f"{TELEGRAM_CONFIG_PATH.name} {'found' if TELEGRAM_CONFIG_PATH.exists() else 'missing (messages go to the log only)'}")

    print("\n" + ("ALL CHECKS PASSED" if all_ok else "SOME CHECKS FAILED -- see above"))
    return all_ok

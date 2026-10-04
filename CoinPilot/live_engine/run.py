"""CoinPilot live engine CLI (run from the inner CoinPilot folder).

  python -m live_engine.run                      live (24/7 loop)
  python -m live_engine.run --check              read-only pre-flight
  python -m live_engine.run --replay 2026-09-25  dry-run a stored past day
"""

import argparse
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--replay", metavar="YYYY-MM-DD")
    a = ap.parse_args()
    if a.check:
        from live_engine.check import run_check
        sys.exit(0 if run_check() else 1)
    if a.replay:
        import logging
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        from live_engine.replay import replay_day
        res = replay_day(a.replay)
        t = res["trades"]
        print(t[["ts", "strategy_id", "side", "intent", "price", "size", "sl", "tp", "reason"]].to_string() if not t.empty
              else "no trades that day")
        return
    from live_engine.live_session import run_live
    run_live()


if __name__ == "__main__":
    main()

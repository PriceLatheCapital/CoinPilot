"""Everything the dashboard shows, computed from ONE shape of data: fills in the
live store's `trades` shape. Backtest runs are saved in that same shape, so
the same functions serve both modes. Pure pandas, no I/O.

Fills are paired into round trips per (account, strategy, contract) with
average-cost matching on both sides (long and short): a trade runs from flat
back to flat, partial closes included. PnL is in the settlement currency (USD):

  gross  = sum over closing fills of (exit - avg_entry) x contracts x contract_value x direction
  net    = gross - fees + funding        (funding as recorded: + received, - paid)
  points = (exit - entry) x direction    (BTCUSD price points captured)

Days are the store's `trade_date` (already bucketed by trading_day_reset_utc),
so Saturday and Sunday are ordinary trading days.

Capital (for growth %): `capital = {"total": float, "allocated": {strategy: float}}`
  basis 'capital'   -> growth on the account's total capital
  basis 'allocated' -> growth on the capital allocated to the strategies in view
"""

import math

import numpy as np
import pandas as pd

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
PRESET_DAYS = {"1m": 30, "3m": 91, "6m": 182, "1y": 365}
TRADE_COLUMNS = ["account", "mode", "strategy", "symbol", "side", "size", "entry_time", "exit_time", "entry_price",
                 "exit_price", "points", "gross_pnl", "fees", "funding", "net_pnl", "return_on_margin", "margin",
                 "leverage", "sl", "tp", "exit_reason", "trade_date", "fills"]
EPS = 1e-9


def _f(v, default=0.0):
    try:
        v = float(v)
        return default if v != v else v
    except (TypeError, ValueError):
        return default


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(x) or math.isinf(x)) else x


# ---------------------------------------------------------------- pairing
def closed_trades(fills):
    """Round trips from a fills frame. Returns (closed_df, still_open_list)."""
    if fills is None or len(fills) == 0:
        return pd.DataFrame(columns=TRADE_COLUMNS), []
    df = fills[fills["status"] == "filled"]
    df = df.sort_values("id") if "id" in df else df
    out, books = [], {}
    for r in df.to_dict("records"):
        key = (r["account"], r["strategy_id"], r.get("contract") or r.get("symbol"))
        q = _f(r["size"]) * (1 if r["side"] == "BUY" else -1)
        px, cv = _f(r["price"]), _f(r.get("contract_value"), 1.0)
        fee_total, funding = _f(r.get("fees")), _f(r.get("funding"))
        while abs(q) > EPS:
            t = books.get(key)
            if t is None or abs(t["pos"]) < EPS:
                t = books[key] = {"account": r["account"], "mode": r["mode"], "strategy": r["strategy_id"],
                                  "symbol": key[2], "pos": 0.0, "avg": 0.0, "max": 0.0, "entry_time": r["ts"],
                                  "gross": 0.0, "fees": 0.0, "funding": 0.0, "exit_qty": 0.0, "exit_val": 0.0,
                                  "cv": cv, "leverage": _f(r.get("leverage"), 1.0) or 1.0, "fills": 0,
                                  "sl": r.get("sl"), "tp": r.get("tp")}
            t["fills"] += 1
            if abs(t["pos"]) < EPS or (t["pos"] > 0) == (q > 0):          # open / add
                new = t["pos"] + q
                t["avg"] = (t["avg"] * abs(t["pos"]) + px * abs(q)) / abs(new)
                t["pos"] = new
                t["max"] = max(t["max"], abs(new))
                t["fees"] += fee_total
                t["funding"] += funding
                q = 0.0
                continue
            close = min(abs(q), abs(t["pos"]))                              # reduce / close / flip
            share = close / abs(q)
            d = 1 if t["pos"] > 0 else -1
            t["gross"] += (px - t["avg"]) * close * t["cv"] * d
            t["fees"] += fee_total * share
            t["funding"] += funding * share
            t["exit_qty"] += close
            t["exit_val"] += px * close
            t["pos"] -= d * close
            q += d * close
            fee_total *= 1 - share
            funding *= 1 - share
            if abs(t["pos"]) < EPS:
                margin = t["max"] * t["avg"] * t["cv"] / max(t["leverage"], 1.0)
                net = t["gross"] - t["fees"] + t["funding"]
                exit_px = t["exit_val"] / t["exit_qty"]
                out.append({
                    "account": t["account"], "mode": t["mode"], "strategy": t["strategy"], "symbol": t["symbol"],
                    "side": "Long" if d > 0 else "Short", "size": t["max"], "entry_time": t["entry_time"],
                    "exit_time": r["ts"], "entry_price": t["avg"], "exit_price": exit_px,
                    "points": (exit_px - t["avg"]) * d, "gross_pnl": t["gross"], "fees": t["fees"],
                    "funding": t["funding"], "net_pnl": net, "return_on_margin": net / margin if margin else None,
                    "margin": margin, "leverage": t["leverage"], "sl": t["sl"], "tp": t["tp"],
                    "exit_reason": r.get("reason"), "trade_date": str(r["trade_date"]), "fills": t["fills"]})
                books.pop(key)
    still_open = [{"account": t["account"], "mode": t["mode"], "strategy": t["strategy"], "symbol": t["symbol"],
                   "size": t["pos"], "avg_price": t["avg"], "entry_time": t["entry_time"]}
                  for t in books.values() if abs(t["pos"]) > EPS]
    return pd.DataFrame(out, columns=TRADE_COLUMNS), still_open


# ---------------------------------------------------------------- range
def _days(trades):
    return pd.to_datetime(trades["trade_date"]).dt.normalize()


def resolve_range(trades, preset, start=None, end=None, today=None):
    """(start, end) dates for a preset. Backtests count back from the LAST day of
    data (a run that ended months ago would otherwise look empty); live passes
    `today`. None = unbounded."""
    if preset == "custom":
        return (pd.Timestamp(start).normalize() if start else None, pd.Timestamp(end).normalize() if end else None)
    if preset in (None, "", "all"):
        return None, None
    if today is not None:
        last = pd.Timestamp(today).normalize()
    elif trades is not None and not trades.empty:
        last = _days(trades).max()
    else:
        return None, None
    if preset == "ytd":
        return pd.Timestamp(year=last.year, month=1, day=1), last
    n = PRESET_DAYS.get(preset)
    return (last - pd.Timedelta(days=n), last) if n else (None, None)


def apply_range(trades, start, end):
    if trades.empty:
        return trades
    d = _days(trades)
    keep = pd.Series(True, index=trades.index)
    if start is not None:
        keep &= d >= start
    if end is not None:
        keep &= d <= end
    return trades[keep]


# ---------------------------------------------------------------- capital
def base_capital(trades, capital, basis="capital"):
    capital = capital or {}
    if basis == "allocated":
        alloc = capital.get("allocated") or {}
        sids = sorted(set(trades["strategy"])) if not trades.empty else list(alloc)
        vals = [alloc[s] for s in sids if alloc.get(s)]
        return float(sum(vals)) if vals else None
    return _num(capital.get("total"))


# ---------------------------------------------------------------- growth
def equity_curve(trades, capital, basis="capital"):
    """Base capital + cumulative net PnL, one point per day with a close, plus a start point."""
    base = base_capital(trades, capital, basis)
    if trades.empty:
        return {"base": base, "points": [], "max_drawdown_pct": None, "final_growth_pct": None, "max_drawdown": None}
    daily = trades.groupby(_days(trades))["net_pnl"].sum().sort_index()
    cum = daily.cumsum()
    equity = cum + (base or 0.0)
    peak_eq = np.maximum.accumulate(np.concatenate([[base or 0.0], equity.values]))[1:]
    dd_pct = (equity.values / peak_eq - 1.0) if (base and base > 0) else np.zeros(len(equity))
    dd_abs = cum.values - np.maximum.accumulate(np.concatenate([[0.0], cum.values]))[1:]
    start_day = daily.index[0] - pd.Timedelta(days=1)
    points = [{"date": start_day.date().isoformat(), "daily_pnl": 0.0, "cum_pnl": 0.0, "equity": base,
               "growth_pct": 0.0 if base else None, "drawdown_pct": 0.0}]
    for i, (d, pnl) in enumerate(daily.items()):
        points.append({"date": d.date().isoformat(), "daily_pnl": _num(pnl), "cum_pnl": _num(cum.iloc[i]),
                       "equity": _num(equity.iloc[i]), "growth_pct": _num(cum.iloc[i] / base) if base else None,
                       "drawdown_pct": _num(dd_pct[i])})
    return {"base": base, "points": points, "final_growth_pct": points[-1]["growth_pct"],
            "max_drawdown_pct": _num(dd_pct.min()) if base else None, "max_drawdown": _num(dd_abs.min())}


# ---------------------------------------------------------------- calendar / bars
def daily_pnl(trades):
    if trades.empty:
        return []
    g = trades.groupby(_days(trades))["net_pnl"].agg(["sum", "count"]).sort_index()
    return [{"date": d.date().isoformat(), "pnl": _num(r["sum"]), "trades": int(r["count"])} for d, r in g.iterrows()]


def monthly_pnl(trades):
    if trades.empty:
        return []
    g = trades.groupby(_days(trades).dt.to_period("M"))["net_pnl"].agg(["sum", "count"]).sort_index()
    return [{"label": p.strftime("%b %y"), "month": p.strftime("%Y-%m"), "pnl": _num(r["sum"]), "trades": int(r["count"])}
            for p, r in g.iterrows()]


def weekday_pnl(trades):
    out = [{"label": w, "pnl": 0.0, "trades": 0} for w in WEEKDAYS]
    if trades.empty:
        return out
    wd = _days(trades).dt.weekday
    for i in range(7):
        sub = trades[wd == i]
        out[i]["pnl"] = _num(sub["net_pnl"].sum()) or 0.0
        out[i]["trades"] = int(len(sub))
    return out


# ---------------------------------------------------------------- stats
def _streaks(wins):
    best = {True: 0, False: 0}
    cur, prev = 0, None
    for w in wins:
        cur = cur + 1 if w == prev else 1
        prev = w
        best[w] = max(best[w], cur)
    return best[True], best[False]


def stats(trades, capital=None):
    if trades.empty:
        return {"trade_count": 0}
    t = trades.sort_values("exit_time")
    net = t["net_pnl"]
    wins, losses = net[net > 0], net[net <= 0]
    total = base_capital(t, capital, "capital")
    alloc = base_capital(t, capital, "allocated")
    win_streak, loss_streak = _streaks(list(net > 0))
    daily = t.groupby("trade_date")["net_pnl"].sum()
    sharpe = None
    if total and len(daily) > 1 and daily.std() > 0:
        r = daily / total
        sharpe = float(r.mean() / r.std() * math.sqrt(365))
    out = {
        "trade_count": int(len(t)), "net_profit": float(net.sum()), "gross_pnl": float(t["gross_pnl"].sum()),
        "fees_total": float(t["fees"].sum()), "funding_total": float(t["funding"].sum()),
        "win_rate": float(len(wins) / len(t)), "wins": int(len(wins)), "losses": int(len(losses)),
        "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() < 0 else None,
        "expectancy": float(net.mean()), "average_profit": float(wins.mean()) if len(wins) else None,
        "average_loss": float(losses.mean()) if len(losses) else None,
        "best_trade": float(net.max()), "worst_trade": float(net.min()),
        "max_winning_streak": win_streak, "max_losing_streak": loss_streak, "sharpe_ratio": sharpe,
        "longs": int((t["side"] == "Long").sum()), "shorts": int((t["side"] == "Short").sum()),
        "total_points": float(t["points"].sum()), "avg_points": float(t["points"].mean()),
        "avg_win_points": float(t.loc[net > 0, "points"].mean()) if len(wins) else None,
        "avg_loss_points": float(t.loc[net <= 0, "points"].mean()) if len(losses) else None,
        "total_capital": total, "allocated_capital": alloc,
        "return_on_capital": float(net.sum() / total) if total else None,
        "return_on_allocated_capital": float(net.sum() / alloc) if alloc else None,
    }
    return out


def by_strategy(trades, capital=None):
    if trades.empty:
        return []
    capital = capital or {}
    alloc = capital.get("allocated") or {}
    total = _num(capital.get("total"))
    rows = []
    for (acc, sid), g in trades.groupby(["account", "strategy"]):
        net = float(g["net_pnl"].sum())
        a = alloc.get(sid)
        rows.append({"account": acc, "strategy": sid, "trades": int(len(g)), "net_pnl": net,
                     "win_rate": float((g["net_pnl"] > 0).mean()), "fees": float(g["fees"].sum()),
                     "points": float(g["points"].sum()),
                     "return_on_allocated": net / a if a else None, "return_on_capital": net / total if total else None})
    return sorted(rows, key=lambda r: -r["net_pnl"])


def trades_table(trades):
    if trades.empty:
        return []
    return trades.sort_values("exit_time", ascending=False).to_dict("records")


def account_card(account, trades, capital, basis="capital"):
    eq = equity_curve(trades, capital, basis)
    return {
        "account": account, "trades": int(len(trades)),
        "net_pnl": float(trades["net_pnl"].sum()) if not trades.empty else 0.0,
        "growth_pct": eq["final_growth_pct"], "max_drawdown_pct": eq["max_drawdown_pct"],
        "win_rate": float((trades["net_pnl"] > 0).mean()) if not trades.empty else None,
        "base_capital": eq["base"], "strategies": by_strategy(trades, capital),
        "series": [{"date": p["date"], "growth_pct": p["growth_pct"], "equity": p["equity"]} for p in eq["points"]],
    }

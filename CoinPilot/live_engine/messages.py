"""Every Telegram message template. HTML; every dynamic value escaped.
Signals channel: no sizes or PnL amounts (members read it); exits as %."""

from html import escape
from math import isnan

BADGE = {"signal": "🔵 SIGNAL", "paper": "🟡 PAPER", "live": "🔴 LIVE"}


def _p(v):
    return "N/A" if v is None or (isinstance(v, float) and isnan(v)) else f"{float(v):,.2f}"


def _pct(v):
    return "N/A" if v is None or (isinstance(v, float) and isnan(v)) else f"{float(v):+.2f}%"


def entry(mode, symbol, s, fill_price, sl, tp):
    icon = "🟢" if s["side"] == "Long" else "🔴"
    risk = abs(fill_price - sl) if sl is not None else None
    lines = [
        f"{BADGE[mode]} | {icon} <b>{escape(symbol)} {escape(s['side'])} entry</b>",
        f"⏱ {escape(s['entry_time'])} UTC  |  🌍 {escape(s.get('session_belong', ''))}",
        "",
        f"Entry: {_p(fill_price)}",
        f"Stop: {_p(sl)}" + (f"  ({risk / fill_price * 100:.2f}%)" if risk else ""),
        f"Target: {_p(tp)}" + (f"  ({abs(tp - fill_price):.0f} pts)" if tp is not None else ""),
        "Trail: exit on 5m close past EMA9 once +1000 pts",
        "",
        f"Segment move {s['segment_move_pct']:.2f}% | candles {s['total_candles']} "
        f"(G {s['green_candles']} / R {s['red_candles']})",
        f"EMA50 {_p(s['ema50_at_entry'])} | EMA200 {_p(s['ema200_at_entry'])} | EMA200(5m) {_p(s.get('ema200_5m'))}",
        f"1H up {_pct(s.get('previous_1h_up_pct'))} / down {_pct(s.get('previous_1h_down_pct'))}",
    ]
    return "\n".join(lines)


def exit_(mode, symbol, side, entry_price, exit_price, reason):
    move = (exit_price - entry_price) / entry_price * 100 * (1 if side == "Long" else -1)
    icon = "✅" if move >= 0 else "❌"
    return (f"{BADGE[mode]} | {icon} <b>{escape(symbol)} {escape(side)} exit</b> ({escape(reason)})\n"
            f"Entry {_p(entry_price)} → Exit {_p(exit_price)}  |  {move:+.2f}%")


def daily_levels(symbol, levels):
    rows = [f"📍 <b>{escape(symbol)} daily key levels</b> — {escape(levels['date'])} UTC",
            f"Session open {_p(levels['session_open'])} | base range {_p(levels['base_range'])}", ""]
    for i, pct in enumerate((25, 35, 63, 74, 85), 1):
        rows.append(f"R{i} ({pct}%) {_p(levels[f'R{i}_up'])}   |   S{i} {_p(levels[f'R{i}_down'])}")
    return "\n".join(rows)


def rejection(mode, sid, symbol, reason):
    return f"{BADGE[mode]} ⚠️ <b>{escape(sid)}</b> {escape(symbol)} order not placed: {escape(str(reason))}"


def alert(text):
    return f"⚠️ {escape(str(text))}"


def started(env_lines):
    return "🚀 <b>CoinPilot engine started</b>\n" + "\n".join(escape(l) for l in env_lines)

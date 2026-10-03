from math import isnan
from app.strategy.segment_strategy import TradeSignal
from app.trading.executor import OrderResult


def _price(value: float) -> str:
    return f"{value:,.2f}"


def _pct(value: float) -> str:
    if value is None or isnan(value):
        return "N/A"
    return f"{value:+.2f}%"


def format_daily_levels(symbol: str, levels: dict) -> str:
    lines = [
        f"📍 <b>{symbol} Daily Key Levels</b>",
        f"🗓 <b>UTC Date:</b> {levels['date']}",
        "",
        f"🔹 <b>Session Open:</b> {_price(levels['session_open'])}",
        f"📏 <b>Base Range:</b> {_price(levels['base_range'])}",
        f"🧮 <b>Sessions Used:</b> {levels['ranges_used']}",
        "",
        "<b>Resistance Levels</b>",
        f"R1 (25%): {_price(levels['R1_up'])}",
        f"R2 (35%): {_price(levels['R2_up'])}",
        f"R3 (63%): {_price(levels['R3_up'])}",
        f"R4 (74%): {_price(levels['R4_up'])}",
        f"R5 (85%): {_price(levels['R5_up'])}",
        "",
        "<b>Support Levels</b>",
        f"S1 (25%): {_price(levels['R1_down'])}",
        f"S2 (35%): {_price(levels['R2_down'])}",
        f"S3 (63%): {_price(levels['R3_down'])}",
        f"S4 (74%): {_price(levels['R4_down'])}",
        f"S5 (85%): {_price(levels['R5_down'])}",
        "",
        "These levels are sent once per new UTC day.",
    ]
    return "\n".join(lines)


def format_trade_alert(
    symbol: str,
    signal: TradeSignal,
    order_result: OrderResult | None = None,
) -> str:
    icon = "🟢" if signal.side == "Long" else "🔴"
    risk_points = abs(signal.entry_price - signal.stop_loss)
    risk_pct = (
        risk_points / signal.entry_price * 100
        if signal.entry_price
        else 0
    )

    lines = [
        f"{icon} <b>{symbol} {signal.side} Trade Triggered</b>",
        "",
        f"🌍 <b>Session:</b> {signal.session_belong}",
        f"⏱ <b>Entry Time:</b> {signal.entry_time}",
        "",
        "<b>Segment</b>",
        f"EMA200 touch: {signal.touch_200_time}",
        f"EMA200 touch price: {_price(signal.touch_200_price)}",
        f"EMA50 signal: {signal.signal_50_time}",
        f"Segment move: {signal.segment_move_pct:.2f}%",
        f"Candles: {signal.total_candles}",
        f"Green / Red: {signal.green_candles} / {signal.red_candles}",
        "",
        "<b>Previous Price Movement</b>",
        f"1H: Up {_pct(signal.previous_1h_up_pct)} | Down {_pct(signal.previous_1h_down_pct)}",
        f"4H: Up {_pct(signal.previous_4h_up_pct)} | Down {_pct(signal.previous_4h_down_pct)}",
        f"8H: Up {_pct(signal.previous_8h_up_pct)} | Down {_pct(signal.previous_8h_down_pct)}",
        "",
        "<b>Trade Levels</b>",
        f"Entry: {_price(signal.entry_price)}",
        f"Stop Loss: {_price(signal.stop_loss)}",
        f"Risk: {_price(risk_points)} points ({risk_pct:.2f}%)",
        "",
        "<b>EMA Structure</b>",
        f"EMA50: {_price(signal.ema50_at_entry)}",
        f"EMA200: {_price(signal.ema200_at_entry)}",
    ]

    if order_result is not None:
        lines += ["", "<b>Order Execution</b>"]
        if order_result.submitted:
            lines.append(f"✅ Bracket order placed: {order_result.size} contracts")
            lines.append(f"Order SL: {_price(order_result.stop_loss)}")
            lines.append(f"Order TP: {_price(order_result.take_profit)}")
        else:
            lines.append(f"⚠️ Order NOT placed: {order_result.reason}")

    return "\n".join(lines)

import logging
from dataclasses import dataclass

from delta_rest_client import round_by_tick_size

from app.config import Settings
from app.strategy.segment_strategy import TradeSignal
from app.trading.client import DeltaTradingClient
from app.trading.risk import compute_bracket_levels, compute_position_size


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrderResult:
    submitted: bool
    side: str
    size: int
    entry_price: float
    stop_loss: float
    take_profit: float
    reason: str | None = None
    response: dict | None = None


class OrderExecutor:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = DeltaTradingClient(
            environment=settings.delta_environment,
            api_key=settings.delta_api_key,
            api_secret=settings.delta_api_secret,
            raise_for_status=settings.delta_raise_for_status,
        )
        self._leverage_set_for: set[int] = set()

    def place(self, signal: TradeSignal, ema200_5m: float) -> OrderResult:
        product = self.client.get_product(self.settings.symbol)
        product_id = product["id"]
        contract_value = float(product["contract_value"])
        tick_size = float(product["tick_size"])
        position_size_limit = product.get("position_size_limit")
        settling_asset_symbol = product["settling_asset"]["symbol"]

        levels = compute_bracket_levels(
            side=signal.side,
            entry_price=signal.entry_price,
            ema200_5m=ema200_5m,
            buffer_points=self.settings.sl_ema5_buffer_points,
            max_risk_pct=self.settings.sl_max_risk_pct,
            reward_risk_ratio=self.settings.reward_risk_ratio,
        )
        stop_loss = float(round_by_tick_size(levels.stop_loss, tick_size))
        take_profit = float(round_by_tick_size(levels.take_profit, tick_size))

        balance = self.client.get_available_balance(settling_asset_symbol)
        size = compute_position_size(
            balance=balance,
            risk_pct_per_trade=self.settings.risk_pct_per_trade,
            entry_price=signal.entry_price,
            stop_loss=stop_loss,
            contract_value=contract_value,
            leverage=self.settings.leverage,
            position_size_limit=position_size_limit,
        )

        if size <= 0:
            return OrderResult(
                submitted=False,
                side=signal.side,
                size=0,
                entry_price=signal.entry_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                reason="Computed size was zero (insufficient balance for this risk/stop distance)",
            )

        if product_id not in self._leverage_set_for:
            self.client.set_leverage(product_id, self.settings.leverage)
            self._leverage_set_for.add(product_id)

        order_side = "buy" if signal.side == "Long" else "sell"
        bracket_order = {
            "product_id": product_id,
            "side": order_side,
            "size": size,
            "order_type": "market_order",
            "stop_loss_order": {
                "order_type": "market_order",
                "stop_price": str(stop_loss),
            },
            "take_profit_order": {
                "order_type": "market_order",
                "stop_price": str(take_profit),
            },
            "bracket_stop_trigger_method": "last_traded_price",
        }

        try:
            response = self.client.place_bracket_order(bracket_order)
        except Exception as exc:
            logger.exception("Bracket order failed for signal %s", signal.signal_id)
            return OrderResult(
                submitted=False,
                side=signal.side,
                size=size,
                entry_price=signal.entry_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                reason=str(exc),
            )

        return OrderResult(
            submitted=True,
            side=signal.side,
            size=size,
            entry_price=signal.entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            response=response,
        )

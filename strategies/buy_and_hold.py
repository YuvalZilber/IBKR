"""Buy and Hold strategy - follows a symbol until profit target."""

from typing import Any

import pandas as pd

from core.strategy_base import Signal, SignalType, Strategy

from .registry import register_strategy


@register_strategy("buy_and_hold")
class BuyAndHoldStrategy(Strategy):
    """Buy and Hold Strategy.

    Buys immediately with full allocation and holds until profit target is reached.
    No stop loss - will hold through any drawdown.

    Parameters:
        take_profit_pct: Profit percentage to trigger sell (default: 0.20 = 20%)
    """

    DEFAULT_TAKE_PROFIT_PCT = 0.20  # 20% profit target

    def __init__(
        self,
        strategy_id: str,
        symbols: list[str],
        params: dict[str, Any] | None = None,
    ):
        super().__init__(strategy_id, symbols, params)
        self.take_profit_pct = self.params.get("take_profit_pct", self.DEFAULT_TAKE_PROFIT_PCT)

        # Track entry prices per symbol (will be set by orchestrator via positions)
        self._entry_prices: dict[str, float] = {}

    @property
    def name(self) -> str:
        return "buy_and_hold"

    def validate_params(self) -> tuple[bool, str]:
        if not 0 < self.take_profit_pct < 10:  # Allow up to 1000% profit target
            return False, f"take_profit_pct must be between 0 and 10, got {self.take_profit_pct}"
        return True, ""

    def get_required_history_days(self) -> int:
        # Only need recent price, minimal history
        return 5

    def set_entry_price(self, symbol: str, price: float) -> None:
        """Set entry price for a symbol (called when position is opened)."""
        self._entry_prices[symbol] = price

    def generate_signal(
        self,
        symbol: str,
        data: pd.DataFrame,
        current_position: int,
    ) -> Signal:
        """Generate trading signal.

        - If no position: BUY immediately
        - If has position: SELL only when profit target reached, otherwise HOLD

        Args:
            symbol: Stock symbol
            data: OHLCV DataFrame
            current_position: Current shares held

        Returns:
            Signal with BUY, SELL, or HOLD
        """
        current_price = data["Close"].iloc[-1]

        # No position -> BUY immediately
        if current_position == 0:
            # Clear any old entry price
            self._entry_prices.pop(symbol, None)

            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.BUY,
                price=current_price,
                stop_loss=None,  # No stop loss
                take_profit=current_price * (1 + self.take_profit_pct),
                reason=f"Buy and hold - entering position",
            )

        # Has position -> check if profit target reached
        entry_price = self._entry_prices.get(symbol)

        if entry_price is None:
            # Entry price unknown (position from before), use current as reference
            # This means we won't sell until we track a proper entry
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.HOLD,
                price=current_price,
                reason=f"Holding - entry price unknown, tracking started",
            )

        # Calculate profit percentage
        profit_pct = (current_price - entry_price) / entry_price
        target_price = entry_price * (1 + self.take_profit_pct)

        if profit_pct >= self.take_profit_pct:
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.SELL,
                price=current_price,
                reason=f"Profit target reached: {profit_pct:.1%} >= {self.take_profit_pct:.1%}",
            )

        return Signal(
            strategy_id=self.strategy_id,
            symbol=symbol,
            signal_type=SignalType.HOLD,
            price=current_price,
            reason=f"Holding - current P&L: {profit_pct:+.1%}, target: {self.take_profit_pct:.1%} (${target_price:.2f})",
        )

    def get_indicators(self, data: pd.DataFrame) -> dict[str, float]:
        """Get current indicator values."""
        return {
            "Close": data["Close"].iloc[-1],
        }

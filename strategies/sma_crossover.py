"""SMA Crossover trading strategy."""

from typing import Any

import pandas as pd

from core.strategy_base import Signal, SignalType, Strategy

from .registry import register_strategy


@register_strategy("sma_crossover")
class SMACrossoverStrategy(Strategy):
    """Simple Moving Average Crossover Strategy.

    Generates BUY signals when the fast SMA crosses above the slow SMA,
    and SELL signals when the fast SMA crosses below the slow SMA.

    Parameters:
        fast_period: Period for fast SMA (default: 10)
        slow_period: Period for slow SMA (default: 50)
        stop_loss_pct: Stop loss percentage below entry (default: 0.02)
    """

    DEFAULT_FAST_PERIOD = 10
    DEFAULT_SLOW_PERIOD = 50
    DEFAULT_STOP_LOSS_PCT = 0.02

    def __init__(
        self,
        strategy_id: str,
        symbols: list[str],
        params: dict[str, Any] | None = None,
    ):
        super().__init__(strategy_id, symbols, params)

        # Extract parameters with defaults
        self.fast_period = self.params.get("fast_period", self.DEFAULT_FAST_PERIOD)
        self.slow_period = self.params.get("slow_period", self.DEFAULT_SLOW_PERIOD)
        self.stop_loss_pct = self.params.get("stop_loss_pct", self.DEFAULT_STOP_LOSS_PCT)

    @property
    def name(self) -> str:
        return "sma_crossover"

    def validate_params(self) -> tuple[bool, str]:
        if self.fast_period <= 0:
            return False, f"fast_period must be positive, got {self.fast_period}"
        if self.slow_period <= 0:
            return False, f"slow_period must be positive, got {self.slow_period}"
        if self.fast_period >= self.slow_period:
            return False, f"fast_period ({self.fast_period}) must be less than slow_period ({self.slow_period})"
        if not 0 < self.stop_loss_pct < 1:
            return False, f"stop_loss_pct must be between 0 and 1, got {self.stop_loss_pct}"
        return True, ""

    def get_required_history_days(self) -> int:
        # Need enough data for slow SMA plus a buffer
        return self.slow_period + 10

    def generate_signal(
        self,
        symbol: str,
        data: pd.DataFrame,
        current_position: int,
    ) -> Signal:
        """Generate trading signal based on SMA crossover.

        Args:
            symbol: Stock symbol
            data: OHLCV DataFrame
            current_position: Current shares held

        Returns:
            Signal with BUY, SELL, or HOLD
        """
        if len(data) < self.slow_period:
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.HOLD,
                price=data["Close"].iloc[-1],
                reason="Insufficient data for SMA calculation",
            )

        # Calculate SMAs
        data = data.copy()
        data["SMA_fast"] = data["Close"].rolling(window=self.fast_period).mean()
        data["SMA_slow"] = data["Close"].rolling(window=self.slow_period).mean()

        # Get current and previous values
        current_fast = data["SMA_fast"].iloc[-1]
        current_slow = data["SMA_slow"].iloc[-1]
        prev_fast = data["SMA_fast"].iloc[-2]
        prev_slow = data["SMA_slow"].iloc[-2]

        current_price = data["Close"].iloc[-1]

        # Check for crossover
        fast_crossed_above = prev_fast <= prev_slow and current_fast > current_slow
        fast_crossed_below = prev_fast >= prev_slow and current_fast < current_slow

        # Generate signal
        if fast_crossed_above and current_position == 0:
            stop_loss = current_price * (1 - self.stop_loss_pct)
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.BUY,
                price=current_price,
                stop_loss=stop_loss,
                reason=f"Fast SMA ({self.fast_period}) crossed above Slow SMA ({self.slow_period})",
            )

        if fast_crossed_below and current_position > 0:
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.SELL,
                price=current_price,
                reason=f"Fast SMA ({self.fast_period}) crossed below Slow SMA ({self.slow_period})",
            )

        return Signal(
            strategy_id=self.strategy_id,
            symbol=symbol,
            signal_type=SignalType.HOLD,
            price=current_price,
            reason="No crossover detected",
        )

    def get_indicators(self, data: pd.DataFrame) -> dict[str, float]:
        """Get current indicator values."""
        if len(data) < self.slow_period:
            return {}

        data = data.copy()
        data["SMA_fast"] = data["Close"].rolling(window=self.fast_period).mean()
        data["SMA_slow"] = data["Close"].rolling(window=self.slow_period).mean()

        return {
            f"SMA_{self.fast_period}": data["SMA_fast"].iloc[-1],
            f"SMA_{self.slow_period}": data["SMA_slow"].iloc[-1],
            "Close": data["Close"].iloc[-1],
        }

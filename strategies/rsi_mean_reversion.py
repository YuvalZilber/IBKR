"""RSI Mean Reversion trading strategy."""

from typing import Any

import pandas as pd

from core.strategy_base import Signal, SignalType, Strategy

from .registry import register_strategy


def calculate_rsi(data: pd.Series, period: int = 14) -> pd.Series:
    """Calculate Relative Strength Index.

    Args:
        data: Price series (typically Close prices)
        period: RSI period

    Returns:
        RSI values as pandas Series
    """
    delta = data.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)

    avg_gain = gain.rolling(window=period, min_periods=period).mean()
    avg_loss = loss.rolling(window=period, min_periods=period).mean()

    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))

    return rsi


@register_strategy("rsi_mean_reversion")
class RSIMeanReversionStrategy(Strategy):
    """RSI Mean Reversion Strategy.

    Generates BUY signals when RSI is below the oversold level,
    and SELL signals when RSI is above the overbought level.

    Parameters:
        rsi_period: Period for RSI calculation (default: 14)
        oversold: RSI level below which to buy (default: 30)
        overbought: RSI level above which to sell (default: 70)
        stop_loss_pct: Stop loss percentage below entry (default: 0.03)
        take_profit_pct: Take profit percentage above entry (default: 0.05)
    """

    DEFAULT_RSI_PERIOD = 14
    DEFAULT_OVERSOLD = 30
    DEFAULT_OVERBOUGHT = 70
    DEFAULT_STOP_LOSS_PCT = 0.03
    DEFAULT_TAKE_PROFIT_PCT = 0.05

    def __init__(
        self,
        strategy_id: str,
        symbols: list[str],
        params: dict[str, Any] | None = None,
    ):
        super().__init__(strategy_id, symbols, params)

        # Extract parameters with defaults
        self.rsi_period = self.params.get("rsi_period", self.DEFAULT_RSI_PERIOD)
        self.oversold = self.params.get("oversold", self.DEFAULT_OVERSOLD)
        self.overbought = self.params.get("overbought", self.DEFAULT_OVERBOUGHT)
        self.stop_loss_pct = self.params.get("stop_loss_pct", self.DEFAULT_STOP_LOSS_PCT)
        self.take_profit_pct = self.params.get("take_profit_pct", self.DEFAULT_TAKE_PROFIT_PCT)

    @property
    def name(self) -> str:
        return "rsi_mean_reversion"

    def validate_params(self) -> tuple[bool, str]:
        if self.rsi_period <= 0:
            return False, f"rsi_period must be positive, got {self.rsi_period}"
        if not 0 < self.oversold < 100:
            return False, f"oversold must be between 0 and 100, got {self.oversold}"
        if not 0 < self.overbought < 100:
            return False, f"overbought must be between 0 and 100, got {self.overbought}"
        if self.oversold >= self.overbought:
            return False, f"oversold ({self.oversold}) must be less than overbought ({self.overbought})"
        if not 0 < self.stop_loss_pct < 1:
            return False, f"stop_loss_pct must be between 0 and 1, got {self.stop_loss_pct}"
        if not 0 < self.take_profit_pct < 1:
            return False, f"take_profit_pct must be between 0 and 1, got {self.take_profit_pct}"
        return True, ""

    def get_required_history_days(self) -> int:
        # Need enough data for RSI calculation plus a buffer
        return self.rsi_period + 10

    def generate_signal(
        self,
        symbol: str,
        data: pd.DataFrame,
        current_position: int,
    ) -> Signal:
        """Generate trading signal based on RSI levels.

        Args:
            symbol: Stock symbol
            data: OHLCV DataFrame
            current_position: Current shares held

        Returns:
            Signal with BUY, SELL, or HOLD
        """
        if len(data) < self.rsi_period + 1:
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.HOLD,
                price=data["Close"].iloc[-1],
                reason="Insufficient data for RSI calculation",
            )

        # Calculate RSI
        rsi = calculate_rsi(data["Close"], self.rsi_period)
        current_rsi = rsi.iloc[-1]
        current_price = data["Close"].iloc[-1]

        # Handle NaN RSI
        if pd.isna(current_rsi):
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.HOLD,
                price=current_price,
                reason="RSI calculation returned NaN",
            )

        # Generate signal based on RSI levels
        if current_rsi < self.oversold and current_position == 0:
            stop_loss = current_price * (1 - self.stop_loss_pct)
            take_profit = current_price * (1 + self.take_profit_pct)
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.BUY,
                price=current_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                reason=f"RSI ({current_rsi:.1f}) below oversold level ({self.oversold})",
            )

        if current_rsi > self.overbought and current_position > 0:
            return Signal(
                strategy_id=self.strategy_id,
                symbol=symbol,
                signal_type=SignalType.SELL,
                price=current_price,
                reason=f"RSI ({current_rsi:.1f}) above overbought level ({self.overbought})",
            )

        return Signal(
            strategy_id=self.strategy_id,
            symbol=symbol,
            signal_type=SignalType.HOLD,
            price=current_price,
            reason=f"RSI ({current_rsi:.1f}) in neutral zone ({self.oversold}-{self.overbought})",
        )

    def get_indicators(self, data: pd.DataFrame) -> dict[str, float]:
        """Get current indicator values."""
        if len(data) < self.rsi_period + 1:
            return {}

        rsi = calculate_rsi(data["Close"], self.rsi_period)
        current_rsi = rsi.iloc[-1]

        if pd.isna(current_rsi):
            return {"Close": data["Close"].iloc[-1]}

        return {
            "RSI": current_rsi,
            "Close": data["Close"].iloc[-1],
        }

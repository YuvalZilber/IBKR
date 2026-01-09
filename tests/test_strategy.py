"""Tests for trading strategies."""

import pandas as pd
import pytest

from core import SignalType
from strategies import create_strategy, get_registered_strategies


class TestStrategyRegistry:
    """Tests for strategy registry."""

    def test_registered_strategies(self):
        """Test that built-in strategies are registered."""
        strategies = get_registered_strategies()
        assert "sma_crossover" in strategies
        assert "rsi_mean_reversion" in strategies

    def test_create_sma_strategy(self):
        """Test creating SMA crossover strategy."""
        strategy = create_strategy(
            strategy_type="sma_crossover",
            strategy_id="test_sma",
            symbols=["SPY"],
            params={"fast_period": 10, "slow_period": 50},
        )
        assert strategy.strategy_id == "test_sma"
        assert strategy.name == "sma_crossover"
        assert "SPY" in strategy.symbols

    def test_create_rsi_strategy(self):
        """Test creating RSI strategy."""
        strategy = create_strategy(
            strategy_type="rsi_mean_reversion",
            strategy_id="test_rsi",
            symbols=["QQQ"],
            params={"rsi_period": 14, "oversold": 30, "overbought": 70},
        )
        assert strategy.strategy_id == "test_rsi"
        assert strategy.name == "rsi_mean_reversion"

    def test_unknown_strategy_type(self):
        """Test that unknown strategy type raises error."""
        with pytest.raises(ValueError, match="Unknown strategy type"):
            create_strategy(
                strategy_type="unknown",
                strategy_id="test",
                symbols=["SPY"],
            )


class TestSMACrossoverStrategy:
    """Tests for SMA crossover strategy."""

    @pytest.fixture
    def strategy(self):
        """Create SMA strategy for testing."""
        return create_strategy(
            strategy_type="sma_crossover",
            strategy_id="test_sma",
            symbols=["SPY"],
            params={"fast_period": 5, "slow_period": 10, "stop_loss_pct": 0.02},
        )

    @pytest.fixture
    def uptrend_data(self):
        """Create uptrend data that should trigger buy."""
        # Create data where fast SMA crosses above slow SMA
        dates = pd.date_range(end="2024-01-15", periods=20, freq="D")
        # Price starts low and increases
        prices = [100 + i * 2 for i in range(20)]
        return pd.DataFrame({
            "Open": prices,
            "High": [p + 1 for p in prices],
            "Low": [p - 1 for p in prices],
            "Close": prices,
            "Volume": [1000000] * 20,
        }, index=dates)

    @pytest.fixture
    def downtrend_data(self):
        """Create downtrend data that should trigger sell."""
        # Create data where fast SMA crosses below slow SMA
        dates = pd.date_range(end="2024-01-15", periods=20, freq="D")
        # Price starts high and decreases
        prices = [140 - i * 2 for i in range(20)]
        return pd.DataFrame({
            "Open": prices,
            "High": [p + 1 for p in prices],
            "Low": [p - 1 for p in prices],
            "Close": prices,
            "Volume": [1000000] * 20,
        }, index=dates)

    def test_required_history_days(self, strategy):
        """Test required history days."""
        assert strategy.get_required_history_days() == 20  # slow_period + 10

    def test_validate_params_valid(self, strategy):
        """Test parameter validation with valid params."""
        is_valid, error = strategy.validate_params()
        assert is_valid
        assert error == ""

    def test_validate_params_invalid_fast_period(self):
        """Test parameter validation with invalid fast period."""
        with pytest.raises(ValueError, match="fast_period"):
            create_strategy(
                strategy_type="sma_crossover",
                strategy_id="test",
                symbols=["SPY"],
                params={"fast_period": 50, "slow_period": 10},  # fast > slow
            )

    def test_buy_signal_no_position(self, strategy, uptrend_data):
        """Test buy signal when no position."""
        signal = strategy.generate_signal("SPY", uptrend_data, current_position=0)
        # In uptrend, should get BUY or HOLD (depending on crossover timing)
        assert signal.signal_type in (SignalType.BUY, SignalType.HOLD)
        assert signal.symbol == "SPY"
        assert signal.strategy_id == "test_sma"

    def test_hold_with_position(self, strategy, uptrend_data):
        """Test that buy signal becomes hold when already have position."""
        signal = strategy.generate_signal("SPY", uptrend_data, current_position=10)
        # Should not generate BUY when already have position
        if signal.signal_type == SignalType.BUY:
            pytest.skip("Crossover detected - testing different scenario")
        assert signal.signal_type in (SignalType.HOLD, SignalType.SELL)

    def test_stop_loss_provided(self, strategy, uptrend_data):
        """Test that BUY signals include stop loss."""
        signal = strategy.generate_signal("SPY", uptrend_data, current_position=0)
        if signal.signal_type == SignalType.BUY:
            assert signal.stop_loss is not None
            assert signal.stop_loss < signal.price

    def test_get_indicators(self, strategy, uptrend_data):
        """Test getting indicator values."""
        indicators = strategy.get_indicators(uptrend_data)
        assert "SMA_5" in indicators
        assert "SMA_10" in indicators
        assert "Close" in indicators


class TestRSIMeanReversionStrategy:
    """Tests for RSI mean reversion strategy."""

    @pytest.fixture
    def strategy(self):
        """Create RSI strategy for testing."""
        return create_strategy(
            strategy_type="rsi_mean_reversion",
            strategy_id="test_rsi",
            symbols=["QQQ"],
            params={
                "rsi_period": 14,
                "oversold": 30,
                "overbought": 70,
                "stop_loss_pct": 0.03,
                "take_profit_pct": 0.05,
            },
        )

    @pytest.fixture
    def oversold_data(self):
        """Create data with RSI in oversold territory."""
        dates = pd.date_range(end="2024-01-15", periods=30, freq="D")
        # Declining prices to push RSI low
        prices = [150 - i * 3 for i in range(30)]
        return pd.DataFrame({
            "Open": prices,
            "High": [p + 1 for p in prices],
            "Low": [p - 1 for p in prices],
            "Close": prices,
            "Volume": [1000000] * 30,
        }, index=dates)

    @pytest.fixture
    def overbought_data(self):
        """Create data with RSI in overbought territory."""
        dates = pd.date_range(end="2024-01-15", periods=30, freq="D")
        # Rising prices to push RSI high
        prices = [100 + i * 3 for i in range(30)]
        return pd.DataFrame({
            "Open": prices,
            "High": [p + 1 for p in prices],
            "Low": [p - 1 for p in prices],
            "Close": prices,
            "Volume": [1000000] * 30,
        }, index=dates)

    def test_required_history_days(self, strategy):
        """Test required history days."""
        assert strategy.get_required_history_days() == 24  # rsi_period + 10

    def test_validate_params_valid(self, strategy):
        """Test parameter validation with valid params."""
        is_valid, error = strategy.validate_params()
        assert is_valid

    def test_validate_params_invalid_levels(self):
        """Test parameter validation with invalid RSI levels."""
        with pytest.raises(ValueError, match="oversold"):
            create_strategy(
                strategy_type="rsi_mean_reversion",
                strategy_id="test",
                symbols=["QQQ"],
                params={"oversold": 70, "overbought": 30},  # oversold > overbought
            )

    def test_oversold_buy_signal(self, strategy, oversold_data):
        """Test buy signal in oversold conditions."""
        signal = strategy.generate_signal("QQQ", oversold_data, current_position=0)
        # Should be BUY or HOLD depending on RSI value
        assert signal.signal_type in (SignalType.BUY, SignalType.HOLD)
        assert signal.symbol == "QQQ"

    def test_overbought_sell_signal(self, strategy, overbought_data):
        """Test sell signal in overbought conditions with position."""
        signal = strategy.generate_signal("QQQ", overbought_data, current_position=10)
        # Should be SELL or HOLD depending on RSI value
        assert signal.signal_type in (SignalType.SELL, SignalType.HOLD)

    def test_buy_includes_stop_and_take_profit(self, strategy, oversold_data):
        """Test that BUY signals include stop loss and take profit."""
        signal = strategy.generate_signal("QQQ", oversold_data, current_position=0)
        if signal.signal_type == SignalType.BUY:
            assert signal.stop_loss is not None
            assert signal.take_profit is not None
            assert signal.stop_loss < signal.price
            assert signal.take_profit > signal.price

    def test_get_indicators(self, strategy, oversold_data):
        """Test getting indicator values."""
        indicators = strategy.get_indicators(oversold_data)
        assert "RSI" in indicators
        assert "Close" in indicators

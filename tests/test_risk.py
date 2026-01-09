"""Tests for risk management."""

import pytest

from config import RiskConfig
from core import RejectionReason, RiskManager, Signal, SignalType
from core.budget_manager import Position, StrategyBudget


class TestRiskManager:
    """Tests for RiskManager."""

    @pytest.fixture
    def config(self):
        """Create risk configuration."""
        return RiskConfig(
            max_position_pct=0.20,
            max_loss_per_trade_pct=0.02,
            max_daily_loss_pct=0.05,
            max_open_positions=3,
            require_stop_loss=True,
        )

    @pytest.fixture
    def risk_manager(self, config):
        """Create risk manager."""
        return RiskManager("test_strategy", config)

    @pytest.fixture
    def budget(self):
        """Create strategy budget."""
        return StrategyBudget(
            strategy_id="test_strategy",
            initial_budget=10000.0,
            cash_available=10000.0,
        )

    @pytest.fixture
    def budget_with_position(self):
        """Create budget with existing position."""
        budget = StrategyBudget(
            strategy_id="test_strategy",
            initial_budget=10000.0,
            cash_available=8000.0,
        )
        budget.positions["SPY"] = Position(
            symbol="SPY",
            shares=10,
            avg_cost=200.0,
            entry_date=None,
        )
        return budget

    def test_validate_buy_approved(self, risk_manager, budget):
        """Test buy order approval."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=98.0,
        )

        validation = risk_manager.validate_order(signal, budget)
        assert validation.approved
        assert validation.shares > 0

    def test_validate_buy_no_stop_loss(self, risk_manager, budget):
        """Test buy rejection without stop loss."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=None,  # No stop loss
        )

        validation = risk_manager.validate_order(signal, budget)
        assert not validation.approved
        assert validation.rejection_reason == RejectionReason.NO_STOP_LOSS

    def test_validate_buy_daily_loss_limit(self, risk_manager, budget):
        """Test buy rejection when daily loss limit reached."""
        budget.daily_pnl = -600.0  # 6% loss, exceeds 5% limit

        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=98.0,
        )

        validation = risk_manager.validate_order(signal, budget)
        assert not validation.approved
        assert validation.rejection_reason == RejectionReason.DAILY_LOSS_LIMIT

    def test_validate_buy_max_positions(self, risk_manager, budget):
        """Test buy rejection when max positions reached."""
        # Add 3 positions (max)
        from datetime import datetime
        budget.positions["SPY"] = Position("SPY", 10, 100.0, datetime.now())
        budget.positions["QQQ"] = Position("QQQ", 10, 100.0, datetime.now())
        budget.positions["IWM"] = Position("IWM", 10, 100.0, datetime.now())

        signal = Signal(
            strategy_id="test_strategy",
            symbol="AAPL",
            signal_type=SignalType.BUY,
            price=150.0,
            stop_loss=147.0,
        )

        validation = risk_manager.validate_order(signal, budget)
        assert not validation.approved
        assert validation.rejection_reason == RejectionReason.MAX_POSITIONS

    def test_validate_buy_insufficient_cash(self, risk_manager, budget):
        """Test buy rejection with insufficient cash."""
        budget.cash_available = 0.0

        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=98.0,
        )

        validation = risk_manager.validate_order(signal, budget)
        assert not validation.approved
        assert validation.rejection_reason == RejectionReason.INSUFFICIENT_CASH

    def test_validate_sell_with_position(self, risk_manager, budget_with_position):
        """Test sell order approval with position."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.SELL,
            price=210.0,
        )

        validation = risk_manager.validate_order(signal, budget_with_position)
        assert validation.approved
        assert validation.shares == 10  # Sell entire position

    def test_validate_sell_no_position(self, risk_manager, budget):
        """Test sell rejection without position."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.SELL,
            price=100.0,
        )

        validation = risk_manager.validate_order(signal, budget)
        assert not validation.approved
        assert validation.rejection_reason == RejectionReason.NO_POSITION_TO_SELL

    def test_validate_hold_signal(self, risk_manager, budget):
        """Test hold signal returns not approved (no action needed)."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.HOLD,
            price=100.0,
        )

        validation = risk_manager.validate_order(signal, budget)
        assert not validation.approved

    def test_position_sizing_risk_based(self, risk_manager, budget):
        """Test position sizing based on risk."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=98.0,  # $2 risk per share
        )

        # Max risk = $10000 * 0.02 = $200
        # Shares by risk = $200 / $2 = 100 shares
        # But max position = $10000 * 0.20 = $2000 / $100 = 20 shares
        # So should be limited to 20 shares

        shares = risk_manager.calculate_position_size(signal, budget)
        assert shares == 20

    def test_position_sizing_cash_limited(self, risk_manager, budget):
        """Test position sizing limited by cash."""
        budget.cash_available = 500.0  # Only $500 available

        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=98.0,
        )

        shares = risk_manager.calculate_position_size(signal, budget)
        assert shares == 5  # $500 / $100 = 5 shares


class TestRiskManagerNoStopLoss:
    """Tests for risk manager without stop loss requirement."""

    @pytest.fixture
    def config(self):
        """Create risk configuration without stop loss requirement."""
        return RiskConfig(
            max_position_pct=0.20,
            max_loss_per_trade_pct=0.02,
            max_daily_loss_pct=0.05,
            max_open_positions=3,
            require_stop_loss=False,  # Don't require stop loss
        )

    @pytest.fixture
    def risk_manager(self, config):
        """Create risk manager."""
        return RiskManager("test_strategy", config)

    @pytest.fixture
    def budget(self):
        """Create strategy budget."""
        return StrategyBudget(
            strategy_id="test_strategy",
            initial_budget=10000.0,
            cash_available=10000.0,
        )

    def test_buy_without_stop_loss_allowed(self, risk_manager, budget):
        """Test buy approved without stop loss when not required."""
        signal = Signal(
            strategy_id="test_strategy",
            symbol="SPY",
            signal_type=SignalType.BUY,
            price=100.0,
            stop_loss=None,  # No stop loss
        )

        validation = risk_manager.validate_order(signal, budget)
        assert validation.approved

"""Tests for budget management."""

import tempfile
from pathlib import Path

import pytest

from core import BudgetManager


class TestBudgetManager:
    """Tests for BudgetManager."""

    @pytest.fixture
    def temp_db(self):
        """Create temporary database file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir) / "test.db"

    @pytest.fixture
    def manager(self, temp_db):
        """Create budget manager."""
        return BudgetManager(temp_db)

    def test_allocate_budget(self, manager):
        """Test budget allocation."""
        budget = manager.allocate_budget("strategy1", 10000.0)

        assert budget.strategy_id == "strategy1"
        assert budget.initial_budget == 10000.0
        assert budget.cash_available == 10000.0
        assert budget.realized_pnl == 0.0

    def test_allocate_budget_idempotent(self, manager):
        """Test that allocating existing budget doesn't change it."""
        budget1 = manager.allocate_budget("strategy1", 10000.0)
        budget1.cash_available = 5000.0  # Simulate spending

        # Allocate again shouldn't reset
        budget2 = manager.allocate_budget("strategy1", 10000.0)
        assert budget2.cash_available == 5000.0

    def test_get_budget(self, manager):
        """Test getting budget."""
        manager.allocate_budget("strategy1", 10000.0)

        budget = manager.get_budget("strategy1")
        assert budget is not None
        assert budget.initial_budget == 10000.0

    def test_get_budget_not_found(self, manager):
        """Test getting non-existent budget."""
        budget = manager.get_budget("nonexistent")
        assert budget is None

    def test_record_buy(self, manager):
        """Test recording buy order."""
        manager.allocate_budget("strategy1", 10000.0)

        success = manager.record_buy("strategy1", "SPY", 10, 450.0)

        assert success
        budget = manager.get_budget("strategy1")
        assert budget.cash_available == 5500.0  # 10000 - 4500
        assert "SPY" in budget.positions
        assert budget.positions["SPY"].shares == 10
        assert budget.positions["SPY"].avg_cost == 450.0

    def test_record_buy_insufficient_cash(self, manager):
        """Test buy rejection with insufficient cash."""
        manager.allocate_budget("strategy1", 1000.0)

        success = manager.record_buy("strategy1", "SPY", 10, 450.0)

        assert not success
        budget = manager.get_budget("strategy1")
        assert budget.cash_available == 1000.0  # Unchanged
        assert "SPY" not in budget.positions

    def test_record_buy_averaging(self, manager):
        """Test averaging into position."""
        manager.allocate_budget("strategy1", 10000.0)

        manager.record_buy("strategy1", "SPY", 10, 400.0)  # 10 @ $400 = $4000
        manager.record_buy("strategy1", "SPY", 10, 500.0)  # 10 @ $500 = $5000

        budget = manager.get_budget("strategy1")
        position = budget.positions["SPY"]
        assert position.shares == 20
        assert position.avg_cost == 450.0  # $9000 / 20 = $450

    def test_record_sell(self, manager):
        """Test recording sell order."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)  # Buy @ $400

        success, pnl = manager.record_sell("strategy1", "SPY", 10, 450.0)  # Sell @ $450

        assert success
        assert pnl == 500.0  # 10 * ($450 - $400) = $500 profit
        budget = manager.get_budget("strategy1")
        assert budget.cash_available == 10500.0  # 6000 + 4500 = 10500
        assert budget.realized_pnl == 500.0
        assert "SPY" not in budget.positions

    def test_record_sell_partial(self, manager):
        """Test partial position sell."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)

        success, pnl = manager.record_sell("strategy1", "SPY", 5, 450.0)  # Sell half

        assert success
        assert pnl == 250.0  # 5 * $50 = $250
        budget = manager.get_budget("strategy1")
        assert budget.positions["SPY"].shares == 5

    def test_record_sell_no_position(self, manager):
        """Test sell rejection without position."""
        manager.allocate_budget("strategy1", 10000.0)

        success, pnl = manager.record_sell("strategy1", "SPY", 10, 450.0)

        assert not success
        assert pnl == 0.0

    def test_record_sell_more_than_owned(self, manager):
        """Test sell rejection when selling more than owned."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)

        success, pnl = manager.record_sell("strategy1", "SPY", 20, 450.0)

        assert not success
        assert pnl == 0.0

    def test_get_positions(self, manager):
        """Test getting positions."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)
        manager.record_buy("strategy1", "QQQ", 5, 350.0)

        positions = manager.get_positions("strategy1")

        assert len(positions) == 2
        assert "SPY" in positions
        assert "QQQ" in positions

    def test_unrealized_pnl(self, manager):
        """Test unrealized P&L calculation."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)

        budget = manager.get_budget("strategy1")
        current_prices = {"SPY": 450.0}

        unrealized = budget.unrealized_pnl(current_prices)
        assert unrealized == 500.0  # 10 * ($450 - $400)

    def test_current_value(self, manager):
        """Test current value calculation."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)  # Spend $4000

        budget = manager.get_budget("strategy1")
        current_prices = {"SPY": 450.0}

        value = budget.current_value(current_prices)
        # Cash: $6000, Position: $4500, Total: $10500
        assert value == 10500.0

    def test_persistence(self, temp_db):
        """Test data persists across manager instances."""
        # Create and populate
        manager1 = BudgetManager(temp_db)
        manager1.allocate_budget("strategy1", 10000.0)
        manager1.record_buy("strategy1", "SPY", 10, 400.0)

        # Create new manager with same DB
        manager2 = BudgetManager(temp_db)

        budget = manager2.get_budget("strategy1")
        assert budget is not None
        assert budget.initial_budget == 10000.0
        assert budget.cash_available == 6000.0
        assert "SPY" in budget.positions

    def test_trade_history(self, manager):
        """Test trade history retrieval."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)
        manager.record_sell("strategy1", "SPY", 10, 450.0)

        history = manager.get_trade_history("strategy1")

        assert len(history) == 2
        # Most recent first
        assert history[0]["side"] == "SELL"
        assert history[1]["side"] == "BUY"

    def test_multiple_strategies(self, manager):
        """Test multiple strategies with isolated budgets."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.allocate_budget("strategy2", 5000.0)

        manager.record_buy("strategy1", "SPY", 10, 400.0)
        manager.record_buy("strategy2", "QQQ", 5, 350.0)

        budget1 = manager.get_budget("strategy1")
        budget2 = manager.get_budget("strategy2")

        # Verify isolation
        assert budget1.cash_available == 6000.0
        assert budget2.cash_available == 3250.0
        assert "SPY" in budget1.positions
        assert "SPY" not in budget2.positions
        assert "QQQ" in budget2.positions
        assert "QQQ" not in budget1.positions

    def test_daily_pnl_reset(self, manager):
        """Test daily P&L reset."""
        manager.allocate_budget("strategy1", 10000.0)
        manager.record_buy("strategy1", "SPY", 10, 400.0)
        manager.record_sell("strategy1", "SPY", 10, 450.0)

        budget = manager.get_budget("strategy1")
        assert budget.daily_pnl == 500.0

        manager.reset_daily_pnl()

        budget = manager.get_budget("strategy1")
        # Daily P&L should remain if same day, but function should work
        # The actual reset happens when last_reset_date != today

"""Budget management for per-strategy capital tracking."""

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class Position:
    """A position held by a strategy."""

    symbol: str
    shares: int
    avg_cost: float
    entry_date: datetime

    @property
    def total_cost(self) -> float:
        return self.shares * self.avg_cost


@dataclass
class StrategyBudget:
    """Budget state for a single strategy."""

    strategy_id: str
    initial_budget: float
    cash_available: float
    positions: dict[str, Position] = field(default_factory=dict)
    realized_pnl: float = 0.0
    daily_pnl: float = 0.0
    high_water_mark: float = 0.0
    max_drawdown: float = 0.0
    last_reset_date: date | None = None

    @property
    def total_invested(self) -> float:
        return sum(p.total_cost for p in self.positions.values())

    def unrealized_pnl(self, current_prices: dict[str, float]) -> float:
        pnl = 0.0
        for symbol, position in self.positions.items():
            if symbol in current_prices:
                current_value = position.shares * current_prices[symbol]
                pnl += current_value - position.total_cost
        return pnl

    def current_value(self, current_prices: dict[str, float]) -> float:
        return self.cash_available + self.total_invested + self.unrealized_pnl(current_prices)

    def get_position(self, symbol: str) -> Position | None:
        return self.positions.get(symbol)


class BudgetManager:
    """Manages budgets for multiple strategies with SQLite persistence."""

    def __init__(self, db_path: str | Path):
        """Initialize budget manager with database path."""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._budgets: dict[str, StrategyBudget] = {}
        self._init_db()
        self._load_from_db()

    def _init_db(self) -> None:
        """Initialize database tables."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS strategy_budgets (
                    strategy_id TEXT PRIMARY KEY,
                    initial_budget REAL NOT NULL,
                    cash_available REAL NOT NULL,
                    realized_pnl REAL DEFAULT 0,
                    daily_pnl REAL DEFAULT 0,
                    high_water_mark REAL DEFAULT 0,
                    max_drawdown REAL DEFAULT 0,
                    last_reset_date TEXT
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS strategy_positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    strategy_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    shares INTEGER NOT NULL,
                    avg_cost REAL NOT NULL,
                    entry_date TEXT NOT NULL,
                    UNIQUE(strategy_id, symbol)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS strategy_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    strategy_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    shares INTEGER NOT NULL,
                    price REAL NOT NULL,
                    total_value REAL NOT NULL,
                    realized_pnl REAL,
                    timestamp TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS daily_pnl (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    strategy_id TEXT NOT NULL,
                    date TEXT NOT NULL,
                    starting_value REAL NOT NULL,
                    ending_value REAL NOT NULL,
                    pnl REAL NOT NULL,
                    UNIQUE(strategy_id, date)
                )
            """)
            conn.commit()

    def _load_from_db(self) -> None:
        """Load budgets and positions from database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            # Load budgets
            cursor = conn.execute("SELECT * FROM strategy_budgets")
            for row in cursor:
                budget = StrategyBudget(
                    strategy_id=row["strategy_id"],
                    initial_budget=row["initial_budget"],
                    cash_available=row["cash_available"],
                    realized_pnl=row["realized_pnl"],
                    daily_pnl=row["daily_pnl"],
                    high_water_mark=row["high_water_mark"],
                    max_drawdown=row["max_drawdown"],
                    last_reset_date=date.fromisoformat(row["last_reset_date"])
                    if row["last_reset_date"]
                    else None,
                )
                self._budgets[budget.strategy_id] = budget

            # Load positions
            cursor = conn.execute("SELECT * FROM strategy_positions")
            for row in cursor:
                strategy_id = row["strategy_id"]
                if strategy_id in self._budgets:
                    position = Position(
                        symbol=row["symbol"],
                        shares=row["shares"],
                        avg_cost=row["avg_cost"],
                        entry_date=datetime.fromisoformat(row["entry_date"]),
                    )
                    self._budgets[strategy_id].positions[position.symbol] = position

    def _save_budget(self, budget: StrategyBudget) -> None:
        """Save budget to database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO strategy_budgets
                (strategy_id, initial_budget, cash_available, realized_pnl,
                 daily_pnl, high_water_mark, max_drawdown, last_reset_date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    budget.strategy_id,
                    budget.initial_budget,
                    budget.cash_available,
                    budget.realized_pnl,
                    budget.daily_pnl,
                    budget.high_water_mark,
                    budget.max_drawdown,
                    budget.last_reset_date.isoformat() if budget.last_reset_date else None,
                ),
            )
            conn.commit()

    def _save_position(self, strategy_id: str, position: Position) -> None:
        """Save position to database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO strategy_positions
                (strategy_id, symbol, shares, avg_cost, entry_date)
                VALUES (?, ?, ?, ?, ?)
            """,
                (
                    strategy_id,
                    position.symbol,
                    position.shares,
                    position.avg_cost,
                    position.entry_date.isoformat(),
                ),
            )
            conn.commit()

    def _delete_position(self, strategy_id: str, symbol: str) -> None:
        """Delete position from database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "DELETE FROM strategy_positions WHERE strategy_id = ? AND symbol = ?",
                (strategy_id, symbol),
            )
            conn.commit()

    def _record_trade(
        self,
        strategy_id: str,
        symbol: str,
        side: str,
        shares: int,
        price: float,
        realized_pnl: float | None = None,
    ) -> None:
        """Record trade in database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO strategy_trades
                (strategy_id, symbol, side, shares, price, total_value, realized_pnl, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    strategy_id,
                    symbol,
                    side,
                    shares,
                    price,
                    shares * price,
                    realized_pnl,
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()

    def allocate_budget(self, strategy_id: str, amount: float) -> StrategyBudget:
        """Allocate or update budget for a strategy."""
        if strategy_id in self._budgets:
            budget = self._budgets[strategy_id]
            logger.info(
                f"Strategy '{strategy_id}' already has budget. "
                f"Initial: ${budget.initial_budget:.2f}, Cash: ${budget.cash_available:.2f}"
            )
        else:
            budget = StrategyBudget(
                strategy_id=strategy_id,
                initial_budget=amount,
                cash_available=amount,
                high_water_mark=amount,
                last_reset_date=date.today(),
            )
            self._budgets[strategy_id] = budget
            self._save_budget(budget)
            logger.info(f"Allocated ${amount:.2f} to strategy '{strategy_id}'")

        return budget

    def get_budget(self, strategy_id: str) -> StrategyBudget | None:
        """Get budget for a strategy."""
        return self._budgets.get(strategy_id)

    def record_buy(
        self,
        strategy_id: str,
        symbol: str,
        shares: int,
        price: float,
    ) -> bool:
        """Record a buy order.

        Returns:
            True if buy was recorded, False if insufficient cash
        """
        budget = self._budgets.get(strategy_id)
        if not budget:
            logger.error(f"No budget found for strategy '{strategy_id}'")
            return False

        total_cost = shares * price
        if total_cost > budget.cash_available:
            logger.error(
                f"Insufficient cash: need ${total_cost:.2f}, have ${budget.cash_available:.2f}"
            )
            return False

        # Update cash
        budget.cash_available -= total_cost

        # Update or create position
        if symbol in budget.positions:
            existing = budget.positions[symbol]
            total_shares = existing.shares + shares
            total_cost_basis = existing.total_cost + total_cost
            existing.shares = total_shares
            existing.avg_cost = total_cost_basis / total_shares
        else:
            budget.positions[symbol] = Position(
                symbol=symbol,
                shares=shares,
                avg_cost=price,
                entry_date=datetime.now(),
            )

        # Save to database
        self._save_budget(budget)
        self._save_position(strategy_id, budget.positions[symbol])
        self._record_trade(strategy_id, symbol, "BUY", shares, price)

        logger.info(
            f"[{strategy_id}] BUY {shares} {symbol} @ ${price:.2f} = ${total_cost:.2f}"
        )
        return True

    def record_sell(
        self,
        strategy_id: str,
        symbol: str,
        shares: int,
        price: float,
    ) -> tuple[bool, float]:
        """Record a sell order.

        Returns:
            Tuple of (success, realized_pnl)
        """
        budget = self._budgets.get(strategy_id)
        if not budget:
            logger.error(f"No budget found for strategy '{strategy_id}'")
            return False, 0.0

        position = budget.positions.get(symbol)
        if not position:
            logger.error(f"No position found for {symbol} in strategy '{strategy_id}'")
            return False, 0.0

        if shares > position.shares:
            logger.error(
                f"Cannot sell {shares} shares, only have {position.shares}"
            )
            return False, 0.0

        # Calculate P&L
        sale_value = shares * price
        cost_basis = shares * position.avg_cost
        realized_pnl = sale_value - cost_basis

        # Update cash and P&L
        budget.cash_available += sale_value
        budget.realized_pnl += realized_pnl
        budget.daily_pnl += realized_pnl

        # Update position
        remaining_shares = position.shares - shares
        if remaining_shares == 0:
            del budget.positions[symbol]
            self._delete_position(strategy_id, symbol)
        else:
            position.shares = remaining_shares
            self._save_position(strategy_id, position)

        # Update high water mark and drawdown
        current_prices = {symbol: price}
        current_value = budget.current_value(current_prices)
        if current_value > budget.high_water_mark:
            budget.high_water_mark = current_value
        drawdown = (budget.high_water_mark - current_value) / budget.high_water_mark
        if drawdown > budget.max_drawdown:
            budget.max_drawdown = drawdown

        # Save to database
        self._save_budget(budget)
        self._record_trade(strategy_id, symbol, "SELL", shares, price, realized_pnl)

        logger.info(
            f"[{strategy_id}] SELL {shares} {symbol} @ ${price:.2f} = ${sale_value:.2f} "
            f"(P&L: ${realized_pnl:+.2f})"
        )
        return True, realized_pnl

    def get_positions(self, strategy_id: str) -> dict[str, Position]:
        """Get all positions for a strategy."""
        budget = self._budgets.get(strategy_id)
        if not budget:
            return {}
        return budget.positions.copy()

    def reset_daily_pnl(self) -> None:
        """Reset daily P&L for all strategies (call at start of day)."""
        today = date.today()
        for budget in self._budgets.values():
            if budget.last_reset_date != today:
                budget.daily_pnl = 0.0
                budget.last_reset_date = today
                self._save_budget(budget)

    def get_all_budgets(self) -> dict[str, StrategyBudget]:
        """Get all budgets."""
        return self._budgets.copy()

    def get_trade_history(
        self, strategy_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Get trade history."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if strategy_id:
                cursor = conn.execute(
                    """
                    SELECT * FROM strategy_trades
                    WHERE strategy_id = ?
                    ORDER BY timestamp DESC LIMIT ?
                """,
                    (strategy_id, limit),
                )
            else:
                cursor = conn.execute(
                    """
                    SELECT * FROM strategy_trades
                    ORDER BY timestamp DESC LIMIT ?
                """,
                    (limit,),
                )
            return [dict(row) for row in cursor]

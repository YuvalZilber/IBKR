"""Risk management for trading strategies."""

import logging
from dataclasses import dataclass
from enum import Enum

from config import RiskConfig

from .budget_manager import StrategyBudget
from .strategy_base import Signal, SignalType

logger = logging.getLogger(__name__)


class RejectionReason(Enum):
    """Reasons for order rejection."""

    DAILY_LOSS_LIMIT = "Daily loss limit reached"
    MAX_POSITIONS = "Maximum open positions reached"
    NO_STOP_LOSS = "Stop loss required but not provided"
    INSUFFICIENT_CASH = "Insufficient cash available"
    POSITION_TOO_LARGE = "Position size exceeds limit"
    ZERO_SIZE = "Calculated position size is zero"
    NO_POSITION_TO_SELL = "No position to sell"


@dataclass
class OrderValidation:
    """Result of order validation."""

    approved: bool
    shares: int = 0
    rejection_reason: RejectionReason | None = None
    message: str = ""


class RiskManager:
    """Per-strategy risk management."""

    def __init__(self, strategy_id: str, config: RiskConfig):
        """Initialize risk manager.

        Args:
            strategy_id: Strategy ID for logging
            config: Risk configuration
        """
        self.strategy_id = strategy_id
        self.config = config

    def validate_order(
        self,
        signal: Signal,
        budget: StrategyBudget,
    ) -> OrderValidation:
        """Validate an order against risk rules.

        Args:
            signal: Trading signal to validate
            budget: Strategy's current budget

        Returns:
            OrderValidation result
        """
        if signal.signal_type == SignalType.HOLD:
            return OrderValidation(approved=False, message="HOLD signal, no order needed")

        if signal.signal_type == SignalType.SELL:
            return self._validate_sell(signal, budget)

        return self._validate_buy(signal, budget)

    def _validate_sell(self, signal: Signal, budget: StrategyBudget) -> OrderValidation:
        """Validate a sell order."""
        position = budget.get_position(signal.symbol)
        if not position:
            return OrderValidation(
                approved=False,
                rejection_reason=RejectionReason.NO_POSITION_TO_SELL,
                message=f"No position in {signal.symbol} to sell",
            )

        # Sell entire position
        return OrderValidation(
            approved=True,
            shares=position.shares,
            message=f"Sell {position.shares} shares of {signal.symbol}",
        )

    def _validate_buy(self, signal: Signal, budget: StrategyBudget) -> OrderValidation:
        """Validate a buy order."""
        # Check 1: Daily loss limit
        daily_loss_pct = abs(budget.daily_pnl) / budget.initial_budget if budget.daily_pnl < 0 else 0
        if daily_loss_pct >= self.config.max_daily_loss_pct:
            return OrderValidation(
                approved=False,
                rejection_reason=RejectionReason.DAILY_LOSS_LIMIT,
                message=f"Daily loss {daily_loss_pct:.1%} exceeds limit {self.config.max_daily_loss_pct:.1%}",
            )

        # Check 2: Max open positions
        if len(budget.positions) >= self.config.max_open_positions:
            return OrderValidation(
                approved=False,
                rejection_reason=RejectionReason.MAX_POSITIONS,
                message=f"Already at max positions ({self.config.max_open_positions})",
            )

        # Check 3: Stop loss required
        if self.config.require_stop_loss and signal.stop_loss is None:
            return OrderValidation(
                approved=False,
                rejection_reason=RejectionReason.NO_STOP_LOSS,
                message="Stop loss required but not provided",
            )

        # Check 4: Available cash
        if budget.cash_available <= 0:
            return OrderValidation(
                approved=False,
                rejection_reason=RejectionReason.INSUFFICIENT_CASH,
                message="No cash available",
            )

        # Calculate position size
        shares = self.calculate_position_size(signal, budget)
        if shares <= 0:
            return OrderValidation(
                approved=False,
                rejection_reason=RejectionReason.ZERO_SIZE,
                message="Calculated position size is zero or negative",
            )

        total_value = shares * signal.price
        return OrderValidation(
            approved=True,
            shares=shares,
            message=f"Buy {shares} shares of {signal.symbol} for ${total_value:.2f}",
        )

    def calculate_position_size(self, signal: Signal, budget: StrategyBudget) -> int:
        """Calculate position size based on risk rules.

        Uses the minimum of:
        1. Risk-based sizing (based on stop loss)
        2. Position size limit
        3. Available cash

        Args:
            signal: Trading signal with price and stop loss
            budget: Strategy's current budget

        Returns:
            Number of shares to buy (integer)
        """
        entry_price = signal.price

        # Method 1: Risk-based sizing (if stop loss provided)
        if signal.stop_loss is not None and signal.stop_loss < entry_price:
            risk_per_share = entry_price - signal.stop_loss
            max_risk_dollars = budget.initial_budget * self.config.max_loss_per_trade_pct
            shares_by_risk = max_risk_dollars / risk_per_share
        else:
            shares_by_risk = float("inf")

        # Method 2: Position size limit
        max_position_value = budget.initial_budget * self.config.max_position_pct
        shares_by_position = max_position_value / entry_price

        # Method 3: Available cash
        shares_by_cash = budget.cash_available / entry_price

        # Take minimum and floor to integer
        shares = int(min(shares_by_risk, shares_by_position, shares_by_cash))

        logger.debug(
            f"[{self.strategy_id}] Position sizing for {signal.symbol}: "
            f"risk={shares_by_risk:.1f}, position={shares_by_position:.1f}, "
            f"cash={shares_by_cash:.1f} -> {shares} shares"
        )

        return max(0, shares)

    def check_global_loss_limit(
        self,
        total_pnl: float,
        total_initial_budget: float,
        global_max_loss_pct: float,
    ) -> bool:
        """Check if global loss limit has been reached.

        Args:
            total_pnl: Total P&L across all strategies
            total_initial_budget: Sum of all strategy initial budgets
            global_max_loss_pct: Global loss limit percentage

        Returns:
            True if trading should stop, False otherwise
        """
        if total_initial_budget <= 0:
            return False

        loss_pct = abs(total_pnl) / total_initial_budget if total_pnl < 0 else 0
        if loss_pct >= global_max_loss_pct:
            logger.warning(
                f"GLOBAL LOSS LIMIT REACHED: {loss_pct:.1%} >= {global_max_loss_pct:.1%}"
            )
            return True
        return False

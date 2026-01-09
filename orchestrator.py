"""Orchestrator for coordinating multi-strategy trading."""

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import Config, StrategyConfig, load_config
from core import BudgetManager, RiskManager, Signal, SignalType, Strategy
from data import DataProvider
from execution import Broker, IBKRBroker, OrderSide, OrderStatus
from strategies import create_strategy

logger = logging.getLogger(__name__)


@dataclass
class StrategyContext:
    """Context for a single strategy including all its components."""

    config: StrategyConfig
    strategy: Strategy
    risk_manager: RiskManager
    broker: Broker


class Orchestrator:
    """Coordinates multiple trading strategies."""

    def __init__(self, config_path: str | Path):
        """Initialize orchestrator.

        Args:
            config_path: Path to configuration YAML file
        """
        self.config_path = Path(config_path)
        self.config: Config | None = None
        self.budget_manager: BudgetManager | None = None
        self.data_provider: DataProvider | None = None
        self.strategies: dict[str, StrategyContext] = {}
        self._paper_broker: IBKRBroker | None = None
        self._live_broker: IBKRBroker | None = None

    def load_config(self) -> Config:
        """Load and validate configuration."""
        logger.info(f"Loading configuration from {self.config_path}")
        self.config = load_config(self.config_path)
        return self.config

    def initialize(self) -> bool:
        """Initialize all components.

        Returns:
            True if initialization successful
        """
        if self.config is None:
            self.load_config()

        assert self.config is not None

        # Initialize data provider
        self.data_provider = DataProvider()

        # Initialize budget manager
        db_path = Path(self.config_path).parent / self.config.db_path
        self.budget_manager = BudgetManager(db_path)
        self.budget_manager.reset_daily_pnl()

        # Initialize strategies
        for strategy_config in self.config.strategies:
            if not strategy_config.enabled:
                logger.info(f"Strategy '{strategy_config.id}' is disabled, skipping")
                continue

            try:
                self._initialize_strategy(strategy_config)
            except Exception as e:
                logger.error(f"Failed to initialize strategy '{strategy_config.id}': {e}")
                return False

        logger.info(f"Initialized {len(self.strategies)} strategies")
        return True

    def _initialize_strategy(self, config: StrategyConfig) -> None:
        """Initialize a single strategy and its components."""
        # Create strategy instance
        strategy = create_strategy(
            strategy_type=config.type,
            strategy_id=config.id,
            symbols=config.symbols,
            params=config.params,
        )

        # Allocate budget
        assert self.budget_manager is not None
        self.budget_manager.allocate_budget(config.id, config.budget)

        # Create risk manager
        risk_manager = RiskManager(config.id, config.risk)

        # Get or create broker
        broker = self._get_broker(config.mode)

        # Store context
        self.strategies[config.id] = StrategyContext(
            config=config,
            strategy=strategy,
            risk_manager=risk_manager,
            broker=broker,
        )

        logger.info(
            f"Initialized strategy '{config.id}' ({config.type}) "
            f"with ${config.budget:.2f} budget in {config.mode} mode"
        )

    def _get_broker(self, mode: str) -> IBKRBroker:
        """Get or create broker for the specified mode."""
        assert self.config is not None

        if mode == "paper":
            if self._paper_broker is None:
                assert self.config.ibkr.paper is not None
                self._paper_broker = IBKRBroker(self.config.ibkr.paper, "paper")
            return self._paper_broker
        else:
            if self._live_broker is None:
                assert self.config.ibkr.live is not None
                self._live_broker = IBKRBroker(self.config.ibkr.live, "live")
            return self._live_broker

    def connect_brokers(self) -> bool:
        """Connect to all required brokers.

        Returns:
            True if all connections successful
        """
        success = True

        if self._paper_broker is not None:
            if not self._paper_broker.connect():
                logger.error("Failed to connect to paper broker")
                success = False

        if self._live_broker is not None:
            if not self._live_broker.connect():
                logger.error("Failed to connect to live broker")
                success = False

        return success

    def disconnect_brokers(self) -> None:
        """Disconnect from all brokers."""
        if self._paper_broker is not None:
            self._paper_broker.disconnect()
        if self._live_broker is not None:
            self._live_broker.disconnect()

    def run_cycle(self) -> dict[str, Any]:
        """Run a single trading cycle for all strategies.

        Returns:
            Dictionary with cycle results
        """
        assert self.config is not None
        assert self.data_provider is not None
        assert self.budget_manager is not None

        results = {
            "signals": [],
            "orders": [],
            "errors": [],
        }

        # Check global loss limit
        total_pnl = sum(
            b.realized_pnl + b.daily_pnl
            for b in self.budget_manager.get_all_budgets().values()
        )
        total_initial = sum(
            b.initial_budget
            for b in self.budget_manager.get_all_budgets().values()
        )

        if total_initial > 0:
            loss_pct = abs(total_pnl) / total_initial if total_pnl < 0 else 0
            if loss_pct >= self.config.global_max_loss_pct:
                logger.warning(
                    f"GLOBAL LOSS LIMIT REACHED: {loss_pct:.1%}. Halting all trading."
                )
                results["errors"].append("Global loss limit reached")
                return results

        # Process each strategy
        for strategy_id, context in self.strategies.items():
            try:
                strategy_results = self._process_strategy(context)
                results["signals"].extend(strategy_results.get("signals", []))
                results["orders"].extend(strategy_results.get("orders", []))
            except Exception as e:
                logger.error(f"Error processing strategy '{strategy_id}': {e}")
                results["errors"].append(f"{strategy_id}: {str(e)}")

        return results

    def _process_strategy(self, context: StrategyContext) -> dict[str, Any]:
        """Process a single strategy.

        Args:
            context: Strategy context

        Returns:
            Dictionary with signals and orders
        """
        assert self.data_provider is not None
        assert self.budget_manager is not None

        results: dict[str, Any] = {"signals": [], "orders": []}
        strategy = context.strategy
        risk_manager = context.risk_manager
        broker = context.broker
        budget = self.budget_manager.get_budget(strategy.strategy_id)

        if budget is None:
            logger.error(f"No budget found for strategy '{strategy.strategy_id}'")
            return results

        # Check if market is open for real-time prices
        market_open = self.data_provider.is_market_open()

        # Process each symbol
        for symbol in strategy.symbols:
            # Get historical data
            try:
                data = self.data_provider.get_historical_data(
                    symbol, strategy.get_required_history_days()
                )
            except Exception as e:
                logger.error(f"Failed to get data for {symbol}: {e}")
                continue

            # If market is open, update with real-time price
            if market_open:
                realtime_price = self._get_realtime_price(broker, symbol)
                if realtime_price is not None:
                    # Update the last row's Close price with real-time price
                    data = data.copy()
                    data.iloc[-1, data.columns.get_loc("Close")] = realtime_price
                    logger.debug(f"Using real-time price for {symbol}: ${realtime_price:.2f}")

            # Get current position
            position = budget.get_position(symbol)
            current_shares = position.shares if position else 0

            # Generate signal
            signal = strategy.generate_signal(symbol, data, current_shares)
            results["signals"].append({
                "strategy_id": strategy.strategy_id,
                "symbol": symbol,
                "signal": signal.signal_type.value,
                "price": signal.price,
                "reason": signal.reason,
            })

            logger.info(f"[{strategy.strategy_id}] {signal}")

            # Log indicators
            indicators = strategy.get_indicators(data)
            if indicators:
                indicator_str = ", ".join(f"{k}={v:.2f}" for k, v in indicators.items())
                logger.debug(f"[{strategy.strategy_id}] Indicators: {indicator_str}")

            # Skip if HOLD
            if signal.signal_type == SignalType.HOLD:
                continue

            # Validate order
            validation = risk_manager.validate_order(signal, budget)
            if not validation.approved:
                logger.warning(
                    f"[{strategy.strategy_id}] Order rejected: {validation.message}"
                )
                continue

            # Execute order
            order_result = self._execute_order(
                broker, signal, validation.shares, context.config.mode
            )
            results["orders"].append({
                "strategy_id": strategy.strategy_id,
                "symbol": symbol,
                "side": signal.signal_type.value,
                "shares": validation.shares,
                "status": order_result.status.value,
                "message": order_result.message,
            })

            # Update budget if filled
            if order_result.is_filled and order_result.avg_fill_price:
                if signal.signal_type == SignalType.BUY:
                    self.budget_manager.record_buy(
                        strategy.strategy_id,
                        symbol,
                        order_result.filled_quantity,
                        order_result.avg_fill_price,
                    )
                    # Track entry price for strategies that need it (e.g., buy_and_hold)
                    if hasattr(strategy, 'set_entry_price'):
                        strategy.set_entry_price(symbol, order_result.avg_fill_price)
                else:
                    self.budget_manager.record_sell(
                        strategy.strategy_id,
                        symbol,
                        order_result.filled_quantity,
                        order_result.avg_fill_price,
                    )

        return results

    def _get_realtime_price(self, broker: Broker, symbol: str) -> float | None:
        """Get real-time price, trying broker first then data provider.

        Args:
            broker: Broker instance
            symbol: Stock symbol

        Returns:
            Real-time price or None if unavailable
        """
        # Try broker first (IBKR provides real-time data)
        if broker.is_connected():
            price = broker.get_current_price(symbol)
            if price is not None:
                logger.debug(f"Got real-time price from broker for {symbol}: ${price:.2f}")
                return price

        # Fallback to data provider (yfinance)
        assert self.data_provider is not None
        price = self.data_provider.get_current_price(symbol, use_cache=False)
        if price is not None:
            logger.debug(f"Got real-time price from yfinance for {symbol}: ${price:.2f}")
        return price

    def _execute_order(
        self,
        broker: Broker,
        signal: Signal,
        shares: int,
        mode: str,
    ) -> Any:
        """Execute an order via the broker."""
        side = OrderSide.BUY if signal.signal_type == SignalType.BUY else OrderSide.SELL

        # Use signal price as limit price (could add slippage buffer)
        limit_price = signal.price

        logger.info(
            f"[{mode.upper()}] Executing {side.value} {shares} {signal.symbol} "
            f"@ ${limit_price:.2f}"
        )

        result = broker.submit_limit_order(
            symbol=signal.symbol,
            side=side,
            quantity=shares,
            limit_price=limit_price,
        )

        if result.status == OrderStatus.ERROR:
            logger.error(f"Order error: {result.message}")
        elif result.is_filled:
            logger.info(
                f"Order filled: {result.filled_quantity} shares @ "
                f"${result.avg_fill_price:.2f}"
            )
        else:
            logger.info(f"Order status: {result.status.value}")

        return result

    def get_status(self) -> dict[str, Any]:
        """Get current status of all strategies.

        Returns:
            Dictionary with status information
        """
        assert self.budget_manager is not None
        assert self.data_provider is not None

        status = {
            "strategies": {},
            "total": {
                "initial_budget": 0.0,
                "current_value": 0.0,
                "realized_pnl": 0.0,
                "unrealized_pnl": 0.0,
            },
        }

        # Get current prices for all symbols
        all_symbols = set()
        for context in self.strategies.values():
            all_symbols.update(context.strategy.symbols)
        current_prices = self.data_provider.get_multiple_prices(list(all_symbols))

        # Get status for each strategy
        for strategy_id, context in self.strategies.items():
            budget = self.budget_manager.get_budget(strategy_id)
            if budget is None:
                continue

            unrealized = budget.unrealized_pnl(current_prices)
            current_value = budget.current_value(current_prices)

            strategy_status = {
                "mode": context.config.mode,
                "type": context.config.type,
                "symbols": context.strategy.symbols,
                "initial_budget": budget.initial_budget,
                "cash_available": budget.cash_available,
                "total_invested": budget.total_invested,
                "current_value": current_value,
                "realized_pnl": budget.realized_pnl,
                "unrealized_pnl": unrealized,
                "daily_pnl": budget.daily_pnl,
                "positions": [
                    {
                        "symbol": p.symbol,
                        "shares": p.shares,
                        "avg_cost": p.avg_cost,
                        "current_price": current_prices.get(p.symbol),
                    }
                    for p in budget.positions.values()
                ],
            }
            status["strategies"][strategy_id] = strategy_status

            # Update totals
            status["total"]["initial_budget"] += budget.initial_budget
            status["total"]["current_value"] += current_value
            status["total"]["realized_pnl"] += budget.realized_pnl
            status["total"]["unrealized_pnl"] += unrealized

        return status

    def run_interactive(self, interval_seconds: int = 60) -> None:
        """Run in interactive mode with periodic cycles.

        Args:
            interval_seconds: Seconds between cycles
        """
        logger.info(f"Starting interactive mode (interval: {interval_seconds}s)")
        logger.info("Press Ctrl+C to stop")

        try:
            while True:
                cycle_start = time.time()

                # Run trading cycle
                results = self.run_cycle()

                # Log summary
                n_signals = len(results["signals"])
                n_orders = len(results["orders"])
                n_errors = len(results["errors"])
                logger.info(
                    f"Cycle complete: {n_signals} signals, {n_orders} orders, "
                    f"{n_errors} errors"
                )

                # Wait for next cycle
                elapsed = time.time() - cycle_start
                sleep_time = max(0, interval_seconds - elapsed)
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except KeyboardInterrupt:
            logger.info("Stopping interactive mode")
        finally:
            self.disconnect_brokers()

    def health_check(self) -> dict[str, Any]:
        """Perform health check on all components.

        Returns:
            Dictionary with health check results
        """
        results = {
            "config": {"status": "unknown", "message": ""},
            "strategies": {"status": "unknown", "message": ""},
            "data_provider": {"status": "unknown", "message": ""},
            "paper_broker": {"status": "skipped", "message": "Not configured"},
            "live_broker": {"status": "skipped", "message": "Not configured"},
            "database": {"status": "unknown", "message": ""},
        }

        # Check config
        try:
            self.load_config()
            results["config"] = {"status": "ok", "message": "Configuration valid"}
        except Exception as e:
            results["config"] = {"status": "error", "message": str(e)}
            return results

        assert self.config is not None

        # Check strategies can be created
        try:
            for strategy_config in self.config.strategies:
                if strategy_config.enabled:
                    strategy = create_strategy(
                        strategy_type=strategy_config.type,
                        strategy_id=strategy_config.id,
                        symbols=strategy_config.symbols,
                        params=strategy_config.params,
                    )
                    is_valid, error = strategy.validate_params()
                    if not is_valid:
                        raise ValueError(f"Strategy '{strategy_config.id}': {error}")
            results["strategies"] = {"status": "ok", "message": "All strategies valid"}
        except Exception as e:
            results["strategies"] = {"status": "error", "message": str(e)}

        # Check data provider
        try:
            provider = DataProvider()
            data = provider.get_historical_data("SPY", days=10)
            if len(data) > 0:
                results["data_provider"] = {
                    "status": "ok",
                    "message": f"Fetched {len(data)} days of data",
                }
            else:
                results["data_provider"] = {
                    "status": "error",
                    "message": "No data returned",
                }
        except Exception as e:
            results["data_provider"] = {"status": "error", "message": str(e)}

        # Check paper broker
        if self.config.ibkr.paper is not None:
            try:
                broker = IBKRBroker(self.config.ibkr.paper, "paper")
                if broker.connect():
                    account_value = broker.get_account_value()
                    broker.disconnect()
                    results["paper_broker"] = {
                        "status": "ok",
                        "message": f"Connected. Account value: ${account_value:.2f}"
                        if account_value
                        else "Connected",
                    }
                else:
                    results["paper_broker"] = {
                        "status": "error",
                        "message": "Connection failed",
                    }
            except Exception as e:
                results["paper_broker"] = {"status": "error", "message": str(e)}

        # Check live broker
        if self.config.ibkr.live is not None:
            try:
                broker = IBKRBroker(self.config.ibkr.live, "live")
                if broker.connect():
                    account_value = broker.get_account_value()
                    broker.disconnect()
                    results["live_broker"] = {
                        "status": "ok",
                        "message": f"Connected. Account value: ${account_value:.2f}"
                        if account_value
                        else "Connected",
                    }
                else:
                    results["live_broker"] = {
                        "status": "error",
                        "message": "Connection failed",
                    }
            except Exception as e:
                results["live_broker"] = {"status": "error", "message": str(e)}

        # Check database
        try:
            db_path = Path(self.config_path).parent / self.config.db_path
            manager = BudgetManager(db_path)
            results["database"] = {
                "status": "ok",
                "message": f"Database accessible at {db_path}",
            }
        except Exception as e:
            results["database"] = {"status": "error", "message": str(e)}

        return results

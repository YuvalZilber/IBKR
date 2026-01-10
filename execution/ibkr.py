"""Interactive Brokers implementation using ib_insync."""

import logging
import random
import time
from typing import Any

from ib_insync import IB, Contract, LimitOrder, Stock, util

from config import IBKRConnectionConfig

from .broker import Broker, OrderResult, OrderSide, OrderStatus

logger = logging.getLogger(__name__)

# Suppress ib_insync logging
logging.getLogger("ib_insync").setLevel(logging.WARNING)


class IBKRBroker(Broker):
    """Interactive Brokers implementation.

    Connects to TWS or IB Gateway for order execution.
    Only supports limit orders for safety.
    """

    PAPER_PORTS = (7497, 4002)
    LIVE_PORTS = (7496, 4001)

    def __init__(self, config: IBKRConnectionConfig, broker_mode: str):
        """Initialize IBKR broker.

        Args:
            config: Connection configuration
            broker_mode: 'paper' or 'live'
        """
        self._config = config
        self._mode = broker_mode
        self._ib = IB()
        self._validate_port()

    def _validate_port(self) -> None:
        """Validate port matches mode."""
        port = self._config.port
        if self._mode == "paper" and port not in self.PAPER_PORTS:
            raise ValueError(
                f"Paper mode requires port {self.PAPER_PORTS}, got {port}"
            )
        if self._mode == "live" and port not in self.LIVE_PORTS:
            raise ValueError(
                f"Live mode requires port {self.LIVE_PORTS}, got {port}"
            )

    @property
    def mode(self) -> str:
        return self._mode

    def connect(self) -> bool:
        """Connect to IBKR."""
        try:
            if self._ib.isConnected():
                logger.debug(f"Already connected to IBKR ({self._mode})")
                return True

            logger.info(
                f"Connecting to IBKR ({self._mode}) at "
                f"{self._config.host}:{self._config.port}"
            )

            client_id = self._config.client_id
            if not client_id or client_id <= 0:
                client_id = random.randint(1000, 9999)
                logger.info(
                    f"Generated clientId {client_id} for IBKR ({self._mode})"
                )

            connect_kwargs = {
                "host": self._config.host,
                "port": self._config.port,
                "clientId": client_id,
                "timeout": self._config.timeout,
                "readonly": self._config.readonly,
            }
            if self._config.ssl:
                connect_kwargs["ssl"] = True

            try:
                self._ib.connect(**connect_kwargs)
            except TypeError as e:
                if "ssl" not in connect_kwargs:
                    raise
                logger.warning(
                    "ib_insync does not support ssl parameter; retrying without SSL"
                )
                connect_kwargs.pop("ssl", None)
                self._ib.connect(**connect_kwargs)

            # Wait for connection
            time.sleep(1)

            if self._ib.isConnected():
                logger.info(f"Connected to IBKR ({self._mode})")
                return True
            else:
                logger.error(f"Failed to connect to IBKR ({self._mode})")
                return False

        except Exception as e:
            logger.error(f"IBKR connection error ({self._mode}): {e}")
            return False

    def disconnect(self) -> None:
        """Disconnect from IBKR."""
        if self._ib.isConnected():
            self._ib.disconnect()
            logger.info(f"Disconnected from IBKR ({self._mode})")

    def is_connected(self) -> bool:
        """Check if connected to IBKR."""
        return self._ib.isConnected()

    def _get_account_summary(self) -> dict[str, Any]:
        """Get account summary values."""
        summary = {}
        try:
            account_values = self._ib.accountSummary()
            for av in account_values:
                if av.tag in ("NetLiquidation", "BuyingPower", "TotalCashValue"):
                    summary[av.tag] = float(av.value)
        except Exception as e:
            logger.error(f"Error getting account summary: {e}")
        return summary

    def get_account_value(self) -> float | None:
        """Get total account value (Net Liquidation Value)."""
        if not self.is_connected():
            return None
        summary = self._get_account_summary()
        return summary.get("NetLiquidation")

    def get_buying_power(self) -> float | None:
        """Get available buying power."""
        if not self.is_connected():
            return None
        summary = self._get_account_summary()
        return summary.get("BuyingPower")

    def _create_stock_contract(self, symbol: str) -> Contract:
        """Create a stock contract for US equities."""
        return Stock(symbol, "SMART", "USD")

    def get_current_price(self, symbol: str) -> float | None:
        """Get current market price from IBKR."""
        return None
        # todo: subscribe to real-time data
        if not self.is_connected():
            return None

        try:
            contract = self._create_stock_contract(symbol)
            self._ib.qualifyContracts(contract)

            # Request market data
            ticker = self._ib.reqMktData(contract, "", False, False)

            # Wait for data with timeout
            for _ in range(50):  # 5 second timeout
                self._ib.sleep(0.1)
                if ticker.last is not None and not util.isNan(ticker.last):
                    price = ticker.last
                    self._ib.cancelMktData(contract)
                    return float(price)
                if ticker.close is not None and not util.isNan(ticker.close):
                    price = ticker.close
                    self._ib.cancelMktData(contract)
                    return float(price)

            self._ib.cancelMktData(contract)
            logger.warning(f"No price data available for {symbol}")
            return None

        except Exception as e:
            logger.error(f"Error getting price for {symbol}: {e}")
            return None

    def submit_limit_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: int,
        limit_price: float,
    ) -> OrderResult:
        """Submit a limit order to IBKR."""
        if not self.is_connected():
            return OrderResult(
                order_id="",
                status=OrderStatus.ERROR,
                symbol=symbol,
                side=side,
                requested_quantity=quantity,
                message="Not connected to IBKR",
            )

        try:
            contract = self._create_stock_contract(symbol)
            self._ib.qualifyContracts(contract)

            action = "BUY" if side == OrderSide.BUY else "SELL"
            order = LimitOrder(action, quantity, limit_price)

            trade = self._ib.placeOrder(contract, order)

            # Wait for order acknowledgment
            self._ib.sleep(1)

            order_id = str(trade.order.orderId)
            logger.info(
                f"[{self._mode.upper()}] Submitted {action} {quantity} {symbol} "
                f"@ ${limit_price:.2f} (Order ID: {order_id})"
            )

            return OrderResult(
                order_id=order_id,
                status=self._map_order_status(trade.orderStatus.status),
                symbol=symbol,
                side=side,
                requested_quantity=quantity,
                filled_quantity=int(trade.orderStatus.filled),
                avg_fill_price=trade.orderStatus.avgFillPrice or None,
                message=trade.orderStatus.status,
            )

        except Exception as e:
            logger.error(f"Error submitting order: {e}")
            return OrderResult(
                order_id="",
                status=OrderStatus.ERROR,
                symbol=symbol,
                side=side,
                requested_quantity=quantity,
                message=str(e),
            )

    def _map_order_status(self, ibkr_status: str) -> OrderStatus:
        """Map IBKR status string to OrderStatus enum."""
        status_map = {
            "PendingSubmit": OrderStatus.PENDING,
            "PendingCancel": OrderStatus.PENDING,
            "PreSubmitted": OrderStatus.PENDING,
            "Submitted": OrderStatus.SUBMITTED,
            "Filled": OrderStatus.FILLED,
            "Cancelled": OrderStatus.CANCELLED,
            "Inactive": OrderStatus.REJECTED,
            "ApiCancelled": OrderStatus.CANCELLED,
        }
        return status_map.get(ibkr_status, OrderStatus.PENDING)

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an order."""
        if not self.is_connected():
            return False

        try:
            # Find the trade by order ID
            for trade in self._ib.openTrades():
                if str(trade.order.orderId) == order_id:
                    self._ib.cancelOrder(trade.order)
                    logger.info(f"Cancelled order {order_id}")
                    return True

            logger.warning(f"Order {order_id} not found in open trades")
            return False

        except Exception as e:
            logger.error(f"Error cancelling order {order_id}: {e}")
            return False

    def get_order_status(self, order_id: str) -> OrderResult | None:
        """Get status of an order."""
        if not self.is_connected():
            return None

        try:
            # Check open trades
            for trade in self._ib.openTrades():
                if str(trade.order.orderId) == order_id:
                    return OrderResult(
                        order_id=order_id,
                        status=self._map_order_status(trade.orderStatus.status),
                        symbol=trade.contract.symbol,
                        side=OrderSide.BUY if trade.order.action == "BUY" else OrderSide.SELL,
                        requested_quantity=int(trade.order.totalQuantity),
                        filled_quantity=int(trade.orderStatus.filled),
                        avg_fill_price=trade.orderStatus.avgFillPrice or None,
                        message=trade.orderStatus.status,
                    )

            # Check completed trades
            for trade in self._ib.trades():
                if str(trade.order.orderId) == order_id:
                    return OrderResult(
                        order_id=order_id,
                        status=self._map_order_status(trade.orderStatus.status),
                        symbol=trade.contract.symbol,
                        side=OrderSide.BUY if trade.order.action == "BUY" else OrderSide.SELL,
                        requested_quantity=int(trade.order.totalQuantity),
                        filled_quantity=int(trade.orderStatus.filled),
                        avg_fill_price=trade.orderStatus.avgFillPrice or None,
                        message=trade.orderStatus.status,
                    )

            return None

        except Exception as e:
            logger.error(f"Error getting order status for {order_id}: {e}")
            return None

    def get_positions(self) -> dict[str, int]:
        """Get all current positions."""
        if not self.is_connected():
            return {}

        try:
            positions = {}
            for pos in self._ib.positions():
                if pos.position != 0:
                    positions[pos.contract.symbol] = int(pos.position)
            return positions

        except Exception as e:
            logger.error(f"Error getting positions: {e}")
            return {}

    def wait_for_fill(self, order_id: str, timeout: int = 60) -> OrderResult | None:
        """Wait for an order to be filled.

        Args:
            order_id: Order ID to wait for
            timeout: Maximum seconds to wait

        Returns:
            Final OrderResult or None if timeout
        """
        start_time = time.time()

        while time.time() - start_time < timeout:
            result = self.get_order_status(order_id)
            if result is None:
                return None

            if result.is_filled:
                return result

            if result.status in (OrderStatus.CANCELLED, OrderStatus.REJECTED, OrderStatus.ERROR):
                return result

            self._ib.sleep(1)

        logger.warning(f"Order {order_id} did not fill within {timeout}s")
        return self.get_order_status(order_id)

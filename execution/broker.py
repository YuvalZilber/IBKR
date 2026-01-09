"""Abstract broker interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum


class OrderStatus(Enum):
    """Order status enumeration."""

    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    ERROR = "ERROR"


class OrderSide(Enum):
    """Order side enumeration."""

    BUY = "BUY"
    SELL = "SELL"


@dataclass
class OrderResult:
    """Result of an order submission or status check."""

    order_id: str
    status: OrderStatus
    symbol: str
    side: OrderSide
    requested_quantity: int
    filled_quantity: int = 0
    avg_fill_price: float | None = None
    message: str = ""

    @property
    def is_filled(self) -> bool:
        return self.status == OrderStatus.FILLED

    @property
    def is_pending(self) -> bool:
        return self.status in (OrderStatus.PENDING, OrderStatus.SUBMITTED)


class Broker(ABC):
    """Abstract broker interface for order execution."""

    @abstractmethod
    def connect(self) -> bool:
        """Connect to the broker.

        Returns:
            True if connection successful, False otherwise
        """
        pass

    @abstractmethod
    def disconnect(self) -> None:
        """Disconnect from the broker."""
        pass

    @abstractmethod
    def is_connected(self) -> bool:
        """Check if connected to the broker.

        Returns:
            True if connected, False otherwise
        """
        pass

    @abstractmethod
    def get_account_value(self) -> float | None:
        """Get total account value.

        Returns:
            Total account value or None if unavailable
        """
        pass

    @abstractmethod
    def get_buying_power(self) -> float | None:
        """Get available buying power.

        Returns:
            Buying power or None if unavailable
        """
        pass

    @abstractmethod
    def get_current_price(self, symbol: str) -> float | None:
        """Get current market price for a symbol.

        Args:
            symbol: Stock symbol

        Returns:
            Current price or None if unavailable
        """
        pass

    @abstractmethod
    def submit_limit_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: int,
        limit_price: float,
    ) -> OrderResult:
        """Submit a limit order.

        Args:
            symbol: Stock symbol
            side: BUY or SELL
            quantity: Number of shares
            limit_price: Limit price

        Returns:
            OrderResult with order ID and initial status
        """
        pass

    @abstractmethod
    def cancel_order(self, order_id: str) -> bool:
        """Cancel an order.

        Args:
            order_id: Order ID to cancel

        Returns:
            True if cancellation request successful
        """
        pass

    @abstractmethod
    def get_order_status(self, order_id: str) -> OrderResult | None:
        """Get status of an order.

        Args:
            order_id: Order ID

        Returns:
            OrderResult or None if order not found
        """
        pass

    @abstractmethod
    def get_positions(self) -> dict[str, int]:
        """Get all current positions.

        Returns:
            Dictionary of symbol -> shares
        """
        pass

    @property
    @abstractmethod
    def mode(self) -> str:
        """Get broker mode (paper or live)."""
        pass

"""Trading strategies module."""

from .registry import create_strategy, get_registered_strategies, register_strategy

# Import strategies to trigger registration
from .buy_and_hold import BuyAndHoldStrategy
from .rsi_mean_reversion import RSIMeanReversionStrategy
from .sma_crossover import SMACrossoverStrategy

__all__ = [
    "BuyAndHoldStrategy",
    "RSIMeanReversionStrategy",
    "SMACrossoverStrategy",
    "create_strategy",
    "get_registered_strategies",
    "register_strategy",
]

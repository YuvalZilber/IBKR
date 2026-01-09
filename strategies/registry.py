"""Strategy registry for dynamic strategy creation."""

import logging
from typing import Any, Callable, TypeVar

from core.strategy_base import Strategy

logger = logging.getLogger(__name__)

# Registry of strategy types
_STRATEGY_REGISTRY: dict[str, type[Strategy]] = {}

T = TypeVar("T", bound=Strategy)


def register_strategy(strategy_type: str) -> Callable[[type[T]], type[T]]:
    """Decorator to register a strategy type.

    Usage:
        @register_strategy("sma_crossover")
        class SMACrossoverStrategy(Strategy):
            ...
    """

    def decorator(cls: type[T]) -> type[T]:
        if strategy_type in _STRATEGY_REGISTRY:
            logger.warning(
                f"Overwriting existing strategy type '{strategy_type}' "
                f"with {cls.__name__}"
            )
        _STRATEGY_REGISTRY[strategy_type] = cls
        logger.debug(f"Registered strategy type '{strategy_type}' -> {cls.__name__}")
        return cls

    return decorator


def create_strategy(
    strategy_type: str,
    strategy_id: str,
    symbols: list[str],
    params: dict[str, Any] | None = None,
) -> Strategy:
    """Create a strategy instance by type.

    Args:
        strategy_type: Registered strategy type name
        strategy_id: Unique identifier for this instance
        symbols: List of symbols to trade
        params: Strategy-specific parameters

    Returns:
        Strategy instance

    Raises:
        ValueError: If strategy type is not registered
    """
    if strategy_type not in _STRATEGY_REGISTRY:
        available = list(_STRATEGY_REGISTRY.keys())
        raise ValueError(
            f"Unknown strategy type '{strategy_type}'. Available: {available}"
        )

    cls = _STRATEGY_REGISTRY[strategy_type]
    strategy = cls(strategy_id=strategy_id, symbols=symbols, params=params)

    # Validate parameters
    is_valid, error = strategy.validate_params()
    if not is_valid:
        raise ValueError(f"Invalid parameters for '{strategy_type}': {error}")

    logger.info(f"Created strategy '{strategy_id}' of type '{strategy_type}'")
    return strategy


def get_registered_strategies() -> list[str]:
    """Get list of registered strategy types."""
    return list(_STRATEGY_REGISTRY.keys())


def is_strategy_registered(strategy_type: str) -> bool:
    """Check if a strategy type is registered."""
    return strategy_type in _STRATEGY_REGISTRY

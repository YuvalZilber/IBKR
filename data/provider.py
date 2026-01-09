"""Data provider for historical and real-time market data."""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

# US Eastern timezone for market hours
US_EASTERN = ZoneInfo("America/New_York")


class DataProvider:
    """Provides historical OHLCV data using yfinance."""

    def __init__(self):
        """Initialize data provider with in-memory cache."""
        self._cache: dict[str, tuple[pd.DataFrame, datetime]] = {}
        self._cache_duration = timedelta(minutes=15)
        self._price_cache: dict[str, tuple[float, datetime]] = {}
        self._price_cache_duration = timedelta(seconds=30)  # Short cache for real-time

    def get_historical_data(
        self,
        symbol: str,
        days: int = 100,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """Get historical OHLCV data for a symbol.

        Args:
            symbol: Stock symbol (e.g., "SPY")
            days: Number of days of history to fetch
            use_cache: Whether to use cached data if available

        Returns:
            DataFrame with columns: Open, High, Low, Close, Volume
            Index is DatetimeIndex

        Raises:
            ValueError: If data cannot be fetched
        """
        cache_key = f"{symbol}_{days}"

        # Check cache
        if use_cache and cache_key in self._cache:
            data, cached_at = self._cache[cache_key]
            if datetime.now() - cached_at < self._cache_duration:
                logger.debug(f"Using cached data for {symbol}")
                return data.copy()

        # Fetch from yfinance
        try:
            ticker = yf.Ticker(symbol)
            # Fetch extra days to account for weekends/holidays
            end_date = datetime.now()
            start_date = end_date - timedelta(days=int(days * 1.5))

            data = ticker.history(start=start_date, end=end_date)

            if data.empty:
                raise ValueError(f"No data returned for {symbol}")

            # Keep only OHLCV columns
            data = data[["Open", "High", "Low", "Close", "Volume"]]

            # Trim to requested number of days
            if len(data) > days:
                data = data.tail(days)

            # Cache the data
            self._cache[cache_key] = (data.copy(), datetime.now())

            logger.debug(f"Fetched {len(data)} days of data for {symbol}")
            return data

        except Exception as e:
            logger.error(f"Failed to fetch data for {symbol}: {e}")
            raise ValueError(f"Failed to fetch data for {symbol}: {e}")

    def get_current_price(self, symbol: str, use_cache: bool = True) -> float | None:
        """Get current/real-time price for a symbol.

        Args:
            symbol: Stock symbol
            use_cache: Whether to use short-term cache

        Returns:
            Current price or None if unavailable
        """
        # Check short-term cache
        if use_cache and symbol in self._price_cache:
            price, cached_at = self._price_cache[symbol]
            if datetime.now() - cached_at < self._price_cache_duration:
                logger.debug(f"Using cached price for {symbol}: ${price:.2f}")
                return price

        try:
            ticker = yf.Ticker(symbol)

            # Try fast_info first (faster than info)
            try:
                fast_info = ticker.fast_info
                price = getattr(fast_info, 'last_price', None)
                if price is None:
                    price = getattr(fast_info, 'previous_close', None)
                if price:
                    self._price_cache[symbol] = (float(price), datetime.now())
                    logger.debug(f"Real-time price for {symbol}: ${price:.2f}")
                    return float(price)
            except Exception:
                pass

            # Fallback to info
            info = ticker.info
            price = info.get("regularMarketPrice") or info.get("currentPrice")

            if price:
                self._price_cache[symbol] = (float(price), datetime.now())
                logger.debug(f"Current price for {symbol}: ${price:.2f}")
                return float(price)

            # Fallback to latest historical close
            data = self.get_historical_data(symbol, days=5)
            if not data.empty:
                price = data["Close"].iloc[-1]
                logger.debug(f"Using latest close for {symbol}: ${price:.2f}")
                return float(price)

            return None

        except Exception as e:
            logger.warning(f"Failed to get current price for {symbol}: {e}")
            return None

    def get_multiple_prices(self, symbols: list[str]) -> dict[str, float]:
        """Get current prices for multiple symbols.

        Args:
            symbols: List of stock symbols

        Returns:
            Dictionary of symbol -> price (excludes symbols with no price)
        """
        prices = {}
        for symbol in symbols:
            price = self.get_current_price(symbol)
            if price is not None:
                prices[symbol] = price
        return prices

    def clear_cache(self) -> None:
        """Clear the data cache."""
        self._cache.clear()
        self._price_cache.clear()
        logger.debug("Data cache cleared")

    def is_market_open(self) -> bool:
        """Check if US market is currently open.

        Uses proper US Eastern timezone handling.

        Returns:
            True if market is open, False otherwise
        """
        # Get current time in US Eastern
        now_et = datetime.now(US_EASTERN)

        # Check weekend
        weekday = now_et.weekday()
        if weekday >= 5:  # Saturday or Sunday
            return False

        # Market hours: 9:30 AM - 4:00 PM Eastern
        market_open = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
        market_close = now_et.replace(hour=16, minute=0, second=0, microsecond=0)

        is_open = market_open <= now_et < market_close

        if is_open:
            logger.debug(f"Market is OPEN (ET: {now_et.strftime('%H:%M')})")
        else:
            logger.debug(f"Market is CLOSED (ET: {now_et.strftime('%H:%M')})")

        return is_open

    def get_market_status(self) -> dict:
        """Get detailed market status.

        Returns:
            Dictionary with market status information
        """
        now_et = datetime.now(US_EASTERN)
        is_open = self.is_market_open()

        market_open = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
        market_close = now_et.replace(hour=16, minute=0, second=0, microsecond=0)

        if is_open:
            time_to_close = market_close - now_et
            status = "OPEN"
        elif now_et < market_open:
            time_to_open = market_open - now_et
            status = f"CLOSED - opens in {time_to_open}"
        else:
            # After hours - calculate time to next open
            status = "CLOSED - after hours"

        return {
            "is_open": is_open,
            "status": status,
            "current_time_et": now_et.strftime("%Y-%m-%d %H:%M:%S ET"),
            "market_open": "09:30 ET",
            "market_close": "16:00 ET",
        }

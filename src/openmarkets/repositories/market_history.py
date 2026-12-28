"""Normalize crypto, forex and commodity histories for the technical scanner."""
from __future__ import annotations

from datetime import datetime, timezone

from curl_cffi.requests import Session

from openmarkets.core.runtime import ProviderRuntime
from openmarkets.core.types import Interval, Period
from openmarkets.repositories.commodities import YahooCommoditiesHistoryRepository
from openmarkets.repositories.crypto import YFinanceCryptoRepository
from openmarkets.repositories.forex import YahooForexHistoryRepository
from openmarkets.schemas.history import PriceBar, PriceHistory


class MarketHistoryReader:
    """Read Yahoo market histories and normalize them to PriceHistory."""

    _TIMEFRAMES = {
        "1mo": "P1M",
        "3mo": "P3M",
        "6mo": "P6M",
        "1y": "P1Y",
        "2y": "P2Y",
        "5y": "P5Y",
        "10y": "P10Y",
        "max": "all",
    }

    _STEPS = {
        "1d": "P1D",
        "1h": "PT1H",
    }

    def __init__(
        self,
        market: str,
        session: Session | None = None,
        *,
        runtime: ProviderRuntime | None = None,
    ):
        if market not in {"crypto", "forex", "commodities"}:
            raise ValueError(f"Unsupported market: {market}")

        self.market = market
        self.crypto = YFinanceCryptoRepository(session=session, runtime=runtime)
        self.forex = YahooForexHistoryRepository(session=session, runtime=runtime)
        self.commodities = YahooCommoditiesHistoryRepository(
            session=session, runtime=runtime
        )

    def get_history(
        self,
        ticker: str,
        period: Period = "6mo",
        interval: Interval = "1d",
        *,
        source: str | None = None,
        extended_hours: bool = False,
        adjusted: bool = False,
    ) -> PriceHistory:
        if source not in (None, "yahoo"):
            raise ValueError("Crypto, forex and commodity scanner history requires Yahoo")
        if extended_hours:
            raise ValueError("Extended-hours history is not supported for this market")
        if adjusted:
            raise ValueError(
                "The adjusted flag is not supported for this market; "
                "provider adjustment policies are applied explicitly"
            )

        if self.market == "crypto":
            return self._crypto_history(ticker, period, interval)

        timeframe = self._TIMEFRAMES.get(period)
        step = self._STEPS.get(interval)
        if timeframe is None:
            raise ValueError(f"Unsupported Yahoo market-history period: {period}")
        if step is None:
            raise ValueError(f"Unsupported Yahoo market-history interval: {interval}")

        if self.market == "forex":
            history = self.forex.get_forex_history(ticker, timeframe, step)
            symbol = history.pair
            adjustment = history.adjustment
            rows = history.data_points
        else:
            history = self.commodities.get_commodity_history(ticker, timeframe, step)
            symbol = history.symbol
            adjustment = history.adjustment
            rows = history.data_points

        points = [
            PriceBar(
                date=datetime.fromtimestamp(row.timestamp / 1000, tz=timezone.utc),
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=getattr(row, "volume", None),
                dividends=0.0,
                stock_splits=0.0,
            )
            for row in rows
        ]

        return PriceHistory(
            symbol=symbol,
            source="yahoo",
            adjustment=adjustment,
            period=period,
            interval=interval,
            extended_hours=False,
            data_points=points,
        )

    def _crypto_history(
        self, ticker: str, period: Period, interval: Interval
    ) -> PriceHistory:
        rows = self.crypto.get_crypto_history(ticker, period, interval)

        points = [
            PriceBar(
                date=row.date,
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=row.volume,
                dividends=0.0,
                stock_splits=0.0,
            )
            for row in rows
        ]

        return PriceHistory(
            symbol=ticker.strip().upper(),
            source="yahoo",
            adjustment="yahoo_split_dividend_adjusted",
            period=period,
            interval=interval,
            extended_hours=False,
            data_points=points,
        )

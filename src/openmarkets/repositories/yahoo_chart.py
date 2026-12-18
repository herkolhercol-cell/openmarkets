"""Direct Yahoo Finance chart API helpers for global market history."""

import math
from datetime import datetime, timezone

from openmarkets.core.exceptions import DataUnavailableError, ProviderContractError

_TIMEFRAMES = {
    "D7": "7d", "M1": "1mo", "P1M": "1mo", "P3M": "3mo",
    "P6M": "6mo", "P1Y": "1y", "P2Y": "2y", "P5Y": "5y",
    "P10Y": "10y", "all": "max",
}
_INTERVALS = {
    "P1D": "1d", "P1W": "1wk", "P1MO": "1mo",
    "PT1H": "1h", "PT60M": "60m", "PT30M": "30m",
    "PT15M": "15m", "PT5M": "5m", "PT1M": "1m",
}


def fetch_yahoo_chart(session, ticker: str, timeframe: str, step: str, timeout: float):
    """Fetch and normalize Yahoo chart data without silently changing providers."""
    if timeframe not in _TIMEFRAMES:
        raise ValueError(f"Unsupported Yahoo timeframe: {timeframe}")
    if step not in _INTERVALS:
        raise ValueError(f"Unsupported Yahoo interval: {step}")

    response = session.get(
        f"https://query2.finance.yahoo.com/v8/finance/chart/{ticker}",
        params={"range": _TIMEFRAMES[timeframe], "interval": _INTERVALS[step]},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()

    chart = payload.get("chart") or {}
    if chart.get("error"):
        message = chart["error"].get("description") or "Yahoo chart returned an error"
        raise DataUnavailableError(message)

    results = chart.get("result") or []
    if not results:
        raise DataUnavailableError(f"Yahoo returned no history for {ticker}")

    result = results[0]
    timestamps = result.get("timestamp") or []
    indicators = result.get("indicators") or {}
    quotes = indicators.get("quote") or []
    if not quotes:
        raise ProviderContractError(f"Yahoo response for {ticker} has no OHLC data")

    quote = quotes[0]
    fields = ("open", "high", "low", "close", "volume")
    bars = []
    for index, timestamp in enumerate(timestamps):
        row = {}
        for field in fields:
            values = quote.get(field) or []
            value = values[index] if index < len(values) else None
            if value is None:
                row[field] = None
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                row[field] = None
                continue
            row[field] = number if math.isfinite(number) else None

        if row["close"] is None:
            continue

        dt = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
        row["timestamp"] = int(timestamp) * 1000
        row["date"] = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        if row["volume"] is not None:
            row["volume"] = int(row["volume"])
        bars.append(row)

    if not bars:
        raise DataUnavailableError(f"Yahoo returned no valid candles for {ticker}")
    return bars

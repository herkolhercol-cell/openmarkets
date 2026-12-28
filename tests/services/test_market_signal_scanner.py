from datetime import datetime, timedelta, timezone

import pytest

from openmarkets.core.runtime import ProviderRuntime
from openmarkets.repositories.indicators import TechnicalIndicatorRepository
from openmarkets.schemas.history import PriceBar, PriceHistory
from openmarkets.services.technical_analysis import TechnicalAnalysisService


class FakeHistoryReader:
    def __init__(self, closes, age_days=0, range_factor=0.01):
        self.closes = closes
        self.age_days = age_days
        self.range_factor = range_factor

    def get_history(self, ticker, period, interval, *, source=None, extended_hours=False, adjusted=False):
        if interval == "1h":
            direction = 1 if self.closes[-1] >= self.closes[0] else -1
            now = datetime.now(timezone.utc)
            current_bucket = int(now.timestamp() // 14400) * 14400
            last_bar = datetime.fromtimestamp(current_bucket - 3600, timezone.utc)
            first_value = self.closes[-1] - direction * 239 * 0.5
            points = [
                PriceBar(
                    date=last_bar - timedelta(hours=239 - i),
                    open=value,
                    high=value * (1 + self.range_factor),
                    low=value * (1 - self.range_factor),
                    close=value,
                    volume=1000,
                )
                for i in range(240)
                for value in [first_value + direction * i * 0.5]
            ]
        else:
            points = [
                PriceBar(
                    date=datetime.now(timezone.utc) - timedelta(days=len(self.closes) - 1 - i + self.age_days),
                    open=value,
                    high=value * (1 + self.range_factor),
                    low=value * (1 - self.range_factor),
                    close=value,
                    volume=1000,
                )
                for i, value in enumerate(self.closes)
            ]
        return PriceHistory(
            symbol=ticker,
            source="yahoo",
            adjustment="yahoo_split_dividend_adjusted",
            period=period,
            interval=interval,
            extended_hours=extended_hours,
            data_points=points,
        )


@pytest.mark.parametrize(
    ("closes", "expected"),
    [
        ([100 + i * 2 for i in range(100)], "BUY"),
        ([300 - i * 2 for i in range(100)], "SELL"),
    ],
)
def test_scan_market_signals_detects_trend(closes, expected):
    runtime = ProviderRuntime(providers=frozenset({"yahoo"}))
    try:
        reader = FakeHistoryReader(closes)
        repository = TechnicalIndicatorRepository(runtime=runtime, history_reader=reader)
        service = TechnicalAnalysisService(repository=repository, runtime=runtime)

        result = service.scan_market_signals(["TEST"], source="yahoo")

        print("SCANNER RESULT:", result)
        signal = result["signals"][0]
        assert signal["signal"] == expected
        assert signal["ticker"] == "TEST"
        assert signal["score"] >= 3 if expected == "BUY" else signal["score"] <= -3
        assert signal["reasons"]
        assert result["scanned"] == 1
    finally:
        runtime.close()


@pytest.mark.parametrize(("age_days", "error_text"), [(8, "stale"), (-1, "future-dated")])
def test_scan_market_signals_rejects_stale_or_future_daily_candles(age_days, error_text):
    runtime = ProviderRuntime(providers=frozenset({"yahoo"}))
    try:
        reader = FakeHistoryReader([100 + i for i in range(100)], age_days=age_days)
        repository = TechnicalIndicatorRepository(runtime=runtime, history_reader=reader)
        service = TechnicalAnalysisService(repository=repository, runtime=runtime)
        result = service.scan_market_signals(["TEST"], source="yahoo")
        assert error_text in result["signals"][0]["error"]
    finally:
        runtime.close()


def test_scan_market_signals_accepts_recent_daily_candle_across_weekend():
    runtime = ProviderRuntime(providers=frozenset({"yahoo"}))
    try:
        reader = FakeHistoryReader([100 + i * 2 for i in range(100)], age_days=2)
        repository = TechnicalIndicatorRepository(runtime=runtime, history_reader=reader)
        service = TechnicalAnalysisService(repository=repository, runtime=runtime)
        result = service.scan_market_signals(["TEST"], source="yahoo")
        assert "error" not in result["signals"][0]
    finally:
        runtime.close()


def test_scan_market_signals_rejects_extreme_atr_trade_geometry():
    runtime = ProviderRuntime(providers=frozenset({"yahoo"}))
    try:
        reader = FakeHistoryReader([100 + i * 2 for i in range(100)], range_factor=1.0)
        repository = TechnicalIndicatorRepository(runtime=runtime, history_reader=reader)
        service = TechnicalAnalysisService(repository=repository, runtime=runtime)
        result = service.scan_market_signals(["TEST"], source="yahoo")
        signal = result["signals"][0]
        assert signal["signal"] == "HOLD"
        assert signal["stop_loss"] is None
        assert signal["target1"] is None
        assert signal["target2"] is None
        assert signal["risk_reward"] is None
    finally:
        runtime.close()

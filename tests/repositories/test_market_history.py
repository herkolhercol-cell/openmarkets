"""Tests for normalized multi-market history reader."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from openmarkets.repositories.market_history import MarketHistoryReader


class FakeCrypto:
    def get_crypto_history(self, ticker, period, interval):
        assert ticker == "BTC"
        assert period == "6mo"
        assert interval == "1d"
        return [
            SimpleNamespace(
                date=datetime(2026, 12, 1, tzinfo=timezone.utc),
                open=90000.0,
                high=92000.0,
                low=89000.0,
                close=91000.0,
                volume=1200,
            )
        ]


class FakeForex:
    def get_forex_history(self, pair, timeframe, step):
        assert pair == "EURUSD"
        assert timeframe == "P6M"
        assert step == "P1D"
        return SimpleNamespace(
            pair="EURUSD",
            adjustment="yahoo_native",
            data_points=[
                SimpleNamespace(
                    timestamp=1796083200000,
                    open=1.08,
                    high=1.09,
                    low=1.07,
                    close=1.085,
                )
            ],
        )


class FakeCommodities:
    def get_commodity_history(self, symbol, timeframe, step):
        assert symbol == "GOLD"
        assert timeframe == "P6M"
        assert step == "P1D"
        return SimpleNamespace(
            symbol="GOLD",
            adjustment="yahoo_native",
            data_points=[
                SimpleNamespace(
                    timestamp=1796083200000,
                    open=4200.0,
                    high=4250.0,
                    low=4180.0,
                    close=4230.0,
                    volume=1500,
                )
            ],
        )


@pytest.fixture
def reader_factory(monkeypatch):
    from openmarkets.repositories import market_history

    monkeypatch.setattr(
        market_history, "YFinanceCryptoRepository",
        lambda **kwargs: FakeCrypto(),
    )
    monkeypatch.setattr(
        market_history, "YahooForexHistoryRepository",
        lambda **kwargs: FakeForex(),
    )
    monkeypatch.setattr(
        market_history, "YahooCommoditiesHistoryRepository",
        lambda **kwargs: FakeCommodities(),
    )

    return MarketHistoryReader


def test_crypto_history_is_normalized(reader_factory):
    history = reader_factory("crypto").get_history("BTC")

    assert history.symbol == "BTC"
    assert history.source == "yahoo"
    assert history.adjustment == "yahoo_split_dividend_adjusted"
    assert history.data_points[0].close == 91000.0
    assert history.data_points[0].volume == 1200
    assert history.data_points[0].dividends == 0.0
    assert history.data_points[0].stock_splits == 0.0


def test_forex_history_is_normalized(reader_factory):
    history = reader_factory("forex").get_history("EURUSD")

    assert history.symbol == "EURUSD"
    assert history.adjustment == "yahoo_native"
    assert history.data_points[0].close == 1.085
    assert history.data_points[0].date.tzinfo == timezone.utc


def test_commodity_history_is_normalized(reader_factory):
    history = reader_factory("commodities").get_history("GOLD")

    assert history.symbol == "GOLD"
    assert history.adjustment == "yahoo_native"
    assert history.data_points[0].close == 4230.0
    assert history.data_points[0].volume == 1500


def test_unsupported_market_is_rejected():
    with pytest.raises(ValueError, match="Unsupported market"):
        MarketHistoryReader("iran_stocks")


def test_non_yahoo_source_is_rejected(reader_factory):
    reader = reader_factory("forex")

    with pytest.raises(ValueError, match="requires Yahoo"):
        reader.get_history("EURUSD", source="wsj")


def test_unsupported_interval_is_rejected(reader_factory):
    reader = reader_factory("forex")

    with pytest.raises(ValueError, match="Unsupported Yahoo market-history interval"):
        reader.get_history("EURUSD", interval="5m")

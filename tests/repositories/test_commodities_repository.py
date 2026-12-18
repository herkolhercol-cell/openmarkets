"""Unit tests for WSJCommoditiesRepository."""

from unittest.mock import Mock, patch

from openmarkets.repositories.commodities import WSJCommoditiesRepository


def test_get_commodity_history():
    repo = WSJCommoditiesRepository()
    mock_raw = {
        "TimeInfo": {"Ticks": [1616457600000, 1616544000000]},
        "Series": [
            {
                "DataPoints": [
                    [60.0, 62.0, 59.5, 61.5],
                    [61.5, 63.0, 61.0, 62.8],
                ]
            }
        ],
    }

    with patch("openmarkets.repositories.commodities.fetch_wsj_timeseries", return_value=mock_raw):
        history = repo.get_commodity_history("CRUDE_OIL")
        assert history.symbol == "CRUDE_OIL"
        assert history.name == "Crude Oil (WTI)"
        assert len(history.data_points) == 2
        assert history.data_points[0].open == 60.0
        assert history.data_points[0].close == 61.5
        assert history.data_points[1].close == 62.8


def test_get_commodity_quote():
    repo = WSJCommoditiesRepository()
    mock_raw = {
        "TimeInfo": {"Ticks": [1616457600000]},
        "Series": [{"DataPoints": [[2000.0, 2020.0, 1995.0, 2015.5]]}],
    }

    with patch("openmarkets.repositories.commodities.fetch_wsj_timeseries", return_value=mock_raw):
        quote = repo.get_commodity_quote("GOLD")
        assert quote.symbol == "GOLD"
        assert quote.price == 2015.5
        assert quote.unit == "USD/troy oz"


def test_get_energy_quotes():
    repo = WSJCommoditiesRepository()
    mock_raw = {
        "TimeInfo": {"Ticks": [1616457600000]},
        "Series": [{"DataPoints": [[50.0, 52.0, 49.0, 51.0]]}],
    }

    with patch("openmarkets.repositories.commodities.fetch_wsj_timeseries", return_value=mock_raw):
        quotes = repo.get_energy_quotes()
        assert len(quotes) == 5
        assert quotes[0].symbol == "CRUDE_OIL"


def test_get_commodity_history_empty():
    repo = WSJCommoditiesRepository()
    with patch(
        "openmarkets.repositories.commodities.fetch_wsj_timeseries",
        return_value={"TimeInfo": {"Ticks": []}, "Series": []},
    ):
        history = repo.get_commodity_history("WHEAT")
        assert history.data_points == []


def test_get_livestock_quotes():
    repo = WSJCommoditiesRepository()
    mock_raw = {
        "TimeInfo": {"Ticks": [1616457600000]},
        "Series": [{"DataPoints": [[200.0, 205.0, 198.0, 202.5]]}],
    }
    with patch("openmarkets.repositories.commodities.fetch_wsj_timeseries", return_value=mock_raw):
        quotes = repo.get_livestock_quotes()
        assert len(quotes) == 3
        assert quotes[0].symbol == "LIVE_CATTLE"


def test_get_softs_quotes():
    repo = WSJCommoditiesRepository()
    mock_raw = {
        "TimeInfo": {"Ticks": [1616457600000]},
        "Series": [{"DataPoints": [[100.0, 105.0, 98.0, 102.5]]}],
    }
    with patch("openmarkets.repositories.commodities.fetch_wsj_timeseries", return_value=mock_raw):
        quotes = repo.get_softs_quotes()
        assert len(quotes) == 4
        assert any(q.symbol == "COCOA" for q in quotes)
        assert any(q.symbol == "COTTON" for q in quotes)


def test_get_fertilizer_index():
    from openmarkets.repositories.greenmarkets import GreenMarketsRepository

    mock_data = [{"data": [[1616457600000, 750.25], [1617062400000, 755.50]]}]
    mock_resp = Mock()
    repo = GreenMarketsRepository(session=mock_resp)
    mock_resp.get.return_value.status_code = 200
    mock_resp.get.return_value.json.return_value = mock_data

    series = repo.get_fertilizer_index()
    assert series.latest_price == 755.50
    assert len(series.data_points) == 2
    assert series.data_points[0].price_index == 750.25


def test_yahoo_commodity_history_maps_symbol_and_preserves_candles():
    from openmarkets.repositories.commodities import YahooCommoditiesHistoryRepository

    repo = YahooCommoditiesHistoryRepository()
    bars = [{
        "timestamp": 1797022800000,
        "date": "2026-12-11T21:00:00+00:00",
        "open": 3740.0,
        "high": 3750.0,
        "low": 3730.0,
        "close": 3745.0,
        "volume": 1200,
    }]
    with patch("openmarkets.repositories.yahoo_chart.fetch_yahoo_chart", return_value=bars) as fetch:
        history = repo.get_commodity_history("gold", timeframe="D7", step="PT5M")

    fetch.assert_called_once_with(repo.session, "GC=F", "D7", "PT5M", 10.0)
    assert history.source == "yahoo"
    assert history.adjustment == "yahoo_native"
    assert history.symbol == "GOLD"
    assert history.data_points[0].close == 3745.0
    assert history.data_points[0].volume == 1200


def test_yahoo_commodity_history_rejects_unmapped_symbol():
    import pytest

    from openmarkets.repositories.commodities import YahooCommoditiesHistoryRepository

    repo = YahooCommoditiesHistoryRepository()
    with patch("openmarkets.repositories.yahoo_chart.fetch_yahoo_chart") as fetch:
        with pytest.raises(ValueError, match="No verified Yahoo symbol mapping"):
            repo.get_commodity_history("NATURAL_GAS")
    fetch.assert_not_called()


def test_yahoo_commodity_quote_uses_latest_candle():
    from openmarkets.repositories.commodities import YahooCommoditiesHistoryRepository

    repo = YahooCommoditiesHistoryRepository()
    bars = [{"timestamp": 1797022800000, "date": "2026-12-11T21:00:00+00:00", "open": 3740.0, "high": 3750.0, "low": 3730.0, "close": 3745.0, "volume": 1200}]
    with patch("openmarkets.repositories.yahoo_chart.fetch_yahoo_chart", return_value=bars) as fetch:
        quote = repo.get_commodity_quote("gold")
    fetch.assert_called_once_with(repo.session, "GC=F", "D7", "PT1M", 10.0)
    assert quote.source == "yahoo"
    assert quote.adjustment == "yahoo_native"
    assert quote.price == 3745.0
    assert quote.timestamp == 1797022800000

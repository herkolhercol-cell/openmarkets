"""Unit tests for ForexService."""

from unittest.mock import Mock

from openmarkets.schemas.forex import ForexHistory, ForexQuote
from openmarkets.services.forex import ForexService


def test_forex_service_get_quote():
    mock_repo = Mock()
    mock_quote = ForexQuote(
        pair="EURUSD",
        name="EUR/USD",
        rate=1.182,
        date="2026-08-08",
        timestamp=1616457600000,
        base_currency="EUR",
        quote_currency="USD",
    )
    mock_repo.get_forex_quote.return_value = mock_quote

    svc = ForexService(repository=mock_repo)
    result = svc.get_forex_quote("EURUSD")
    assert result == mock_quote
    mock_repo.get_forex_quote.assert_called_once_with(pair="EURUSD")


def test_forex_service_get_history():
    mock_repo = Mock()
    mock_history = ForexHistory(
        pair="USDJPY",
        name="USD/JPY",
        data_points=[],
    )
    mock_repo.get_forex_history.return_value = mock_history

    svc = ForexService(repository=mock_repo)
    result = svc.get_forex_history("USDJPY", timeframe="P1M", step="P1D")
    assert result == mock_history
    mock_repo.get_forex_history.assert_called_once_with(
        pair="USDJPY",
        timeframe="P1M",
        step="P1D",
    )


def test_forex_service_get_major_currencies():
    mock_repo = Mock()
    mock_repo.get_major_currencies.return_value = []

    svc = ForexService(repository=mock_repo)
    result = svc.get_major_currencies()
    assert result == []
    mock_repo.get_major_currencies.assert_called_once_with()


def test_forex_service_get_dollar_index_dxy():
    mock_repo = Mock()
    mock_quote = ForexQuote(
        pair="DXY",
        name="US Dollar Index (DXY)",
        rate=99.50,
        date="2026-08-08",
        timestamp=1616457600000,
        base_currency="DXY",
        quote_currency="USD",
    )
    mock_repo.get_dollar_index_dxy.return_value = mock_quote

    svc = ForexService(repository=mock_repo)
    result = svc.get_dollar_index_dxy()
    assert result == mock_quote
    mock_repo.get_dollar_index_dxy.assert_called_once_with()


def test_forex_service_routes_yahoo_history_to_yahoo_repository():
    from openmarkets.core.runtime import ProviderRuntime

    wsj_repo = Mock()
    yahoo_repo = Mock()
    expected = ForexHistory(pair="EURUSD", name="EUR/USD", data_points=[])
    yahoo_repo.get_forex_history.return_value = expected
    runtime = ProviderRuntime(session=Mock(), providers=frozenset({"yahoo"}))
    try:
        service = ForexService(repository=wsj_repo, yahoo_history_repository=yahoo_repo, runtime=runtime)
        result = service.get_forex_history("EURUSD")
        assert result == expected
        yahoo_repo.get_forex_history.assert_called_once_with(pair="EURUSD", timeframe="P1Y", step="P1D")
        wsj_repo.get_forex_history.assert_not_called()
    finally:
        runtime.close()


def test_forex_service_caches_repeated_quote_requests():
    mock_repo = Mock()
    mock_quote = ForexQuote(
        pair="EURUSD",
        name="EUR/USD",
        rate=1.182,
        date="2026-08-08",
        timestamp=1616457600000,
        base_currency="EUR",
        quote_currency="USD",
    )
    mock_repo.get_forex_quote.return_value = mock_quote

    svc = ForexService(repository=mock_repo)

    first_result = svc.get_forex_quote("EURUSD")
    second_result = svc.get_forex_quote("EURUSD")

    assert first_result == mock_quote
    assert second_result == mock_quote
    mock_repo.get_forex_quote.assert_called_once_with(pair="EURUSD")


def test_forex_service_cache_separates_different_quote_pairs():
    mock_repo = Mock()
    eur_quote = ForexQuote(
        pair="EURUSD",
        name="EUR/USD",
        rate=1.182,
        date="2026-08-08",
        timestamp=1616457600000,
        base_currency="EUR",
        quote_currency="USD",
    )
    gbp_quote = ForexQuote(
        pair="GBPUSD",
        name="GBP/USD",
        rate=1.35,
        date="2026-08-08",
        timestamp=1616457600000,
        base_currency="GBP",
        quote_currency="USD",
    )
    mock_repo.get_forex_quote.side_effect = [eur_quote, gbp_quote]

    svc = ForexService(repository=mock_repo)

    eur_result = svc.get_forex_quote("EURUSD")
    gbp_result = svc.get_forex_quote("GBPUSD")

    assert eur_result == eur_quote
    assert gbp_result == gbp_quote
    assert mock_repo.get_forex_quote.call_count == 2

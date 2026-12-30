from unittest.mock import Mock

import pytest

from openmarkets.core.exceptions import DataUnavailableError, ProviderContractError
from openmarkets.repositories.yahoo_chart import fetch_yahoo_chart


def make_session(payload):
    response = Mock()
    response.json.return_value = payload
    session = Mock()
    session.get.return_value = response
    return session, response


def test_fetch_yahoo_chart_normalizes_candles_and_request():
    session, response = make_session({
        "chart": {
            "result": [{
                "timestamp": [1797000000],
                "indicators": {
                    "quote": [{
                        "open": [100], "high": [110], "low": [90],
                        "close": [105], "volume": [12.9],
                    }]
                },
            }],
            "error": None,
        }
    })
    bars = fetch_yahoo_chart(session, "EURUSD=X", "D7", "PT5M", 8.0)
    assert bars == [{
        "open": 100.0, "high": 110.0, "low": 90.0,
        "close": 105.0, "volume": 12,
        "timestamp": 1797000000000,
        "date": "2026-12-11T14:40:00Z",
    }]
    response.raise_for_status.assert_called_once()
    session.get.assert_called_once()
    assert session.get.call_args.kwargs["timeout"] == 8.0
    assert session.get.call_args.kwargs["params"] == {"range": "7d", "interval": "5m"}


@pytest.mark.parametrize("timeframe,step", [("BAD", "P1D"), ("D7", "BAD")])
def test_fetch_yahoo_chart_rejects_unsupported_period(timeframe, step):
    with pytest.raises(ValueError):
        fetch_yahoo_chart(Mock(), "AAPL", timeframe, step, 5.0)


def test_fetch_yahoo_chart_raises_yahoo_error():
    session, _ = make_session({"chart": {"error": {"description": "Invalid symbol"}}})
    with pytest.raises(DataUnavailableError, match="Invalid symbol"):
        fetch_yahoo_chart(session, "INVALID", "D7", "P1D", 5.0)


def test_fetch_yahoo_chart_rejects_empty_result():
    session, _ = make_session({"chart": {"result": []}})
    with pytest.raises(DataUnavailableError, match="no history"):
        fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)


def test_fetch_yahoo_chart_rejects_missing_ohlc():
    session, _ = make_session({"chart": {"result": [{"timestamp": [1], "indicators": {}}]}})
    with pytest.raises(ProviderContractError, match="no OHLC"):
        fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)


def test_fetch_yahoo_chart_skips_invalid_closes_and_preserves_missing_fields():
    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": [1797000000, 1797000300, 1797000600],
                "indicators": {
                    "quote": [{
                        "open": [1, 2, 3],
                        "high": [2, 3, 4],
                        "low": [0, 1, 2],
                        "close": [None, float("nan"), 3],
                        "volume": [None, 4, float("inf")],
                    }]
                },
            }]
        }
    })
    bars = fetch_yahoo_chart(session, "BTC-USD", "D7", "PT5M", 5.0)
    assert len(bars) == 1
    assert bars[0]["close"] == 3.0
    assert bars[0]["volume"] is None


def test_fetch_yahoo_chart_rejects_all_invalid_candles():
    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": [1797000000],
                "indicators": {"quote": [{"close": [None]}]},
            }]
        }
    })
    with pytest.raises(DataUnavailableError, match="no valid candles"):
        fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)


@pytest.mark.parametrize(
    "timestamps",
    [
        [1797000000, 1797000000],
        [1797000300, 1797000000],
        [float("nan")],
        [True],
        ["1797000000"],
    ],
)
def test_fetch_yahoo_chart_rejects_invalid_timestamp_sequences(timestamps):
    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": timestamps,
                "indicators": {"quote": [{"close": [100] * len(timestamps)}]},
            }]
        }
    })
    with pytest.raises(ProviderContractError):
        fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)


def test_fetch_yahoo_chart_rejects_future_timestamp():
    import time

    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": [int(time.time()) + 3600],
                "indicators": {"quote": [{"close": [100]}]},
            }]
        }
    })
    with pytest.raises(ProviderContractError, match="future timestamp"):
        fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)


def test_fetch_yahoo_chart_skips_incoherent_ohlc_and_negative_volume():
    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": [1797000000, 1797000300, 1797000600],
                "indicators": {
                    "quote": [{
                        "open": [100, 100, 100],
                        "high": [110, 90, 110],
                        "low": [90, 95, 90],
                        "close": [105, 100, 105],
                        "volume": [10, 10, -1],
                    }]
                },
            }]
        }
    })
    bars = fetch_yahoo_chart(session, "AAPL", "D7", "PT5M", 5.0)
    assert len(bars) == 1
    assert bars[0]["close"] == 105.0


def test_fetch_yahoo_chart_accepts_coherent_negative_prices():
    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": [1797000000],
                "indicators": {
                    "quote": [{
                        "open": [-10],
                        "high": [-5],
                        "low": [-12],
                        "close": [-7],
                        "volume": [10],
                    }]
                },
            }]
        }
    })
    bars = fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)
    assert bars[0]["close"] == -7.0


def test_fetch_yahoo_chart_rejects_out_of_range_timestamp():
    session, _ = make_session({
        "chart": {
            "result": [{
                "timestamp": [10**30],
                "indicators": {
                    "quote": [{"close": [100]}],
                },
            }]
        }
    })

    with pytest.raises(ProviderContractError, match="invalid timestamp"):
        fetch_yahoo_chart(session, "AAPL", "D7", "P1D", 5.0)

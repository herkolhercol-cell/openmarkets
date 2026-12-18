import math

import pytest

from openmarkets.core.exceptions import DataUnavailableError, ProviderContractError
from openmarkets.repositories.iran_market import _decode_snapshot


def observation(**overrides):
    row = {
        "last": True,
        "dEven": 20261214,
        "hEven": 190351,
        "xDrNivJIdx004": 10096459.6,
        "xVarIdxJRfV": -0.2738,
    }
    row.update(overrides)
    return row


def test_decode_latest_tsetmc_snapshot():
    result = _decode_snapshot({"indexB1": [observation()]})

    assert result.provider == "TSETMC"
    assert result.value == 10096459.6
    assert result.change_percent == -0.2738
    assert result.date == "2026-12-14"
    assert result.time == "19:03:51"


def test_decode_ignores_non_final_observations():
    result = _decode_snapshot({
        "indexB1": [
            observation(last=False, xDrNivJIdx004=1),
            observation(),
        ]
    })

    assert result.value == 10096459.6


def test_missing_final_observation_raises():
    with pytest.raises(DataUnavailableError):
        _decode_snapshot({"indexB1": [observation(last=False)]})


def test_multiple_final_observations_raise():
    with pytest.raises(ProviderContractError):
        _decode_snapshot({"indexB1": [observation(), observation()]})


@pytest.mark.parametrize("payload", [None, {}, {"indexB1": None}, {"indexB1": {}}])
def test_invalid_response_shape_raises(payload):
    with pytest.raises(ProviderContractError):
        _decode_snapshot(payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"xDrNivJIdx004": 0},
        {"xDrNivJIdx004": math.nan},
        {"xDrNivJIdx004": math.inf},
        {"xVarIdxJRfV": math.nan},
        {"xVarIdxJRfV": math.inf},
        {"dEven": "invalid"},
        {"hEven": "invalid"},
        {"xDrNivJIdx004": None},
    ],
)
def test_malformed_final_observation_raises(overrides):
    with pytest.raises(ProviderContractError):
        _decode_snapshot({"indexB1": [observation(**overrides)]})
# BrsApi integration tests


# BrsApi integration tests
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import openmarkets.repositories.iran_market as iran_market
from openmarkets.core.exceptions import ProviderContractError


def test_jalali_date_conversion():
    assert iran_market._jalali_date_to_gregorian(1403, 12, 18) == "2025-03-08"
    assert iran_market._jalali_date_to_gregorian(1405, 9, 25) == "2026-12-16"


@pytest.mark.parametrize(
    "year, month, day",
    [
        (1405, 13, 1),
        (1405, 0, 1),
        (1405, 1, 0),
        (1404, 12, 30),
    ],
)
def test_jalali_date_conversion_rejects_invalid_dates(year, month, day):
    with pytest.raises(ValueError):
        iran_market._jalali_date_to_gregorian(year, month, day)


def test_decode_brsapi_snapshot():
    payload = {
        "date": "1405-09-25",
        "time": "18:28:26",
        "index": 10378505.3,
        "index_change": 186679.1,
    }

    result = iran_market._decode_brsapi_snapshot(payload)

    assert result.provider == "BrsApi"
    assert result.value == 10378505.3
    assert result.date == "2026-12-16"
    assert result.time == "18:28:26"
    assert result.change_percent == pytest.approx(
        186679.1 / (10378505.3 - 186679.1) * 100
    )


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {},
        {"date": "invalid", "time": "18:00:00", "index": 100, "index_change": 1},
        {"date": "1405-09-25", "time": "18:00:00", "index": 0, "index_change": 1},
        {"date": "1405-09-25", "time": "18:00:00", "index": 100, "index_change": 100},
    ],
)
def test_decode_brsapi_rejects_invalid_payloads(payload):
    with pytest.raises(ProviderContractError):
        iran_market._decode_brsapi_snapshot(payload)


def test_repository_uses_brsapi_when_api_key_is_configured(monkeypatch):
    settings = SimpleNamespace(
        brsapi_api_key="test-secret",
        tsetmc_index_url="https://example.test/tsetmc",
    )
    monkeypatch.setattr(iran_market, "get_settings", lambda: settings)

    session = Mock()
    session.get.return_value.json.return_value = {
        "date": "1405-09-25",
        "time": "18:28:26",
        "index": 10378505.3,
        "index_change": 186679.1,
    }

    result = iran_market.IranMarketRepository(session=session).get_snapshot()

    assert result.provider == "BrsApi"
    session.get.assert_called_once_with(
        iran_market.BRSAPI_INDEX_URL,
        params={"key": "test-secret", "type": 1},
        headers=iran_market.BRSAPI_HEADERS,
        timeout=15.0,
    )


def test_repository_falls_back_to_tsetmc_without_brsapi_key(monkeypatch):
    settings = SimpleNamespace(
        brsapi_api_key="",
        tsetmc_index_url="https://example.test/tsetmc",
    )
    monkeypatch.setattr(iran_market, "get_settings", lambda: settings)

    expected = object()
    monkeypatch.setattr(iran_market, "_decode_snapshot", lambda payload: expected)

    session = Mock()
    session.get.return_value.json.return_value = {"indexB1": []}

    result = iran_market.IranMarketRepository(session=session).get_snapshot()

    assert result is expected
    session.get.assert_called_once_with(
        settings.tsetmc_index_url,
        timeout=15.0,
    )


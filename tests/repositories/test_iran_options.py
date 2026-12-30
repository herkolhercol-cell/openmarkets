from unittest.mock import Mock

import pytest
from curl_cffi.requests.exceptions import Timeout

from openmarkets.core.exceptions import (
    ProviderContractError,
    ProviderUnavailableError,
)
from openmarkets.repositories.iran_options import (
    IranOptionsRepository,
    _decode_flow,
)


def option_row(**overrides):
    row = {
        "uaInsCode": "1001",
        "lval30_UA": "خودرو",
        "endDate": "14051229",
        "strikePrice": 3000,
        "contractSize": 1000,
        "remainedDay": 10,
    }
    for suffix, code, symbol, name in (
        ("C", "2001", "ضخودروC", "اختیار خرید خودرو"),
        ("P", "2002", "ضخودروP", "اختیار فروش خودرو"),
    ):
        row.update({
            f"insCode_{suffix}": code,
            f"lVal18AFC_{suffix}": symbol,
            f"lVal30_{suffix}": name,
            f"pDrCotVal_{suffix}": 120,
            f"pClosing_{suffix}": 118,
            f"priceYesterday_{suffix}": 115,
            f"qTotTran5J_{suffix}": 20,
            f"zTotTran_{suffix}": 5,
            f"qTotCap_{suffix}": 2400,
            f"marketSameRiskOP_{suffix}": 30,
            f"pMeDem_{suffix}": 119,
            f"qTitMeDem_{suffix}": 10,
            f"pMeOf_{suffix}": 121,
            f"qTitMeOf_{suffix}": 12,
        })
    row.update(overrides)
    return row


def test_decode_both_sides_of_contract():
    contracts = _decode_flow(
        {"instrumentOptMarketWatch": [option_row()]}, 1
    )

    assert [item.side for item in contracts] == ["CALL", "PUT"]
    assert contracts[0].symbol == "ضخودروC"
    assert contracts[1].symbol == "ضخودروP"
    assert contracts[0].strike == 3000
    assert contracts[0].bid == 119
    assert contracts[0].ask == 121


def test_decode_keeps_available_side_when_other_side_is_missing():
    row = option_row(insCode_P=None)
    contracts = _decode_flow(
        {"instrumentOptMarketWatch": [row]}, 2
    )

    assert len(contracts) == 1
    assert contracts[0].side == "CALL"


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"instrumentOptMarketWatch": None},
        {"instrumentOptMarketWatch": [{}]},
    ],
)
def test_invalid_payload_or_row_raises(payload):
    with pytest.raises(ProviderContractError):
        _decode_flow(payload, 1)


def test_non_integer_contract_fields_are_rejected():
    with pytest.raises(ProviderContractError):
        _decode_flow(
            {"instrumentOptMarketWatch": [option_row(contractSize=1000.5)]},
            1,
        )


def test_repository_reads_both_flows_and_filters():
    session = Mock()
    session.get.side_effect = [
        Mock(json=Mock(return_value={
            "instrumentOptMarketWatch": [option_row()]
        })),
        Mock(json=Mock(return_value={
            "instrumentOptMarketWatch": [
                option_row(
                    uaInsCode="1002",
                    lval30_UA="فملی",
                    endDate="14060115",
                )
            ]
        })),
    ]

    result = IranOptionsRepository(session=session).get_option_market(
        underlying="خودرو",
        expiration="1405-12-29",
    )

    assert result.total_contracts == 2
    assert result.calls_count == 1
    assert result.puts_count == 1
    assert result.flows == [1, 2]
    assert all(item.underlying_symbol == "خودرو" for item in result.contracts)
    assert all(item.expiration == "14051229" for item in result.contracts)
    assert session.get.call_count == 2


@pytest.mark.parametrize("timeout_flow", [1, 2])
def test_repository_timeout_fails_without_partial_snapshot(timeout_flow):
    session = Mock()
    success_response = Mock(
        json=Mock(return_value={
            "instrumentOptMarketWatch": [option_row()]
        })
    )

    if timeout_flow == 1:
        session.get.side_effect = [
            Timeout("Connection timed out"),
        ]
    else:
        session.get.side_effect = [
            success_response,
            Timeout("Connection timed out"),
        ]

    with pytest.raises(
        ProviderUnavailableError,
        match="upstream request failed",
    ):
        IranOptionsRepository(session=session).get_option_market()

    assert session.get.call_count == timeout_flow

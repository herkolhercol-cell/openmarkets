from unittest.mock import Mock

import pytest

from openmarkets.core.exceptions import (
    DataUnavailableError,
    ProviderContractError,
)
from openmarkets.repositories.agah_options import (
    _REQUIRED_COLUMNS,
    AGAH_OPTIONS_BASE_URL,
    AGAH_OPTIONS_HEADERS,
    AgahOptionsRepository,
    _decode_contract,
    _decode_metadata,
    _decode_rows,
)

COLUMNS = sorted(_REQUIRED_COLUMNS)


def option_row(**overrides):
    row = {
        "OptionIsin": "IRO1TEST0001",
        "Name": "ضدوایکس1000",
        "CompanyName": "نماد پایه",
        "OptionTypeText": "اختیار خرید",
        "LastPrice": 1250,
        "LastPriceChangePercent": 2.5,
        "TransactionValue": 2500000,
        "TradedQuantity": 2000,
        "InstrumentLastPrice": 42000,
        "InstrumentLastPriceChangePercent": 1.2,
        "ContractSize": 1000,
        "EndDate": "2027-01-13T00:00:00",
        "DayDiff": 13,
        "StrikePrice": 44000,
        "OpenPosition": 150,
        "OptionStatusSingleEnglishText": "ITM",
        "Symbol": "خودرو",
    }
    row.update(overrides)
    return row


def metadata_payload(columns=None):
    return {
        "isSuccess": True,
        "statusCode": 200,
        "data": list(columns or COLUMNS),
    }


def data_payload(rows, columns=None):
    columns = list(columns or COLUMNS)
    return {
        "isSuccess": True,
        "statusCode": 200,
        "data": [
            [row.get(column) for column in columns]
            for row in rows
        ],
    }


def repository_with_rows(rows):
    session = Mock()
    session.get.side_effect = [
        Mock(json=Mock(return_value=metadata_payload())),
        Mock(json=Mock(return_value=data_payload(rows))),
    ]
    return AgahOptionsRepository(session=session)


def test_decode_metadata_accepts_required_columns():
    assert set(_decode_metadata(metadata_payload())) == _REQUIRED_COLUMNS


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"isSuccess": False, "statusCode": 200, "data": COLUMNS},
        {"isSuccess": True, "statusCode": 500, "data": COLUMNS},
        {"isSuccess": True, "statusCode": 200, "data": None},
    ],
)
def test_decode_metadata_rejects_invalid_payload(payload):
    with pytest.raises(ProviderContractError):
        _decode_metadata(payload)


def test_decode_metadata_rejects_missing_columns():
    columns = [column for column in COLUMNS if column != "StrikePrice"]

    with pytest.raises(ProviderContractError, match="missing columns"):
        _decode_metadata(metadata_payload(columns))


def test_decode_metadata_rejects_duplicate_columns():
    columns = COLUMNS + [COLUMNS[0]]

    with pytest.raises(ProviderContractError, match="duplicate"):
        _decode_metadata(metadata_payload(columns))


def test_decode_metadata_rejects_invalid_column_names():
    with pytest.raises(ProviderContractError, match="invalid column"):
        _decode_metadata(metadata_payload(COLUMNS + [None]))


@pytest.mark.parametrize(
    ("option_type", "expected_side"),
    [
        ("اختیار خرید", "CALL"),
        ("اختیار فروش", "PUT"),
    ],
)
def test_decode_contract_maps_option_side(option_type, expected_side):
    contract = _decode_contract(
        option_row(OptionTypeText=option_type)
    )

    assert contract.side == expected_side
    assert contract.option_code == "IRO1TEST0001"
    assert contract.symbol == "ضدوایکس1000"
    assert contract.underlying_symbol == "خودرو"
    assert contract.underlying_name == "نماد پایه"
    assert contract.strike == 44000
    assert contract.contract_size == 1000
    assert contract.expiration == "2027-01-13"
    assert contract.remaining_days == 13
    assert contract.last_price == 1250
    assert contract.volume == 2000
    assert contract.traded_value == 2500000
    assert contract.open_interest_reported == 150


def test_decode_contract_does_not_assume_moneyness_semantics():
    contract = _decode_contract(
        option_row(OptionStatusSingleEnglishText="ITM")
    )

    assert contract.moneyness is None


def test_decode_contract_allows_missing_company_name():
    contract = _decode_contract(option_row(CompanyName=None))

    assert contract.underlying_name is None
    assert contract.underlying_symbol == "خودرو"


@pytest.mark.parametrize(
    "overrides",
    [
        {"OptionTypeText": "UNKNOWN"},
        {"OptionIsin": None},
        {"Name": ""},
        {"Symbol": None},
        {"EndDate": "not-a-date"},
        {"StrikePrice": 0},
        {"ContractSize": 0},
        {"DayDiff": None},
        {"ContractSize": 1000.5},
    ],
)
def test_decode_contract_rejects_invalid_contract(overrides):
    with pytest.raises(ProviderContractError):
        _decode_contract(option_row(**overrides))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("LastPrice", "invalid"),
        ("TradedQuantity", 1.5),
        ("TransactionValue", float("inf")),
        ("OpenPosition", "invalid"),
    ],
)
def test_decode_contract_rejects_invalid_optional_numeric_values(field, value):
    with pytest.raises(ProviderContractError):
        _decode_contract(option_row(**{field: value}))


def test_decode_contract_rejects_numeric_overflow():
    with pytest.raises(ProviderContractError, match="invalid numeric"):
        _decode_contract(
            option_row(LastPrice=10**10000)
        )


def test_decode_contract_preserves_large_integer_precision():
    large_quantity = 10**30 + 123

    contract = _decode_contract(
        option_row(TradedQuantity=large_quantity)
    )

    assert contract.volume == large_quantity


def test_decode_rows_converts_call_and_put():
    rows = [
        option_row(),
        option_row(
            OptionIsin="IRO1TEST0002",
            Name="ضخودرو1000",
            OptionTypeText="اختیار فروش",
            StrikePrice=40000,
        ),
    ]

    contracts = _decode_rows(data_payload(rows), COLUMNS)

    assert len(contracts) == 2
    assert [item.side for item in contracts] == ["CALL", "PUT"]


def test_decode_rows_skips_incomplete_non_contract_rows():
    rows = [
        option_row(),
        option_row(StrikePrice=None, ContractSize=None),
        option_row(
            OptionIsin=None,
            Name=None,
            StrikePrice=None,
            ContractSize=None,
        ),
    ]

    contracts = _decode_rows(data_payload(rows), COLUMNS)

    assert len(contracts) == 1
    assert contracts[0].option_code == "IRO1TEST0001"


@pytest.mark.parametrize(
    "overrides",
    [
        {"StrikePrice": None, "ContractSize": 1000},
        {"StrikePrice": 44000, "ContractSize": None},
    ],
)
def test_decode_rows_rejects_partially_missing_contract_terms(overrides):
    payload = data_payload([option_row(**overrides)])

    with pytest.raises(
        ProviderContractError,
        match="incomplete contract terms",
    ):
        _decode_rows(payload, COLUMNS)


def test_decode_rows_keeps_contract_without_company_name():
    contracts = _decode_rows(
        data_payload([option_row(CompanyName=None)]),
        COLUMNS,
    )

    assert len(contracts) == 1
    assert contracts[0].underlying_name is None


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"isSuccess": False, "statusCode": 200, "data": []},
        {"isSuccess": True, "statusCode": 500, "data": []},
        {"isSuccess": True, "statusCode": 200, "data": None},
    ],
)
def test_decode_rows_rejects_invalid_payload(payload):
    with pytest.raises(ProviderContractError):
        _decode_rows(payload, COLUMNS)


def test_decode_rows_rejects_invalid_row_length():
    payload = {
        "isSuccess": True,
        "statusCode": 200,
        "data": [[1, 2, 3]],
    }

    with pytest.raises(ProviderContractError, match="invalid length"):
        _decode_rows(payload, COLUMNS)


def test_decode_rows_raises_when_no_complete_contract_exists():
    payload = data_payload([
        option_row(StrikePrice=None, ContractSize=None),
    ])

    with pytest.raises(DataUnavailableError, match="no complete"):
        _decode_rows(payload, COLUMNS)


def test_repository_fetches_metadata_and_data():
    metadata_response = Mock(
        json=Mock(return_value=metadata_payload())
    )
    data_response = Mock(
        json=Mock(return_value=data_payload([option_row()]))
    )
    session = Mock()
    session.get.side_effect = [metadata_response, data_response]

    snapshot = AgahOptionsRepository(
        session=session
    ).get_option_market()

    assert snapshot.provider == "AGAH"
    assert snapshot.total_contracts == 1
    assert snapshot.calls_count == 1
    assert snapshot.puts_count == 0
    assert snapshot.contracts[0].symbol == "ضدوایکس1000"
    assert snapshot.flows == []

    assert session.get.call_count == 2

    first_call = session.get.call_args_list[0]
    second_call = session.get.call_args_list[1]

    assert first_call.args[0] == (
        f"{AGAH_OPTIONS_BASE_URL}optionScreener/baseInfo"
    )
    assert second_call.args[0] == (
        f"{AGAH_OPTIONS_BASE_URL}optionScreener/data"
    )

    for call in (first_call, second_call):
        assert call.kwargs["headers"] == AGAH_OPTIONS_HEADERS
        assert call.kwargs["timeout"] == 20.0


def test_repository_filters_by_underlying_and_expiration():
    rows = [
        option_row(),
        option_row(
            OptionIsin="IRO1TEST0002",
            Name="ضوفملی1000",
            Symbol="فملی",
        ),
        option_row(
            OptionIsin="IRO1TEST0003",
            Name="ضخودرو2000",
            EndDate="2027-02-10T00:00:00",
        ),
    ]

    snapshot = repository_with_rows(rows).get_option_market(
        underlying="خودرو",
        expiration="2027-01-13",
    )

    assert snapshot.total_contracts == 1
    assert snapshot.contracts[0].underlying_symbol == "خودرو"
    assert snapshot.contracts[0].expiration == "2027-01-13"


def test_repository_accepts_slash_separated_expiration():
    snapshot = repository_with_rows([option_row()]).get_option_market(
        expiration="2027/01/13",
    )

    assert snapshot.total_contracts == 1
    assert snapshot.contracts[0].expiration == "2027-01-13"


@pytest.mark.parametrize(
    "expiration",
    [
        "not-a-date",
        "2027-02-30",
        "2027-13-01",
        "20270113",
    ],
)
def test_repository_rejects_invalid_expiration(expiration):
    with pytest.raises(
        ValueError,
        match="expiration must be a valid date",
    ):
        repository_with_rows([option_row()]).get_option_market(
            expiration=expiration,
        )


def test_repository_matches_underlying_company_name():
    snapshot = repository_with_rows([
        option_row(CompanyName="شرکت ملی صنایع مس ایران"),
    ]).get_option_market(underlying="صنایع مس")

    assert snapshot.total_contracts == 1


def test_repository_ignores_blank_underlying_filter():
    snapshot = repository_with_rows([
        option_row(),
        option_row(
            OptionIsin="IRO1TEST0002",
            Name="ضوفملی1000",
            Symbol="فملی",
        ),
    ]).get_option_market(underlying="   ")

    assert snapshot.total_contracts == 2


def test_repository_returns_empty_snapshot_when_filter_has_no_match():
    snapshot = repository_with_rows([option_row()]).get_option_market(
        underlying="ناموجود",
    )

    assert snapshot.total_contracts == 0
    assert snapshot.calls_count == 0
    assert snapshot.puts_count == 0
    assert snapshot.contracts == []

"""Agah options market data repository."""

import math
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from openmarkets.core.exceptions import (
    DataUnavailableError,
    ProviderContractError,
)
from openmarkets.core.provider import ProviderAdapter, provider_operation
from openmarkets.schemas.iran_options import (
    IranOptionContract,
    IranOptionsSnapshot,
)

AGAH_OPTIONS_BASE_URL = "https://research.agah.com/backend/"
AGAH_OPTIONS_HEADERS = {
    "Accept": "*/*",
    "Referer": "https://research.agah.com/",
    "Content-Type": "application/json",
    "sec-fetch-site": "same-origin",
    "sec-fetch-mode": "cors",
    "sec-fetch-dest": "empty",
    "priority": "u=1, i",
    "accept-language": "fa-IR,fa;q=0.9,en;q=0.8",
}

_REQUIRED_COLUMNS = {
    "OptionIsin",
    "Name",
    "CompanyName",
    "OptionTypeText",
    "LastPrice",
    "LastPriceChangePercent",
    "TransactionValue",
    "TradedQuantity",
    "InstrumentLastPrice",
    "InstrumentLastPriceChangePercent",
    "ContractSize",
    "EndDate",
    "DayDiff",
    "StrikePrice",
    "ActualLeverage",
    "OpenPosition",
    "OptionStatusSingleEnglishText",
    "Symbol",
}


def _decode_metadata(payload: Any) -> list[str]:
    if not isinstance(payload, dict):
        raise ProviderContractError("invalid Agah metadata payload")

    if payload.get("isSuccess") is not True or payload.get("statusCode") != 200:
        raise ProviderContractError("Agah metadata request was unsuccessful")

    columns = payload.get("data")
    if not isinstance(columns, list):
        raise ProviderContractError("invalid Agah metadata columns")

    if not all(isinstance(column, str) and column for column in columns):
        raise ProviderContractError("invalid column name in Agah metadata")

    if len(columns) != len(set(columns)):
        raise ProviderContractError("duplicate columns in Agah metadata")

    missing = _REQUIRED_COLUMNS - set(columns)
    if missing:
        raise ProviderContractError(
            f"Agah metadata is missing columns: {sorted(missing)}"
        )

    return columns


def _number(
    value: Any,
    field: str,
    *,
    integer: bool = False,
    optional: bool = False,
) -> int | float | None:
    if value is None or value == "":
        if optional:
            return None
        raise ProviderContractError(f"missing numeric value: {field}")

    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ProviderContractError(
            f"invalid numeric value: {field}"
        ) from exc

    if not number.is_finite():
        raise ProviderContractError(f"non-finite numeric value: {field}")

    if integer:
        if number != number.to_integral_value():
            raise ProviderContractError(f"invalid integer value: {field}")
        return int(number)

    try:
        result = float(number)
    except (OverflowError, ValueError) as exc:
        raise ProviderContractError(
            f"invalid numeric value: {field}"
        ) from exc

    if not math.isfinite(result):
        raise ProviderContractError(f"non-finite numeric value: {field}")

    return result


def _decode_contract(row: dict[str, Any]) -> IranOptionContract:
    if not isinstance(row, dict):
        raise ProviderContractError("invalid Agah option row")

    option_type = str(row.get("OptionTypeText") or "").strip()
    if option_type == "اختیار خرید":
        side = "CALL"
    elif option_type == "اختیار فروش":
        side = "PUT"
    else:
        raise ProviderContractError(f"unsupported option type: {option_type}")

    expiration_raw = str(row.get("EndDate") or "").strip()
    try:
        expiration = date.fromisoformat(expiration_raw[:10]).isoformat()
    except ValueError as exc:
        raise ProviderContractError("invalid contract expiration date") from exc

    strike = _number(row.get("StrikePrice"), "StrikePrice")
    contract_size = _number(
        row.get("ContractSize"),
        "ContractSize",
        integer=True,
    )
    remaining_days = _number(
        row.get("DayDiff"),
        "DayDiff",
        integer=True,
    )

    if strike is None or strike <= 0:
        raise ProviderContractError("invalid StrikePrice")
    if contract_size is None or contract_size <= 0:
        raise ProviderContractError("invalid ContractSize")
    if remaining_days is None or remaining_days < 0:
        raise ProviderContractError("invalid DayDiff")

    option_code = str(row.get("OptionIsin") or "").strip()
    symbol = str(row.get("Name") or "").strip()
    underlying_symbol = str(row.get("Symbol") or "").strip()
    underlying_name = str(row.get("CompanyName") or "").strip()

    if not option_code or not symbol or not underlying_symbol:
        raise ProviderContractError("missing option identity fields")

    return IranOptionContract(
        side=side,
        symbol=symbol,
        contract_name=symbol,
        underlying_symbol=underlying_symbol,
        underlying_name=underlying_name or None,
        option_code=option_code,
        strike=strike,
        expiration=expiration,
        remaining_days=remaining_days,
        contract_size=contract_size,
        last_price=_number(
            row.get("LastPrice"),
            "LastPrice",
            optional=True,
        ),
        volume=_number(
            row.get("TradedQuantity"),
            "TradedQuantity",
            integer=True,
        ) or 0,
        traded_value=_number(
            row.get("TransactionValue"),
            "TransactionValue",
        ) or 0,
        open_interest_reported=_number(
            row.get("OpenPosition"),
            "OpenPosition",
            integer=True,
            optional=True,
        ),
        underlying_price=_number(
            row.get("InstrumentLastPrice"),
            "InstrumentLastPrice",
            optional=True,
        ),
        change_pct=_number(
            row.get("LastPriceChangePercent"),
            "LastPriceChangePercent",
            optional=True,
        ),
        underlying_change_pct=_number(
            row.get("InstrumentLastPriceChangePercent"),
            "InstrumentLastPriceChangePercent",
            optional=True,
        ),
        moneyness=None,
    )


def _decode_rows(
    payload: Any,
    columns: list[str],
) -> list[IranOptionContract]:
    if not isinstance(payload, dict):
        raise ProviderContractError("invalid Agah options payload")

    if payload.get("isSuccess") is not True or payload.get("statusCode") != 200:
        raise ProviderContractError("Agah options request was unsuccessful")

    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ProviderContractError("invalid Agah options data")

    decoded: list[IranOptionContract] = []

    for raw_row in rows:
        if not isinstance(raw_row, list) or len(raw_row) != len(columns):
            raise ProviderContractError("Agah options row has invalid length")

        row = dict(zip(columns, raw_row, strict=True))
        strike = row.get("StrikePrice")
        contract_size = row.get("ContractSize")

        if strike in (None, "") and contract_size in (None, ""):
            continue

        if strike in (None, "") or contract_size in (None, ""):
            raise ProviderContractError("incomplete contract terms")

        decoded.append(_decode_contract(row))

    if not decoded:
        raise DataUnavailableError("Agah returned no complete option contracts")

    return decoded


class AgahOptionsRepository(ProviderAdapter):
    """Fetch and decode Iranian option contracts from Agah research."""

    provider_name = "AGAH"

    @staticmethod
    def _decode_contract(row: dict[str, Any]) -> IranOptionContract:
        return _decode_contract(row)

    @staticmethod
    def _decode_rows(
        payload: Any,
        columns: list[str],
    ) -> list[IranOptionContract]:
        return _decode_rows(payload, columns)

    @provider_operation
    def get_option_market(
        self,
        underlying: str | None = None,
        expiration: str | None = None,
    ) -> IranOptionsSnapshot:
        normalized_expiration = None

        if expiration:
            normalized = expiration.replace("/", "-")
            parts = normalized.split("-")

            if (
                len(parts) != 3
                or len(parts[0]) != 4
                or len(parts[1]) != 2
                or len(parts[2]) != 2
                or not all(part.isdigit() for part in parts)
            ):
                raise ValueError(
                    "expiration must be a valid date in YYYY-MM-DD format"
                )

            try:
                normalized_expiration = date.fromisoformat(
                    normalized
                ).isoformat()
            except ValueError as exc:
                raise ValueError(
                    "expiration must be a valid date in YYYY-MM-DD format"
                ) from exc

        metadata_response = self.session.get(
            f"{AGAH_OPTIONS_BASE_URL}optionScreener/baseInfo",
            headers=AGAH_OPTIONS_HEADERS,
            timeout=20.0,
        )
        metadata_response.raise_for_status()
        columns = _decode_metadata(metadata_response.json())

        data_response = self.session.get(
            f"{AGAH_OPTIONS_BASE_URL}optionScreener/data",
            headers=AGAH_OPTIONS_HEADERS,
            timeout=20.0,
        )
        data_response.raise_for_status()

        contracts = _decode_rows(data_response.json(), columns)

        if underlying and underlying.strip():
            normalized_underlying = underlying.strip().casefold()
            contracts = [
                contract
                for contract in contracts
                if any(
                    normalized_underlying in candidate.casefold()
                    for candidate in (
                        contract.underlying_symbol,
                        contract.symbol,
                        contract.underlying_name or "",
                    )
                )
            ]

        if normalized_expiration:
            contracts = [
                contract
                for contract in contracts
                if contract.expiration == normalized_expiration
            ]

        contracts.sort(
            key=lambda contract: (
                contract.expiration,
                contract.underlying_symbol,
                contract.strike,
                contract.side,
            )
        )

        calls_count = sum(contract.side == "CALL" for contract in contracts)
        puts_count = sum(contract.side == "PUT" for contract in contracts)

        return IranOptionsSnapshot(
            provider=self.provider_name,
            total_contracts=len(contracts),
            calls_count=calls_count,
            puts_count=puts_count,
            flows=[],
            contracts=contracts,
        )

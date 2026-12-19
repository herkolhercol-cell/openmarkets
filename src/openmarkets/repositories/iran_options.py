"""Discover listed Iranian option contracts from TSETMC market-watch flows."""
import math
from typing import Any

from openmarkets.core.exceptions import DataUnavailableError, ProviderContractError
from openmarkets.core.provider import ProviderAdapter, provider_operation
from openmarkets.schemas.iran_options import IranOptionContract, IranOptionsSnapshot

TSETMC_OPTION_MARKET_WATCH_URL = (
    "https://cdn.tsetmc.com/api/Instrument/GetInstrumentOptionMarketWatch/"
)


def _number(row: dict[str, Any], key: str, *, integer: bool = False):
    value = row.get(key)
    if value is None or value == "":
        return None
    try:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("non-finite number")
        if integer:
            if not result.is_integer():
                raise ValueError("expected an integer")
            return int(result)
        return result
    except (TypeError, ValueError, OverflowError) as exc:
        raise ProviderContractError(f"Invalid TSETMC option field: {key}") from exc


def _contract(row: dict[str, Any], flow: int, side: str) -> IranOptionContract:
    suffix = "C" if side == "CALL" else "P"
    try:
        raw_identity = (
            row[f"insCode_{suffix}"],
            row[f"lVal18AFC_{suffix}"],
            row[f"lVal30_{suffix}"],
            row["uaInsCode"],
            row["lval30_UA"],
        )
        if any(value is None or not str(value).strip() for value in raw_identity):
            raise ValueError("missing contract identity")
        option_code, symbol, name, underlying_code, underlying_symbol = (
            str(value) for value in raw_identity
        )
        expiration = str(row["endDate"])
        if not all((option_code, symbol, name, underlying_code, underlying_symbol)):
            raise ValueError("missing contract identity")
        if len(expiration) != 8 or not expiration.isdigit():
            raise ValueError("invalid expiration")
        strike = _number(row, "strikePrice")
        contract_size = _number(row, "contractSize", integer=True)
        remaining = _number(row, "remainedDay", integer=True)
        if strike is None or contract_size is None or contract_size <= 0 or remaining is None:
            raise ValueError("invalid contract terms")
        return IranOptionContract(
            market_flow=flow,
            side=side,
            symbol=symbol,
            contract_name=name,
            underlying_symbol=underlying_symbol,
            underlying_code=underlying_code,
            option_code=option_code,
            strike=strike,
            expiration=expiration,
            remaining_days=remaining,
            contract_size=contract_size,
            last_price=_number(row, f"pDrCotVal_{suffix}"),
            closing_price=_number(row, f"pClosing_{suffix}"),
            yesterday_price=_number(row, f"priceYesterday_{suffix}"),
            volume=_number(row, f"qTotTran5J_{suffix}", integer=True) or 0,
            trade_count=_number(row, f"zTotTran_{suffix}", integer=True) or 0,
            traded_value=_number(row, f"qTotCap_{suffix}") or 0,
            open_interest_reported=_number(row, f"marketSameRiskOP_{suffix}", integer=True),
            bid=_number(row, f"pMeDem_{suffix}"),
            bid_size=_number(row, f"qTitMeDem_{suffix}", integer=True) or 0,
            ask=_number(row, f"pMeOf_{suffix}"),
            ask_size=_number(row, f"qTitMeOf_{suffix}", integer=True) or 0,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderContractError("Malformed TSETMC option market-watch row") from exc


def _decode_flow(payload: Any, flow: int) -> list[IranOptionContract]:
    if not isinstance(payload, dict) or not isinstance(payload.get("instrumentOptMarketWatch"), list):
        raise ProviderContractError("TSETMC option response has an invalid shape")
    contracts = []
    for row in payload["instrumentOptMarketWatch"]:
        if not isinstance(row, dict):
            raise ProviderContractError("TSETMC option row must be an object")
        row_contracts = []
        for side, suffix in (("CALL", "C"), ("PUT", "P")):
            if row.get(f"insCode_{suffix}") in (None, ""):
                continue
            row_contracts.append(_contract(row, flow, side))
        if not row_contracts:
            raise ProviderContractError("TSETMC option row has no contract")
        contracts.extend(row_contracts)
    return contracts


class IranOptionsRepository(ProviderAdapter):
    @provider_operation
    def get_option_market(self, underlying: str | None = None,
                         expiration: str | None = None) -> IranOptionsSnapshot:
        contracts = []
        flows = []
        for flow in (1, 2):
            response = self.session.get(
                f"{TSETMC_OPTION_MARKET_WATCH_URL}{flow}",
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                timeout=20.0,
            )
            response.raise_for_status()
            contracts.extend(_decode_flow(response.json(), flow))
            flows.append(flow)

        if not contracts:
            raise DataUnavailableError("TSETMC returned no listed option contracts")

        if underlying:
            needle = underlying.strip().casefold()
            contracts = [
                item for item in contracts
                if needle in item.underlying_symbol.casefold()
                or needle in item.symbol.casefold()
                or needle in item.contract_name.casefold()
            ]
        if expiration:
            normalized = expiration.replace("-", "").replace("/", "")
            contracts = [item for item in contracts if item.expiration == normalized]

        contracts.sort(key=lambda item: (
            item.expiration, item.underlying_symbol, item.strike, item.side
        ))
        return IranOptionsSnapshot(
            total_contracts=len(contracts),
            calls_count=sum(item.side == "CALL" for item in contracts),
            puts_count=sum(item.side == "PUT" for item in contracts),
            flows=flows,
            contracts=contracts,
        )

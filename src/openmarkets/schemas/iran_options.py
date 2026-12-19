"""TSETMC Iranian listed option contracts."""
from pydantic import BaseModel


class IranOptionContract(BaseModel):
    market_flow: int
    side: str
    symbol: str
    contract_name: str
    underlying_symbol: str
    underlying_code: str
    option_code: str
    strike: float
    expiration: str
    remaining_days: int
    contract_size: int
    last_price: float | None = None
    closing_price: float | None = None
    yesterday_price: float | None = None
    volume: int = 0
    trade_count: int = 0
    traded_value: float = 0
    open_interest_reported: int | None = None
    bid: float | None = None
    bid_size: int = 0
    ask: float | None = None
    ask_size: int = 0


class IranOptionsSnapshot(BaseModel):
    provider: str = "TSETMC"
    total_contracts: int
    calls_count: int
    puts_count: int
    flows: list[int]
    contracts: list[IranOptionContract]

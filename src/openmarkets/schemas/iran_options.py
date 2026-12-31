"""Iranian listed option contracts from supported market data providers."""
from pydantic import BaseModel


class IranOptionContract(BaseModel):
    market_flow: int | None = None
    side: str
    symbol: str
    contract_name: str
    underlying_symbol: str
    underlying_code: str | None = None
    underlying_name: str | None = None
    option_code: str
    strike: float
    expiration: str
    remaining_days: int
    contract_size: int
    last_price: float | None = None
    closing_price: float | None = None
    yesterday_price: float | None = None
    volume: int = 0
    trade_count: int | None = None
    traded_value: float = 0
    open_interest_reported: int | None = None
    bid: float | None = None
    bid_size: int | None = None
    ask: float | None = None
    ask_size: int | None = None
    underlying_price: float | None = None
    change_pct: float | None = None
    underlying_change_pct: float | None = None
    moneyness: str | None = None


class IranOptionsSnapshot(BaseModel):
    provider: str = "TSETMC"
    total_contracts: int
    calls_count: int
    puts_count: int
    flows: list[int]
    contracts: list[IranOptionContract]

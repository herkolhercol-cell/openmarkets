"""Iranian market snapshot schema."""
from pydantic import BaseModel, Field


class IranMarketSnapshot(BaseModel):
    provider: str = "TSETMC"
    index_name: str = "شاخص کل بورس تهران"
    index_code: str = "32097828799138957"
    value: float = Field(..., gt=0)
    change_percent: float
    date: str
    time: str

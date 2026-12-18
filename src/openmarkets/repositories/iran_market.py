"""TSETMC index snapshot repository."""
import math
from datetime import date, datetime, timedelta
from typing import Any

from openmarkets.core.config import get_settings
from openmarkets.core.exceptions import (
    DataUnavailableError,
    ProviderContractError,
    ProviderUnavailableError,
)
from openmarkets.core.provider import ProviderAdapter, decode_model, provider_operation
from openmarkets.schemas.iran_market import IranMarketSnapshot

TSETMC_INDEX_URL = "https://cdn.tsetmc.com/api/Index/GetIndexB1LastDay/32097828799138957"
BRSAPI_INDEX_URL = "https://Api.BrsApi.ir/Tsetmc/Index.php"
BRSAPI_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 OPR/106.0.0.0"
    ),
    "Accept": "application/json, text/plain, */*",
}


def _jalali_date_to_gregorian(year: int, month: int, day: int) -> str:
    """Convert a validated Jalali calendar date to Gregorian ISO format."""
    def first_day(jy: int, jm: int) -> date:
        jy -= 979
        days = 365 * jy + (jy // 33) * 8 + ((jy % 33 + 3) // 4) + 79
        days += sum(31 if m <= 6 else 30 for m in range(1, jm))

        gy = 1600 + 400 * (days // 146097)
        days %= 146097
        leap = True
        if days >= 36525:
            days -= 1
            gy += 100 * (days // 36524)
            days %= 36524
            if days >= 365:
                days += 1
            else:
                leap = False
        gy += 4 * (days // 1461)
        days %= 1461
        if days >= 366:
            leap = False
            days -= 1
            gy += days // 365
            days %= 365
        gd = days + 1
        month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        gm = 1
        for length in month_days:
            if gd <= length:
                break
            gd -= length
            gm += 1
        return date(gy, gm, gd)

    if not (1 <= month <= 12 and day >= 1):
        raise ValueError("Invalid Jalali date")
    month_length = 31 if month <= 6 else 30
    if month == 12:
        month_length = (first_day(year + 1, 1) - first_day(year, 12)).days
    if day > month_length:
        raise ValueError("Invalid Jalali day")
    return (first_day(year, month) + timedelta(days=day - 1)).isoformat()


def _decode_brsapi_snapshot(payload: Any) -> IranMarketSnapshot:
    """Decode BrsApi's Tehran market index response."""
    if not isinstance(payload, dict):
        raise ProviderContractError("BrsApi response must be a JSON object")
    try:
        parts = str(payload["date"]).split("-")
        if len(parts) != 3:
            raise ValueError("invalid date")
        snapshot_date = _jalali_date_to_gregorian(*(int(part) for part in parts))
        snapshot_time = datetime.strptime(str(payload["time"]), "%H:%M:%S").time().isoformat()
        raw_value = payload["index"]
        raw_change = payload["index_change"]
        if isinstance(raw_value, bool) or isinstance(raw_change, bool):
            raise ValueError("boolean index value")
        value = float(raw_value)
        change = float(raw_change)
        previous_value = value - change
        if not math.isfinite(value) or value <= 0 or not math.isfinite(change):
            raise ValueError("invalid index values")
        if not math.isfinite(previous_value) or previous_value <= 0:
            raise ValueError("invalid previous index value")
        change_percent = change / previous_value * 100
        if not math.isfinite(change_percent):
            raise ValueError("invalid percentage change")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ProviderContractError("BrsApi index snapshot is malformed") from exc

    return decode_model(
        IranMarketSnapshot,
        {
            "provider": "BrsApi",
            "value": value,
            "change_percent": change_percent,
            "date": snapshot_date,
            "time": snapshot_time,
        },
        "BrsApi index snapshot",
    )


def _decode_snapshot(payload: Any) -> IranMarketSnapshot:
    if not isinstance(payload, dict) or not isinstance(payload.get("indexB1"), list):
        raise ProviderContractError("TSETMC response must contain indexB1 observations")
    rows = payload["indexB1"]
    latest = [row for row in rows if isinstance(row, dict) and row.get("last") is True]
    if not latest:
        raise DataUnavailableError("TSETMC has no final index observation")
    if len(latest) != 1:
        raise ProviderContractError("TSETMC returned ambiguous final index observations")
    row = latest[0]
    try:
        raw_date, raw_time = row["dEven"], row["hEven"]
        date = datetime.strptime(str(raw_date), "%Y%m%d").date().isoformat()
        time = f"{int(raw_time):06d}"
        time = f"{time[:2]}:{time[2:4]}:{time[4:]}"
        value = float(row["xDrNivJIdx004"])
        change = float(row["xVarIdxJRfV"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ProviderContractError("TSETMC final index observation is malformed") from exc
    if not math.isfinite(value) or value <= 0 or not math.isfinite(change):
        raise ProviderContractError("TSETMC returned invalid index values")
    return decode_model(IranMarketSnapshot, {
        "value": value, "change_percent": change, "date": date, "time": time,
    }, "TSETMC index snapshot")

class IranMarketRepository(ProviderAdapter):
    @provider_operation
    def get_snapshot(self) -> IranMarketSnapshot:
        settings = get_settings()
        if settings.brsapi_api_key:
            response = self.session.get(
                BRSAPI_INDEX_URL,
                params={"key": settings.brsapi_api_key, "type": 1},
                headers=BRSAPI_HEADERS,
                timeout=15.0,
            )
            response.raise_for_status()
            return _decode_brsapi_snapshot(response.json())

        response = self.session.get(settings.tsetmc_index_url, timeout=15.0)
        response.raise_for_status()
        return _decode_snapshot(response.json())

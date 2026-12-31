"""Immutable signal snapshots and append-only journal event contracts."""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PositivePrice = Annotated[float, Field(gt=0, allow_inf_nan=False)]
PositiveQuantity = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class SignalDirection(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class SignalDecision(StrEnum):
    EXECUTED = "executed"
    NOT_EXECUTED = "not_executed"


class SignalEventType(StrEnum):
    DECISION = "decision"
    FILL = "fill"
    TARGET_HIT = "target_hit"
    STOP_HIT = "stop_hit"
    EXIT = "exit"


class SignalSnapshot(BaseModel):
    """Original analyst signal; immutable after it enters the journal."""

    model_config = ConfigDict(frozen=True)

    signal_id: str = Field(default_factory=lambda: str(uuid4()))
    symbol: str = Field(min_length=1, max_length=32)
    direction: SignalDirection
    entry: PositivePrice
    stop_loss: PositivePrice
    take_profit_1: PositivePrice
    take_profit_2: PositivePrice | None = None
    take_profit_3: PositivePrice | None = None
    analyst: str = Field(default="OpenMarkets", min_length=1, max_length=100)
    provider: str = Field(default="unknown", min_length=1, max_length=64)
    confidence: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None = None
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, object] = Field(default_factory=dict)

    @field_validator("symbol", "analyst", "provider")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("issued_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("issued_at must include a timezone")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_price_geometry(self):
        targets = [self.take_profit_1, self.take_profit_2, self.take_profit_3]
        targets = [target for target in targets if target is not None]
        if self.direction == SignalDirection.BUY:
            valid = self.stop_loss < self.entry and all(
                left < right for left, right in zip([self.entry, *targets], targets, strict=False)
            )
        else:
            valid = self.stop_loss > self.entry and all(
                left > right for left, right in zip([self.entry, *targets], targets, strict=False)
            )
        if not valid:
            raise ValueError("Signal prices must follow the direction's entry/stop/target geometry")
        return self


class SignalEvent(BaseModel):
    """One append-only decision, execution, or market-outcome observation."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    signal_id: str = Field(min_length=1)
    event_type: SignalEventType
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    decision: SignalDecision | None = None
    price: PositivePrice | None = None
    quantity: PositiveQuantity | None = None
    target: Annotated[int, Field(ge=1, le=3)] | None = None
    note: str | None = Field(default=None, max_length=500)

    @field_validator("occurred_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def validate_event_payload(self):
        if self.event_type == SignalEventType.DECISION and self.decision is None:
            raise ValueError("Decision events require a decision")
        if self.event_type in (SignalEventType.FILL, SignalEventType.EXIT) and (
            self.price is None or self.quantity is None
        ):
            raise ValueError("Fill and exit events require price and quantity")
        if self.event_type == SignalEventType.TARGET_HIT and self.target is None:
            raise ValueError("Target-hit events require target number 1, 2, or 3")
        if self.event_type == SignalEventType.STOP_HIT and self.price is None:
            raise ValueError("Stop-hit events require the observed stop price")
        return self

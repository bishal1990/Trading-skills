"""Broker-agnostic interface shared by the paper ledger and future live brokers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from ..options import OptionContract

BUY_TO_OPEN = "BUY_TO_OPEN"
SELL_TO_CLOSE = "SELL_TO_CLOSE"


@dataclass(frozen=True)
class OrderRequest:
    contract: OptionContract
    side: str
    qty: int
    underlying_price: float
    limit_price: float | None = None
    reason: str = ""


@dataclass(frozen=True)
class OrderResult:
    order_id: int | str
    status: str  # FILLED | REJECTED | PENDING | DRY_RUN
    fill_price: float | None
    message: str = ""


@dataclass
class Position:
    id: int
    contract: str
    underlying: str
    right: str
    strike: float
    expiry: str
    qty: int
    entry_price: float
    entry_time: datetime
    entry_underlying: float
    iv: float


class BrokerClient(ABC):
    @abstractmethod
    def get_positions(self) -> list[Position]: ...

    @abstractmethod
    def submit_order(self, order: OrderRequest, now: datetime) -> OrderResult: ...

    @abstractmethod
    def cancel_order(self, order_id: int | str) -> bool: ...

    @abstractmethod
    def get_account_balance(self) -> float: ...

    @abstractmethod
    def get_option_chain(self, underlying: str, spot: float, now: datetime) -> list[OptionContract]: ...

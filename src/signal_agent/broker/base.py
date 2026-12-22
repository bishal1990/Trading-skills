"""Broker-agnostic interface shared by the paper ledger and future live brokers. Long shares only."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

BUY = "BUY"
SELL = "SELL"


@dataclass(frozen=True)
class OrderRequest:
    symbol: str
    side: str
    qty: int
    price: float  # market price the decision was made at
    stop: float | None = None  # initial protective stop, required for BUY
    reason: str = ""
    ref_day: str = ""  # a past bar's date and close, used to detect later splits
    ref_close: float = 0.0


@dataclass(frozen=True)
class OrderResult:
    order_id: int | str
    status: str  # FILLED | REJECTED | PENDING
    fill_price: float | None
    message: str = ""


@dataclass
class Position:
    id: int
    symbol: str
    qty: int
    initial_qty: int
    entry_price: float
    entry_time: datetime
    initial_stop: float
    stop: float
    last_price: float
    checked_until: datetime  # price bars before this time have already been applied
    realized_pnl: float
    ref_day: str
    ref_close: float

    @property
    def risk_per_share(self) -> float:
        return self.entry_price - self.initial_stop


class BrokerClient(ABC):
    @abstractmethod
    def get_positions(self) -> list[Position]: ...

    @abstractmethod
    def submit_order(self, order: OrderRequest, now: datetime) -> OrderResult: ...

    @abstractmethod
    def cancel_order(self, order_id: int | str) -> bool: ...

    @abstractmethod
    def get_account_balance(self) -> float:
        """Uninvested cash."""

    @abstractmethod
    def update_stop(self, symbol: str, stop: float) -> None: ...

"""Phase 2 placeholder: Robinhood execution through an MCP server.

Not implemented on purpose. It exists so the rest of the agent is written
against `BrokerClient` and the live path can be added without touching the
strategy. Even when implemented, `build_broker` wraps it in `DryRunBroker`
until LIVE_DRY_RUN=false is set explicitly.
"""
from __future__ import annotations

import logging
from datetime import datetime

from .base import BrokerClient, OrderRequest, OrderResult

log = logging.getLogger(__name__)


class RobinhoodMCPClient(BrokerClient):
    def __init__(self, settings):
        self.s = settings

    def _todo(self):
        raise NotImplementedError("Robinhood MCP execution is Phase 2 and is not enabled yet")

    def get_positions(self):
        self._todo()

    def submit_order(self, order: OrderRequest, now: datetime) -> OrderResult:
        self._todo()

    def cancel_order(self, order_id) -> bool:
        self._todo()

    def get_account_balance(self) -> float:
        self._todo()

    def get_option_chain(self, underlying, spot, now):
        self._todo()


class DryRunBroker(BrokerClient):
    """Logs what the live broker *would* do and tracks it in the paper ledger instead."""

    mode = "dry_run"

    def __init__(self, live: BrokerClient, shadow: BrokerClient):
        self.live = live
        self.shadow = shadow

    def get_positions(self):
        return self.shadow.get_positions()

    def submit_order(self, order: OrderRequest, now: datetime) -> OrderResult:
        log.warning("DRY RUN - live order NOT sent: %s %s x%d", order.side, order.contract.symbol, order.qty)
        return self.shadow.submit_order(order, now)

    def cancel_order(self, order_id) -> bool:
        return self.shadow.cancel_order(order_id)

    def get_account_balance(self) -> float:
        return self.shadow.get_account_balance()

    def get_option_chain(self, underlying, spot, now):
        return self.shadow.get_option_chain(underlying, spot, now)

    def __getattr__(self, name):
        return getattr(self.shadow, name)

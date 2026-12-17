from datetime import date, datetime

from signal_agent.broker import PaperBrokerClient, build_broker
from signal_agent.broker.base import BUY_TO_OPEN, SELL_TO_CLOSE, OrderRequest
from signal_agent.config import ET
from signal_agent.db import Database
from signal_agent.options import black_scholes, pick_expiry, quote, select_contract, synthetic_chain

NOW = datetime(2026, 12, 16, 11, 0, tzinfo=ET)


def test_black_scholes_put_call_parity():
    import math

    c, _ = black_scholes(100, 100, 0.1, 0.04, 0.3, "CALL")
    p, _ = black_scholes(100, 100, 0.1, 0.04, 0.3, "PUT")
    assert abs((c - p) - (100 - 100 * math.exp(-0.004))) < 1e-9


def test_expiry_rules():
    wed = date(2026, 12, 16)
    assert pick_expiry("SPY", wed) == wed
    assert pick_expiry("NVDA", wed) == date(2026, 12, 18)
    assert pick_expiry("NVDA", date(2026, 12, 18)) == date(2026, 12, 25)


def test_select_contract_targets_delta():
    chain = synthetic_chain("NVDA", 140.0, NOW, 0.4, 0.04)
    c = select_contract(chain, "CALL", 0.45, 0.10)
    assert c is not None and 0.3 < c.delta < 0.6
    assert c.symbol.startswith("NVDA261218C")


def test_paper_round_trip(settings):
    db = Database(":memory:", 25_000)
    broker = PaperBrokerClient(db, settings)
    c = quote(140.0, 140.0, date(2026, 12, 18), "CALL", NOW, 0.4, 0.04, "NVDA")
    assert broker.submit_order(OrderRequest(c, BUY_TO_OPEN, 2, 140.0), NOW).status == "FILLED"
    assert len(broker.get_positions()) == 1
    later = quote(145.0, 140.0, date(2026, 12, 18), "CALL", NOW, 0.4, 0.04, "NVDA")
    res = broker.submit_order(OrderRequest(later, SELL_TO_CLOSE, 2, 145.0, reason="take_profit"), NOW)
    assert res.status == "FILLED"
    assert broker.get_positions() == []
    assert broker.realized_pnl(NOW.date()) > 0
    assert broker.get_account_balance() > 25_000


def test_paper_rejects_when_cash_short(settings):
    db = Database(":memory:", 100)
    broker = PaperBrokerClient(db, settings)
    c = quote(140.0, 140.0, date(2026, 12, 18), "CALL", NOW, 0.4, 0.04, "NVDA")
    assert broker.submit_order(OrderRequest(c, BUY_TO_OPEN, 5, 140.0), NOW).status == "REJECTED"


def test_build_broker_is_paper_by_default(settings):
    assert isinstance(build_broker(settings, Database(":memory:")), PaperBrokerClient)

"""Phase 1: local SQLite paper ledger. Fills instantly at the modelled bid/ask plus slippage."""
from __future__ import annotations

from datetime import date, datetime

from ..options import OptionContract, synthetic_chain
from .base import BUY_TO_OPEN, SELL_TO_CLOSE, BrokerClient, OrderRequest, OrderResult, Position

CONTRACT_MULTIPLIER = 100


class PaperBrokerClient(BrokerClient):
    mode = "paper"

    def __init__(self, db, settings):
        self.db = db
        self.s = settings

    # ---- interface ----
    def get_positions(self) -> list[Position]:
        rows = self.db.conn.execute("SELECT * FROM positions WHERE status='OPEN' ORDER BY id").fetchall()
        return [
            Position(
                id=r["id"],
                contract=r["contract"],
                underlying=r["underlying"],
                right=r["right_"],
                strike=r["strike"],
                expiry=r["expiry"],
                qty=r["qty"],
                entry_price=r["entry_price"],
                entry_time=datetime.fromisoformat(r["entry_time"]),
                entry_underlying=r["entry_underlying"],
                iv=r["iv"],
            )
            for r in rows
        ]

    def get_account_balance(self) -> float:
        return float(self.db.conn.execute("SELECT balance FROM cash WHERE id=1").fetchone()["balance"])

    def get_option_chain(self, underlying: str, spot: float, now: datetime) -> list[OptionContract]:
        return synthetic_chain(underlying, spot, now, self.s.default_iv, self.s.risk_free_rate)

    def cancel_order(self, order_id) -> bool:
        cur = self.db.conn.execute("UPDATE orders SET status='CANCELLED' WHERE id=? AND status='PENDING'", (order_id,))
        self.db.conn.commit()
        return cur.rowcount > 0

    def submit_order(self, order: OrderRequest, now: datetime) -> OrderResult:
        c = order.contract
        if order.qty <= 0:
            return self._record(order, now, "REJECTED", None, "qty must be positive")
        if order.side == BUY_TO_OPEN:
            price = round(c.ask * (1 + self.s.slippage_pct), 2)
            cost = price * order.qty * CONTRACT_MULTIPLIER
            if cost > self.get_account_balance():
                return self._record(order, now, "REJECTED", None, "insufficient paper cash")
            result = self._record(order, now, "FILLED", price)
            self._adjust_cash(-cost)
            self.db.conn.execute(
                "INSERT INTO positions (contract, underlying, right_, strike, expiry, qty, entry_price, entry_time, entry_underlying, iv)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (c.symbol, c.underlying, c.right, c.strike, c.expiry.isoformat(), order.qty, price, now.isoformat(), order.underlying_price, c.iv),
            )
            self.db.conn.commit()
            return result
        if order.side == SELL_TO_CLOSE:
            pos = self.db.conn.execute("SELECT * FROM positions WHERE contract=? AND status='OPEN' ORDER BY id LIMIT 1", (c.symbol,)).fetchone()
            if pos is None:
                return self._record(order, now, "REJECTED", None, "no open position")
            price = round(max(c.bid * (1 - self.s.slippage_pct), 0.0), 2)
            pnl = (price - pos["entry_price"]) * pos["qty"] * CONTRACT_MULTIPLIER
            result = self._record(order, now, "FILLED", price)
            self._adjust_cash(price * pos["qty"] * CONTRACT_MULTIPLIER)
            self.db.conn.execute(
                "UPDATE positions SET status='CLOSED', exit_price=?, exit_time=?, exit_reason=?, pnl=? WHERE id=?",
                (price, now.isoformat(), order.reason, round(pnl, 2), pos["id"]),
            )
            self.db.conn.commit()
            return result
        return self._record(order, now, "REJECTED", None, f"unknown side {order.side}")

    # ---- helpers ----
    def realized_pnl(self, day: date) -> float:
        row = self.db.conn.execute(
            "SELECT COALESCE(SUM(pnl),0) AS p FROM positions WHERE status='CLOSED' AND substr(exit_time,1,10)=?", (day.isoformat(),)
        ).fetchone()
        return float(row["p"])

    def _adjust_cash(self, delta: float) -> None:
        self.db.conn.execute("UPDATE cash SET balance = balance + ? WHERE id=1", (delta,))

    def _record(self, order: OrderRequest, now: datetime, status: str, price, note: str = "") -> OrderResult:
        cur = self.db.conn.execute(
            "INSERT INTO orders (created_at, mode, contract, underlying, side, qty, price, status, synthetic, note) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (now.isoformat(), self.mode, order.contract.symbol, order.contract.underlying, order.side, order.qty, price, status, int(order.contract.synthetic), note or order.reason),
        )
        self.db.conn.commit()
        return OrderResult(order_id=cur.lastrowid, status=status, fill_price=price, message=note)

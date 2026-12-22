"""Phase 1: local SQLite paper ledger. Fills instantly at the given price plus slippage."""
from __future__ import annotations

from datetime import datetime

from .base import BUY, SELL, BrokerClient, OrderRequest, OrderResult, Position


class PaperBrokerClient(BrokerClient):
    mode = "paper"

    def __init__(self, db, settings):
        self.db = db
        self.s = settings

    # ---- interface ----
    def get_positions(self) -> list[Position]:
        rows = self.db.conn.execute("SELECT * FROM positions WHERE status='OPEN' ORDER BY id").fetchall()
        fields = Position.__dataclass_fields__
        out = []
        for r in rows:
            d = {k: r[k] for k in fields}
            d["entry_time"] = datetime.fromisoformat(d["entry_time"])
            d["checked_until"] = datetime.fromisoformat(d["checked_until"])
            out.append(Position(**d))
        return out

    def get_account_balance(self) -> float:
        return float(self.db.conn.execute("SELECT balance FROM cash WHERE id=1").fetchone()["balance"])

    def cancel_order(self, order_id) -> bool:
        with self.db.conn as c:
            return c.execute("UPDATE orders SET status='CANCELLED' WHERE id=? AND status='PENDING'", (order_id,)).rowcount > 0

    def update_stop(self, symbol: str, stop: float) -> None:
        """Stops only ever move up."""
        with self.db.conn as c:
            c.execute("UPDATE positions SET stop=MAX(stop, ?) WHERE symbol=? AND status='OPEN'", (stop, symbol))

    def submit_order(self, order: OrderRequest, now: datetime) -> OrderResult:
        if order.qty <= 0:
            return self._record(order, now, "REJECTED", None, "qty must be positive")
        if order.side == BUY:
            return self._buy(order, now)
        if order.side == SELL:
            return self._sell(order, now)
        return self._record(order, now, "REJECTED", None, f"unknown side {order.side}")

    # ---- helpers ----
    def _open_row(self, symbol: str):
        return self.db.conn.execute("SELECT * FROM positions WHERE symbol=? AND status='OPEN'", (symbol,)).fetchone()

    def _buy(self, o: OrderRequest, now: datetime) -> OrderResult:
        price = round(o.price * (1 + self.s.slippage_pct), 2)
        if o.stop is None or not 0 < o.stop < price:
            return self._record(o, now, "REJECTED", None, "a buy needs a stop below the price")
        if self._open_row(o.symbol) is not None:
            return self._record(o, now, "REJECTED", None, "position already open")
        if price * o.qty > self.get_account_balance():
            return self._record(o, now, "REJECTED", None, "insufficient paper cash")
        with self.db.conn as c:
            c.execute("UPDATE cash SET balance = balance - ? WHERE id=1", (price * o.qty,))
            c.execute(
                "INSERT INTO positions (symbol, qty, initial_qty, entry_price, entry_time, initial_stop, stop, last_price,"
                " checked_until, ref_day, ref_close) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (o.symbol, o.qty, o.qty, price, now.isoformat(), o.stop, o.stop, o.price, now.isoformat(), o.ref_day, o.ref_close),
            )
            return self._record(o, now, "FILLED", price)

    def _sell(self, o: OrderRequest, now: datetime) -> OrderResult:
        pos = self._open_row(o.symbol)
        if pos is None or o.qty > pos["qty"]:
            return self._record(o, now, "REJECTED", None, "not enough shares held")
        price = round(o.price * (1 - self.s.slippage_pct), 2)
        left = pos["qty"] - o.qty
        with self.db.conn as c:
            c.execute("UPDATE cash SET balance = balance + ? WHERE id=1", (price * o.qty,))
            c.execute(
                "UPDATE positions SET qty=?, realized_pnl=realized_pnl+?, last_price=? WHERE id=?",
                (left, (price - pos["entry_price"]) * o.qty, o.price, pos["id"]),
            )
            if left == 0:
                c.execute(
                    "UPDATE positions SET status='CLOSED', exit_price=?, exit_time=?, exit_reason=? WHERE id=?",
                    (price, now.isoformat(), o.reason, pos["id"]),
                )
            return self._record(o, now, "FILLED", price)

    def _record(self, o: OrderRequest, now: datetime, status: str, price, note: str = "") -> OrderResult:
        with self.db.conn as c:
            cur = c.execute(
                "INSERT INTO orders (created_at, mode, symbol, side, qty, price, status, note) VALUES (?,?,?,?,?,?,?,?)",
                (now.isoformat(), self.mode, o.symbol, o.side, o.qty, price, status, note or o.reason),
            )
        return OrderResult(order_id=cur.lastrowid, status=status, fill_price=price, message=note)

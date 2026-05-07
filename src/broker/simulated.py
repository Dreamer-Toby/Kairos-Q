from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import pandas as pd

from src.broker.base import AccountBalance, BrokerAdapter, BrokerOrderStatus, OrderAck, Position, Trade, now_text
from src.oms.order import Order, OrderDirection


@dataclass
class SimulatedBroker(BrokerAdapter):
    """Local simulated broker for Paper Trading and tests."""

    initial_cash: float = 1_000_000.0
    market_prices: dict[str, float] = field(default_factory=dict)
    fill_ratio: float = 1.0
    commission_rate: float = 0.0
    connected: bool = False

    broker_id = "simulated"

    def __post_init__(self) -> None:
        self.cash = float(self.initial_cash)
        self.positions: dict[str, Position] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.trades: list[Trade] = []

    def connect(self) -> bool:
        self.connected = True
        return True

    def disconnect(self) -> None:
        self.connected = False

    def submit_order(self, order: Order) -> OrderAck:
        if not self.connected:
            self.connect()
        broker_order_id = f"sim_{uuid4().hex[:12]}"
        price = float(order.price if order.price is not None else self.market_prices.get(order.symbol, 0.0))
        if price <= 0:
            self.orders[broker_order_id] = {"order": order, "status": BrokerOrderStatus.REJECTED, "filled_quantity": 0.0, "filled_price": None}
            return OrderAck(broker_order_id=broker_order_id, status=BrokerOrderStatus.REJECTED, message="missing_price")
        fill_quantity = max(float(order.quantity) * max(min(float(self.fill_ratio), 1.0), 0.0), 0.0)
        if fill_quantity <= 0:
            status = BrokerOrderStatus.SUBMITTED
            filled_price = None
        elif fill_quantity + 1e-12 < float(order.quantity):
            status = BrokerOrderStatus.PARTIAL_FILL
            filled_price = price
        else:
            status = BrokerOrderStatus.FILLED
            filled_price = price
        self.orders[broker_order_id] = {
            "order": order,
            "status": status,
            "filled_quantity": fill_quantity,
            "filled_price": filled_price,
        }
        if fill_quantity > 0:
            self._apply_fill(order, fill_quantity=fill_quantity, price=price)
        return OrderAck(broker_order_id=broker_order_id, status=status, message="accepted")

    def cancel_order(self, broker_order_id: str) -> bool:
        payload = self.orders.get(str(broker_order_id))
        if payload is None:
            return False
        if payload["status"] in {BrokerOrderStatus.FILLED, BrokerOrderStatus.CANCELLED, BrokerOrderStatus.REJECTED}:
            return False
        payload["status"] = BrokerOrderStatus.CANCELLED
        return True

    def query_order(self, broker_order_id: str) -> BrokerOrderStatus:
        payload = self.orders.get(str(broker_order_id))
        return payload["status"] if payload is not None else BrokerOrderStatus.REJECTED

    def get_positions(self) -> dict[str, Position]:
        return dict(self.positions)

    def get_balance(self) -> AccountBalance:
        market_value = sum(position.market_value for position in self.positions.values())
        return AccountBalance(total_asset=float(self.cash + market_value), cash=float(self.cash), frozen_cash=0.0, market_value=float(market_value))

    def get_trades(self, date: Any | None = None) -> list[Trade]:
        if date is None:
            return list(self.trades)
        target = pd.Timestamp(date).strftime("%Y-%m-%d")
        return [trade for trade in self.trades if str(trade.timestamp).startswith(target)]

    def set_market_price(self, symbol: str, price: float) -> None:
        self.market_prices[str(symbol)] = float(price)
        if symbol in self.positions:
            position = self.positions[symbol]
            market_value = float(position.quantity) * float(price)
            self.positions[symbol] = Position(
                symbol=symbol,
                quantity=position.quantity,
                avg_cost=position.avg_cost,
                market_value=market_value,
                unrealized_pnl=market_value - position.avg_cost * position.quantity,
            )

    def _apply_fill(self, order: Order, *, fill_quantity: float, price: float) -> None:
        value = float(fill_quantity) * float(price)
        commission = value * float(self.commission_rate)
        if order.direction == OrderDirection.BUY:
            self.cash -= value + commission
            signed_quantity = fill_quantity
        else:
            self.cash += value - commission
            signed_quantity = -fill_quantity
        current = self.positions.get(order.symbol)
        old_quantity = float(current.quantity) if current is not None else 0.0
        old_cost_value = float(current.avg_cost) * old_quantity if current is not None else 0.0
        new_quantity = old_quantity + signed_quantity
        if abs(new_quantity) < 1e-12:
            self.positions.pop(order.symbol, None)
        else:
            if signed_quantity > 0:
                avg_cost = (old_cost_value + value) / new_quantity
            else:
                avg_cost = float(current.avg_cost) if current is not None else price
            market_value = new_quantity * price
            self.positions[order.symbol] = Position(
                symbol=order.symbol,
                quantity=new_quantity,
                avg_cost=avg_cost,
                market_value=market_value,
                unrealized_pnl=market_value - avg_cost * new_quantity,
            )
        self.trades.append(
            Trade(
                trade_id=f"trd_{uuid4().hex[:12]}",
                order_id=order.order_id,
                symbol=order.symbol,
                direction=order.direction.value,
                quantity=float(fill_quantity),
                price=float(price),
                commission=float(commission),
                timestamp=now_text(),
            )
        )

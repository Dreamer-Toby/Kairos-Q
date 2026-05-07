from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Mapping

import pandas as pd


@dataclass
class PaperPortfolio:
    """Serializable end-of-day paper portfolio state."""

    cash: float
    positions: dict[str, float] = field(default_factory=dict)
    equity_history: list[dict[str, Any]] = field(default_factory=list)

    def update_position(self, orders: list[Mapping[str, Any]], prices: Mapping[str, float]) -> list[dict[str, Any]]:
        executions: list[dict[str, Any]] = []
        for order in orders:
            status = str(order.get("status", "filled"))
            if status not in {"filled", "partially_filled", "Completed"}:
                continue
            symbol = str(order["symbol"])
            size = float(order.get("adjusted_size", order.get("size", 0.0)) or 0.0)
            if abs(size) < 1e-12:
                continue
            price = float(order.get("price", prices.get(symbol, 0.0)) or 0.0)
            if price <= 0:
                continue
            total_fee = float(order.get("total_fee", order.get("expected_total_fee", 0.0)) or 0.0)
            value = abs(size) * price
            if size > 0:
                self.cash -= value + total_fee
            else:
                self.cash += value - total_fee
            self.positions[symbol] = float(self.positions.get(symbol, 0.0) + size)
            if abs(self.positions[symbol]) < 1e-9:
                self.positions.pop(symbol, None)
            executions.append({**dict(order), "price": price, "value": value, "total_fee": total_fee})
        return executions

    def get_portfolio_value(self, prices: Mapping[str, float]) -> float:
        value = float(self.cash)
        for symbol, shares in self.positions.items():
            value += float(shares) * float(prices.get(symbol, 0.0))
        return float(value)

    def get_weights(self, prices: Mapping[str, float]) -> dict[str, float]:
        total_value = self.get_portfolio_value(prices)
        if total_value <= 0:
            return {symbol: 0.0 for symbol in self.positions}
        return {
            symbol: float(shares) * float(prices.get(symbol, 0.0)) / total_value
            for symbol, shares in self.positions.items()
        }

    def record_equity(self, date: Any, prices: Mapping[str, float]) -> dict[str, Any]:
        record = {
            "date": pd.Timestamp(date).strftime("%Y-%m-%d"),
            "value": self.get_portfolio_value(prices),
            "cash": float(self.cash),
        }
        self.equity_history.append(record)
        return record

    def to_dict(self) -> dict[str, Any]:
        return {
            "cash": float(self.cash),
            "positions": {symbol: float(shares) for symbol, shares in self.positions.items()},
            "equity_history": list(self.equity_history),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "PaperPortfolio":
        return cls(
            cash=float(payload.get("cash", 0.0)),
            positions={str(symbol): float(shares) for symbol, shares in dict(payload.get("positions") or {}).items()},
            equity_history=list(payload.get("equity_history") or []),
        )

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | str) -> "PaperPortfolio":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(payload)

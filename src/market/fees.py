from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FeeBreakdown:
    commission: float = 0.0
    stamp_tax: float = 0.0
    transfer_fee: float = 0.0

    @property
    def total_fee(self) -> float:
        return float(self.commission + self.stamp_tax + self.transfer_fee)

    def to_dict(self) -> dict[str, float]:
        return {
            "commission": float(self.commission),
            "stamp_tax": float(self.stamp_tax),
            "transfer_fee": float(self.transfer_fee),
            "total_fee": self.total_fee,
        }


@dataclass(frozen=True)
class FeeSchedule:
    commission_rate: float = 0.0003
    min_commission: float = 5.0
    stamp_tax_rate: float = 0.0005
    transfer_fee_rate: float = 0.00001
    etf_min_commission: float = 0.0
    etf_stamp_tax_rate: float = 0.0
    asset_type_overrides: dict[str, dict[str, float]] = field(default_factory=dict)
    symbol_prefix_overrides: dict[str, dict[str, float]] = field(default_factory=dict)

    def resolved(self, symbol: str, asset_type: str) -> "FeeSchedule":
        values = {
            "commission_rate": self.commission_rate,
            "min_commission": self.etf_min_commission if asset_type == "etf" else self.min_commission,
            "stamp_tax_rate": self.etf_stamp_tax_rate if asset_type == "etf" else self.stamp_tax_rate,
            "transfer_fee_rate": self.transfer_fee_rate,
            "etf_min_commission": self.etf_min_commission,
            "etf_stamp_tax_rate": self.etf_stamp_tax_rate,
        }
        for overrides in (
            self.asset_type_overrides.get(str(asset_type).lower(), {}),
            _prefix_override(self.symbol_prefix_overrides, symbol),
        ):
            for key, value in overrides.items():
                if key in values:
                    values[key] = float(value)
        return FeeSchedule(**values)


@dataclass(frozen=True)
class CommissionModel:
    commission_rate: float = 0.0
    min_commission: float = 0.0

    def calculate(self, trade_value: float) -> float:
        if trade_value <= 0:
            return 0.0
        return max(trade_value * self.commission_rate, self.min_commission)


ETF_FEE_SCHEDULE = FeeSchedule(
    commission_rate=0.0003,
    min_commission=0.0,
    stamp_tax_rate=0.0,
    transfer_fee_rate=0.0,
    etf_min_commission=0.0,
    etf_stamp_tax_rate=0.0,
)

STOCK_FEE_SCHEDULE = FeeSchedule(
    commission_rate=0.0003,
    min_commission=5.0,
    stamp_tax_rate=0.0005,
    transfer_fee_rate=0.00001,
    etf_min_commission=0.0,
    etf_stamp_tax_rate=0.0,
)


def calculate_trade_fees(
    *,
    side: str,
    trade_value: float,
    symbol: str,
    asset_type: str = "etf",
    schedule: FeeSchedule | None = None,
) -> FeeBreakdown:
    if trade_value <= 0:
        return FeeBreakdown()
    schedule = schedule or FeeSchedule()
    resolved = schedule.resolved(str(symbol), str(asset_type).lower())
    commission = max(float(trade_value) * resolved.commission_rate, resolved.min_commission)
    is_sell = str(side).lower() in {"sell", "s", "short", "卖出"}
    stamp_tax = float(trade_value) * resolved.stamp_tax_rate if is_sell else 0.0
    transfer_fee = float(trade_value) * resolved.transfer_fee_rate if _is_shanghai_symbol(symbol) else 0.0
    return FeeBreakdown(
        commission=float(commission),
        stamp_tax=float(stamp_tax),
        transfer_fee=float(transfer_fee),
    )


def _is_shanghai_symbol(symbol: str) -> bool:
    text = str(symbol).strip()
    return text.startswith(("5", "6", "9"))


def _prefix_override(overrides: dict[str, dict[str, float]], symbol: str) -> dict[str, float]:
    text = str(symbol).strip()
    matches = [prefix for prefix in overrides if text.startswith(str(prefix))]
    if not matches:
        return {}
    return dict(overrides[max(matches, key=len)])

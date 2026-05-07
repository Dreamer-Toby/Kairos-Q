from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from src.market.asset_type import get_asset_profile, is_st_symbol


@dataclass(frozen=True)
class MarketRule:
    asset_type: str = "etf"
    asset_type_override: str | None = "auto"
    exchange: str = "cn"
    price_limit_pct: float = 0.10
    lot_size: int = 100
    tick_size: float = 0.001
    max_volume_participation: float = 0.10
    min_order_value: float = 0.0
    allow_partial_fill: bool = True
    enable_market_constraints: bool = False
    enable_limit_check: bool = True
    enable_suspension_check: bool = True
    enable_slippage: bool = False
    enable_volume_limit: bool = False
    fee_model: str = "standard_cn"
    min_commission: float = 5.0
    etf_min_commission: float = 0.0
    stamp_tax_rate: float = 0.0005
    transfer_fee_rate: float = 0.00001
    slippage_model: str = "fixed_bps"
    slippage_bps: float = 0.0
    impact_coefficient: float = 1.0
    impact_volatility_window: int = 20
    impact_max_bps: float = 100.0


@dataclass(frozen=True)
class CashPolicy:
    cash_buffer_pct: float = 0.01
    min_cash_buffer: float = 0.0
    allow_negative_cash: bool = False
    buy_cash_scaling: bool = True

    def reserve_amount(self, available_cash: float) -> float:
        return max(available_cash * self.cash_buffer_pct, self.min_cash_buffer)

    def spendable_cash(self, available_cash: float) -> float:
        if self.allow_negative_cash:
            return available_cash
        return max(available_cash - self.reserve_amount(available_cash), 0.0)


@dataclass(frozen=True)
class BarState:
    date: pd.Timestamp
    symbol: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float | None = None
    limit_up: float | None = None
    limit_down: float | None = None
    is_suspended: bool = False
    is_tradable: bool = True
    asset_type: str = "etf"
    is_st: bool = False

    @classmethod
    def from_frame(
        cls,
        *,
        symbol: str,
        frame: pd.DataFrame,
        execution_date: pd.Timestamp,
        rule: MarketRule,
    ) -> "BarState":
        if execution_date not in frame.index:
            raise KeyError(f"{symbol} 缺少执行日行情: {execution_date:%Y-%m-%d}")

        row = frame.loc[execution_date]
        is_st = _optional_bool(row, "is_st", default=is_st_symbol(symbol))
        effective_rule = resolve_market_rule_for_symbol(rule, symbol, is_st=is_st)
        previous = frame.loc[frame.index < execution_date].tail(1)
        previous_close = float(previous["close"].iloc[0]) if not previous.empty else float(row["close"])
        limit_up = _optional_float(row, "limit_up")
        limit_down = _optional_float(row, "limit_down")
        if limit_up is None:
            limit_up = previous_close * (1.0 + effective_rule.price_limit_pct)
        if limit_down is None:
            limit_down = previous_close * (1.0 - effective_rule.price_limit_pct)

        volume = float(row["volume"])
        is_suspended = _optional_bool(row, "is_suspended", default=False)
        is_tradable = _optional_bool(row, "is_tradable", default=True)
        if volume <= 0:
            is_tradable = False

        return cls(
            date=pd.Timestamp(execution_date),
            symbol=symbol,
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=volume,
            amount=_optional_float(row, "amount"),
            limit_up=float(limit_up),
            limit_down=float(limit_down),
            is_suspended=bool(is_suspended),
            is_tradable=bool(is_tradable),
            asset_type=str(effective_rule.asset_type),
            is_st=bool(is_st),
        )


def resolve_market_rule_for_symbol(rule: MarketRule, symbol: str, *, is_st: bool = False) -> MarketRule:
    profile = get_asset_profile(symbol, asset_type_override=rule.asset_type_override, is_st=is_st)
    schedule = profile.default_fee_schedule
    return replace(
        rule,
        asset_type=profile.asset_type.value,
        price_limit_pct=profile.price_limit_pct if profile.price_limit_pct > 0 else rule.price_limit_pct,
        lot_size=profile.lot_size if profile.lot_size > 0 else rule.lot_size,
        min_commission=schedule.min_commission,
        etf_min_commission=schedule.etf_min_commission,
        stamp_tax_rate=schedule.stamp_tax_rate,
        transfer_fee_rate=schedule.transfer_fee_rate,
    )


def _optional_float(row: pd.Series, field: str) -> float | None:
    if field not in row.index or pd.isna(row[field]):
        return None
    return float(row[field])


def _optional_bool(row: pd.Series, field: str, *, default: bool) -> bool:
    if field not in row.index or pd.isna(row[field]):
        return default
    value = row[field]
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "是", "停牌", "不可交易", "st", "*st"}
    return bool(value)

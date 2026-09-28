from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from src.market.instruments import normalize_market_symbol, market_for_symbol, INDEX_MARKETS
from src.market.fees import ETF_FEE_SCHEDULE, STOCK_FEE_SCHEDULE, FeeSchedule


class AssetType(str, Enum):
    ETF = "etf"
    STOCK = "stock"
    INDEX = "index"
    FUTURE = "future"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class AssetProfile:
    asset_type: AssetType
    settlement: str
    price_limit_pct: float
    lot_size: int
    allow_st: bool
    default_fee_schedule: FeeSchedule
    tradable: bool = True


COMMON_INDEX_SYMBOLS = {
    "000001",
    "000016",
    "000300",
    "000905",
    "000852",
    "399001",
    "399006",
}


def normalize_symbol(symbol: str) -> str:
    return normalize_market_symbol(symbol)


def get_asset_type(symbol: str) -> AssetType:
    code = normalize_symbol(symbol)
    if code in INDEX_MARKETS:
        return AssetType.INDEX
    if market_for_symbol(code) in {"HK", "US"}:
        return AssetType.ETF if code in {"SPY", "QQQ", "VTI", "VOO", "IWM", "DIA"} else AssetType.STOCK
    if code in COMMON_INDEX_SYMBOLS:
        return AssetType.INDEX
    if len(code) == 6 and code.startswith(("51", "15", "16", "18")):
        return AssetType.ETF
    if len(code) == 6 and code.startswith(("6", "0", "3")):
        return AssetType.STOCK
    return AssetType.UNKNOWN


def get_asset_profile(symbol: str, *, asset_type_override: str | AssetType | None = "auto", is_st: bool = False) -> AssetProfile:
    asset_type = _resolve_asset_type(symbol, asset_type_override)
    st_flag = bool(is_st or is_st_symbol(symbol))
    if market_for_symbol(symbol) in {"HK", "US"} and asset_type != AssetType.INDEX:
        # Overseas execution constraints are not modelled by the CN rule set.
        return AssetProfile(asset_type=asset_type, settlement="T+0", price_limit_pct=0.0,
                            lot_size=0, allow_st=False,
                            default_fee_schedule=FeeSchedule(min_commission=0.0, stamp_tax_rate=0.0, transfer_fee_rate=0.0))
    if asset_type == AssetType.STOCK:
        return AssetProfile(
            asset_type=AssetType.STOCK,
            settlement="T+1",
            price_limit_pct=_stock_price_limit(symbol, is_st=st_flag),
            lot_size=100,
            allow_st=False,
            default_fee_schedule=STOCK_FEE_SCHEDULE,
            tradable=True,
        )
    if asset_type == AssetType.INDEX:
        return AssetProfile(
            asset_type=AssetType.INDEX,
            settlement="benchmark",
            price_limit_pct=0.0,
            lot_size=0,
            allow_st=False,
            default_fee_schedule=FeeSchedule(commission_rate=0.0, min_commission=0.0, stamp_tax_rate=0.0, transfer_fee_rate=0.0),
            tradable=False,
        )
    if asset_type == AssetType.FUTURE:
        return AssetProfile(
            asset_type=AssetType.FUTURE,
            settlement="T+0",
            price_limit_pct=0.0,
            lot_size=1,
            allow_st=False,
            default_fee_schedule=FeeSchedule(commission_rate=0.0, min_commission=0.0, stamp_tax_rate=0.0, transfer_fee_rate=0.0),
            tradable=False,
        )
    return AssetProfile(
        asset_type=AssetType.ETF,
        settlement="T+0",
        price_limit_pct=0.10,
        lot_size=100,
        allow_st=False,
        default_fee_schedule=ETF_FEE_SCHEDULE,
        tradable=True,
    )


def is_st_symbol(symbol: str) -> bool:
    text = str(symbol).strip().upper()
    return text.startswith(("ST", "*ST")) and normalize_symbol(text).isdigit()


def is_t1_sell_blocked(
    *,
    symbol: str,
    execution_date: str,
    last_buy_dates: dict[str, str],
    asset_type_override: str | AssetType | None = "auto",
    calendar: Any | None = None,
) -> bool:
    if market_for_symbol(symbol) in {"HK", "US"}:
        return False
    profile = get_asset_profile(symbol, asset_type_override=asset_type_override)
    if profile.settlement != "T+1":
        return False
    last_buy_date = last_buy_dates.get(str(symbol))
    if last_buy_date is None:
        return False
    if calendar is None:
        from src.data.calendar import TradingCalendar

        calendar = TradingCalendar(auto_fetch=False)
    trading_calendar = calendar
    first_sell_date = trading_calendar.next_trading_day(last_buy_date)
    return str(execution_date) < first_sell_date.isoformat()


def _resolve_asset_type(symbol: str, override: str | AssetType | None) -> AssetType:
    if isinstance(override, AssetType):
        return override
    text = str(override or "auto").strip().lower()
    if text and text not in {"auto", "detect", "automatic"}:
        try:
            return AssetType(text)
        except ValueError:
            return AssetType.UNKNOWN
    detected = get_asset_type(symbol)
    return AssetType.ETF if detected == AssetType.UNKNOWN else detected


def _stock_price_limit(symbol: str, *, is_st: bool) -> float:
    if is_st:
        return 0.05
    code = normalize_symbol(symbol)
    if code.startswith(("30", "68")):
        return 0.20
    return 0.10

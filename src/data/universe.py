from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence
import json

import pandas as pd

from src.config import UNIVERSE_DIR
from src.market.asset_type import AssetType, get_asset_type, is_st_symbol


UNIVERSE_REGISTRY_FILENAME = "universe_registry.json"
UNIVERSE_REGISTRY_PATH = UNIVERSE_DIR / UNIVERSE_REGISTRY_FILENAME

UNIVERSE_REGISTRY_COLUMNS = [
    "symbol",
    "exchange",
    "list_date",
    "delist_date",
    "average_volume",
    "max_suspension_days",
    "notes",
    "status",
    "asset_type",
    "is_st",
]


@dataclass(frozen=True)
class UniverseSymbol:
    symbol: str
    exchange: str = ""
    list_date: str | None = None
    delist_date: str | None = None
    average_volume: float | None = None
    max_suspension_days: int | None = None
    notes: str = ""
    status: str = "active"
    asset_type: str | None = None
    is_st: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "symbol": str(self.symbol),
            "exchange": str(self.exchange or ""),
            "list_date": _date_text(self.list_date),
            "delist_date": _date_text(self.delist_date),
            "average_volume": _number_or_none(self.average_volume),
            "max_suspension_days": _int_or_none(self.max_suspension_days),
            "notes": str(self.notes or ""),
            "status": str(self.status or "active"),
            "asset_type": str(self.asset_type or get_asset_type(self.symbol).value),
            "is_st": bool(self.is_st or _st_from_fields(self.symbol, self.status, self.notes, self.metadata)),
        }
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        return payload


class UniverseProvider:
    """Lightweight local universe manager for static or dynamic candidate pools."""

    mode = "universe_provider"

    def __init__(
        self,
        records: pd.DataFrame | Sequence[Mapping[str, Any]] | None = None,
        *,
        base_symbols: Sequence[str] | None = None,
        exchange: str | None = None,
        listed_after: date | str | None = None,
        listed_before: date | str | None = None,
        min_average_volume: float | None = None,
        max_suspension_days: int = 20,
        asset_type: str | None = None,
        include_st: bool = False,
        name: str = "universe_provider",
    ) -> None:
        self.name = str(name)
        self.base_symbols = _deduplicate([str(symbol).strip() for symbol in (base_symbols or []) if str(symbol).strip()])
        self.exchange = _normalize_text(exchange)
        self.listed_after = _coerce_date(listed_after)
        self.listed_before = _coerce_date(listed_before)
        self.min_average_volume = _number_or_none(min_average_volume)
        self.max_suspension_days = int(max_suspension_days)
        self.asset_type = _normalize_asset_type(asset_type)
        self.include_st = bool(include_st)
        self._records = _normalize_records(records)
        if not self.base_symbols and not self._records.empty and "symbol" in self._records.columns:
            self.base_symbols = _deduplicate(self._records["symbol"].astype(str).tolist())

    def get_tradable_symbols(
        self,
        current_date: date | str | pd.Timestamp,
        *,
        market_data: Mapping[str, pd.DataFrame] | None = None,
        symbols: Sequence[str] | None = None,
        asset_type: str | AssetType | None = None,
    ) -> list[str]:
        current_ts = pd.Timestamp(current_date).normalize()
        candidates = _deduplicate([str(symbol).strip() for symbol in (symbols or self.base_symbols or self.symbols()) if str(symbol).strip()])
        tradable: list[str] = []
        for symbol in candidates:
            record = self._record_for(symbol)
            if not self._passes_date_filters(record, current_ts):
                continue
            if not self._passes_meta_filters(record, current_ts, market_data=market_data, symbol=symbol, asset_type=asset_type):
                continue
            tradable.append(symbol)
        return tradable

    def get_forced_sell_symbols(
        self,
        current_date: date | str | pd.Timestamp,
        *,
        market_data: Mapping[str, pd.DataFrame] | None = None,
        symbols: Sequence[str] | None = None,
    ) -> list[str]:
        current_ts = pd.Timestamp(current_date).normalize()
        candidates = _deduplicate([str(symbol).strip() for symbol in (symbols or self.base_symbols or self.symbols()) if str(symbol).strip()])
        forced: list[str] = []
        for symbol in candidates:
            record = self._record_for(symbol)
            delist_date = _coerce_date(record.delist_date)
            if delist_date is None:
                continue
            next_date = self._next_market_date(symbol, current_ts, market_data)
            if next_date is None:
                continue
            if pd.Timestamp(next_date).normalize() == delist_date:
                forced.append(symbol)
        return forced

    def mark_delisted(self, symbol: str, delist_date: date | str, *, notes: str = "") -> None:
        record = self._record_for(symbol)
        updated = {
            **record.to_dict(),
            "delist_date": _date_text(delist_date),
            "status": "delisted",
            "notes": notes or record.notes,
        }
        self._records = _merge_record(self._records, updated)
        if symbol not in self.base_symbols:
            self.base_symbols.append(symbol)

    def add_or_update_record(self, record: Mapping[str, Any] | UniverseSymbol) -> None:
        normalized = _normalize_record(record)
        self._records = _merge_record(self._records, normalized)
        symbol = str(normalized["symbol"])
        if symbol not in self.base_symbols:
            self.base_symbols.append(symbol)

    def get_record(self, symbol: str) -> UniverseSymbol:
        return self._record_for(symbol)

    def symbols(self) -> list[str]:
        if self._records.empty or "symbol" not in self._records.columns:
            return list(self.base_symbols)
        return _deduplicate(self._records["symbol"].astype(str).tolist())

    def to_frame(self) -> pd.DataFrame:
        if self._records.empty:
            return pd.DataFrame(columns=UNIVERSE_REGISTRY_COLUMNS)
        frame = self._records.copy()
        return frame.reindex(columns=[*UNIVERSE_REGISTRY_COLUMNS, *[column for column in frame.columns if column not in UNIVERSE_REGISTRY_COLUMNS]])

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "name": self.name,
            "base_symbols": list(self.base_symbols),
            "filters": {
                "exchange": self.exchange,
                "listed_after": _date_text(self.listed_after),
                "listed_before": _date_text(self.listed_before),
                "min_average_volume": self.min_average_volume,
                "max_suspension_days": self.max_suspension_days,
                "asset_type": self.asset_type,
                "include_st": self.include_st,
            },
            "records": self.to_frame().to_dict(orient="records"),
        }

    def summary(self) -> dict[str, Any]:
        frame = self.to_frame()
        return {
            "mode": self.mode,
            "name": self.name,
            "base_symbols": list(self.base_symbols),
            "record_count": int(len(frame)),
            "delisted_record_count": int(frame["delist_date"].notna().sum()) if "delist_date" in frame.columns and not frame.empty else 0,
            "filters": self.to_dict()["filters"],
        }

    def _record_for(self, symbol: str) -> UniverseSymbol:
        symbol = str(symbol).strip()
        if self._records.empty or "symbol" not in self._records.columns:
            return UniverseSymbol(symbol=symbol)
        rows = self._records[self._records["symbol"].astype(str) == symbol]
        if rows.empty:
            return UniverseSymbol(symbol=symbol)
        return _record_from_row(rows.iloc[0])

    def _passes_date_filters(self, record: UniverseSymbol, current_ts: pd.Timestamp) -> bool:
        list_date = _coerce_date(record.list_date)
        delist_date = _coerce_date(record.delist_date)
        if list_date is not None and current_ts < list_date:
            return False
        if delist_date is not None and current_ts > delist_date:
            return False
        if self.listed_after is not None and list_date is not None and list_date < self.listed_after:
            return False
        if self.listed_before is not None and list_date is not None and list_date > self.listed_before:
            return False
        return True

    def _passes_meta_filters(
        self,
        record: UniverseSymbol,
        current_ts: pd.Timestamp,
        *,
        market_data: Mapping[str, pd.DataFrame] | None,
        symbol: str,
        asset_type: str | AssetType | None,
    ) -> bool:
        requested_asset_type = _normalize_asset_type(asset_type) or self.asset_type
        record_asset_type = _normalize_asset_type(record.asset_type) or get_asset_type(symbol).value
        if requested_asset_type and record_asset_type != requested_asset_type:
            return False
        if _st_from_record(record) and not self.include_st:
            return False
        if self.exchange:
            record_exchange = _normalize_text(record.exchange)
            if record_exchange and record_exchange != self.exchange:
                return False
        avg_volume = self._average_volume(symbol, current_ts, market_data)
        if self.min_average_volume is not None and avg_volume is not None and avg_volume < self.min_average_volume:
            return False
        threshold = _int_or_none(record.max_suspension_days)
        if threshold is None:
            threshold = self.max_suspension_days
        if market_data and symbol in market_data:
            streak = _current_suspension_streak(market_data[symbol], current_ts)
            if streak > threshold:
                return False
        return True

    def _average_volume(
        self,
        symbol: str,
        current_ts: pd.Timestamp,
        market_data: Mapping[str, pd.DataFrame] | None,
    ) -> float | None:
        if not market_data or symbol not in market_data:
            record = self._record_for(symbol)
            return _number_or_none(record.average_volume)
        frame = market_data[symbol]
        if frame is None or frame.empty or "volume" not in frame.columns:
            return None
        history = frame.loc[frame.index <= current_ts]
        if history.empty:
            return None
        volumes = pd.to_numeric(history["volume"], errors="coerce").dropna()
        if volumes.empty:
            return None
        return float(volumes.mean())

    def _next_market_date(
        self,
        symbol: str,
        current_ts: pd.Timestamp,
        market_data: Mapping[str, pd.DataFrame] | None,
    ) -> pd.Timestamp | None:
        if not market_data or symbol not in market_data:
            return None
        frame = market_data[symbol]
        if frame is None or frame.empty:
            return None
        future_dates = frame.index[frame.index > current_ts]
        if len(future_dates) == 0:
            return None
        return pd.Timestamp(future_dates[0]).normalize()


class StaticUniverseProvider(UniverseProvider):
    mode = "static"

    def __init__(self, symbols: Sequence[str], **kwargs: Any) -> None:
        super().__init__(records=[{"symbol": symbol} for symbol in symbols], base_symbols=symbols, **kwargs)


class DynamicUniverseProvider(UniverseProvider):
    mode = "dynamic"

    def __init__(
        self,
        records: pd.DataFrame | Sequence[Mapping[str, Any]] | None = None,
        *,
        base_symbols: Sequence[str] | None = None,
        exchange: str | None = None,
        listed_after: date | str | None = None,
        listed_before: date | str | None = None,
        min_average_volume: float | None = None,
        max_suspension_days: int = 20,
        asset_type: str | None = None,
        include_st: bool = False,
        name: str = "dynamic_universe",
    ) -> None:
        super().__init__(
            records=records,
            base_symbols=base_symbols,
            exchange=exchange,
            listed_after=listed_after,
            listed_before=listed_before,
            min_average_volume=min_average_volume,
            max_suspension_days=max_suspension_days,
            asset_type=asset_type,
            include_st=include_st,
            name=name,
        )


def load_universe_registry(path: Path | str = UNIVERSE_REGISTRY_PATH) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=UNIVERSE_REGISTRY_COLUMNS)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"universe registry 读取失败: {path.name}: {exc}") from exc
    if isinstance(payload, dict) and "records" in payload:
        payload = payload["records"]
    if payload is None:
        return pd.DataFrame(columns=UNIVERSE_REGISTRY_COLUMNS)
    if isinstance(payload, Mapping):
        payload = [payload]
    if not isinstance(payload, list):
        raise ValueError(f"universe registry 必须是 JSON object/list: {path.name}")
    frame = pd.DataFrame(payload)
    return _normalize_records(frame)


def save_universe_registry(records: pd.DataFrame | Sequence[Mapping[str, Any]] | Mapping[str, Any], path: Path | str = UNIVERSE_REGISTRY_PATH) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = _normalize_records(records)
    payload = frame.to_dict(orient="records")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def upsert_universe_registry_record(record: Mapping[str, Any] | UniverseSymbol, path: Path | str = UNIVERSE_REGISTRY_PATH) -> Path:
    frame = load_universe_registry(path)
    updated = _merge_record(frame, _normalize_record(record))
    return save_universe_registry(updated, path)


def delete_universe_registry_record(symbol: str, path: Path | str = UNIVERSE_REGISTRY_PATH) -> int:
    symbol = str(symbol or "").strip()
    if not symbol:
        raise ValueError("symbol 不能为空")
    frame = load_universe_registry(path)
    if frame.empty or "symbol" not in frame.columns:
        save_universe_registry(frame, path)
        return 0
    before = len(frame)
    updated = frame[frame["symbol"].astype(str) != symbol].reset_index(drop=True)
    save_universe_registry(updated, path)
    return int(before - len(updated))


def build_universe_provider(
    *,
    universe_mode: str | None,
    base_symbols: Sequence[str],
    universe_config: Mapping[str, Any] | None = None,
    registry_path: Path | str = UNIVERSE_REGISTRY_PATH,
) -> UniverseProvider | None:
    mode = str(universe_mode or "manual").strip().lower()
    if mode in {"", "manual", "none", "off"}:
        return None

    config = universe_config if isinstance(universe_config, Mapping) else {}
    filters = config.get("filters") if isinstance(config.get("filters"), Mapping) else {}
    records = config.get("records")
    if records is None:
        try:
            records = load_universe_registry(registry_path)
        except Exception:
            records = None
    provider = UniverseProvider(
        records=records,
        base_symbols=base_symbols,
        exchange=filters.get("exchange"),
        listed_after=filters.get("listed_after"),
        listed_before=filters.get("listed_before"),
        min_average_volume=filters.get("min_average_volume"),
        max_suspension_days=int(filters.get("max_suspension_days") or 20),
        asset_type=filters.get("asset_type"),
        include_st=bool(filters.get("include_st", False)),
        name=str(config.get("name") or "universe_provider"),
    )
    return provider


def build_survivorship_warnings(
    symbols: Sequence[str],
    start_date: date | str,
    end_date: date | str,
    provider: UniverseProvider | None = None,
    *,
    market_data: Mapping[str, pd.DataFrame] | None = None,
) -> list[str]:
    provider = provider or UniverseProvider(base_symbols=symbols)
    start_ts = pd.Timestamp(start_date).normalize()
    end_ts = pd.Timestamp(end_date).normalize()
    warnings: list[str] = []
    for symbol in _deduplicate([str(symbol).strip() for symbol in symbols if str(symbol).strip()]):
        record = provider.get_record(symbol)
        list_date = _coerce_date(record.list_date)
        delist_date = _coerce_date(record.delist_date)
        if list_date is not None and list_date > start_ts:
            warnings.append(f"{symbol} 上市日期晚于回测开始日期 {start_ts:%Y-%m-%d}，存在幸存者偏差。")
        if delist_date is not None and start_ts <= delist_date <= end_ts:
            warnings.append(f"{symbol} 在回测期间退市于 {delist_date:%Y-%m-%d}，后续将从可交易池中移除。")
        threshold = _int_or_none(record.max_suspension_days)
        if threshold is None:
            threshold = provider.max_suspension_days
        if market_data and symbol in market_data:
            streak = _current_suspension_streak(market_data[symbol], end_ts)
            if streak > threshold:
                warnings.append(f"{symbol} 连续停牌 {streak} 个交易日，超过阈值 {threshold} 天。")
    return _deduplicate(warnings)


def _normalize_records(records: pd.DataFrame | Sequence[Mapping[str, Any]] | None) -> pd.DataFrame:
    if records is None:
        return pd.DataFrame(columns=UNIVERSE_REGISTRY_COLUMNS)
    if isinstance(records, pd.DataFrame):
        frame = records.copy()
    else:
        frame = pd.DataFrame(list(records))
    if frame.empty:
        return pd.DataFrame(columns=UNIVERSE_REGISTRY_COLUMNS)

    result = frame.copy()
    if "symbol" not in result.columns:
        if result.replace("", pd.NA).dropna(how="all").empty:
            return pd.DataFrame(columns=UNIVERSE_REGISTRY_COLUMNS)
        raise ValueError("universe registry 缺少 symbol 字段")
    result["symbol"] = result["symbol"].astype(str).str.strip()
    for column in ["exchange", "notes", "status"]:
        if column not in result.columns:
            result[column] = ""
        result[column] = result[column].fillna("").astype(str)
    result["status"] = result["status"].replace("", "active")
    if "asset_type" not in result.columns:
        result["asset_type"] = result["symbol"].apply(lambda symbol: get_asset_type(str(symbol)).value)
    result["asset_type"] = result["asset_type"].fillna("").astype(str).apply(lambda value: _normalize_asset_type(value) or "")
    if "is_st" not in result.columns:
        result["is_st"] = False
    result["is_st"] = result.apply(lambda row: bool(_bool_value(row.get("is_st")) or _st_from_fields(row.get("symbol"), row.get("status"), row.get("notes"), row.to_dict())), axis=1)
    for column in ["list_date", "delist_date"]:
        if column not in result.columns:
            result[column] = None
        result[column] = result[column].apply(_date_text)
    if "average_volume" not in result.columns:
        result["average_volume"] = None
    result["average_volume"] = result["average_volume"].apply(_number_or_none)
    if "max_suspension_days" not in result.columns:
        result["max_suspension_days"] = None
    result["max_suspension_days"] = result["max_suspension_days"].apply(_int_or_none)
    result = result[result["symbol"] != ""].drop_duplicates(subset=["symbol"], keep="last")
    ordered: list[str] = []
    for column in [*UNIVERSE_REGISTRY_COLUMNS, *result.columns]:
        if column in result.columns and column not in ordered:
            ordered.append(column)
    return result[ordered].reset_index(drop=True)


def _normalize_record(record: Mapping[str, Any] | UniverseSymbol) -> dict[str, Any]:
    if isinstance(record, UniverseSymbol):
        return record.to_dict()
    if not isinstance(record, Mapping):
        raise TypeError(f"unsupported universe record type: {type(record)!r}")
    payload = {
        "symbol": str(record.get("symbol") or "").strip(),
        "exchange": str(record.get("exchange") or "").strip(),
        "list_date": _date_text(record.get("list_date")),
        "delist_date": _date_text(record.get("delist_date")),
        "average_volume": _number_or_none(record.get("average_volume")),
        "max_suspension_days": _int_or_none(record.get("max_suspension_days")),
        "notes": str(record.get("notes") or "").strip(),
        "status": str(record.get("status") or "active").strip() or "active",
        "asset_type": _normalize_asset_type(record.get("asset_type")) or get_asset_type(str(record.get("symbol") or "")).value,
        "is_st": bool(_bool_value(record.get("is_st")) or _st_from_fields(record.get("symbol"), record.get("status"), record.get("notes"), record)),
    }
    return payload


def _record_from_row(row: pd.Series) -> UniverseSymbol:
    metadata = row.to_dict()
    return UniverseSymbol(
        symbol=str(metadata.get("symbol") or ""),
        exchange=str(metadata.get("exchange") or ""),
        list_date=_date_text(metadata.get("list_date")),
        delist_date=_date_text(metadata.get("delist_date")),
        average_volume=_number_or_none(metadata.get("average_volume")),
        max_suspension_days=_int_or_none(metadata.get("max_suspension_days")),
        notes=str(metadata.get("notes") or ""),
        status=str(metadata.get("status") or "active"),
        asset_type=_normalize_asset_type(metadata.get("asset_type")) or get_asset_type(str(metadata.get("symbol") or "")).value,
        is_st=bool(_bool_value(metadata.get("is_st")) or _st_from_fields(metadata.get("symbol"), metadata.get("status"), metadata.get("notes"), metadata)),
        metadata={key: value for key, value in metadata.items() if key not in UNIVERSE_REGISTRY_COLUMNS},
    )


def _merge_record(frame: pd.DataFrame, record: Mapping[str, Any]) -> pd.DataFrame:
    updated = _normalize_record(record)
    if frame.empty:
        return _normalize_records([updated])
    result = frame.copy()
    if "symbol" not in result.columns:
        result["symbol"] = ""
    mask = result["symbol"].astype(str) == str(updated["symbol"])
    if mask.any():
        for key, value in updated.items():
            result.loc[mask, key] = value
    else:
        result = pd.concat([result, pd.DataFrame([updated])], ignore_index=True)
    return _normalize_records(result)


def _current_suspension_streak(frame: pd.DataFrame, current_ts: pd.Timestamp) -> int:
    if frame is None or frame.empty:
        return 0
    history = frame.loc[frame.index <= current_ts]
    if history.empty:
        return 0
    suspended = pd.Series(False, index=history.index)
    if "is_suspended" in history.columns:
        suspended = suspended | history["is_suspended"].fillna(False).astype(bool)
    if "is_tradable" in history.columns:
        suspended = suspended | (~history["is_tradable"].fillna(True).astype(bool))
    if "volume" in history.columns:
        suspended = suspended | (pd.to_numeric(history["volume"], errors="coerce").fillna(0) <= 0)
    streak = 0
    for value in reversed(suspended.tolist()):
        if value:
            streak += 1
            continue
        break
    return int(streak)


def _coerce_date(value: date | str | pd.Timestamp | None) -> pd.Timestamp | None:
    if value is None or value == "":
        return None
    try:
        return pd.Timestamp(value).normalize()
    except Exception:
        return None


def _date_text(value: date | str | pd.Timestamp | None) -> str | None:
    ts = _coerce_date(value)
    if ts is None:
        return None
    return ts.strftime("%Y-%m-%d")


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return text


def _normalize_asset_type(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip().lower()
    if not text or text in {"auto", "all", "any", "none"}:
        return ""
    try:
        return AssetType(text).value
    except ValueError:
        return text


def _bool_value(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "是", "st", "*st"}
    return bool(value)


def _st_from_record(record: UniverseSymbol) -> bool:
    return bool(record.is_st or _st_from_fields(record.symbol, record.status, record.notes, record.metadata))


def _st_from_fields(symbol: Any, status: Any, notes: Any, metadata: Mapping[str, Any] | None = None) -> bool:
    if is_st_symbol(str(symbol or "")):
        return True
    status_text = str(status or "").strip().lower()
    notes_text = str(notes or "").strip().lower()
    if status_text in {"st", "*st", "special_treatment", "特别处理"}:
        return True
    if notes_text in {"st", "*st"} or "特别处理" in notes_text:
        return True
    if metadata and _bool_value(metadata.get("is_st")):
        return True
    return False


def _number_or_none(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _int_or_none(value: Any) -> int | None:
    numeric = _number_or_none(value)
    if numeric is None:
        return None
    return int(numeric)


def _deduplicate(values: Sequence[str]) -> list[str]:
    deduped: list[str] = []
    for value in values:
        if value and value not in deduped:
            deduped.append(value)
    return deduped

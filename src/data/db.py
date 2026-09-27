from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator
import hashlib
import json
import uuid

import duckdb
import pandas as pd

from src.config import CACHE_DIR, DATA_DIR
from src.data.cleaning import OPTIONAL_OHLCV_FIELDS, clean_ohlcv_frame, validate_ohlcv_frame


MARKET_DB_FILENAME = "market.duckdb"
MARKET_DB_PATH = DATA_DIR / MARKET_DB_FILENAME
EXTRA_DAILY_FIELDS = [field for field in OPTIONAL_OHLCV_FIELDS if field != "amount"]


@dataclass(frozen=True)
class MarketVersionRecord:
    version_id: str
    symbol: str
    provider: str
    adjust: str
    start_date: str
    end_date: str
    row_count: int
    fetched_at: datetime
    checksum: str
    updated_at: datetime
    byte_size_bytes: int


class MarketDB:
    """DuckDB-backed market data cache and version store."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = get_market_db_path(db_path=db_path)

    def ensure_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._raw_connect() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS data_versions (
                    version_id VARCHAR PRIMARY KEY,
                    symbol VARCHAR NOT NULL,
                    provider VARCHAR NOT NULL,
                    adjust VARCHAR NOT NULL,
                    start_date VARCHAR NOT NULL,
                    end_date VARCHAR NOT NULL,
                    row_count BIGINT NOT NULL,
                    fetched_at TIMESTAMP NOT NULL,
                    checksum VARCHAR NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    byte_size_bytes BIGINT NOT NULL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS ohlcv (
                    version_id VARCHAR NOT NULL,
                    date TIMESTAMP NOT NULL,
                    symbol VARCHAR NOT NULL,
                    open DOUBLE NOT NULL,
                    high DOUBLE NOT NULL,
                    low DOUBLE NOT NULL,
                    close DOUBLE NOT NULL,
                    volume DOUBLE NOT NULL,
                    amount DOUBLE,
                    provider VARCHAR NOT NULL,
                    adjust VARCHAR NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                )
                """
            )
            existing_columns = {row[1] for row in con.execute("PRAGMA table_info('ohlcv')").fetchall()}
            for field in EXTRA_DAILY_FIELDS:
                if field not in existing_columns:
                    sql_type = "BOOLEAN" if field.startswith("is_") else "DOUBLE"
                    con.execute(f"ALTER TABLE ohlcv ADD COLUMN {field} {sql_type}")
            con.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_data_versions_unique ON data_versions(symbol, provider, adjust, start_date, end_date, checksum)"
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_data_versions_symbol ON data_versions(symbol, provider, adjust)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_ohlcv_lookup ON ohlcv(version_id, date)")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS factor_values (
                    date TIMESTAMP NOT NULL,
                    symbol VARCHAR NOT NULL,
                    factor_id VARCHAR NOT NULL,
                    value DOUBLE,
                    params_hash VARCHAR NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                )
                """
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_factor_values_lookup ON factor_values(factor_id, params_hash, date, symbol)"
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS fundamentals (
                    symbol VARCHAR NOT NULL,
                    date TIMESTAMP NOT NULL,
                    pe_ttm DOUBLE,
                    pb DOUBLE,
                    market_cap DOUBLE,
                    circulating_cap DOUBLE,
                    provider VARCHAR NOT NULL,
                    fetched_at TIMESTAMP NOT NULL,
                    available_at TIMESTAMP NOT NULL
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_fundamentals_lookup ON fundamentals(symbol, date, available_at)")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS industry_mapping (
                    symbol VARCHAR NOT NULL,
                    industry_code VARCHAR,
                    industry_name VARCHAR NOT NULL,
                    effective_date TIMESTAMP NOT NULL,
                    provider VARCHAR NOT NULL,
                    fetched_at TIMESTAMP NOT NULL
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_industry_mapping_lookup ON industry_mapping(symbol, effective_date)")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS external_signals (
                    date TIMESTAMP NOT NULL,
                    symbol VARCHAR,
                    signal_type VARCHAR NOT NULL,
                    value DOUBLE NOT NULL,
                    confidence DOUBLE NOT NULL,
                    source VARCHAR NOT NULL,
                    metadata_json VARCHAR NOT NULL,
                    created_at TIMESTAMP NOT NULL
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_external_signals_lookup ON external_signals(date, symbol, signal_type, source)")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS intraday_bars (
                    symbol VARCHAR NOT NULL,
                    timestamp TIMESTAMP NOT NULL,
                    open DOUBLE NOT NULL,
                    high DOUBLE NOT NULL,
                    low DOUBLE NOT NULL,
                    close DOUBLE NOT NULL,
                    volume DOUBLE NOT NULL,
                    amount DOUBLE,
                    bar_interval VARCHAR NOT NULL
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_intraday_bars_lookup ON intraday_bars(symbol, bar_interval, timestamp)")

    def list_versions(self) -> pd.DataFrame:
        try:
            with self._connect() as con:
                frame = con.execute(
                    """
                    SELECT
                        version_id,
                        symbol,
                        provider,
                        adjust,
                        start_date,
                        end_date,
                        row_count,
                        fetched_at,
                        checksum,
                        updated_at,
                        byte_size_bytes
                    FROM data_versions
                    ORDER BY updated_at DESC, fetched_at DESC, symbol, provider, adjust
                    """
                ).fetchdf()
        except Exception as exc:  # noqa: BLE001
            raise MarketDBError(f"读取市场版本索引失败: {exc}") from exc
        return self._normalize_versions_frame(frame)

    def get_version(self, version_id: str) -> dict[str, Any] | None:
        try:
            with self._connect() as con:
                frame = con.execute(
                    """
                    SELECT
                        version_id,
                        symbol,
                        provider,
                        adjust,
                        start_date,
                        end_date,
                        row_count,
                        fetched_at,
                        checksum,
                        updated_at,
                        byte_size_bytes
                    FROM data_versions
                    WHERE version_id = ?
                    """,
                    [str(version_id)],
                ).fetchdf()
        except Exception as exc:  # noqa: BLE001
            raise MarketDBError(f"读取市场版本失败: {exc}") from exc
        if frame.empty:
            return None
        return self._normalize_versions_frame(frame).iloc[0].to_dict()

    def find_covering_version(
        self,
        symbol: str,
        provider: str,
        adjust: str,
        start_date: pd.Timestamp | str,
        end_date: pd.Timestamp | str,
    ) -> dict[str, Any] | None:
        start_text = _date_text(start_date)
        end_text = _date_text(end_date)
        try:
            with self._connect() as con:
                frame = con.execute(
                    """
                    SELECT
                        version_id,
                        symbol,
                        provider,
                        adjust,
                        start_date,
                        end_date,
                        row_count,
                        fetched_at,
                        checksum,
                        updated_at,
                        byte_size_bytes
                    FROM data_versions
                    WHERE symbol = ?
                      AND provider = ?
                      AND adjust = ?
                      AND start_date <= ?
                      AND end_date >= ?
                    ORDER BY updated_at DESC, fetched_at DESC
                    LIMIT 1
                    """,
                    [str(symbol), str(provider), str(adjust), start_text, end_text],
                ).fetchdf()
        except Exception as exc:  # noqa: BLE001
            raise MarketDBError(f"查询市场缓存版本失败: {exc}") from exc
        if frame.empty:
            return None
        return self._normalize_versions_frame(frame).iloc[0].to_dict()

    def load_frame_for_version(
        self,
        version_id: str,
        *,
        start_date: pd.Timestamp | str | None = None,
        end_date: pd.Timestamp | str | None = None,
    ) -> pd.DataFrame:
        sql = [
            """
            SELECT
                date,
                symbol,
                open,
                high,
                low,
                close,
                volume,
                amount,
                provider,
                adjust,
                updated_at,
                amplitude, pct_change, change, turnover_rate, prev_close,
                limit_up, limit_down, is_suspended, is_tradable,
                adj_close, dividends, stock_splits, capital_gains,
                raw_open, raw_high, raw_low, raw_close
            FROM ohlcv
            WHERE version_id = ?
            """
        ]
        params: list[Any] = [str(version_id)]
        if start_date is not None:
            sql.append("AND date >= ?")
            params.append(pd.Timestamp(start_date).to_pydatetime())
        if end_date is not None:
            sql.append("AND date <= ?")
            params.append(pd.Timestamp(end_date).to_pydatetime())
        sql.append("ORDER BY date")
        query = "\n".join(sql)
        try:
            with self._connect() as con:
                frame = con.execute(query, params).fetchdf()
        except Exception as exc:  # noqa: BLE001
            raise MarketDBError(f"读取市场缓存行情失败: {exc}") from exc
        if frame.empty:
            return pd.DataFrame()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame = frame.dropna(subset=["date"]).sort_values("date")
        frame = frame.set_index("date")
        frame.index = pd.DatetimeIndex(frame.index)
        frame.index.name = "date"
        frame = frame.drop(columns=[field for field in EXTRA_DAILY_FIELDS if frame[field].isna().all()])
        return validate_ohlcv_frame(frame)

    def load_history(
        self,
        symbol: str,
        provider: str,
        adjust: str,
        start_date: pd.Timestamp | str,
        end_date: pd.Timestamp | str,
    ) -> pd.DataFrame | None:
        version = self.find_covering_version(symbol, provider, adjust, start_date, end_date)
        if not version:
            return None
        frame = self.load_frame_for_version(
            str(version["version_id"]),
            start_date=start_date,
            end_date=end_date,
        )
        if frame.empty:
            return None
        return frame

    def upsert_frame(
        self,
        frame: pd.DataFrame,
        *,
        symbol: str,
        provider: str,
        adjust: str,
        fetched_at: datetime | None = None,
    ) -> str:
        normalized = validate_ohlcv_frame(frame)
        prepared = normalized.reset_index().copy()
        if "amount" not in prepared.columns:
            prepared["amount"] = 0.0
        for field in EXTRA_DAILY_FIELDS:
            if field not in prepared.columns:
                prepared[field] = None
        prepared["symbol"] = str(symbol)
        prepared["provider"] = str(provider)
        prepared["adjust"] = str(adjust)
        prepared["updated_at"] = fetched_at or datetime.now()
        prepared["date"] = pd.to_datetime(prepared["date"], errors="coerce")
        prepared["amount"] = pd.to_numeric(prepared["amount"], errors="coerce").fillna(0.0)
        prepared = prepared[
            [
                "date",
                "symbol",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "amount",
                *EXTRA_DAILY_FIELDS,
                "provider",
                "adjust",
                "updated_at",
            ]
        ].copy()
        prepared["open"] = pd.to_numeric(prepared["open"], errors="coerce")
        prepared["high"] = pd.to_numeric(prepared["high"], errors="coerce")
        prepared["low"] = pd.to_numeric(prepared["low"], errors="coerce")
        prepared["close"] = pd.to_numeric(prepared["close"], errors="coerce")
        prepared["volume"] = pd.to_numeric(prepared["volume"], errors="coerce")

        checksum_frame = normalized.reset_index().copy()
        if "amount" not in checksum_frame.columns:
            checksum_frame["amount"] = 0.0
        checksum_frame["amount"] = pd.to_numeric(checksum_frame["amount"], errors="coerce").fillna(0.0)
        checksum_frame = checksum_frame[["date", "open", "high", "low", "close", "volume", "amount", *[field for field in EXTRA_DAILY_FIELDS if field in checksum_frame]]].copy()
        checksum_frame["date"] = pd.to_datetime(checksum_frame["date"], errors="coerce")
        payload_csv = checksum_frame.to_csv(index=False).encode("utf-8")
        checksum = hashlib.sha256(payload_csv).hexdigest()
        byte_size_bytes = len(payload_csv)
        start_date = _date_text(prepared["date"].min())
        end_date = _date_text(prepared["date"].max())
        row_count = int(len(prepared))
        fetched_at_value = fetched_at or datetime.now()
        version_id = self._existing_version_id(symbol, provider, adjust, start_date, end_date, checksum)
        if version_id is None:
            version_id = uuid.uuid4().hex
            record = MarketVersionRecord(
                version_id=version_id,
                symbol=str(symbol),
                provider=str(provider),
                adjust=str(adjust),
                start_date=start_date,
                end_date=end_date,
                row_count=row_count,
                fetched_at=fetched_at_value,
                checksum=checksum,
                updated_at=fetched_at_value,
                byte_size_bytes=byte_size_bytes,
            )
            self._insert_version_record(record)
        else:
            self._update_version_record(
                version_id,
                row_count=row_count,
                fetched_at=fetched_at_value,
                updated_at=fetched_at_value,
                byte_size_bytes=byte_size_bytes,
            )
        prepared["version_id"] = version_id
        self._replace_ohlcv_rows(version_id, prepared)
        return version_id

    def delete_symbol(self, symbol: str) -> int:
        if not self.db_path.exists():
            return 0
        with self._connect() as con:
            version_ids = [row[0] for row in con.execute("SELECT version_id FROM data_versions WHERE symbol = ?", [str(symbol)]).fetchall()]
            if not version_ids:
                return 0
            placeholders = ",".join("?" for _ in version_ids)
            con.execute(f"DELETE FROM ohlcv WHERE version_id IN ({placeholders})", version_ids)
            con.execute("DELETE FROM data_versions WHERE symbol = ?", [str(symbol)])
        return int(len(version_ids))

    def delete_expired(self, ttl_hours: int = 24) -> int:
        if ttl_hours <= 0:
            return self.delete_all()
        cutoff = datetime.now() - timedelta(hours=ttl_hours)
        with self._connect() as con:
            version_ids = [row[0] for row in con.execute("SELECT version_id FROM data_versions WHERE updated_at < ?", [cutoff]).fetchall()]
            if not version_ids:
                return 0
            placeholders = ",".join("?" for _ in version_ids)
            con.execute(f"DELETE FROM ohlcv WHERE version_id IN ({placeholders})", version_ids)
            con.execute("DELETE FROM data_versions WHERE updated_at < ?", [cutoff])
        return int(len(version_ids))

    def delete_all(self) -> int:
        if not self.db_path.exists():
            return 0
        with self._connect() as con:
            version_count = int(con.execute("SELECT COUNT(*) FROM data_versions").fetchone()[0] or 0)
            con.execute("DELETE FROM ohlcv")
            con.execute("DELETE FROM data_versions")
        return version_count

    def version_is_expired(self, version_id: str, ttl_hours: int = 24) -> bool:
        if ttl_hours <= 0:
            return True
        record = self.get_version(version_id)
        if not record:
            return True
        updated_at = pd.to_datetime(record.get("updated_at"), errors="coerce")
        if pd.isna(updated_at):
            return True
        return datetime.now() - updated_at.to_pydatetime() > timedelta(hours=ttl_hours)

    def migrate_legacy_cache_files(self, cache_dir: Path | str = CACHE_DIR) -> list[str]:
        cache_dir = Path(cache_dir)
        warnings_list: list[str] = []
        if not cache_dir.exists():
            return warnings_list
        csv_files = sorted(path for path in cache_dir.iterdir() if path.is_file() and path.suffix.lower() == ".csv")
        if not csv_files:
            return warnings_list
        migrated = 0
        for path in csv_files:
            try:
                raw = pd.read_csv(path)
                frame = clean_ohlcv_frame(raw)
                symbol, provider, adjust = _parse_legacy_cache_name(path)
                fetched_at = datetime.fromtimestamp(path.stat().st_mtime)
                self.upsert_frame(frame, symbol=symbol, provider=provider, adjust=adjust, fetched_at=fetched_at)
                migrated += 1
            except Exception as exc:  # noqa: BLE001 - legacy cache import must not stop other files.
                warnings_list.append(f"{path.name}: {exc}")
        if migrated:
            warnings_list.append(f"migrated_legacy_cache_files:{migrated}")
        return warnings_list

    def store_factor_values(
        self,
        values: pd.Series | pd.DataFrame,
        *,
        factor_id: str,
        params_hash: str,
        date: pd.Timestamp | str | None = None,
        updated_at: datetime | None = None,
    ) -> int:
        prepared = _prepare_factor_values(values, factor_id=factor_id, params_hash=params_hash, date=date, updated_at=updated_at)
        if prepared.empty:
            return 0
        with self._connect() as con:
            for row in prepared[["date", "symbol", "factor_id", "params_hash"]].itertuples(index=False):
                con.execute(
                    """
                    DELETE FROM factor_values
                    WHERE date = ?
                      AND symbol = ?
                      AND factor_id = ?
                      AND params_hash = ?
                    """,
                    [row.date, row.symbol, row.factor_id, row.params_hash],
                )
            con.register("_factor_values", prepared)
            con.execute("INSERT INTO factor_values BY NAME SELECT * FROM _factor_values")
        return int(len(prepared))

    def load_factor_values(
        self,
        factor_id: str,
        params_hash: str,
        *,
        start_date: pd.Timestamp | str | None = None,
        end_date: pd.Timestamp | str | None = None,
    ) -> pd.DataFrame:
        sql = [
            """
            SELECT date, symbol, factor_id, value, params_hash, updated_at
            FROM factor_values
            WHERE factor_id = ?
              AND params_hash = ?
            """
        ]
        params: list[Any] = [str(factor_id), str(params_hash)]
        if start_date is not None:
            sql.append("AND date >= ?")
            params.append(pd.Timestamp(start_date).to_pydatetime())
        if end_date is not None:
            sql.append("AND date <= ?")
            params.append(pd.Timestamp(end_date).to_pydatetime())
        sql.append("ORDER BY date, symbol")
        with self._connect() as con:
            frame = con.execute("\n".join(sql), params).fetchdf()
        if frame.empty:
            return frame
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
        frame["updated_at"] = pd.to_datetime(frame["updated_at"], errors="coerce")
        frame["symbol"] = frame["symbol"].astype(str)
        frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
        return frame.dropna(subset=["date"]).reset_index(drop=True)

    def load_factor_values_for_date(
        self,
        factor_id: str,
        params_hash: str,
        date: pd.Timestamp | str,
    ) -> pd.Series:
        frame = self.load_factor_values(factor_id, params_hash, start_date=date, end_date=date)
        if frame.empty:
            return pd.Series(dtype="float64")
        values = frame.set_index("symbol")["value"].sort_index()
        values.name = pd.Timestamp(date)
        return values

    def delete_factor_values(self, factor_id: str | None = None, params_hash: str | None = None) -> int:
        if not self.db_path.exists():
            return 0
        clauses: list[str] = []
        params: list[Any] = []
        if factor_id is not None:
            clauses.append("factor_id = ?")
            params.append(str(factor_id))
        if params_hash is not None:
            clauses.append("params_hash = ?")
            params.append(str(params_hash))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as con:
            count = int(con.execute(f"SELECT COUNT(*) FROM factor_values{where}", params).fetchone()[0] or 0)
            con.execute(f"DELETE FROM factor_values{where}", params)
        return count

    def upsert_fundamentals(
        self,
        frame: pd.DataFrame,
        *,
        provider: str = "akshare",
        fetched_at: datetime | None = None,
    ) -> int:
        prepared = _prepare_fundamentals(frame, provider=provider, fetched_at=fetched_at)
        if prepared.empty:
            return 0
        with self._connect() as con:
            for row in prepared[["symbol", "date", "provider"]].itertuples(index=False):
                con.execute(
                    "DELETE FROM fundamentals WHERE symbol = ? AND date = ? AND provider = ?",
                    [row.symbol, row.date, row.provider],
                )
            con.register("_fundamentals", prepared)
            con.execute("INSERT INTO fundamentals BY NAME SELECT * FROM _fundamentals")
        return int(len(prepared))

    def load_fundamentals(
        self,
        symbols: list[str] | None = None,
        *,
        start_date: pd.Timestamp | str | None = None,
        end_date: pd.Timestamp | str | None = None,
    ) -> pd.DataFrame:
        sql = [
            """
            SELECT symbol, date, pe_ttm, pb, market_cap, circulating_cap, provider, fetched_at, available_at
            FROM fundamentals
            WHERE 1 = 1
            """
        ]
        params: list[Any] = []
        if symbols:
            placeholders = ",".join("?" for _ in symbols)
            sql.append(f"AND symbol IN ({placeholders})")
            params.extend(str(symbol) for symbol in symbols)
        if start_date is not None:
            sql.append("AND date >= ?")
            params.append(pd.Timestamp(start_date).to_pydatetime())
        if end_date is not None:
            sql.append("AND date <= ?")
            params.append(pd.Timestamp(end_date).to_pydatetime())
        sql.append("ORDER BY symbol, date")
        with self._connect() as con:
            frame = con.execute("\n".join(sql), params).fetchdf()
        return _normalize_fundamentals_frame(frame)

    def latest_fundamentals_as_of(
        self,
        symbols: list[str],
        date: pd.Timestamp | str,
    ) -> pd.DataFrame:
        if not symbols:
            return pd.DataFrame()
        cutoff = pd.Timestamp(date).to_pydatetime()
        placeholders = ",".join("?" for _ in symbols)
        query = f"""
            SELECT symbol, date, pe_ttm, pb, market_cap, circulating_cap, provider, fetched_at, available_at
            FROM (
                SELECT *,
                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC, available_at DESC) AS rn
                FROM fundamentals
                WHERE symbol IN ({placeholders})
                  AND date <= ?
                  AND available_at <= ?
            )
            WHERE rn = 1
            ORDER BY symbol
        """
        params = [str(symbol) for symbol in symbols] + [cutoff, cutoff]
        with self._connect() as con:
            frame = con.execute(query, params).fetchdf()
        return _normalize_fundamentals_frame(frame)

    def upsert_industry_mapping(
        self,
        frame: pd.DataFrame,
        *,
        provider: str = "akshare",
        fetched_at: datetime | None = None,
    ) -> int:
        prepared = _prepare_industry_mapping(frame, provider=provider, fetched_at=fetched_at)
        if prepared.empty:
            return 0
        with self._connect() as con:
            for row in prepared[["symbol", "effective_date", "provider"]].itertuples(index=False):
                con.execute(
                    "DELETE FROM industry_mapping WHERE symbol = ? AND effective_date = ? AND provider = ?",
                    [row.symbol, row.effective_date, row.provider],
                )
            con.register("_industry_mapping", prepared)
            con.execute("INSERT INTO industry_mapping BY NAME SELECT * FROM _industry_mapping")
        return int(len(prepared))

    def load_industry_mapping(
        self,
        symbols: list[str] | None = None,
        *,
        effective_date: pd.Timestamp | str | None = None,
    ) -> pd.DataFrame:
        sql = [
            """
            SELECT symbol, industry_code, industry_name, effective_date, provider, fetched_at
            FROM industry_mapping
            WHERE 1 = 1
            """
        ]
        params: list[Any] = []
        if symbols:
            placeholders = ",".join("?" for _ in symbols)
            sql.append(f"AND symbol IN ({placeholders})")
            params.extend(str(symbol) for symbol in symbols)
        if effective_date is not None:
            sql.append("AND effective_date <= ?")
            params.append(pd.Timestamp(effective_date).to_pydatetime())
        sql.append("ORDER BY symbol, effective_date DESC, fetched_at DESC")
        with self._connect() as con:
            frame = con.execute("\n".join(sql), params).fetchdf()
        normalized = _normalize_industry_mapping_frame(frame)
        if normalized.empty or effective_date is None:
            return normalized
        return normalized.drop_duplicates(subset=["symbol"], keep="first").reset_index(drop=True)

    def latest_industry_mapping_fetch_time(self, provider: str = "akshare") -> datetime | None:
        if not self.db_path.exists():
            return None
        with self._connect() as con:
            value = con.execute(
                "SELECT MAX(fetched_at) FROM industry_mapping WHERE provider = ?",
                [str(provider)],
            ).fetchone()[0]
        if value is None:
            return None
        timestamp = pd.Timestamp(value)
        if pd.isna(timestamp):
            return None
        return timestamp.to_pydatetime()

    def insert_external_signals(self, frame: pd.DataFrame) -> int:
        prepared = _prepare_external_signals(frame)
        if prepared.empty:
            return 0
        with self._connect() as con:
            con.register("_external_signals", prepared)
            con.execute("INSERT INTO external_signals BY NAME SELECT * FROM _external_signals")
        return int(len(prepared))

    def load_external_signals(
        self,
        *,
        date: pd.Timestamp | str | None = None,
        start_date: pd.Timestamp | str | None = None,
        end_date: pd.Timestamp | str | None = None,
        symbol: str | None = None,
        signal_type: str | None = None,
        source: str | None = None,
    ) -> pd.DataFrame:
        sql = [
            """
            SELECT date, symbol, signal_type, value, confidence, source, metadata_json, created_at
            FROM external_signals
            WHERE 1 = 1
            """
        ]
        params: list[Any] = []
        if date is not None:
            start = pd.Timestamp(date).normalize().to_pydatetime()
            end = (pd.Timestamp(date).normalize() + pd.Timedelta(days=1)).to_pydatetime()
            sql.append("AND date >= ? AND date < ?")
            params.extend([start, end])
        if start_date is not None:
            sql.append("AND date >= ?")
            params.append(pd.Timestamp(start_date).normalize().to_pydatetime())
        if end_date is not None:
            sql.append("AND date < ?")
            params.append((pd.Timestamp(end_date).normalize() + pd.Timedelta(days=1)).to_pydatetime())
        if symbol is not None:
            sql.append("AND symbol = ?")
            params.append(str(symbol))
        if signal_type is not None:
            sql.append("AND signal_type = ?")
            params.append(str(signal_type))
        if source is not None:
            sql.append("AND source = ?")
            params.append(str(source))
        sql.append("ORDER BY date, created_at, symbol")
        with self._connect() as con:
            frame = con.execute("\n".join(sql), params).fetchdf()
        return _normalize_external_signals_frame(frame)

    def delete_old_external_signals(self, *, retention_days: int = 365, now: datetime | None = None) -> int:
        cutoff = (now or datetime.now()) - timedelta(days=int(retention_days))
        with self._connect() as con:
            count = int(con.execute("SELECT COUNT(*) FROM external_signals WHERE date < ?", [cutoff]).fetchone()[0] or 0)
            con.execute("DELETE FROM external_signals WHERE date < ?", [cutoff])
        return count

    def upsert_intraday_bars(self, frame: pd.DataFrame) -> int:
        prepared = _prepare_intraday_bars(frame)
        if prepared.empty:
            return 0
        with self._connect() as con:
            for row in prepared[["symbol", "timestamp", "bar_interval"]].itertuples(index=False):
                con.execute(
                    "DELETE FROM intraday_bars WHERE symbol = ? AND timestamp = ? AND bar_interval = ?",
                    [row.symbol, row.timestamp, row.bar_interval],
                )
            con.register("_intraday_bars", prepared)
            con.execute("INSERT INTO intraday_bars BY NAME SELECT * FROM _intraday_bars")
        return int(len(prepared))

    def load_intraday_bars(
        self,
        symbol: str,
        *,
        start: pd.Timestamp | str | datetime | None = None,
        end: pd.Timestamp | str | datetime | None = None,
        bar_interval: str = "1min",
    ) -> pd.DataFrame:
        sql = [
            """
            SELECT symbol, timestamp, open, high, low, close, volume, amount, bar_interval
            FROM intraday_bars
            WHERE symbol = ?
              AND bar_interval = ?
            """
        ]
        params: list[Any] = [str(symbol), str(bar_interval)]
        if start is not None:
            sql.append("AND timestamp >= ?")
            params.append(pd.Timestamp(start).to_pydatetime())
        if end is not None:
            sql.append("AND timestamp <= ?")
            params.append(pd.Timestamp(end).to_pydatetime())
        sql.append("ORDER BY timestamp")
        with self._connect() as con:
            frame = con.execute("\n".join(sql), params).fetchdf()
        return _normalize_intraday_bars_frame(frame)

    def delete_old_intraday_bars(self, *, retention_days: int = 30, now: datetime | None = None) -> int:
        cutoff = (now or datetime.now()) - timedelta(days=int(retention_days))
        with self._connect() as con:
            count = int(con.execute("SELECT COUNT(*) FROM intraday_bars WHERE timestamp < ?", [cutoff]).fetchone()[0] or 0)
            con.execute("DELETE FROM intraday_bars WHERE timestamp < ?", [cutoff])
        return count

    @contextmanager
    def _connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        self.ensure_schema()
        with self._raw_connect() as con:
            yield con

    @contextmanager
    def _raw_connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        con = duckdb.connect(str(self.db_path))
        try:
            yield con
        finally:
            con.close()

    def _existing_version_id(
        self,
        symbol: str,
        provider: str,
        adjust: str,
        start_date: str,
        end_date: str,
        checksum: str,
    ) -> str | None:
        if not self.db_path.exists():
            return None
        with self._connect() as con:
            frame = con.execute(
                """
                SELECT version_id
                FROM data_versions
                WHERE symbol = ?
                  AND provider = ?
                  AND adjust = ?
                  AND start_date = ?
                  AND end_date = ?
                  AND checksum = ?
                LIMIT 1
                """,
                [str(symbol), str(provider), str(adjust), str(start_date), str(end_date), str(checksum)],
            ).fetchdf()
        if frame.empty:
            return None
        return str(frame.iloc[0]["version_id"])

    def _insert_version_record(self, record: MarketVersionRecord) -> None:
        with self._connect() as con:
            con.register(
                "_version_record",
                pd.DataFrame(
                    [
                        {
                            "version_id": record.version_id,
                            "symbol": record.symbol,
                            "provider": record.provider,
                            "adjust": record.adjust,
                            "start_date": record.start_date,
                            "end_date": record.end_date,
                            "row_count": int(record.row_count),
                            "fetched_at": record.fetched_at,
                            "checksum": record.checksum,
                            "updated_at": record.updated_at,
                            "byte_size_bytes": int(record.byte_size_bytes),
                        }
                    ]
                ),
            )
            con.execute(
                """
                INSERT INTO data_versions BY NAME
                SELECT * FROM _version_record
                """
            )

    def _update_version_record(
        self,
        version_id: str,
        *,
        row_count: int,
        fetched_at: datetime,
        updated_at: datetime,
        byte_size_bytes: int,
    ) -> None:
        with self._connect() as con:
            con.execute(
                """
                UPDATE data_versions
                SET row_count = ?,
                    fetched_at = ?,
                    updated_at = ?,
                    byte_size_bytes = ?
                WHERE version_id = ?
                """,
                [int(row_count), fetched_at, updated_at, int(byte_size_bytes), str(version_id)],
            )

    def _replace_ohlcv_rows(self, version_id: str, frame: pd.DataFrame) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM ohlcv WHERE version_id = ?", [str(version_id)])
            con.register("_ohlcv_frame", frame)
            con.execute(
                """
                INSERT INTO ohlcv BY NAME
                SELECT * FROM _ohlcv_frame
                """
            )

    def _normalize_versions_frame(self, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame
        result = frame.copy()
        for column in ["fetched_at", "updated_at"]:
            if column in result.columns:
                result[column] = pd.to_datetime(result[column], errors="coerce")
        for column in ["row_count", "byte_size_bytes"]:
            if column in result.columns:
                result[column] = pd.to_numeric(result[column], errors="coerce").fillna(0).astype(int)
        for column in ["symbol", "provider", "adjust", "start_date", "end_date", "checksum", "version_id"]:
            if column in result.columns:
                result[column] = result[column].astype(str)
        result = result[
            [
                "version_id",
                "symbol",
                "provider",
                "adjust",
                "start_date",
                "end_date",
                "row_count",
                "fetched_at",
                "checksum",
                "updated_at",
                "byte_size_bytes",
            ]
        ]
        return result


class MarketDBError(RuntimeError):
    """Raised when DuckDB market storage cannot be accessed."""


def get_market_db_path(base_dir: Path | str | None = None, *, db_path: Path | str | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    if base_dir is None:
        return MARKET_DB_PATH
    base = Path(base_dir)
    if base.name in {"cache", "csv"}:
        return base.parent / MARKET_DB_FILENAME
    return base / MARKET_DB_FILENAME


def ensure_market_db(db_path: Path | str | None = None) -> Path:
    db = MarketDB(db_path)
    db.ensure_schema()
    return db.db_path


def load_market_versions(db_path: Path | str | None = None) -> pd.DataFrame:
    return MarketDB(db_path).list_versions()


def load_market_history(
    *,
    symbol: str,
    provider: str,
    adjust: str,
    start_date: pd.Timestamp | str,
    end_date: pd.Timestamp | str,
    db_path: Path | str | None = None,
) -> pd.DataFrame | None:
    return MarketDB(db_path).load_history(symbol, provider, adjust, start_date, end_date)


def store_market_history(
    frame: pd.DataFrame,
    *,
    symbol: str,
    provider: str,
    adjust: str,
    db_path: Path | str | None = None,
    fetched_at: datetime | None = None,
) -> str:
    return MarketDB(db_path).upsert_frame(frame, symbol=symbol, provider=provider, adjust=adjust, fetched_at=fetched_at)


def clear_market_symbol(symbol: str, *, db_path: Path | str | None = None) -> int:
    return MarketDB(db_path).delete_symbol(symbol)


def clear_expired_market_cache(ttl_hours: int = 24, *, db_path: Path | str | None = None) -> int:
    return MarketDB(db_path).delete_expired(ttl_hours=ttl_hours)


def clear_all_market_cache(*, db_path: Path | str | None = None) -> int:
    return MarketDB(db_path).delete_all()


def migrate_legacy_market_cache(cache_dir: Path | str = CACHE_DIR, *, db_path: Path | str | None = None) -> list[str]:
    market_db = MarketDB(db_path)
    market_db.ensure_schema()
    return market_db.migrate_legacy_cache_files(cache_dir)


def is_market_version_expired(version_id: str, ttl_hours: int = 24, *, db_path: Path | str | None = None) -> bool:
    return MarketDB(db_path).version_is_expired(version_id, ttl_hours=ttl_hours)


def store_factor_values(
    values: pd.Series | pd.DataFrame,
    *,
    factor_id: str,
    params_hash: str,
    date: pd.Timestamp | str | None = None,
    db_path: Path | str | None = None,
) -> int:
    return MarketDB(db_path).store_factor_values(values, factor_id=factor_id, params_hash=params_hash, date=date)


def load_factor_values(
    factor_id: str,
    params_hash: str,
    *,
    start_date: pd.Timestamp | str | None = None,
    end_date: pd.Timestamp | str | None = None,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    return MarketDB(db_path).load_factor_values(factor_id, params_hash, start_date=start_date, end_date=end_date)


def clear_factor_value_cache(
    factor_id: str | None = None,
    params_hash: str | None = None,
    *,
    db_path: Path | str | None = None,
) -> int:
    return MarketDB(db_path).delete_factor_values(factor_id=factor_id, params_hash=params_hash)


def store_fundamentals(
    frame: pd.DataFrame,
    *,
    provider: str = "akshare",
    db_path: Path | str | None = None,
    fetched_at: datetime | None = None,
) -> int:
    return MarketDB(db_path).upsert_fundamentals(frame, provider=provider, fetched_at=fetched_at)


def load_fundamentals(
    symbols: list[str] | None = None,
    *,
    start_date: pd.Timestamp | str | None = None,
    end_date: pd.Timestamp | str | None = None,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    return MarketDB(db_path).load_fundamentals(symbols, start_date=start_date, end_date=end_date)


def load_latest_fundamentals_as_of(
    symbols: list[str],
    date: pd.Timestamp | str,
    *,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    return MarketDB(db_path).latest_fundamentals_as_of(symbols, date)


def store_industry_mapping(
    frame: pd.DataFrame,
    *,
    provider: str = "akshare",
    db_path: Path | str | None = None,
    fetched_at: datetime | None = None,
) -> int:
    return MarketDB(db_path).upsert_industry_mapping(frame, provider=provider, fetched_at=fetched_at)


def load_industry_mapping(
    symbols: list[str] | None = None,
    *,
    effective_date: pd.Timestamp | str | None = None,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    return MarketDB(db_path).load_industry_mapping(symbols, effective_date=effective_date)


def store_external_signals(frame: pd.DataFrame, *, db_path: Path | str | None = None) -> int:
    return MarketDB(db_path).insert_external_signals(frame)


def load_external_signals(
    *,
    date: pd.Timestamp | str | None = None,
    start_date: pd.Timestamp | str | None = None,
    end_date: pd.Timestamp | str | None = None,
    symbol: str | None = None,
    signal_type: str | None = None,
    source: str | None = None,
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    return MarketDB(db_path).load_external_signals(
        date=date,
        start_date=start_date,
        end_date=end_date,
        symbol=symbol,
        signal_type=signal_type,
        source=source,
    )


def clear_old_external_signals(
    *,
    retention_days: int = 365,
    now: datetime | None = None,
    db_path: Path | str | None = None,
) -> int:
    return MarketDB(db_path).delete_old_external_signals(retention_days=retention_days, now=now)


def store_intraday_bars(frame: pd.DataFrame, *, db_path: Path | str | None = None) -> int:
    return MarketDB(db_path).upsert_intraday_bars(frame)


def load_intraday_bars(
    symbol: str,
    *,
    start: pd.Timestamp | str | datetime | None = None,
    end: pd.Timestamp | str | datetime | None = None,
    bar_interval: str = "1min",
    db_path: Path | str | None = None,
) -> pd.DataFrame:
    return MarketDB(db_path).load_intraday_bars(symbol, start=start, end=end, bar_interval=bar_interval)


def clear_old_intraday_bars(
    *,
    retention_days: int = 30,
    now: datetime | None = None,
    db_path: Path | str | None = None,
) -> int:
    return MarketDB(db_path).delete_old_intraday_bars(retention_days=retention_days, now=now)


def _parse_legacy_cache_name(path: Path) -> tuple[str, str, str]:
    name = path.stem
    if name.startswith("akshare_etf_"):
        parts = name.split("_")
        if len(parts) >= 6:
            symbol = parts[2]
            adjust = parts[-1]
            return symbol, "akshare_etf", adjust
    parts = name.split("_")
    symbol = parts[0] if parts else name
    provider = parts[1] if len(parts) > 1 else "unknown"
    adjust = parts[-1] if len(parts) > 2 else "qfq"
    return symbol, provider, adjust


def _date_text(value: pd.Timestamp | str | datetime) -> str:
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def _prepare_factor_values(
    values: pd.Series | pd.DataFrame,
    *,
    factor_id: str,
    params_hash: str,
    date: pd.Timestamp | str | None,
    updated_at: datetime | None,
) -> pd.DataFrame:
    now = updated_at or datetime.now()
    if isinstance(values, pd.Series):
        if date is None:
            raise ValueError("写入 Series 因子值时必须提供 date")
        frame = values.rename("value").reset_index()
        frame.columns = ["symbol", "value"]
        frame["date"] = pd.Timestamp(date)
    elif {"date", "symbol", "value"}.issubset(values.columns):
        frame = values[["date", "symbol", "value"]].copy()
    else:
        wide = values.copy()
        if "date" in wide.columns:
            wide = wide.set_index("date")
        wide.index = pd.to_datetime(wide.index, errors="coerce")
        frame = wide.stack().rename("value").reset_index()
        frame.columns = ["date", "symbol", "value"]
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.dropna(subset=["date", "symbol"])
    frame["symbol"] = frame["symbol"].astype(str)
    frame["factor_id"] = str(factor_id)
    frame["params_hash"] = str(params_hash)
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame["updated_at"] = now
    return frame[["date", "symbol", "factor_id", "value", "params_hash", "updated_at"]].reset_index(drop=True)


def _prepare_fundamentals(
    frame: pd.DataFrame,
    *,
    provider: str,
    fetched_at: datetime | None,
) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["symbol", "date", "pe_ttm", "pb", "market_cap", "circulating_cap", "provider", "fetched_at", "available_at"])
    prepared = frame.copy()
    prepared.columns = [str(column).strip() for column in prepared.columns]
    if "available_at" not in prepared.columns:
        prepared["available_at"] = prepared.get("date")
    if "fetched_at" not in prepared.columns:
        prepared["fetched_at"] = fetched_at or datetime.now()
    prepared["provider"] = str(provider)
    for column in ["date", "available_at", "fetched_at"]:
        prepared[column] = pd.to_datetime(prepared[column], errors="coerce")
    prepared = prepared.dropna(subset=["symbol", "date"])
    prepared["symbol"] = prepared["symbol"].astype(str)
    for column in ["pe_ttm", "pb", "market_cap", "circulating_cap"]:
        if column not in prepared.columns:
            prepared[column] = pd.NA
        prepared[column] = pd.to_numeric(prepared[column], errors="coerce")
    prepared["available_at"] = prepared["available_at"].fillna(prepared["date"])
    prepared["fetched_at"] = prepared["fetched_at"].fillna(pd.Timestamp(fetched_at or datetime.now()))
    return prepared[
        ["symbol", "date", "pe_ttm", "pb", "market_cap", "circulating_cap", "provider", "fetched_at", "available_at"]
    ].reset_index(drop=True)


def _normalize_fundamentals_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["symbol", "date", "pe_ttm", "pb", "market_cap", "circulating_cap", "provider", "fetched_at", "available_at"])
    result = frame.copy()
    for column in ["date", "available_at", "fetched_at"]:
        if column in result.columns:
            result[column] = pd.to_datetime(result[column], errors="coerce")
    for column in ["pe_ttm", "pb", "market_cap", "circulating_cap"]:
        if column in result.columns:
            result[column] = pd.to_numeric(result[column], errors="coerce")
    if "symbol" in result.columns:
        result["symbol"] = result["symbol"].astype(str)
    return result.reset_index(drop=True)


def _prepare_industry_mapping(
    frame: pd.DataFrame,
    *,
    provider: str,
    fetched_at: datetime | None,
) -> pd.DataFrame:
    columns = ["symbol", "industry_code", "industry_name", "effective_date", "provider", "fetched_at"]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    prepared = frame.copy()
    prepared.columns = [str(column).strip() for column in prepared.columns]
    if "industry_code" not in prepared.columns:
        prepared["industry_code"] = ""
    if "effective_date" not in prepared.columns:
        prepared["effective_date"] = pd.Timestamp(fetched_at or datetime.now()).normalize()
    if "fetched_at" not in prepared.columns:
        prepared["fetched_at"] = fetched_at or datetime.now()
    prepared["provider"] = str(provider)
    prepared["symbol"] = prepared["symbol"].astype(str)
    prepared["industry_code"] = prepared["industry_code"].fillna("").astype(str)
    prepared["industry_name"] = prepared["industry_name"].fillna("未分类").astype(str)
    prepared["effective_date"] = pd.to_datetime(prepared["effective_date"], errors="coerce")
    prepared["fetched_at"] = pd.to_datetime(prepared["fetched_at"], errors="coerce")
    prepared = prepared.dropna(subset=["symbol", "effective_date", "fetched_at"])
    prepared.loc[prepared["industry_name"].str.strip() == "", "industry_name"] = "未分类"
    return prepared[columns].sort_values(["symbol", "effective_date"]).reset_index(drop=True)


def _normalize_industry_mapping_frame(frame: pd.DataFrame) -> pd.DataFrame:
    columns = ["symbol", "industry_code", "industry_name", "effective_date", "provider", "fetched_at"]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    result = frame.copy()
    result["symbol"] = result["symbol"].astype(str)
    result["industry_code"] = result["industry_code"].fillna("").astype(str)
    result["industry_name"] = result["industry_name"].fillna("未分类").astype(str)
    result["effective_date"] = pd.to_datetime(result["effective_date"], errors="coerce")
    result["fetched_at"] = pd.to_datetime(result["fetched_at"], errors="coerce")
    result["provider"] = result["provider"].astype(str)
    return result.dropna(subset=["effective_date"]).sort_values(["symbol", "effective_date"], ascending=[True, False])[columns].reset_index(drop=True)


def _prepare_external_signals(frame: pd.DataFrame) -> pd.DataFrame:
    columns = ["date", "symbol", "signal_type", "value", "confidence", "source", "metadata_json", "created_at"]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    prepared = frame.copy()
    prepared.columns = [str(column).strip() for column in prepared.columns]
    if "metadata_json" not in prepared.columns:
        if "metadata" in prepared.columns:
            prepared["metadata_json"] = prepared["metadata"].map(_metadata_to_json)
        else:
            prepared["metadata_json"] = "{}"
    if "created_at" not in prepared.columns:
        prepared["created_at"] = datetime.now()
    if "symbol" not in prepared.columns:
        prepared["symbol"] = pd.NA
    prepared["date"] = pd.to_datetime(prepared["date"], errors="coerce")
    prepared["symbol"] = prepared["symbol"].map(_blank_to_none)
    prepared["signal_type"] = prepared["signal_type"].fillna("custom").astype(str)
    prepared["value"] = pd.to_numeric(prepared["value"], errors="coerce")
    prepared["confidence"] = pd.to_numeric(prepared["confidence"], errors="coerce").clip(lower=0.0, upper=1.0)
    prepared["source"] = prepared["source"].fillna("unknown").astype(str)
    prepared["metadata_json"] = prepared["metadata_json"].map(_metadata_to_json)
    prepared["created_at"] = pd.to_datetime(prepared["created_at"], errors="coerce")
    prepared = prepared.dropna(subset=["date", "signal_type", "value", "confidence", "source", "created_at"])
    return prepared[columns].sort_values(["date", "created_at"]).reset_index(drop=True)


def _normalize_external_signals_frame(frame: pd.DataFrame) -> pd.DataFrame:
    columns = ["date", "symbol", "signal_type", "value", "confidence", "source", "metadata_json", "created_at"]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    result = frame.copy()
    result["date"] = pd.to_datetime(result["date"], errors="coerce")
    result["symbol"] = result["symbol"].map(_blank_to_none)
    result["signal_type"] = result["signal_type"].astype(str)
    result["value"] = pd.to_numeric(result["value"], errors="coerce")
    result["confidence"] = pd.to_numeric(result["confidence"], errors="coerce")
    result["source"] = result["source"].astype(str)
    result["metadata_json"] = result["metadata_json"].fillna("{}").astype(str)
    result["created_at"] = pd.to_datetime(result["created_at"], errors="coerce")
    return result.dropna(subset=["date", "value", "confidence", "created_at"]).sort_values(["date", "created_at"])[columns].reset_index(drop=True)


def _metadata_to_json(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "{}"
        try:
            json.loads(text)
            return text
        except json.JSONDecodeError:
            return json.dumps({"raw": text}, ensure_ascii=False, sort_keys=True)
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "{}"
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _blank_to_none(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    if text == "" or text.lower() in {"nan", "none", "null", "<na>"}:
        return None
    return text


def _prepare_intraday_bars(frame: pd.DataFrame) -> pd.DataFrame:
    columns = ["symbol", "timestamp", "open", "high", "low", "close", "volume", "amount", "bar_interval"]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    prepared = frame.copy()
    prepared.columns = [str(column).strip() for column in prepared.columns]
    missing = [column for column in columns if column not in prepared.columns and column != "amount"]
    if missing:
        raise ValueError(f"intraday bars missing required columns: {missing}")
    if "amount" not in prepared.columns:
        prepared["amount"] = 0.0
    prepared["symbol"] = prepared["symbol"].astype(str)
    prepared["timestamp"] = pd.to_datetime(prepared["timestamp"], errors="coerce")
    prepared["bar_interval"] = prepared["bar_interval"].astype(str)
    for column in ["open", "high", "low", "close", "volume", "amount"]:
        prepared[column] = pd.to_numeric(prepared[column], errors="coerce")
    prepared = prepared.dropna(subset=["symbol", "timestamp", "open", "high", "low", "close", "volume", "bar_interval"])
    return prepared[columns].sort_values(["symbol", "bar_interval", "timestamp"]).reset_index(drop=True)


def _normalize_intraday_bars_frame(frame: pd.DataFrame) -> pd.DataFrame:
    columns = ["symbol", "timestamp", "open", "high", "low", "close", "volume", "amount", "bar_interval"]
    if frame is None or frame.empty:
        return pd.DataFrame(columns=columns)
    result = frame.copy()
    result["symbol"] = result["symbol"].astype(str)
    result["timestamp"] = pd.to_datetime(result["timestamp"], errors="coerce")
    result["bar_interval"] = result["bar_interval"].astype(str)
    for column in ["open", "high", "low", "close", "volume", "amount"]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    return result.dropna(subset=["timestamp"]).sort_values("timestamp")[columns].reset_index(drop=True)

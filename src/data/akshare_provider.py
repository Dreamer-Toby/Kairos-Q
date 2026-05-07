from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable, Sequence
import time
import warnings

import pandas as pd

from src.config import CACHE_DIR
from src.data.base import DataProvider
from src.data.cleaning import clean_ohlcv_frame
from src.data.db import MarketDB, get_market_db_path
from src.data.symbol_utils import AssetType, akshare_provider_id_for_symbol, detect_asset_type, normalize_symbol
from src.logging import get_logger


logger = get_logger(__name__)


class DataFetchError(RuntimeError):
    """Raised when a symbol cannot be fetched or cleaned."""


class AKShareETFProvider(DataProvider):
    """AKShare ETF daily data provider with DuckDB cache and legacy CSV fallback."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        max_retries: int = 3,
        base_delay: float = 1.0,
        db_path: Path | None = None,
    ) -> None:
        self.cache_dir = cache_dir or CACHE_DIR
        self.db_path = get_market_db_path(self.cache_dir, db_path=db_path)
        self.market_db = MarketDB(self.db_path)
        self.max_retries = int(max_retries)
        self.base_delay = float(base_delay)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def get_history(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
        *,
        adjust: str = "qfq",
        use_cache: bool = True,
    ) -> dict[str, pd.DataFrame]:
        if not symbols:
            raise ValueError("至少需要一个标的代码。")

        market_data: dict[str, pd.DataFrame] = {}
        errors: list[str] = []
        for symbol in symbols:
            try:
                market_data[symbol] = self.get_symbol_history(
                    symbol=symbol,
                    start_date=start_date,
                    end_date=end_date,
                    adjust=adjust,
                    use_cache=use_cache,
                )
            except Exception as exc:  # noqa: BLE001 - surface per-symbol failures clearly.
                errors.append(f"{symbol}: {exc}")

        if errors:
            raise DataFetchError("部分标的数据获取失败：" + "；".join(errors))
        return market_data

    def get_symbol_history(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        *,
        adjust: str = "qfq",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        symbol = normalize_symbol(symbol)
        cache_file = self._cache_file(symbol, start_date, end_date, adjust)
        provider_id = akshare_provider_id_for_symbol(symbol)

        db_existed_before_lookup = self.db_path.exists()
        db_lookup_failed = False
        if use_cache:
            try:
                cached = self.market_db.load_history(
                    symbol=symbol,
                    provider=provider_id,
                    adjust=adjust or "none",
                    start_date=pd.Timestamp(start_date),
                    end_date=pd.Timestamp(end_date),
                )
                if cached is not None:
                    logger.info("market_data_cache_hit symbol=%s provider=%s rows=%s", symbol, provider_id, len(cached))
                    return cached
            except Exception as exc:  # noqa: BLE001 - fall back to source if local DB is unavailable.
                db_lookup_failed = True
                logger.warning("market_data_cache_read_failed symbol=%s error=%s", symbol, exc)
                warnings.warn(f"DuckDB 行情缓存读取失败，改用源数据: {exc}", RuntimeWarning, stacklevel=2)

            if (not db_existed_before_lookup or db_lookup_failed) and cache_file.exists():
                cached = self._read_cache(cache_file)
                if cached is not None:
                    self._store_cache(symbol, adjust, cached)
                    logger.info("legacy_cache_hit symbol=%s rows=%s", symbol, len(cached))
                    return cached

        logger.info("market_data_fetch_start symbol=%s provider=%s", symbol, provider_id)
        df = self._fetch_from_akshare(symbol, start_date, end_date, adjust)
        if df.empty:
            raise DataFetchError(f"{symbol} 在指定区间没有可用行情。")

        if use_cache:
            self._store_cache(symbol, adjust, df, provider_id=provider_id)
        logger.info("market_data_fetch_success symbol=%s provider=%s rows=%s", symbol, provider_id, len(df))
        return df

    def _fetch_from_akshare(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        adjust: str,
    ) -> pd.DataFrame:
        try:
            import akshare as ak
        except ImportError as exc:
            raise ImportError("缺少 akshare，请先运行: pip install -r requirements.txt") from exc

        asset_type = detect_asset_type(symbol)
        if asset_type == AssetType.ETF:
            raw = self._fetch_with_retry(
                lambda: ak.fund_etf_hist_em(
                    symbol=symbol,
                    period="daily",
                    start_date=start_date.strftime("%Y%m%d"),
                    end_date=end_date.strftime("%Y%m%d"),
                    adjust=adjust,
                ),
                symbol=symbol,
            )
        elif asset_type == AssetType.STOCK:
            raw = self._fetch_with_retry(
                lambda: ak.stock_zh_a_hist(
                    symbol=symbol,
                    period="daily",
                    start_date=start_date.strftime("%Y%m%d"),
                    end_date=end_date.strftime("%Y%m%d"),
                    adjust=adjust,
                ),
                symbol=symbol,
            )
        elif asset_type == AssetType.INDEX:
            raw = self._fetch_with_retry(
                lambda: ak.stock_zh_index_daily_em(symbol=symbol),
                symbol=symbol,
            )
        else:
            raise DataFetchError(f"无法识别标的类型: {symbol}")
        try:
            frame = clean_ohlcv_frame(raw)
            return frame.loc[(frame.index >= pd.Timestamp(start_date)) & (frame.index <= pd.Timestamp(end_date))]
        except Exception as exc:  # noqa: BLE001
            raise DataFetchError(f"{symbol} 行情清洗失败: {exc}") from exc

    def _fetch_with_retry(
        self,
        fetch_fn: Callable[[], pd.DataFrame],
        *,
        symbol: str,
        max_retries: int | None = None,
        base_delay: float | None = None,
    ) -> pd.DataFrame:
        """Call AKShare with simple exponential backoff for transient failures."""
        retries = self.max_retries if max_retries is None else int(max_retries)
        delay = self.base_delay if base_delay is None else float(base_delay)
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                return fetch_fn()
            except ValueError:
                raise
            except (ConnectionError, TimeoutError, OSError, RuntimeError) as exc:
                last_exc = exc
                if attempt >= retries:
                    break
                wait_seconds = delay * (2**attempt)
                warnings.warn(
                    f"AKShare 获取 {symbol} 失败，{wait_seconds:.1f}s 后重试 "
                    f"({attempt + 1}/{retries}): {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                time.sleep(wait_seconds)
        if last_exc is not None:
            raise last_exc
        return fetch_fn()

    def _cache_file(self, symbol: str, start_date: date, end_date: date, adjust: str) -> Path:
        safe_adjust = adjust or "none"
        return self.cache_dir / f"akshare_etf_{symbol}_{start_date:%Y%m%d}_{end_date:%Y%m%d}_{safe_adjust}.csv"

    def _read_cache(self, cache_file: Path) -> pd.DataFrame | None:
        try:
            cached = pd.read_csv(cache_file, index_col="date", parse_dates=True)
            return clean_ohlcv_frame(cached)
        except Exception as exc:  # noqa: BLE001
            warnings.warn(f"旧 CSV 缓存读取失败，将改用源数据: {cache_file.name}: {exc}", RuntimeWarning, stacklevel=2)
            return None

    def _store_cache(self, symbol: str, adjust: str, frame: pd.DataFrame, *, provider_id: str | None = None) -> None:
        try:
            self.market_db.upsert_frame(
                frame,
                symbol=symbol,
                provider=provider_id or akshare_provider_id_for_symbol(symbol),
                adjust=adjust or "none",
            )
        except Exception as exc:  # noqa: BLE001 - cache write failure must not hide successful data fetch.
            logger.warning("market_data_cache_write_failed symbol=%s error=%s", symbol, exc)
            warnings.warn(f"DuckDB 行情缓存写入失败: {symbol}: {exc}", RuntimeWarning, stacklevel=2)

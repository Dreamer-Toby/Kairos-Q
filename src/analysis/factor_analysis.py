from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

import pandas as pd

from src.data.db import MarketDB
from src.factors.base import FactorBase


@dataclass(frozen=True)
class ICAnalysisResult:
    ic_series: pd.Series
    summary: dict[str, Any]


@dataclass(frozen=True)
class QuantileAnalysisResult:
    group_returns: pd.DataFrame
    long_short_return: float | None
    monotonic: bool
    warnings: list[str] = field(default_factory=list)


def compute_ic_series(
    factor_values: pd.DataFrame | pd.Series,
    forward_returns: pd.DataFrame | pd.Series,
    method: str = "rank",
) -> pd.Series:
    """Compute cross-sectional IC for each date.

    ``rank`` uses Spearman rank correlation. ``normal`` uses Pearson
    correlation on raw values.
    """

    if method not in {"rank", "normal"}:
        raise ValueError("method 必须是 'rank' 或 'normal'")
    factor_frame = _to_wide_frame(factor_values)
    returns_frame = _to_wide_frame(forward_returns)
    common_dates = factor_frame.index.intersection(returns_frame.index)
    values: list[float] = []
    dates: list[pd.Timestamp] = []
    for current_date in common_dates:
        aligned = pd.concat(
            [factor_frame.loc[current_date], returns_frame.loc[current_date]],
            axis=1,
            keys=["factor", "return"],
        ).dropna()
        if len(aligned) < 2:
            continue
        left = aligned["factor"].rank() if method == "rank" else aligned["factor"]
        right = aligned["return"].rank() if method == "rank" else aligned["return"]
        ic = left.corr(right)
        if pd.notna(ic):
            dates.append(pd.Timestamp(current_date))
            values.append(float(ic))
    return pd.Series(values, index=pd.DatetimeIndex(dates), name=f"{method}_ic", dtype="float64")


def summarize_ic(ic_series: pd.Series) -> dict[str, Any]:
    series = pd.to_numeric(ic_series, errors="coerce").dropna()
    count = int(len(series))
    if count == 0:
        return {"count": 0, "ic_mean": None, "ic_std": None, "ir": None, "ic_win_rate": None}
    ic_mean = float(series.mean())
    ic_std = float(series.std()) if count > 1 else 0.0
    ir = float(ic_mean / ic_std) if ic_std else None
    return {
        "count": count,
        "ic_mean": ic_mean,
        "ic_std": ic_std,
        "ir": ir,
        "ic_win_rate": float((series > 0).mean()),
    }


def analyze_ic(
    factor_values: pd.DataFrame | pd.Series,
    forward_returns: pd.DataFrame | pd.Series,
    method: str = "rank",
) -> ICAnalysisResult:
    ic_series = compute_ic_series(factor_values, forward_returns, method=method)
    return ICAnalysisResult(ic_series=ic_series, summary=summarize_ic(ic_series))


def quantile_analysis(
    factor_values: pd.DataFrame | pd.Series,
    forward_returns: pd.DataFrame | pd.Series,
    n_groups: int = 5,
) -> QuantileAnalysisResult:
    if n_groups < 2:
        raise ValueError("n_groups 必须至少为 2")
    factor_frame = _to_wide_frame(factor_values)
    returns_frame = _to_wide_frame(forward_returns)
    common_dates = factor_frame.index.intersection(returns_frame.index)
    records: list[dict[str, Any]] = []
    warnings: list[str] = []
    for current_date in common_dates:
        aligned = pd.concat(
            [factor_frame.loc[current_date], returns_frame.loc[current_date]],
            axis=1,
            keys=["factor", "return"],
        ).dropna()
        if len(aligned) < n_groups:
            warnings.append(f"{pd.Timestamp(current_date).date()}: 标的数量不足，跳过分层")
            continue
        try:
            groups = pd.qcut(aligned["factor"], q=n_groups, labels=False, duplicates="drop")
        except ValueError:
            warnings.append(f"{pd.Timestamp(current_date).date()}: 因子值无法分层")
            continue
        if groups.isna().all():
            warnings.append(f"{pd.Timestamp(current_date).date()}: 因子值无法分层")
            continue
        grouped = aligned.assign(quantile=groups.astype(int) + 1).groupby("quantile")["return"].mean()
        for quantile, value in grouped.items():
            records.append(
                {
                    "date": pd.Timestamp(current_date),
                    "quantile": int(quantile),
                    "mean_forward_return": float(value),
                }
            )
    if not records:
        return QuantileAnalysisResult(
            group_returns=pd.DataFrame(columns=["quantile", "mean_forward_return"]),
            long_short_return=None,
            monotonic=False,
            warnings=warnings,
        )
    frame = pd.DataFrame(records)
    group_returns = (
        frame.groupby("quantile", as_index=False)["mean_forward_return"]
        .mean()
        .sort_values("quantile")
        .reset_index(drop=True)
    )
    values = group_returns.set_index("quantile")["mean_forward_return"]
    top = values.loc[values.index.max()]
    bottom = values.loc[values.index.min()]
    return QuantileAnalysisResult(
        group_returns=group_returns,
        long_short_return=float(top - bottom),
        monotonic=bool(values.dropna().is_monotonic_increasing),
        warnings=warnings,
    )


def factor_decay(
    factor_values: pd.DataFrame | pd.Series,
    prices: dict[str, pd.DataFrame] | pd.DataFrame,
    max_lag: int = 20,
    method: str = "rank",
) -> pd.DataFrame:
    if max_lag < 1:
        raise ValueError("max_lag 必须至少为 1")
    close = _prices_to_close_frame(prices)
    records: list[dict[str, Any]] = []
    for lag in range(1, int(max_lag) + 1):
        forward_returns = close.shift(-lag) / close - 1.0
        summary = summarize_ic(compute_ic_series(factor_values, forward_returns, method=method))
        records.append(
            {
                "lag": lag,
                "ic_mean": summary["ic_mean"],
                "ic_std": summary["ic_std"],
                "ir": summary["ir"],
                "ic_win_rate": summary["ic_win_rate"],
                "count": summary["count"],
            }
        )
    return pd.DataFrame(records)


def factor_correlation_matrix(factor_dict: Mapping[str, pd.DataFrame | pd.Series]) -> pd.DataFrame:
    columns: dict[str, pd.Series] = {}
    for factor_id, values in factor_dict.items():
        frame = _to_wide_frame(values)
        stacked = frame.stack().dropna()
        stacked.index = pd.MultiIndex.from_tuples(
            [(pd.Timestamp(date), str(symbol)) for date, symbol in stacked.index],
            names=["date", "symbol"],
        )
        columns[str(factor_id)] = stacked
    if not columns:
        return pd.DataFrame()
    combined = pd.DataFrame(columns).dropna(how="all")
    return combined.corr()


def compute_forward_returns_from_prices(
    prices: dict[str, pd.DataFrame] | pd.DataFrame,
    horizon: int = 1,
) -> pd.DataFrame:
    if horizon < 1:
        raise ValueError("horizon 必须至少为 1")
    close = _prices_to_close_frame(prices)
    return close.shift(-int(horizon)) / close - 1.0


def compute_factor_panel(
    factor: FactorBase,
    prices: dict[str, pd.DataFrame],
    dates: Iterable[pd.Timestamp],
    *,
    use_cache: bool = False,
    market_db: MarketDB | None = None,
) -> pd.DataFrame:
    """Compute a date x symbol factor panel, optionally using DuckDB cache."""

    symbols = sorted(prices.keys())
    rows: list[pd.Series] = []
    cache = market_db if use_cache else None
    for current_date in pd.DatetimeIndex(pd.to_datetime(list(dates), errors="coerce")).dropna().sort_values():
        values: pd.Series | None = None
        if cache is not None:
            cached = cache.load_factor_values_for_date(
                factor.spec.factor_id,
                factor.params_hash,
                current_date,
            )
            if not cached.empty and set(symbols).issubset(set(cached.index.astype(str))):
                values = cached.reindex(symbols)
        if values is None:
            values = factor.compute(prices, current_date).reindex(symbols)
            if cache is not None:
                cache.store_factor_values(
                    values,
                    factor_id=factor.spec.factor_id,
                    params_hash=factor.params_hash,
                    date=current_date,
                )
        values.name = pd.Timestamp(current_date)
        rows.append(values)
    if not rows:
        return pd.DataFrame(columns=symbols)
    panel = pd.DataFrame(rows)
    panel.index = pd.DatetimeIndex(panel.index, name="date")
    return panel.sort_index()


def _to_wide_frame(values: pd.DataFrame | pd.Series) -> pd.DataFrame:
    if isinstance(values, pd.Series):
        if isinstance(values.index, pd.MultiIndex) and len(values.index.names) >= 2:
            frame = values.rename("value").reset_index()
            frame.columns = ["date", "symbol", "value"]
            return _long_to_wide(frame)
        return values.to_frame()

    frame = values.copy()
    if {"date", "symbol", "value"}.issubset(frame.columns):
        return _long_to_wide(frame)
    if isinstance(frame.index, pd.MultiIndex) and len(frame.columns) == 1:
        normalized = frame.reset_index()
        normalized.columns = ["date", "symbol", "value"]
        return _long_to_wide(normalized)
    if "date" in frame.columns:
        frame = frame.set_index("date")
    frame.index = pd.to_datetime(frame.index, errors="coerce")
    frame = frame[~frame.index.isna()].sort_index()
    frame.index = pd.DatetimeIndex(frame.index, name="date")
    return frame.apply(pd.to_numeric, errors="coerce")


def _long_to_wide(frame: pd.DataFrame) -> pd.DataFrame:
    normalized = frame.copy()
    normalized["date"] = pd.to_datetime(normalized["date"], errors="coerce")
    normalized = normalized.dropna(subset=["date", "symbol"])
    normalized["symbol"] = normalized["symbol"].astype(str)
    normalized["value"] = pd.to_numeric(normalized["value"], errors="coerce")
    wide = normalized.pivot_table(index="date", columns="symbol", values="value", aggfunc="last").sort_index()
    wide.index = pd.DatetimeIndex(wide.index, name="date")
    return wide


def _prices_to_close_frame(prices: dict[str, pd.DataFrame] | pd.DataFrame) -> pd.DataFrame:
    if isinstance(prices, dict):
        columns: dict[str, pd.Series] = {}
        for symbol, frame in prices.items():
            if "close" not in frame.columns:
                continue
            series = pd.to_numeric(frame["close"], errors="coerce")
            series.index = pd.to_datetime(series.index, errors="coerce")
            columns[str(symbol)] = series[~series.index.isna()].sort_index()
        if not columns:
            return pd.DataFrame()
        close = pd.DataFrame(columns).sort_index()
        close.index = pd.DatetimeIndex(close.index, name="date")
        return close
    frame = prices.copy()
    if {"date", "symbol", "close"}.issubset(frame.columns):
        normalized = frame[["date", "symbol", "close"]].rename(columns={"close": "value"})
        return _long_to_wide(normalized)
    if "date" in frame.columns:
        frame = frame.set_index("date")
    frame.index = pd.to_datetime(frame.index, errors="coerce")
    frame = frame[~frame.index.isna()].sort_index()
    frame.index = pd.DatetimeIndex(frame.index, name="date")
    return frame.apply(pd.to_numeric, errors="coerce")

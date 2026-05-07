from __future__ import annotations

import numpy as np
import pandas as pd


def sample_covariance(returns: pd.DataFrame) -> pd.DataFrame:
    cleaned = _clean_returns(returns)
    if cleaned.empty:
        return pd.DataFrame()
    return cleaned.cov().fillna(0.0)


def ledoit_wolf_shrinkage(returns: pd.DataFrame) -> pd.DataFrame:
    """Return a simple Ledoit-Wolf style constant-correlation shrinkage estimate.

    This is a deterministic, dependency-light implementation suitable for the
    MVP. It shrinks the sample covariance toward a scaled identity target.
    """

    cleaned = _clean_returns(returns)
    if cleaned.empty:
        return pd.DataFrame()
    sample = cleaned.cov().fillna(0.0)
    n_assets = len(sample)
    if n_assets <= 1:
        return sample
    variances = np.diag(sample.to_numpy(dtype=float))
    target_variance = float(np.nanmean(variances)) if len(variances) else 0.0
    target = pd.DataFrame(np.eye(n_assets) * target_variance, index=sample.index, columns=sample.columns)
    observations = max(len(cleaned), 1)
    shrinkage = min(max(n_assets / (observations + n_assets), 0.05), 0.95)
    shrunk = shrinkage * target + (1.0 - shrinkage) * sample
    return ((shrunk + shrunk.T) / 2.0).fillna(0.0)


def returns_from_prices(market_data: dict[str, pd.DataFrame], lookback: int, current_date: pd.Timestamp) -> pd.DataFrame:
    columns: dict[str, pd.Series] = {}
    cutoff = pd.Timestamp(current_date)
    for symbol, frame in market_data.items():
        if frame is None or frame.empty or "close" not in frame.columns:
            continue
        history = frame.loc[pd.to_datetime(frame.index) <= cutoff].sort_index()
        close = pd.to_numeric(history["close"], errors="coerce").dropna().tail(int(lookback) + 1)
        if len(close) >= 2:
            columns[str(symbol)] = close.pct_change().dropna()
    if not columns:
        return pd.DataFrame()
    return pd.DataFrame(columns).dropna(how="all")


def _clean_returns(returns: pd.DataFrame) -> pd.DataFrame:
    if returns is None or returns.empty:
        return pd.DataFrame()
    frame = returns.copy()
    if "date" in frame.columns:
        frame = frame.set_index("date")
    frame = frame.apply(pd.to_numeric, errors="coerce")
    frame = frame.replace([np.inf, -np.inf], np.nan).dropna(how="all")
    return frame

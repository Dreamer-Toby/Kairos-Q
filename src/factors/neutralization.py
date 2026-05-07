from __future__ import annotations

import numpy as np
import pandas as pd


def industry_neutralize(factor_values: pd.Series, industry_map: dict[str, str]) -> pd.Series:
    """Remove within-industry mean from a cross-sectional factor series."""

    values = _numeric_series(factor_values)
    if values.empty:
        return values
    industries = pd.Series({symbol: industry_map.get(str(symbol), "未分类") for symbol in values.index}, dtype="object")
    industries = industries.reindex(values.index).fillna("未分类")
    return values - values.groupby(industries).transform("mean")


def market_cap_neutralize(factor_values: pd.Series, market_caps: pd.Series) -> pd.Series:
    """Neutralize factor values against log market capitalization using OLS residuals."""

    values = _numeric_series(factor_values)
    caps = pd.to_numeric(market_caps, errors="coerce").reindex(values.index)
    valid = values.notna() & caps.notna() & (caps > 0)
    result = pd.Series(np.nan, index=values.index, name=values.name, dtype="float64")
    if int(valid.sum()) < 2:
        return values - values.mean()
    x = np.log(caps.loc[valid].astype(float).to_numpy())
    y = values.loc[valid].astype(float).to_numpy()
    design = np.column_stack([np.ones(len(x)), x])
    fitted = design @ np.linalg.lstsq(design, y, rcond=None)[0]
    result.loc[valid] = y - fitted
    if (~valid).any():
        result.loc[~valid] = values.loc[~valid] - values.loc[~valid].mean()
    return result


def double_neutralize(
    factor_values: pd.Series,
    industry_map: dict[str, str],
    market_caps: pd.Series,
) -> pd.Series:
    """Neutralize factor values against industry dummies and log market cap."""

    values = _numeric_series(factor_values)
    caps = pd.to_numeric(market_caps, errors="coerce").reindex(values.index)
    industries = pd.Series({symbol: industry_map.get(str(symbol), "未分类") for symbol in values.index}, dtype="object")
    industries = industries.reindex(values.index).fillna("未分类")
    valid = values.notna() & caps.notna() & (caps > 0)
    result = pd.Series(np.nan, index=values.index, name=values.name, dtype="float64")
    if int(valid.sum()) < 2:
        return industry_neutralize(values, industry_map)
    dummies = pd.get_dummies(industries.loc[valid], dtype=float)
    if len(dummies.columns) > 1:
        dummies = dummies.iloc[:, 1:]
    x = np.column_stack([np.ones(int(valid.sum())), np.log(caps.loc[valid].astype(float).to_numpy()), dummies.to_numpy()])
    y = values.loc[valid].astype(float).to_numpy()
    fitted = x @ np.linalg.lstsq(x, y, rcond=None)[0]
    result.loc[valid] = y - fitted
    if (~valid).any():
        result.loc[~valid] = industry_neutralize(values.loc[~valid], industry_map)
    return result


def _numeric_series(values: pd.Series) -> pd.Series:
    result = pd.to_numeric(values, errors="coerce")
    result.index = result.index.astype(str)
    return result.astype("float64")

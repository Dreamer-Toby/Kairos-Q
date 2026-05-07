from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class BenchmarkConfig:
    enabled: bool = False
    benchmark_type: str = "none"
    symbol: str = "510300"


@dataclass
class BenchmarkReport:
    equity_curve: pd.DataFrame
    metrics: dict[str, float]
    warnings: list[str] = field(default_factory=list)


def analyze_benchmark(
    *,
    strategy_equity_curve: pd.DataFrame,
    market_data: Mapping[str, pd.DataFrame],
    initial_cash: float,
    symbols: Sequence[str],
    config: BenchmarkConfig,
) -> BenchmarkReport:
    if not config.enabled or config.benchmark_type == "none":
        return BenchmarkReport(equity_curve=pd.DataFrame(), metrics={}, warnings=[])

    warnings: list[str] = []
    try:
        benchmark_equity = _build_benchmark_equity(
            market_data=market_data,
            initial_cash=initial_cash,
            symbols=symbols,
            config=config,
        )
        comparison = _align_strategy_and_benchmark(strategy_equity_curve, benchmark_equity)
        metrics = _metrics(comparison)
        return BenchmarkReport(equity_curve=comparison, metrics=metrics, warnings=warnings)
    except Exception as exc:  # noqa: BLE001 - benchmark must not kill the main backtest.
        warnings.append(f"Benchmark 生成失败: {exc}")
        return BenchmarkReport(equity_curve=pd.DataFrame(), metrics={}, warnings=warnings)


def _build_benchmark_equity(
    *,
    market_data: Mapping[str, pd.DataFrame],
    initial_cash: float,
    symbols: Sequence[str],
    config: BenchmarkConfig,
) -> pd.Series:
    if config.benchmark_type == "buy_and_hold_symbol":
        symbol = config.symbol.strip()
        if symbol not in market_data:
            raise ValueError(f"benchmark 标的缺少行情: {symbol}")
        return _symbol_equity(market_data[symbol], initial_cash)

    if config.benchmark_type == "equal_weight_universe":
        if not symbols:
            raise ValueError("benchmark 标的池为空。")
        curves = []
        weight_cash = initial_cash / len(symbols)
        for symbol in symbols:
            if symbol not in market_data:
                raise ValueError(f"benchmark 标的缺少行情: {symbol}")
            curves.append(_symbol_equity(market_data[symbol], weight_cash))
        combined = pd.concat(curves, axis=1).sum(axis=1).dropna()
        combined.name = "benchmark_value"
        return combined

    raise ValueError(f"未知 benchmark 类型: {config.benchmark_type}")


def _symbol_equity(frame: pd.DataFrame, initial_cash: float) -> pd.Series:
    if frame.empty or "close" not in frame.columns:
        raise ValueError("benchmark 行情为空或缺少 close。")
    close = pd.to_numeric(frame["close"], errors="coerce").dropna()
    close = close[close > 0]
    if close.empty:
        raise ValueError("benchmark close 无有效价格。")
    equity = close / float(close.iloc[0]) * float(initial_cash)
    equity.name = "benchmark_value"
    return equity


def _align_strategy_and_benchmark(strategy_equity_curve: pd.DataFrame, benchmark_equity: pd.Series) -> pd.DataFrame:
    if strategy_equity_curve.empty or "value" not in strategy_equity_curve.columns:
        raise ValueError("策略净值为空，无法做 benchmark 对比。")
    if "date" in strategy_equity_curve.columns:
        strategy = strategy_equity_curve.set_index(pd.to_datetime(strategy_equity_curve["date"]))["value"]
    else:
        strategy = strategy_equity_curve["value"].copy()
        strategy.index = pd.to_datetime(strategy.index)
    strategy = strategy.sort_index().rename("strategy_value")
    benchmark = benchmark_equity.copy()
    benchmark.index = pd.to_datetime(benchmark.index)
    benchmark = benchmark.sort_index().rename("benchmark_value")
    aligned = pd.concat([strategy, benchmark], axis=1).dropna()
    if aligned.empty:
        raise ValueError("策略和 benchmark 没有可对齐日期。")
    aligned["strategy_return"] = aligned["strategy_value"] / aligned["strategy_value"].iloc[0] - 1.0
    aligned["benchmark_return"] = aligned["benchmark_value"] / aligned["benchmark_value"].iloc[0] - 1.0
    aligned["excess_return"] = aligned["strategy_return"] - aligned["benchmark_return"]
    aligned = aligned.reset_index().rename(columns={"index": "date"})
    aligned["date"] = pd.to_datetime(aligned["date"]).dt.strftime("%Y-%m-%d")
    return aligned


def _metrics(comparison: pd.DataFrame) -> dict[str, float]:
    strategy_return = float(comparison["strategy_return"].iloc[-1])
    benchmark_return = float(comparison["benchmark_return"].iloc[-1])
    benchmark_values = comparison["benchmark_value"].astype(float)
    benchmark_returns = benchmark_values.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    periods = max(len(benchmark_returns), 1)
    benchmark_annual = (1.0 + benchmark_return) ** (252.0 / periods) - 1.0 if benchmark_return > -1 else -1.0
    benchmark_drawdown = benchmark_values / benchmark_values.cummax() - 1.0
    return {
        "benchmark_total_return": benchmark_return,
        "benchmark_annual_return": float(benchmark_annual),
        "benchmark_max_drawdown": float(benchmark_drawdown.min()) if not benchmark_drawdown.empty else 0.0,
        "strategy_excess_return": strategy_return - benchmark_return,
        "strategy_vs_benchmark_final_ratio": float(comparison["strategy_value"].iloc[-1] / comparison["benchmark_value"].iloc[-1]),
        "tracking_difference": strategy_return - benchmark_return,
    }

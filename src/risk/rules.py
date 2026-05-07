from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class PortfolioConstraintConfig:
    enabled: bool = False
    max_position_weight: float = 0.5
    min_cash_weight: float = 0.02
    max_gross_exposure: float = 1.0
    max_turnover_per_rebalance: float | None = None
    buy_blacklist: list[str] = field(default_factory=list)
    sell_blacklist: list[str] = field(default_factory=list)
    allow_short: bool = False
    enable_drawdown_control: bool = False
    max_drawdown_limit: float = 0.15
    drawdown_risk_target_weight: float = 0.5


@dataclass(frozen=True)
class RiskContext:
    current_weights: dict[str, float]
    cash_weight: float
    portfolio_value: float
    current_drawdown: float


@dataclass(frozen=True)
class RiskAdjustmentRecord:
    date: str
    symbol: str
    raw_weight: float
    constrained_weight: float
    reason: str
    rule_name: str


@dataclass(frozen=True)
class PortfolioConstraintResult:
    raw_target_weights: dict[str, float]
    constrained_target_weights: dict[str, float]
    adjustments: list[RiskAdjustmentRecord]
    rules_applied: list[str]


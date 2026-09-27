from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from src.broker import BrokerAdapter, SimulatedBroker
from src.config import PAPER_TRADING_DIR
from src.data import DataProvider, TradingCalendar, get_data_provider
from src.logging import AuditLogger, get_logger
from src.market import BarState, CashPolicy, CommissionModel, FixedBpsSlippageModel, MarketRule, SqrtImpactSlippageModel, TradeConstraintChecker, resolve_market_rule_for_symbol
from src.notifications import NotificationManager
from src.oms import KillSwitch, Order, OrderDirection, OrderManager, OrderStatus, PreTradeChecker, PreTradeConfig, PreTradeContext
from src.paper_trading.portfolio import PaperPortfolio
from src.paper_trading.session import PaperTradingSession, create_paper_session, load_paper_session
from src.recovery import CheckpointManager
from src.risk import PortfolioConstraintConfig, PortfolioConstraintEngine, RiskContext
from src.strategies import default_registry
from src.strategies.base import StrategyBase, StrategyDecision


logger = get_logger(__name__)


@dataclass
class PaperTradingRunResult:
    session_id: str
    run_date: str
    target_weights: dict[str, float]
    constrained_weights: dict[str, float]
    orders: pd.DataFrame
    executions: pd.DataFrame
    equity_record: dict[str, Any]
    warnings: list[str]


class PaperTradingEngine:
    """End-of-day paper trading engine independent from the backtest engine."""

    def __init__(
        self,
        *,
        sessions_dir: Path | str = PAPER_TRADING_DIR,
        data_provider: DataProvider | None = None,
        notification_manager: NotificationManager | None = None,
        audit_logger: AuditLogger | None = None,
        order_manager: OrderManager | None = None,
        kill_switch: KillSwitch | None = None,
        broker_adapter: BrokerAdapter | None = None,
        checkpoint_manager: CheckpointManager | None = None,
        calendar: TradingCalendar | None = None,
    ) -> None:
        self.sessions_dir = Path(sessions_dir)
        self.data_provider = data_provider
        self.notification_manager = notification_manager or NotificationManager()
        self.audit_logger = audit_logger or AuditLogger()
        self.order_manager = order_manager
        self.kill_switch = kill_switch
        self.broker_adapter = broker_adapter
        self.checkpoint_manager = checkpoint_manager
        self.calendar = calendar or TradingCalendar(auto_fetch=False)

    def create_session(self, **kwargs: Any) -> PaperTradingSession:
        return create_paper_session(root_dir=self.sessions_dir, **kwargs)

    def load_session(self, session_id: str) -> PaperTradingSession:
        return load_paper_session(session_id, self.sessions_dir)

    def run_daily(
        self,
        session: PaperTradingSession | str,
        *,
        run_date: date | str | pd.Timestamp | None = None,
        market_data: Mapping[str, pd.DataFrame] | None = None,
        strategy: StrategyBase | None = None,
        use_cache: bool = True,
    ) -> PaperTradingRunResult:
        current_session = self.load_session(session) if isinstance(session, str) else session
        if current_session.status != "running":
            raise ValueError(f"Paper session is not running: {current_session.status}")
        current_date = pd.Timestamp(run_date or date.today()).normalize()
        if not self.calendar.is_trading_day(current_date):
            logger.info("paper_daily_run_skipped_non_trading_day session_id=%s date=%s", current_session.session_id, current_date.date())
            return PaperTradingRunResult(
                session_id=current_session.session_id,
                run_date=current_date.strftime("%Y-%m-%d"),
                target_weights={},
                constrained_weights={},
                orders=pd.DataFrame(),
                executions=pd.DataFrame(),
                equity_record={},
                warnings=["non_trading_day"],
            )
        logger.info("paper_daily_run_start session_id=%s date=%s", current_session.session_id, current_date.date())

        market_rule = MarketRule(**current_session.market_rule) if current_session.market_rule else MarketRule()
        portfolio_constraints = (
            PortfolioConstraintConfig(**current_session.portfolio_constraints)
            if current_session.portfolio_constraints
            else PortfolioConstraintConfig()
        )
        portfolio = current_session.load_portfolio()
        data = dict(market_data) if market_data is not None else self._load_market_data(current_session, current_date, use_cache=use_cache)
        if any(frame.attrs.get("market") in {"HK", "US"} for frame in data.values()):
            raise ValueError("港美股目前开放日线研究与回测；日终模拟交易尚未适配当地日历、费用和每手规则。")
        prices = _latest_prices(data, current_date)
        strategy_instance = strategy or default_registry().create(current_session.strategy_id)
        decision = self._generate_decision(strategy_instance, data, current_session, current_date)
        if decision is None:
            decision = StrategyDecision(date=current_date, target_weights={}, signals=[], reason="no_signal")

        self.audit_logger.log_signal(date=current_date, strategy_id=strategy_instance.spec.strategy_id, target_weights=decision.target_weights)
        current_value = portfolio.get_portfolio_value(prices)
        current_weights = portfolio.get_weights(prices)
        risk_result = PortfolioConstraintEngine(portfolio_constraints).apply(
            date=current_date,
            raw_target_weights=decision.target_weights,
            context=RiskContext(
                current_weights=current_weights,
                cash_weight=(portfolio.cash / current_value if current_value else 0.0),
                portfolio_value=current_value,
                current_drawdown=_current_drawdown(portfolio, current_value),
            ),
        )
        if risk_result.rules_applied or risk_result.adjustments:
            self.audit_logger.log_risk_adjustment(
                date=current_date,
                before=risk_result.raw_target_weights,
                after=risk_result.constrained_target_weights,
                rules=list(risk_result.rules_applied),
            )
            self.notification_manager.send("WARNING", "Paper Trading 风控触发", ",".join(risk_result.rules_applied))

        orders = self._build_orders(
            session=current_session,
            portfolio=portfolio,
            market_data=data,
            prices=prices,
            target_weights=risk_result.constrained_target_weights,
            market_rule=market_rule,
            current_date=current_date,
        )
        orders = self._submit_orders_to_oms(
            raw_orders=orders,
            portfolio=portfolio,
            prices=prices,
            market_data=data,
            current_date=current_date,
        )
        if orders:
            self.audit_logger.log_order(date=current_date, orders=orders)
        executions = portfolio.update_position(orders, prices)
        for execution in executions:
            self.audit_logger.log_execution(date=current_date, execution=execution)
        equity_record = portfolio.record_equity(current_date, prices)
        current_session.save_portfolio(portfolio)
        current_session.append_trades(orders)
        current_session.append_daily_log(
            {
                "date": current_date.strftime("%Y-%m-%d"),
                "target_weights": decision.target_weights,
                "constrained_weights": risk_result.constrained_target_weights,
                "orders": orders,
                "equity": equity_record,
            }
        )
        if self.checkpoint_manager is not None:
            self.checkpoint_manager.write_checkpoint(
                "paper_trading",
                {
                    "session_id": current_session.session_id,
                    "portfolio": portfolio.to_dict(),
                    "orders": orders,
                    "equity": equity_record,
                },
            )
        logger.info("paper_daily_run_completed session_id=%s orders=%d value=%.4f", current_session.session_id, len(orders), equity_record["value"])
        return PaperTradingRunResult(
            session_id=current_session.session_id,
            run_date=current_date.strftime("%Y-%m-%d"),
            target_weights=dict(decision.target_weights),
            constrained_weights=dict(risk_result.constrained_target_weights),
            orders=pd.DataFrame(orders),
            executions=pd.DataFrame(executions),
            equity_record=equity_record,
            warnings=[],
        )

    def run_all_active(self, *, run_date: date | str | pd.Timestamp | None = None) -> list[PaperTradingRunResult]:
        results: list[PaperTradingRunResult] = []
        for config_path in sorted(self.sessions_dir.glob("*/config.json")):
            session = load_paper_session(config_path.parent.name, self.sessions_dir)
            if session.status != "running":
                continue
            try:
                results.append(self.run_daily(session, run_date=run_date))
            except Exception as exc:  # noqa: BLE001
                logger.exception("paper_daily_run_failed session_id=%s error=%s", session.session_id, exc)
                self.notification_manager.send("CRITICAL", f"Paper Trading 运行失败: {session.session_id}", str(exc))
        return results

    def _load_market_data(self, session: PaperTradingSession, run_date: pd.Timestamp, *, use_cache: bool) -> dict[str, pd.DataFrame]:
        provider = self.data_provider or get_data_provider(session.data_provider_id)
        return provider.get_history(
            session.symbols,
            pd.Timestamp(session.start_date).date(),
            run_date.date(),
            adjust=session.adjust,
            use_cache=use_cache,
        )

    def _generate_decision(
        self,
        strategy: StrategyBase,
        market_data: Mapping[str, pd.DataFrame],
        session: PaperTradingSession,
        current_date: pd.Timestamp,
    ) -> StrategyDecision | None:
        return strategy.generate_target_weights(
            market_data=market_data,
            current_date=current_date,
            symbols=session.symbols,
            params=strategy.merge_params(session.strategy_params),
            state={},
        )

    def _build_orders(
        self,
        *,
        session: PaperTradingSession,
        portfolio: PaperPortfolio,
        market_data: Mapping[str, pd.DataFrame],
        prices: Mapping[str, float],
        target_weights: Mapping[str, float],
        market_rule: MarketRule,
        current_date: pd.Timestamp,
    ) -> list[dict[str, Any]]:
        checker = TradeConstraintChecker(
            rule=market_rule,
            commission_model=CommissionModel(float(session.commission)),
            slippage_model=_slippage_model(market_rule),
        )
        total_value = portfolio.get_portfolio_value(prices)
        orders: list[dict[str, Any]] = []
        for symbol in sorted(set(session.symbols) | set(portfolio.positions) | set(target_weights)):
            price = float(prices.get(symbol, 0.0))
            if price <= 0 or total_value <= 0:
                continue
            current_shares = float(portfolio.positions.get(symbol, 0.0))
            current_value = current_shares * price
            target_value = float(target_weights.get(symbol, 0.0)) * total_value
            requested_size = (target_value - current_value) / price
            if abs(requested_size) < 1e-9:
                continue
            bar = _bar_for_execution(symbol=symbol, frame=market_data[symbol], date=current_date, rule=market_rule)
            decision = checker.evaluate(
                requested_size=requested_size,
                bar=bar,
                cash=portfolio.cash,
                current_position_size=current_shares,
                volatility=None,
            )
            order = {
                "date": current_date.strftime("%Y-%m-%d"),
                "session_id": session.session_id,
                "symbol": symbol,
                "asset_type": bar.asset_type,
                "side": "buy" if requested_size > 0 else "sell",
                "status": decision.status,
                "requested_size": float(requested_size),
                "adjusted_size": float(decision.adjusted_size),
                "price": float(decision.execution_price),
                "target_weight": float(target_weights.get(symbol, 0.0)),
                "expected_value": float(decision.expected_value),
                "commission": float(decision.expected_commission),
                "stamp_tax": float(decision.expected_stamp_tax),
                "transfer_fee": float(decision.expected_transfer_fee),
                "total_fee": float(decision.expected_total_fee),
                "reject_reason": decision.reject_reason,
                "slippage_bps": float(decision.slippage_bps),
            }
            if decision.status == "rejected":
                self.audit_logger.log_market_constraint(date=current_date, symbol=symbol, status=decision.status, reason=decision.reject_reason)
            orders.append(order)
        return orders

    def _submit_orders_to_oms(
        self,
        *,
        raw_orders: list[dict[str, Any]],
        portfolio: PaperPortfolio,
        prices: Mapping[str, float],
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
    ) -> list[dict[str, Any]]:
        if not raw_orders:
            return []
        portfolio_value = portfolio.get_portfolio_value(prices)
        context = PreTradeContext(
            portfolio_value=portfolio_value,
            current_positions=dict(portfolio.positions),
            current_weights=portfolio.get_weights(prices),
            market_data=market_data,
            prices=prices,
        )
        manager = self.order_manager or OrderManager(
            pretrade_checker=PreTradeChecker(
                PreTradeConfig(
                    enable_concentration=False,
                    enable_liquidity=True,
                    enable_max_order_value=False,
                )
            ),
            default_context=context,
            kill_switch=self.kill_switch or KillSwitch(),
            audit_logger=self.audit_logger,
            broker_adapter=self.broker_adapter or SimulatedBroker(
                initial_cash=portfolio.cash,
                market_prices={symbol: float(price) for symbol, price in prices.items()},
            ),
            auto_fill=True,
        )
        submitted_rows: list[dict[str, Any]] = []
        for raw_order in raw_orders:
            oms_order = _order_from_paper_row(raw_order)
            if raw_order.get("status") == "rejected":
                manager.order_book.add(oms_order)
                oms_order.mark_rejected(str(raw_order.get("reject_reason") or "market_constraint_rejected"))
                manager.order_book.update(oms_order)
            else:
                oms_order = manager.submit_order(oms_order, context=context)
            submitted_rows.append(_paper_row_from_oms(raw_order, oms_order, current_date=current_date))
        return submitted_rows


def _latest_prices(market_data: Mapping[str, pd.DataFrame], current_date: pd.Timestamp) -> dict[str, float]:
    prices: dict[str, float] = {}
    for symbol, frame in market_data.items():
        data = frame.copy()
        data.index = pd.DatetimeIndex(pd.to_datetime(data.index))
        available = data.loc[data.index <= current_date]
        if available.empty:
            continue
        prices[symbol] = float(available["close"].iloc[-1])
    return prices


def _bar_for_execution(*, symbol: str, frame: pd.DataFrame, date: pd.Timestamp, rule: MarketRule) -> BarState:
    data = frame.copy()
    data.index = pd.DatetimeIndex(pd.to_datetime(data.index))
    available = data.loc[data.index <= date]
    if available.empty:
        raise KeyError(f"{symbol} 缺少 {date:%Y-%m-%d} 之前的行情")
    row = available.iloc[-1]
    is_st = bool(row.get("is_st", False))
    effective_rule = resolve_market_rule_for_symbol(rule, symbol, is_st=is_st)
    close = float(row["close"])
    previous = available.iloc[-2] if len(available) > 1 else row
    previous_close = float(previous["close"])
    return BarState(
        date=date,
        symbol=symbol,
        open=close,
        high=float(row.get("high", close)),
        low=float(row.get("low", close)),
        close=close,
        volume=float(row.get("volume", 0.0)),
        amount=float(row.get("amount")) if "amount" in row.index and pd.notna(row.get("amount")) else None,
        limit_up=float(row.get("limit_up")) if "limit_up" in row.index and pd.notna(row.get("limit_up")) else previous_close * (1 + effective_rule.price_limit_pct),
        limit_down=float(row.get("limit_down")) if "limit_down" in row.index and pd.notna(row.get("limit_down")) else previous_close * (1 - effective_rule.price_limit_pct),
        is_suspended=bool(row.get("is_suspended", False)),
        is_tradable=bool(row.get("is_tradable", True)),
        asset_type=effective_rule.asset_type,
        is_st=is_st,
    )


def _slippage_model(rule: MarketRule) -> FixedBpsSlippageModel | SqrtImpactSlippageModel:
    if rule.slippage_model == "sqrt_impact":
        return SqrtImpactSlippageModel(
            impact_coefficient=rule.impact_coefficient,
            max_bps=rule.impact_max_bps,
            fallback_bps=rule.slippage_bps,
        )
    return FixedBpsSlippageModel(slippage_bps=rule.slippage_bps)


def _current_drawdown(portfolio: PaperPortfolio, current_value: float) -> float:
    values = [float(row.get("value", 0.0)) for row in portfolio.equity_history if row.get("value") is not None]
    peak = max(values + [current_value]) if values or current_value else current_value
    if peak <= 0:
        return 0.0
    return float(current_value / peak - 1.0)


def _order_from_paper_row(row: Mapping[str, Any]) -> Order:
    adjusted = float(row.get("adjusted_size", row.get("requested_size", 0.0)) or 0.0)
    direction = OrderDirection.BUY if str(row.get("side", "")).lower() == "buy" else OrderDirection.SELL
    quantity = abs(adjusted) if abs(adjusted) > 1e-12 else abs(float(row.get("requested_size", 0.0) or 0.0))
    return Order(
        symbol=str(row["symbol"]),
        direction=direction,
        quantity=quantity,
        price=float(row.get("price", 0.0) or 0.0),
        asset_type=str(row.get("asset_type", "etf")),
        source=str(row.get("source", "strategy_signal")),
        metadata={
            "paper_session_id": row.get("session_id"),
            "requested_size": row.get("requested_size"),
            "expected_value": row.get("expected_value"),
            "market_status": row.get("status"),
            "run_date": row.get("date"),
        },
    )


def _paper_row_from_oms(row: Mapping[str, Any], order: Order, *, current_date: pd.Timestamp) -> dict[str, Any]:
    status_map = {
        OrderStatus.FILLED: "filled",
        OrderStatus.PARTIAL_FILL: "partially_filled",
        OrderStatus.REJECTED: "rejected",
        OrderStatus.CANCELLED: "cancelled",
    }
    status = status_map.get(order.status, order.status.value.lower())
    updated = dict(row)
    updated["order_id"] = order.order_id
    updated["oms_status"] = order.status.value
    updated["source"] = order.source
    updated["status"] = status
    updated["filled_quantity"] = float(order.filled_quantity)
    updated["filled_price"] = order.filled_price
    if order.status == OrderStatus.REJECTED:
        updated["adjusted_size"] = 0.0
        updated["reject_reason"] = order.reject_reason
    elif order.status == OrderStatus.CANCELLED:
        updated["adjusted_size"] = 0.0
        updated["cancel_reason"] = order.cancel_reason
    elif order.status == OrderStatus.FILLED:
        updated["price"] = float(order.filled_price if order.filled_price is not None else updated.get("price", 0.0))
        sign = 1.0 if order.direction == OrderDirection.BUY else -1.0
        updated["adjusted_size"] = sign * float(order.filled_quantity or order.quantity)
    updated["oms_updated_at"] = current_date.strftime("%Y-%m-%d")
    return updated

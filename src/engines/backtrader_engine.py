from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, time
from typing import Any, Mapping

import pandas as pd

from src.market.instruments import currency_for_symbol
from src.engines.base import BacktestConfig, BacktestEngine, BacktestResult
from src.market import (
    BarState,
    CashPolicy,
    CommissionModel,
    FixedBpsSlippageModel,
    MarketRule,
    SqrtImpactSlippageModel,
    TradeConstraintChecker,
    get_asset_profile,
    is_t1_sell_blocked,
)
from src.logging import AuditLogger, get_logger
from src.risk import PortfolioConstraintConfig, PortfolioConstraintEngine, PortfolioConstraintResult, RiskContext
from src.strategies.base import Signal, StrategyBase, StrategyDecision


logger = get_logger(__name__)


class BacktraderEngine(BacktestEngine):
    """Backtrader implementation kept behind the BacktestEngine boundary."""

    engine_name = "backtrader"

    def run(
        self,
        market_data: Mapping[str, pd.DataFrame],
        strategy: StrategyBase,
        config: BacktestConfig,
    ) -> BacktestResult:
        try:
            import backtrader as bt
        except ImportError as exc:
            raise ImportError("缺少 backtrader，请先运行: pip install -r requirements.txt") from exc

        symbols = list(config.symbols)
        if not symbols:
            raise ValueError("至少需要一个标的才能回测。")
        currencies = {market_data[s].attrs.get("currency", currency_for_symbol(s)) for s in symbols if s in market_data}
        currencies.discard("")
        if len(currencies) > 1:
            raise ValueError("暂不支持跨币种组合回测，请分别研究港股/美股/A股；尚未接入历史汇率换算。")
        overseas = any(market_data[s].attrs.get("market") in {"HK", "US"} for s in symbols if s in market_data)
        if overseas and config.market_rule and config.market_rule.enable_market_constraints:
            raise ValueError("港美股目前支持佣金研究模式，请关闭 A 股真实交易约束。")
        logger.info(
            "backtest_start engine=%s strategy=%s symbols=%s start=%s end=%s",
            self.engine_name,
            strategy.spec.strategy_id,
            ",".join(symbols),
            config.start_date,
            config.end_date,
        )

        market_rule = config.market_rule or MarketRule()
        cash_policy = config.cash_policy or CashPolicy()
        portfolio_constraints = config.portfolio_constraints or PortfolioConstraintConfig()
        cerebro = bt.Cerebro(stdstats=False)
        cerebro.broker.setcash(float(config.initial_cash))
        cerebro.broker.setcommission(commission=float(config.commission))
        if market_rule.enable_market_constraints and market_rule.enable_slippage and market_rule.slippage_bps:
            cerebro.broker.set_slippage_perc(
                market_rule.slippage_bps / 10_000.0,
                slip_open=True,
                slip_limit=True,
                slip_match=True,
                slip_out=False,
            )

        data_by_name: dict[str, Any] = {}
        for symbol in symbols:
            if symbol not in market_data:
                raise ValueError(f"缺少标的行情: {symbol}")

            feed_frame = self._prepare_feed_frame(market_data[symbol])
            data_feed = bt.feeds.PandasData(
                dataname=feed_frame,
                fromdate=datetime.combine(config.start_date, time.min),
                todate=datetime.combine(config.end_date, time.max),
                openinterest=None,
            )
            cerebro.adddata(data_feed, name=symbol)
            data_by_name[symbol] = data_feed

        adapter_cls = self._build_adapter_class(bt)
        cerebro.addstrategy(
            adapter_cls,
            core_strategy=strategy,
            market_data=market_data,
            symbols=symbols,
            strategy_params=dict(config.strategy_params),
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            commission_rate=float(config.commission),
            universe_provider=config.universe_provider,
        )

        try:
            run_result = cerebro.run(maxcpus=1)
        except Exception:
            logger.exception("backtest_failed engine=%s strategy=%s", self.engine_name, strategy.spec.strategy_id)
            raise
        adapter = run_result[0]
        final_value = float(cerebro.broker.getvalue())
        positions = self._collect_positions(cerebro, data_by_name)
        logger.info(
            "backtest_completed engine=%s strategy=%s final_value=%.4f orders=%d trades=%d",
            self.engine_name,
            strategy.spec.strategy_id,
            final_value,
            len(adapter.order_records),
            len(adapter.trade_records),
        )

        return BacktestResult(
            equity_curve=pd.DataFrame(adapter.value_records),
            rebalances=pd.DataFrame(adapter.rebalance_records),
            orders=pd.DataFrame(adapter.order_records),
            trades=pd.DataFrame(adapter.trade_records),
            positions=positions,
            position_history=pd.DataFrame(adapter.position_history_records),
            rebalance_plans=pd.DataFrame(adapter.rebalance_plan_records),
            cash_records=pd.DataFrame(adapter.cash_records),
            final_value=final_value,
            initial_cash=float(config.initial_cash),
            engine_name=self.engine_name,
            strategy_id=strategy.spec.strategy_id,
        )

    def _prepare_feed_frame(self, df: pd.DataFrame) -> pd.DataFrame:
        required = ["open", "high", "low", "close", "volume"]
        missing = [field for field in required if field not in df.columns]
        if missing:
            raise ValueError(f"回测行情缺少字段: {', '.join(missing)}")

        feed_frame = df.copy()
        feed_frame.index = pd.DatetimeIndex(feed_frame.index)
        feed_frame = feed_frame.sort_index()
        optional = ["amount", "limit_up", "limit_down", "is_suspended", "is_tradable"]
        columns = [field for field in [*required, *optional] if field in feed_frame.columns]
        feed_frame = feed_frame[columns].dropna(subset=["open", "high", "low", "close"])
        feed_frame["openinterest"] = 0
        return feed_frame

    def _build_adapter_class(self, bt: Any) -> type:
        class TargetWeightBacktraderAdapter(bt.Strategy):
            params = (
                ("core_strategy", None),
                ("market_data", None),
                ("symbols", None),
                ("strategy_params", None),
                ("market_rule", None),
                ("cash_policy", None),
                ("portfolio_constraints", None),
                ("commission_rate", 0.0),
                ("universe_provider", None),
            )

            def __init__(self) -> None:
                self.core_strategy: StrategyBase = self.p.core_strategy
                self.market_data: Mapping[str, pd.DataFrame] = self.p.market_data
                self.symbols: list[str] = list(self.p.symbols)
                self.strategy_params: dict[str, Any] = dict(self.p.strategy_params)
                self.market_rule: MarketRule = self.p.market_rule
                self.cash_policy: CashPolicy = self.p.cash_policy
                self.portfolio_constraints: PortfolioConstraintConfig = self.p.portfolio_constraints
                self.universe_provider = self.p.universe_provider
                self.portfolio_constraint_engine = PortfolioConstraintEngine(self.portfolio_constraints)
                self.constraint_checker = TradeConstraintChecker(
                    rule=self.market_rule,
                    commission_model=CommissionModel(float(self.p.commission_rate)),
                    slippage_model=self._build_slippage_model(),
                )
                self.state: dict[str, Any] = {}
                self.rebalance_records: list[dict[str, Any]] = []
                self.order_records: list[dict[str, Any]] = []
                self.trade_records: list[dict[str, Any]] = []
                self.value_records: list[dict[str, Any]] = []
                self.position_history_records: list[dict[str, Any]] = []
                self.rebalance_plan_records: list[dict[str, Any]] = []
                self.cash_records: list[dict[str, Any]] = []
                self.data_by_name = {data._name: data for data in self.datas}
                self.order_context: dict[int, dict[str, Any]] = {}
                self.pending_buy_plan: dict[str, Any] | None = None
                self.last_value: float | None = None
                self.running_peak: float | None = None
                self.current_forced_sell_symbols: set[str] = set()
                self.audit_logger = AuditLogger()
                self.last_buy_dates: dict[str, str] = {}

            def next(self) -> None:
                current_date = pd.Timestamp(self.datas[0].datetime.date(0))
                self._record_value(current_date)
                self._record_cash(current_date, note="bar_start")
                try:
                    if self.market_rule.enable_market_constraints and self.pending_buy_plan is not None:
                        self._execute_pending_buy_plan(current_date)

                    tradable_symbols = self._tradable_symbols(current_date)
                    forced_sell_symbols = set(self._forced_sell_symbols(current_date, tradable_symbols))
                    self.current_forced_sell_symbols = forced_sell_symbols
                    strategy_symbols = [symbol for symbol in tradable_symbols if symbol not in forced_sell_symbols]

                    decision = self.core_strategy.generate_target_weights(
                        market_data=self.market_data,
                        current_date=current_date,
                        symbols=strategy_symbols,
                        params=self.strategy_params,
                        state=self.state,
                    )
                    if decision is None:
                        if not forced_sell_symbols:
                            return
                        decision = self._zero_decision(current_date, reason="delist_forced_sell")

                    decision = self._normalize_decision_for_universe(
                        decision=decision,
                        current_date=current_date,
                        tradable_symbols=tradable_symbols,
                        forced_sell_symbols=forced_sell_symbols,
                    )
                    self._write_audit(
                        "log_signal",
                        date=current_date,
                        strategy_id=self.core_strategy.spec.strategy_id,
                        target_weights=decision.target_weights,
                    )

                    risk_result = self._apply_portfolio_constraints(decision=decision, current_date=current_date)
                    if risk_result.rules_applied or risk_result.adjustments:
                        self._write_audit(
                            "log_risk_adjustment",
                            date=current_date,
                            before=risk_result.raw_target_weights,
                            after=risk_result.constrained_target_weights,
                            rules=list(risk_result.rules_applied),
                        )
                    constrained_weights = risk_result.constrained_target_weights
                    selected_symbols = [signal.symbol for signal in decision.signals if signal.selected]
                    scores = {signal.symbol: signal.score for signal in decision.signals}
                    for symbol in self.symbols:
                        data = self.data_by_name.get(symbol)
                        if data is None or len(data) == 0:
                            continue
                        target = float(constrained_weights.get(symbol, 0.0))
                        if self.market_rule.enable_market_constraints:
                            self._stage_constrained_rebalance(
                                decision=decision,
                                risk_result=risk_result,
                                current_date=current_date,
                                forced_sell_symbols=forced_sell_symbols,
                            )
                            break
                        else:
                            if symbol in forced_sell_symbols and float(self.getposition(data).size) > 0:
                                order = self.sell(data=data, size=abs(float(self.getposition(data).size)))
                                if order is not None:
                                    self.order_context[order.ref] = {
                                        "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                                        "order_date": current_date.strftime("%Y-%m-%d"),
                                        "target_weight": target,
                                        "reason": "delist_forced_sell",
                                        "execution_stage": "delist_forced_sell",
                                        "constraint_status": "delist_forced_sell",
                                        "reject_reason": None,
                                        "price_capped": False,
                                        "slippage_bps": 0.0,
                                        "expected_price": None,
                                        "expected_size": None,
                                        "expected_value": None,
                                        "asset_type": self._asset_type_for_symbol(symbol),
                                    }
                                continue
                            order = self.order_target_percent(data=data, target=target)
                            if order is not None:
                                self.order_context[order.ref] = {
                                    "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                                    "order_date": current_date.strftime("%Y-%m-%d"),
                                    "target_weight": target,
                                    "reason": decision.reason,
                                    "constraint_status": None,
                                    "reject_reason": None,
                                    "price_capped": False,
                                    "slippage_bps": 0.0,
                                    "expected_price": None,
                                    "expected_size": None,
                                    "expected_value": None,
                                    "asset_type": self._asset_type_for_symbol(symbol),
                                }

                    for signal in decision.signals:
                        constrained_target = float(constrained_weights.get(signal.symbol, 0.0))
                        self.rebalance_records.append(
                            {
                                "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                                "symbol": signal.symbol,
                                "score": signal.score,
                                "selected": signal.selected,
                                "target_weight": constrained_target,
                                "raw_target_weight": signal.target_weight,
                                "constrained_target_weight": constrained_target,
                                "selected_symbols": ",".join(selected_symbols),
                                "scores": scores,
                                "target_weights": dict(constrained_weights),
                                "raw_target_weights": dict(risk_result.raw_target_weights),
                                "constrained_target_weights": dict(constrained_weights),
                                "risk_adjustments": [asdict(record) for record in risk_result.adjustments],
                                "risk_rules_applied": list(risk_result.rules_applied),
                                "reason": decision.reason,
                            }
                        )
                finally:
                    self._record_position_history(current_date)

            def _stage_constrained_rebalance(
                self,
                *,
                decision: Any,
                risk_result: PortfolioConstraintResult,
                current_date: pd.Timestamp,
                forced_sell_symbols: set[str] | None = None,
            ) -> None:
                planned_sells: list[dict[str, Any]] = []
                planned_buys: list[dict[str, Any]] = []
                current_weights = self._current_weights()
                target_weights = risk_result.constrained_target_weights
                for symbol in self.symbols:
                    data = self.data_by_name[symbol]
                    target = float(target_weights.get(symbol, 0.0))
                    requested_size = self._estimate_target_order_size(data=data, target=target)
                    if abs(requested_size) < 1e-9:
                        continue
                    item = {"symbol": symbol, "target_weight": target, "requested_size": requested_size}
                    if requested_size < 0:
                        planned_sells.append(item)
                    else:
                        planned_buys.append(item)

                cash_before = float(self.broker.getcash())
                cash_buffer = self.cash_policy.reserve_amount(cash_before)
                planned_orders = [
                    {**item, "side": "sell"} for item in planned_sells
                ] + [
                    {**item, "side": "buy"} for item in planned_buys
                ]
                if planned_orders:
                    self._write_audit("log_order", date=current_date, orders=planned_orders)
                self.rebalance_plan_records.append(
                    {
                        "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                        "execution_stage": "sell_phase",
                        "target_weights": dict(target_weights),
                        "raw_target_weights": dict(risk_result.raw_target_weights),
                        "constrained_target_weights": dict(target_weights),
                        "risk_adjustments": [asdict(record) for record in risk_result.adjustments],
                        "risk_rules_applied": list(risk_result.rules_applied),
                        "current_weights": current_weights,
                        "planned_sells": planned_sells,
                        "planned_buys": planned_buys,
                        "cash_before": cash_before,
                        "expected_cash_after_sells": cash_before,
                        "available_cash_for_buys": self.cash_policy.spendable_cash(cash_before),
                        "cash_buffer": cash_buffer,
                        "notes": "sell orders submitted first; buys wait for confirmed cash",
                    }
                )

                self.pending_buy_plan = {
                    "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                    "order_date": current_date.strftime("%Y-%m-%d"),
                    "reason": decision.reason,
                    "target_weights": dict(target_weights),
                    "raw_target_weights": dict(risk_result.raw_target_weights),
                    "constrained_target_weights": dict(target_weights),
                    "risk_adjustments": [asdict(record) for record in risk_result.adjustments],
                    "risk_rules_applied": list(risk_result.rules_applied),
                    "planned_buys": planned_buys,
                    "buy_submitted": False,
                }

                for item in planned_sells:
                    self._submit_constrained_order(
                        symbol=item["symbol"],
                        data=self.data_by_name[item["symbol"]],
                        target=item["target_weight"],
                        decision=decision,
                        current_date=current_date,
                        execution_stage="delist_forced_sell" if forced_sell_symbols and item["symbol"] in forced_sell_symbols else "sell_phase",
                        available_cash_override=float(self.broker.getcash()),
                    )

                if not planned_sells:
                    self._execute_pending_buy_plan(current_date)

            def _execute_pending_buy_plan(self, current_date: pd.Timestamp) -> None:
                if self.pending_buy_plan is None or self.pending_buy_plan.get("buy_submitted"):
                    return
                planned_buys = list(self.pending_buy_plan["planned_buys"])
                cash_before = float(self.broker.getcash())
                spendable_cash = self.cash_policy.spendable_cash(cash_before)
                cash_buffer = self.cash_policy.reserve_amount(cash_before)
                self.rebalance_plan_records.append(
                    {
                        "signal_date": self.pending_buy_plan["signal_date"],
                        "execution_stage": "buy_phase",
                        "target_weights": self.pending_buy_plan["target_weights"],
                        "raw_target_weights": self.pending_buy_plan["raw_target_weights"],
                        "constrained_target_weights": self.pending_buy_plan["constrained_target_weights"],
                        "risk_adjustments": self.pending_buy_plan["risk_adjustments"],
                        "risk_rules_applied": self.pending_buy_plan["risk_rules_applied"],
                        "current_weights": self._current_weights(),
                        "planned_sells": [],
                        "planned_buys": planned_buys,
                        "cash_before": cash_before,
                        "expected_cash_after_sells": cash_before,
                        "available_cash_for_buys": spendable_cash,
                        "cash_buffer": cash_buffer,
                        "notes": "buy orders use confirmed broker cash only",
                    }
                )
                available_cash = spendable_cash
                for item in planned_buys:
                    before_cash = float(self.broker.getcash())
                    self._submit_constrained_order(
                        symbol=item["symbol"],
                        data=self.data_by_name[item["symbol"]],
                        target=item["target_weight"],
                        decision=_PendingDecision(
                            date=pd.Timestamp(self.pending_buy_plan["signal_date"]),
                            reason=self.pending_buy_plan["reason"],
                        ),
                        current_date=current_date,
                        execution_stage="buy_phase",
                        available_cash_override=available_cash,
                    )
                    submitted_value = self._last_submitted_expected_value()
                    available_cash = max(available_cash - submitted_value, 0.0)
                    if before_cash < -1e-6:
                        break
                self.pending_buy_plan["buy_submitted"] = True
                self.pending_buy_plan = None

            def _submit_constrained_order(
                self,
                *,
                symbol: str,
                data: Any,
                target: float,
                decision: Any,
                current_date: pd.Timestamp,
                execution_stage: str = "single_phase",
                available_cash_override: float | None = None,
            ) -> None:
                execution_date = self._next_execution_date(symbol=symbol, current_date=current_date)
                forced_sell = symbol in self.current_forced_sell_symbols or execution_stage == "delist_forced_sell"
                if execution_date is None:
                    self._record_synthetic_order(
                        symbol=symbol,
                        signal_date=pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                        order_date=current_date.strftime("%Y-%m-%d"),
                        executed_date=None,
                        target_weight=target,
                        status="rejected",
                        reject_reason="missing_execution_bar",
                        execution_stage=execution_stage,
                        reason="delist_forced_sell" if forced_sell else getattr(decision, "reason", ""),
                    )
                    return

                requested_size = self._estimate_target_order_size(data=data, target=target)
                if abs(requested_size) < 1e-9:
                    return
                if forced_sell:
                    current_size = abs(float(self.getposition(data).size))
                    if current_size <= 0:
                        return
                    order = self.sell(data=data, size=current_size)
                    if order is not None:
                        self.order_context[order.ref] = {
                            "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                            "order_date": current_date.strftime("%Y-%m-%d"),
                            "target_weight": target,
                            "reason": "delist_forced_sell",
                            "execution_stage": "delist_forced_sell",
                            "constraint_status": "delist_forced_sell",
                            "reject_reason": None,
                            "price_capped": False,
                            "slippage_bps": 0.0,
                            "expected_price": None,
                            "expected_size": requested_size,
                            "expected_value": None,
                            "expected_commission": None,
                            "expected_stamp_tax": None,
                            "expected_transfer_fee": None,
                            "expected_total_fee": None,
                            "max_fill_shares": None,
                            "asset_type": self._asset_type_for_symbol(symbol),
                        }
                    return
                try:
                    bar = BarState.from_frame(
                        symbol=symbol,
                        frame=self.market_data[symbol],
                        execution_date=execution_date,
                        rule=self.market_rule,
                    )
                except Exception:
                    self._record_synthetic_order(
                        symbol=symbol,
                        signal_date=pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                        order_date=current_date.strftime("%Y-%m-%d"),
                        executed_date=execution_date.strftime("%Y-%m-%d"),
                        target_weight=target,
                        status="rejected",
                        reject_reason="missing_execution_bar",
                        execution_stage=execution_stage,
                        reason="delist_forced_sell" if forced_sell else getattr(decision, "reason", ""),
                    )
                    return

                decision_result = self.constraint_checker.evaluate(
                    requested_size=requested_size,
                    bar=bar,
                    cash=float(self.broker.getcash()) if available_cash_override is None else float(available_cash_override),
                    current_position_size=float(self.getposition(data).size),
                    volatility=self._estimate_volatility(symbol=symbol, execution_date=execution_date),
                )
                if (
                    decision_result.adjusted_size < 0
                    and is_t1_sell_blocked(
                        symbol=symbol,
                        execution_date=execution_date.strftime("%Y-%m-%d"),
                        last_buy_dates=self.last_buy_dates,
                        asset_type_override=self.market_rule.asset_type_override,
                    )
                ):
                    self._record_synthetic_order(
                        symbol=symbol,
                        signal_date=pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                        order_date=current_date.strftime("%Y-%m-%d"),
                        executed_date=execution_date.strftime("%Y-%m-%d"),
                        target_weight=target,
                        status="rejected",
                        reject_reason="t1_sell_blocked",
                        requested_size=decision_result.requested_size,
                        adjusted_size=0.0,
                        price=decision_result.execution_price,
                        price_capped=decision_result.price_capped,
                        slippage_bps=decision_result.slippage_bps,
                        max_fill_shares=decision_result.max_fill_shares,
                        execution_stage=execution_stage,
                        reason=getattr(decision, "reason", ""),
                        asset_type=bar.asset_type,
                    )
                    return

                if not decision_result.should_submit:
                    self._record_synthetic_order(
                        symbol=symbol,
                        signal_date=pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                        order_date=current_date.strftime("%Y-%m-%d"),
                        executed_date=execution_date.strftime("%Y-%m-%d"),
                        target_weight=target,
                        status="rejected",
                        reject_reason=decision_result.reject_reason,
                        requested_size=decision_result.requested_size,
                        adjusted_size=decision_result.adjusted_size,
                        price=decision_result.execution_price,
                        price_capped=decision_result.price_capped,
                        slippage_bps=decision_result.slippage_bps,
                        max_fill_shares=decision_result.max_fill_shares,
                        execution_stage=execution_stage,
                        reason=getattr(decision, "reason", ""),
                        asset_type=bar.asset_type,
                    )
                    return

                order = self.buy(data=data, size=decision_result.adjusted_size) if decision_result.adjusted_size > 0 else self.sell(data=data, size=abs(decision_result.adjusted_size))
                if order is not None:
                    self.order_context[order.ref] = {
                        "signal_date": pd.Timestamp(decision.date).strftime("%Y-%m-%d"),
                        "order_date": current_date.strftime("%Y-%m-%d"),
                        "target_weight": target,
                        "reason": getattr(decision, "reason", ""),
                        "execution_stage": execution_stage,
                        "constraint_status": decision_result.status,
                        "reject_reason": decision_result.reject_reason,
                        "price_capped": decision_result.price_capped,
                        "slippage_bps": decision_result.slippage_bps,
                        "expected_price": decision_result.execution_price,
                        "expected_size": decision_result.adjusted_size,
                        "expected_value": decision_result.expected_value,
                        "expected_commission": decision_result.expected_commission,
                        "expected_stamp_tax": decision_result.expected_stamp_tax,
                        "expected_transfer_fee": decision_result.expected_transfer_fee,
                        "expected_total_fee": decision_result.expected_total_fee,
                        "max_fill_shares": decision_result.max_fill_shares,
                        "asset_type": bar.asset_type,
                    }

            def _tradable_symbols(self, current_date: pd.Timestamp) -> list[str]:
                if self.universe_provider is None:
                    return list(self.symbols)
                try:
                    symbols = self.universe_provider.get_tradable_symbols(
                        current_date,
                        market_data=self.market_data,
                        symbols=self.symbols,
                    )
                except Exception:
                    return list(self.symbols)
                symbol_set = set(str(symbol) for symbol in symbols)
                return [symbol for symbol in self.symbols if symbol in symbol_set]

            def _forced_sell_symbols(self, current_date: pd.Timestamp, tradable_symbols: Sequence[str]) -> list[str]:
                if self.universe_provider is None:
                    return []
                try:
                    symbols = self.universe_provider.get_forced_sell_symbols(
                        current_date,
                        market_data=self.market_data,
                        symbols=tradable_symbols,
                    )
                except Exception:
                    return []
                return [symbol for symbol in self.symbols if symbol in set(str(item) for item in symbols)]

            def _normalize_decision_for_universe(
                self,
                *,
                decision: StrategyDecision,
                current_date: pd.Timestamp,
                tradable_symbols: Sequence[str],
                forced_sell_symbols: set[str],
            ) -> StrategyDecision:
                raw_target_weights = {symbol: float(decision.target_weights.get(symbol, 0.0)) for symbol in self.symbols}
                signal_map = {signal.symbol: signal for signal in decision.signals}
                signals: list[Signal] = []
                tradable_set = set(str(symbol) for symbol in tradable_symbols)
                for symbol in self.symbols:
                    signal = signal_map.get(symbol)
                    if symbol not in tradable_set or symbol in forced_sell_symbols:
                        score = None if signal is None else signal.score
                        signals.append(Signal(symbol=symbol, score=score, selected=False, target_weight=0.0))
                        raw_target_weights[symbol] = 0.0
                        continue
                    if signal is None:
                        signals.append(Signal(symbol=symbol, score=None, selected=False, target_weight=0.0))
                        raw_target_weights[symbol] = 0.0
                        continue
                    signals.append(signal)
                return StrategyDecision(
                    date=pd.Timestamp(current_date),
                    target_weights=raw_target_weights,
                    signals=signals,
                    reason=decision.reason,
                )

            def _zero_decision(self, current_date: pd.Timestamp, *, reason: str) -> StrategyDecision:
                return StrategyDecision(
                    date=pd.Timestamp(current_date),
                    target_weights={symbol: 0.0 for symbol in self.symbols},
                    signals=[
                        Signal(symbol=symbol, score=None, selected=False, target_weight=0.0)
                        for symbol in self.symbols
                    ],
                    reason=reason,
                )

            def _build_slippage_model(self) -> Any:
                if str(self.market_rule.slippage_model).lower() == "sqrt_impact":
                    return SqrtImpactSlippageModel(
                        impact_coefficient=float(self.market_rule.impact_coefficient),
                        max_bps=float(self.market_rule.impact_max_bps),
                        fallback_bps=float(self.market_rule.slippage_bps),
                    )
                return FixedBpsSlippageModel(self.market_rule.slippage_bps)

            def _estimate_volatility(self, *, symbol: str, execution_date: pd.Timestamp) -> float | None:
                frame = self.market_data.get(symbol)
                if frame is None or "close" not in frame.columns:
                    return None
                history = frame.loc[frame.index < execution_date, "close"].tail(int(self.market_rule.impact_volatility_window) + 1)
                returns = pd.to_numeric(history, errors="coerce").pct_change().dropna()
                if returns.empty:
                    return None
                return float(returns.std(ddof=0))

            def _estimate_target_order_size(self, *, data: Any, target: float) -> float:
                portfolio_value = float(self.broker.getvalue())
                price = float(data.close[0])
                current_size = float(self.getposition(data).size)
                if price <= 0:
                    return 0.0
                target_size = portfolio_value * target / price
                return target_size - current_size

            def _current_weights(self) -> dict[str, float]:
                portfolio_value = float(self.broker.getvalue())
                if portfolio_value == 0:
                    return {symbol: 0.0 for symbol in self.symbols}
                weights: dict[str, float] = {}
                for symbol in self.symbols:
                    data = self.data_by_name[symbol]
                    weights[symbol] = float(self.getposition(data).size) * float(data.close[0]) / portfolio_value
                return weights

            def _apply_portfolio_constraints(self, *, decision: Any, current_date: pd.Timestamp) -> PortfolioConstraintResult:
                portfolio_value = float(self.broker.getvalue())
                cash = float(self.broker.getcash())
                if self.running_peak and self.running_peak > 0:
                    current_drawdown = portfolio_value / self.running_peak - 1.0
                else:
                    current_drawdown = 0.0
                return self.portfolio_constraint_engine.apply(
                    date=current_date,
                    raw_target_weights=dict(decision.target_weights),
                    context=RiskContext(
                        current_weights=self._current_weights(),
                        cash_weight=cash / portfolio_value if portfolio_value else 0.0,
                        portfolio_value=portfolio_value,
                        current_drawdown=current_drawdown,
                    ),
                )

            def _last_submitted_expected_value(self) -> float:
                if not self.order_records:
                    return 0.0
                last = self.order_records[-1]
                if last.get("status") == "rejected":
                    return 0.0
                return float(last.get("expected_value") or 0.0) + float(last.get("commission") or 0.0)

            def _next_execution_date(self, *, symbol: str, current_date: pd.Timestamp) -> pd.Timestamp | None:
                frame = self.market_data[symbol]
                future_dates = frame.index[frame.index > current_date]
                if len(future_dates) == 0:
                    return None
                return pd.Timestamp(future_dates[0])

            def _record_synthetic_order(
                self,
                *,
                symbol: str,
                signal_date: str,
                order_date: str,
                executed_date: str | None,
                target_weight: float,
                status: str,
                reject_reason: str | None,
                reason: str = "",
                requested_size: float = 0.0,
                adjusted_size: float = 0.0,
                price: float = 0.0,
                price_capped: bool = False,
                slippage_bps: float = 0.0,
                max_fill_shares: float | None = None,
                execution_stage: str = "single_phase",
                asset_type: str | None = None,
            ) -> None:
                self.order_records.append(
                    {
                        "symbol": symbol,
                        "asset_type": asset_type or self._asset_type_for_symbol(symbol),
                        "ref": None,
                        "status": status,
                        "signal_date": signal_date,
                        "order_date": order_date,
                        "executed_date": executed_date,
                        "order_type": "market",
                        "execution_stage": execution_stage,
                        "is_buy": requested_size > 0,
                        "target_weight": target_weight,
                        "reason": reason,
                        "created_size": requested_size,
                        "created_price": price,
                        "size": adjusted_size,
                        "price": price,
                        "value": 0.0,
                        "commission": 0.0,
                        "stamp_tax": 0.0,
                        "transfer_fee": 0.0,
                        "total_fee": 0.0,
                        "constraint_status": status,
                        "reject_reason": reject_reason,
                        "price_capped": price_capped,
                        "slippage_bps": slippage_bps,
                        "expected_price": price,
                        "expected_size": adjusted_size,
                        "expected_value": 0.0,
                        "expected_commission": 0.0,
                        "expected_stamp_tax": 0.0,
                        "expected_transfer_fee": 0.0,
                        "expected_total_fee": 0.0,
                        "max_fill_shares": max_fill_shares,
                    }
                )
                if status != "Completed":
                    self._write_audit(
                        "log_market_constraint",
                        date=order_date,
                        symbol=symbol,
                        status=status,
                        reason=reject_reason,
                    )

            def notify_order(self, order: Any) -> None:
                status_name = order.getstatusname()
                symbol = getattr(order.data, "_name", "")
                executed = order.executed
                context = self.order_context.get(order.ref, {})
                asset_type = context.get("asset_type") or self._asset_type_for_symbol(symbol)
                executed_date = None
                if executed.dt:
                    executed_date = bt.num2date(executed.dt).date().isoformat()
                self.order_records.append(
                    {
                        "symbol": symbol,
                        "asset_type": asset_type,
                        "ref": order.ref,
                        "status": status_name,
                        "signal_date": context.get("signal_date"),
                        "order_date": context.get("order_date"),
                        "executed_date": executed_date,
                        "order_type": "market",
                        "execution_stage": context.get("execution_stage"),
                        "is_buy": bool(order.isbuy()),
                        "target_weight": context.get("target_weight"),
                        "reason": context.get("reason"),
                        "created_size": float(order.created.size or 0),
                        "created_price": float(order.created.price or 0),
                        "size": float(executed.size or 0),
                        "price": float(context.get("expected_price") or executed.price or 0),
                        "value": float(executed.value or 0),
                        "commission": float(executed.comm or 0),
                        "stamp_tax": float(context.get("expected_stamp_tax") or 0),
                        "transfer_fee": float(context.get("expected_transfer_fee") or 0),
                        "total_fee": float(context.get("expected_total_fee") or executed.comm or 0),
                        "constraint_status": context.get("constraint_status"),
                        "reject_reason": context.get("reject_reason"),
                        "price_capped": context.get("price_capped", False),
                        "slippage_bps": context.get("slippage_bps", 0.0),
                        "expected_price": context.get("expected_price"),
                        "expected_size": context.get("expected_size"),
                        "expected_value": context.get("expected_value"),
                        "expected_commission": context.get("expected_commission"),
                        "expected_stamp_tax": context.get("expected_stamp_tax"),
                        "expected_transfer_fee": context.get("expected_transfer_fee"),
                        "expected_total_fee": context.get("expected_total_fee"),
                        "max_fill_shares": context.get("max_fill_shares"),
                    }
                )
                if status_name == "Completed" and bool(order.isbuy()) and executed_date and str(asset_type) == "stock":
                    self.last_buy_dates[symbol] = executed_date
                self._write_audit(
                    "log_execution",
                    date=executed_date or context.get("order_date"),
                    execution=self.order_records[-1],
                )

            def notify_trade(self, trade: Any) -> None:
                if not trade.isclosed:
                    return
                close_datetime = bt.num2date(trade.dtclose).date().isoformat() if trade.dtclose else None
                self.trade_records.append(
                    {
                        "date": close_datetime,
                        "symbol": getattr(trade.data, "_name", ""),
                        "pnl": float(trade.pnl),
                        "pnl_comm": float(trade.pnlcomm),
                        "size": float(trade.size),
                        "price": float(trade.price),
                    }
                )

            def stop(self) -> None:
                current_date = pd.Timestamp(self.datas[0].datetime.date(0))
                self._record_value(current_date)
                self._record_position_history(current_date)

            def _write_audit(self, method_name: str, **kwargs: Any) -> None:
                try:
                    getattr(self.audit_logger, method_name)(**kwargs)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("audit_log_failed method=%s error=%s", method_name, exc)

            def _record_value(self, current_date: pd.Timestamp) -> None:
                value = float(self.broker.getvalue())
                if self.value_records and self.value_records[-1]["date"] == current_date.strftime("%Y-%m-%d"):
                    previous_record = dict(self.value_records[-1])
                    previous_record["value"] = value
                    previous_record["cash"] = float(self.broker.getcash())
                    self.value_records[-1] = previous_record
                    return

                returns = 0.0 if self.last_value in (None, 0.0) else value / self.last_value - 1.0
                self.running_peak = value if self.running_peak is None else max(self.running_peak, value)
                drawdown = value / self.running_peak - 1.0 if self.running_peak else 0.0
                self.last_value = value
                record = {
                    "date": current_date.strftime("%Y-%m-%d"),
                    "value": value,
                    "cash": float(self.broker.getcash()),
                    "returns": returns,
                    "drawdown": drawdown,
                }
                self.value_records.append(record)

            def _record_cash(self, current_date: pd.Timestamp, *, note: str) -> None:
                cash = float(self.broker.getcash())
                portfolio_value = float(self.broker.getvalue())
                reserved_cash = self.cash_policy.reserve_amount(cash) if self.market_rule.enable_market_constraints else 0.0
                self.cash_records.append(
                    {
                        "date": current_date.strftime("%Y-%m-%d"),
                        "cash": cash,
                        "portfolio_value": portfolio_value,
                        "reserved_cash": reserved_cash,
                        "available_cash": max(cash - reserved_cash, 0.0),
                        "note": note,
                    }
                )

            def _record_position_history(self, current_date: pd.Timestamp) -> None:
                date_text = current_date.strftime("%Y-%m-%d")
                if self.position_history_records and self.position_history_records[-1]["date"] == date_text:
                    self.position_history_records = [
                        record for record in self.position_history_records if record["date"] != date_text
                    ]
                cash = float(self.broker.getcash())
                portfolio_value = float(self.broker.getvalue())
                for symbol in self.symbols:
                    data = self.data_by_name[symbol]
                    size = float(self.getposition(data).size)
                    close = float(data.close[0]) if len(data) else 0.0
                    market_value = size * close
                    self.position_history_records.append(
                        {
                            "date": date_text,
                            "symbol": symbol,
                            "size": size,
                            "close": close,
                            "market_value": market_value,
                            "weight": market_value / portfolio_value if portfolio_value else 0.0,
                            "cash": cash,
                            "portfolio_value": portfolio_value,
                            "is_cash": False,
                            "asset_type": self._asset_type_for_symbol(symbol),
                        }
                    )

            def _asset_type_for_symbol(self, symbol: str) -> str:
                try:
                    return get_asset_profile(symbol, asset_type_override=self.market_rule.asset_type_override).asset_type.value
                except Exception:
                    return str(self.market_rule.asset_type or "etf")

        return TargetWeightBacktraderAdapter

    def _collect_positions(self, cerebro: Any, data_by_name: Mapping[str, Any]) -> pd.DataFrame:
        rows: list[dict[str, Any]] = []
        portfolio_value = float(cerebro.broker.getvalue())
        for symbol, data_feed in data_by_name.items():
            position = cerebro.broker.getposition(data_feed)
            size = float(position.size)
            price = float(data_feed.close[0]) if len(data_feed) else 0.0
            value = size * price
            rows.append(
                {
                    "date": pd.Timestamp(data_feed.datetime.date(0)).strftime("%Y-%m-%d") if len(data_feed) else None,
                    "symbol": symbol,
                    "size": size,
                    "price": price,
                    "market_value": value,
                    "weight": value / portfolio_value if portfolio_value else 0.0,
                }
            )
        return pd.DataFrame(rows)


class _PendingDecision:
    def __init__(self, *, date: pd.Timestamp, reason: str) -> None:
        self.date = date
        self.reason = reason

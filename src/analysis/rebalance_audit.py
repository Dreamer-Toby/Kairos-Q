from __future__ import annotations

from typing import Any

import pandas as pd


AUDIT_COLUMNS = [
    "rebalance_id",
    "strategy_id",
    "signal_date",
    "execution_start_date",
    "execution_end_date",
    "raw_target_weights",
    "raw_selected_symbols",
    "constrained_target_weights",
    "risk_rules_applied",
    "risk_adjustment_summary",
    "risk_adjustments",
    "planned_sells",
    "planned_buys",
    "sell_phase_status",
    "buy_phase_status",
    "rejected_orders",
    "rejected_reasons",
    "partially_filled_orders",
    "constraint_summary",
    "cash_before",
    "cash_after_sell_phase",
    "cash_after_buy_phase",
    "available_cash_for_buys",
    "cash_buffer",
    "cash_shortfall_flag",
    "executed_buys",
    "executed_sells",
    "total_buy_value",
    "total_sell_value",
    "total_commission",
    "slippage_impact_estimate",
    "post_rebalance_snapshot_date",
    "final_weights_at_snapshot",
    "final_positions",
    "final_weights",
    "target_weight_gap",
    "unfilled_target_summary",
    "audit_status",
    "main_reason_for_gap",
    "human_readable_summary",
]


class RebalanceAuditBuilder:
    """Build a readable rebalance audit table from structured backtest records."""

    def build(self, result: Any) -> pd.DataFrame:
        rebalances = _frame(getattr(result, "rebalances", None))
        plans = _frame(getattr(result, "rebalance_plans", None))
        orders = _frame(getattr(result, "orders", None))
        cash_records = _frame(getattr(result, "cash_records", None))
        equity_curve = _frame(getattr(result, "equity_curve", None))
        positions = _frame(getattr(result, "positions", None))
        position_history = _frame(getattr(result, "position_history", None))

        signal_dates = self._signal_dates(rebalances, plans, orders)
        if not signal_dates:
            return pd.DataFrame(columns=AUDIT_COLUMNS)

        rows: list[dict[str, Any]] = []
        for index, signal_date in enumerate(signal_dates, start=1):
            rebalance_rows = _filter_date(rebalances, "signal_date", signal_date)
            plan_rows = _filter_date(plans, "signal_date", signal_date)
            order_rows = _filter_date(orders, "signal_date", signal_date)

            raw_weights = self._target_weights(rebalance_rows, "raw_target_weights", "raw_target_weight")
            constrained_weights = self._target_weights(
                rebalance_rows,
                "constrained_target_weights",
                "constrained_target_weight",
                fallback_column="target_weights",
            )
            raw_selected = self._raw_selected_symbols(rebalance_rows, raw_weights)
            risk_rules = _first_list(rebalance_rows, "risk_rules_applied")
            risk_adjustments = _first_list(rebalance_rows, "risk_adjustments")

            planned_sells = self._planned_orders(plan_rows, "planned_sells")
            planned_buys = self._planned_orders(plan_rows, "planned_buys")
            completed = self._completed_orders(order_rows)
            rejected = self._rejected_orders(order_rows)
            partial = self._partial_orders(order_rows)
            rejected_reasons = _unique([row.get("reject_reason") for row in rejected if row.get("reject_reason")])
            cash_shortfall = self._cash_shortfall_flag(rejected_reasons, planned_buys, completed)

            execution_start = _min_date(order_rows, "order_date") or signal_date
            execution_end = _max_date(order_rows, "executed_date") or _max_date(order_rows, "order_date") or signal_date
            cash_before = _first_number(plan_rows, "cash_before")
            cash_after_sell = self._cash_after_sell_phase(plan_rows, cash_records, equity_curve, execution_start)
            cash_after_buy = _cash_at(equity_curve, execution_end)
            available_cash = _last_number(plan_rows, "available_cash_for_buys")
            cash_buffer = _last_number(plan_rows, "cash_buffer")

            executed_buys = [row for row in completed if float(row.get("size") or 0.0) > 0]
            executed_sells = [row for row in completed if float(row.get("size") or 0.0) < 0]
            snapshot_date = self._snapshot_date(position_history, execution_end, signal_date)
            snapshot_positions = self._snapshot_positions(position_history, snapshot_date)
            final_positions = _records(snapshot_positions) if not snapshot_positions.empty else _records(positions)
            final_weights = self._final_weights(snapshot_positions) if not snapshot_positions.empty else self._final_weights(positions)
            target_gap = self._target_gap(constrained_weights, final_weights)
            main_reason = self._main_reason_for_gap(
                target_gap=target_gap,
                rejected_reasons=rejected_reasons,
                partial_orders=partial,
                risk_rules=risk_rules,
                cash_shortfall=cash_shortfall,
            )
            audit_status = self._audit_status(
                target_gap=target_gap,
                rejected_reasons=rejected_reasons,
                partial_orders=partial,
                risk_rules=risk_rules,
            )
            constraint_summary = self._constraint_summary(rejected_reasons, partial)
            unfilled_summary = self._unfilled_summary(target_gap, main_reason)
            summary = self._summary(
                raw_selected=raw_selected,
                risk_rules=risk_rules,
                rejected_reasons=rejected_reasons,
                partial_orders=partial,
                cash_shortfall=cash_shortfall,
                target_gap=target_gap,
            )

            rows.append(
                {
                    "rebalance_id": f"RB{index:04d}",
                    "strategy_id": getattr(result, "strategy_id", ""),
                    "signal_date": signal_date,
                    "execution_start_date": execution_start,
                    "execution_end_date": execution_end,
                    "raw_target_weights": raw_weights,
                    "raw_selected_symbols": raw_selected,
                    "constrained_target_weights": constrained_weights,
                    "risk_rules_applied": risk_rules,
                    "risk_adjustment_summary": self._risk_adjustment_summary(risk_adjustments),
                    "risk_adjustments": risk_adjustments,
                    "planned_sells": planned_sells,
                    "planned_buys": planned_buys,
                    "sell_phase_status": self._phase_status(order_rows, "sell_phase"),
                    "buy_phase_status": self._phase_status(order_rows, "buy_phase"),
                    "rejected_orders": rejected,
                    "rejected_reasons": rejected_reasons,
                    "partially_filled_orders": partial,
                    "constraint_summary": constraint_summary,
                    "cash_before": cash_before,
                    "cash_after_sell_phase": cash_after_sell,
                    "cash_after_buy_phase": cash_after_buy,
                    "available_cash_for_buys": available_cash,
                    "cash_buffer": cash_buffer,
                    "cash_shortfall_flag": cash_shortfall,
                    "executed_buys": executed_buys,
                    "executed_sells": executed_sells,
                    "total_buy_value": self._total_value(executed_buys),
                    "total_sell_value": self._total_value(executed_sells),
                    "total_commission": sum(float(row.get("commission") or 0.0) for row in completed),
                    "slippage_impact_estimate": self._slippage_impact(completed),
                    "post_rebalance_snapshot_date": snapshot_date,
                    "final_weights_at_snapshot": final_weights,
                    "final_positions": final_positions,
                    "final_weights": final_weights,
                    "target_weight_gap": target_gap,
                    "unfilled_target_summary": unfilled_summary,
                    "audit_status": audit_status,
                    "main_reason_for_gap": main_reason,
                    "human_readable_summary": summary,
                }
            )

        return pd.DataFrame(rows, columns=AUDIT_COLUMNS)

    def _signal_dates(self, *frames: pd.DataFrame) -> list[str]:
        dates: list[str] = []
        for frame in frames:
            if not frame.empty and "signal_date" in frame.columns:
                dates.extend(_date_str(value) for value in frame["signal_date"].dropna().tolist())
        return sorted(set(dates))

    def _target_weights(
        self,
        rebalances: pd.DataFrame,
        dict_column: str,
        row_column: str,
        *,
        fallback_column: str | None = None,
    ) -> dict[str, float]:
        for column in [dict_column, fallback_column]:
            if column and column in rebalances.columns:
                value = _first_value(rebalances, column)
                if isinstance(value, dict):
                    return {str(symbol): float(weight) for symbol, weight in value.items()}

        if not rebalances.empty and {"symbol", row_column}.issubset(rebalances.columns):
            return {
                str(row["symbol"]): float(row[row_column])
                for _, row in rebalances.iterrows()
                if not _missing(row.get(row_column))
            }
        return {}

    def _raw_selected_symbols(self, rebalances: pd.DataFrame, raw_weights: dict[str, float]) -> list[str]:
        if not rebalances.empty and {"symbol", "selected"}.issubset(rebalances.columns):
            selected = [str(row["symbol"]) for _, row in rebalances.iterrows() if bool(row.get("selected"))]
            if selected:
                return selected
        return [symbol for symbol, weight in raw_weights.items() if weight > 0]

    def _planned_orders(self, plans: pd.DataFrame, column: str) -> list[dict[str, Any]]:
        orders: list[dict[str, Any]] = []
        if plans.empty or column not in plans.columns:
            return orders
        for value in plans[column].tolist():
            if isinstance(value, list):
                orders.extend(item for item in value if isinstance(item, dict))
        return orders

    def _completed_orders(self, orders: pd.DataFrame) -> list[dict[str, Any]]:
        if orders.empty or "status" not in orders.columns:
            return []
        rows = orders[orders["status"].astype(str).str.lower() == "completed"]
        rows = rows[pd.to_numeric(rows.get("size", 0.0), errors="coerce").fillna(0.0).abs() > 0]
        return _records(rows)

    def _rejected_orders(self, orders: pd.DataFrame) -> list[dict[str, Any]]:
        if orders.empty:
            return []
        status = orders["status"].astype(str).str.lower() if "status" in orders.columns else pd.Series("", index=orders.index)
        reasons = orders["reject_reason"].apply(lambda value: not _missing(value)) if "reject_reason" in orders.columns else pd.Series(False, index=orders.index)
        rejected = orders[status.isin({"rejected", "canceled", "cancelled", "margin"}) | reasons]
        return _records(rejected)

    def _partial_orders(self, orders: pd.DataFrame) -> list[dict[str, Any]]:
        if orders.empty or "constraint_status" not in orders.columns:
            return []
        status = orders["status"].astype(str).str.lower() if "status" in orders.columns else pd.Series("", index=orders.index)
        partial = orders[(status == "completed") & (orders["constraint_status"].astype(str) == "partially_filled")]
        return _records(partial)

    def _cash_shortfall_flag(
        self,
        rejected_reasons: list[str],
        planned_buys: list[dict[str, Any]],
        completed_orders: list[dict[str, Any]],
    ) -> bool:
        if any("cash" in reason for reason in rejected_reasons):
            return True
        completed_by_symbol = {row.get("symbol"): abs(float(row.get("expected_size") or row.get("size") or 0.0)) for row in completed_orders}
        for plan in planned_buys:
            symbol = plan.get("symbol")
            requested = abs(float(plan.get("requested_size") or 0.0))
            filled = completed_by_symbol.get(symbol)
            if requested > 0 and filled is not None and filled + 1e-9 < requested:
                return True
        return False

    def _cash_after_sell_phase(
        self,
        plans: pd.DataFrame,
        cash_records: pd.DataFrame,
        equity_curve: pd.DataFrame,
        execution_start: str,
    ) -> float | None:
        if not plans.empty and {"execution_stage", "cash_before"}.issubset(plans.columns):
            buy_phase = plans[plans["execution_stage"] == "buy_phase"]
            if not buy_phase.empty:
                return _number(buy_phase.iloc[0].get("cash_before"))
        return _cash_at(cash_records if not cash_records.empty else equity_curve, execution_start)

    def _final_weights(self, positions: pd.DataFrame) -> dict[str, float]:
        if positions.empty or not {"symbol", "weight"}.issubset(positions.columns):
            return {}
        return {
            str(row["symbol"]): float(row["weight"])
            for _, row in positions.iterrows()
            if not _missing(row.get("weight"))
        }

    def _snapshot_date(self, position_history: pd.DataFrame, execution_end: str | None, signal_date: str | None) -> str | None:
        if position_history.empty or "date" not in position_history.columns:
            return None
        dates = sorted({_date_str(value) for value in position_history["date"].dropna().tolist()})
        if not dates:
            return None
        if not execution_end:
            execution_end = signal_date
        execution_end = _date_str(execution_end)
        for date_value in dates:
            if date_value >= execution_end:
                return date_value
        return dates[-1]

    def _snapshot_positions(self, position_history: pd.DataFrame, snapshot_date: str | None) -> pd.DataFrame:
        if position_history.empty or snapshot_date is None or "date" not in position_history.columns:
            return pd.DataFrame()
        return position_history[position_history["date"].apply(_date_str) == snapshot_date].copy()

    def _target_gap(self, target_weights: dict[str, float], final_weights: dict[str, float]) -> dict[str, dict[str, float]]:
        gap: dict[str, dict[str, float]] = {}
        for symbol in sorted(set(target_weights) | set(final_weights)):
            target = float(target_weights.get(symbol, 0.0))
            final = float(final_weights.get(symbol, 0.0))
            gap[symbol] = {
                "target_weight": target,
                "final_weight": final,
                "weight_gap": target - final,
            }
        return gap

    def _main_reason_for_gap(
        self,
        *,
        target_gap: dict[str, dict[str, float]],
        rejected_reasons: list[str],
        partial_orders: list[dict[str, Any]],
        risk_rules: list[str],
        cash_shortfall: bool,
    ) -> str:
        has_gap = any(abs(item["weight_gap"]) > 0.02 for item in target_gap.values())
        if rejected_reasons:
            return "insufficient_cash" if any("cash" in reason for reason in rejected_reasons) else ",".join(rejected_reasons)
        if partial_orders:
            return "partial_fill"
        if risk_rules and has_gap:
            return "risk_constraint"
        if cash_shortfall:
            return "insufficient_cash"
        if has_gap:
            return "lot_size_or_cash_residual"
        return "none"

    def _audit_status(
        self,
        *,
        target_gap: dict[str, dict[str, float]],
        rejected_reasons: list[str],
        partial_orders: list[dict[str, Any]],
        risk_rules: list[str],
    ) -> str:
        if rejected_reasons:
            return "has_rejections"
        if partial_orders:
            return "partial_fill"
        if risk_rules:
            return "risk_adjusted"
        if any(abs(item["weight_gap"]) > 0.02 for item in target_gap.values()):
            return "has_gap"
        return "ok"

    def _phase_status(self, orders: pd.DataFrame, phase: str) -> str:
        if orders.empty or "execution_stage" not in orders.columns:
            return "not_applicable"
        rows = orders[orders["execution_stage"] == phase]
        if rows.empty:
            return "no_orders"
        if not self._rejected_orders(rows):
            partial = self._partial_orders(rows)
            return "partially_filled" if partial else "completed_or_submitted"
        if not self._completed_orders(rows):
            return "rejected"
        return "mixed"

    def _constraint_summary(self, rejected_reasons: list[str], partial_orders: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        if rejected_reasons:
            parts.append("rejected: " + ", ".join(rejected_reasons))
        if partial_orders:
            symbols = _unique([str(row.get("symbol")) for row in partial_orders if row.get("symbol")])
            parts.append("partial fill: " + ", ".join(symbols))
        return "; ".join(parts) if parts else "no market constraint issue"

    def _risk_adjustment_summary(self, risk_adjustments: list[dict[str, Any]]) -> str:
        if not risk_adjustments:
            return "no risk adjustment"
        parts = []
        for item in risk_adjustments:
            parts.append(
                f"{item.get('symbol')}: {item.get('raw_weight')} -> {item.get('constrained_weight')} ({item.get('rule_name')})"
            )
        return "; ".join(parts)

    def _unfilled_summary(self, target_gap: dict[str, dict[str, float]], reason: str) -> str:
        gaps = [
            f"{symbol}: gap={item['weight_gap']:.4f}"
            for symbol, item in target_gap.items()
            if abs(item["weight_gap"]) > 0.02
        ]
        if not gaps:
            return "final weights close to target"
        return f"{'; '.join(gaps)}; reason={reason}"

    def _summary(
        self,
        *,
        raw_selected: list[str],
        risk_rules: list[str],
        rejected_reasons: list[str],
        partial_orders: list[dict[str, Any]],
        cash_shortfall: bool,
        target_gap: dict[str, dict[str, float]],
    ) -> str:
        selected_text = "、".join(raw_selected) if raw_selected else "无明确标的"
        parts = [f"策略原始选择 {selected_text}。"]
        if risk_rules:
            parts.append(f"风险约束调整了目标权重，触发规则：{', '.join(risk_rules)}。")
        else:
            parts.append("风险层未调整目标权重。")
        if rejected_reasons:
            parts.append(f"存在订单未成交，原因：{', '.join(rejected_reasons)}。")
        if partial_orders:
            symbols = _unique([str(row.get("symbol")) for row in partial_orders if row.get("symbol")])
            parts.append(f"{'、'.join(symbols)} 订单受到成交量等约束，仅部分成交。")
        if cash_shortfall:
            parts.append("买入受到真实现金、现金缓冲或手续费影响，出现现金不足或买入缩小。")
        if any(abs(item["weight_gap"]) > 0.02 for item in target_gap.values()):
            parts.append("最终仓位与目标权重存在明显差异。")
        else:
            parts.append("最终仓位接近目标权重。")
        return "".join(parts)

    def _total_value(self, rows: list[dict[str, Any]]) -> float:
        total = 0.0
        for row in rows:
            value = _number(row.get("value"))
            if value is None or value == 0.0:
                value = abs(float(row.get("price") or 0.0) * float(row.get("size") or 0.0))
            total += abs(value)
        return total

    def _slippage_impact(self, rows: list[dict[str, Any]]) -> float:
        impact = 0.0
        for row in rows:
            bps = float(row.get("slippage_bps") or 0.0)
            expected_value = float(row.get("expected_value") or 0.0)
            impact += abs(expected_value) * bps / 10_000.0
        return impact


def build_rebalance_audit(result: Any) -> pd.DataFrame:
    return RebalanceAuditBuilder().build(result)


def _frame(value: Any) -> pd.DataFrame:
    if isinstance(value, pd.DataFrame):
        return value.copy()
    return pd.DataFrame()


def _filter_date(frame: pd.DataFrame, column: str, value: str) -> pd.DataFrame:
    if frame.empty or column not in frame.columns:
        return pd.DataFrame()
    return frame[frame[column].apply(_date_str) == value].copy()


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    return frame.where(pd.notna(frame), None).to_dict(orient="records")


def _first_value(frame: pd.DataFrame, column: str) -> Any:
    if frame.empty or column not in frame.columns:
        return None
    for value in frame[column].tolist():
        if not _missing(value):
            return value
    return None


def _first_list(frame: pd.DataFrame, column: str) -> list[Any]:
    value = _first_value(frame, column)
    return value if isinstance(value, list) else []


def _first_number(frame: pd.DataFrame, column: str) -> float | None:
    if frame.empty or column not in frame.columns:
        return None
    return _number(frame.iloc[0].get(column))


def _last_number(frame: pd.DataFrame, column: str) -> float | None:
    if frame.empty or column not in frame.columns:
        return None
    for value in reversed(frame[column].tolist()):
        number = _number(value)
        if number is not None:
            return number
    return None


def _cash_at(frame: pd.DataFrame, date_value: str | None) -> float | None:
    if frame.empty or date_value is None or "date" not in frame.columns or "cash" not in frame.columns:
        return None
    rows = frame[frame["date"].apply(_date_str) >= _date_str(date_value)].sort_values("date")
    if rows.empty:
        return _last_number(frame, "cash")
    return _number(rows.iloc[0].get("cash"))


def _min_date(frame: pd.DataFrame, column: str) -> str | None:
    if frame.empty or column not in frame.columns:
        return None
    values = [_date_str(value) for value in frame[column].tolist() if not _missing(value)]
    return min(values) if values else None


def _max_date(frame: pd.DataFrame, column: str) -> str | None:
    if frame.empty or column not in frame.columns:
        return None
    values = [_date_str(value) for value in frame[column].tolist() if not _missing(value)]
    return max(values) if values else None


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _number(value: Any) -> float | None:
    if _missing(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _date_str(value: Any) -> str:
    if _missing(value):
        return ""
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d")
    except Exception:
        return str(value)


def _missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (dict, list, tuple)):
        return False
    try:
        result = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(result) if isinstance(result, (bool, int)) else False

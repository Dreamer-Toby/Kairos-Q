from __future__ import annotations

from src.market.fees import FeeSchedule, calculate_trade_fees


def test_commission_uses_minimum_commission_for_small_stock_trade() -> None:
    fees = calculate_trade_fees(
        side="buy",
        trade_value=1000.0,
        symbol="600000",
        asset_type="stock",
        schedule=FeeSchedule(commission_rate=0.0003, min_commission=5.0),
    )

    assert fees.commission == 5.0


def test_stamp_tax_is_sell_side_only() -> None:
    schedule = FeeSchedule(stamp_tax_rate=0.0005, min_commission=0.0, transfer_fee_rate=0.0)

    buy = calculate_trade_fees(side="buy", trade_value=10000.0, symbol="600000", asset_type="stock", schedule=schedule)
    sell = calculate_trade_fees(side="sell", trade_value=10000.0, symbol="600000", asset_type="stock", schedule=schedule)

    assert buy.stamp_tax == 0.0
    assert sell.stamp_tax == 5.0


def test_transfer_fee_differs_between_shanghai_and_shenzhen() -> None:
    schedule = FeeSchedule(min_commission=0.0, stamp_tax_rate=0.0, transfer_fee_rate=0.00001)

    shanghai = calculate_trade_fees(side="buy", trade_value=10000.0, symbol="600000", asset_type="stock", schedule=schedule)
    shenzhen = calculate_trade_fees(side="buy", trade_value=10000.0, symbol="000001", asset_type="stock", schedule=schedule)

    assert shanghai.transfer_fee == 0.1
    assert shenzhen.transfer_fee == 0.0


def test_etf_can_exempt_minimum_commission_and_stamp_tax() -> None:
    fees = calculate_trade_fees(
        side="sell",
        trade_value=1000.0,
        symbol="510300",
        asset_type="etf",
        schedule=FeeSchedule(commission_rate=0.0003, min_commission=5.0, etf_min_commission=0.0),
    )

    assert fees.commission == 0.3
    assert fees.stamp_tax == 0.0


def test_fee_breakdown_total_fee_sums_components() -> None:
    fees = calculate_trade_fees(
        side="sell",
        trade_value=10000.0,
        symbol="600000",
        asset_type="stock",
        schedule=FeeSchedule(commission_rate=0.0003, min_commission=0.0, stamp_tax_rate=0.0005, transfer_fee_rate=0.00001),
    )

    assert fees.to_dict()["total_fee"] == fees.commission + fees.stamp_tax + fees.transfer_fee


def test_fee_schedule_supports_symbol_prefix_override() -> None:
    schedule = FeeSchedule(
        commission_rate=0.0003,
        min_commission=5.0,
        symbol_prefix_overrides={"688": {"commission_rate": 0.0001, "min_commission": 1.0}},
    )

    fees = calculate_trade_fees(side="buy", trade_value=10000.0, symbol="688001", asset_type="stock", schedule=schedule)

    assert fees.commission == 1.0

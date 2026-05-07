from __future__ import annotations

from src.market import ETF_FEE_SCHEDULE, STOCK_FEE_SCHEDULE, calculate_trade_fees


def test_etf_fee_schedule_has_no_stamp_tax_on_sell() -> None:
    fees = calculate_trade_fees(side="sell", trade_value=10_000, symbol="510300", asset_type="etf", schedule=ETF_FEE_SCHEDULE)

    assert fees.stamp_tax == 0.0
    assert fees.transfer_fee == 0.0


def test_stock_fee_schedule_applies_min_commission() -> None:
    fees = calculate_trade_fees(side="buy", trade_value=1_000, symbol="600000", asset_type="stock", schedule=STOCK_FEE_SCHEDULE)

    assert fees.commission == 5.0


def test_stock_sell_applies_stamp_tax() -> None:
    fees = calculate_trade_fees(side="sell", trade_value=10_000, symbol="000001", asset_type="stock", schedule=STOCK_FEE_SCHEDULE)

    assert fees.stamp_tax == 5.0


def test_stock_transfer_fee_differs_between_shanghai_and_shenzhen() -> None:
    sh_fee = calculate_trade_fees(side="buy", trade_value=10_000, symbol="600000", asset_type="stock", schedule=STOCK_FEE_SCHEDULE)
    sz_fee = calculate_trade_fees(side="buy", trade_value=10_000, symbol="000001", asset_type="stock", schedule=STOCK_FEE_SCHEDULE)

    assert sh_fee.transfer_fee == 0.1
    assert sz_fee.transfer_fee == 0.0


def test_fee_breakdown_total_fee_sums_components() -> None:
    fees = calculate_trade_fees(side="sell", trade_value=10_000, symbol="600000", asset_type="stock", schedule=STOCK_FEE_SCHEDULE)

    assert fees.total_fee == fees.commission + fees.stamp_tax + fees.transfer_fee

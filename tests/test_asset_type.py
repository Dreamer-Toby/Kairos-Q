from __future__ import annotations

from src.market import AssetType, get_asset_profile, get_asset_type, is_t1_sell_blocked


def test_detect_etf_asset_type() -> None:
    assert get_asset_type("510300") == AssetType.ETF
    assert get_asset_profile("510300").settlement == "T+0"


def test_detect_main_board_stock_asset_type() -> None:
    profile = get_asset_profile("600000")

    assert get_asset_type("600000") == AssetType.STOCK
    assert profile.settlement == "T+1"
    assert profile.price_limit_pct == 0.10


def test_detect_chinext_stock_profile_uses_twenty_percent_limit() -> None:
    assert get_asset_profile("300750").price_limit_pct == 0.20


def test_detect_star_board_stock_profile_uses_twenty_percent_limit() -> None:
    assert get_asset_profile("688001").price_limit_pct == 0.20


def test_st_stock_profile_uses_five_percent_limit() -> None:
    profile = get_asset_profile("ST600000")

    assert profile.asset_type == AssetType.STOCK
    assert profile.price_limit_pct == 0.05


def test_index_profile_is_not_tradable() -> None:
    profile = get_asset_profile("000300")

    assert profile.asset_type == AssetType.INDEX
    assert profile.tradable is False


def test_asset_type_override_forces_profile() -> None:
    assert get_asset_profile("600000", asset_type_override="etf").asset_type == AssetType.ETF


def test_t1_sell_block_helper_blocks_same_day_stock_sell_only() -> None:
    last_buy_dates = {"600000": "2024-01-02", "510300": "2024-01-02"}

    assert is_t1_sell_blocked(symbol="600000", execution_date="2024-01-02", last_buy_dates=last_buy_dates)
    assert not is_t1_sell_blocked(symbol="600000", execution_date="2024-01-03", last_buy_dates=last_buy_dates)
    assert not is_t1_sell_blocked(symbol="510300", execution_date="2024-01-02", last_buy_dates=last_buy_dates)

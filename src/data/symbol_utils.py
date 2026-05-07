from __future__ import annotations

from src.market.asset_type import AssetType, COMMON_INDEX_SYMBOLS, get_asset_type, normalize_symbol


def detect_asset_type(symbol: str) -> AssetType:
    return get_asset_type(symbol)


def akshare_provider_id_for_symbol(symbol: str) -> str:
    asset_type = detect_asset_type(symbol)
    if asset_type == AssetType.ETF:
        return "akshare_etf"
    if asset_type == AssetType.STOCK:
        return "akshare_stock"
    if asset_type == AssetType.INDEX:
        return "akshare_index"
    return "akshare_unknown"

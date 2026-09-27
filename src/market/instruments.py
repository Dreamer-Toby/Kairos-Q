"""Market routing for mainland China, Hong Kong and US daily research."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import re


def normalize_market_symbol(symbol: str) -> str:
    text = str(symbol).strip().upper()
    if re.fullmatch(r'(?:HK)?\d{1,5}(?:\.HK)?', text) and (text.startswith('HK') or text.endswith('.HK') or len(text) == 5):
        return text.removeprefix('HK').removesuffix('.HK').zfill(5) + '.HK'
    if re.fullmatch(r'\d{6}\.(SH|SZ|BJ)', text):
        return text.split('.')[0]
    if re.fullmatch(r'\*?ST\d{6}', text):
        return text.removeprefix('*').removeprefix('ST')
    if re.fullmatch(r'[A-Z]{1,5}\.[A-Z]', text):
        return text.replace('.', '-')
    return text


def market_for_symbol(symbol: str) -> str:
    code = normalize_market_symbol(symbol)
    if re.fullmatch(r'\d{5}\.HK', code):
        return 'HK'
    if re.fullmatch(r'[A-Z]{1,6}(?:-[A-Z])?', code):
        return 'US'
    if re.fullmatch(r'\d{6}', code):
        return 'CN'
    return 'UNKNOWN'


def currency_for_symbol(symbol: str) -> str:
    return {'HK': 'HKD', 'US': 'USD', 'CN': 'CNY'}.get(market_for_symbol(symbol), '')


def completed_market_date(symbol: str, now: datetime | None = None):
    market = market_for_symbol(symbol)
    timezone = {'HK': 'Asia/Hong_Kong', 'US': 'America/New_York'}.get(market, 'Asia/Shanghai')
    local = (now or datetime.now(ZoneInfo(timezone))).astimezone(ZoneInfo(timezone))
    # Two-hour publication buffer; regular daily bars only. ZoneInfo handles DST.
    day = local.date() if local.hour >= 18 else local.date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def daily_series(symbol: str, adjust: str = 'qfq') -> tuple[str, str]:
    market = market_for_symbol(symbol)
    if market in {'HK', 'US'}:
        return 'yahoo_' + market.lower(), adjust if adjust == 'qfq' else 'split'
    from src.data.symbol_utils import akshare_provider_id_for_symbol, detect_asset_type, AssetType
    return akshare_provider_id_for_symbol(symbol), 'none' if detect_asset_type(symbol) == AssetType.INDEX else (adjust or 'none')

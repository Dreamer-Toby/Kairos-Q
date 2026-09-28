"""Durable chart annotations shared by the UI and local agents."""
from __future__ import annotations
from datetime import date, datetime, timezone
import json
import math
import re
from uuid import uuid4

from src.data.daily_cache import DailyCache, SYMBOL_CACHE_LIMIT_BYTES
from src.market.instruments import normalize_market_symbol, market_for_symbol, daily_series


def validate_drawing(value: dict) -> dict:
    kind = value.get('kind')
    if kind not in {'horizontal', 'trend'}:
        raise ValueError('kind must be horizontal or trend')
    identifier = str(value.get('id') or uuid4().hex)
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', identifier):
        raise ValueError('Invalid drawing id')
    label = str(value.get('label', '水平线' if kind == 'horizontal' else '趋势线')).strip()
    if len(label) > 80:
        raise ValueError('Label is limited to 80 characters')
    color = value.get('color', '#7c6aac')
    if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise ValueError('Color must be #RRGGBB')
    result = dict(id=identifier, kind=kind, label=label, color=color, important=bool(value.get('important', False)))
    def price(raw):
        number = float(raw)
        if not math.isfinite(number) or number <= 0:
            raise ValueError('Price must be finite and positive')
        return number
    if kind == 'horizontal':
        result['price'] = price(value['price'])
    else:
        result['points'] = sorted([{'time': date.fromisoformat(p['time']).isoformat(), 'value': price(p['value'])}
                                   for p in value['points']], key=lambda p: p['time'])
        if len(result['points']) != 2 or result['points'][0]['time'] == result['points'][1]['time']:
            raise ValueError('A trend line needs two different dates')
    return result


class ChartAnnotations:
    def __init__(self, cache: DailyCache | None = None):
        self.cache = cache or DailyCache()

    @staticmethod
    def _symbol(symbol):
        symbol = normalize_market_symbol(symbol)
        if market_for_symbol(symbol) == 'UNKNOWN':
            raise ValueError('Unknown market symbol')
        return symbol

    def list(self, symbol: str) -> list[dict]:
        with self.cache.connect() as con:
            return [json.loads(r[0]) for r in con.execute('SELECT payload FROM drawings WHERE symbol=? ORDER BY updated_at,id', (self._symbol(symbol),))]

    def upsert(self, symbol: str, drawing: dict) -> dict:
        symbol, drawing = self._symbol(symbol), validate_drawing(drawing)
        drawing['basis'] = daily_series(symbol)[1]
        with self.cache.connect() as con, con:
            con.execute('INSERT OR REPLACE INTO drawings VALUES (?,?,?,?)',
                        (symbol, drawing['id'], json.dumps(drawing, ensure_ascii=False, allow_nan=False), datetime.now(timezone.utc).isoformat()))
            if self.cache._symbol_bytes(con, symbol) > SYMBOL_CACHE_LIMIT_BYTES:
                raise ValueError('每股缓存预算已满，辅助线未保存。')
        return drawing

    def delete(self, symbol: str, ids: list[str]) -> None:
        symbol = self._symbol(symbol)
        with self.cache.connect() as con, con:
            con.executemany('DELETE FROM drawings WHERE symbol=? AND id=?', [(symbol, i) for i in ids])

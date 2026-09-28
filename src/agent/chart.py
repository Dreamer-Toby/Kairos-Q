"""Read cached OHLCV and maintain persistent Kairos chart annotations.

Run `.venv/bin/python -m src.agent.chart help` for examples and price conventions.
These functions operate locally and cannot place trades or contact market sources.
"""
from __future__ import annotations
import argparse
import json

from src.data.daily_cache import DailyCache, DAILY_DB_PATH
from src.data.chart_annotations import ChartAnnotations
from src.data.bar_intervals import history_start, weekly_bars
from src.market.instruments import completed_market_date, daily_series, normalize_market_symbol, BENCHMARKS


def help() -> str:
    """Return agent-facing examples, supported actions, and chart price semantics."""
    return '''Kairos chart API (local cache; no network; no trading)
Run from the Kairos-Q project with .venv/bin/python -m src.agent.chart:
  symbols
  bars --symbol AAPL --interval 1d --tail 30
  list --symbol AAPL
  horizontal --symbol AAPL --price 200 --label "Support" --important
  trend --symbol AAPL --start 2025-01-03 --start-price 200 --end 2025-06-02 --end-price 220 --label "Trend"
  horizontal --symbol AAPL --id EXISTING_ID --price 205 --label "Revised support"
  delete --symbol AAPL --id EXISTING_ID
Global --db PATH can select an isolated SQLite cache for tests.
Python: from src.agent.chart import ChartAgent, help; print(help())
ChartAgent().bars('AAPL', interval='1wk', tail=30)
ChartAgent().draw('AAPL', {'kind':'horizontal','price':200,'label':'Support','important':True})
ChartAgent().list('AAPL'); ChartAgent().delete('AAPL', ['ID'])
Read bars before choosing prices. Stock prices use the displayed adjusted basis;
indices use index points. Source/raw prices must not be mixed with adjusted prices.
Dates are exchange-local YYYY-MM-DD. Trend endpoints need different dates.
Lines are shared between daily/weekly charts; weekly endpoints snap within their
calendar week. Points outside cached history (or in one weekly bar) remain saved
but that trend cannot render in that view. Refresh the page after an agent edit.
id omitted creates a line; id supplied updates only that line. Never replace the
whole collection: retain the user's existing lines. Use an explicit label for agent
annotations. important=true draws a thicker starred line. UI edits use the same DB.
Prices are stored literally and are not rebased after future dividends/splits;
review annotations after corporate actions. These are annotations, not trade orders.
'''


class ChartAgent:
    def __init__(self, db_path=DAILY_DB_PATH):
        self.cache = DailyCache(db_path)
        self.annotations = ChartAnnotations(self.cache)

    def bars(self, symbol: str, *, interval='1d', tail=60) -> dict:
        """Read the last `tail` cached bars; interval is 1d or 1wk."""
        if interval not in {'1d', '1wk'} or not 1 <= tail <= 2000:
            raise ValueError('interval must be 1d/1wk and tail must be 1..2000')
        symbol = normalize_market_symbol(symbol)
        end = completed_market_date(symbol)
        frame = self.cache.read(symbol, *daily_series(symbol), history_start(end), end)
        if interval == '1wk':
            frame = weekly_bars(frame, as_of=end)
        if frame.empty:
            return dict(symbol=symbol, interval=interval, bars=[])
        data = frame.tail(tail).reset_index()
        data['date'] = data['date'].dt.strftime('%Y-%m-%d')
        return dict(symbol=symbol, interval=interval, metadata=frame.attrs,
                    bars=json.loads(data.to_json(orient='records', date_format='iso')))

    def list(self, symbol: str) -> list[dict]:
        """List persisted annotations, including ids needed for updates/deletion."""
        return self.annotations.list(symbol)

    def draw(self, symbol: str, drawing: dict) -> dict:
        """Create/update one horizontal or two-point trend line; see help()."""
        return self.annotations.upsert(symbol, drawing)

    def delete(self, symbol: str, ids: list[str]) -> None:
        """Delete only the explicitly supplied annotation ids."""
        self.annotations.delete(symbol, ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=str(DAILY_DB_PATH))
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('help')
    commands.add_parser('symbols')
    for command in ['bars', 'list', 'horizontal', 'trend', 'delete']:
        sub = commands.add_parser(command)
        sub.add_argument('--symbol', required=True)
        if command == 'bars':
            sub.add_argument('--interval', choices=['1d', '1wk'], default='1d')
            sub.add_argument('--tail', type=int, default=60)
        if command in {'horizontal', 'trend'}:
            sub.add_argument('--id')
            sub.add_argument('--label', required=True)
            sub.add_argument('--color', default='#7c6aac')
            sub.add_argument('--important', action='store_true')
        if command == 'horizontal':
            sub.add_argument('--price', required=True, type=float)
        if command == 'trend':
            for flag in ['start', 'end']:
                sub.add_argument('--' + flag, required=True)
                sub.add_argument('--' + flag + '-price', required=True, type=float)
        if command == 'delete':
            sub.add_argument('--id', required=True)
    args = parser.parse_args()
    if args.command == 'help':
        print(help())
        return
    agent = ChartAgent(args.db)
    try:
        if args.command == 'symbols':
            result = dict(watchlist=agent.cache.watchlist(), benchmarks=BENCHMARKS)
        elif args.command == 'bars':
            result = agent.bars(args.symbol, interval=args.interval, tail=args.tail)
        elif args.command == 'list':
            result = agent.list(args.symbol)
        elif args.command == 'delete':
            agent.delete(args.symbol, [args.id])
            result = {'deleted': args.id}
        else:
            drawing = dict(id=args.id, kind=args.command, label=args.label, color=args.color, important=args.important)
            if args.command == 'horizontal':
                drawing['price'] = args.price
            else:
                drawing['points'] = [{'time': args.start, 'value': args.start_price}, {'time': args.end, 'value': args.end_price}]
            result = agent.draw(args.symbol, drawing)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()

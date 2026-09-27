"""Five-year history window and weekly bars derived from cached daily data."""
from datetime import date, timedelta

import pandas as pd


def history_start(end: date) -> date:
    # Include the whole first calendar week, including leap-year boundaries.
    start = (pd.Timestamp(end) - pd.DateOffset(years=5)).date()
    return start - timedelta(days=start.weekday())


def weekly_bars(daily: pd.DataFrame, *, as_of: date) -> pd.DataFrame:
    if daily.empty:
        return daily.copy()
    daily = daily.sort_index().loc[:str(as_of)]
    if daily.empty:
        return daily.copy()
    groups = daily.groupby(daily.index.to_period('W-SUN'))
    rows, dates = [], []
    for week, bars in groups:
        row = {}
        for prefix in ['', 'raw_']:
            for field, operation in [('open', 'first'), ('high', 'max'), ('low', 'min'), ('close', 'last')]:
                column = prefix + field
                if column in bars:
                    values = bars[column]
                    row[column] = values.iloc[0] if operation == 'first' else values.iloc[-1] if operation == 'last' else getattr(values, operation)()
        for column in ['volume', 'amount', 'dividends', 'capital_gains']:
            if column in bars:
                row[column] = bars[column].sum(min_count=len(bars))
        if 'adj_close' in bars:
            row['adj_close'] = bars.adj_close.iloc[-1]
        if 'stock_splits' in bars:
            values = bars.stock_splits
            events = values[values != 0]
            row['stock_splits'] = float('nan') if values.isna().any() else events.prod() if len(events) else 0.
        if 'turnover_rate' in bars:
            row['turnover_rate_sum'] = bars.turnover_rate.sum(min_count=len(bars))
        row.update(period_start=week.start_time, period_end=week.start_time + pd.Timedelta(days=4),
                   trading_days=len(bars), is_partial=week.start_time + pd.Timedelta(days=4) > pd.Timestamp(as_of))
        rows.append(row)
        dates.append(bars.index[-1])
    result = pd.DataFrame(rows, index=pd.DatetimeIndex(dates, name='date'))
    result['prev_close'] = result.close.shift()
    result['change'] = result.close - result.prev_close
    denominator = result.prev_close.where(result.prev_close != 0)
    result['pct_change'] = result.change / denominator * 100
    result['amplitude'] = (result.high - result.low) / denominator * 100
    result.attrs.update(daily.attrs, interval='1wk')
    return result

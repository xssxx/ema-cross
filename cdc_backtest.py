"""CDC Action Zone (EMA or SMA cross, default EMA 12/26) long + short backtest."""
import argparse

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yfinance as yf

FAST, SLOW = 12, 26
RETURNS = {'Buy&Hold %': 'Market', 'Long %': 'Long', 'Short %': 'Short', 'Long+Short %': 'Strategy'}
ALIASES = {'XAUUSD': 'GC=F'}  # Yahoo has no spot gold, so this is gold futures


def yahoo_symbol(ticker):
    ticker = ticker.upper()
    if ticker in ALIASES:
        return ALIASES[ticker]
    if ticker.endswith('USD') and '-' not in ticker:
        return f'{ticker[:-3]}-USD'
    return ticker


def load_data(ticker, timeframe='4h'):
    # Yahoo only serves the last 730 days of 1h data; 4h candles are built from it
    period, interval = ('730d', '1h') if timeframe == '4h' else ('max', '1d')
    df = yf.download(yahoo_symbol(ticker), period=period, interval=interval,
                     auto_adjust=True, progress=False, multi_level_index=False)
    if df.empty:
        raise ValueError(f'No data for {ticker} ({yahoo_symbol(ticker)})')
    if timeframe == '4h':
        df.index = df.index.tz_convert('UTC')
        df = df.resample('4h').agg({'Open': 'first', 'High': 'max', 'Low': 'min',
                                    'Close': 'last', 'Volume': 'sum'})
    return df.dropna(subset=['Close'])


def moving_average(close, length, ma):
    if ma == 'sma':
        return close.rolling(length).mean()
    return close.ewm(span=length, adjust=False).mean()


def add_signals(df, fast, slow, ma):
    df = df.copy()
    df['MA_fast'] = moving_average(df['Close'], fast, ma)
    df['MA_slow'] = moving_average(df['Close'], slow, ma)
    df['Signal'] = np.where(df['MA_fast'] > df['MA_slow'], 1, -1)
    df.loc[df['MA_slow'].isna(), 'Signal'] = 0  # stay flat until the SMA exists

    # Computed on the full history so consecutive periods compound to one continuous run
    df['Position'] = df['Signal'].shift(1).fillna(0)
    # The first signal after warm-up is not a cross
    df['Cross'] = np.sign(df['Signal'].diff().fillna(0)).where(df['Position'] != 0, 0)
    df['Market'] = df['Close'].pct_change().fillna(0)
    df['Long'] = df['Market'] * df['Position'].clip(lower=0)
    df['Short'] = df['Market'] * df['Position'].clip(upper=0)
    df['Strategy'] = df['Market'] * df['Position']
    return df


def date_range(period):
    """A year (2025), a (start, end) tuple or 'start:end'. The end date is inclusive."""
    if isinstance(period, str) and ':' in period:
        period = tuple(period.split(':'))
    if isinstance(period, tuple):
        start, end = period
        label = f'{start}:{end}'
    else:
        start, end, label = f'{period}-01-01', f'{period}-12-31', str(period)
    return label, pd.Timestamp(start), pd.Timestamp(end)


def coverage_note(df, bt, start, end, slow, ma):
    tolerance = pd.Timedelta(days=5)  # weekends and holidays
    first, last = bt.index[0].tz_localize(None), bt.index[-1].tz_localize(None)
    today = pd.Timestamp.now().normalize()
    notes = []
    if first - start > tolerance or min(end, today) - last > tolerance:
        notes.append(f'PARTIAL {first:%Y-%m-%d} to {last:%Y-%m-%d}')
    elif end >= today:
        notes.append('to date')
    if df.index.get_loc(bt.index[0]) < (slow if ma == 'sma' else slow * 3):
        notes.append(f'short {ma.upper()} warm-up')
    return ', '.join(notes)


def plot_periods(frames, title, fast, slow, ma):
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 11), sharex=True,
                                   gridspec_kw={'height_ratios': [2, 1]})
    curves = [('Market', 'Buy & Hold', 'grey', 1.5), ('Strategy', 'Long + Short', 'green', 2),
              ('Long', 'Long only', 'blue', 1), ('Short', 'Short only', 'red', 1)]
    growth = {column: 1.0 for column, *_ in curves}

    # Drawn one period at a time so lines don't bridge skipped dates
    for i, bt in enumerate(frames):
        for column, label, color, lw, alpha in [('Close', 'Close', 'black', 1, 0.6),
                                                ('MA_fast', f'{ma.upper()} {fast}', 'red', 1, 1),
                                                ('MA_slow', f'{ma.upper()} {slow}', 'blue', 1, 1)]:
            ax1.plot(bt.index, bt[column], color=color, lw=lw, alpha=alpha,
                     label=None if i else label)
        for signal, color in [(1, 'green'), (-1, 'red')]:
            ax1.fill_between(bt.index, bt['MA_fast'], bt['MA_slow'], where=bt['Signal'] == signal,
                             color=color, alpha=0.2, interpolate=True)

        for cross, text, color, offset in [(1, 'BUY', 'green', -30), (-1, 'SHORT', 'red', 30)]:
            rows = bt[bt['Cross'] == cross]
            ax1.scatter(rows.index, rows['Close'], color=color, s=25, zorder=5)
            for time, price in rows['Close'].items():
                ax1.annotate(text, xy=(time, price), xytext=(0, offset),
                             textcoords='offset points', ha='center',
                             va='top' if offset < 0 else 'bottom',
                             color=color, fontsize=8, fontweight='bold',
                             arrowprops=dict(arrowstyle='-|>', color=color, lw=1.5))

        for column, label, color, lw in curves:
            equity = growth[column] * (1 + bt[column]).cumprod()
            ax2.plot(bt.index, (equity - 1) * 100, color=color, lw=lw, label=None if i else label)
            growth[column] = equity.iloc[-1]

    ax1.set_title(title)
    ax1.set_ylabel('Price')
    ax1.margins(y=0.12)
    ax2.set_ylabel('Cumulative Return (%)')
    ax2.set_xlabel('Date')

    for ax in (ax1, ax2):
        ax.legend(loc='upper left')
        ax.grid(True, ls='--', alpha=0.4)
    fig.tight_layout()
    plt.show()


def print_money(summary, capital, carry):
    tested = summary[summary['Period'] != 'COMPOUNDED'].dropna(subset=['Buys'])
    if tested.empty:
        return
    growth = 1 + tested[list(RETURNS)].astype(float) / 100
    money = capital * (growth.cumprod() if carry else growth)
    money.columns = [name.removesuffix(' %') for name in RETURNS]
    money.insert(0, 'Period', tested['Period'])
    if carry:
        money.loc['profit'] = ['PROFIT/LOSS', *(money.iloc[-1, 1:] - capital)]
    mode = 'balance carried over' if carry else 'each period restarts'
    print(f'--- Money: start ${capital:,.2f}, {mode}, ending balance (no fees) ---')
    print(money.to_string(index=False, float_format='{:,.2f}'.format))


def backtest(ticker, periods=(2026,), timeframe='4h', plot=False, fast=FAST, slow=SLOW,
             capital=10_000, ma='ema'):
    """Print and return a summary of returns for each period."""
    if not 0 < fast < slow:
        raise ValueError(f'MA periods need 0 < fast < slow, got fast={fast}, slow={slow}')
    if ma not in ('ema', 'sma'):
        raise ValueError(f"ma must be 'ema' or 'sma', got {ma!r}")
    if capital <= 0:
        raise ValueError(f'Capital must be above zero, got {capital}')
    df = add_signals(load_data(ticker, timeframe), fast, slow, ma)
    results, ranges, charts = [], [], []

    for period in sorted(periods, key=lambda p: date_range(p)[1]):
        label, start, end = date_range(period)
        dates = df.index.tz_localize(None)
        bt = df[(dates >= start) & (dates < end + pd.Timedelta(days=1))]
        if bt.empty:
            results.append({'Period': label, 'Note': 'NO DATA'})
            continue
        row = {'Period': label}
        for name, column in RETURNS.items():
            row[name] = ((1 + bt[column]).prod() - 1) * 100
        row['Buys'] = int((bt['Cross'] == 1).sum())
        row['Sells'] = int((bt['Cross'] == -1).sum())
        row['Note'] = coverage_note(df, bt, start, end, slow, ma)
        results.append(row)
        ranges.append((start, end))
        charts.append((label, bt))

    summary = pd.DataFrame(results, columns=['Period', *RETURNS, 'Buys', 'Sells', 'Note'])
    summary[['Buys', 'Sells']] = summary[['Buys', 'Sells']].astype('Int64')

    ranges.sort()
    overlap = any(nxt[0] <= prev[1] for prev, nxt in zip(ranges, ranges[1:]))
    if len(charts) > 1 and not overlap:
        tested = summary.dropna(subset=['Buys'])
        total = {'Period': 'COMPOUNDED'}
        for name in RETURNS:
            total[name] = (np.prod(1 + tested[name].to_numpy(float) / 100) - 1) * 100
        total.update(Buys=tested['Buys'].sum(), Sells=tested['Sells'].sum(),
                     Note=f'{len(charts)} of {len(results)} periods have data')
        summary.loc[len(summary)] = total

    print(f'\n=== {ticker.upper()} ({yahoo_symbol(ticker)}) {timeframe} CDC Action Zone {ma.upper()} {fast}/{slow} ===')
    print(summary.to_string(index=False, na_rep='-', float_format='{:.2f}'.format))
    print_money(summary, capital, carry=not overlap)

    if plot and charts:
        # Overlapping periods can't share a timeline
        for group in [[chart] for chart in charts] if overlap else [charts]:
            labels = ', '.join(label for label, _ in group)
            plot_periods([bt for _, bt in group],
                         f'{ticker.upper()} {timeframe} {labels} - CDC Action Zone {ma.upper()} {fast}/{slow}',
                         fast, slow, ma)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tickers', nargs='+', help='e.g. BTCUSD SOLUSD XAUUSD AAPL')
    parser.add_argument('-p', '--periods', nargs='+', default=['2026'],
                        help='years or start:end ranges, e.g. 2025 2026-01-01:2026-06-30')
    parser.add_argument('-t', '--timeframe', choices=['4h', '1d'], default='4h')
    parser.add_argument('--ma', choices=['ema', 'sma'], default='ema', type=str.lower,
                        help='moving average type (default ema)')
    parser.add_argument('--fast', type=int, default=FAST, help=f'fast MA period (default {FAST})')
    parser.add_argument('--slow', type=int, default=SLOW, help=f'slow MA period (default {SLOW})')
    parser.add_argument('-c', '--capital', type=float, default=10_000,
                        help='starting money in USD (default 10000)')
    parser.add_argument('--plot', action='store_true')
    args = parser.parse_args()

    for ticker in args.tickers:
        try:
            backtest(ticker, args.periods, args.timeframe, args.plot, args.fast, args.slow,
                     args.capital, args.ma)
        except ValueError as error:
            print(error)

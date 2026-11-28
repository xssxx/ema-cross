"""Monthly DCA vs saving a war chest and deploying it on CDC long signals."""
import argparse

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from cdc_backtest import FAST, SLOW, add_signals, date_range, load_data, moving_average
from cdc_cycle import months_since_halving


def to_thb(df, rate=None):
    """Convert USD prices to baht; weekends use the last available FX rate."""
    rate = load_data('THB=X', '1d')['Close'] if rate is None else rate
    daily = rate.reindex(df.index.union(rate.index)).ffill().reindex(df.index)
    df = df.copy()
    prices = ['Open', 'High', 'Low', 'Close']
    df[prices] = df[prices].mul(daily, axis=0)
    return df.dropna(subset=['Close'])


def build(df, fast, slow, ma, trend_ma, trend_len, bull_months):
    df = add_signals(df, fast, slow, ma)
    df['Trend_MA'] = moving_average(df['Close'], trend_len, trend_ma)
    df['Long_Signal'] = df['Signal'] == 1
    df['Above_Trend'] = df['Close'] > df['Trend_MA']
    df['Cycle_Bull'] = months_since_halving(df.index) < bull_months
    return df


def rules(df):
    """(buy with all cash, sell everything) decided at each close."""
    long, down = df['Long_Signal'], ~df['Long_Signal']
    never = pd.Series(False, index=df.index)
    return {
        'DCA': (~never, never),
        'Chest hold': (long, never),
        'Chest hold >MA': (long & df['Above_Trend'], never),
        'Chest long only': (long, down),
        'LongOnly sell<MA': (long, down & ~df['Above_Trend']),
        'LongOnly cycle': (long, down & ~df['Cycle_Bull']),
    }


def simulate(close, buy, sell, monthly, fee):
    new_money = np.where(~close.index.to_period('M').duplicated(), monthly, 0.0)
    cash = units = previous = 0.0
    rows = []
    for price, deposit, can_buy, must_sell in zip(close, new_money, buy, sell):
        cash += deposit
        traded = 0
        if must_sell and units:
            cash += units * price * (1 - fee / 100)
            units, traded = 0.0, -1
        elif can_buy and cash:
            units += cash * (1 - fee / 100) / price
            cash, traded = 0.0, 1
        value = cash + units * price
        change = (value - deposit) / previous - 1 if previous else 0.0
        previous = value
        rows.append((deposit, value, cash, units, traded, change))
    return pd.DataFrame(rows, index=close.index,
                        columns=['Deposit', 'Value', 'Cash', 'Units', 'Trade', 'Change'])


def xirr(deposits, final_value):
    deposits = deposits[deposits > 0]
    years = (deposits.index[-1] - deposits.index).days / 365.25
    end_gap = (final_value.name - deposits.index[-1]).days / 365.25
    low, high = -0.9999, 100.0
    for _ in range(100):
        rate = (low + high) / 2
        grown = (deposits * (1 + rate) ** (years + end_gap)).sum()
        low, high = (rate, high) if grown < final_value['Value'] else (low, rate)
    return rate * 100


def stats(run):
    invested = run['Deposit'].cumsum()
    last = run.iloc[-1]
    growth = (1 + run['Change']).cumprod()
    return {
        'Invested': invested.iloc[-1],
        'Final': last['Value'],
        'Profit': last['Value'] - invested.iloc[-1],
        'Profit %': (last['Value'] / invested.iloc[-1] - 1) * 100,
        # Annualising under a year exaggerates the number
        'XIRR %/yr': xirr(run['Deposit'], last) if (run.index[-1] - run.index[0]).days >= 360 else np.nan,
        'MaxDD %': (growth / growth.cummax() - 1).min() * 100,
        'vs Invested %': min((run['Value'] / invested - 1).min(), 0) * 100,
        'Cash left': last['Cash'],
        'Coins': last['Units'],
        'Buys': int((run['Trade'] == 1).sum()),
        'Sells': int((run['Trade'] == -1).sum()),
    }


def plot_dca(df, runs, title, trend_label):
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(16, 12), sharex=True,
                                        gridspec_kw={'height_ratios': [1.6, 2, 1]})
    ax1.plot(df.index, df['Close'], color='black', lw=1, label='Close')
    ax1.plot(df.index, df['Trend_MA'], color='purple', lw=1.5, label=trend_label)
    ax1.fill_between(df.index, 0, 1, where=df['Long_Signal'], color='green', alpha=0.12,
                     transform=ax1.get_xaxis_transform(), label='CDC long')
    ax1.set_yscale('log')
    ax1.set_ylabel('Price (log)')
    ax1.set_title(title)

    for name, run in runs.items():
        line, = ax2.plot(run.index, run['Value'], label=name, lw=2 if name == 'DCA' else 1.2)
        if name != 'DCA':
            ax3.plot(run.index, run['Cash'], color=line.get_color(), label=name, lw=1)
    ax2.plot(df.index, runs['DCA']['Deposit'].cumsum(), color='black', ls='--', label='Invested')
    ax2.set_ylabel('Portfolio value')
    ax3.set_ylabel('War chest (cash)')

    for ax in (ax1, ax2, ax3):
        ax.legend(loc='upper left')
        ax.grid(True, ls='--', alpha=0.4)
    fig.tight_layout()
    plt.show()


def backtest_dca(ticker='BTCUSD', periods=(2024, 2025, 2026), monthly=10_000, plot=False,
                 fast=FAST, slow=SLOW, ma='ema', trend_ma='sma', trend_len=200, bull_months=24,
                 fee=0.1, thb=False, data=None):
    """Print each period from zero, plus one continuous run if the periods are back to back."""
    if not 0 < fast < slow:
        raise ValueError(f'MA periods need 0 < fast < slow, got fast={fast}, slow={slow}')
    if monthly <= 0 or fee < 0 or trend_len <= 0:
        raise ValueError('monthly money and trend length must be above zero, fee cannot be negative')
    if data is None:
        data = load_data(ticker, '1d')
    if thb:
        data = to_thb(data)  # signals follow the baht price, as on a THB chart
    currency = 'THB' if thb else 'USD'
    full = build(data, fast, slow, ma, trend_ma, trend_len, bull_months)
    signals = rules(full)

    ranges = sorted((date_range(p) for p in periods), key=lambda item: item[1])
    back_to_back = len(ranges) > 1 and all(
        nxt[1] == prev[2] + pd.Timedelta(days=1) for prev, nxt in zip(ranges, ranges[1:]))
    if back_to_back:
        ranges.append((f'ALL {ranges[0][0]} -> {ranges[-1][0]}', ranges[0][1], ranges[-1][2]))

    trend_label = f'{trend_ma.upper()} {trend_len}'
    print(f'\n=== {ticker.upper()} 1d | {monthly:,.0f} {currency}/month | {ma.upper()} {fast}/{slow} | '
          f'trend {trend_label} | cycle bull {bull_months}m | fee {fee}% ===')
    results, charts = {}, []

    for label, start, end in ranges:
        window = (full.index >= start) & (full.index <= end) & (np.arange(len(full)) >= trend_len)
        if not window.any():
            print(f'\n--- {label}: NO DATA ---')
            continue
        df = full[window]
        runs = {name: simulate(df['Close'], buy[window], sell[window], monthly, fee)
                for name, (buy, sell) in signals.items()}
        table = pd.DataFrame({name: stats(run) for name, run in runs.items()}).T
        table[['Buys', 'Sells']] = table[['Buys', 'Sells']].astype(int)
        results[label] = table

        partial = df.index[0] - start > pd.Timedelta(days=5) or \
            min(end, pd.Timestamp.now().normalize()) - df.index[-1] > pd.Timedelta(days=5)
        note = ' PARTIAL' if partial else ''
        print(f'\n--- {label}: {df.index[0]:%Y-%m-%d} to {df.index[-1]:%Y-%m-%d}{note}, '
              f'starts from zero ---')
        formats = {column: '{:,.0f}'.format for column in ['Invested', 'Final', 'Profit', 'Cash left']}
        formats.update({column: '{:,.1f}'.format for column in
                        ['Profit %', 'XIRR %/yr', 'MaxDD %', 'vs Invested %']})
        formats['Coins'] = '{:,.4f}'.format
        print(table.to_string(formatters=formats, na_rep='-'))
        charts.append((label, df, runs))

    if len(results) > 1:
        print('\n--- Final value by period ---')
        print(pd.DataFrame({label: table['Final'] for label, table in results.items()}).T
              .to_string(float_format='{:,.0f}'.format))

    if plot and charts:
        for label, df, runs in charts[-1:] if back_to_back else charts:
            plot_dca(df, runs, f'{ticker.upper()} ({currency}) DCA vs War Chest - {label}', trend_label)
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ticker', nargs='?', default='BTCUSD')
    parser.add_argument('-p', '--periods', nargs='+', default=['2024', '2025', '2026'],
                        help='years or start:end ranges')
    parser.add_argument('-m', '--monthly', type=float, default=10_000)
    parser.add_argument('--ma', choices=['ema', 'sma'], default='ema', type=str.lower)
    parser.add_argument('--fast', type=int, default=FAST)
    parser.add_argument('--slow', type=int, default=SLOW)
    parser.add_argument('--trend-ma', choices=['ema', 'sma'], default='sma', type=str.lower)
    parser.add_argument('--trend-len', type=int, default=200)
    parser.add_argument('--bull-months', type=float, default=24)
    parser.add_argument('--fee', type=float, default=0.1, help='%% of traded value (default 0.1)')
    parser.add_argument('--thb', action='store_true', help='price in baht, for USD-quoted assets')
    parser.add_argument('--plot', action='store_true')
    try:
        backtest_dca(**vars(parser.parse_args()))
    except ValueError as error:
        print(error)

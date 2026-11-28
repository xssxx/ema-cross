"""Daily MA cross, sized long/short by the 200-day trend and the Bitcoin halving cycle."""
import argparse

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from cdc_backtest import FAST, SLOW, add_signals, load_data, moving_average

HALVINGS = pd.to_datetime(['2012-11-28', '2016-07-09', '2020-05-11', '2024-04-20'])  # add new ones here

# (long size, short size) by score = trend vote (+1/-1) + cycle vote (+1/-1)
WEIGHTS = {2: (1.0, 0.0), 0: (0.5, 0.5), -2: (0.0, 1.0)}
REGIMES = {2: ('Bull: long only', 'green'), 0: ('Mixed: half size', 'gold'),
           -2: ('Bear: short only', 'red')}


def months_since_halving(dates):
    last = HALVINGS[HALVINGS.searchsorted(dates, side='right') - 1]
    return (dates - last).days / 30.44


def build(df, fast, slow, ma, trend_ma, trend_len, bull_months, no_short_dd):
    df = add_signals(df, fast, slow, ma)
    df['Trend_MA'] = moving_average(df['Close'], trend_len, trend_ma)
    df['Trend'] = np.where(df['Close'] > df['Trend_MA'], 1, -1)
    df['Months'] = months_since_halving(df.index)
    df['Cycle'] = np.where(df['Months'] < bull_months, 1, -1)
    df['Score'] = df['Trend'] + df['Cycle']
    df['Drawdown'] = (df['Close'] / df['Close'].cummax() - 1) * 100
    # Too late to open or hold shorts after a deep fall
    df['No_Short'] = df['Drawdown'] <= -no_short_dd if no_short_dd else False
    return df


def target_position(df, score, block_short):
    long_size = score.map({key: value[0] for key, value in WEIGHTS.items()})
    short_size = score.map({key: value[1] for key, value in WEIGHTS.items()})
    if block_short:
        short_size = short_size.mask(df['No_Short'], 0.0)
    position = np.select([df['Signal'] == 1, df['Signal'] == -1], [long_size, -short_size], 0.0)
    return pd.Series(position, index=df.index)


def strategies(df):
    """Target position decided at each close; filters are added one at a time for comparison."""
    return {
        'Buy&Hold': pd.Series(1.0, index=df.index),
        'CDC long+short': df['Signal'].astype(float),
        'CDC long only': df['Signal'].clip(lower=0).astype(float),
        'Trend filter': target_position(df, df['Trend'] * 2, block_short=False),
        'Cycle filter': target_position(df, df['Cycle'] * 2, block_short=False),
        'Trend+Cycle': target_position(df, df['Score'], block_short=True),
    }


def simulate(df, targets, fee):
    positions = pd.DataFrame(targets).shift(1).fillna(0)
    market = df['Close'].pct_change().fillna(0)
    return positions, positions.mul(market, axis=0), positions.diff().abs() * fee / 100


def stats(returns, positions, capital):
    equity = (1 + returns).cumprod()
    peak = equity.cummax().clip(lower=1)
    years = (returns.index[-1] - returns.index[0]).days / 365.25
    changes = positions.diff().abs()
    changes.iloc[0] = positions.iloc[0].abs()
    return pd.DataFrame({
        'End $': capital * equity.iloc[-1],
        'Return %': (equity.iloc[-1] - 1) * 100,
        'CAGR %': (equity.iloc[-1] ** (1 / max(years, 1 / 365.25)) - 1) * 100,
        'MaxDD %': (equity / peak - 1).min() * 100,
        'Orders': (changes > 0).sum(),
        'Turnover x': changes.sum(),
    })


def plot_cycle(df, positions, equity, title, trend_label):
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(16, 12), sharex=True,
                                        gridspec_kw={'height_ratios': [2.2, 0.8, 1.6]})
    ax1.plot(df.index, df['Close'], color='black', lw=1, label='Close')
    ax1.plot(df.index, df['Trend_MA'], color='purple', lw=1.5, label=trend_label)
    for score, (label, color) in REGIMES.items():
        ax1.fill_between(df.index, 0, 1, where=df['Score'] == score, color=color, alpha=0.15,
                         transform=ax1.get_xaxis_transform(), label=label)
    for halving in HALVINGS[(HALVINGS >= df.index[0]) & (HALVINGS <= df.index[-1])]:
        ax1.axvline(halving, color='blue', ls='--', lw=1.2)
        ax1.annotate('Halving', (halving, 0.02), xycoords=('data', 'axes fraction'),
                     rotation=90, color='blue', ha='right')
    ax1.set_yscale('log')
    ax1.set_ylabel('Price (log)')
    ax1.set_title(title)

    ax2.fill_between(df.index, 0, positions['Trend+Cycle'], step='mid', color='grey')
    ax2.set_ylim(-1.1, 1.1)
    ax2.set_ylabel('Position')

    for name in equity:
        ax3.plot(equity.index, equity[name], label=name, lw=2.2 if name == 'Trend+Cycle' else 1)
    ax3.set_yscale('log')
    ax3.set_ylabel('Money $ (log)')

    for ax in (ax1, ax2, ax3):
        ax.grid(True, ls='--', alpha=0.4)
    ax1.legend(loc='upper left')
    ax3.legend(loc='upper left')
    fig.tight_layout()
    plt.show()


def backtest_cycle(ticker='BTCUSD', start='2024-01-11', end=None, plot=False, fast=FAST, slow=SLOW,
                   ma='ema', trend_ma='sma', trend_len=200, bull_months=24, no_short_dd=70,
                   fee=0.1, capital=10_000, data=None):
    """Print the comparison and yearly returns; fee is % of traded value. Returns the stats table."""
    if not 0 < fast < slow:
        raise ValueError(f'MA periods need 0 < fast < slow, got fast={fast}, slow={slow}')
    if capital <= 0 or fee < 0 or trend_len <= 0:
        raise ValueError('capital and trend length must be above zero, fee cannot be negative')
    full = build(load_data(ticker, '1d') if data is None else data,
                 fast, slow, ma, trend_ma, trend_len, bull_months, no_short_dd)
    positions, gross, costs = simulate(full, strategies(full), fee)

    window = full.index >= pd.Timestamp(start)
    if end:
        window &= full.index <= pd.Timestamp(end)
    # Warm-up needs the trend MA to exist before the first traded day
    window &= np.arange(len(full)) >= trend_len
    if not window.any():
        raise ValueError(f'No data for {ticker} in that range')
    df, positions = full[window], positions[window]
    costs = costs[window].copy()
    costs.iloc[0] = positions.iloc[0].abs() * fee / 100  # entering from cash
    returns = gross[window] - costs

    summary = stats(returns, positions, capital)
    yearly = ((1 + returns).groupby(returns.index.year).prod() - 1) * 100

    trend_label = f'{trend_ma.upper()} {trend_len}'
    print(f'\n=== {ticker.upper()} 1d | {ma.upper()} {fast}/{slow} | trend {trend_label} | '
          f'bull {bull_months}m after halving | no short below -{no_short_dd}% | fee {fee}% ===')
    print(f'{df.index[0]:%Y-%m-%d} to {df.index[-1]:%Y-%m-%d}, start ${capital:,.0f}')
    if df.index[0] - pd.Timestamp(start) > pd.Timedelta(days=5):
        print(f'Note: starts later than {start} because of data or trend MA warm-up')
    if ticker.upper() not in ('BTCUSD', 'BTC-USD'):
        print('Note: the cycle filter uses Bitcoin halving dates')
    print(summary.to_string(float_format='{:,.2f}'.format))
    print('\n--- Yearly return % (first/last year may be partial) ---')
    print(yearly.to_string(float_format='{:,.2f}'.format))

    now = full.iloc[-1]
    target = strategies(full)['Trend+Cycle'].iloc[-1]
    print(f"\nLatest candle {full.index[-1]:%Y-%m-%d} (may still be forming): "
          f"{now['Months']:.1f} months after halving, trend {'UP' if now['Trend'] == 1 else 'DOWN'}, "
          f"drawdown {now['Drawdown']:.1f}% -> {REGIMES[now['Score']][0]}, target position {target:+.1f}")

    if plot:
        plot_cycle(df, positions, capital * (1 + returns).cumprod(),
                   f'{ticker.upper()} Trend + Halving Cycle', trend_label)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ticker', nargs='?', default='BTCUSD')
    parser.add_argument('--start', default='2024-01-11', help='default: first US spot ETF trading day')
    parser.add_argument('--end')
    parser.add_argument('--ma', choices=['ema', 'sma'], default='ema', type=str.lower)
    parser.add_argument('--fast', type=int, default=FAST)
    parser.add_argument('--slow', type=int, default=SLOW)
    parser.add_argument('--trend-ma', choices=['ema', 'sma'], default='sma', type=str.lower)
    parser.add_argument('--trend-len', type=int, default=200)
    parser.add_argument('--bull-months', type=float, default=24,
                        help='months after a halving treated as bullish (default 24)')
    parser.add_argument('--no-short-dd', type=float, default=70,
                        help='block shorts once this %% below the all-time high, 0 = off (default 70)')
    parser.add_argument('--fee', type=float, default=0.1, help='%% of traded value (default 0.1)')
    parser.add_argument('-c', '--capital', type=float, default=10_000)
    parser.add_argument('--plot', action='store_true')
    try:
        backtest_cycle(**vars(parser.parse_args()))
    except ValueError as error:
        print(error)

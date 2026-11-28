"""Download BTC prices and write the interactive cdc_dca HTML dashboard."""
import json
import webbrowser
from pathlib import Path

from cdc_backtest import FAST, SLOW, load_data
from cdc_cycle import HALVINGS
from cdc_dca import to_thb

HERE = Path(__file__).resolve().parent


def prices(df):
    return {'dates': df.index.strftime('%Y-%m-%d').tolist(), 'close': df['Close'].tolist()}


if __name__ == '__main__':
    usd = load_data('BTCUSD', '1d')
    payload = {
        'defaults': {'fast': FAST, 'slow': SLOW, 'ma': 'ema', 'trendMa': 'sma', 'trendLen': 200,
                     'bullMonths': 24, 'monthly': 10_000, 'fee': 0.1},
        'halvings': HALVINGS.strftime('%Y-%m-%d').tolist(),
        'currencies': {'USD': prices(usd), 'THB': prices(to_thb(usd))},
    }
    template = (HERE / 'dashboard_template.html').read_text(encoding='utf-8')
    output = HERE / 'cdc_dashboard.html'
    output.write_text(template.replace('__DATA__', json.dumps(payload)), encoding='utf-8')
    print(f'Wrote {output}')
    webbrowser.open(output.as_uri())

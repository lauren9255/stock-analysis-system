"""Daily price data, Taiwan time; compatible with existing database.py."""
from datetime import datetime, date, time, timedelta, timezone
import os
import requests
import pandas as pd

API_URL = 'https://api.finmindtrade.com/api/v4/data'
TW = timezone(timedelta(hours=8))
DAILY_READY = time(18, 0)
STOCKS = {'2330': '台積電', '2317': '鴻海', '2308': '台達電', '2454': '聯發科'}
COLUMNS = ['date', 'stock_id', 'open', 'high', 'low', 'close', 'volume']


def daily_cutoff(as_of=None):
    now = as_of or datetime.now(TW)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('分析時間必須有時區')
    now = now.astimezone(TW)
    return now.date() if now.time() >= DAILY_READY else now.date() - timedelta(days=1)


def _fetch(params):
    token = os.getenv('FINMIND_TOKEN', '').strip()
    kwargs = {'headers': {'Authorization': f'Bearer {token}'}} if token else {}
    r = requests.get(API_URL, params=params, timeout=20, **kwargs)
    r.raise_for_status()
    result = r.json()
    if result.get('status') != 200 or not isinstance(result.get('data'), list):
        raise RuntimeError(result.get('msg', 'FinMind 回傳格式或狀態異常'))
    return result['data']


def get_trading_dates():
    """Actual trading dates reported by FinMind; not a future holiday schedule."""
    rows = _fetch({'dataset': 'TaiwanStockTradingDate'})
    dates = sorted({date.fromisoformat(str(row['date'])) for row in rows})
    if not dates:
        raise RuntimeError('交易日資料為空，不可判定最新交易日')
    return dates


def normalize_prices(rows, stock_id, start, end):
    if not rows:
        return pd.DataFrame(columns=COLUMNS)
    df = pd.DataFrame(rows).rename(columns={'max': 'high', 'min': 'low', 'Trading_Volume': 'volume'})
    df = df[COLUMNS].copy()
    df['stock_id'] = df['stock_id'].astype(str)
    if not df['stock_id'].eq(stock_id).all():
        raise ValueError('API 回傳其他股票代碼')
    df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='raise')
    df = df[df['date'].between(pd.Timestamp(start), pd.Timestamp(end))].copy()
    numeric = ['open', 'high', 'low', 'close', 'volume']
    for col in numeric:
        df[col] = pd.to_numeric(df[col], errors='coerce')
    df = df.replace([float('inf'), float('-inf')], float('nan')).dropna(subset=numeric)
    df = df[(df[['open', 'high', 'low', 'close']] > 0).all(axis=1) & (df['volume'] >= 0) & (df['volume'] % 1 == 0)]
    df = df[(df['high'] >= df[['open', 'low', 'close']].max(axis=1)) & (df['low'] <= df[['open', 'high', 'close']].min(axis=1))]
    df = df.drop_duplicates()
    if df['date'].duplicated().any():
        raise ValueError('同一交易日有互相矛盾的股價資料')
    return df.sort_values('date').reset_index(drop=True)


def get_stock_data(stock_id, start_date, end_date):
    if stock_id not in STOCKS:
        raise ValueError('不支援此股票代碼')
    start, end = date.fromisoformat(str(start_date)), date.fromisoformat(str(end_date))
    if start > end:
        raise ValueError('開始日期不可晚於結束日期')
    end = min(end, daily_cutoff())
    if start > end:
        return pd.DataFrame(columns=COLUMNS)
    rows = _fetch({'dataset': 'TaiwanStockPrice', 'data_id': stock_id,
                   'start_date': start.isoformat(), 'end_date': end.isoformat()})
    return normalize_prices(rows, stock_id, start, end)


if __name__ == '__main__':
    end = daily_cutoff()
    df = get_stock_data('2330', (end - timedelta(days=30)).isoformat(), end.isoformat())
    print('股票：台積電（2330）｜資料截止上限：', end)
    print('取得筆數：', len(df))
    print(df.tail(5).to_string(index=False))

"""Incremental price refresh and read-back verification. No AI requests."""
import argparse
from datetime import date, datetime, timedelta
from backend.market.stock_data import STOCKS, TW, daily_cutoff, get_trading_dates

INITIAL_DATE = date(2025, 1, 1)
RECHECK_DAYS = 14


def db_dates(stock_id, start, end):
    from backend.market.database import get_connection
    conn = get_connection()
    try:
        cursor = conn.cursor()
        try:
            cursor.execute('SELECT MAX(trade_date) FROM stock_prices WHERE stock_id = %s', (stock_id,))
            latest = cursor.fetchone()[0]
            cursor.execute('''SELECT trade_date FROM stock_prices WHERE stock_id = %s
                AND trade_date BETWEEN %s AND %s AND open_price > 0 AND high_price > 0
                AND low_price > 0 AND close_price > 0 AND volume >= 0
                AND high_price >= GREATEST(open_price, low_price, close_price)
                AND low_price <= LEAST(open_price, high_price, close_price)''',
                (stock_id, start.isoformat(), end.isoformat()))
            valid = {row[0] for row in cursor.fetchall()}
            return latest, valid
        finally:
            cursor.close()
    finally:
        conn.close()


def calendar_target(dates, cutoff):
    eligible = [d for d in dates if d <= cutoff]
    if not eligible:
        raise RuntimeError('無可使用的交易日')
    return max(eligible)


def calendar_uncertain(target, cutoff):
    # Missing weekdays might be holidays or a delayed calendar. Never guess.
    return any((target + timedelta(days=i)).weekday() < 5
               for i in range(1, (cutoff - target).days + 1))


def update_all_stocks(check_only=False):
    from backend.market.database import save_stock_prices
    now = datetime.now(TW)
    cutoff = daily_cutoff(now)
    print('========== 四檔科技股資料更新 ==========', flush=True)
    print('台灣時間：', now.isoformat(timespec='seconds'))
    print('日線日期上限：', cutoff)
    try:
        dates = get_trading_dates()
        target = calendar_target(dates, cutoff)
    except Exception as e:
        print(f'交易日資料無法確認：{e}；停止更新，不判定日期已對齊。')
        return 1
    uncertain = calendar_uncertain(target, cutoff)
    print('FinMind 回報最近交易日：', target)
    if uncertain:
        print('注意：最近交易日至截止上限之間存在平日；可能休市或來源延遲，需另核對證交所，不能判定已更新至最新交易日。')
    start_check = max(INITIAL_DATE, target - timedelta(days=RECHECK_DAYS))
    expected = {d for d in dates if start_check <= d <= target}
    results = {}
    for sid, name in STOCKS.items():
        try:
            before, valid_before = db_dates(sid, start_check, target)
            print(f'\n{sid} {name}｜原資料庫最後日期：{before}')
            if before and before > cutoff:
                print('異常：資料庫有超過截止上限的日線；不自動刪除，需人工確認。')
            if not check_only:
                # Re-fetch a short overlap to repair gaps and replace provisional rows.
                start = INITIAL_DATE if before is None else max(INITIAL_DATE, min(before, start_check))
                if start <= target:
                    print(f'更新區間：{start} ~ {target}')
                    print('處理筆數：', save_stock_prices(sid, start.isoformat(), target.isoformat()))
            after, valid = db_dates(sid, start_check, target)
            missing = sorted(expected - valid)
            extra = sorted(valid - expected)
            latest_valid = max(valid, default=None)
            ok = after == target and latest_valid == target and not missing and not extra
            print('更新後最後日期：', after, '｜最近有效日期：', latest_valid)
            print('最近14日缺少有效日線：', ', '.join(map(str, missing)) or '無')
            if extra:
                print('不在交易日清單的資料：', ', '.join(map(str, extra)))
            print('日期檢核：', 'PASS' if ok else 'FAIL（缺漏、無成交或日期異常，需確認）')
            results[sid] = (ok, latest_valid)
        except Exception as e:
            print(f'{sid} 更新或檢核失敗：{type(e).__name__}: {e}')
            results[sid] = (False, None)
    print('\n========== 更新總結 ==========')
    for sid, name in STOCKS.items():
        ok, latest = results[sid]
        print(sid, name, latest, 'PASS' if ok else 'FAIL')
    aligned = all(ok for ok, _ in results.values())
    print('四檔共同交易日檢核：', 'PASS' if aligned else 'FAIL')
    print('最新日期確認：', '待核對休市或來源延遲' if uncertain else '符合 FinMind 回報及截止上限' if aligned else '未通過')
    return 0 if aligned and not uncertain else 1


def self_test():
    from backend.market.stock_data import normalize_prices
    d = date(2026, 11, 26)
    assert daily_cutoff(datetime(2026, 11, 26, 17, 59, tzinfo=TW)) == d - timedelta(days=1)
    assert daily_cutoff(datetime(2026, 11, 26, 18, 0, tzinfo=TW)) == d
    assert calendar_target([date(2026, 11, 27), d], d) == d
    assert not calendar_uncertain(date(2026, 11, 27), date(2026, 11, 29))
    assert calendar_uncertain(date(2026, 11, 20), d)
    row = dict(date=str(d), stock_id='2330', open=100, max=110, min=90, close=105, Trading_Volume=1000)
    assert len(normalize_prices([row, row], '2330', d, d)) == 1
    assert normalize_prices([dict(row, close=0)], '2330', d, d).empty
    assert normalize_prices([dict(row, date='2026-11-27')], '2330', d, d).empty
    assert normalize_prices([dict(row, max=80)], '2330', d, d).empty
    try:
        normalize_prices([dict(row, stock_id='2317')], '2330', d, d)
    except ValueError:
        pass
    else:
        raise AssertionError('股票代碼驗證')
    print('10/10 PASS（日線時間、交易日與資料品質離線測試）')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        self_test()
    else:
        raise SystemExit(update_all_stocks(args.check_only))

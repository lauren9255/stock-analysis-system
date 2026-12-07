"""Prospective paired V1/V2 evaluation. No Gemini, no DB writes.
Run --capture after 19:00 Taiwan time on trading days; --pilot for practice.
Target: next verified trading session's open-to-close raw price direction.
"""
from backend.paths import DATA_DIR, PROJECT_ROOT
import argparse
import csv
import getpass
import json
import math
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

TW = timezone(timedelta(hours=8))
BASE = DATA_DIR / 'evaluation_records'
STOCKS = ('2330', '2317', '2308', '2454')
THRESHOLD = 0.005  # fixed before observing outcomes; +/-0.5% = neutral band


def signal(score):
    score = float(score)
    if not math.isfinite(score) or not 0 <= score <= 100:
        raise ValueError('invalid score')
    return '偏多' if score >= 70 else '觀望' if score >= 40 else '偏空'


def actual_direction(open_price, close_price):
    o, c = float(open_price), float(close_price)
    if not all(math.isfinite(v) and v > 0 for v in (o, c)):
        raise ValueError('invalid price')
    r = c / o - 1
    return r, '偏多' if r > THRESHOLD + 1e-12 else '偏空' if r < -THRESHOLD - 1e-12 else '觀望'


def parse(value):
    d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise ValueError('missing timezone')
    return d.astimezone(TW)


def prepare(data, recorded, pilot=False):
    as_of = parse(data['as_of'])
    if as_of > recorded or recorded.date() != as_of.date():
        raise ValueError('分析時間不符')
    if not pilot and (as_of.time() < time(19) or recorded.time() < time(19)):
        raise ValueError('正式樣本限19:00後；白天請用 --pilot')
    if data.get('mode') != 'latest' or data.get('calendar_status') != 'verified' or data.get('date_aligned') is not True:
        raise ValueError('交易日或資料對齊未通過，拒絕保存評估樣本')
    target = date.fromisoformat(data['expected_trade_date'])
    if not pilot and target != recorded.date():
        raise ValueError('正式樣本限當日完整日線已確認的交易日')
    rows = data['comparison']
    if len(rows) != 4 or {str(r['stock_id']) for r in rows} != set(STOCKS):
        raise ValueError('股票清單不完整')
    results = []
    for r in rows:
        if r.get('signal_available') is not True or r['date'] != str(target) or parse(r['as_of']) != as_of:
            raise ValueError('個股時間或訊號不符')
        t = float(r['technical_score']); combined = float(r['combined_score'])
        v1 = signal(t); v2 = signal(combined)
        if r['signal'] != v2:
            raise ValueError('分數與訊號不一致')
        if r.get('news_analyzed_at') and parse(r['news_analyzed_at']) > as_of:
            raise ValueError('新聞快照含未來資訊')
        eligible = r.get('status') == 'combined' and r.get('news_score') is not None and float(r['news_weight']) > 0
        results.append(dict(stock_id=str(r['stock_id']), technical_score=t, combined_score=combined,
            v1=v1, v2=v2, eligible=eligible, news_weight=r['news_weight'], status=r['status'],
            news_analyzed_at=r.get('news_analyzed_at'), news_status=r.get('news_status')))
    return dict(version=1, pilot=pilot, recorded_at=recorded.isoformat(), as_of=as_of.isoformat(),
                price_date=str(target), threshold=THRESHOLD, results=results)


def capture(pilot):
    import requests
    with requests.Session() as s:
        url = 'http://127.0.0.1:5000'
        user = input('登入帳號 [admin]：').strip() or 'admin'
        pw = getpass.getpass('登入密碼（不顯示）：')
        r = s.post(url+'/api/login', json={'username':user,'password':pw}, timeout=30)
        r.raise_for_status()
        if not r.json().get('success'):
            raise RuntimeError('登入失敗')
        try:
            r = s.get(url+'/api/compare', timeout=180); r.raise_for_status()
            record = prepare(r.json(), datetime.now(TW), pilot)
        finally:
            try: s.post(url+'/api/logout', timeout=10)
            except requests.RequestException: pass
    folder = BASE / ('pilot' if pilot else 'daily'); folder.mkdir(parents=True, exist_ok=True)
    stamp = parse(record['recorded_at'])
    path = folder / (stamp.strftime('%Y%m%d_%H%M%S_%f.json') if pilot else stamp.strftime('%Y%m%d.json'))
    # Never overwrite a prediction after observing subsequent prices.
    with path.open('x', encoding='utf-8') as f: json.dump(record, f, ensure_ascii=False, indent=2)
    for r in record['results']:
        print(r['stock_id'], 'V1', r['technical_score'], r['v1'], 'V2', r['combined_score'], r['v2'], '配對有效' if r['eligible'] else '無有效新聞，排除配對')
    print('已保存：', path, '（練習樣本，不納入正式統計）' if pilot else '（正式前瞻樣本）')


def next_session(anchor, a, b):
    if set(a) != set(b): raise ValueError('雙來源交易日不一致')
    return min((d for d in a if d > anchor), default=None)


def evaluate():
    from backend.market.stock_data import daily_cutoff, get_trading_dates
    from backend.analysis.decision_analysis import twse_market_dates, resolve_market_calendar
    from backend.market.database import load_stock_prices
    from backend.jobs.update_stocks import db_dates
    files = sorted((BASE/'daily').glob('*.json'))
    if not files:
        print('尚無正式樣本，請在交易日19:00後執行 --capture。'); return
    records = [json.loads(p.read_text(encoding='utf-8')) for p in files]
    now = datetime.now(TW); end = daily_cutoff(now)
    cal = resolve_market_calendar(now)
    if cal['status'] != 'verified': raise RuntimeError('目前交易日未通過交叉驗證')
    start = min(parse(r['recorded_at']).date() for r in records)
    a = {d for d in get_trading_dates() if start <= d <= end}
    b = twse_market_dates(start,end)
    if a != b: raise RuntimeError('雙來源歷史交易日不一致，暫停評估')
    out = []; pending = excluded = total = 0
    for rec in records:
        anchor = parse(rec['recorded_at']).date()
        target = next_session(anchor,a,b)
        if rec['pilot'] or rec['threshold'] != THRESHOLD: raise ValueError('樣本規格不符')
        for row in rec['results']:
            total += 1
            if not row['eligible']: excluded += 1; continue
            if target is None: pending += 1; continue
            sid = row['stock_id']
            _, valid = db_dates(sid,target,target)
            prices = load_stock_prices(sid,str(target),str(target))
            if target not in valid or len(prices)!=1 or prices[0]['date'] != str(target): pending += 1; continue
            ret, actual = actual_direction(prices[0]['open'],prices[0]['close'])
            out.append(dict(sample_date=str(anchor),target_date=str(target),stock_id=sid,
                technical_score=row['technical_score'],combined_score=row['combined_score'],
                v1=row['v1'],v2=row['v2'],actual=actual,return_pct=round(ret*100,6),
                v1_hit=int(row['v1']==actual),v2_hit=int(row['v2']==actual)))
    print(f'已記錄 {total} 筆；無新聞排除 {excluded}；待結果 {pending}；有效配對 {len(out)}')
    if not out: return
    path = BASE/'evaluation_results.csv'
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(out[0]));writer.writeheader();writer.writerows(out)
    for key in ('v1','v2'):
        n=sum(r[key+'_hit'] for r in out); print(f'{key.upper()} 三分類一致率：{n}/{len(out)} = {n/len(out):.1%}')
        directional=[r for r in out if r[key]!='觀望']; print(f'  非觀望訊號覆蓋率：{len(directional)}/{len(out)}；命中：{sum(r[key+"_hit"] for r in directional)}/{len(directional)}' if directional else '  無非觀望訊號')
    print('結果 CSV：',path,'；小樣本、未扣費用、非交易策略報酬，不能據此保證績效。')


def self_test():
    assert [signal(x) for x in (0,39.99,40,69.99,70,100)] == ['偏空','偏空','觀望','觀望','偏多','偏多']
    assert actual_direction(100,100.5)[1]=='觀望' and actual_direction(100,101)[1]=='偏多' and actual_direction(100,99)[1]=='偏空'
    d=date(2026,11,27); monday=d+timedelta(days=3)
    assert next_session(d,{d,monday},{d,monday})==monday
    assert next_session(d,{d},{d}) is None
    try: next_session(d,{d,monday},{d})
    except ValueError: pass
    else: raise AssertionError('calendar mismatch')
    stamp=datetime(2026,11,27,19,30,tzinfo=TW)
    row=dict(date=str(d),as_of=stamp.isoformat(),technical_score=35,combined_score=50,signal='觀望',signal_available=True,status='combined',news_score=60,news_weight=.6)
    data=dict(as_of=stamp.isoformat(),mode='latest',calendar_status='verified',date_aligned=True,expected_trade_date=str(d),comparison=[dict(row,stock_id=s) for s in STOCKS])
    assert len(prepare(data,stamp)['results'])==4
    data['comparison'][0]['status']='technical_only'; assert not prepare(data,stamp)['results'][0]['eligible']
    data['comparison'][0]['news_analyzed_at']=(stamp+timedelta(minutes=1)).isoformat()
    try: prepare(data,stamp)
    except ValueError: pass
    else: raise AssertionError('future news')
    print('8/8 PASS（離線績效紀錄規則測試）')


if __name__=='__main__':
    p=argparse.ArgumentParser(); group=p.add_mutually_exclusive_group(required=True)
    for flag in ('self-test','pilot','capture','evaluate'): group.add_argument('--'+flag,action='store_true')
    args=p.parse_args()
    try:
        if args.self_test: self_test()
        elif args.evaluate: evaluate()
        else: capture(args.pilot)
    except Exception as exc:
        print('FAIL:',type(exc).__name__,str(exc)); raise SystemExit(1)

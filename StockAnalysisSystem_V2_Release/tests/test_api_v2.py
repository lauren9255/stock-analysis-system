"""V2 HTTP smoke tests. Run while app.py is running. No DB writes or AI calls."""
import getpass
import os
import sys
from datetime import datetime, timedelta, timezone
import requests

BASE = os.getenv('STOCK_API_URL', 'http://127.0.0.1:5000').rstrip('/')
IDS = {'2330', '2317', '2308', '2454'}
HIST = {'start': '2026-10-01', 'end': '2026-10-30', 'mode': 'historical'}
counts = dict(PASS=0, FAIL=0, WARN=0)

def record(name, state, detail=''):
    counts[state] += 1
    print(f'[{state}] {name}' + (f' — {detail}' if detail else ''))

def check(name, sess, method, path, predicate, **kwargs):
    try:
        r = sess.request(method, BASE+path, timeout=120, **kwargs)
        try: d = r.json()
        except ValueError: d = None
        try: ok = predicate(r.status_code, d)
        except (TypeError, ValueError, KeyError, AttributeError): ok = False
        record(name, 'PASS' if ok else 'FAIL', f'HTTP {r.status_code}')
        return r.status_code, d
    except requests.RequestException as e:
        record(name, 'FAIL', str(e))
        return None, None

def decision_ok(s,d,mode):
    if s != 200 or d.get('mode') != mode: return False
    if abs(d['news_weight']+d['technical_weight']-1)>1e-8: return False
    if not d['signal_available']:
        return d['signal'] is None and d['light'] is None and d['score_is_provisional'] is True
    if d['date'] != d['expected_trade_date'] or d['calendar_status'] != 'verified': return False
    if d['light'] not in ('red','yellow','green'): return False
    if mode=='historical' and (d['news_score'] is not None or d['news_weight']!=0): return False
    expected = d['technical_score']*d['technical_weight']+(d['news_score'] or 0)*d['news_weight']
    return abs(d['score']-expected)<=.011

def comparison_ok(s,d,mode):
    if s != 200 or d['mode']!=mode: return False
    rows=d['comparison']
    if any(not decision_ok(200,r,mode) for r in rows): return False
    if d['ranking_available']:
        return (d['date_aligned'] and {r['stock_id'] for r in rows}==IDS and not d['errors']
                and len({r['status'] for r in rows})==1
                and all(r['date']==d['expected_trade_date'] and r['as_of_tw']==d['as_of'] for r in rows)
                and all(r['rank']==i for i,r in enumerate(rows,1))
                and all(a['score']>=b['score'] for a,b in zip(rows,rows[1:])))
    return all(r['rank'] is None for r in rows) and bool(d['ranking_warning'])

def main():
    print('=== V2 Flask API 整合測試（不呼叫 Gemini）===')
    sess=requests.Session()
    s,_=check('未登入拒絕分析',sess,'GET','/api/analysis/2330',lambda s,d:s==401)
    if s is None: return 1
    check('未登入拒絕新聞',sess,'GET','/api/news/2330',lambda s,d:s==401)
    check('錯誤帳密',sess,'POST','/api/login',lambda s,d:s==401,json={'username':'__invalid__','password':'__invalid__'})
    username=input('登入帳號 [admin]：').strip() or 'admin'
    password=os.getenv('STOCK_TEST_PASSWORD') or getpass.getpass('登入密碼（不顯示）：')
    s,d=check('登入',sess,'POST','/api/login',lambda s,d:s==200 and d['success'],json={'username':username,'password':password})
    if s!=200 or not d or not d.get('success'): return 1
    check('登入狀態',sess,'GET','/api/login-status',lambda s,d:s==200 and d['logged_in'])
    check('四檔股票清單',sess,'GET','/api/stocks',lambda s,d:s==200 and {r['id'] for r in d['stocks']}==IDS)
    for path in ('/api/stock/2881','/api/chart/2881','/api/analysis/2881','/api/news/2881'):
        check('富邦金已移除 '+path,sess,'GET',path,lambda s,d:s==404)
    for stock in sorted(IDS):
        check(stock+' 歷史股價',sess,'GET','/api/stock/'+stock,lambda s,d:s==200 and d['count']>0 and all(HIST['start']<=r['date']<=HIST['end'] for r in d['data']),params=HIST)
        check(stock+' 歷史圖表',sess,'GET','/api/chart/'+stock,lambda s,d:s==200 and d['count']>0 and all(k in d['data'][-1] for k in ('MA5','MA20','MA60','RSI','MACD','Signal','Histogram')),params=HIST)
        s,d=check(stock+' 新版新聞快照',sess,'GET','/api/news/'+stock,lambda s,d:s==200 and d['stock_id']==stock and d['count']==len(d['news'])<=5 and all(r['evidence_verified'] is True and all(k in r for k in ('title','source','published_at','url','summary','direction')) for r in d['news']))
        if s==200 and d and d.get('status')=='unavailable': record(stock+' 新聞可用性','WARN','快照不可用，需更新；不視為無重要新聞')
    s,d=check('四檔最新綜合比較與日期保護',sess,'GET','/api/compare',lambda s,d:comparison_ok(s,d,'latest'))
    if s==200 and d and not d.get('ranking_available'): record('最新正式排名','WARN',d.get('ranking_warning',''))
    if s==200 and d and d.get('errors'): record('最新比較個股分析','FAIL',str(d['errors']))
    s,d=check('單股最新綜合分析',sess,'GET','/api/analysis/2330',lambda s,d:decision_ok(s,d,'latest'))
    if s==200 and d and not d.get('signal_available'): record('最新正式訊號','WARN',d.get('status',''))
    s,d=check('單股歷史分析不混用新聞',sess,'GET','/api/analysis/2330',lambda s,d:decision_ok(s,d,'historical') and d['news_score'] is None and d['news_weight']==0,params=HIST)
    if s==200 and d and not d.get('signal_available'): record('歷史正式訊號','WARN',d.get('status',''))
    s,d=check('四檔歷史比較',sess,'GET','/api/compare',lambda s,d:comparison_ok(s,d,'historical') and all(r['news_weight']==0 and r['news_score'] is None for r in d['comparison']),params=HIST)
    if s==200 and d and d.get('errors'): record('歷史比較個股分析','FAIL',str(d['errors']))
    if s==200 and d and not d.get('ranking_available'): record('歷史正式排名','WARN',d.get('ranking_warning',''))
    check('歷史新聞不使用今天資料',sess,'GET','/api/news/2330',lambda s,d:s==200 and d['status']=='historical_not_used' and d['news']==[],params=HIST)
    check('反向日期拒絕',sess,'GET','/api/analysis/2330',lambda s,d:s==400,params={'start':'2026-10-31','end':'2026-10-01'})
    check('錯誤日期拒絕',sess,'GET','/api/chart/2330',lambda s,d:s==400,params={'end':'bad'})
    tomorrow=(datetime.now(timezone(timedelta(hours=8))).date()+timedelta(days=1)).isoformat()
    check('未來日期拒絕',sess,'GET','/api/analysis/2330',lambda s,d:s==400,params={'end':tomorrow})
    check('新聞篇數越界拒絕',sess,'GET','/api/news/2330?limit=6',lambda s,d:s==400)
    check('新聞篇數格式錯誤拒絕',sess,'GET','/api/news/2330?limit=abc',lambda s,d:s==400)
    check('登出',sess,'POST','/api/logout',lambda s,d:s==200 and d['success'])
    check('登出後拒絕比較',sess,'GET','/api/compare',lambda s,d:s==401)
    print('\n=== 結果：'+' / '.join(f'{k} {v}' for k,v in counts.items())+' ===')
    return 1 if counts['FAIL'] else 0

if __name__=='__main__': sys.exit(main())

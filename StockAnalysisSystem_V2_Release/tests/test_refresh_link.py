"""Verify that the V2 API consumes the newly published news snapshot. No AI calls or DB writes."""
from backend.paths import DATA_DIR, PROJECT_ROOT
import getpass
import json
import math
import os
import sys
from pathlib import Path

import requests
from backend.analysis.news_scoring import score_news, parse_time

BASE = DATA_DIR
URL = 'http://127.0.0.1:5000'


def same_number(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(float(a), float(b), abs_tol=0.011, rel_tol=0)


def run(sid):
    failed = 0
    passed = 0
    def check(label, ok):
        nonlocal failed, passed
        print(f'[{"PASS" if ok else "FAIL"}] {label}')
        passed += bool(ok)
        failed += not bool(ok)
    def load(path):
        return json.loads(path.read_text(encoding='utf-8-sig'))
    data = load(BASE / f'news_ai_test_result_{sid}.json')
    print('股票:', sid, data.get('stock_name'))
    print('快照分析時間:', data.get('analyzed_at'))
    print('快照蒐集時間:', (data.get('collection_metadata') or {}).get('collected_at'))
    articles = data.get('articles') or []
    check('本次更新成功且股票相符', data.get('refresh_status') == 'success' and data.get('status') == 'success' and str(data.get('stock_id')) == sid and data.get('scoring_ready') is True)
    check('入選文章均通過引用驗證', 1 <= len(articles) <= 5 and data.get('selected_count') == len(articles) and all(a.get('evidence_verified') is True for a in articles))
    archived = False
    for f in (BASE / 'news_snapshots' / sid).glob('*.json'):
        try:
            if load(f) == data:
                archived = True
                break
        except (OSError, ValueError):
            continue
    check('歷史快照已保存', archived)
    if failed:
        print('本機快照檢查失敗；先不要更新其他股票。')
        return 1
    with requests.Session() as session:
        user = input('登入帳號 [admin]：').strip() or 'admin'
        password = getpass.getpass('登入密碼（不顯示）：')
        resp = session.post(URL+'/api/login', json={'username':user,'password':password}, timeout=30)
        resp.raise_for_status()
        if not resp.json().get('success'):
            raise RuntimeError('登入失敗')
        try:
            resp = session.get(URL+f'/api/news/{sid}', timeout=60)
            resp.raise_for_status()
            news = resp.json()
            resp = session.get(URL+f'/api/analysis/{sid}', timeout=120)
            resp.raise_for_status()
            decision = resp.json()
            check('新聞 API 讀到本次快照', str(news.get('stock_id')) == sid and news.get('mode') == 'latest' and news.get('analyzed_at') == data.get('analyzed_at'))
            check('綜合分析 API 讀到同一快照', str(decision.get('stock_id')) == sid and decision.get('mode') == 'latest' and decision.get('news_analyzed_at') == data.get('analyzed_at'))
            n = score_news(data, as_of=news['as_of'])
            d = score_news(data, as_of=decision['as_of'], technical_score=decision['technical_score'])
            expected = {e['event_id'] for e in n['events']}
            shown = news.get('news') or []
            check('新聞 API 事件與有效快照一致', news.get('count') == len(shown) == len(expected) and {a.get('event_id') for a in shown} == expected and all(a.get('evidence_verified') is True for a in shown))
            check('新聞評分、權重與本機重算一致', news.get('status') == n['status'] and all(same_number(news.get(k), n[k]) for k in ('news_score','news_weight','neii')))
            check('綜合評分與本機重算一致', decision.get('news_status') == d['status'] and all(same_number(decision.get(k), d[k]) for k in ('news_score','news_weight','technical_weight','neii')) and same_number(decision.get('score'),d['combined_score']))
            print('API 入選有效新聞:', news.get('count'), '新聞狀態:', news.get('status'))
            print('股價日期:', decision.get('date'), '應使用交易日:', decision.get('expected_trade_date'), '交易日驗證:', decision.get('calendar_status'))
            print('新聞評分:', decision.get('news_score'), '新聞權重:', decision.get('news_weight'), '綜合評分:', decision.get('score'), '狀態:', decision.get('status'))
            if decision.get('signal_available'):
                check('正式訊號日期對齊', decision.get('calendar_status') == 'verified' and decision.get('date') == decision.get('expected_trade_date'))
            else:
                check('資料異常時阻止正式訊號', decision.get('signal') is None and decision.get('light') is None)
                print('[WARN] 正式訊號目前不可用；請檢查交易日及股價資料。')
            if d['news_score'] is None:
                print('[WARN] 快照雖已更新，但查詢當下沒有符合時效與評分條件的新聞。')
        finally:
            try:
                session.post(URL+'/api/logout',timeout=10)
            except requests.RequestException:
                pass
    print(f'結果：PASS {passed} / FAIL {failed}')
    return int(failed != 0)

if __name__ == '__main__':
    sid = sys.argv[1] if len(sys.argv)>1 else '2454'
    if sid not in {'2330','2317','2308','2454'} or len(sys.argv)>2:
        sys.exit('請指定四檔科技股之一')
    try:
        sys.exit(run(sid))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, requests.RequestException) as exc:
        print('[FAIL]', type(exc).__name__, str(exc))
        sys.exit(1)

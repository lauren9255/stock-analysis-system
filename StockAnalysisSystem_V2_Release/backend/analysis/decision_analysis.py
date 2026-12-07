"""V2 decision integration. Read-only DB access; no news retrieval or AI calls."""
from backend.paths import DATA_DIR, PROJECT_ROOT
import argparse
import json
import math
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from backend.market.stock_data import daily_cutoff, get_trading_dates
from backend.jobs.update_stocks import db_dates
from pathlib import Path

from backend.analysis.news_scoring import score_news

BASE_DIR = DATA_DIR
TW = timezone(timedelta(hours=8))
STOCKS = {'2330': '台積電', '2317': '鴻海', '2308': '台達電', '2454': '聯發科'}
# Both independent actual-session sources must agree. A scheduled holiday is
# only used to explain an otherwise missing weekday after the last session.
TWSE_MARKET_URL = 'https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK'
TWSE_HOLIDAY_URL = 'https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule'
CHECK_DAYS = 14


def _twse_json(url, params):
    import requests
    response = requests.get(url, params=dict(params, response='json'), timeout=15)
    response.raise_for_status()
    data = response.json()
    if str(data.get('stat', '')).lower() != 'ok' or not isinstance(data.get('data'), list):
        raise RuntimeError('證交所回傳非有效資料')
    return data


def twse_market_dates(start, end):
    result = set()
    month = start.replace(day=1)
    while month <= end:
        data = _twse_json(TWSE_MARKET_URL, {'date': month.strftime('%Y%m%d')})
        if '日期' not in data.get('fields', []):
            raise RuntimeError('證交所成交日期欄位不存在')
        ix = data['fields'].index('日期')
        for row in data['data']:
            y, m, d = map(int, str(row[ix]).split('/'))
            day = date(y + 1911 if y < 1911 else y, m, d)
            if day.replace(day=1) != month:
                raise RuntimeError('證交所回傳月份不符')
            if start <= day <= end:
                result.add(day)
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    return result


def twse_closed_dates(year):
    data = _twse_json(TWSE_HOLIDAY_URL, {'queryYear': year})
    fields = data.get('fields', [])
    if not all(f in fields for f in ('日期', '名稱', '說明')):
        raise RuntimeError('證交所開休市欄位異常')
    if str(data.get('queryYear')) != str(year):
        raise RuntimeError('證交所開休市回傳年度不符')
    result = set()
    for row in data['data']:
        day = date.fromisoformat(row[fields.index('日期')])
        if day.year != year:
            raise RuntimeError('證交所開休市日期年度不符')
        name = str(row[fields.index('名稱')])
        detail = str(row[fields.index('說明')])
        # Do not treat last/first trading days as holidays, even if the note
        # mentions a different day's closure.
        if '交易日' in name or '開始交易' in name or '最後交易' in name:
            continue
        if any(x in name + detail for x in ('放假', '補假', '無交易', '休市')):
            result.add(day)
    return result


def resolve_market_calendar(as_of, finmind_loader=None, twse_loader=None, closed_loader=None):
    cutoff = daily_cutoff(cutoff_time(as_of))
    start = cutoff - timedelta(days=CHECK_DAYS + 14)
    result = dict(status='calendar_unverified', cutoff=cutoff, target=None,
                  expected_dates=[], reason='', source='FinMind + TWSE')
    try:
        finmind = {d for d in (finmind_loader or get_trading_dates)() if start <= d <= cutoff}
        twse = set((twse_loader or twse_market_dates)(start, cutoff))
        if not finmind or not twse:
            raise RuntimeError('交易日資料為空')
        if finmind != twse:
            raise RuntimeError('FinMind 與證交所實際交易日不一致')
        target = max(finmind)
        weekdays = {target + timedelta(days=i) for i in range(1, (cutoff-target).days+1)
                    if (target + timedelta(days=i)).weekday() < 5}
        if weekdays:
            closed = set()
            for year in {d.year for d in weekdays}:
                closed.update((closed_loader or twse_closed_dates)(year))
            if not weekdays <= closed:
                raise RuntimeError('最近交易日後存在未確認休市的平日，可能是資料延遲或臨時休市')
        result.update(status='verified', target=target,
                      expected_dates=sorted(d for d in finmind if d >= target-timedelta(days=CHECK_DAYS)))
    except Exception as exc:
        result['reason'] = f'{type(exc).__name__}: {exc}'
    return result



def cutoff_time(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(value.replace('Z', '+00:00')) if isinstance(value, str) else value
    if not isinstance(dt, datetime) or dt.tzinfo is None:
        raise ValueError('分析時間必須含時區，例如 2026-11-26T22:32:00+08:00')
    return dt.astimezone(timezone.utc)


def price_end(cutoff):
    return daily_cutoff(cutoff)


def classify(score):
    if score >= 70:
        return '偏多', 'green', '偏多，可列入觀察名單'
    if score >= 40:
        return '觀望', 'yellow', '觀望，等待更多資訊'
    return '偏空', 'red', '偏空，宜審慎評估風險'


def combine_decision(technical, news_data=None, as_of=None, news_issue=None,
                     market_calendar=None, missing_dates=None, mode='latest', unexpected_dates=None):
    cutoff = cutoff_time(as_of)
    stock_id = str(technical['stock_id'])
    if stock_id not in STOCKS:
        raise ValueError('不支援此股票代號')
    trade_date = date.fromisoformat(str(technical['date']))
    if trade_date > price_end(cutoff):
        raise ValueError('技術面包含分析截止時間尚未完成的日線資料')
    score = float(technical['score'])
    if not math.isfinite(score) or not 0 <= score <= 100:
        raise ValueError('技術面分數須介於0至100')
    warnings = []
    if mode not in ('latest', 'historical'):
        raise ValueError('不支援的分析模式')
    if mode == 'historical':
        news_data = None
        news_issue = '歷史模式尚無可驗證的新聞快照，僅使用當期技術面。'
    if news_data is not None and str(news_data.get('stock_id')) != stock_id:
        news_issue = '新聞股票代號不符，已排除。'
        news_data = None
    if news_data is not None:
        try:
            news = score_news(news_data, as_of=cutoff.isoformat(), technical_score=score)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            news_issue = '新聞資料格式異常，無法評分。'
            news = None
    else:
        news = None
    if news is None:
        news = {'news_score': None, 'news_weight': 0.0, 'technical_weight': 1.0,
                'combined_score': score, 'neii': None, 'status': 'no_usable_analysis',
                'events': [], 'risk_alerts': [], 'warnings': []}
        warnings.append(news_issue or '尚無此股票的新聞分析檔案。')
    warnings.extend(news.get('warnings', []))
    if news['news_score'] is None:
        warnings.append('本次僅依技術面評分，不代表沒有重大新聞。')
    combined = news['combined_score']
    signal, light, suggestion = classify(combined)
    price_age = (cutoff.astimezone(TW).date() - trade_date).days
    market_calendar = market_calendar or {}
    expected = market_calendar.get('target')
    calendar_ok = (market_calendar.get('status') == 'verified'
                   and isinstance(expected, date)
                   and market_calendar.get('cutoff') == price_end(cutoff))
    status = 'technical_only' if news['news_score'] is None else 'combined'
    if not calendar_ok:
        status = 'calendar_unverified'
        warnings.append('無法交叉確認交易日：' + (market_calendar.get('reason') or '未提供有效交易日檢核'))
    elif trade_date != expected:
        status = 'stale_technical' if trade_date < expected else 'technical_date_mismatch'
        warnings.append(f'股價日期 {trade_date} 與應使用交易日 {expected} 不一致。')
    elif missing_dates is None:
        status = 'technical_unverified'
        warnings.append('尚未驗證近期交易日完整性。')
    elif missing_dates or unexpected_dates:
        status = 'technical_gap'
        if missing_dates:
            warnings.append('近期股價缺少有效交易日：' + ', '.join(map(str, missing_dates)))
        if unexpected_dates:
            warnings.append('近期股價含非交易日資料：' + ', '.join(map(str, unexpected_dates)))
    allowed = status in ('combined', 'technical_only')
    if not allowed:
        signal, light, suggestion = None, None, '資料日期或完整性待確認，不提供正式訊號'
    elif news.get('risk_alerts'):
        suggestion += '；另有高影響風險事件，應優先查證。'
    if allowed and news.get('news_score') is None:
        suggestion = '僅技術面：' + suggestion
    if mode == 'historical' and allowed:
        suggestion = '歷史分析（非目前投資建議）：' + suggestion
    return {'stock_id': stock_id, 'stock_name': STOCKS[stock_id],
            'as_of': cutoff.isoformat(), 'date': trade_date.isoformat(),
            'close': technical.get('close'), 'technical_score': score,
            'technical_signal': technical.get('signal'), 'technical_reasons': technical.get('reasons', []),
            'indicators': technical.get('indicators', {}),
            'news_score': news['news_score'], 'news_weight': news['news_weight'],
            'technical_weight': news['technical_weight'], 'neii': news['neii'],
            'score': combined, 'combined_score': combined, 'signal': signal, 'light': light,
            'suggestion': suggestion,
            'status': status, 'mode': mode, 'signal_available': allowed,
            'calendar_status': market_calendar.get('status', 'calendar_unverified'),
            'calendar_source': market_calendar.get('source'),
            'expected_trade_date': expected.isoformat() if isinstance(expected,date) else None,
            'daily_cutoff': price_end(cutoff).isoformat(),
            'missing_trade_dates': [str(d) for d in missing_dates] if missing_dates is not None else None,
            'unexpected_trade_dates': [str(d) for d in unexpected_dates] if unexpected_dates is not None else None,
            'news_analyzed_at': news_data.get('analyzed_at') if news_data else None,
            'news_collected_at': (news_data.get('collection_metadata') or {}).get('collected_at') if news_data else None,
            'price_age_days': price_age, 'news_status': news['status'], 'risk_alerts': news.get('risk_alerts', []),
            'warnings': list(dict.fromkeys(warnings)), 'news_analysis': news,
            'disclaimer': '規則式研究評分，非上漲機率或保證獲利；尚未經歷史回測校準。'}


def analyze_decision(stock_id, as_of=None, start=None, news_dir=BASE_DIR,
                     market_calendar=None, mode='latest'):
    from backend.analysis.analysis import analyze_stock  # defer MySQL dependencies for offline tests
    stock_id = str(stock_id)
    if stock_id not in STOCKS:
        raise ValueError('不支援此股票代號')
    cutoff = cutoff_time(as_of)
    calendar = market_calendar if market_calendar is not None else resolve_market_calendar(cutoff)
    end = calendar['target'] if calendar.get('status') == 'verified' else price_end(cutoff)
    start = date.fromisoformat(start) if start else end - timedelta(days=120)
    if start > end:
        raise ValueError('開始日期不可晚於結束日期')
    technical = analyze_stock(stock_id, start.isoformat(), end.isoformat())
    path = Path(news_dir) / f'news_ai_test_result_{stock_id}.json'
    issue = None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError('JSON 須為物件')
    except FileNotFoundError:
        data, issue = None, '找不到新聞分析 JSON。'
    except (OSError, ValueError):
        data, issue = None, '新聞分析 JSON 無法讀取。'
    missing = None
    unexpected = None
    if calendar.get('status') == 'verified':
        expected = set(calendar['expected_dates'])
        try:
            _, valid = db_dates(stock_id, min(expected), end)
            missing = sorted(expected - valid)
            # A spurious stored non-session row can also invalidate indicators.
            unexpected = sorted(valid - expected)
        except Exception:
            missing = None
    return combine_decision(technical, data, cutoff, issue, calendar, missing, mode, unexpected)


def self_test():
    now = '2026-11-26T22:32:00+08:00'
    a = dict(event_id='E1', selected=True, evidence_verified=True, published=now,
             event_date='2026-11-26', relevance_score=100, importance_score=100,
             impact='高', direct_impact='直接', direction='利空', event_status='已發生',
             source_type='官方原始資料', url='https://www.tsmc.com/example',
             time_horizon='短期', already_reflected='可能未反映', independent_source_count=None)
    d = dict(stock_id='2330', stock_name='模擬', scoring_ready=True, status='success',
             collection_status='success', collection_metadata=dict(collected_at=now, candidate_count=1),
             analyzed_at=now, articles=[a])
    tech = dict(stock_id='2330', date='2026-11-26', score=70, close=100, signal='偏多')
    cal = dict(status='verified', target=date(2026,11,26), cutoff=date(2026,11,26), source='mock')
    def combine(t, n, stamp, **kwargs):
        kwargs.setdefault('market_calendar', cal)
        kwargs.setdefault('missing_dates', [])
        return combine_decision(t,n,stamp,**kwargs)
    tests = []
    def check(name, condition):
        assert condition, name
        tests.append(name)
        print(name, 'PASS')
    r = combine(tech, d, now)
    check('重大利空整合', r['news_weight']==.75 and r['score']==33.53 and r['light']=='red' and bool(r['risk_alerts']))
    q=deepcopy(d); q['articles'][0]['direction']='利多'
    r=combine(tech,q,now)
    check('重大利多整合', r['score']==76.47 and r['light']=='green')
    r=combine(tech,None,now)
    check('無新聞檔案降級',r['score']==70 and r['news_score'] is None and r['status']=='technical_only')
    q=deepcopy(d); q['stock_id']='2317'
    r=combine(tech,q,now)
    check('防止跨股票誤用',r['news_weight']==0)
    q=deepcopy(d); q['analyzed_at']='2026-11-27T12:00:00+08:00'
    check('禁止未來AI資訊',combine(tech,q,now)['news_weight']==0)
    old=dict(tech,date='2026-11-20')
    r=combine(old,d,now)
    check('過舊股價不發出正式訊號',r['status']=='stale_technical' and r['light'] is None and r['score']==33.53)
    try:
        combine(dict(tech,date='2026-11-27'),d,now)
    except ValueError:
        check('禁止未來日線',True)
    else:
        check('禁止未來日線',False)
    try:
        combine(tech,d,'2026-11-26T10:00:00+08:00')
    except ValueError:
        check('盤中未完成日線排除',True)
    else:
        check('盤中未完成日線排除',False)
    q=deepcopy(d); q['status']='service_error'; q['scoring_ready']=False
    check('AI異常降級',combine(tech,q,now)['status']=='technical_only')
    check('紅黃綠燈邊界',classify(39.99)[1]=='red' and classify(40)[1]=='yellow' and classify(70)[1]=='green')
    check('18:00前日線不可用', price_end(cutoff_time('2026-11-26T17:59:00+08:00')) == date(2026,11,25))
    check('18:00後可用當日日線', price_end(cutoff_time('2026-11-26T18:00:00+08:00')) == date(2026,11,26))
    days = [date(2026,11,25), date(2026,11,26)]
    def calendar(stamp, fm, tw, closed=()):
        return resolve_market_calendar(stamp, lambda: fm, lambda s,e: {d for d in tw if s<=d<=e}, lambda y: set(closed))
    check('雙來源交易日一致', calendar(now,days,days)['target']==days[-1])
    check('雙來源不一致阻止訊號', combine(tech,d,now,market_calendar=calendar(now,days,days[:1]))['signal'] is None)
    check('雙來源皆延遲亦不判定正常', calendar(now,days[:1],days[:1])['status']=='calendar_unverified')
    fri=date(2026,11,27)
    weekend='2026-11-29T22:00:00+08:00'
    check('週末使用週五收盤', calendar(weekend,[fri],[fri])['target']==fri)
    holiday='2026-11-30T22:00:00+08:00'
    check('已確認休市使用前一交易日', calendar(holiday,[fri],[fri],[date(2026,11,30)])['target']==fri)
    check('未確認平日休市阻止訊號', calendar(holiday,[fri],[fri])['status']=='calendar_unverified')
    check('近期缺漏阻止訊號', combine(tech,d,now,missing_dates=[days[0]])['status']=='technical_gap')
    check('未檢查近期缺漏阻止訊號', combine(tech,d,now,missing_dates=None)['signal'] is None)
    check('歷史模式不使用今日新聞', combine(tech,d,now,mode='historical')['news_weight']==0)
    check('差一天交易日也拒絕正式訊號', combine(dict(tech,date='2026-11-25'),d,now)['status']=='stale_technical')
    check('非交易日日線阻止訊號', combine(tech,d,now,unexpected_dates=[date(2026,11,22)])['status']=='technical_gap')
    print(f'{len(tests)}/{len(tests)} PASS（離線整合規則測試）')


def main():
    parser=argparse.ArgumentParser(description='技術面與新聞面整合測試（只讀取資料庫及既有JSON）')
    parser.add_argument('stocks', nargs='*', choices=None)
    parser.add_argument('--as-of', help='含時區的分析截止時間，預設目前時間')
    parser.add_argument('--start', help='技術面起始日期，預設截止日前120日')
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--mode', choices=['latest','historical'], default='latest')
    args=parser.parse_args()
    if args.self_test:
        self_test()
    if not args.stocks and not args.self_test:
        parser.error('請提供股票代號或 --self-test')
    cutoff=cutoff_time(args.as_of)
    errors=0
    calendar = resolve_market_calendar(cutoff) if args.stocks else None
    if calendar is not None:
        print('交易日交叉檢核：',calendar['status'],'應使用交易日：',calendar['target'],'日線上限：',calendar['cutoff'])
        if calendar['reason']:
            print('交易日異常：',calendar['reason'])
    batch=[]
    for sid in args.stocks:
        try:
            r=analyze_decision(sid,cutoff,args.start,market_calendar=calendar,mode=args.mode)
            batch.append(r)
            filename=BASE_DIR / f'decision_test_result_{sid}.json'
            filename.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8')
            print(f"\n{sid} {r['stock_name']} | 分析截至 {cutoff.astimezone(TW).isoformat()}")
            print('應使用交易日:',r['expected_trade_date'],'股價日期:',r['date'],'收盤:',r['close'],'技術分:',r['technical_score'])
            print('新聞分:',r['news_score'],'NEII:',r['neii'],'新聞權重:',r['news_weight'],'技術權重:',r['technical_weight'])
            print('綜合分:',r['score'],'訊號:',r['signal'],'狀態:',r['status'])
            print('參考提示:',r['suggestion'])
            for w in r['warnings']:
                print('注意:',w)
            for alert in r['risk_alerts']:
                print('風險:',alert.get('title'),alert.get('message'))
            print('輸出:',filename)
        except Exception as exc:
            errors+=1
            print(f'{sid} FAIL: {type(exc).__name__}: {exc}')
    if args.stocks:
        aligned = (len(batch)==len(args.stocks) and all(r['signal_available'] for r in batch)
                   and len({r['date'] for r in batch}) == 1)
        print('共同交易日與資料完整性檢核：', 'PASS' if aligned else 'FAIL（不可進行正式比較）')
    return 1 if errors or (args.stocks and not aligned) else 0


if __name__=='__main__':
    raise SystemExit(main())

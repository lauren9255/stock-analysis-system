"""Rule-based news scoring V2. NEII and dynamic weights. No network or third-party dependencies."""
import argparse
import json
import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
from copy import deepcopy
from datetime import timedelta

IMPACT = {'高': 1.0, '中': .65, '低': .3}
DIRECTION = {'利多': 1, '利空': -1, '中立': 0, '多空並存': 0}
STATUS = {'已發生': .85, '官方確認': .9, '官方提案或預測': .65, '媒體報導': .7}
REFLECTED = {'可能已反映': .45, '可能未反映': 1., '未知': .75}

def clamp(x, lo=0., hi=1.):
    return max(lo, min(hi, x))

def parse_time(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        try:
            dt = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

# NEII thresholds are research hypotheses, not calibrated probabilities.
LEVELS = [(90, .75), (75, .70), (55, .60), (35, .45), (0, .30)]
OFFICIAL_DOMAINS = {
    '2330': ('tsmc.com',), '2317': ('honhai.com', 'foxconn.com'),
    '2308': ('deltaww.com',), '2454': ('mediatek.com',),
}


def official_origin(article, stock_id):
    # A conservative domain allowlist, not independent verification of facts.
    host = (urlparse(str(article.get('url') or '')).hostname or '').lower()
    domains = OFFICIAL_DOMAINS.get(str(stock_id), ()) + ('mops.twse.com.tw',)
    return article.get('source_type') == '官方原始資料' and any(
        host == d or host.endswith('.'+d) for d in domains)


def fresh_points(hours):
    if hours <= 12: return 100
    if hours <= 24: return 85
    if hours <= 48: return 60
    if hours <= 72: return 35
    return 0


def score_news(data, as_of=None, technical_score=None):
    if technical_score is not None and (not math.isfinite(technical_score) or not 0 <= technical_score <= 100):
        raise ValueError('technical_score must be between 0 and 100')
    meta = data.get('collection_metadata') or {}
    analyzed = parse_time(data.get('analyzed_at'))
    collected = parse_time(meta.get('collected_at'))
    now = parse_time(as_of) if as_of else analyzed or collected
    # A no-relevant-news result without analysis time cannot be used in a historical replay.
    if data.get('status') == 'no_relevant_news' and analyzed is None and as_of is None:
        raise ValueError('Missing analysis time: provide current --as-of for no_relevant_news')
    if now is None:
        raise ValueError('Valid --as-of, analyzed_at or collected_at required')
    coverage = data.get('collection_status', 'unknown')
    result = dict(stock_id=data.get('stock_id'), stock_name=data.get('stock_name'),
                  as_of=now.isoformat(), scoring_version='v2-neii',
                  collection_status=coverage, analysis_status=data.get('status'),
                  events=[], excluded=[], warnings=[], risk_alerts=[])
    warnings = result['warnings']
    if coverage != 'success' or meta.get('search_errors') or meta.get('rate_limited'):
        warnings.append('新聞蒐集完整性不足或未確認，不代表市場平穩。')
    seen = set()
    eligible = (data.get('scoring_ready') is True and data.get('status') == 'success'
                and analyzed is not None and analyzed <= now
                and (collected is None or collected <= now))
    if eligible and coverage not in ('collection_error', 'no_valid_content', 'no_candidates', 'no_news'):
        for a in data.get('articles', []):
            eid = a.get('event_id')
            pub = parse_time(a.get('published'))
            if (not eid or eid in seen or a.get('selected') is not True
                or a.get('evidence_verified') is not True or not pub or pub > now
                or a.get('direction') not in DIRECTION or a.get('impact') not in IMPACT):
                result['excluded'].append(dict(event_id=eid, reason='重複、無效、未驗證或截止時間後的新聞'))
                continue
            age_pub = (now-pub).total_seconds()/86400
            if age_pub > 3:
                result['excluded'].append(dict(event_id=eid, reason='新聞發布已超過72小時'))
                continue
            try:
                rel, imp = float(a['relevance_score']), float(a['importance_score'])
                if not all(math.isfinite(v) and 0 <= v <= 100 for v in (rel, imp)) or rel < 60 or imp < 40:
                    raise ValueError()
            except (KeyError, ValueError, TypeError):
                result['excluded'].append(dict(event_id=eid, reason='評分無效或未達篩選門檻'))
                continue
            seen.add(eid)
            event = parse_time(a.get('event_date'))
            # AI event dates have day precision and refer to Taiwan local dates.
            local_day = now.astimezone(timezone(timedelta(hours=8))).date()
            event_day = event.date() if event else None
            future = event_day is not None and event_day > local_day
            age_event = (local_day-event_day).days if event_day and not future else None
            half = {'短期': 7, '中期': 30, '長期': 90}.get(a.get('time_horizon'), 14)
            freshness = 2 ** (-age_pub/7) * (2 ** (-age_event/half) if age_event is not None else .8)
            official = official_origin(a, data.get('stock_id'))
            status = a.get('event_status')
            source = a.get('source_type')
            credibility = STATUS.get(status, .2 if status=='傳聞' else .5)
            # A media report of an official statement is not a direct official source.
            if not official: credibility = min(credibility, .7)
            if source in ('AI生成摘要', '轉載或摘要', '未明'):
                credibility = min(credibility, .45 if source=='AI生成摘要' else .55)
            if future: credibility *= .85
            direct = {'直接': 1., '間接': .65}.get(a.get('direct_impact'), .5)
            reflected = REFLECTED.get(a.get('already_reflected'), .65)
            strength = clamp((.6*rel+.4*imp)/100 * IMPACT[a['impact']] * freshness * credibility * direct * reflected)
            signed = DIRECTION[a['direction']] * strength
            # NEII independent of the sign of the news.
            impact_points = {('高','直接'):100, ('高','間接'):80,
                             ('中','直接'):70, ('中','間接'):50,
                             ('低','直接'):30, ('低','間接'):15}.get((a['impact'],a.get('direct_impact')), 10)
            certainty = {'已發生':100, '官方確認':85, '官方提案或預測':50,
                         '媒體報導':70, '傳聞':20, '未明':30}.get(status,30)
            if not official: certainty = min(certainty,70)
            if future: certainty = min(certainty,60)
            if source in ('AI生成摘要','轉載或摘要','未明'): certainty = min(certainty,40)
            time_points = fresh_points(age_pub*24)
            if age_event is None: time_points *= .8
            elif age_event > 3: time_points = 0
            elif age_event >= 2: time_points = min(time_points,60 if age_event==2 else 35)
            count = a.get('independent_source_count')
            # Unknown independence is not evidence of zero reports: no bonus awarded.
            heat = min(100,20*count) if type(count) is int and count>=0 else 0
            neii = .4*imp + .25*impact_points + .15*certainty + .1*time_points + .1*heat
            raw_weight = next(w for threshold,w in LEVELS if neii>=threshold)
            caps = []
            if not (official and status in ('已發生','官方確認') and not future and age_event is not None and age_event<=1 and age_pub<=1 and imp>=90 and impact_points==100):
                caps.append((.70,'未滿足最高權重的官方、直接、高影響及時效條件'))
            if not official or future or age_event is None:
                caps.append((.60,'非直接官方來源、日期未明或未來事件'))
            if age_event is None and age_pub>2:
                caps.append((.45,'發布超過48小時且事件日期未明'))
            if age_event is not None and age_event>3:
                caps.append((.45 if age_event<=7 else .30,'舊事件，未證實有新的進展'))
            if a['impact']=='低': caps.append((.30,'低實質影響'))
            if a.get('already_reflected')=='可能已反映': caps.append((.45,'可能已反映在股價'))
            if status in ('傳聞','未明') or source in ('AI生成摘要','轉載或摘要','未明'):
                caps.append((.30,'消息確認程度或來源品質不足'))
            if coverage!='success' or meta.get('search_errors') or meta.get('rate_limited'):
                caps.append((.60,'蒐集完整性不足或未確認'))
            weight = min([raw_weight]+[v for v,_ in caps])
            result['events'].append(dict(event_id=eid,title=a.get('title'),direction=a['direction'],
                strength=round(strength,6), signed_strength=round(signed,6), freshness=round(freshness,6),
                credibility=credibility,direct_factor=direct,reflection_factor=reflected,
                date_basis='future_event_publication' if future else 'event_and_publication' if event else 'publication_only',
                mixed_direction=a['direction']=='多空並存', neii=round(neii,2),
                neii_components=dict(importance=imp,impact=impact_points,certainty=certainty,timeliness=time_points,heat=heat),
                independent_source_count=count, official_origin=official, raw_weight=raw_weight,
                event_weight=weight, weight_caps=[reason for v,reason in caps if v<raw_weight],
                event_age_days=age_event, publication_age_hours=round(age_pub*24,2)))
            if a['direction'] in ('利空','多空並存') and a['impact']=='高' and imp>=75 and age_pub<=2:
                result['risk_alerts'].append(dict(event_id=eid, title=a.get('title'),
                    message='高影響風險事件，請查證消息及是否已反映；不等於股價必跌。'))
    events=result['events']
    weight=0.; news=None
    if events:
        pos=sum(max(0,e['signed_strength']) for e in events)
        neg=sum(max(0,-e['signed_strength']) for e in events)
        news=50+50*(math.exp(-neg)-math.exp(-pos))
        weight=max(e['event_weight'] for e in events)
        driver=max(events,key=lambda e:(e['event_weight'],e['neii']))
        result.update(status='scored', neii=max(e['neii'] for e in events), weight_driver_event_id=driver['event_id'],
                      positive_strength=round(pos,6),negative_strength=round(neg,6))
        if pos>0 and neg>0 or any(e['mixed_direction'] for e in events):
            warnings.append('新聞存在多空分歧，方向分數可能抵銷，仍需留意風險。')
    else:
        complete = not meta.get('search_errors') and not meta.get('rate_limited') and (collected is not None and 0 <= (now-collected).total_seconds() <= 72*3600)
        if complete and coverage in ('no_candidates','no_news') and meta.get('candidate_count')==0 and data.get('status') in ('no_news','insufficient_data'):
            result['status']='no_candidates_observed'
        elif complete and (analyzed is None or analyzed<=now) and coverage=='success' and data.get('status')=='no_relevant_news' and data.get('selected_count')==0 and data.get('prepared_count',0)>0:
            result['status']='no_relevant_news_observed'
        else:
            result['status']='no_usable_analysis'
        warnings.append('本次無可用新聞評分，僅能參考技術面；不代表股價平穩。')
        result.update(neii=None, weight_driver_event_id=None,positive_strength=0.,negative_strength=0.)
    result['news_score']=round(news,2) if news is not None else None
    result['news_weight']=weight
    result['technical_weight']=round(1-weight,4)
    result['combined_score']=round(technical_score*(1-weight)+(result['news_score'] or 0)*weight,2) if technical_score is not None else None
    if technical_score is not None and news is not None and ((technical_score>=70 and news<45) or (technical_score<40 and news>55)):
        warnings.append('技術面與新聞面方向分歧，宜審慎評估。')
    return result


def self_test():
    now='2026-11-26T12:00:00+00:00'
    a=dict(event_id='E1',selected=True,evidence_verified=True,published=now,event_date='2026-11-26',
           relevance_score=100,importance_score=100,impact='高',direct_impact='直接',direction='利空',
           event_status='已發生',source_type='官方原始資料',url='https://www.tsmc.com/example',
           time_horizon='短期',already_reflected='可能未反映',independent_source_count=None)
    d=dict(stock_id='2330',stock_name='模擬測試',scoring_ready=True,status='success',collection_status='success',
           collection_metadata=dict(collected_at=now,candidate_count=1),analyzed_at=now,articles=[a])
    def check(name, data, expected, cutoff=None):
        r=score_news(data,cutoff,70)
        assert r['news_weight']==expected,(name,r)
        assert 0<=r['combined_score']<=100
        print(name, 'PASS', 'weight=',r['news_weight'], 'news=',r['news_score'],'combined=',r['combined_score'])
        return r
    r=check('重大利空',d,.75); assert r['combined_score']<40 and r['risk_alerts']
    q=deepcopy(d); q['articles'][0]['direction']='利多'; check('重大利多',q,.75)
    q=deepcopy(d); q['articles'][0]['direction']='多空並存'; assert check('重大多空並存',q,.75)['news_score']==50
    q=deepcopy(d); q['articles'][0].update(importance_score=60,impact='中',source_type='媒體報導',event_status='媒體報導'); check('一般事件',q,.60)
    q=deepcopy(d); q['articles'][0].update(importance_score=45,impact='低',direction='中立'); check('平淡新聞',q,.30)
    q=deepcopy(d); q['articles'][0].update(event_status='傳聞',source_type='媒體報導'); check('未證實傳聞',q,.30)
    q=deepcopy(d); q['articles'][0]['event_date']='2026-10-01'; check('舊事件重新報導',q,.30)
    q=deepcopy(d); q['collection_status']='partial_content'; check('蒐集不完整',q,.60)
    q=deepcopy(d); q['articles'].append(deepcopy(a)); assert len(check('重複事件',q,.75)['events'])==1
    q=deepcopy(d); q['articles'][0]['evidence_verified']=False; assert check('引用未驗證',q,0)['news_score'] is None
    q=deepcopy(d); q.update(status='service_error',scoring_ready=False); check('AI服務異常',q,0)
    q=deepcopy(d); q.update(status='insufficient_data',collection_status='no_candidates',articles=[]); q['collection_metadata']['candidate_count']=0
    assert check('正常搜尋零篇',q,0)['status']=='no_candidates_observed'
    q=deepcopy(d); q.update(status='no_relevant_news',selected_count=0,prepared_count=1,articles=[])
    assert check('無相關事件',q,0)['status']=='no_relevant_news_observed'
    q=deepcopy(d); q['articles'][0].update(event_date=None,published='2026-11-23T20:00:00+00:00',source_type='媒體報導',event_status='媒體報導'); check('較舊且日期未明',q,.45)
    q=deepcopy(d); q['collection_status']='collection_error'; check('新聞蒐集異常',q,0)
    check('超過72小時',d,0,'2026-11-30T12:00:00+00:00')
    check('禁止未來資訊',d,0,'2026-11-25T12:00:00+00:00')
    print('17/17 PASS（模擬規則測試，非預測績效）')

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('files', nargs='*')
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--as-of')
    parser.add_argument('--technical-score', type=float)
    args=parser.parse_args()
    if args.self_test:
        self_test()
    if not args.files and not args.self_test:
        parser.error("請提供 JSON 檔案或 --self-test")
    for filename in args.files:
        p=Path(filename)
        data=json.loads(p.read_text(encoding='utf-8-sig'))
        result=score_news(data,args.as_of,args.technical_score)
        out=p.with_name('news_scoring_result_'+str(data['stock_id'])+'.json')
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(result['stock_id'],result['stock_name'], 'news_score=',result['news_score'],'news_weight=',result['news_weight'],'technical_weight=',result['technical_weight'],'NEII=',result['neii'],'events=',len(result['events']),'combined=',result['combined_score'])

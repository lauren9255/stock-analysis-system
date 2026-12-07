"""Refresh the V2 news snapshots consumed by Flask. Run separately from Flask."""
from backend.paths import DATA_DIR, PROJECT_ROOT
import argparse
import json
import os
import subprocess
import shutil
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

BASE = DATA_DIR
STOCKS = {'2330':'台積電','2317':'鴻海','2308':'台達電','2454':'聯發科'}


def now():
    return datetime.now(timezone.utc)


def timestamp(value):
    dt = datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.tzinfo is None:
        raise ValueError('時間缺少時區')
    return dt.astimezone(timezone.utc)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def collect(sid, base):
    subprocess.run([sys.executable, '-u', '-m', 'backend.news.collect_news', sid],
                   cwd=PROJECT_ROOT, check=True, timeout=600)


def analyze(sid, name, articles, collection):
    from backend.news.news_ai import analyze_stock_news
    return analyze_stock_news(sid, name, articles, collection=collection)


def validate_collection(data, sid, started, finished):
    if not isinstance(data, dict) or str(data.get('stock_id')) != sid or data.get('stock_name') != STOCKS[sid]:
        raise ValueError('蒐集資料股票不符')
    if not started <= timestamp(data['collected_at']) <= finished:
        raise ValueError('不是本次蒐集的資料')
    articles = data.get('articles')
    if not isinstance(articles, list) or data.get('valid_count') != len(articles):
        raise ValueError('正文數量不符')
    if data.get('rate_limited') or data.get('search_errors') or data.get('collection_status') == 'collection_error':
        raise RuntimeError('蒐集服務異常或限流')
    status = data.get('collection_status')
    if status not in ('success','partial_content','no_candidates','no_valid_content'):
        raise ValueError('蒐集狀態不明')
    if status == 'no_candidates' and (data.get('candidate_count') != 0 or articles):
        raise ValueError('零候選狀態矛盾')
    if status == 'no_valid_content' or (status in ('success','partial_content') and not articles):
        raise RuntimeError('沒有可用正文')
    return articles


def publish(base, sid, result):
    latest = base/f'news_ai_test_result_{sid}.json'
    archive = base/'news_snapshots'/sid
    # Keep previous snapshot (including old V2 data) before replacing it.
    if latest.exists():
        archive.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(latest, archive/('previous_'+uuid4().hex+'.json'))
    tag = now().strftime('%Y%m%dT%H%M%S%fZ')+'_'+uuid4().hex[:8]
    atomic_json(archive/(tag+'.json'), result)
    atomic_json(latest, result)


def refresh_one(sid, base=BASE, collector=collect, analyzer=analyze, clock=now, reuse_collected=False):
    started = clock()
    data = {}
    stage = 'collection'
    try:
        if reuse_collected:
            print('沿用最近兩小時內已蒐集的新聞，不重新爬取。')
        else:
            collector(sid, base)
        data = read_json(base/f'news_test_data_{sid}.json')
        # Reuse is opt-in, bounded and never accepts future timestamps.
        earliest = started - timedelta(hours=2) if reuse_collected else started
        articles = validate_collection(data,sid,earliest,clock())
        stage = 'analysis'
        if not articles:
            # Successful search with zero candidates: no AI request needed.
            result = dict(stock_id=sid,stock_name=STOCKS[sid],status='no_news',
                          scoring_ready=False,articles=[],screening=[],selected_count=0,
                          input_count=0,prepared_count=0,models_used=[],analysis_mode='not_needed',
                          overall_analysis='本次搜尋未取得候選新聞，不代表市場平穩。')
        else:
            result = analyzer(sid, STOCKS[sid], articles, data)
            if not isinstance(result, dict) or str(result.get('stock_id')) != sid:
                raise ValueError('AI 結果股票不符')
            if result.get('status') == 'needs_review':
                stage = 'evidence'
                raise RuntimeError('AI 原文引用驗證未通過')
            if result.get('status') not in ('success','no_relevant_news'):
                raise RuntimeError('AI 結果未通過驗證')
            if result['status']=='success':
                selected=result.get('articles')
                if (result.get('scoring_ready') is not True or not isinstance(selected,list) or not 1<=len(selected)<=5
                    or result.get('selected_count')!=len(selected) or any(a.get('evidence_verified') is not True for a in selected)):
                    raise ValueError('AI 結果未通過正文引用驗證')
            elif result.get('selected_count')!=0 or result.get('articles'):
                raise ValueError('無相關新聞狀態矛盾')
        # Stamp the actual completion time, including zero-result cases.
        result.update(collection_status=data['collection_status'],collection_metadata={k:v for k,v in data.items() if k!='articles'},analyzed_at=clock().isoformat(),refresh_status='success',refresh_started_at=started.isoformat())
        ok, status = True, result['status']
    except Exception as exc:
        # Do not expose credentials or raw API responses through the website.
        error_type=type(exc).__name__
        result=dict(stock_id=sid,stock_name=STOCKS[sid],status='needs_review' if stage=='evidence' else ('service_error' if stage=='analysis' else 'insufficient_data'),
                    collection_status='collection_error' if stage=='collection' else data.get('collection_status','unknown'),
                    collection_metadata={'collected_at':data.get('collected_at')} if isinstance(data,dict) else {},
                    scoring_ready=False,articles=[],screening=[],selected_count=0,prepared_count=0,input_count=0,
                    analyzed_at=clock().isoformat(),refresh_started_at=started.isoformat(),refresh_status='failed',
                    refresh_error_stage=stage,refresh_error_type=error_type,
                    overall_analysis=('本次新聞原文引用驗證未通過，暫時僅使用技術面；不代表沒有重大新聞。' if stage=='evidence' else '本次新聞更新失敗，不能視為沒有重大新聞；暫時僅使用技術面。'))
        ok, status = False, stage+':'+error_type
    publish(base,sid,result)
    return ok, status


def self_test():
    t=datetime(2026,11,26,15,tzinfo=timezone.utc)
    def clock(): return t
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp); sid='2330'; p=base/f'news_ai_test_result_{sid}.json'
        def c(status='success', stale=False):
            def run(s,b):
                articles=[] if status in ('no_candidates','no_valid_content') else [{'title':'模擬新聞'}]
                atomic_json(b/f'news_test_data_{s}.json',dict(stock_id=s,stock_name=STOCKS[s],articles=articles,valid_count=len(articles),candidate_count=0 if status=='no_candidates' else 1,collection_status=status,collected_at=(t-timedelta(days=1) if stale else t).isoformat()))
            return run
        def a(s,n,articles,data):
            return dict(stock_id=s,stock_name=n,status='success',scoring_ready=True,selected_count=1,articles=[{'evidence_verified':True}])
        def fail(*args): raise RuntimeError('模擬失敗')
        def none(s,n,articles,data): return dict(stock_id=s,stock_name=n,status='no_relevant_news',selected_count=0,articles=[],scoring_ready=False)
        def check(label,condition):
            assert condition,label
            print(label,'PASS')
        ok,_=refresh_one(sid,base,c(),a,clock); check('正常更新',ok and read_json(p)['status']=='success')
        ok,_=refresh_one(sid,base,c('partial_content'),a,clock); check('部分正文可分析',ok and read_json(p)['collection_status']=='partial_content')
        ok,_=refresh_one(sid,base,c('no_candidates'),fail,clock); check('零候選不呼叫AI',ok and read_json(p)['status']=='no_news')
        ok,_=refresh_one(sid,base,c(),none,clock); check('無相關新聞',ok and read_json(p)['analyzed_at']==t.isoformat())
        ok,_=refresh_one(sid,base,c(stale=True),a,clock); check('拒絕舊蒐集檔',not ok and read_json(p)['collection_status']=='collection_error')
        ok,_=refresh_one(sid,base,c(),fail,clock); check('AI失敗明確降級',not ok and read_json(p)['status']=='service_error')
        ok,_=refresh_one(sid,base,c('no_valid_content'),a,clock); check('無正文不視為平穩',not ok and read_json(p)['status']=='insufficient_data')
        check('舊快照仍保存',any(read_json(x).get('status')=='success' for x in (base/'news_snapshots'/sid).glob('*.json')))
        c()(sid,base)
        ok,_=refresh_one(sid,base,fail,a,clock,reuse_collected=True)
        check('沿用新鮮正文不重新爬取',ok)
        c(stale=True)(sid,base)
        ok,_=refresh_one(sid,base,fail,a,clock,reuse_collected=True)
        check('拒絕超過兩小時的蒐集檔',not ok)
        def unverified(s,n,articles,data): return dict(stock_id=s,status='needs_review',scoring_ready=False)
        ok,_=refresh_one(sid,base,c(),unverified,clock)
        check('引用失敗獨立標記並降級',not ok and read_json(p)['status']=='needs_review' and not read_json(p)['scoring_ready'])
    print('11/11 PASS（離線更新流程測試）')


def parse_args(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('stocks', nargs='*', metavar='STOCK_ID',
                        help='股票代號：2330、2317、2308、2454；不指定則更新全部')
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--reuse-collected',action='store_true',help='僅重跑 AI，沿用兩小時內的新聞蒐集檔')
    args=parser.parse_args(argv)
    for sid in args.stocks:
        if sid not in STOCKS:
            parser.error(f'不支援股票代號 {sid}；可用代號：'+', '.join(STOCKS))
    return args


def main():
    args=parse_args()
    if args.self_test:
        self_test(); return 0
    stocks=list(dict.fromkeys(args.stocks or STOCKS))
    lock=BASE/'news_refresh.lock'
    try:
        fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError:
        print('已有更新程序或上次非正常結束；請先確認程序已停止，再處理 news_refresh.lock。'); return 1
    try:
        os.close(fd)
        results=[]
        for sid in stocks:
            print('\n==== 更新',sid,STOCKS[sid],'====',flush=True)
            ok,status=refresh_one(sid,reuse_collected=args.reuse_collected)
            results.append(ok)
            print(sid,'PASS' if ok else 'FAIL',status,flush=True)
        print('更新成功：',sum(results),'/',len(results))
        return 0 if all(results) else 1
    finally:
        lock.unlink(missing_ok=True)

if __name__=='__main__':
    sys.exit(main())

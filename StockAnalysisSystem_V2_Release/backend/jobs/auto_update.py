"""Local V2 updater. Run separately from Flask; no external scheduler packages."""
from __future__ import annotations
from backend.paths import DATA_DIR, PROJECT_ROOT
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

BASE = DATA_DIR
TW = timezone(timedelta(hours=8))
STOCKS = ('2330', '2317', '2308', '2454')
NEWS_HOURS = (8, 19)
PRICE_TIME = (18, 15)
STATE_FILE = 'auto_update_state.json'
LOG_FILE = 'auto_update.log'


def now():
    return datetime.now(TW)


def parse_time(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('缺少時區')
    return result.astimezone(TW)


def latest_slot(when, kind):
    when = when.astimezone(TW)
    times = [(h, 0) for h in NEWS_HOURS] if kind == 'news' else [PRICE_TIME]
    for offset in range(8):
        day = when.date() - timedelta(days=offset)
        if kind == 'prices' and day.weekday() >= 5:
            continue
        for h, m in reversed(times):
            slot = datetime(day.year, day.month, day.day, h, m, tzinfo=TW)
            if slot <= when:
                return slot
    raise RuntimeError('無法判斷更新時段')


def read_state(base):
    path = base / STATE_FILE
    if not path.exists():
        return {}
    result = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(result, dict):
        raise ValueError('排程狀態格式錯誤；請保留檔案並人工確認')
    for key, value in result.items():
        if key not in ('prices', 'news') or not isinstance(value, dict) or 'slot' not in value:
            raise ValueError('排程狀態格式錯誤；請保留檔案並人工確認')
        parse_time(value['slot'])
    return result


def write_state(base, state):
    path = base / STATE_FILE
    tmp = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def fresh_snapshot(base, sid, slot, when):
    try:
        data = json.loads((base / f'news_ai_test_result_{sid}.json').read_text(encoding='utf-8-sig'))
        collected = parse_time(data['collection_metadata']['collected_at'])
        analyzed = parse_time(data['analyzed_at'])
        if not (str(data['stock_id']) == sid and data['refresh_status'] == 'success'
                and slot <= collected <= analyzed <= when
                and data['collection_status'] in ('success', 'partial_content', 'no_candidates')):
            return False
        if data['status'] == 'success':
            articles = data['articles']
            return (data['scoring_ready'] is True and isinstance(articles, list)
                    and 1 <= len(articles) <= 5 and data['selected_count'] == len(articles)
                    and all(a.get('evidence_verified') is True for a in articles))
        return data['status'] in ('no_news', 'no_relevant_news') and data['selected_count'] == 0 and not data['articles']
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def plan_jobs(base, when, state, job='both'):
    result = []
    for kind in ('prices', 'news'):
        if job not in ('both', kind):
            continue
        slot = latest_slot(when, kind)
        previous = state.get(kind, {})
        if previous and parse_time(previous['slot']) >= slot:
            continue
        ids = [sid for sid in STOCKS if not fresh_snapshot(base, sid, slot, when)] if kind == 'news' else []
        result.append((kind, slot, ids))
    return result


def log(base, message):
    line = f'[{now().isoformat(timespec="seconds")}] {message}'
    print(line, flush=True)
    with (base / LOG_FILE).open('a', encoding='utf-8') as f:
        f.write(line + '\n')


def execute(base, kind, ids):
    if kind == 'news' and not ids:
        return 0
    cmd = [sys.executable, '-u', '-m', ('backend.jobs.update_stocks' if kind == 'prices' else 'backend.jobs.refresh_news')]
    if kind == 'news':
        cmd.extend(ids)
    # Child process handles network errors; do not run news and prices in parallel.
    # Stream child output to a log, so scheduled runs remain auditable.
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    with (base / LOG_FILE).open('a', encoding='utf-8') as f:
        f.write('執行：' + ' '.join(cmd) + '\n'); f.flush()
        with subprocess.Popen(cmd, cwd=PROJECT_ROOT, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace') as proc:
            try:
                for line in proc.stdout:
                    print(line.rstrip('\n'), flush=True)
                    f.write(line); f.flush()
                return proc.wait()
            except KeyboardInterrupt:
                # Ctrl+C is normally delivered to both console processes on Windows.
                # Do not forcibly kill a child writing a snapshot or a DB transaction.
                print('收到停止要求；等待子程序正常結束。', flush=True)
                proc.wait()
                raise


@contextmanager
def scheduler_lock(base):
    # OS-level advisory lock is released even after a crash. Keep the empty file.
    path = base / 'auto_update.lock'
    with path.open('a+b') as f:
        if path.stat().st_size == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('另一個 auto_update.py 正在執行') from exc
            try:
                yield
            finally:
                f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError('另一個 auto_update.py 正在執行') from exc
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)


def run_due(base, when, job='both', runner=execute):
    state = read_state(base)
    jobs = plan_jobs(base, when, state, job)
    success = True
    for kind, slot, ids in jobs:
        log(base, f'{kind} 時段 {slot.isoformat()}；待更新股票：{", ".join(ids) if kind == "news" else "四檔股價"}')
        try:
            code = runner(base, kind, ids)
        except Exception as exc:
            log(base, f'{kind} 執行異常：{type(exc).__name__}')
            code = 1
        # Record failed attempts too: no endless immediate retry or quota exhaustion.
        state[kind] = {'slot': slot.isoformat(), 'finished_at': now().isoformat(),
                       'status': 'success' if code == 0 else 'failed', 'exit_code': code,
                       'stocks': ids if kind == 'news' else list(STOCKS)}
        write_state(base, state)
        log(base, f'{kind} {"PASS" if code == 0 else "FAIL"}（exit={code}）')
        success = success and code == 0
    return success, len(jobs)


def show_plan(base, when, job):
    print('台灣時間：', when.isoformat(timespec='seconds'))
    print('股價：週一至週五 18:15；新聞：每日 ' + '、'.join(f'{h:02d}:00' for h in NEWS_HOURS))
    jobs = plan_jobs(base, when, read_state(base), job)
    for kind, slot, ids in jobs:
        print(kind, slot.isoformat(), '待更新：' + (', '.join(ids) or '無（已有本時段有效快照）') if kind == 'news' else '更新四檔股價')
    if not jobs:
        print('目前沒有待執行的時段。')
    print('DRY RUN：未連網、未呼叫 AI、未寫入資料庫或排程狀態。')


def self_test():
    def dt(day, hour, minute=0):
        return datetime(2026, 11, day, hour, minute, tzinfo=TW)
    checks = 0
    def check(label, result):
        nonlocal checks
        assert result, label
        checks += 1; print(label, 'PASS')
    check('新聞早晨時段', latest_slot(dt(27,10), 'news') == dt(27,8))
    check('新聞凌晨補最近時段', latest_slot(dt(27,2), 'news') == dt(26,19))
    check('股價18:15前不取當日', latest_slot(dt(27,18,14), 'prices') == dt(26,18,15))
    check('股價18:15後當日時段', latest_slot(dt(27,18,15), 'prices') == dt(27,18,15))
    check('週末補最近平日時段', latest_slot(dt(29,12), 'prices') == dt(27,18,15))
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp); when = dt(27,10); slot = dt(27,8)
        snapshot = dict(stock_id='2454', refresh_status='success', status='success', collection_status='success',
                        collection_metadata={'collected_at': dt(27,9).isoformat()}, analyzed_at=dt(27,9,5).isoformat(),
                        scoring_ready=True, selected_count=1, articles=[{'evidence_verified': True}])
        path=base/'news_ai_test_result_2454.json'
        path.write_text(json.dumps(snapshot),encoding='utf-8')
        check('同時段人工更新不重跑', fresh_snapshot(base,'2454',slot,when))
        snapshot['analyzed_at']=dt(27,11).isoformat(); path.write_text(json.dumps(snapshot),encoding='utf-8')
        check('未來快照不採用', not fresh_snapshot(base,'2454',slot,when))
        snapshot['analyzed_at']=dt(27,9,5).isoformat(); snapshot['articles'][0]['evidence_verified']=False
        path.write_text(json.dumps(snapshot),encoding='utf-8')
        check('未驗證快照不跳過', not fresh_snapshot(base,'2454',slot,when))
        calls=[]
        def fake(b, k, ids):
            calls.append((k,ids)); return 1 if k=='news' else 0
        ok,n=run_due(base,when,runner=fake)
        check('價格與新聞獨立執行及失敗紀錄', not ok and n==2 and [k for k,_ in calls]==['prices','news'] and read_state(base)['news']['status']=='failed')
        ok,n=run_due(base,when,runner=fake)
        check('重啟及失敗均不重複同時段', n==0 and len(calls)==2)
        check('13:00 不再安排新聞更新', latest_slot(dt(27,13), 'news') == dt(27,8) and not plan_jobs(base,dt(27,13),read_state(base)))
        check('18:59 尚未到晚間新聞時段', latest_slot(dt(27,18,59), 'news') == dt(27,8))
        check('19:00 晚間新聞可更新', latest_slot(dt(27,19), 'news') == dt(27,19) and [a[0] for a in plan_jobs(base,dt(27,19),read_state(base),job='news')]==['news'])
        old_state = {'news': {'slot': dt(27,13).isoformat()}}
        check('舊版13:00排程紀錄相容', not plan_jobs(base,dt(27,14),old_state,job='news') and [a[0] for a in plan_jobs(base,dt(27,19),old_state,job='news')]==['news'])
        with scheduler_lock(base):
            try:
                with scheduler_lock(base): pass
            except RuntimeError:
                blocked=True
            else: blocked=False
        check('排程重複執行鎖', blocked)
    print(f'{checks}/{checks} PASS（離線排程規則測試）')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_mutually_exclusive_group()
    modes.add_argument('--self-test',action='store_true')
    modes.add_argument('--dry-run',action='store_true')
    modes.add_argument('--run-once',action='store_true',help='只執行最近尚未嘗試的時段')
    modes.add_argument('--loop',action='store_true',help='保持終端機執行，每分鐘檢查排程')
    p.add_argument('--job',choices=['both','prices','news'],default='both')
    a=p.parse_args()
    if a.self_test:
        self_test(); return 0
    if not (a.run_once or a.loop):
        show_plan(BASE,now(),a.job); return 0
    for filename in ('update_stocks.py','refresh_news.py'):
        if not (PROJECT_ROOT/'backend'/'jobs'/filename).is_file():
            print('缺少必要程式：',filename); return 1
    try:
        with scheduler_lock(BASE):
            if a.run_once:
                ok,n=run_due(BASE,now(),a.job)
                print('本次執行時段數：',n); return 0 if ok else 1
            log(BASE,'自動更新排程啟動，每60秒檢查；Ctrl+C 可停止。')
            while True:
                run_due(BASE,now(),a.job)
                time.sleep(60)
    except KeyboardInterrupt:
        print('排程停止。'); return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print('排程停止：',exc); return 1

if __name__=='__main__':
    sys.exit(main())

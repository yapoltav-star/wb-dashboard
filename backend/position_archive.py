"""Rebuild closed CPM history from all available WB campaigns, including archived ones."""
import json
import time
from datetime import date, datetime, timedelta
import zlib, base64
from datetime import timezone
MSK=timezone(timedelta(hours=3))


def encode(data):
    return base64.b64encode(zlib.compress(json.dumps(data,ensure_ascii=False).encode())).decode()

PREFIX = 'position_archive_v1:'
DAY = timedelta(days=1)


def windows(ads, end):
    first = min(date.fromisoformat(x[2]) for x in ads)
    while end >= first:
        start = max(first, end - 30*DAY)
        pairs = sorted({(cid,nm) for cid,nms,born,last,status,pay in ads
                        if pay == 'cpm' and born <= str(end)
                        and (status != 7 or last >= str(start))
                        for nm in nms})
        yield str(start), str(end), pairs
        end = start - DAY


def archive(ads, api, read, save, end):
    last_call = 0
    for start, stop, pairs in windows(ads, end):
        key = PREFIX+start+':'+stop
        if read(key):
            continue
        rows = {}
        for offset in range(0,len(pairs),100):
            batch = pairs[offset:offset+100]
            body = {'from':start,'to':stop,'items':[dict(advertId=c,nmId=n) for c,n in batch]}
            for attempt in range(4):
                time.sleep(max(0,6.3-(time.monotonic()-last_call)))
                last_call = time.monotonic()
                try:
                    items = api('adv/v1/normquery/stats',body)['items'] or []
                    break
                except Exception as error:
                    if attempt==3 or getattr(error,'code',0) in (400,401,403):
                        raise
                    time.sleep(8*(attempt+1))
            for item in items:
                cid,nm = int(item['advertId']),int(item['nmId'])
                if (cid,nm) not in batch:
                    raise ValueError('Unexpected campaign')
                for daily in item.get('dailyStats') or []:
                    d, s = daily['date'][:10],daily['stat']
                    if not start<=d<=stop:
                        raise ValueError('Unexpected day')
                    rows.setdefault(d,[]).append([cid,nm,s['normQuery'],s.get('avgPos'),
                        *[s.get(k) or 0 for k in ('views','clicks','atbs','orders','spend')]])
        value=encode(dict(start=start,end=stop,rows=rows,pairs=len(pairs),updated=datetime.now(MSK).isoformat()))
        save(key,value)
        if read(key)!=value:
            raise RuntimeError('Supabase verification failed '+key)
        print(key,len(pairs),len(rows),sum(map(len,rows.values())),flush=True)


def resume(env):
    """Resume a fixed archive after an interrupted import. Daily updates use ad_keywords."""
    from ad_zones import decode
    from position_efficiency import database
    import httpx
    raw=database(env,{'select':'value','key':'eq.position_manifest_v1'})
    if not raw:
        return
    manifest=decode(raw[0]['value'])
    known={x['key'] for x in database(env,{'select':'key','key':'like.'+PREFIX+'*'})}
    pending=set()
    def read(k):
        if k in known:
            return True
        if k in pending:
            return env['get_setting_raw'](k)
        return None
    def save(k,v):
        if not env['save_setting_value'](k,v):
            raise RuntimeError('Archive write failed')
        pending.add(k)
    def api(path,body):
        r=httpx.post(env['WB_PROMOTION_URL']+'/'+path,json=body,headers=env['wb_headers'](),timeout=90)
        r.raise_for_status()
        return r.json()
    archive(manifest['ads'],api,read,save,date.fromisoformat(manifest['end']))


def register(env):
    env['scheduler'].add_job(lambda:resume(env),'interval',hours=6,
        next_run_time=datetime.now(MSK)+timedelta(seconds=90),id='position_backfill',max_instances=1,coalesce=True)

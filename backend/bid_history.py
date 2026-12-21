"""Moscow wall time. WB journal events are exact, polling gives bounds only."""
import base64
import json
import threading
import zlib
from datetime import datetime, timedelta, timezone

LOCK = threading.Lock()
LOG = 'search_bids_log_v1'
AUDIT = 'search_bids_audit_v1'
DAY = timedelta(days=1)


def key(cid, nm, word):
    return f"{cid}/{nm}/{' '.join(word.lower().split())}"


def observe(state, bids, stamp):
    current = {key(b['advert_id'], b['nm_id'], b['norm_query']): b['bid_kopecks']/100 for b in bids}
    last = state.get('last')
    if last and stamp <= last:
        raise ValueError('Stale bid snapshot')
    gap = last and datetime.fromisoformat(stamp)-datetime.fromisoformat(last) > timedelta(minutes=25)
    log = state.setdefault('log', {})
    for k in current.keys() | state.get('active', {}).keys():
        old, new = state.get('active', {}).get(k), current.get(k)
        if old != new or gap:
            log.setdefault(k, []).append([stamp, old, new, last if old else None, bool(gap)])
    state.update(active=current, last=stamp)


def collect(api):
    from group_bid_advice import live_bids
    with LOCK:
        url = api['SUPABASE_URL']+'/rest/v1/settings'
        headers = api['sb_headers']()
        r = api['httpx'].get(url, headers=headers, timeout=15, params={
            'select':'key,value,updated_at', 'key':f'in.({LOG},{AUDIT})'})
        r.raise_for_status()
        data = {x['key']:x for x in r.json()}
        state = json.loads(zlib.decompress(base64.b64decode(data[LOG]['value']))) if LOG in data else {}
        audit = json.loads(data[AUDIT]['value']) if AUDIT in data else {}
        bids = live_bids(api)
        stamp = api['_msk_now']().isoformat(' ', timespec='seconds')
        observe(state, bids, stamp)
        payload = dict(value=base64.b64encode(zlib.compress(json.dumps(state, ensure_ascii=False).encode())).decode(),
                       updated_at=datetime.now(timezone.utc).isoformat())
        headers = dict(headers, Prefer='return=representation')
        if LOG in data:
            r = api['httpx'].patch(url, params={'key':'eq.'+LOG,'updated_at':'eq.'+data[LOG]['updated_at'],'select':'key'},
                                   headers=headers, json=payload, timeout=15)
        else:
            r = api['httpx'].post(url, params={'select':'key'}, headers=headers, json=dict(key=LOG, **payload), timeout=15)
        r.raise_for_status()
        if not r.json():
            raise RuntimeError('Concurrent bid snapshot')
        return bids, (audit, state['log'])


def register(api):
    api['scheduler'].add_job(lambda: collect(api), 'interval', minutes=10,
                             next_run_time=datetime.now(timezone.utc)+timedelta(seconds=30),
                             max_instances=1, coalesce=True, id='search_bid_history')


def history_for(history, k, end, stats):
    audit, log = history
    events = [list(e)+[None,False] for e in audit.get(k, [])]
    exact = len(events)
    for row in log[k]:
        stamp, old, new, last, gap = row
        if not old and events and events[-1][2] == new:
            continue
        events.append(row)
    stop = datetime.fromisoformat(end)+DAY
    estimates = []
    segments = []
    changes = []
    for i, (stamp, old, new, last, gap) in enumerate(events):
        dt = datetime.fromisoformat(stamp)
        left = datetime.fromisoformat(last) if last else dt
        if last and old and new and not gap:
            estimates.append((left,dt))
            left = dt = left+(dt-left)/2
        if segments and events[i-1][2]:
            segments[-1][1] = left
        if new:
            segments.append([dt,stop,new])
        changes.append(dict(at=stamp,old=old,new=new,left=last,
                            kind='wb' if i<exact else 'gap' if gap else 'poll' if old and new else 'seen'))
    averages = {}
    for days in (1,3,7,14):
        start = stop-days*DAY
        total = seconds = 0
        for a,b,rate in segments:
            duration = max(0,(min(stop,b)-max(start,a)).total_seconds())
            total += duration*rate
            seconds += duration
        averages[str(days)] = dict(avg=round(total/seconds,2) if seconds else None,
                                   estimate=any(a<stop and b>start for a,b in estimates),
                                   complete=seconds==86400*days, hours=round(seconds/3600,2))
    result = dict(events=changes,averages=averages,comparison=None,hold='')
    begin = segments[-1][0]
    full = (stop-begin).days
    result['full_days'] = max(0,full)
    if full < 3:
        result['hold'] = 'Ждём 3 полных дня наблюдений'
    # Merge steps within a single day, never mix the transition day into stats.
    i = len(events)-1
    while i>0 and events[i-1][0][:10]==events[-1][0][:10] and events[i][1] and not events[i][4]:
        i -= 1
    if i == 0 or not events[i][1] or events[i][4] or not events[i-1][2]:
        return result
    boundary = datetime.fromisoformat((events[i][3] or events[i][0])[:10])
    prev = datetime.fromisoformat(events[i-1][0])
    after = datetime.fromisoformat(events[-1][0][:10])+DAY
    n = min(7,(stop-after).days,(boundary-prev).days,(boundary-(stop-14*DAY)).days)
    if n<=0:
        if full<7:
            result['hold'] = 'Нет полных дней для сравнения'
        return result

    def summary(start, rate):
        dates = [(start+j*DAY).date().isoformat() for j in range(n)]
        totals = {field:sum(stats.get(d,{}).get(field,0) for d in dates)
                  for field in ('views','clicks','orders','spend')}
        totals['spend'] = round(totals['spend'],2)
        return dict(start=dates[0],end=dates[-1],bid=rate,**totals,
                    cpo=round(totals['spend']/totals['orders'],2) if totals['orders'] else None)
    a = summary(boundary-n*DAY,events[i][1])
    b = summary(after,events[-1][2])
    result['comparison'] = dict(before=a,after=b,days=n)
    if full<7 and (n<3 or min(a['clicks'],b['clicks'])<30):
        result['hold'] = 'Мало данных до и после'
    return result

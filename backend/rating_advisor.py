"""Read-only WB scenarios. Counts and display buckets are separate evidence."""
import re
import time
from datetime import timedelta
from itertools import combinations

KEY = 'rating_monitor_v1'
WORDS = ('one', 'two', 'three', 'four', 'five')


def slot(now):
    day = now.date() - timedelta(days=int(now.hour < 7))
    return f"{day} {'07' if 7 <= now.hour < 18 else '18'}:00"


def analytics(api, start, end):
    rows = {}
    for offset in range(0, 20000, 1000):
        if offset:
            time.sleep(21)
        response = api['httpx'].post(api['WB_ANALYTICS_URL']+'/api/analytics/v2/item-rating',
            headers=api['wb_headers'](), timeout=45, json={
                'currentPeriod':dict(start=start, end=end),
                'orderBy':dict(field='feedbackCount', mode='desc'), 'limit':1000, 'offset':offset})
        response.raise_for_status()
        batch = response.json()['data']['items']
        for item in batch:
            nm = str(item['nmId'])
            if nm in rows:
                raise ValueError('Duplicate item-rating page')
            stars = {str(i):item[word+'Star']['current'] for i,word in enumerate(WORDS,1)}
            if all(type(v) is int for v in stars.values()) and sum(stars.values()) == item['feedbackCount']['current']:
                rows[nm] = stars
        if len(batch) < 1000:
            return rows
    raise ValueError('Incomplete analytics')


def advise(groups, products, cards, previous=None):
    catalog = {c['nm_id']:c for c in cards}
    states, options = [], []
    for name, members in groups.items():
        ratings = {products[n]['wb_rating'] for n in members if products[n]['wb_rating']}
        wb = next(iter(ratings)) if len(ratings)==1 else None
        stars = {n:products[n]['stars'] for n in members}
        if any(not s for s in stars.values()) or any(sum(s.get(k,0) for s in stars.values())<0 for k in '12345'):
            continue
        total = sum(sum(s.values()) for s in stars.values())
        loss = sum((5-int(k))*v for s in stars.values() for k,v in s.items())
        if not total:
            continue
        mean = 5-loss/total
        imt = catalog[members[0]]['imt_id']
        old = (previous or {}).get(imt, {})
        subjects = {catalog[n]['subject'] for n in members}
        blanks = [n for n in members if re.search('бланк|blank',catalog[n]['article'],re.I)
                  and stars[n].get('5',0)>0 and not any(stars[n].get(k,0) for k in '1234')]
        floor = round(wb-.05,2) if wb else None
        matched = bool(wb and floor-1e-10 <= mean < floor+.1-1e-10)
        state = dict(name=name, imt=imt, wb=wb, mean=mean, total=total, floor=floor,
                     matched=matched, prev=old.get('wb'), changed=bool(old and old['members']!=members),
                     members=members, loss=loss, blanks=blanks,
                     subject=next(iter(subjects)) if len(subjects)==1 else None)
        states.append(state)
    for donor in states:
        if not donor['matched'] or not donor['subject'] or donor['subject']=='Товары':
            continue
        # A combined scenario must still leave the donor 0.01 above its lower boundary.
        for size in (1,2,3):
            for ids in combinations(donor['blanks'],size):
                count = sum(products[n]['stars']['5'] for n in ids)
                left = donor['total']-count
                if left<=0:
                    continue
                after = 5-donor['loss']/left
                if after+1e-10 < donor['floor']+.01:
                    continue
                for target in states:
                    if target is donor or target['subject']!=donor['subject'] or not target['wb']:
                        continue
                    new = 5-target['loss']/(target['total']+count)
                    gain = new-target['mean']
                    if gain < .00001 or target['mean']>=4.97:
                        continue
                    up = target['matched'] and target['wb']<5 and new+1e-10>=target['floor']+.1
                    protect = target['matched'] and target['mean']<target['floor']+.01
                    near = not target['matched'] and (0 < target['floor']-target['mean'] <= .01 or
                            0 <= target['mean']-target['floor']-.1 <= .01)
                    priority = 4 if up else 3 if protect else 2 if target['matched'] else 1
                    if near and new >= target['floor']:
                        priority = 5
                    boundary = target['floor'] + (.1 if up or target['mean']>=target['floor']+.1 else 0)
                    score = ({5:2.5}.get(priority,priority), min(new-boundary,.01) if up or near else gain,
                             -size, after-donor['floor'])
                    options.append((score,dict(source=donor['name'], target=target['name'],
                        articles=[catalog[n]['article'] for n in ids], count=count,
                        before=donor['mean'], after=after, start=target['mean'], end=new,
                        floor=donor['floor'], kind=priority)))
    best = {}
    for _,plan in sorted(options,key=lambda pair:pair[0],reverse=True):
        best.setdefault(plan['target'],plan)
    return dict(groups=states, plans=list(best.values()))


def monitor(api, data, cards, by_nm, now):
    old = api['get_setting_json'](KEY,{})
    end = now.date()-timedelta(days=1)
    start = end-timedelta(days=364)
    extra = analytics(api,str(start),str(end))
    active = {n for ids in data['groups'].values() for n in ids}
    covered = active.intersection(extra)
    if not covered or len(covered)<.9*len(active):
        raise ValueError('Incomplete item-rating response')
    data.update(period_from=str(start),period_to=str(end))
    for n,item in by_nm.items():
        item['raw_report'] = item['report']
        stars = extra.get(n,{})
        item['stars'] = stars
        item['report'] = dict(source='item_rating',period_from=str(start),period_to=str(end),
                              stars=stars,total=sum(stars.values())) if stars else None
    if not old.get('data',{}).get('advisor',{}).get('analytics'):
        old = {}
    history = old.get("history", [])
    report = advise(data['groups'],by_nm,cards,history[-1]['values'] if history else {})
    values = {s['imt']:{k:s[k] for k in ('name','wb','mean','total','members')} for s in report['groups']}
    history = history[-59:]+[dict(at=data['updated_at'],values=values)]
    report.update(cards=len(cards), covered=len(covered), active=len(active), analytics=True,
                  ratings=sum(p['wb_rating'] is not None for p in by_nm.values()),
                  count=sum(sum(by_nm[n]['stars'].values()) for n in covered),
                  slot=slot(now), previous=old.get('at'))
    data['advisor']=report
    if not api['save_setting_value']('rating_workspace_wb_cards',cards):
        raise RuntimeError('Cannot persist WB catalog')
    if not api['save_setting_value'](KEY,dict(at=data['updated_at'],history=history,data=data)):
        raise RuntimeError('Cannot persist rating snapshot')

"""One owner-enabled experiment. No HTTP write endpoint or changes to budgets."""
import os
import json
from datetime import datetime, date, timedelta, timezone
import httpx
from night_bids import call
from position_efficiency import PILOT, TRIAL, MSK, LOG, key, database, decode, summary

AD,NM,WORD=PILOT
DAY=timedelta(days=1)


def live(env,restore=False):
    a=call(env,'GET','/api/advert/v2/adverts',params={'ids':AD})['adverts'][0]
    if (a['id']!=AD or a['bid_type']!='manual' or a['settings']['payment_type']!='cpm'
            or a.get('currency','RUB')!='RUB' or not a['settings']['placements']['search']
            or a['status'] not in ((9,11) if restore else (9,))):
        raise ValueError('Кампания недоступна')
    bids=call(env,'POST','/adv/v0/normquery/get-bids',json={'items':[{'advert_id':AD,'nm_id':NM}]})
    values=[x['bid_kopecks'] for x in bids['bids'] if
            (x['advert_id'],x['nm_id'],x['norm_query'])==PILOT]
    if len(values)!=1:
        raise ValueError('Ключ недоступен')
    return values[0]/100


def measure(env,start):
    days=[str(start+i*DAY) for i in range(3)]
    prefix='ad_keywords_v1:'
    blocks=database(env,{'select':'value','key':'in.('+','.join(prefix+d for d in days)+')'})
    rows=[]
    for block in blocks:
        data=decode(block['value'])
        for row in data['rows']:
            if tuple(row[:3])==PILOT:
                rows.append((data['day'],*row[3:]))
    if sorted(x[0] for x in rows)!=days:
        return None
    stats=summary(rows)
    totals=env['_funnel_products_range'](days[0],days[-1],[NM])
    return dict(stats,start=days[0],end=days[-1],allOrders=totals[NM]['orders'])


def replace(env,stamp,state):
    r=httpx.patch(env['SUPABASE_URL']+'/rest/v1/settings',
        params={'key':'eq.'+TRIAL,'updated_at':'eq.'+stamp,'select':'updated_at'},
        headers=dict(env['sb_headers'](),Prefer='return=representation'),
        json={'value':json.dumps(state,ensure_ascii=False),'updated_at':datetime.now(timezone.utc).isoformat()},timeout=15)
    r.raise_for_status()
    if not r.json():
        raise RuntimeError('Конкурирующий запуск')
    return r.json()[0]['updated_at']


def stable(env,start,now,rate):
    log=decode(database(env,{'select':'value','key':'eq.'+LOG})[0]['value'])
    k=key(*PILOT)
    last=datetime.fromisoformat(log['last']).replace(tzinfo=MSK)
    events=log.get('log',{}).get(k,[])
    return (log['active'].get(k)==rate and timedelta(0)<=now-last<timedelta(minutes=25)
            and any(x[0][:10]<str(start) and x[2]==rate for x in events)
            and not any(x[0][:10]>=str(start) and (x[1]!=x[2] or x[4]) for x in events))


def tick(env,now=None):
    now=now or datetime.now(MSK)
    rows=database(env,{'select':'value,updated_at','key':'eq.'+TRIAL})
    if not rows:
        return
    s=json.loads(rows[0]['value'])
    stamp=rows[0]['updated_at']
    if (s['ad'],s['nm'],s['word'])!=PILOT or s['initial']!=2000:
        return
    start=date.fromisoformat(s['start'])
    age=(now.date()-start).days
    mode=s['mode']
    def save(phase,message,**more):
        nonlocal stamp
        s.update(mode=phase,message=message,**more)
        stamp=replace(env,stamp,s)
    if mode=='observe':
        approval=os.getenv('POSITION_048_APPROVAL','')
        target=next((x for x in (1800,2200) if approval==f'{start}:{x}'),None)
        if age>=3 and now.hour>=8 and not target and not s.get('before') and age<=7:
            stats=measure(env,start)
            if stats:
                save('observe','Собраны три дня наблюдения. Ставки не менялись.',before=stats)
            return
        if age!=3 or now.hour<8 or now.hour>=12 or not target:
            return
        stats=measure(env,start)
        if not stats:
            return
        if stats['clicks']<30 or stats['orders']<5 or not stable(env,start,now,2000) or live(env)!=2000:
            return save('hold','Недостаточно данных или ставка менялась. Тест остановлен.',before=stats)
        save('changing','Проверяем изменение ставки',target=target,before=stats)
        mode='changing'
    if mode in ('changing','testing','restoring'):
        target=s['target']
        if target not in (1800,2200):
            return
        restore=age>=7
        old,new=(target,2000) if restore else (2000,target)
        if mode=='testing' and not restore:
            return
        current=live(env,restore)
        if current==old:
            if restore:
                if mode!='restoring' and not stable(env,start+4*DAY,now,target):
                    # Gaps alone must not strand the trial bid. Respect manual edits.
                    log=decode(database(env,{'select':'value','key':'eq.'+LOG})[0]['value'])
                    if any(x[0][:10]>=str(start+4*DAY) and x[1]!=x[2] for x in log['log'][key(*PILOT)]):
                        return save('hold','Ставка менялась вручную. Проверь возврат.')
            elif age!=3 or now.hour>=12 or os.getenv('POSITION_048_APPROVAL')!=f'{start}:{target}':
                return save('hold','Окно запуска закрыто')
            save('restoring' if restore else 'changing','Проверяем ставку WB',attempt=now.isoformat())
            if live(env,restore)!=old:
                return save('hold','Внешнее изменение ставки. Проверь вручную.')
            call(env,'POST','/api/advert/v1/normquery/bids',json={'bids':[dict(advertId=AD,
                 nmId=NM,normQuery=WORD,bidMinorUnits=new*100)]})
            current=live(env,restore)
            if current==old:
                return
        if current!=new:
            return save('hold','Ставка изменилась вне теста. Проверь вручную.')
        if restore:
            return save('returned','Ставка 2 000 ₽ восстановлена. Ждём статистику.',returned=now.isoformat())
        return save('testing',f'Тест {target} ₽ · возврат {start+7*DAY}',changed=now.isoformat())
    if mode=='returned' and now.hour>=8:
        after=measure(env,start+4*DAY)
        if after:
            save('done','Ставка восстановлена. Сравнение предварительное, заказы могут дополниться.',after=after)


def register(env):
    env['scheduler'].add_job(lambda:tick(env),'interval',minutes=10,id='position_048',
                             max_instances=1,coalesce=True)

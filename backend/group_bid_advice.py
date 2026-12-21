"""Read-only search bidder. No changes to WB."""
from collections import Counter, defaultdict
from datetime import date, timedelta
import base64
import json
import time
import zlib

from ad_quality import held


def live_bids(api):
    def read(path, query=None, body=None):
        opts = dict(headers=api['wb_headers'](), timeout=20)
        url = api['WB_PROMOTION_URL']+path
        if body is None:
            resp = api['httpx'].get(url, params=query, **opts)
        else:
            resp = api['httpx'].post(url, json=body, **opts)
        resp.raise_for_status()
        return resp.json()

    ids = sorted({item['advertId'] for group in read('/adv/v1/promotion/count')['adverts']
                  if group['status']==9 for item in group.get('advert_list') or []})
    pairs = set()
    for i in range(0,len(ids),50):
        if i:
            time.sleep(.5)
        for ad in read('/api/advert/v2/adverts',dict(ids=','.join(map(str,ids[i:i+50]))))['adverts']:
            config = ad['settings']
            if (ad['status']==9 and ad['bid_type']=='manual' and config['payment_type']=='cpm'
                    and config['placements'].get('search') and ad.get('currency','RUB')=='RUB'):
                pairs.update((ad['id'],n['nm_id']) for n in ad.get('nm_settings') or [])
    pairs = sorted(pairs)
    bids = []
    for i in range(0,len(pairs),50):
        if i:
            time.sleep(1)
        batch = pairs[i:i+50]
        items = [dict(advert_id=c,nm_id=n) for c,n in batch]
        for bid in read('/adv/v0/normquery/get-bids',body=dict(items=items))['bids'] or []:
            if ((bid['advert_id'],bid['nm_id']) in batch and bid.get('currency','RUB')=='RUB'
                    and (bid.get('bid_kopecks') or 0)>0):
                bids.append(bid)
    return bids


def snapshots(api, end):
    keys = ['ad_keywords_v1:'+str(date.fromisoformat(end)-timedelta(days=i)) for i in range(14)]
    r = api['httpx'].get(api['SUPABASE_URL']+'/rest/v1/settings',headers=api['sb_headers'](),
        params={'select':'key,value','key':'in.('+','.join(keys)+')'},timeout=25)
    r.raise_for_status()
    days = {}
    for item in r.json():
        block = json.loads(zlib.decompress(base64.b64decode(item['value'])))
        if item['key'] == 'ad_keywords_v1:'+block['day'] and block['rows']:
            days[block['day']] = block['rows']
    missing = [key.split(':')[1] for key in keys if key.split(':')[1] not in days]
    if missing:
        raise ValueError('Нет данных по ключам за '+', '.join(missing))
    return days


def normalize(word):
    return ' '.join(word.lower().split())


def evaluate(sales, daily, bids, history=None):
    from bid_history import history_for, key as bid_key
    stats = defaultdict(lambda: defaultdict(Counter))
    membership = {int(n):g for g,ids in sales['groups'].items() for n in ids}
    totals = defaultdict(Counter)
    for day,rows in daily.items():
        prev = day < sales['start']
        for cid,nm,word,pos,views,clicks,carts,orders,spend in rows:
            key = cid,nm,normalize(word),prev
            stats[key[:3]][day].update(views=views,clicks=clicks,orders=orders,spend=spend)
            totals[key].update(views=views,clicks=clicks,orders=orders,carts=carts,spend=spend,
                               weighted=(pos or 0)*views,weight=views if pos else 0)
    by_query = defaultdict(list)
    unique = {(b['advert_id'],b['nm_id'],normalize(b['norm_query'])):b['bid_kopecks']/100 for b in bids}
    frequency = Counter((nm,word) for _,nm,word in unique)
    for (cid,nm,word),bid in unique.items():
        if nm not in membership:
            continue
        cur = totals[cid,nm,word,False]
        old = totals[cid,nm,word,True]
        sku = sales['articles'][str(nm)]
        sale = sales['rows'].get(str(nm),{})
        orders = sale.get('orders')
        stock = sale.get('stock')
        days = stock*7//orders if orders and stock is not None else None
        cost = round(cur['spend'],2)
        cpo = round(cost/cur['orders'],2) if cur['orders'] else None
        reason = ''
        if held(cid,nm) or sku.startswith(('046_LK11_Promax_black','056_')) or nm==2563190755:
            reason = 'Исключён из тестов'
        elif frequency[nm,word]>1:
            reason = 'Несколько активных ставок'
        elif days is None or days<7:
            reason = 'Запас меньше недели или неизвестен'
        elif cur['orders']>orders:
            reason = 'Проверить атрибуцию'
        elif cur['clicks']<30 or cost<=0 or not cur['views']:
            reason = 'Мало данных'
        elif old['views'] and cur['views']<=.75*old['views']:
            reason = 'Показы упали на 25% или больше'
        info = history_for(history,bid_key(cid,nm,word),sales['end'],stats[cid,nm,word]) if history is not None else {}
        reason = reason or info.get('hold','')
        by_query[membership[nm],word].append(dict(cid=cid,nm=nm,sku=sku,bid=bid,
            views=cur['views'],clicks=cur['clicks'],carts=cur['carts'],spend=cost,orders=cur['orders'],
            cpo=cpo,position=round(cur['weighted']/cur['weight'],1) if cur['weight'] else None,
            cpc=round(cost/cur['clicks'],2) if cur['clicks'] else None,
            previous_spend=round(old['spend'],2),previous_orders=old['orders'],previous_views=old['views'],
            stock=stock,days=days,all_orders=orders,reason=reason,history=info))
    out = []
    for (group,word),items in by_query.items():
        items.sort(key=lambda t:(t['cpo'] or float('inf'),-t['orders'],-t['spend']))
        eligible = [t for t in items if not t['reason']]
        leaders = [t for t in eligible if t['orders']>=5][:2]
        action = None
        if leaders:
            best = leaders[0]
            # Require both periods to support reducing spend. Only one test per query.
            expensive = []
            for t in eligible:
                if t is best or t['clicks']<50 or t['spend']<max(1500,2*best['cpo']):
                    continue
                if t['cpo'] and t['cpo']<1.5*best['cpo']:
                    continue
                if not best['previous_orders'] or not best['previous_spend']:
                    continue
                prior = best['previous_spend']/best['previous_orders']
                if t['previous_spend']<max(best['cpo'],1.25*prior*max(1,t['previous_orders'])):
                    t['reason'] = 'Неделей ранее разрыв не подтвердился'
                    continue
                comp = t['history'].get('comparison')
                if comp and t['history']['full_days']<7:
                    before,after = comp['before'],comp['after']
                    if after['orders'] and (not before['orders'] or after['cpo']<=before['cpo']
                                             or after['cpo']<1.5*best['cpo']):
                        t['reason'] = 'После изменения цена заказа улучшилась или близка к лидеру'
                        continue
                if t['bid']>=200:
                    expensive.append(t)
            if expensive:
                target = max(expensive,key=lambda t:t['spend'])
                action = dict(kind='down',cid=target['cid'],nm=target['nm'],bid=target['bid'],
                              proposed=round(target['bid']*.9),peer=best['sku'],
                              reason='Дорогой заказ или нет заказов. Расход прошлой недели подтверждает риск.')
            elif (len(eligible)>1 and not any(t['reason'] for t in eligible)
                  and any(t is not best and t['previous_orders']>=3 and
                          t['previous_spend']*best['previous_orders']>=best['previous_spend']*t['previous_orders']
                          for t in eligible)
                  and not any(t['previous_orders'] and t['previous_spend']*best['previous_orders']<
                              best['previous_spend']*t['previous_orders'] for t in eligible)
                  and best['history'].get('full_days',7)>=7
                  and best['days']>=14 and best['orders']>=8
                  and best['previous_orders']>=5 and best['position'] and best['position']>30
                  and best['cpo']<=best['previous_spend']/best['previous_orders']
                  and best['views']<=best['previous_views'] and best['bid']>=100):
                action = dict(kind='up',cid=best['cid'],nm=best['nm'],bid=best['bid'],
                              proposed=round(best['bid']*1.05),peer=None,
                              reason='Лучшая цена заказа, запас от 14 дней, позиция дальше 30-й. Показы не растут.')
        for t in items:
            t['leader']=t in leaders and not t['reason'] and not (action and action['kind']=='down' and action['nm']==t['nm'])
        out.append(dict(group=group,query=word,items=items,action=action,
                        spend=round(sum(t['spend'] for t in items),2)))
    return sorted(out,key=lambda r:(not bool(r['action']),-r['spend']))

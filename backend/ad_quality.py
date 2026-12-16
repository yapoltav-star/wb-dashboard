"""Conservative bid review. Monetary values in reports are RUB, bids in kopecks."""
from datetime import timedelta

HOLD_NM = 1305432644
HOLD_AD = 38892880
REC_MIN_CPC = 10
MIN_PRODUCT_DRR = 10
COOLDOWN = 48*3600


def held(cid,nm):
    return cid==HOLD_AD or nm==HOLD_NM


def observe_bids(history,ads,now):
    for ad in ads:
        for item in ad.get('nm_settings') or []:
            for z,value in (item.get('bids_kopecks') or {}).items():
                key=f"{ad['id']}:{item['nm_id']}:{z}"
                old=history.get(key,{})
                if old.get('value')!=value:
                    history[key]=dict(value=value,observed=now,
                                      changed=now if old else None)
    return history


def assess(rows,zone,stock,cid,nm):
    part=[r for r in rows if zone=='combined' or r['placement'].rstrip('s')==zone.rstrip('s')]
    clicks=sum(r.get('clicks') or 0 for r in part)
    cost=sum(r.get('sum') or 0 for r in part)
    cpc=cost/clicks if clicks else None
    days=stock['dates']
    views=[sum(r.get('views') or 0 for r in part if r['date'][:10]==day) for day in days]
    prev,cur=stock.get('orders_yesterday'),stock.get('orders_today')
    drr=stock.get('total_drr')
    cover=stock.get('cover')
    reason=[]
    if held(cid,nm):
        reason.append('Запрет на снижение')
    if clicks<30 or cpc is None:
        reason.append('Менее 30 кликов')
    elif zone=='recommendations' and cpc<REC_MIN_CPC:
        reason.append('Недорогой клик на полке')
    if min(views)<=0 or views[-1]<=.75*views[-2] or views[-1]<=.75*views[0]:
        reason.append('Показы упали ≥25% или есть пропуски')
    if not stock.get('aligned') or cur is None or prev is None:
        reason.append('Нет сопоставимых заказов')
    elif cur>prev:
        reason.append('Общие заказы растут')
    if drr is None or drr<=MIN_PRODUCT_DRR:
        reason.append('Низкий или неизвестный общий ДРР')
    if cover is None or cover<7 or stock.get('wh_emptied') or not stock.get('wh_live'):
        reason.append('Проверить остатки и доставку')
    if zone in stock.get('recent',[]):
        reason.append('Ставка менялась за 48 ч')
    return dict(cpc=round(cpc,2) if cpc is not None else None,clicks=clicks,views=views,
                product_drr=round(drr,2) if drr is not None else None,
                cover=round(cover,1) if cover is not None else None,blocked=reason)


def enrich(stock,report,funnel,last,pace,history,ads,now):
    spend={}
    for row in report['rows']:
        nm=row['nmId']
        spend[nm]=spend.get(nm,0)+(row.get('sum') or 0)
    dates=[str(last-timedelta(days=i)) for i in [2,1,0]]
    aligned=bool(pace.get('compare_as_of')) and pace['compare_as_of'][-5:-3]==pace['time_cutoff'][:2]
    enriched={}
    for ad,_,_ in ads:
        cid=ad['id']
        for item in ad.get('nm_settings') or []:
            nm=item['nm_id']
            f=funnel.get(nm,{})
            sales=f.get('orders_sum') or 0
            orders=f.get('orders') or 0
            data=dict(stock.get(nm) or {})
            recent=[]
            for z in item.get('bids_kopecks') or {}:
                change=history.get(f'{cid}:{nm}:{z}',{}).get('changed')
                if change and now-change<COOLDOWN:
                    recent.append(z)
            data.update(dates=dates,aligned=aligned,recent=recent,
                        total_drr=100*spend[nm]/sales if sales and nm in spend else None,
                        cover=6*(data.get('stock') or 0)/orders if orders else None)
            enriched[cid]=data
    return enriched

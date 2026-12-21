"""Whitelisted operational WB projections. No generic database or dashboard passthrough."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import re
from fastapi import HTTPException
from ad_zones import decode

MSK=timezone(timedelta(hours=3))
STR={'type':'string','maxLength':120}
NUM={'type':'integer','minimum':0}
DATE={'type':'string','format':'date'}
BASE=dict(sku=STR,offset=NUM)
WINDOW=dict(**BASE,start=DATE,end=DATE)
OPS={
 'wb_funnel':('Общая воронка WB за выбранные даты, включая корзины, конверсии, все заказы. По умолчанию вчера. До 31 дня.',WINDOW),
 'wb_hourly':('Почасовые срезы за 8 дней по Москве. Накопительные значения с полуночи. Сверяй время, не суммируй часы.',dict(**BASE,day=DATE,hour=dict(type='integer',minimum=0,maximum=23))),
 'ad_placements':('Реклама WB по поиску и рекомендациям. Полные дни, по умолчанию последние 6. Отдельно прямые и ассоциированные заказы.',dict(**WINDOW,daily={'type':'boolean'},campaign={'type':'integer'})),
 'wb_keywords':('Поисковые кластеры WB, позиции, CTR, заказы и корзины за 1–14 полных дней.',dict(**WINDOW,query=STR)),
 'competitor_shelves':('Наличие и позиция наших товаров на полках конкурентов. Последний замер за день или указанный час МСК. Ошибки отдельно.',dict(**BASE,day=DATE,hour=dict(type='integer',minimum=0,maximum=23),competitor=STR)),
 'stock_supply':('Складские срезы WB по дням, FBS отдельно. Текущие поставки в плане, в пути и на воротах отдельно.',dict(**BASE,day=DATE)),
 'wb_groups':('Составы склеек, рейтинг WB, прежний рейтинг и оценки карточек.',BASE),
 'wb_reviews':('Свежие оценки 1–3 звезды по артикулу, даты и наличие ответа без текста покупателей.',dict(**BASE,days={'type':'integer'})),
 'wb_prices':('История публичной цены покупателя и СПП по артикулу. По умолчанию 7 дней.',dict(**BASE,days={'type':'integer'})),
 'wb_promos':('Календарь акций WB, сроки и участие.',dict(offset=NUM)),
 'ad_monitor':('Статус и сигналы кампаний WB, последние наблюдения ставок по зонам. Фильтр по названию или ID.',dict(query=STR,offset=NUM)),
}


def norm(v):
    return ''.join(c for c in str(v).casefold().replace('gray','grey') if c.isalnum())


def matches(article,sku):
    # Both "048 Black" and full seller code "048_PVS_black_O".
    if not sku:
        return True
    words=re.findall(r'[^\W_]+',str(sku))
    return bool(words) and all(norm(w) in norm(article) for w in words)


def project(row,keys):
    return {f:row.get(f) for f in keys.split()}


def ratio(a,b,m=100):
    return round(a*m/b,2) if a is not None and b else None


def when(ts):
    return datetime.fromtimestamp(ts,MSK).isoformat(timespec='seconds') if ts else None


def window(args,today,default=1,limit=31):
    end=date.fromisoformat(args['end']) if 'end' in args else today-timedelta(days=1)
    start=date.fromisoformat(args['start']) if 'start' in args else end-timedelta(days=default-1)
    if start>end or (end-start).days>=limit or end>today or (today-start).days>365:
        raise HTTPException(400,'Проверь даты и длину периода')
    return start.isoformat(),end.isoformat()


def placements(report,sku,start,end,args,articles):
    buckets=defaultdict(Counter)
    for r in report['rows']:
        day=r['date'][:10]
        article=r.get('vendor') or articles.get(str(r['nmId'])) or str(r['nmId'])
        if not start<=day<=end or not matches(article,sku) or args.get('campaign',r['advertId'])!=r['advertId']:
            continue
        if r.get('currency') not in ('RUB',None):
            raise HTTPException(409,'Другая валюта отчёта')
        k=article,r['nmId'],r['advertId'],r['placement'],day if args.get('daily') else None
        b=buckets[k]
        if r['conversionType']=='direct':
            for field in ('views','clicks','sum','atbs','orders','sumPrice'):
                b[field]+=r.get(field) or 0
            b['direct_rows']+=1
        else:
            b['other_orders']+=r.get('orders') or 0
            b[r['conversionType']+'_orders']+=r.get('orders') or 0
    rows=[]
    for (article,nm,cid,zone,day),b in buckets.items():
        row=dict(sku=article,nm=nm,campaign=cid,zone=zone,day=day,other_orders=b['other_orders'],
                 associated_orders=b['associated_orders'],multicard_orders=b['multicard_orders'])
        if b['direct_rows']:
            row.update(views=b['views'],clicks=b['clicks'],carts=b['atbs'],direct_orders=b['orders'],
                       ctr=ratio(b['clicks'],b['views']),spend=round(b['sum'],2),
                       cpc=ratio(b['sum'],b['clicks'],1),direct_cpo=ratio(b['sum'],b['orders'],1),
                       direct_drr=ratio(b['sum'],b['sumPrice']))
        rows.append(row)
    return sorted(rows,key=lambda x:-(x.get('views') or 0))


def run(api,name,args):
    _,props=OPS[name]
    for field,v in args.items():
        spec=props[field]
        if type(v) is not {'integer':int,'string':str,'boolean':bool}[spec['type']]:
            raise HTTPException(400,'Проверь тип параметра')
        if type(v)==int and not spec.get('minimum',0)<=v<=spec.get('maximum',10**10):
            raise HTTPException(400,'Проверь диапазон')
        if isinstance(v,str) and len(v)>120:
            raise HTTPException(400,'Слишком длинный запрос')
    today=api['_msk_now']().date()
    day=date.fromisoformat(args.get('day',str(today)))
    if not 0<=(today-day).days<=365:
        raise HTTPException(400,'Дата вне периода')
    sku=args.get('sku','').strip()
    if sku and not re.search(r'[^\W_]',sku):
        raise HTTPException(400,'Укажи артикул')
    offset=args.get('offset',0)
    def page(rows,limit=35,**extra):
        batch=rows[offset:offset+limit]
        return dict(**extra,total=len(rows),rows=batch,next_offset=offset+limit if len(rows)>offset+limit else None)
    def read(key):
        d=api['get_setting_json'](key,None)
        if not d:
            raise HTTPException(503,'Нет подтверждённого снимка. Не считать нулём.')
        return d
    if name=='wb_promos':
        d=api['_promo_cal_payload']()
        return page([project(r,'name type start_date end_date status_label in_total not_in_total participation')
                     for r in d['promotions']],updated=d['updated_at'])
    if name=='wb_funnel':
        start,end=window(args,today)
        data=api['_funnel_products_range'](start,end)
        rows=[dict(sku=r['vendor_code'],nm=nm,opens=r['opens'],carts=r['cart'],orders=r['orders'],
                   cart_pct=ratio(r['cart'],r['opens']),order_per_cart_pct=ratio(r['orders'],r['cart']))
              for nm,r in data.items() if matches(r['vendor_code'],sku)]
        return page(sorted(rows,key=lambda r:-r['orders']),start=start,end=end,partial=end==str(today))
    if name=='competitor_shelves':
        hour=args.get('hour',23)
        key='shelf_scan_'+str(day)+'_'
        # Only read saved scans. A failed check is never evidence of absence.
        result=api['httpx'].get(api['SUPABASE_URL']+'/rest/v1/settings',headers=api['sb_headers'](),
            params={'select':'key','key':'like.'+key+'*','order':'key.desc','limit':6},timeout=12)
        result.raise_for_status()
        keys=[x['key'] for x in result.json() if x['key'].startswith(key) and x['key'][-2:].isdigit()
              and int(x['key'][-2:])<=hour]
        if not keys:
            raise HTTPException(404,'Нет замера за заданное время')
        d=read(keys[0])
        comp=args.get('competitor')
        checked=set(map(str,d['checked']))
        rows=[dict(sku=r['article'],competitor=str(r['nm']),position=r['place']) for r in d['places']
              if str(r['nm']) in checked and matches(r['article'],sku) and (not comp or str(r['nm'])==comp)]
        counts=defaultdict(set)
        for r in rows:
            counts[r['sku']].add(r['competitor'])
        return page(rows,checked=len(checked),failed=sorted(set(map(str,d['competitors']))-checked),
                    competitor_checked=comp in checked if comp else None,at=d['completed_at'],
                    distinct_cards={k:len(v) for k,v in counts.items()})
    if name=='ad_monitor':
        d=read('ads_monitor_v1')
        bids=read('ad_bid_observed_v1')
        rows=[]
        for cid,r in d['campaigns'].items():
            if not matches(cid+' '+r.get('name',''),args.get('query','')):
                continue
            samples=r.get('samples') or []
            rows.append(dict(campaign=cid,name=r.get('name'),status=r.get('status'),
                incidents={k:when(v.get('at')) for k,v in r.get('incidents',{}).items()},
                last_sample=when(samples[-1]['at']) if samples else None,
                observed_bids=[dict(nm=k.split(':')[1],zone=k.split(':')[2],rub=v['value']/100,
                                 last_change_seen=when(v.get('changed')),observed=when(v.get('observed')))
                               for k,v in bids.items() if k.startswith(cid+':') and v.get('value')]))
        return page(rows,limit=18,checked_at=d.get('checked_at'))
    articles={str(r['nm_id']):r['article'] for r in read('rating_workspace_wb_cards') if r.get('article')}
    chosen={n:a for n,a in articles.items() if matches(a,sku) or n==sku}
    if name=='wb_hourly':
        snaps=[s for s in read('sales_pace_funnel_snaps') if s['day']==str(day) and
               ('hour' not in args or int(s['hour_key'][-2:])==args['hour'])]
        if not snaps:
            raise HTTPException(404,'Нет почасового среза')
        rows=[]
        for s in reversed(snaps):
            for nm,r in sorted(s['products'].items(),key=lambda x:-(x[1].get('orders') or 0)):
                if nm not in chosen:
                    continue
                rows.append(dict(sku=chosen[nm],nm=nm,at=s['as_of'],**project(r,'opens cart orders views spend'),
                                 cart_pct=ratio(r.get('cart'),r.get('opens')),all_drr=ratio(r.get('spend'),r.get('orders_sum')),
                                 spend_per_all_order=ratio(r.get('spend'),r.get('orders'),1)))
        return page(rows,as_of=[s['as_of'] for s in snaps],cumulative=True)
    if name=='stock_supply':
        s=api['get_stock_warehouse_snap_for_day'](str(day))
        if not s:
            raise HTTPException(404,'Нет складского снимка за день')
        supply=api['get_setting_json']('supply_inbound_v1',{})
        rows=[]
        for nm,article in chosen.items():
            w=s['by_nm'].get(nm,{}).get('w',{})
            inbound=supply.get('items',{}).get(nm)
            rows.append(dict(sku=article,nm=nm,wb_rf=api['_wb_rf_qty_from_wh_by_nm'](nm,s['by_nm']) if w else None,
                regions={k:v for k,v in w.items() if api['_is_wb_rf_warehouse'](k)},
                other_warehouse_rows={k:v for k,v in w.items() if not api['_is_wb_rf_warehouse'](k) and not api['_is_fbs_warehouse_name'](k)},
                fbs={k:v for k,v in w.items() if api['_is_fbs_warehouse_name'](k)},
                inbound_latest=project(inbound,'planned transit gate') if inbound else None))
        return page(rows,limit=15,stock_at=s['as_of'],supply_at=when(supply.get('ts')),
                    supply_needs_review=len(supply.get('review',[])),note='wb_rf — сумма регионов WB РФ. Не прибавлять другие строки и FBS. Поставки на последнюю дату.')
    if name=='wb_groups':
        d=read('rating_monitor_v1')
        data=d['data']
        products={str(x['nm_id']):x for x in data['products']}
        rows=[]
        for g in data['advisor']['groups']:
            if not any(str(n) in chosen for n in g['members']):
                continue
            rows.append(dict(group=g['name'],rating=g['wb'],previous=g.get('prev'),total=g['total'],
                    members=[dict(sku=articles.get(str(n)),nm=n,**project(products.get(str(n),{}),'stars wb_rating')) for n in g['members']]))
        return page(rows,limit=4,at=d['at'])
    if name in ('wb_prices','wb_reviews'):
        days=args.get('days',7)
        if not 1<=days<=30 or not sku or len(chosen)>6:
            raise HTTPException(400,'Уточни артикул и период от 1 до 30 дней')
        rows=[]
        no_history=[]
        no_price=[]
        live=None
        for nm,article in chosen.items():
            if name=='wb_prices':
                data=api['get_price_history'](int(nm),days)
                if not data.get('points'):
                    no_history.append(article)
                    if live is None:
                        live=api['get_spp_prices']()
                    cur=next((x for x in live.get('articles',[]) if str(x.get('nm_id'))==nm),{})
                    if cur.get('client_price') is not None or cur.get('spp') is not None:
                        rows.append(dict(sku=article,nm=nm,current_only=True,updated_utc=live.get('updated_at'),
                                         **project(cur,'client_price spp')))
                    else:
                        no_price.append(article)
                    continue
                rows.extend(dict(sku=article,nm=nm,**project(r,'captured_at client_price spp')) for r in reversed(data['points']))
            else:
                data=api['article_feedbacks'](article,days,3,100)
                rows.extend(dict(sku=article,nm=nm,**project(r,'stars created_date is_answered')) for r in data.get('feedbacks',[]))
            if data.get('error'):
                raise HTTPException(503,'Данные WB временно недоступны')
        if name=='wb_prices':
            return page(rows,days=days,matched=list(chosen.values()),no_history=no_history,
                        unavailable=no_price,syncing=bool(live and live.get('syncing')))
        return page(rows,days=days,matched=list(chosen.values()),limit_per_sku=100)
    if name=='wb_keywords':
        from ad_keywords import aggregate,days
        start,end=window(args,today,6,14)
        dates=days(start,end)
        data={}
        stamps=[]
        for d in dates:
            raw=api['get_setting_raw']('ad_keywords_v1:'+d)
            if raw:
                snap=decode(raw)
                if snap['day']==d:
                    data[d]=snap['rows']
                    stamps.append(snap['updated'])
        rows=aggregate(data,' '.join(args.get('query','').lower().split()),articles)
        return page([dict(sku=r['vendor'],**project(r,'nm query views clicks atbs orders spend position ctr'),
                          cpc=ratio(r['spend'],r['clicks'],1),cpo=ratio(r['spend'],r['orders'],1))
                     for r in rows if matches(r['vendor'],sku)],start=start,end=end,
                     missing=[d for d in dates if d not in data],oldest_refresh=min(stamps,default=None))
    if name=='ad_placements':
        start,end=window(args,today,6,14)
        # Pick the newest available saved report once per day; daily windows overlap.
        r=api['httpx'].get(api['SUPABASE_URL']+'/rest/v1/settings',headers=api['sb_headers'](),
            params={'select':'key,updated_at','key':'like.ad_zones_v1:*','order':'updated_at.desc','limit':500},timeout=15)
        r.raise_for_status()
        from ad_keywords import days
        missing=set(days(start,end))
        by_report=defaultdict(set)
        for rec in r.json():
            match=re.fullmatch(r'ad_zones_v1:(\d{4}-\d\d-\d\d):(\d{4}-\d\d-\d\d)',rec['key'])
            if match:
                selected={d for d in missing if match[1]<=d<=match[2]}
                if selected:
                    by_report[rec['key']].update(selected)
                    missing-=selected
        report={'rows':[]}
        stamps=[]
        for key,selected in by_report.items():
            raw=api['get_setting_raw'](key)
            if not raw:
                missing.update(selected)
                continue
            block=decode(raw)
            stamps.append(block['updated'])
            report['rows'].extend(r for r in block['rows'] if r['date'][:10] in selected)
        rows=placements(report,sku,start,end,args,articles)
        return page(rows,start=start,end=end,missing=sorted(missing),oldest_refresh=min(stamps,default=None),
                    note='Только прямые показы, расходы и заказы. other_orders отдельно по непрямой атрибуции. При пропусках итог неполный.')
    raise HTTPException(400,'Неизвестный отчёт')

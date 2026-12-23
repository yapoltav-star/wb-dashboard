"""Authenticated read-only search efficiency. Never mix CPC or shelf data into search CPM."""
import json
import threading
import time
import sqlite3
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import HTTPException
from ad_zones import decode, MSK
from bid_history import LOG, AUDIT, key
from position_archive import PREFIX

PILOT = (41722042,2219327613,'смарт часы мужские')
TRIAL = 'position_trial_048_v1'
LABELS = ['1–3','4–6','7–10','11–15','16–20','21–30','>30','Без позиции']


def bucket(pos):
    if not pos or pos<=0:
        return 7
    return sum(pos>x for x in (3,6,10,15,20,30))


def summary(rows):
    v,c,b,o,r = (sum(x[i] for x in rows) for i in range(2,7))
    w=sum(x[2] for x in rows if x[1] and x[1]>0)
    def div(a,b):
        return round(a/b,2) if b else None
    d=len({x[0] for x in rows})
    return dict(days=d,views=v,clicks=c,carts=b,orders=o,spend=round(r,2),
                pos=div(sum(x[1]*x[2] for x in rows if x[1] and x[1]>0),w),
                ctr=div(c*100,v),cpc=div(r,c),cpa=div(r,b),cpo=div(r,o),
                cpm=div(1000*r,v),pace=div(o,d))


def breakdown(rows):
    groups=[[] for _ in LABELS]
    for x in rows:
        groups[bucket(x[1])].append(x)
    bins=[dict(label=k,**summary(g)) for k,g in zip(LABELS,groups)]
    eligible=[r for r in bins[:-1] if r['days']>=3 and r['clicks']>=30 and r['orders']>=5]
    best=min(eligible,key=lambda x:x['cpo']) if len(eligible)>1 else None
    return bins,best


def database(env,params):
    r=httpx.get(env['SUPABASE_URL']+'/rest/v1/settings',params=params,
                headers=env['sb_headers'](),timeout=60)
    r.raise_for_status()
    return r.json()


class Index:
    """Disposable SQLite cache. Supabase is authoritative, one source per day/pair."""
    def __init__(self):
        self.db=sqlite3.connect('',check_same_thread=False)
        self.db.executescript("""
        pragma temp_store=FILE;
        create table facts(day text,cid integer,nm integer,word text,pos real,v integer,c integer,b integer,o integer,r real);
        create index dated on facts(day,cid,nm);
        """)
        self.done={}
        self.lock=threading.Lock()
        self.until=0

    def ingest(self,block):
        if 'day' in block:
            day=block['day']
            rows=block['rows']
            self.db.executemany('delete from facts where day=? and cid=? and nm=?',
                               {(day,x[0],x[1]) for x in rows})
            data={day:rows}
        else:
            self.db.execute('delete from facts where day between ? and ?',(block['start'],block['end']))
            data=block['rows']
        self.db.executemany('insert into facts values(?,?,?,?,?,?,?,?,?,?)',
            ((d,a,n,' '.join(w.lower().split()),*rest) for d,rs in data.items() for a,n,w,*rest in rs))

    def refresh(self,env,start):
        if self.until<=time.monotonic():
            keys={}
            while True:
                batch=database(env,{'select':'key,updated_at','or':f'(key.like.{PREFIX}*,key.like.ad_keywords_v1:*)',
                                    'order':'key.asc','limit':500,'offset':len(keys)})
                keys.update((x['key'],x['updated_at']) for x in batch)
                if len(batch)<500:
                    break
            self.keys=keys
            self.until=time.monotonic()+120
        todo=[k for k in self.keys if k[-10:]>=start and self.done.get(k,'')!=self.keys[k]]
        archives=[k for k in todo if k.startswith(PREFIX)]
        daily=[k for k in self.keys if k.startswith('ad_keywords_v1:') and (k in todo or
               any(a[-21:-11]<=k[-10:]<=a[-10:] for a in archives))]
        batches=[[k] for k in archives]+[daily[i:i+10] for i in range(0,len(daily),10)]
        def chunk(ks):
            result=database(env,{'select':'key,value','key':'in.('+','.join(ks)+')'})
            if len(result)!=len(ks):
                raise ValueError('Missing snapshots')
            return result
        if batches:
            with self.db, ThreadPoolExecutor(4) as pool:
                for response in pool.map(chunk,batches):
                    for row in response:
                        self.ingest(decode(row['value']))
            self.done.update((k,self.keys[k]) for ks in batches for k in ks)

    def read(self,env,start,end,ad,nm,q,sku,page,vendors):
        with self.lock:
            self.refresh(env,start)
            criteria='day>=? and day<?'
            args=[start,end]
            if ad and nm:
                return self.db.execute('select day,pos,v,c,b,o,r from facts where '+criteria+
                    ' and cid=? and nm=? and word=? order by day',args+[ad,nm,q]).fetchall()
            dates=[x[0] for x in self.db.execute('select distinct day from facts where '+criteria+' order by day',args)]
            if not dates:
                raise HTTPException(503,'Нет истории WB')
            if sku:
                ids=[n for n, in self.db.execute('select distinct nm from facts where '+criteria,args)
                     if all(s in (str(vendors.get(n) or vendors.get(str(n)) or '')+' '+str(n)).lower() for s in sku.lower().split())]
                criteria+=' and nm in ('+','.join('?' for _ in ids)+')'
                args+=ids
            if q:
                criteria+=' and instr(word,?)>0'
                args.append(q)
            sql="""select cid,nm,word,count(distinct day),sum(v),sum(c),sum(b),sum(o),sum(r),
                     sum(case when pos>0 then pos*v end)/sum(case when pos>0 then v end)
                     from facts where """+criteria+' group by cid,nm,word order by sum(r) desc,sum(v) desc,nm,cid,word'
            rows=[]
            seen=set()
            count=0
            for cid,n,word,d,v,c,b,o,r,p in self.db.execute(sql,args):
                seen.add(n)
                if page*50<=count<(page+1)*50:
                    rows.append(dict(ad=cid,nm=n,query=word,days=d,views=v,clicks=c,carts=b,orders=o,
                        spend=round(r,2),pos=p,ctr=100*c/v if v else None,cpc=r/c if c else None,
                        cpa=r/b if b else None,cpo=r/o if o else None,cpm=1000*r/v if v else None,pace=o/d))
                count+=1
            return dict(start=start or dates[0],end=dates[-1],dates=len(dates),count=count,skus=len(seen),rows=rows)


def register(app,env):
    index=Index()

    @app.get('/api/ads/position-efficiency')
    def report(days:int=14,sku:str='',query:str='',ad:int=0,nm:int=0,page:int=0):
        if days not in (0,7,14,30,60,90) or page<0:
            raise HTTPException(400,'Проверь период')
        today=datetime.now(MSK).date()
        start=str(today-timedelta(days=days)) if days else ''
        vendors={**env['_nm_vendor_cards_map'](),**env['DASHBOARD_VENDOR_BY_NM']}
        vendors.update({int(x['nm_id']):x['vendor_code'] for x in
                        env['WB_PRODUCTS_CACHE'].get('products') or [] if x.get('nm_id') and x.get('vendor_code')})
        vendors.setdefault(PILOT[1],'048_PVS_black_O')
        items=database(env,{'select':'key,value','key':f'in.({LOG},{AUDIT},{TRIAL})'})
        info={x['key']:x['value'] for x in items}
        state=decode(info[LOG]) if LOG in info else {}
        trial=json.loads(info.get(TRIAL,'{}'))
        q=' '.join(query.lower().split())
        data=index.read(env,start,str(today),ad,nm,q,sku,page,vendors)
        if ad and nm:
            if not data:
                raise HTTPException(404,'За период нет данных')
            cid,n,word,hist=ad,nm,q,data
            vendor=str(vendors.get(n) or vendors.get(str(n)) or n)
            k=key(cid,n,word)
            bid=state.get('active',{}).get(k)
            bins,best=breakdown(hist)
            changes=[list(e[:3])+['WB'] for e in json.loads(info.get(AUDIT,'{}')).get(k,[])]
            changes.extend([*e[:3],'пробел' if e[4] else 'опрос'] for e in state.get('log',{}).get(k,[]))
            return dict(bins=bins,best=best,changes=sorted(changes,key=lambda x:x[0],reverse=True),
                daily=[dict(day=x[0],**summary([x])) for x in reversed(hist)],bid=bid,trial=trial,
                pilot=(cid,n,word)==PILOT,sku=vendor,query=word,total=summary(hist))
        for r in data['rows']:
            n=r['nm']
            r.update(sku=str(vendors.get(n) or vendors.get(str(n)) or n),
                     bid=state.get('active',{}).get(key(r['ad'],n,r['query'])))
        return dict(observed=state.get('last'),**data)

"""Owner-only, reply-bound WB recommendations. No HTTP mutation surface."""
import json
import math
import secrets
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import ad_zones
import ad_quality as quality
FUNNEL_CACHE={}
APPROVABLE={}
import night_bids
import telegram_bot as tg
from ads_monitor import notification_owner

KEY = 'ads_advisor_v1'
MSK = night_bids.MSK
LABEL = {'recommendations':'Рекомендации','search':'Поиск','combined':'Единая ставка'}
LOCK = threading.Lock()
ENV = None
HEALTH = {'state':'Ожидаем данные WB'}
LATEST = None
TAG = 'WB · Решение №'


def owner(e):
    r=httpx.get(e['CRM_API_URL']+'/api/board',headers=e['_crm_headers'](),timeout=15)
    r.raise_for_status()
    uid=int(notification_owner(r.json()['employees'])['telegram_id'])
    if uid<=0 or uid not in tg._allowed_ids():
        raise ValueError('Владелец CRM не подключён к боту Dashboard')
    return uid


def load(e):
    r=httpx.get(e['SUPABASE_URL']+'/rest/v1/settings',params={'key':'eq.'+KEY,'select':'value'},
                headers=e['sb_headers'](),timeout=15)
    r.raise_for_status()
    a=r.json()
    return json.loads(a[0]['value']) if a else {}


def save(e,s):
    if not e['save_setting_value'](KEY,s):
        raise RuntimeError('Supabase')


def reserve(e,p):
    # Unique key in settings. Never replay a mutation with an ambiguous result.
    key=f"ad_once:{p['cid']}:{p['day']}"
    r=httpx.post(e['SUPABASE_URL']+'/rest/v1/settings',
        headers={**e['sb_headers'](),'Prefer':'return=minimal'},
        json={'key':key,'value':str(p['mid']),'updated_at':datetime.now(timezone.utc).isoformat()},timeout=12)
    return r.status_code==201


def rate(samples):
    if len(samples)<6 or samples[-1]['at']-samples[0]['at']<1400:
        return 0
    return (samples[-1]['spend']-samples[0]['spend'])*3600/(samples[-1]['at']-samples[0]['at'])


def totals(rows):
    return [sum(r.get(k) or 0 for r in rows) for k in ('sum','sumPrice','orders','views')]


def candidate(ad,rows,stock,bal,samples,checks=None):
    """Use placement data for manual bids, combined economics for unified campaigns."""
    cid=ad['id']
    cfg=ad['settings']
    ns=ad.get('nm_settings') or []
    if len(ns)!=1 or ad.get('currency','RUB')!='RUB':
        return None,'Проверить состав кампании вручную'
    nm=ns[0]['nm_id']
    if any(r['nmId']!=nm and r.get('views') for r in rows):
        return None,'Менялся состав товаров'
    spend,rev,orders,views=totals(rows)
    if spend<1500 or views<1500:
        return None,'Мало данных'
    base=dict(cid=cid,nm=nm,sku=stock.get('vendor_code') or str(nm),name=cfg['name'],
              pay=cfg['payment_type'],stock=stock.get('stock'),days=stock.get('days_left'),
              today=stock.get('orders_today'),yesterday=stock.get('orders_yesterday'))
    manual=ad.get('bid_type')=='manual'
    zones=['recommendations','search'] if manual else ['combined']
    options=[]
    for z in zones:
        if manual and not cfg.get('placements',{}).get(z):
            continue
        part=rows if not manual else [r for r in rows if r['placement'].rstrip('s')==z.rstrip('s')]
        cost,sales,count,shows=totals(part)
        if checks is not None:
            checks[z]=quality.assess(rows,z,stock,cid,nm)
            if checks[z]['blocked']:
                continue
        old=(ns[0].get('bids_kopecks') or {}).get(z,0)
        if not old or cost<1500 or shows<1500 or sales and cost/sales<0.15:
            continue
        if len({r['date'] for r in part if r.get('sum')})<2:
            continue
        if not sales and count:
            continue
        if cfg['payment_type']=='cpm' and old/100<0.87*cost*1000/shows:
            continue
        if cfg['payment_type']=='cpc' and sum(r.get('clicks',0) or 0 for r in part)<30:
            continue
        options.append(dict(base,kind='bid',zone=z,old=old,cost=cost,orders=count,
                            drr=round(cost*100/sales,1) if sales else None))
    if options:
        best=max(options,key=lambda o:o['cost'])
        if checks is not None:
            best['metrics']=checks[best['zone']]
        return best,'Высокий ДРР или нет заказов'
    speed=rate(samples)
    if (rev and spend/rev<=0.10 and orders>=5 and bal is not None and bal>0
            and speed>=100 and bal/speed<2 and (base['days'] or 0)>=7
            and (base['stock'] or 0)>0 and stock.get('wh_live') and not stock.get('wh_emptied')
            and (base['today'] or 0)>=max(1,(base['yesterday'] or 0)*.8)):
        amount=math.ceil(spend/6*.15/100)*100
        if amount>=1000:
            return dict(base,kind='budget',balance=bal,speed=round(speed),amount=amount,
                        cost=spend,orders=orders,drr=round(spend*100/rev,1)),'Бюджет менее чем на два часа'
    return None,'Без действия'


def minimum(e,p):
    typ=p['zone'].replace('recommendations','recommendation')
    result=night_bids.call(e,'POST','/api/advert/v1/bids/min',json={
        'advert_id':p['cid'],'nm_ids':[p['nm']],'payment_type':p['pay'],'placement_types':[typ]})
    return int(next(b['value'] for b in result['bids'][0]['bids'] if b['type']==typ))


def message(p):
    cost=p['cost']
    cpo=f"{cost/p['orders']:.0f} ₽" if p['orders'] else '—'
    drr=f"{p['drr']}%" if p['drr'] is not None else 'нет заказов'
    if p['kind']=='bid':
        action=f"{LABEL[p['zone']]} · {p['pay'].upper()} {p['old']/100:g} → {p['new']/100:g} ₽"
        accept='Да, делай вот так'
    else:
        action=(f"Остаток {p['balance']:.0f} ₽ · темп {p['speed']} ₽/ч.\n"
                f"Разово пополнить кампанию WB на {p['amount']} ₽ с баланса WB. "
                "Без изменения автопополнения. Подтверди только в пределах суммы ежедневного пополнения.")
        accept=f"Пополнить {p['amount']}"
    if p.get('metrics'):
        m=p['metrics']
        action+=(f"\nФакт CPC {m['cpc']} ₽ · {m['clicks']} кликов · минимум WB {p['floor']/100:g} ₽"
                 f"\nПоказы за 3 дня {' → '.join(map(str,m['views']))}"
                 f"\nДРР от всех заказов {m['product_drr']}% · запас {m['cover']} дн.")
    instruction=(f"До {p['until']} МСК · без подтверждения ничего не изменится."
        if p.get('button_id') else f"До {p['until']} МСК ответь на это сообщение «{accept}» или «Нет». Без ответа ничего не изменится.")
    return (f"{TAG}{p['cid']} · {p['sku']}\n{action}\n"
            f"{p['period']} · расход {cost:.0f} ₽ · рекламных заказов {p['orders']} · "
            f"заказ {cpo} · ДРР {drr}\n"
            f"Все заказы сегодня / вчера к {p['cut']}: {p['today']} / {p['yesterday']}. "
            f"Остаток WB {p['stock']} шт.\n"
            f"{instruction}")


def send(uid,text):
    return tg._tg('sendMessage',{'chat_id':uid,'text':text,'disable_web_page_preview':True})['result']['message_id']


def keyboard(p):
    return {'inline_keyboard':[[{'text':label,'callback_data':f"adv:{p['button_id']}:{value}"}
                                 for label,value in [('Да','yes'),('Нет','no')]]]}


def edit(p, pending):
    text=message(p)
    if not pending:
        text=text.rsplit(chr(10),1)[0]+chr(10)+chr(10)+p['status']
    res=tg._tg('editMessageText',dict(chat_id=p['uid'],message_id=p['mid'],text=text,
        reply_markup=keyboard(p) if pending else {'inline_keyboard':[]}))
    return bool(res.get('ok'))


def maintain():
    if not LOCK.acquire(False):
        return
    try:
        s=load(ENV)
        dirty=False
        uid=None
        for p in s.values():
            if p['status']=='Ожидает ответа' and p['kind']=='bid' and quality.held(p['cid'],p['nm']):
                p['status']='Отозвано. Ставку оставляем без изменений.'
                dirty=True
            if p['status']=='Ожидает ответа' and p['expires']<=time.time():
                p['status']='Срок истёк. Без изменений.'
                dirty=True
            pending=p['status']=='Ожидает ответа'
            if not pending and not p.get('button_id'):
                continue
            if (pending and p.get('buttons_live')) or (not pending and p.get('closed')):
                continue
            if uid is None:
                uid=owner(ENV)
            if uid!=p['uid']:
                continue
            if pending:
                p['button_id']=secrets.token_hex(10)
                save(ENV,s)
            try:
                if edit(p,pending):
                    p['buttons_live' if pending else 'closed']=True
                    dirty=True
            except Exception:
                ENV['logger'].warning('Advisor: Telegram edit failed for %s',p['cid'])
        if dirty:
            save(ENV,s)
        HEALTH['buttons_live']=sum(bool(p.get('buttons_live')) and p['status']=='Ожидает ответа' for p in s.values())
        HEALTH['messages']=[[p['sku'],p['cid'],p['status'],p['until']] for p in s.values()
                            if p['day']==str(datetime.now(MSK).date())]
    finally:
        LOCK.release()


def callback(query, allowed):
    ref=query.get('message') or {}
    chat=ref.get('chat') or {}
    uid=query.get('from',{}).get('id')
    match=re.fullmatch(r'adv:([a-f0-9]{20}):(yes|no)',query.get('data') or '')
    valid=match and uid in allowed and chat.get('id')==uid and chat.get('type')=='private'
    try:
        tg._tg('answerCallbackQuery',dict(callback_query_id=query['id'],
               text='Проверяю решение…' if valid else 'Недоступно'),timeout=4)
    except Exception:
        pass
    if valid:
        handle({'chat':chat,'from':query['from'],'reply_to_message':ref},match.groups())


def observe(e,ads,campaigns,state):
    global LATEST
    LATEST=(time.time(),[(a,campaigns[a['id']].get('budget'),
        state['campaigns'][str(a['id'])]['samples']) for a in ads if a.get('status')==9])


def cycle():
    try:
        if LATEST and time.time()-LATEST[0]<600:
            process(ENV,*LATEST)
    except Exception as ex:
        HEALTH.update(state=str(ex) if str(ex).startswith('Владелец CRM') else 'Ошибка проверки',error=type(ex).__name__)
        ENV['logger'].warning('Advisor: %s',type(ex).__name__)


def process(e,stamp,ads):
    now=datetime.now(MSK)
    day=now.date()
    HEALTH.update(active=len(ads),checked=now.strftime('%d.%m %H:%M'),state='Сверяем отчёты')
    pace=e['SALES_PACE_CACHE'].get('by_period',{}).get('day') or {}
    if pace.get('date_cur')!=str(day) or not pace.get('funnel_ready') or (now-datetime.strptime(
            pace['as_of'],'%d.%m.%Y %H:%M').replace(tzinfo=MSK)).total_seconds()>2400:
        HEALTH.update(state='Ожидаем свежую воронку')
        return
    a,b=day-timedelta(days=6),day-timedelta(days=1)
    raw=e['get_setting_raw'](ad_zones.period(str(a),str(b)))
    if not raw:
        HEALTH.update(state='Ожидаем отчёт WB по зонам')
        return
    group={}
    report=ad_zones.decode(raw)
    for row in report['rows']:
        group.setdefault(row['advertId'],[]).append(row)
    stock={x['nm_id']:x for x in pace['articles']}
    if not tg.bot_status()['polling']:
        HEALTH.update(state='Telegram не подключён')
        return
    uid=owner(e)
    ignored=e['get_setting_json']('ads_monitor_config',{}).get('ignored_ids',[])
    history=e['get_setting_json']('ad_bid_observed_v1',{})
    original=dict(history)
    quality.observe_bids(history,[ad for ad,_,_ in ads],stamp)
    if original!=history and not e['save_setting_value']('ad_bid_observed_v1',history):
        raise RuntimeError('Не записана история ставок')
    if FUNNEL_CACHE.get('end')!=b or time.time()-FUNNEL_CACHE.get('at',0)>3600:
        f=e['_funnel_products_range'](str(a),str(b))
        if not f:
            raise RuntimeError('Нет данных воронки за шесть дней')
        FUNNEL_CACHE.update(end=b,at=time.time(),rows=f)
    items=quality.enrich(stock,report,FUNNEL_CACHE['rows'],b,pace,history,ads,stamp)
    offers=[]
    metrics={}
    APPROVABLE.clear()
    results=[]
    for ad,bal,samples in ads:
        cid=ad['id']
        nm=(ad.get('nm_settings') or [{}])[0].get('nm_id')
        item=items.get(cid,{})
        checks={}
        p,reason=candidate(ad,group.get(cid,[]),item,bal,samples,checks)
        metrics[str(cid)]=checks
        if not p and checks:
            reason=' · '.join(dict.fromkeys(x for c in checks.values() for x in c['blocked'])) or reason
        if p and p['kind']=='bid':
            try:
                floor=minimum(e,p)
                p['floor']=floor
                p['new']=max(floor,math.ceil(p['old']*.90))
                if floor<=0 or p['old']<=floor*1.2:
                    p,reason=None,'Ставка близка к минимуму WB'
            except Exception:
                p,reason=None,'Нет актуального минимума WB'
        if cid in ignored or not item or item.get('stock') is None or not item.get('stock'):
            p,reason=None,'Исключена или нет доступного остатка'
        if cid==night_bids.AD and now.hour<7:
            p,reason=None,'Ночное правило'
        if p and p['kind']=='bid' and cid in {42553099,42553122,42602721,40691343,40035481} and str(day)<'2026-12-18':
            p,reason=None,'Ждём результата снижения 16 декабря'
        if p and p['kind']=='bid':
            APPROVABLE[(cid,nm,p['zone'],p['old'])]=time.time()
        results.append([item.get('vendor_code') or ad['settings']['name'],cid,reason])
        if p:
            offers.append(p)
    HEALTH.clear()
    HEALTH.update(state='Контроль включён',checked=now.strftime('%d.%m %H:%M'),
                  active=len(ads),results=results,eligible=len(offers),metrics=metrics)
    if not 8<=now.hour<22 or not LOCK.acquire(False):
        return
    try:
        s=load(e)
        s={k:v for k,v in s.items() if stamp-v['at']<8*86400}
        sent=0
        recent=sum(1 for x in s.values() if time.time()-x["at"]<3600)
        for p in sorted(offers,key=lambda x:(x['kind']=='budget',x['cost']),reverse=True):
            if recent+sent>=3 and p["kind"]=="bid":
                break
            cid=p["cid"]
            if any(x['cid']==cid and time.time()-x['at']<86400 for x in s.values()):
                continue
            t=datetime.now(MSK)
            deadline=min(t+timedelta(minutes=30 if p['kind']=='budget' else 120),
                         t.replace(hour=23,minute=59,second=0))
            p.update(at=t.timestamp(),day=str(day),expires=deadline.timestamp(),until=deadline.strftime('%H:%M'),
                     period=f"{a:%d.%m}–{b:%d.%m}",cut=pace['time_cutoff'],status='Ожидает ответа')
            p['button_id']=secrets.token_hex(10)
            reply=tg._tg('sendMessage',dict(chat_id=uid,text=message(p),reply_markup=keyboard(p)))
            mid=reply['result']['message_id']
            p['buttons_live']=True
            p.update(mid=mid,uid=uid)
            s[str(mid)]=p
            save(e,s)
            sent+=1
            if sent>=3:
                break
        HEALTH['messages']=[[v['sku'],v['cid'],v['status'],v['until']] for v in s.values() if v['day']==str(day)]
    finally:
        LOCK.release()


def execute(e,p):
    cid=p['cid']
    if p['kind']=='bid' and (quality.held(cid,p['nm']) or
        time.time()-APPROVABLE.get((cid,p['nm'],p['zone'],p['old']),0)>600):
        return 'Отмена. Снижение не подтверждено актуальной проверкой.'
    r=night_bids.call(e,'GET','/api/advert/v2/adverts',params={'ids':cid})
    ad=next(a for a in r['adverts'] if a['id']==cid)
    if (ad['status']!=9 or ad['settings']['payment_type']!=p['pay']
        or ad.get('currency','RUB')!='RUB' or [n['nm_id'] for n in ad['nm_settings']]!=[p['nm']]):
        return 'Отмена. Кампания изменилась или остановлена.'
    if cid==night_bids.AD and night_bids.load(e).get('active'):
        return 'Отмена. Работает ночное правило.'
    if p['kind']=='bid':
        z=p['zone']
        if (ad['nm_settings'][0]['bids_kopecks'].get(z)!=p['old']
            or (z!='combined' and not ad['settings']['placements'].get(z))
            or p['new']<minimum(e,p)):
            return 'Отмена. Ставка или минимум WB изменились.'
        path='/api/advert/v1/bids'
        kwargs=dict(json={'bids':[{'advert_id':cid,'nm_bids':[{'nm_id':p['nm'],
                          'placement':z,'bid_kopecks':p['new']}]}]})
        method='PATCH'
    else:
        def balance():
            data=night_bids.call(e,'POST','/api/advert/v2/budget',json={'advertIds':[cid]})
            return float(next(a['total'] for a in data['adverts'] if a['advertId']==cid))
        before=balance()
        if before<=0 or before>p['balance']:
            return 'Отмена. Бюджет уже пополнился или исчерпан.'
        method='POST'
        path='/adv/v1/budget/deposit'
        kwargs=dict(params={'id':cid},json={'sum':p['amount'],'type':1,'return':True})
    if time.time()>=p['expires'] or not reserve(e,p):
        return 'Операция просрочена или уже обрабатывалась.'
    res=httpx.request(method,e['WB_PROMOTION_URL']+path,headers=e['wb_headers'](),timeout=20,**kwargs)
    if not res.is_success:
        return f'WB ответил HTTP {res.status_code}. Проверь кабинет, повтора не будет.'
    if p['kind']=='bid':
        for pause in (1,3):
            time.sleep(pause)
            latest=night_bids.call(e,'GET','/api/advert/v2/adverts',params={'ids':cid})
            if any(n['bids_kopecks'].get(z)==p['new'] for a in latest['adverts'] if a['id']==cid
                   for n in a['nm_settings'] if n['nm_id']==p['nm']):
                return f"WB подтвердил. {LABEL[z]} · {p['new']/100:g} ₽"
    else:
        time.sleep(3)
        after=balance()
        if abs(after-before-p['amount'])<1:
            return f"WB подтвердил пополнение на {p['amount']} ₽. Остаток {after:.2f} ₽."
    return 'WB принял запрос. Результат не подтверждён, проверь кабинет. Повтора не будет.'


def decision(p,text):
    if text in ('нет','пропустить','отмена'):
        return 'skip'
    if p['kind']=='budget':
        return 'apply' if text==f"пополнить {p['amount']}" else None
    return 'apply' if text in ('да','да, делай вот так','да делай вот так','применить') else None


def handle(msg,button=None):
    ref=msg.get('reply_to_message') or {}
    if not str(ref.get('text','')).startswith(TAG):
        return False
    uid=msg['chat']['id']
    if (msg['chat']['type']!='private' or msg.get('from',{}).get('id')!=uid or
        msg.get('forward_origin') or not ref.get('from',{}).get('is_bot') or
        str(ref['from']['id'])!=tg._token().split(':')[0]):
        return True
    try:
        with LOCK:
            e=ENV
            s=load(e)
            p=s.get(str(ref.get('message_id')))
            if not p or p['uid']!=uid or owner(e)!=uid or message(p)!=ref['text']:
                result='Предложение не найдено или устарело.'
            elif button and (not p.get('button_id') or button[0]!=p['button_id']):
                result='Кнопка устарела.'
            elif p['status']!='Ожидает ответа' or p['expires']<=time.time():
                result='Предложение уже обработано или истекло.'
            else:
                cmd=decision(p,msg.get('text','').strip().casefold().rstrip('.!'))
                if button:
                    cmd='apply' if button[1]=='yes' else 'skip'
                if not cmd:
                    result='Нужен точный ответ из сообщения. Ничего не изменено.'
                else:
                    result='Пропущено'
                    if cmd=='apply':
                        p['status']='На проверке'
                        save(e,s)
                        try:
                            result=execute(e,p)
                        except Exception:
                            result='Не удалось подтвердить результат. Проверь WB. Повтора не будет.'
                    p['status']=result
                    save(e,s)
                    if p.get('button_id'):
                        try:
                            if edit(p,False):
                                p['closed']=True
                                save(e,s)
                                return True
                        except Exception:
                            pass
                    result=f"{p['sku']} · №{p['cid']}\n{result}"
    except Exception as ex:
        ENV['logger'].warning('Approval error %s',type(ex).__name__)
        result='Нет подтверждения результата. Проверь кабинет WB перед новыми действиями.'
    send(uid,result)
    return True


def register(app,e):
    global ENV
    ENV=e
    e['scheduler'].add_job(lambda:e['get_sales_pace'](period='day'),'date',
        run_date=datetime.now(MSK)+timedelta(seconds=7),id='warm_advisor_pace')
    e['scheduler'].add_job(maintain,'interval',minutes=1,id='ad_buttons',max_instances=1,
        next_run_time=datetime.now(MSK)+timedelta(seconds=10))
    e['scheduler'].add_job(cycle,'interval',minutes=5,id='ad_advisor',max_instances=1,
        next_run_time=datetime.now(MSK)+timedelta(seconds=150))

    @app.get('/api/ad-advisor')
    def status():
        return HEALTH

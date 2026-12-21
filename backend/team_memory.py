"""Private PVS pilot. Separate credentials from the shared dashboard password."""
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx
from cryptography.fernet import Fernet
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

KEY = 'pvs_team_memory_v1'
COOKIE = '__Host-pvs_team'
ORIGIN = 'https://www.wbdashboard.ru'
NAMES = {'owner':'Ярослав', 'dilya':'Диля'}
KINDS = ('Решение','Правило','Наблюдение','Разработка')
DAY = 86400
HEADERS = {'Cache-Control':'private, no-store', 'Referrer-Policy':'no-referrer',
           'X-Frame-Options':'DENY','X-Content-Type-Options':'nosniff'}


def now():
    return datetime.now(timezone(timedelta(hours=3))).isoformat(timespec='seconds')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def store(api, operation):
    url = api['SUPABASE_URL']+'/rest/v1/settings'
    headers = dict(api['sb_headers'](), Prefer='return=representation')
    cipher = Fernet((os.environ['TEAM_MEMORY_KEY']+'=').encode())
    for _ in range(4):
        r = httpx.get(url, headers=headers, params={'key':'eq.'+KEY,'select':'updated_at,value'},timeout=10)
        r.raise_for_status()
        if not r.json():
            raise HTTPException(503,'Раздел ещё настраивается')
        record = r.json()[0]
        state = json.loads(cipher.decrypt(record['value'].encode()))
        result, write = operation(state)
        if not write:
            return result
        data = cipher.encrypt(json.dumps(state,ensure_ascii=False).encode()).decode()
        r = httpx.patch(url, headers=headers, params={'select':'key','key':'eq.'+KEY,
                        'updated_at':'eq.'+record['updated_at']},timeout=12,
                        json={'value':data,'updated_at':datetime.now(timezone.utc).isoformat()})
        r.raise_for_status()
        if r.json():
            return result
    raise HTTPException(409,'Данные обновились. Повтори действие')


def matches(token, entry):
    return bool(token and entry and entry['until']>time.time() and
                hmac.compare_digest(entry['hash'],digest(token)))


def issue(state, who, field, days):
    token = secrets.token_urlsafe(32)
    state['users'][who][field] = dict(hash=digest(token),until=int(time.time()+DAY*days))
    return token


def log(state, who, action):
    state['audit'].insert(0,dict(at=now(),who=who,action=action))


def identity(state, token, field):
    for who, user in state['users'].items():
        if matches(token,user.get(field)):
            return who
    raise HTTPException(401,'Войди по личному коду')


def visible(state, who, agent=False):
    return [e for e in state['entries'] if e['status']=='published' or
            (not agent and (who=='owner' or e['author']==who) and e['status']=='draft')]


def text(data, field, limit, required=True):
    val = data.get(field,'')
    if not isinstance(val,str) or len(val)>limit or (required and not val.strip()):
        raise HTTPException(400,'Проверь поля записи')
    return val.strip()


def add(state, who, data, agent=False):
    kind = data.get('kind','Наблюдение')
    if kind not in KINDS:
        raise HTTPException(400,'Неизвестный тип')
    publish = who=='owner' and not agent and data.get('publish') is True
    if not publish and sum(e['author']==who and e['status']=='draft' for e in state['entries'])>=50:
        raise HTTPException(409,'Сначала разбери черновики')
    item = dict(id=secrets.token_hex(8),author=who,at=now(),kind=kind,agent=agent,
                title=text(data,'title',120),body=text(data,'body',2400),sku=text(data,'sku',70,False),
                source=text(data,'source',160),status='published' if publish else 'draft')
    state['entries'].insert(0,item)
    log(state,who,('MCP · ' if agent else '')+('Опубликовано' if publish else 'Черновик')+' · '+item['title'])
    return item


def web(state, op, token, data):
    if op=='login':
        code = text(data,'code',100)
        who = identity(state,code,'login')
        if who=='dilya':
            state['users'][who].pop('login')
        log(state,who,'Вход в команду')
        return dict(session=issue(state,who,'session',30)),True
    who = identity(state,token,'session')
    user = state['users'][who]
    owner = who=='owner'
    if op=='list':
        d = state['users']['dilya']
        active = lambda name: d.get(name,{}).get('until',0)>time.time()
        status = 'Подключена' if active('session') or active('agent') else 'Код выдан' if active('login') else 'Нет доступа'
        return dict(who=who,name=NAMES[who],entries=visible(state,who),agent=user.get('agent',{}).get('until'),
                    audit=state['audit'][:100] if owner else [],dilya=status if owner else None),False
    if op=='add':
        return add(state,who,data),True
    if op in ('logout','disconnect'):
        user.pop('session' if op=='logout' else 'agent',None)
        log(state,who,'Выход' if op=='logout' else 'Отключён MCP')
    elif op=='agent':
        log(state,who,'Выпущен ключ MCP на 60 дней')
        return dict(secret=issue(state,who,'agent',60)),True
    elif not owner:
        raise HTTPException(403,'Только владелец')
    elif op=='invite':
        log(state,who,'Выдан одноразовый код для Дили')
        return dict(secret=issue(state,'dilya','login',1)),True
    elif op=='revoke':
        state['users']['dilya']={}
        log(state,who,'Закрыт доступ Дили и её агента')
    elif op in ('approve','archive'):
        entry=next((x for x in state['entries'] if x['id']==data.get('id')),None)
        if not entry or entry['status']=='archived' or (op=='approve' and entry['status']!='draft'):
            raise HTTPException(409,'Проверь статус записи')
        entry.update(status='published' if op=='approve' else 'archived',reviewed=now())
        log(state,who,('Опубликовано' if op=='approve' else 'В архив')+' · '+entry['title'])
    else:
        raise HTTPException(404)
    return dict(ok=True),True


def register_team(app,api,sales,advice):
    from team_tools import rpc

    @app.get('/team')
    def team_page():
        return FileResponse(Path(__file__).with_name('team.html'),headers={**HEADERS,
            'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})

    @app.post('/team/api')
    def team_api(request:Request, data:dict):
        if request.headers.get('origin')!=ORIGIN or request.headers.get('x-pvs')!='team':
            raise HTTPException(403)
        op=data.get('op')
        result=store(api,lambda state:web(state,op,request.cookies.get(COOKIE,''),data))
        session=result.pop('session',None)
        response=JSONResponse(result,headers=HEADERS)
        if session:
            response.set_cookie(COOKIE,session,secure=True,httponly=True,samesite='strict',max_age=30*DAY)
        elif op=='logout':
            response.delete_cookie(COOKIE,secure=True,httponly=True,samesite='strict')
        return response

    @app.post('/team/mcp')
    def team_mcp(request:Request,data:dict):
        if request.headers.get('origin',ORIGIN)!=ORIGIN:
            raise HTTPException(403)
        auth=request.headers.get('authorization','')
        token=auth[7:] if auth.startswith('Bearer ') else ''
        if not token:
            raise HTTPException(401,headers={'WWW-Authenticate':'Bearer'})
        result=rpc(data,lambda fn:store(api,lambda state:fn(state,identity(state,token,'agent'))),sales,advice,api)
        return Response(status_code=202) if result is None else JSONResponse(result,headers=HEADERS)

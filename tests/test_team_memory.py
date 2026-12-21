import os
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from fastapi import FastAPI
from fastapi.testclient import TestClient
import team_memory as m
from site_auth import register_site_auth

class Pilot(unittest.TestCase):
    def setUp(self):
        app=FastAPI()
        register_site_auth(app)
        m.register_team(app,{},lambda days:dict(start='a',end='b',articles={'1':'048 Black'},rows={'1':dict(orders=2,stock=4)}),None)
        self.s=dict(users={'owner':{},'dilya':{}},entries=[],audit=[])
        self.a=TestClient(app,base_url=m.ORIGIN)
        self.b=TestClient(app,base_url=m.ORIGIN)
        for p in (patch.dict(os.environ,SITE_PASSWORD='test'),patch.object(m,'store',lambda api,op:op(self.s)[0])):
            p.start()
            self.addCleanup(p.stop)
        self.api(self.a,'login',code=m.issue(self.s,'owner','login',1))
        self.invite=self.api(self.a,'invite').json()['secret']
        self.api(self.b,'login',code=self.invite)

    def api(self,c,op,**d):
        return c.post('/team/api',json=dict(op=op,**d),headers={'X-PVS':'team','origin':m.ORIGIN})

    def test_isolation(self):
        self.assertEqual(self.api(self.b,'login',code=self.invite).status_code,401)
        self.assertEqual(self.api(self.b,'invite').status_code,403)
        self.assertEqual(self.b.get('/api/group-sales').status_code,401)
        self.b.post('/api/login',json={'password':'test'})
        self.api(self.a,'revoke')
        self.assertEqual(self.api(self.b,'list').status_code,401)
        self.assertEqual(self.a.post('/team/api',json=dict(op='invite')).status_code,403)

    def test_mcp(self):
        token=self.api(self.b,'agent').json()['secret']
        def call(name,**args):
            return self.b.post('/team/mcp',headers={'Authorization':'Bearer '+token},
                json=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=args)))
        self.assertIn('048 Black',call('wb_sales').text)
        self.assertTrue(call('approve').json()['result']['isError'])
        self.assertFalse(call('suggest_note',title='test',body='xyz',source='test').json()['result']['isError'])
        self.assertNotIn('xyz',call('team_memory').text)
        note=self.api(self.a,'list').json()['entries'][0]
        self.assertEqual(self.api(self.b,'approve',id=note['id']).status_code,403)
        self.api(self.a,'approve',id=note['id'])
        self.assertIn('xyz',call('team_memory').text)
        self.api(self.a,'archive',id=note['id'])
        self.assertNotIn('xyz',call('team_memory').text)
        self.api(self.a,'revoke')
        self.assertEqual(call('team_memory').status_code,401)

    def test_summary_lifecycle(self):
        token=self.api(self.a,'agent').json()['secret']
        def save(**fields):
            args=dict(title='Поставка',kind='Решение',sku='048 Black',body='Оставили без изменений',source='WB · 21.12')
            args.update(fields)
            r=self.a.post('/team/mcp',headers={'Authorization':'Bearer '+token},
                json=dict(jsonrpc='2.0',id=4,method='tools/call',params=dict(name='suggest_note',arguments=args)))
            return r.json()['result']
        import json
        for bad in ['Почта team@example.org','Пароль: 12345','+7 (900) 000-00-00','x'*43]:
            self.assertTrue(save(body=bad)['isError'])
        self.assertTrue(save(publish=True)['isError'])
        self.assertFalse(self.s['entries'])
        first=json.loads(save()['content'][0]['text'])
        self.assertEqual(first['status'],'draft')
        self.assertEqual(self.api(self.b,'list').json()['entries'],[])
        self.assertTrue(json.loads(save(title='Другой заголовок')['content'][0]['text'])['duplicate'])
        self.assertEqual(len(self.s['entries']),1)
        self.api(self.a,'archive',id=first['id'])
        self.assertEqual(json.loads(save()['content'][0]['text'])['status'],'archived')
        self.assertFalse(json.loads(save(body='Срок уточнён')['content'][0]['text'])['duplicate'])

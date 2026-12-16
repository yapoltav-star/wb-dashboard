import time
import unittest
from unittest.mock import patch,Mock
import ad_advisor as a

class Advisor(unittest.TestCase):
    def setUp(self):
        self.ad=dict(id=133,status=9,bid_type='manual',settings=dict(name='x',payment_type='cpm',
            placements=dict(recommendations=True)),nm_settings=[dict(nm_id=5,bids_kopecks=dict(recommendations=25000))])
        self.rows=[dict(nmId=5,date=i,placement='recommendation',sum=4000,sumPrice=16000,views=16000,orders=3) for i in range(6)]
        self.stock=dict(vendor_code='test',days_left=20,stock=80,wh_live=3,orders_today=10,orders_yesterday=10)
        self.samples=[dict(at=i*300,spend=i*100) for i in range(8)]

    def suggest(self):
        return a.candidate(self.ad,self.rows,self.stock,300,self.samples)[0]

    def test_expensive(self):
        self.assertEqual(self.suggest()['zone'],'recommendations')
        self.rows=self.rows[:1]
        self.assertIsNone(self.suggest())

    def test_budget(self):
        for r in self.rows:
            r.update(sumPrice=90000,sum=8000,views=32000)
        p=self.suggest()
        self.assertEqual(p['amount'],1200)
        self.assertIsNone(a.decision(p,'да'))
        self.assertIsNone(a.decision(p,'пополнить 1300'))
        self.assertEqual(a.decision(p,'пополнить 1200'),'apply')
        self.stock.update(days_left=3)
        self.assertIsNone(self.suggest())

    def test_reply(self):
        p=dict(self.suggest(),new=22500,period='1',cut='12',until='13',uid=45,mid=12,
               status='Ожидает ответа',expires=time.time()+300)
        msg=dict(chat=dict(id=45,type='private'),text='Да, делай вот так',
                 reply_to_message={'message_id':12,'text':a.message(p),'from':dict(is_bot=True,id=987)})
        msg['from']=dict(id=45)
        with patch.object(a,'load',return_value={'12':p}),patch.object(a,'save'),patch.object(a,'owner',return_value=45),patch.object(a,'send'),patch.object(a.tg,'_token',return_value='987:test'),patch.object(a,'execute',return_value='ok') as execute:
            a.handle(dict(msg,forward_origin=True))
            a.handle(dict(msg,text='Да, но позже'))
            a.handle({**msg,'from':dict(id=46)})
            execute.assert_not_called()
            a.handle(msg)
            a.handle(msg)
            execute.assert_called_once()

    def test_changed_bid(self):
        p=dict(self.suggest(),new=22500)
        self.ad['nm_settings'][0]['bids_kopecks']['recommendations']=23000
        with patch.object(a.night_bids,'call',return_value={'adverts':[self.ad]}),patch.object(a,'reserve') as reserve:
            self.assertIn('Отмена',a.execute({},p))
            reserve.assert_not_called()

    def test_existing_buttons(self):
        for kind,answer in [('bid','yes'),('budget','no'),('budget','yes')]:
            p=dict(self.suggest(),new=22500,period='1',cut='12',until='13',uid=45,mid=12,
                   kind=kind,balance=90,speed=110,amount=1000,day=str(a.datetime.now(a.MSK).date()),
                   status='Ожидает ответа',expires=time.time()+300)
            with patch.object(a,'load',return_value={'12':p}),patch.object(a,'save'),patch.object(a,'owner',return_value=45),patch.object(a,'send'),patch.object(a.tg,'_token',return_value='987:test'),patch.object(a,'execute',return_value='ok') as execute,patch.object(a.tg,'_tg',return_value={'ok':True}) as tg:
                a.maintain()
                keys=tg.call_args.args[1]['reply_markup']['inline_keyboard'][0]
                self.assertEqual([x['text'] for x in keys],['Да','Нет'])
                q={'id':'1','from':{'id':45},'message':{'chat':dict(id=45,type='private'),'message_id':12,'text':a.message(p),'from':dict(is_bot=True,id=987)},'data':keys[answer=='no']['callback_data']}
                a.callback(q,set())
                a.callback(dict(q,data='adv:'+'a'*20+':yes'),{45})
                execute.assert_not_called()
                a.callback(q,{45})
                self.assertEqual(tg.call_args.args[1]['reply_markup']['inline_keyboard'],[])
                a.callback(q,{45})
                self.assertEqual(execute.call_count,int(answer=='yes'))

import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from fastapi import HTTPException
from team_ops import run
from team_tools import execute
from ad_zones import encode

class Operations(unittest.TestCase):
    def setUp(self):
        self.data={'rating_workspace_wb_cards':[dict(nm_id='1',article='048_PVS_black_O')]}
        self.api=dict(_msk_now=lambda:datetime(2026,12,21),get_setting_json=self.data.get,
                      get_setting_raw=self.data.get,httpx=Mock(),sb_headers=lambda:{},SUPABASE_URL='test')
    def report(self,tool,**kw):
        return execute(tool,kw,None,None,None,self.api)
    def test_isolation(self):
        for tool,args in [('finance',{}),('wb_prices',{'sku':'048','url':'a'}),('wb_hourly',{'hour':24}),
                          ('wb_funnel',{'start':'2024-01-01'}),('wb_reviews',{'sku':'048','days':32})]:
            with self.assertRaises(HTTPException):
                self.report(tool,**args)
        self.api['article_feedbacks']=lambda *args:dict(feedbacks=[dict(stars=2,text='private',id=99)])
        self.assertNotIn('private',str(self.report('wb_reviews',sku='048 black')))
    def test_carts(self):
        self.data['sales_pace_funnel_snaps']=[dict(day='2026-12-21',hour_key='2026-12-21T12',as_of='12:32',
            products={'1':dict(opens=100,cart=12,orders=3,orders_sum=1002,spend=10,profit=999)})]
        r=self.report('wb_hourly',hour=12,sku='048 Black')['rows'][0]
        self.assertEqual(r['cart_pct'],12)
        self.assertNotIn('orders_sum',r)
        self.assertNotIn('profit',r)
        self.assertEqual(r['at'],'12:32')
    def test_attribution(self):
        keys=['ad_zones_v1:2026-12-20:2026-12-20','ad_zones_v1:2026-12-16:2026-12-20']
        self.api['httpx'].get.return_value.json.return_value=[dict(key=k) for k in keys]
        row=dict(nmId=1,advertId=42,date='2026-12-20',placement='recommendation',sum=200,views=200,clicks=10,orders=2,sumPrice=2000)
        for k in keys:
            self.data[k]=encode(dict(updated='a',rows=[dict(row,conversionType=t) for t in ['direct','associated','multicard']]))
        r=self.report('ad_placements',sku='048 Black',start='2026-12-20')['rows'][0]
        self.assertEqual([r[k] for k in ['direct_orders','other_orders','direct_drr','spend','cpc']],[2,4,10,200,20])
    def test_shelf(self):
        k='shelf_scan_2026-12-21_12'
        self.api['httpx'].get.return_value.json.return_value=[dict(key=k)]
        self.data[k]=dict(completed_at='12:10',checked=['7'],competitors=['7','8'],places=[dict(nm='7',article='048_PVS_black_O',place='1')])
        r=self.report('competitor_shelves',sku='048 Black')
        self.assertEqual(r['failed'],['8'])
        self.assertEqual(r['distinct_cards'],{'048_PVS_black_O':1})

    def test_spp_no_history(self):
        self.api['get_price_history']=lambda *args:dict(error='missing')
        self.api['get_spp_prices']=lambda:dict(articles=[dict(nm_id=1,spp=22,client_price=4200,internal=42)])
        d=self.report('wb_prices',sku='048 Black')
        self.assertTrue(d['no_history'])
        self.assertNotIn('internal',d['rows'][0])
        self.assertTrue(d['rows'][0]['current_only'])
        self.api['get_spp_prices']=lambda:dict(articles=[],syncing=True)
        self.assertTrue(self.report('wb_prices',sku='048 Black')['unavailable'])

import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import ad_zones as z

class Zones(unittest.TestCase):
    def test_period(self):
        with self.assertRaises(ValueError):
            z.period('2026-11-01','2026-12-14')
        self.assertEqual(z.campaign_ids({'adverts':[{'status':s,'advert_list':[{'advertId':s}]} for s in (4,7,9,11)]},'2026-12-09'),[11,9,7])

    def test_reload(self):
        from fastapi import FastAPI
        app=FastAPI()
        db={}
        env=dict(WB_PROMOTION_URL='https://example.invalid',wb_headers=dict,
                 scheduler=Mock(),logger=Mock(),_nm_vendor_cards_map=lambda:{1:'Test'},
                 save_setting_value=lambda k,v:db.setdefault(k,v),get_setting_raw=db.get)
        z.register(app,env)
        post,get=[r.endpoint for r in app.routes if r.path.endswith('/placements')]
        args=('2026-12-09','2026-12-14')
        def res(payload):
            m=Mock(is_success=True)
            m.json.return_value=payload
            return m
        with patch.object(z.httpx,'get',side_effect=[
          res({'adverts':[{'status':9,'advert_list':[{'advertId':2}]}]}),
          res({'rows':[dict(nmId=1,advertId=2,date=args[0],placement=p,sum=10) for p in ['search','recommendations']]})]) as api:
            post(*args)
            with z.LOCK:
                data=get(*args)
            self.assertEqual(data['rows'][1]['vendor'],'Test')
            self.assertEqual(data['rows'][0]['placement'],'search')
            self.assertEqual(post(*args)['status'],'ready')
            self.assertEqual(api.call_count,2)

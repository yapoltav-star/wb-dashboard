import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from datetime import datetime
import time

class RatingWorkspaceTests(unittest.TestCase):
    def setUp(self):
        class HTTPException(Exception):
            def __init__(self, code, message):
                self.status_code=code
        self.scope={'HTTPException':HTTPException, 'Request':object}
        path=Path(__file__).resolve().parents[1]/'backend/rating_workspace.py'
        exec(compile(path.read_text().replace('from fastapi import HTTPException, Request',''), str(path), 'exec'), self.scope)
        self.error=HTTPException

    def test_own_group_membership_and_deduplication(self):
        normal=self.scope['normalize_groups']
        self.assertEqual(normal({' Часы ':['123','123',456]}, {'123','456'}), {'Часы':['123','456']})
        with self.assertRaises(self.error): normal({'Часы':['999']},{'123'})
        with self.assertRaises(self.error): normal({'':['123']},{'123'})

    def test_imported_ratings_never_replace_missing_api_rating(self):
        routes={}
        class App:
            def get(self,path): return lambda fn: routes.setdefault(('GET',path),fn)
            def post(self,path): return lambda fn: routes.setdefault(('POST',path),fn)
        class Response:
            def __init__(self,data):self.data=data
            def raise_for_status(self):pass
            def json(self):return self.data
        saves=[]
        deps={
          '_dash_rpc':lambda *args:Response([{'nm_id':123,'article':'Часы','r5':17,'r1':2}]),
          'build_nm_to_vendor_map':lambda:{123:'Часы'},
          '_msk_now':lambda:datetime(2026,11,21,12),
          'fetch_own_stats_v3':lambda *args:{'123':{'feedback_rating':5,'api_feedback_rating':0}},
          'get_setting_json':lambda key,default=None: {'Моя склейка':['123']} if key=='rating_workspace_groups' else default,
          'get_setting_raw':lambda *args:'21.11.2026',
          'save_setting_value':lambda key,groups:saves.append((key,groups)) or True,
        }
        self.scope['register_rating_workspace'](App(),lambda:deps)
        from unittest.mock import patch
        year = patch('rating_year.fetch_rating_year', return_value=(
            {'123':{'article':'Часы','stars':{'5':17,'1':2}}}, '2025-11-22','2026-11-21'))
        year.start()
        self.addCleanup(year.stop)
        getter=routes['GET','/api/rating-workspace'];data=getter()
        deadline=time.time()+2
        while data['syncing'] and time.time()<deadline:
            time.sleep(.01);data=getter()
        self.assertFalse(data['syncing']);self.assertEqual(data['products'][0]['stars']['5'],17)
        self.assertEqual(data['products'][0]['report']['total'],19)
        self.assertIsNone(data['products'][0]['wb_rating'])
        self.assertFalse(data['wb_available'])
        routes['POST','/api/rating-workspace/groups']({'groups':{'Новая':['123']}})
        self.assertEqual(saves,[('rating_workspace_groups',{'Новая':['123']})])
        self.assertEqual(getter()['groups'],{'Новая':['123']})

if __name__=='__main__':unittest.main()

class YearTests(unittest.TestCase):
    def test_pagination_moscow_midnight_and_duplicates(self):
        from rating_year import annual_counts
        def row(i, stamp):
            return dict(id=str(i), createdDate=stamp, productValuation=4, productDetails={'nmId':123})
        a,b,c = (row(i,'2025-12-14T21:00:00Z') for i in range(3))
        old = row(4,'2025-12-14T20:59:59Z')
        def fetch(stream, params):
            if stream=='archive':
                return [a,old]
            return ([a,b,c] if stream=='true' else [b])[params['skip']:][:2]
        data,start,end=annual_counts(fetch,datetime(2026,12,14,12),2)
        self.assertEqual((start,end),('2025-12-15','2026-12-14'))
        self.assertEqual(data['123']['stars']['4'],3)

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import ad_keywords as kw

class KeywordTests(unittest.TestCase):
    def test_rollup(self):
        data={'a':[[1,2,'ключ',4,10,1,1,0,20],[1,2,'ключ iphone',3,90,2,0,0,4]],
              'b':[[3,2,'ключ',8,30,1,0,0,1]]}
        rows=kw.aggregate(data,'ключ',{2:'sku'})
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]['ctr'],rows[0]['position']),(5,7))
        self.assertEqual(len(kw.aggregate(data,'ключ',{},True)),2)

    def test_fetch(self):
        env={'WB_PROMOTION_URL':'https://example.invalid','wb_headers':dict}
        d='2026-12-09'
        response=Mock(is_success=True)
        response.json.return_value={'items':[dict(advertId=3,nmId=4,dailyStats=[
            dict(date=d,stat=dict(normQuery='test',avgPos=2,views=5))])]}
        with patch.object(kw.httpx,'post',return_value=response):
            rows,n=kw.fetch(env,d,d,dict(rows=[dict(advertId=3,nmId=4,placement='search',views=5)]))
        self.assertEqual(rows[d][0][:5],[3,4,'test',2,5])

import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from group_bid_advice import evaluate


class AdviceTests(unittest.TestCase):
    def setUp(self):
        self.sales=dict(start='2026-12-14',groups={'A':['1','2']},articles={'1':'042_gold','2':'042_grey'},
                        rows={str(i):dict(stock=60,orders=20) for i in [1,2]})
        self.bids=[dict(advert_id=i,nm_id=i,norm_query='Test',bid_kopecks=100000) for i in [1,2]]
        self.daily={'2026-12-14':[[1,1,'test',35,900,60,15,10,5000],[2,2,'test',10,800,80,10,3,6000]],
                    '2026-12-09':[[1,1,'test',35,1000,60,15,10,6000],[2,2,'test',10,800,80,10,4,5000]]}

    def action(self):
        return evaluate(self.sales,self.daily,self.bids)[0]['action']

    def test_down(self):
        self.assertEqual(self.action()['proposed'],900)
        self.assertEqual(self.action()['cid'],2)

    def test_up(self):
        self.daily['2026-12-14'][1][7]=10
        self.assertEqual(self.action()['proposed'],1050)

    def test_guards(self):
        for index,value in [(4,250),(5,5),(7,25)]:
            self.setUp()
            self.daily['2026-12-14'][1][index]=value
            self.assertIsNone(self.action())
        self.setUp()
        self.sales['rows']['1']['stock']=1
        self.assertIsNone(self.action())

    def test_inversion(self):
        self.daily['2026-12-09'][1][8]=1000
        self.assertIsNone(self.action())

    def test_protected(self):
        self.sales['articles']['1']='056_new'
        self.assertIsNone(self.action())
        self.setUp()
        self.sales['articles']['2']='046_LK11_Promax_black_O'
        self.assertIsNone(self.action())

    def test_duplicate_and_group_isolation(self):
        self.bids.append(dict(self.bids[0],advert_id=42))
        self.assertIsNone(self.action())
        self.setUp()
        self.sales['groups']={'A':['1'],'B':['2']}
        self.assertFalse(any(r['action'] for r in evaluate(self.sales,self.daily,self.bids)))

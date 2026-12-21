import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from bid_history import history_for, observe


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.k = '1/2/test'
        self.audit = {}
        self.stats = {f'2026-12-{i}':dict(clicks=50,orders=2,spend=100) for i in range(10,21)}

    def poll(self, time, price):
        bids = [dict(advert_id=1,nm_id=2,norm_query=' Test ',bid_kopecks=100*price)] if price else []
        observe(self.state,bids,'2026-12-'+time)

    def report(self):
        return history_for((self.audit,self.state['log']),self.k,'2026-12-20',self.stats)

    def test_journal(self):
        self.audit[self.k] = [['2026-12-10 14:43:51',1500,1700],['2026-12-16 13:53:36',1700,1900],
                              ['2026-12-16 14:03:44',1900,2000]]
        self.poll('21 03:00:00',2000)
        h = self.report()
        self.assertEqual(h['averages']['7']['avg'],1889.38)
        self.assertEqual(h['comparison']['before']['start'],'2026-12-12')
        self.assertEqual(h['comparison']['after']['orders'],8)
        self.assertFalse(h['hold'])
        self.poll('21 03:10:00',1800)
        self.assertTrue(self.report()['hold'])
        self.assertEqual(self.report()['averages']['7']['avg'],1889.38)

    def test_partial(self):
        self.poll('21 00:01:00',2000)
        self.assertIsNone(self.report()['averages']['7']['avg'])
        self.assertTrue(self.report()['hold'])

    def test_midpoint(self):
        self.poll('19 23:59:00',1000)
        for i in range(144):
            self.poll(f'20 {i//6:02d}:{(i%6)*10+5:02d}:00',1000 if i<72 else 2000)
        self.poll('21 00:05:00',2000)
        avg = self.report()['averages']['1']
        self.assertEqual(avg['avg'],1500)
        self.assertTrue(avg['estimate'] and avg['complete'])
        self.assertEqual(len(self.report()['events']),2)

    def test_gap(self):
        for price in (0,1000):
            self.setUp()
            self.poll('19 02:00:00',1000)
            self.poll('20 02:00:00',price)
            self.poll('20 02:10:00',1000)
            self.assertFalse(self.report()['averages']['1']['complete'])
            self.assertIsNone(self.report()['comparison'])
            self.assertTrue(self.report()['hold'])

import unittest
from datetime import date
from backend.supply_inbound import collect


class InboundTests(unittest.TestCase):
    def test_partial_and_duplicate(self):
        def fetch(path, offset, body):
            if path:
                return [dict(nmID=7,quantity=10,acceptedQuantity=4,readyForSaleQuantity=3),
                        dict(nmID=8,quantity=4,acceptedQuantity=4)]
            return [dict(statusID=s, supplyID=s, factDate='2026-12-19',supplyDate='2026-12-20')
                    for s in (2,3,3,6,5,4)] + [dict(statusID=6,supplyID=17,supplyDate='2026-07-29')]
        snap=collect(fetch,date(2026,12,20))
        self.assertEqual(snap['review'],[17])
        self.assertNotIn('8',snap['items'])
        self.assertEqual(snap['items']['7'],dict(planned=6,transit=6,gate=6,vendor='',barcode=''))

    def test_dates(self):
        def fetch(path,offset,body):
            if path:
                return [dict(nmID=1,quantity=1)]
            return [dict(supplyID=i,statusID=s,supplyDate='2026-12-'+str(day))
                    for i,(s,day) in enumerate([(2,19),(2,26),(2,27),(3,19),(6,17)],1)]
        self.assertEqual(collect(fetch,date(2026,12,20))['counted'],[2,4,5])

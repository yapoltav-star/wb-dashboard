import os,sys,json,unittest
from datetime import datetime,date
from unittest.mock import patch
sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..','backend'))
import position_efficiency as pe
import position_trial as t
from position_archive import windows

class Positions(unittest.TestCase):
    def test_stats(self):
        rows=[('a',1,100,10,3,2,50),('b',3,300,10,7,0,100),('c',None,100,5,0,0,50)]
        r=pe.summary(rows)
        self.assertEqual((r['pos'],r['ctr'],r['cpc'],r['cpo']),(2.5,5,8,100))
        self.assertIsNone(pe.summary(rows[1:])['cpo'])
        self.assertIsNone(pe.breakdown(rows)[1])
        self.assertEqual(pe.bucket(None),7)
    def test_windows(self):
        ads=[(1,[2],'2026-01-01','2026-02-25',7,'cpm'),(3,[4],'2026-01-01','2026-02-25',9,'cpc')]
        r=list(windows(ads,date(2026,2,1)))
        self.assertEqual(r,[('2026-01-02','2026-02-01',[(1,2)]),('2026-01-01','2026-01-01',[(1,2)])])
    def test_dedup(self):
        idx=pe.Index()
        self.addCleanup(idx.db.close)
        d='2026-12-10'
        idx.ingest(dict(start=d,end=d,rows={d:[[1,2,'Ключ',2,100,5,1,1,50],[2,2,'Ключ',None,4,0,0,0,0]]}))
        for _ in range(2):
            idx.ingest(dict(day=d,rows=[[1,2,'Ключ',4,80,4,1,2,40]]))
        with patch.object(idx,'refresh'):
            r=idx.read({},d,'2026-12-11',0,0,'ключ','048 black',0,{2:'048_PVS_black_O'})
            self.assertEqual(r['count'],2)
            self.assertEqual(r['rows'][0]['cpo'],20)
            self.assertEqual(idx.read({},d,'2026-12-11',1,2,'ключ','',0,{}),[(d,4,80,4,1,2,40)])
    def test_gate_and_restore(self):
        s=dict(mode='observe',initial=2000,start='2026-12-24',ad=t.AD,nm=t.NM,word=t.WORD)
        def read(*a):
            return [dict(value=json.dumps(s),updated_at='abc')]
        def replace(env,stamp,state):
            s.update(state)
            return 'abc'
        def run(day):
            t.tick({},datetime(2026,12,day,9,tzinfo=t.MSK))
        with patch.object(t,'database',read),patch.object(t,'replace',replace),patch.object(t,'measure',return_value=dict(clicks=100,orders=9)),patch.object(t,'stable',return_value=True),patch.object(t,'call') as send,patch.object(t,'live') as live,patch.dict(os.environ,{},clear=True):
            run(27)
            send.assert_not_called()
            os.environ['POSITION_048_APPROVAL']='2026-12-24:1800'
            run(26)
            send.assert_not_called()
            live.side_effect=[2000,2000,2000,1800,1800,1800,2000]
            run(27)
            run(27)
            run(30)
            self.assertEqual(send.call_count,1)
            run(31)
            run(31)
            self.assertEqual(s['mode'],'done')
            self.assertEqual([x.kwargs['json']['bids'][0]['bidMinorUnits'] for x in send.call_args_list],[180000,200000])
            self.assertEqual(send.call_args.kwargs['json']['bids'][0]['normQuery'],t.WORD)

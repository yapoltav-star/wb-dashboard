import sys
import unittest
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from rating_advisor import advise, slot

class AdvisorTests(unittest.TestCase):
    def plan(self,subject='Часы',rating=4.9):
        groups={'A':['1','2','3'],'B':['4','5']}
        cards=[dict(nm_id=n,imt_id=g,article='бланк'+n if n in '23' else n,
                    subject=subject if g=='B' else 'Часы') for g,ids in groups.items() for n in ids]
        # 4.92, removing either leaves 4.8933, removing both gives 4.84.
        products={str(i):dict(stars={'5':f,'4':r},wb_rating=rating if i==1 else 4.9)
                  for i,(f,r) in enumerate([(42,8),(25,0),(25,0),(94,6),(0,0)],1)}
        return advise(groups,products,cards)
    def test_release_from_49(self):
        plan=self.plan()['plans'][0]
        self.assertEqual(plan['kind'],4)
        self.assertEqual(plan['count'],25)
        self.assertGreaterEqual(plan['after'],4.86)
        self.assertAlmostEqual(plan['end'],4.952)
    def test_incompatible_or_conflicting(self):
        self.assertFalse(self.plan('Кабель')['plans'])
        self.assertFalse(self.plan(rating=5)['plans'])
    def test_moscow(self):
        self.assertEqual([slot(datetime(2026,12,21,h)) for h in (6,7,17,18)],
                         ['2026-12-20 18:00','2026-12-21 07:00','2026-12-21 07:00','2026-12-21 18:00'])

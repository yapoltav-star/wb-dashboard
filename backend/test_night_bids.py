from datetime import datetime
import unittest
from unittest.mock import patch
from copy import deepcopy
import logging
import night_bids as n

class Rule(unittest.TestCase):
    def test_cycle(self):
        bids={'search':15000,'recommendations':26000,'q:часы':75000}
        state={}
        env={'logger':logging.getLogger()}
        def persist(e,s):
            state.update(deepcopy(s))
        def write(e,changes):
            self.assertEqual(state['base']['recommendations'],26000)
            bids.update(changes)
        def run(hour):
            n.tick(env,datetime(2026,12,17,hour,tzinfo=n.MSK))
        with patch.object(n,'load',lambda e:deepcopy(state)),patch.object(n,'save',persist),patch.object(n,'read',lambda e:bids.copy()),patch.object(n,'apply',write),patch.object(n,'limits',lambda e:{'search':13000,'recommendation':5000}):
            run(0)
            run(3)
            self.assertEqual(bids,{'search':13000,'recommendations':13000,'q:часы':37500})
            bids['q:часы']=40000
            run(6)
            run(9)
            self.assertEqual(bids,{'search':15000,'recommendations':26000,'q:часы':40000})
            self.assertFalse(state['active'])

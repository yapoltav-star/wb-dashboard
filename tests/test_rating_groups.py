import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from rating_groups import fetch_cards, build_groups

class RatingGroupsTests(unittest.TestCase):
    def api(self, pages):
        responses=[]
        for page in pages:
            r=Mock();r.json.return_value=page;responses.append(r)
        client=Mock();client.post.side_effect=responses
        return {'httpx':client,'WB_CONTENT_URL':'https://content-api.wildberries.ru','wb_headers':lambda:{}},client
    def card(self,n,imt=9):
        return {'nmID':n,'imtID':imt,'vendorCode':'052_gold','subjectName':'Часы'}
    @patch('rating_groups.time.sleep')
    def test_reads_all_pages_before_grouping(self,_):
        api,client=self.api([{'cards':[self.card(n) for n in range(1,101)],'cursor':{'updatedAt':'date','nmID':100}}, {'cards':[self.card(101)]}])
        cards=fetch_cards(api)
        self.assertEqual(len(cards),101)
        self.assertEqual(client.post.call_args.kwargs['json']['settings']['cursor']['nmID'],100)
        self.assertTrue(all(c.args[0].endswith('/get/cards/list') for c in client.post.call_args_list))
    def test_incomplete_or_empty_listing_fails(self):
        for payload in ({'cards':[]},{'cards':[{'nmID':1}]},{'error':True,'cards':[self.card(1)]}):
            api,_=self.api([payload])
            with self.assertRaises(ValueError):fetch_cards(api)
    @patch('rating_groups.time.sleep')
    def test_second_page_failure_is_not_partial_success(self,_):
        api,client=self.api([{'cards':[self.card(n) for n in range(1,101)],'cursor':{'updatedAt':'date','nmID':100}}])
        with self.assertRaises(StopIteration):fetch_cards(api)
    def test_membership_uses_imt_and_model_counts(self):
        cards=[{'nm_id':str(n),'imt_id':str(imt),'article':art,'subject':'Часы'} for n,imt,art in [(1,9,'052_gold'),(2,9,'080_service'),(3,10,'052_grey'),(4,10,'054_black'),(5,11,'051_gold')]]
        groups=build_groups(cards,{'Старая':['1','2'],'Устаревшая':['3','5']})
        self.assertEqual(groups,{'052':['1','2'],'052 (054)':['3','4']})

    def test_leading_model_skips_duplicates_and_blanks(self):
        names=['040_gold','042_gold','042_grey','040_бланк','040_дубль']
        cards=[dict(nm_id=str(i+1),imt_id='42',article=name) for i,name in enumerate(names)]
        self.assertEqual(build_groups(cards,{}),{'042 (040)':['1','2','3','4','5']})

if __name__=='__main__':unittest.main()

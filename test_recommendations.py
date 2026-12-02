"""Offline unit tests: no network, no production storage, no credentials."""
import os, tempfile, unittest
from unittest.mock import patch
TMP=tempfile.TemporaryDirectory()
os.environ['CURIOSITY_DATA']=TMP.name
os.environ['CURIOSITY_ORIGIN']='https://example.invalid'
os.environ['CURIOSITY_PASSWORD']='test-only-password-not-for-use'
import recommendations as r
import host

def article(i='123456'):
    return {'id':i,'title':'Experimental paper','journal':'Journal','date':'2026 Nov 30','types':['Journal Article'],'abstract':'Experimental results demonstrated a specific physiological response in the study population.','authors':[],'doi':''}
def result(i='123456',notion_id=''):
    return {'id':i,'passes':True,'scores':dict.fromkeys(r.CAL['weights'],5),'finding':'The investigators measured a physiological response.','aha':'Unexpected response.','why':'Specific reason.','caveat':'Limited population.','evidence':article()['abstract'],'notion_id':notion_id}
class Tests(unittest.TestCase):
    def test_validation(self):
        a=article();good=result();self.assertEqual(r.validate(good,[a],[],r.SPECS[0])['score'],100)
        for change in ({'id':'999'},{'evidence':'Invented text unsupported by abstract.'},{'passes':False},{'scores':dict.fromkeys(r.CAL['weights'],2)}):
            self.assertIsNone(r.validate({**good,**change},[a],[],r.SPECS[0]))
        self.assertIsNone(r.validate(good,[a],[],r.SPECS[1]))
        self.assertIsNotNone(r.validate(result(notion_id='active'),[a],[{'id':'active'}],r.SPECS[1]))
    def test_eligibility(self):
        self.assertFalse(r.eligible(article(),{'123456'}));self.assertFalse(r.eligible({**article(),'types':['Retracted Publication']},set()));self.assertFalse(r.eligible({**article(),'abstract':''},set()))
    def test_generation(self):
        rows=[{'id':'active','title':'Why dyspnea?','done':False,'status':'In progress','researched':'2026-11-30'},{'id':'done','title':'Fever','done':True,'finding':'Prior finding','link':'https://example.invalid'}]
        calls=[]
        def ai(data,instructions,**kwargs):
            if 'categories' in data:return {'plans':[{'index':i,'queries':[str(i)],'notion_id':{1:'active',2:'done'}.get(i,'')} for i in range(5)]}
            return result(data['articles'][0]['id'],data['context'][0]['id'] if data['context'] else '')
        def papers(q,days,limit,publication):
            calls.append((q,days,publication));return [article(str(123450+int(q)))] if q.isdigit() else []
        with patch.object(r,'ai',ai),patch.object(r.dashboard,'papers',papers):
            out=r.generate(rows,{},'2026-12-01');self.assertEqual(len(out['picks']),5);self.assertEqual(len(set(out['shown'])),5);self.assertIn(('3',30,True),calls);self.assertIsNone(calls[0][1]);self.assertEqual(out['picks'][1]['related'][0]['id'],'active')
            # Excluding all returned candidates results in empty slots, never invented substitutes.
            blocked={'curiosity.fiveExcluded':dict.fromkeys(out['shown'],'2026-12-01')}
            self.assertTrue(all(p['a'] is None for p in r.generate(rows,blocked,'2026-12-02')['picks']))
    def test_partial_failure(self):
        def ai(data,instructions,**kwargs):
            if 'categories' in data:return {'plans':[{'index':0,'queries':['0']},{'index':4,'queries':['4']}]}
            return result(data['articles'][0]['id'])
        def papers(q,*args,**kwargs):
            if q=='4':raise TimeoutError('private URL must not leak')
            return [article()] if q=='0' else []
        with patch.object(r,'ai',ai),patch.object(r.dashboard,'papers',papers):
            out=r.generate([],{},'2026-12-01')
        self.assertEqual(out['shown'],['123456'])
        self.assertIn('Serendipity / PubMed: request timed out',out['errors'])
        self.assertIsNone(out['picks'][4]['a'])
        self.assertNotIn('private URL',str(out))
    def test_ranked_backup(self):
        def ai(data,instructions,**kwargs):
            if 'categories' in data:return {'plans':[{'index':0,'queries':['first']}]}
            return {'ranked':[dict(result('111'),evidence='Fabricated evidence that is not present.'),result('222')]}
        def papers(q,*args,**kwargs):return [article('111'),article('222')] if q=='first' else []
        with patch.object(r,'ai',ai),patch.object(r.dashboard,'papers',papers):out=r.generate([],{},'2026-12-01')
        self.assertEqual(out['shown'],['222']);self.assertEqual(out['report']['categories'][0]['rejections']['abstract evidence mismatch'],1)
    def test_alternative_search_and_familiarity(self):
        def ai(data,instructions,**kwargs):
            if 'categories' in data:return {'plans':[{'index':0,'queries':['one','two','three','four']}]}
            return {'ranked':[dict(result('111'),familiarity='likely familiar')]} if data['articles'][0]['id']=='111' else {'ranked':[result('222')]}
        def papers(q,*args,**kwargs):return [article('111')] if q=='one' else [article('222')] if q=='four' else []
        with patch.object(r,'ai',ai),patch.object(r.dashboard,'papers',papers):out=r.generate([],{},'2026-12-01')
        self.assertEqual(out['shown'],['222']);self.assertEqual(out['report']['categories'][0]['rejections']['likely familiar concept'],1)
    def test_reference_exclusion(self):
        def ai(data,instructions,**kwargs):
            if 'categories' in data:return {'plans':[{'index':0,'queries':['one']}]}
            self.assertEqual([a['id'] for a in data['articles']],['333']);return {'ranked':[result('333')]}
        def papers(q,*args,**kwargs):return [article('111'),article('222'),article('333')] if q=='one' else []
        with patch.object(r,'ai',ai),patch.object(r.dashboard,'papers',papers):out=r.generate([{'id':'known','title':'note','finding':'PMID: 111'}],{},'2026-12-01',known_refs={'pmids':['222'],'checked':1})
        self.assertEqual(out['shown'],['333']);self.assertEqual(out['report']['categories'][0]['rejections']['known or previously recommended article'],2)
    def test_budget(self):
        b=r.Budget(.00001)
        with self.assertRaises(ValueError):b.begin({'input':'example'})
        b=r.Budget();reserve=b.begin({'input':'example'});b.finish(reserve,{'input_tokens':1000,'output_tokens':1000});self.assertEqual(b.report()['estimated_usd'],.00225)
        reserve=b.begin({'input':'example'});b.finish(reserve,None);self.assertGreater(b.report()['unconfirmed_reserve_usd'],0)
    def test_legacy_storage(self):
        old={'values':{'curiosity.saved':{'123':article('123')},'curiosity.seen':{'123':True}},'revs':{'curiosity.saved':1}}
        host.store(old);new=host.load();host.put(new,'curiosity.fiveRatings',{});host.store(new);self.assertEqual(host.load()['values']['curiosity.saved'],old['values']['curiosity.saved']);self.assertEqual(host.load()['values']['curiosity.seen'],old['values']['curiosity.seen'])
if __name__=='__main__':unittest.main()

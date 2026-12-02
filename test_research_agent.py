import test_recommendations as fixtures
import unittest, io, json, urllib.error
from unittest.mock import patch
import research_agent as agent
import host
class ResearchTests(unittest.TestCase):
    def test_known(self):
        ids,dois=agent.known([{'finding':'PMID: 12345 doi:10.1000/abc'}],{'curiosity.seen':{'99':True}},None)
        self.assertTrue({'12345','99'}<=ids);self.assertIn('10.1000/abc',dois)
    def test_verified_and_reject_mismatch(self):
        def run(mismatch):
            a=fixtures.article()
            def request(data,instructions,budget,search=False):
                if search:return {'candidates':[{'pmid':a['id'],'title':'Wrong title' if mismatch else a['title']}]}
                return {'ranked':[fixtures.result()]}
            with patch.object(agent,'request',request),patch.object(agent.dashboard,'papers',return_value=[a]),patch.object(agent.time,'sleep'):
                return agent.generate([],{},'2026-12-02')
        self.assertEqual(run(False)['shown'],['123456']);self.assertEqual(run(True)['shown'],[])
    def test_budget(self):
        b=agent.Budget();b.cost=3
        with self.assertRaises(ValueError):b.begin({},True)
    def test_legacy_automatic_not_authorized(self):
        # Old opt-in is not sufficient for more expensive research.
        with patch.object(host,'load',return_value={'values':{'curiosity.fiveConfig':{'automatic':True}},'revs':{}}),patch.object(host.notion_local,'TOKEN',__import__('pathlib').Path(fixtures.TMP.name)),patch.object(host.dashboard.intelligence,'dispatch',return_value={'connected':True}):
            host.start_job(automatic=True);self.assertFalse(host.JOB['running'])
    def test_request_explicit_json_and_safe_error(self):
        secret='PRIVATE TEST DATA'
        def fail(req,timeout):
            body=json.loads(req.data)
            self.assertIn('JSON',body['input'])
            self.assertEqual(body['text']['format']['type'],'json_object')
            raise urllib.error.HTTPError(req.full_url,400,'Bad request',{'x-request-id':'req_test123'},io.BytesIO(json.dumps({'error':{'type':'invalid_request_error','param':'input','message':'Input must contain the word JSON. '+secret}}).encode()))
        with patch.dict(agent.os.environ,{'OPENAI_API_KEY':'test-not-real'}), patch.object(agent.urllib.request,'urlopen',side_effect=fail):
            with self.assertRaises(ValueError) as exc: agent.request({'notes':secret},'Assess evidence.',agent.Budget())
        msg=agent.diagnostic(exc.exception)
        self.assertIn('scientific appraisal',msg); self.assertIn('JSON format instruction required',msg); self.assertIn('req_test123',msg); self.assertNotIn(secret,msg)
    def test_partial_research_failure(self):
        a=fixtures.article()
        def request(data,instructions,budget,search=False):
            if data['category']=='Deepen Understanding': raise ValueError('Research API HTTP 400: invalid_request_error / input')
            return {'candidates':[{'pmid':a['id'],'title':a['title']}]} if search else {'ranked':[fixtures.result()]}
        rows=[{'id':'active','title':'Dyspnea','done':False,'status':'In progress'}]
        with patch.object(agent,'request',request),patch.object(agent.dashboard,'papers',return_value=[a]),patch.object(agent.time,'sleep'):
            out=agent.generate(rows,{},'2026-12-02')
        self.assertEqual(out['shown'],[a['id']]); self.assertIn('Deepen Understanding / Research API HTTP 400: invalid_request_error / input',out['errors'])
        self.assertEqual(out['report']['categories'][4]['rejections']['known or duplicate PMID'],1)
    def test_title_fallback_wrong_pmid(self):
        a={**fixtures.article(),'title':'Water immersion wrinkling--physiology and use as an indicator of sympathetic function.','id':'15095056'}
        with patch.object(agent.dashboard,'papers',side_effect=[[],[a]]) as papers,patch.object(agent.time,'sleep'):
            got,reason=agent.resolve({'pmid':'999','doi':'','title':'Water immersion wrinkling: physiology and use as an indicator of sympathetic function'})
            self.assertEqual(got['id'],'15095056');self.assertEqual(papers.call_count,2)
    def test_doi_fallback_and_ambiguous(self):
        a={**fixtures.article(),'doi':'10.1234/example'}
        with patch.object(agent.dashboard,'papers',return_value=[a]),patch.object(agent.time,'sleep'):
            got,_=agent.resolve({'pmid':'','doi':'10.1234/example','title':a['title']});self.assertEqual(got,a)
        with patch.object(agent.dashboard,'papers',return_value=[a,{**a,'id':'999'}]),patch.object(agent.time,'sleep'):
            got,reason=agent.resolve({'pmid':'','doi':'','title':a['title']});self.assertIsNone(got);self.assertEqual(reason,'ambiguous publication identity')
    def test_preview_and_resume(self):
        a=fixtures.article(); calls=[]
        def api(data,instructions,budget,search=False):
            calls.append((data['category'],search))
            return {'candidates':[{'pmid':a['id'],'title':a['title']}]} if search else {'ranked':[fixtures.result()]}
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp,patch.object(agent,'checkpoint_path',return_value=Path(tmp)/'state.json'),patch.object(agent,'request',api),patch.object(agent.dashboard,'papers',return_value=[a]),patch.object(agent.time,'sleep'):
            result=agent.generate([],{},'2026-12-02',checkpoint=True,preview=True)
            self.assertEqual(calls,[('New Discovery',True)]);self.assertEqual(result['shown'],[]);self.assertEqual(result['report']['categories'][0]['eligible'],1)
            self.assertEqual(agent.read_checkpoint()['categories']['0']['candidates'][0]['pmid'],a['id'])
            self.assertEqual(len(agent.read_checkpoint()['categories']['0']['resolved']),1)
            calls.clear();result=agent.generate([],{},'2026-12-02',resume=True,checkpoint=True)
            self.assertNotIn(('New Discovery',True),calls);self.assertIn(('New Discovery',False),calls);self.assertEqual(result['shown'],[a['id']])
            calls.clear();result=agent.generate([],{},'2026-12-02',resume=True,checkpoint=True)
            self.assertNotIn(('New Discovery',False),calls);self.assertEqual(result['shown'],[a['id']])
    def test_pilot_metadata_fixtures(self):
        # Public PubMed titles independently checked, not a live network test.
        records=[('42460667','Physical, chemical, and structural properties of human gastric organoid-derived mucus.'),('41481744','Febrile temperature activates the innate immune response by promoting aberrant influenza A virus RNA synthesis.'),('39788123','Norepinephrine-mediated slow vasomotion drives glymphatic clearance during sleep.'),('25097178','Hemolysis is a primary ATP-release mechanism in human erythrocytes.'),('15095056','Water immersion wrinkling--physiology and use as an indicator of sympathetic function.')]
        for pmid,title in records:
            a={**fixtures.article(pmid),'title':title}
            with self.subTest(pmid=pmid),patch.object(agent.dashboard,'papers',side_effect=[[],[a]]),patch.object(agent.time,'sleep'):
                got,_=agent.resolve({'pmid':'999','doi':'','title':title.replace('-',' ').rstrip('.')});self.assertEqual(got['id'],pmid)
                self.assertIn(pmid,agent.known([],{},None)[0])
if __name__=='__main__':unittest.main()
